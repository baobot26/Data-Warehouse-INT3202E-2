"""Unit tests for the pure helpers in ``core.db.tests.benchmark_olist_queries``.

These tests intentionally avoid a live database and psycopg: they only touch
``build_explain_sql``, ``parse_explain_json`` and ``render_markdown_report``.
"""

from __future__ import annotations

import inspect
import json
import unittest

try:  # pragma: no cover - depends on how the test runner sets sys.path
    from core.db.tests import benchmark_olist_queries as bench
except ImportError:  # pragma: no cover - direct execution from the tests dir
    import benchmark_olist_queries as bench  # type: ignore[no-redef]


EXPLAIN_PREFIX = "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)\n"


def _explain_fixture() -> dict:
    """Nested PG16 EXPLAIN payload.

    Root buffer counters (500/200) are deliberately larger than the sum of the
    children so that an accidental recursive sum is detected.  Two identical
    ``Index Scan`` nodes exercise node-type deduplication.
    """

    return {
        "Planning Time": 1.234,
        "Execution Time": 45.678,
        "Plan": {
            "Node Type": "Aggregate",
            "Plan Rows": 1000,
            "Actual Rows": 42,
            "Shared Hit Blocks": 500,
            "Shared Read Blocks": 200,
            "Plans": [
                {
                    "Node Type": "Hash Join",
                    "Plan Rows": 5000,
                    "Actual Rows": 42,
                    "Shared Hit Blocks": 320,
                    "Shared Read Blocks": 120,
                    "Plans": [
                        {
                            "Node Type": "Nested Loop",
                            "Plan Rows": 5000,
                            "Actual Rows": 42,
                            "Shared Hit Blocks": 200,
                            "Shared Read Blocks": 80,
                            "Plans": [
                                {
                                    "Node Type": "Seq Scan",
                                    "Plan Rows": 4000,
                                    "Actual Rows": 40,
                                    "Shared Hit Blocks": 50,
                                    "Shared Read Blocks": 10,
                                },
                                {
                                    "Node Type": "Index Scan",
                                    "Plan Rows": 1000,
                                    "Actual Rows": 2,
                                    "Shared Hit Blocks": 30,
                                    "Shared Read Blocks": 5,
                                },
                                {
                                    "Node Type": "Index Scan",
                                    "Plan Rows": 1000,
                                    "Actual Rows": 2,
                                    "Shared Hit Blocks": 30,
                                    "Shared Read Blocks": 5,
                                },
                            ],
                        },
                        {
                            "Node Type": "Seq Scan",
                            "Plan Rows": 8000,
                            "Actual Rows": 40,
                            "Shared Hit Blocks": 100,
                            "Shared Read Blocks": 10,
                        },
                    ],
                }
            ],
        },
    }


def _render_report(
    metrics,
    *,
    env_info=None,
    table_stats_before=None,
    table_stats_after=None,
) -> str:
    """Call ``render_markdown_report`` while tolerating minor naming drift."""

    fn = bench.render_markdown_report
    params = inspect.signature(fn).parameters

    supplied = {
        "env_info": env_info,
        "environment": env_info,
        "table_stats_before": table_stats_before,
        "stats_before": table_stats_before,
        "table_stats_after": table_stats_after,
        "stats_after": table_stats_after,
    }
    kwargs = {name: value for name, value in supplied.items() if name in params}

    report = fn(metrics, **kwargs)
    if isinstance(report, (list, tuple)):
        return "\n".join(str(line) for line in report)
    return str(report)


