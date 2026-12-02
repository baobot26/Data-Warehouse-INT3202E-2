"""Benchmark the Olist reporting SQL queries against PostgreSQL 16.

The module uses ``EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`` to capture
planning time, execution time, buffer usage, estimated vs. actual rows and
the ordered set of scan/join node types that the planner chose.

Design notes
------------

* ``psycopg`` and ``core.etl.etl_legacy`` are **not** imported at module
  top-level.  That allows unit-testing the pure helpers
  (:func:`build_explain_sql`, :func:`parse_explain_json`,
  :func:`render_markdown_report`) without a live database or a psycopg
  install on the CI box.
* ``pg_connect`` is imported lazily inside :func:`run_benchmark` only.
* The parser understands both flavours of results produced by psycopg3:
  a raw JSON string (when ``psycopg.types.json`` is *not* active) and an
  already-decoded ``list[dict]`` / ``dict`` (the default for
  ``FORMAT JSON`` columns in psycopg3).
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

QUERY_DIR = Path(__file__).resolve().parents[1] / "queries"

#: Relations to inspect via ``pg_stat_user_tables`` and ``pg_total_relation_size``.
TABLE_REFS: tuple[str, ...] = (
    "bronze.orders_raw",
    "silver.orders_clean",
    "dw.fact_sales",
    "dw.dim_date",
    "dw.dim_product",
)

#: The exact ``ANALYZE`` batch executed during the optional third phase.
ANALYZE_SQL: str = "; ".join(f"ANALYZE {ref}" for ref in TABLE_REFS)


# ---------------------------------------------------------------------------
# Public dataclass
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PlanMetrics:
    """Metrics captured from a single ``EXPLAIN`` execution."""

    query_name: str
    phase: str
    run_index: int
    planning_ms: float
    execution_ms: float
    shared_hit_blocks: int
    shared_read_blocks: int
    root_node: str
    scan_and_join_nodes: tuple[str, ...]
    plan_rows: int
    actual_rows: int


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def build_explain_sql(query_sql: str) -> str:
    """Return ``query_sql`` prefixed with an ``EXPLAIN ... FORMAT JSON`` header.

    Trailing whitespace is stripped and a single trailing semicolon (if
    present) is removed so that ``EXPLAIN`` never sees a stray ``;``
    followed by "end of statement" noise.
    """

    trimmed = query_sql.rstrip()
    if trimmed.endswith(";"):
        trimmed = trimmed[:-1].rstrip()
    return "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)\n" + trimmed


def _as_payload_dict(explain_payload: Any) -> dict[str, Any]:
    """Normalise the varied shapes returned for a JSON EXPLAIN payload."""

    if explain_payload is None:
        raise ValueError("EXPLAIN payload is None (query did not return a row)")

    if isinstance(explain_payload, (bytes, bytearray)):
        explain_payload = explain_payload.decode("utf-8")

    if isinstance(explain_payload, str):
        explain_payload = json.loads(explain_payload)

    if isinstance(explain_payload, dict):
        return explain_payload

    if isinstance(explain_payload, (list, tuple)):
        if not explain_payload:
            raise ValueError("EXPLAIN payload JSON array is empty")
        entry = explain_payload[0]
        if isinstance(entry, str):
            entry = json.loads(entry)
        if not isinstance(entry, dict):
            raise TypeError(
                f"Unexpected EXPLAIN payload element type: {type(entry)!r}"
            )
        return entry

    raise TypeError(f"Unexpected EXPLAIN payload type: {type(explain_payload)!r}")


def _collect_scan_join_nodes(plan: dict[str, Any]) -> tuple[str, ...]:
    """Walk the plan tree, returning unique, ordered scan/join node types."""

    ordered: list[str] = []
    seen: set[str] = set()

    def _walk(node: dict[str, Any]) -> None:
        node_type = node.get("Node Type")
        if isinstance(node_type, str) and node_type:
            if (
                "Scan" in node_type
                or "Join" in node_type
                or "Nested Loop" in node_type
            ):
                if node_type not in seen:
                    seen.add(node_type)
                    ordered.append(node_type)
        for child in node.get("Plans") or ():
            if isinstance(child, dict):
                _walk(child)

    _walk(plan)
    return tuple(ordered)


def parse_explain_json(
    explain_payload: Any,
    query_name: str,
    phase: str,
    run_index: int,
) -> PlanMetrics:
    """Convert a JSON EXPLAIN payload into :class:`PlanMetrics`.

    ``explain_payload`` may be a JSON string, a ``dict`` (single plan entry)
    or a ``list[dict]`` (psycopg's automatic decoding of a ``JSON`` column).
    """

    entry = _as_payload_dict(explain_payload)

    plan = entry.get("Plan") or {}
    if not isinstance(plan, dict):
        raise TypeError(f"Unexpected 'Plan' field type: {type(plan)!r}")

    planning_ms = float(entry.get("Planning Time", 0.0) or 0.0)
    execution_ms = float(entry.get("Execution Time", 0.0) or 0.0)

    root_node = str(plan.get("Node Type", "Unknown"))
    plan_rows = int(plan.get("Plan Rows", 0) or 0)
    actual_rows = int(plan.get("Actual Rows", 0) or 0)

    # IMPORTANT: in PostgreSQL, ``Shared Hit Blocks`` / ``Shared Read Blocks``
    # on the root ``Plan`` node already include all child nodes cumulatively.
    # Do NOT sum recursively, that would double-count.
    shared_hit_blocks = int(plan.get("Shared Hit Blocks", 0) or 0)
    shared_read_blocks = int(plan.get("Shared Read Blocks", 0) or 0)

    scan_and_join_nodes = _collect_scan_join_nodes(plan)

    return PlanMetrics(
        query_name=query_name,
        phase=phase,
        run_index=run_index,
        planning_ms=planning_ms,
        execution_ms=execution_ms,
        shared_hit_blocks=shared_hit_blocks,
        shared_read_blocks=shared_read_blocks,
        root_node=root_node,
        scan_and_join_nodes=scan_and_join_nodes,
        plan_rows=plan_rows,
        actual_rows=actual_rows,
    )


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------


def _fmt(value: Any, *, none: str = "-") -> str:
    if value is None:
        return none
    return str(value)


def _fmt_ts(value: Any) -> str:
    """Format an ``s.last_analyze``/``s.last_autoanalyze`` timestamp concisely."""

    if value is None:
        return "-"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    return str(value)


def _render_stats_table(rows: Iterable[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    lines.append(
        "| Table | Size | Live Tuples | Seq Scans | Idx Scans | Inserts | Updates | Deletes | Last Analyze | Last Autoanalyze |"
    )
    lines.append(
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |"
    )
    rows = list(rows)
    if not rows:
        lines.append("| *(no rows)* | - | - | - | - | - | - | - | - | - |")
        return lines
    for row in rows:
        lines.append(
            (
                "| {table} | {size} | {live} | {seq} | {idx} | {ins} | {upd} "
                "| {dele} | {last_an} | {last_auto} |"
            ).format(
                table=_fmt(row.get("table_name")),
                size=_fmt(row.get("size_pretty")),
                live=_fmt(row.get("n_live_tup")),
                seq=_fmt(row.get("seq_scan")),
                idx=_fmt(row.get("idx_scan")),
                ins=_fmt(row.get("n_tup_ins")),
                upd=_fmt(row.get("n_tup_upd")),
                dele=_fmt(row.get("n_tup_del")),
                last_an=_fmt_ts(row.get("last_analyze")),
                last_auto=_fmt_ts(row.get("last_autoanalyze")),
            )
        )
    return lines


def _render_results_table(metrics: Sequence[PlanMetrics]) -> list[str]:
    lines: list[str] = []
    lines.append(
        "| Query | Phase | Run | Planning (ms) | Execution (ms) | Shared Hits | Shared Reads | Est/Actual Rows | Scan & Join Nodes |"
    )
    lines.append(
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |"
    )
    if not metrics:
        lines.append(
            "| *(no metrics)* | - | - | - | - | - | - | - | - |"
        )
        return lines
    for m in metrics:
        nodes = ", ".join(m.scan_and_join_nodes) if m.scan_and_join_nodes else "-"
        lines.append(
            "| {q} | {p} | {r} | {pl:.3f} | {ex:.3f} | {hit} | {rd} | {est}/{act} | {nodes} |".format(
                q=m.query_name,
                p=m.phase,
                r=m.run_index,
                pl=m.planning_ms,
                ex=m.execution_ms,
                hit=m.shared_hit_blocks,
                rd=m.shared_read_blocks,
                est=m.plan_rows,
                act=m.actual_rows,
                nodes=nodes,
            )
        )
    return lines


def _render_summary_table(metrics: Sequence[PlanMetrics]) -> list[str]:
    groups: dict[tuple[str, str], list[PlanMetrics]] = {}
    for m in metrics:
        groups.setdefault((m.query_name, m.phase), []).append(m)

    lines: list[str] = []
    lines.append(
        "| Query | Phase | Runs | Min Exec (ms) | Avg Exec (ms) | Max Exec (ms) | Total Shared Reads |"
    )
    lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: |")
    if not groups:
        lines.append("| *(no metrics)* | - | - | - | - | - | - |")
        return lines

    for (query_name, phase) in sorted(groups):
        bucket = groups[(query_name, phase)]
        executions = [b.execution_ms for b in bucket] or [0.0]
        reads = sum(b.shared_read_blocks for b in bucket)
        lines.append(
            "| {q} | {p} | {n} | {mn:.3f} | {av:.3f} | {mx:.3f} | {rd} |".format(
                q=query_name,
                p=phase,
                n=len(bucket),
                mn=min(executions),
                av=sum(executions) / len(executions),
                mx=max(executions),
                rd=reads,
            )
        )
    return lines


def render_markdown_report(
    metrics: list[PlanMetrics],
    env_info: dict[str, Any],
    table_stats_before: list[dict[str, Any]],
    table_stats_after: list[dict[str, Any]] | None = None,
) -> str:
    """Render a GitHub-Flavored Markdown benchmark report."""

    lines: list[str] = []
    lines.append("# Olist Reporting Benchmark")
    lines.append("")

    lines.append("## Environment")
    lines.append("")
    lines.append(f"- **PostgreSQL version**: `{_fmt(env_info.get('version'), none='unknown')}`")
    lines.append(f"- **dw.fact_sales rows**: {_fmt(env_info.get('gold_rows'))}")
    if "olist_view_rows" in env_info:
        lines.append(
            f"- **dw.v_olist_sales_lines rows**: {_fmt(env_info.get('olist_view_rows'))}"
        )
    lines.append(f"- **Generated at**: {_fmt(env_info.get('timestamp'))}")
    lines.append("")

    lines.append("## Table Statistics — Before")
    lines.append("")
    lines.extend(_render_stats_table(table_stats_before))
    lines.append("")

    if table_stats_after is not None:
        lines.append("## Table Statistics — After")
        lines.append("")
        lines.extend(_render_stats_table(table_stats_after))
        lines.append("")

    lines.append("## Benchmark Results")
    lines.append("")
    lines.extend(_render_results_table(metrics))
    lines.append("")

    lines.append("## Summary by Query & Phase")
    lines.append("")
    lines.extend(_render_summary_table(metrics))
    lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# DB execution helpers (lazy psycopg import)
# ---------------------------------------------------------------------------


def _scalar(row: Any) -> Any:
    """Return the first projected value of a single fetched row."""

    if row is None:
        return None
    if isinstance(row, dict):
        return next(iter(row.values()), None)
    try:
        return row[0]
    except (TypeError, IndexError):
        return None


def _fetch_dicts(cur: Any) -> list[dict[str, Any]]:
    """``fetchall`` and normalise the result to a list of dicts."""

    rows = cur.fetchall()
    if not rows:
        return []
    first = rows[0]
    if isinstance(first, dict):
        return [dict(r) for r in rows]
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in rows]


def _safe_commit(conn: Any) -> None:
    try:
        conn.commit()
    except Exception:  # noqa: BLE001 - autocommit / pooled connections vary
        pass


def _safe_rollback(conn: Any) -> None:
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001
        pass


def _execute_explain(
    cur: Any,
    explain_sql: str,
    params: dict[str, Any] | None,
    query_name: str,
    phase: str,
    run_index: int,
) -> PlanMetrics:
    if params is None:
        cur.execute(explain_sql)
    else:
        cur.execute(explain_sql, params)
    row = cur.fetchone()
    payload = _scalar(row)
    metric = parse_explain_json(payload, query_name, phase, run_index)
    print(
        f"[bench] {query_name:<18} phase={phase:<12} run={run_index} "
        f"plan={metric.planning_ms:.2f}ms exec={metric.execution_ms:.2f}ms "
        f"hits={metric.shared_hit_blocks} reads={metric.shared_read_blocks} "
        f"root={metric.root_node}",
        file=sys.stderr,
    )
    return metric


def _read_query(filename: str) -> str:
    path = QUERY_DIR / filename
    return path.read_text(encoding="utf-8")


def _collect_table_stats(cur: Any) -> list[dict[str, Any]]:
    """Return size + ``pg_stat_user_tables`` stats for :data:`TABLE_REFS`."""

    cur.execute(
        """
        WITH targets(tbl) AS (
            SELECT unnest(%s::text[])
        )
        SELECT
            t.tbl                                    AS table_name,
            CASE WHEN c.oid IS NOT NULL
                 THEN pg_total_relation_size(c.oid)
            END                                      AS size_bytes,
            CASE WHEN c.oid IS NOT NULL
                 THEN pg_size_pretty(pg_total_relation_size(c.oid))
            END                                      AS size_pretty,
            s.n_live_tup                             AS n_live_tup,
            s.seq_scan                               AS seq_scan,
            s.idx_scan                               AS idx_scan,
            s.n_tup_ins                              AS n_tup_ins,
            s.n_tup_upd                              AS n_tup_upd,
            s.n_tup_del                              AS n_tup_del,
            s.last_analyze                           AS last_analyze,
            s.last_autoanalyze                       AS last_autoanalyze
        FROM targets t
        LEFT JOIN pg_class c             ON c.oid  = to_regclass(t.tbl)
        LEFT JOIN pg_stat_user_tables s  ON s.relid = c.oid
        ORDER BY t.tbl
        """,
        [list(TABLE_REFS)],
    )
    return _fetch_dicts(cur)


def _collect_env_info(
    cur: Any, *, include_row_counts: bool = True
) -> dict[str, Any]:
    """Collect environment info.

    When ``include_row_counts`` is ``False`` the two ``COUNT(*)`` scans over
    ``dw.fact_sales`` and ``dw.v_olist_sales_lines`` are skipped.  This is
    required before the cold phase so that scanning the reporting view does
    not pre-warm PostgreSQL shared buffers and skew the cold measurement.
    """

    try:
        cur.execute("SELECT version()")
        version = _scalar(cur.fetchone()) or "unknown"
    except Exception as exc:  # noqa: BLE001
        version = f"unknown ({exc})"

    gold_rows: int | None = None
    olist_view_rows: int | None = None
    if include_row_counts:
        gold_rows, olist_view_rows = _collect_row_counts(cur)

    return {
        "version": version,
        "gold_rows": gold_rows,
        "olist_view_rows": olist_view_rows,
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def _collect_row_counts(cur: Any) -> tuple[int | None, int | None]:
    """Return ``(fact_sales_rows, olist_view_rows)``; either may be ``None``."""

    gold_rows: int | None
    try:
        cur.execute("SELECT COUNT(*) FROM dw.fact_sales")
        gold_rows = int(_scalar(cur.fetchone()) or 0)
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] could not count dw.fact_sales: {exc}", file=sys.stderr)
        gold_rows = None

    olist_view_rows: int | None
    try:
        cur.execute("SELECT COUNT(*) FROM dw.v_olist_sales_lines")
        olist_view_rows = int(_scalar(cur.fetchone()) or 0)
    except Exception as exc:  # noqa: BLE001
        print(
            f"[warn] could not count dw.v_olist_sales_lines: {exc}", file=sys.stderr
        )
        olist_view_rows = None

    return gold_rows, olist_view_rows


def _populate_env_row_counts(cur: Any, env_info: dict[str, Any]) -> None:
    """Fill ``gold_rows`` / ``olist_view_rows`` into an existing ``env_info``."""

    gold_rows, olist_view_rows = _collect_row_counts(cur)
    env_info["gold_rows"] = gold_rows
    env_info["olist_view_rows"] = olist_view_rows


def _autopick_filters(
    cur: Any,
) -> tuple[date | None, date | None, str | None]:
    """Pick a sensible min/max date and top category from the view."""

    date_from: date | None = None
    date_to: date | None = None
    category: str | None = None

    try:
        cur.execute(
            "SELECT MIN(purchase_date), MAX(purchase_date) "
            "FROM dw.v_olist_sales_lines "
            "WHERE source_order_status = 'delivered'"
        )
        row = cur.fetchone()
        if row is not None:
            if isinstance(row, dict):
                vals = list(row.values())
                date_from, date_to = vals[0], vals[1]
            else:
                date_from, date_to = row[0], row[1]
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] auto date detection failed: {exc}", file=sys.stderr)

    try:
        cur.execute(
            "SELECT product_category "
            "FROM dw.v_olist_sales_lines "
            "WHERE source_order_status = 'delivered' "
            "  AND NULLIF(BTRIM(product_category), '') IS NOT NULL "
            "GROUP BY product_category "
            "ORDER BY COUNT(*) DESC "
            "LIMIT 1"
        )
        row = cur.fetchone()
        if row is not None:
            category = _scalar(row)
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] auto category detection failed: {exc}", file=sys.stderr)

    return date_from, date_to, category


# ---------------------------------------------------------------------------
# Public benchmark driver
# ---------------------------------------------------------------------------


def _base_benchmarks() -> list[tuple[str, str, dict[str, Any] | None]]:
    return [
        ("coverage", "olist_sales_line_coverage.sql", None),
        (
            "summary_all",
            "olist_sales_kpis.sql",
            {
                "date_from": None,
                "date_to": None,
                "product_category": None,
            },
        ),
        (
            "trend_all",
            "olist_sales_trend.sql",
            {
                "date_from": None,
                "date_to": None,
                "product_category": None,
            },
        ),
        (
            "categories_all",
            "olist_sales_categories.sql",
            {"date_from": None, "date_to": None},
        ),
    ]


def _filtered_benchmarks(
    date_from: date | None,
    date_to: date | None,
    category: str | None,
) -> list[tuple[str, str, dict[str, Any] | None]]:
    return [
        (
            "summary_filtered",
            "olist_sales_kpis.sql",
            {
                "date_from": date_from,
                "date_to": date_to,
                "product_category": category,
            },
        ),
        (
            "trend_filtered",
            "olist_sales_trend.sql",
            {
                "date_from": date_from,
                "date_to": date_to,
                "product_category": category,
            },
        ),
    ]


def _prepare_benchmarks(
    entries: Iterable[tuple[str, str, dict[str, Any] | None]],
) -> list[tuple[str, str, dict[str, Any] | None]]:
    """Read each query file and wrap it in ``EXPLAIN`` once."""

    prepared: list[tuple[str, str, dict[str, Any] | None]] = []
    for name, filename, params in entries:
        prepared.append((name, build_explain_sql(_read_query(filename)), params))
    return prepared


def run_benchmark(
    runs: int = 3,
    run_analyze: bool = False,
    category: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict[str, Any]:
    """Execute the Olist benchmark and return a result dictionary."""

    if runs < 1:
        raise ValueError("runs must be >= 1")

    # Lazy import: the pure helpers above remain importable without psycopg.
    from core.etl.etl_legacy import pg_connect  # noqa: WPS433 (intentional late import)

    conn = pg_connect()
    # Autocommit simplifies the ANALYZE phase; each query is independent.
    try:
        conn.autocommit = True
    except Exception:  # noqa: BLE001
        pass

    try:
        cur = conn.cursor()
        try:
            # ----------------------------------------------------------------
            # 1. Environment (version only) + baseline table statistics.
            #
            # NOTE: at this point we must NOT touch dw.fact_sales or
            # dw.v_olist_sales_lines.  Counting their rows (or letting the
            # autopicker scan the view) would load those blocks into shared
            # buffers and turn the "cold" phase into a warm one.
            # ----------------------------------------------------------------
            env_info = _collect_env_info(cur, include_row_counts=False)
            table_stats_before = _collect_table_stats(cur)

            # ----------------------------------------------------------------
            # 2. Determine which benchmark entries run in the cold phase.
            #
            # Only explicitly requested filters are included here; autopicked
            # filters are resolved *after* the cold phase (see 3b below).
            # ----------------------------------------------------------------
            has_explicit_filter = (
                date_from is not None
                or date_to is not None
                or category is not None
            )

            benchmarks = _base_benchmarks()
            if has_explicit_filter:
                benchmarks.extend(
                    _filtered_benchmarks(date_from, date_to, category)
                )

            cold_prepared = _prepare_benchmarks(benchmarks)

            metrics: list[PlanMetrics] = []

            # ----------------------------------------------------------------
            # 3. Phase 1 — cold (run 1, before any ANALYZE)
            # ----------------------------------------------------------------
            for name, explain_sql, params in cold_prepared:
                metrics.append(
                    _execute_explain(cur, explain_sql, params, name, "cold", 1)
                )

            # ----------------------------------------------------------------
            # 3b. Safe to touch the relations now that the cold run is done:
            #     fill the row counts and resolve autopicked filters for the
            #     warm / post_analyze phases.
            # ----------------------------------------------------------------
            _populate_env_row_counts(cur, env_info)

            prepared = list(cold_prepared)
            if not has_explicit_filter:
                auto_from, auto_to, auto_cat = _autopick_filters(cur)
                date_from = date_from or auto_from
                date_to = date_to or auto_to
                category = category or auto_cat
                has_filter = (
                    date_from is not None
                    or date_to is not None
                    or category is not None
                )
                if has_filter:
                    prepared.extend(
                        _prepare_benchmarks(
                            _filtered_benchmarks(date_from, date_to, category)
                        )
                    )

            # ----------------------------------------------------------------
            # 4. Phase 2 — warm (runs 2..N)
            # ----------------------------------------------------------------
            if runs >= 2:
                for name, explain_sql, params in prepared:
                    for run_index in range(2, runs + 1):
                        metrics.append(
                            _execute_explain(
                                cur,
                                explain_sql,
                                params,
                                name,
                                "warm",
                                run_index,
                            )
                        )

            # ----------------------------------------------------------------
            # 5. Optional Phase 3 — ANALYZE + post_analyze
            # ----------------------------------------------------------------
            table_stats_after: list[dict[str, Any]] | None = None
            if run_analyze:
                try:
                    cur.execute(ANALYZE_SQL)
                    _safe_commit(conn)
                except Exception as exc:  # noqa: BLE001
                    _safe_rollback(conn)
                    exc_name = type(exc).__name__
                    message = str(exc).lower()
                    if (
                        "insufficientprivilege" in exc_name.lower()
                        or "permission" in message
                        or "must be owner" in message
                    ):
                        print(
                            f"[warn] ANALYZE skipped (insufficient privileges): {exc}",
                            file=sys.stderr,
                        )
                    else:
                        print(
                            f"[warn] ANALYZE failed, continuing anyway: {exc}",
                            file=sys.stderr,
                        )

                try:
                    table_stats_after = _collect_table_stats(cur)
                except Exception as exc:  # noqa: BLE001
                    print(
                        f"[warn] could not collect post-ANALYZE stats: {exc}",
                        file=sys.stderr,
                    )
                    table_stats_after = None

                for name, explain_sql, params in prepared:
                    for run_index in range(1, runs + 1):
                        metrics.append(
                            _execute_explain(
                                cur,
                                explain_sql,
                                params,
                                name,
                                "post_analyze",
                                run_index,
                            )
                        )
        finally:
            try:
                cur.close()
            except Exception:  # noqa: BLE001
                pass
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass

    markdown = render_markdown_report(
        metrics=metrics,
        env_info=env_info,
        table_stats_before=table_stats_before,
        table_stats_after=table_stats_after,
    )

    return {
        "metrics": metrics,
        "env_info": env_info,
        "table_stats_before": table_stats_before,
        "table_stats_after": table_stats_after,
        "markdown": markdown,
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Benchmark the Olist reporting SQL queries via "
            "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)."
        ),
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=3,
        help="Number of timed runs per query and phase (default: 3).",
    )
    parser.add_argument(
        "--analyze",
        action="store_true",
        help="Run ANALYZE on warehouse tables and add a post_analyze phase.",
    )
    parser.add_argument(
        "--md-out",
        type=Path,
        default=None,
        help="Optional path to write the Markdown report to.",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write the raw metrics as JSON.",
    )
    parser.add_argument(
        "--category",
        type=str,
        default=None,
        help="Filter queries by product category (implies filtered phase).",
    )
    parser.add_argument(
        "--date-from",
        type=date.fromisoformat,
        default=None,
        help="Inclusive start date (YYYY-MM-DD) for filtered queries.",
    )
    parser.add_argument(
        "--date-to",
        type=date.fromisoformat,
        default=None,
        help="Inclusive end date (YYYY-MM-DD) for filtered queries.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    result = run_benchmark(
        runs=args.runs,
        run_analyze=args.analyze,
        category=args.category,
        date_from=args.date_from,
        date_to=args.date_to,
    )

    markdown: str = result["markdown"]

    if args.md_out is not None:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(markdown, encoding="utf-8")
        print(f"[bench] wrote markdown report to {args.md_out}", file=sys.stderr)

    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "env_info": result["env_info"],
            "table_stats_before": result["table_stats_before"],
            "table_stats_after": result["table_stats_after"],
            "metrics": [dataclasses.asdict(m) for m in result["metrics"]],
        }
        args.json_out.write_text(
            json.dumps(payload, indent=2, default=str),
            encoding="utf-8",
        )
        print(f"[bench] wrote JSON metrics to {args.json_out}", file=sys.stderr)

    if args.md_out is None and args.json_out is None:
        print(markdown)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
