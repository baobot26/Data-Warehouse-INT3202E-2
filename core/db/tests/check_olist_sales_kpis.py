"""Compare warehouse KPIs with the delivered Olist items in the raw CSVs."""

import argparse
from collections import Counter
import csv
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Iterator


QUERY_DIR = Path(__file__).resolve().parents[1] / "queries"


@dataclass(frozen=True)
class SalesLine:
    source_order_id: str
    purchase_date: date
    category: str
    price: Decimal


def csv_rows(path: Path) -> Iterator[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as source:
        yield from csv.DictReader(source)


def read_sample(source_dir: Path, limit: int) -> tuple[list[SalesLine], bool]:
    delivered = {
        row["order_id"]: row["order_purchase_timestamp"]
        for row in csv_rows(source_dir / "olist_orders_dataset.csv")
        if row["order_status"] == "delivered"
    }
    products = {
        row["product_id"]: row["product_category_name"].strip()
        for row in csv_rows(source_dir / "olist_products_dataset.csv")
    }
    translations = {
        row["product_category_name"]: row["product_category_name_english"].strip()
        for row in csv_rows(source_dir / "product_category_name_translation.csv")
    }
    items = sorted(
        (
            row for row in csv_rows(source_dir / "olist_order_items_dataset.csv")
            if row["order_id"] in delivered
        ),
        key=lambda row: (delivered[row["order_id"]], row["order_id"], int(row["order_item_id"])),
    )
    splits_order = 0 < limit < len(items) and items[limit - 1]["order_id"] == items[limit]["order_id"]
    sample = []
    for row in items[:limit] if limit else items:
        order_id = row["order_id"]
        category = products.get(row["product_id"], "")
        category = translations.get(category) or category or "unknown"
        sample.append(SalesLine(
            order_id,
            date.fromisoformat(delivered[order_id][:10]),
            category.replace("_", " ").strip().title(),
            Decimal(row["price"]),
        ))
    return sample, splits_order


def expected_kpis(
    sample: list[SalesLine],
    date_from: date | None,
    date_to: date | None,
    category: str | None,
) -> tuple[int, int, Decimal, Decimal | None]:
    selected = [
        line for line in sample
        if (date_from is None or line.purchase_date >= date_from)
        and (date_to is None or line.purchase_date <= date_to)
        and (category is None or line.category == category)
    ]
    orders = len({line.source_order_id for line in selected})
    revenue = sum((line.price for line in selected), Decimal(0))
    aov = (revenue / orders).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if orders else None
    return orders, len(selected), revenue, aov


def find_multi_date_orders(sample: list[SalesLine]) -> dict[str, list[date]]:
    order_dates: dict[str, set[date]] = {}
    for line in sample:
        order_dates.setdefault(line.source_order_id, set()).add(line.purchase_date)
    return {
        order_id: sorted(dates)
        for order_id, dates in order_dates.items()
        if len(dates) > 1
    }


def expected_categories(
    sample: list[SalesLine],
    date_from: date | None,
    date_to: date | None,
) -> list[str]:
    return sorted({
        line.category
        for line in sample
        if line.category
        and (date_from is None or line.purchase_date >= date_from)
        and (date_to is None or line.purchase_date <= date_to)
    })


def expected_trend(
    sample: list[SalesLine],
    date_from: date | None,
    date_to: date | None,
    category: str | None,
) -> list[tuple[date, int, int, Decimal, Decimal]]:
    selected = [
        line for line in sample
        if (date_from is None or line.purchase_date >= date_from)
        and (date_to is None or line.purchase_date <= date_to)
        and (category is None or line.category == category)
    ]
    by_day: dict[date, list[SalesLine]] = {}
    for line in selected:
        by_day.setdefault(line.purchase_date, []).append(line)
    rows: list[tuple[date, int, int, Decimal, Decimal]] = []
    for day in sorted(by_day):
        lines = by_day[day]
        orders = len({line.source_order_id for line in lines})
        revenue = sum((line.price for line in lines), Decimal(0))
        aov = (revenue / orders).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        rows.append((day, orders, len(lines), revenue, aov))
    return rows


def reconcile_trend_with_summary(
    trend_rows: list[tuple[date, int, int, Decimal, Decimal]],
    summary_row: tuple[int, int, Decimal, Decimal | None],
    label: str = "",
) -> None:
    sum_orders = sum(row[1] for row in trend_rows)
    sum_units = sum(row[2] for row in trend_rows)
    sum_revenue = sum((row[3] for row in trend_rows), Decimal(0))
    period_aov = (
        (sum_revenue / sum_orders).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if sum_orders else None
    )
    computed = (sum_orders, sum_units, sum_revenue, period_aov)
    if computed != summary_row:
        prefix = f"{label}: " if label else ""
        raise RuntimeError(
            f"{prefix}trend/summary mismatch: trend totals {computed}, summary {summary_row}"
        )


def build_test_cases(
    sample: list[SalesLine],
) -> list[tuple[str, date | None, date | None, str | None]]:
    if not sample:
        return []
    first_day = min(line.purchase_date for line in sample)
    last_day = max(line.purchase_date for line in sample)
    category = Counter(line.category for line in sample).most_common(1)[0][0]
    category_days = Counter(line.purchase_date for line in sample if line.category == category)
    category_day = category_days.most_common(1)[0][0]
    empty_day = first_day - timedelta(days=1)
    cases: list[tuple[str, date | None, date | None, str | None]] = [
        ("all", None, None, None),
        ("inclusive range", first_day, last_day, None),
        ("first day", first_day, first_day, None),
        ("end date only", None, first_day, None),
        ("start date only", last_day, None, None),
        ("category", None, None, category),
        ("day and category", category_day, category_day, category),
        ("empty date", empty_day, empty_day, None),
        ("unknown category", None, None, "No matching category % 'sample'"),
    ]
    active_days = sorted({line.purchase_date for line in sample})
    for prev_day, next_day in zip(active_days, active_days[1:]):
        if (next_day - prev_day).days > 1:
            cases.append(("multi-day gap range", prev_day, next_day, None))
            break
    if first_day < last_day:
        cases.append(("inverted range", last_day, first_day, None))
    return cases


def compare_kpis(sample: list[SalesLine]) -> None:
    from core.etl.etl_legacy import pg_connect

    duplicates = find_multi_date_orders(sample)
    if duplicates:
        raise RuntimeError(f"Orders span multiple purchase dates in CSV sample: {duplicates}")

    coverage_query = (QUERY_DIR / "olist_sales_line_coverage.sql").read_text(encoding="utf-8")
    consistency_query = (QUERY_DIR / "olist_sales_order_date_consistency.sql").read_text(encoding="utf-8")
    kpi_query = (QUERY_DIR / "olist_sales_kpis.sql").read_text(encoding="utf-8")
    trend_query = (QUERY_DIR / "olist_sales_trend.sql").read_text(encoding="utf-8")
    categories_query = (QUERY_DIR / "olist_sales_categories.sql").read_text(encoding="utf-8")

    with pg_connect() as conn, conn.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cursor.execute(coverage_query)
        coverage = cursor.fetchone()
        expected_coverage = (len(sample), len(sample), 0, 0, 0, 0)
        if coverage != expected_coverage:
            raise RuntimeError(f"Coverage mismatch: expected {expected_coverage}, got {coverage}")
        print(f"coverage | Gold={coverage[0]} | Olist={coverage[1]} | missing IDs={coverage[5]}")

        cursor.execute(consistency_query, {
            "date_from": None,
            "date_to": None,
            "product_category": None,
        })
        inconsistent = cursor.fetchall()
        if inconsistent:
            raise RuntimeError(f"Order/date consistency violations: {inconsistent}")
        print("order/date consistency | ok")

        first_day = min(line.purchase_date for line in sample)
        empty_day = first_day - timedelta(days=1)
        for cat_label, cat_from, cat_to in (
            ("all", None, None),
            ("first day", first_day, first_day),
            ("empty date", empty_day, empty_day),
        ):
            cursor.execute(
                categories_query,
                {"date_from": cat_from, "date_to": cat_to},
            )
            actual_categories = [row[0] for row in cursor.fetchall()]
            expected_list = expected_categories(sample, cat_from, cat_to)
            if actual_categories != expected_list:
                raise RuntimeError(
                    f"{cat_label}: categories expected {expected_list}, "
                    f"got {actual_categories}"
                )
            print(f"categories | {cat_label} | count={len(actual_categories)}")

        for label, date_from, date_to, category in build_test_cases(sample):
            params = {
                "date_from": date_from,
                "date_to": date_to,
                "product_category": category,
            }

            cursor.execute(kpi_query, params)
            actual = cursor.fetchall()
            expected = expected_kpis(sample, date_from, date_to, category)
            if actual != [expected]:
                raise RuntimeError(f"{label}: kpis expected {expected}, got {actual}")

            cursor.execute(trend_query, params)
            actual_trend = cursor.fetchall()
            expected_trend_rows = expected_trend(sample, date_from, date_to, category)
            if actual_trend != expected_trend_rows:
                raise RuntimeError(
                    f"{label}: trend expected {expected_trend_rows}, got {actual_trend}"
                )

            reconcile_trend_with_summary(actual_trend, actual[0], label=label)

            orders, units, revenue, aov = actual[0]
            gap_suffix = ""
            if date_from is not None and date_to is not None and date_from <= date_to:
                gap_days = (date_to - date_from).days + 1 - len(actual_trend)
                gap_suffix = f" | gap_days={gap_days}"
            print(
                f"{label} | from={date_from} | to={date_to} | category={category} "
                f"| orders={orders} | units={units} | revenue_brl={revenue} | aov_brl={aov} "
                f"| trend_days={len(actual_trend)}{gap_suffix}"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=Path("data/olist/raw"))
    parser.add_argument("--limit", type=int, default=100, help="Item limit used in ETL, or 0 for all rows")
    args = parser.parse_args()
    if args.limit < 0:
        parser.error("--limit must be at least 0")

    sample, splits_order = read_sample(args.source_dir, args.limit)
    if not sample:
        parser.error("no delivered order items in the source CSVs")
    print(f"source | items={len(sample)} | cutoff splits order={splits_order}")
    compare_kpis(sample)


if __name__ == "__main__":
    main()