class BenchmarkOlistQueriesHelperTests(unittest.TestCase):
    # ------------------------------------------------------------------
    # build_explain_sql
    # ------------------------------------------------------------------
    def test_build_explain_sql_strips_trailing_semicolon(self) -> None:
        synthetic = "SELECT 1;\n\n   "
        result = bench.build_explain_sql(synthetic)
        self.assertEqual(result, EXPLAIN_PREFIX + "SELECT 1")
        self.assertFalse(result.endswith(";"))
        self.assertNotIn(";", result)

        # No trailing semicolon: still trimmed and prefixed exactly once.
        self.assertEqual(
            bench.build_explain_sql("SELECT 1  \n"),
            EXPLAIN_PREFIX + "SELECT 1",
        )

        for filename, expected_last_line in (
            ("olist_sales_kpis.sql", "FROM totals"),
            ("olist_sales_trend.sql", "ORDER BY purchase_date ASC"),
        ):
            path = bench.QUERY_DIR / filename
            self.assertTrue(path.exists(), msg=f"missing query file: {path}")

            query_sql = path.read_text(encoding="utf-8")
            rendered = bench.build_explain_sql(query_sql)

            self.assertTrue(rendered.startswith(EXPLAIN_PREFIX))
            self.assertFalse(rendered.endswith(";"))
            self.assertEqual(rendered, rendered.rstrip())
            self.assertNotIn(";", rendered)
            self.assertIn("WITH filters AS", rendered)
            self.assertEqual(rendered.splitlines()[-1], expected_last_line)

    # ------------------------------------------------------------------
    # parse_explain_json
    # ------------------------------------------------------------------
    def test_parse_explain_json_list_and_string_no_double_count(self) -> None:
        fixture = _explain_fixture()
        list_payload = [fixture]                      # psycopg3 JSON column
        string_payload = json.dumps([fixture])        # raw JSON text

        from_list = bench.parse_explain_json(
            list_payload, "olist_sales_kpis", "cold", 1
        )
        from_string = bench.parse_explain_json(
            string_payload, "olist_sales_kpis", "cold", 1
        )

        # Both input shapes must decode to the exact same PlanMetrics.
        self.assertEqual(from_list, from_string)

        self.assertAlmostEqual(from_list.planning_ms, 1.234, places=6)
        self.assertAlmostEqual(from_list.execution_ms, 45.678, places=6)

        # Root values are cumulative in PostgreSQL -- must NOT be summed.
        self.assertEqual(from_list.shared_hit_blocks, 500)
        self.assertEqual(from_list.shared_read_blocks, 200)
        self.assertNotEqual(from_list.shared_hit_blocks, 500 + 320 + 200 + 50 + 30 + 30 + 100)
        self.assertNotEqual(from_list.shared_read_blocks, 200 + 120 + 80 + 10 + 5 + 5 + 10)

        self.assertEqual(from_list.root_node, "Aggregate")
        self.assertEqual(from_list.plan_rows, 1000)
        self.assertEqual(from_list.actual_rows, 42)

        # Unique, ordered, depth-first; duplicate "Index Scan" collapsed.
        self.assertEqual(
            from_list.scan_and_join_nodes,
            ("Hash Join", "Nested Loop", "Seq Scan", "Index Scan"),
        )
        self.assertEqual(
            from_string.scan_and_join_nodes,
            ("Hash Join", "Nested Loop", "Seq Scan", "Index Scan"),
        )

    # ------------------------------------------------------------------
    # render_markdown_report
    # ------------------------------------------------------------------
    def test_render_markdown_report_sections(self) -> None:
        def metrics_for(phase: str, run_index: int) -> bench.PlanMetrics:
            return bench.PlanMetrics(
                query_name="olist_sales_trend",
                phase=phase,
                run_index=run_index,
                planning_ms=1.25 + run_index,
                execution_ms=10.5 * run_index,
                shared_hit_blocks=100 * run_index,
                shared_read_blocks=10 * run_index,
                root_node="Aggregate",
                scan_and_join_nodes=("Hash Join", "Seq Scan"),
                plan_rows=100,
                actual_rows=90,
            )

        metrics = [
            metrics_for("cold", 1),
            metrics_for("warm", 2),
            metrics_for("post_analyze", 1),
        ]

        table_before = [
            {
                "table_name": "dw.fact_sales",
                "size_pretty": "8192 kB",
                "n_live_tup": 1000,
                "seq_scan": 5,
                "idx_scan": 7,
                "n_tup_ins": 1,
                "n_tup_upd": 2,
                "n_tup_del": 0,
            }
        ]
        table_after = [
            {
                "table_name": "dw.fact_sales",
                "size_pretty": "8192 kB",
                "n_live_tup": 1000,
                "seq_scan": 6,
                "idx_scan": 7,
                "n_tup_ins": 3,
                "n_tup_upd": 2,
                "n_tup_del": 1,
            }
        ]

        report = _render_report(
            metrics,
            env_info={"version": "PostgreSQL 16.2", "host": "localhost"},
            table_stats_before=table_before,
            table_stats_after=table_after,
        )
        lowered = report.lower()

        # Environment / version banner.
        self.assertIn("postgresql 16.2", lowered)

        # Before & After table-stat sections.
        self.assertIn("before", lowered)
        self.assertIn("after", lowered)
        self.assertIn("dw.fact_sales", report)

        # Result table columns.
        self.assertIn("Execution (ms)", report)
        self.assertIn("Shared Hits", report)
        self.assertIn("Shared Reads", report)

        # All benchmark phases represented.
        for phase in ("cold", "warm", "post_analyze"):
            self.assertIn(phase, report)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
