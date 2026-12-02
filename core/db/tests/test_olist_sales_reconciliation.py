"""Reconciliation tests for the Olist sales KPI / trend query pair."""

import re
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from core.db.tests.check_olist_sales_kpis import (
    QUERY_DIR,
    SalesLine,
    build_test_cases,
    expected_categories,
    expected_kpis,
    expected_trend,
    find_multi_date_orders,
    read_sample,
    reconcile_trend_with_summary,
)


class TestOlistSalesReconciliation(unittest.TestCase):
    def test_fixture_multi_item_same_day_and_gap_day(self):
        day1 = date(2023, 1, 1)
        gap_day = date(2023, 1, 2)
        day3 = date(2023, 1, 3)
        sample = [
            SalesLine("O1", day1, "Electronics", Decimal("10.00")),
            SalesLine("O1", day1, "Electronics", Decimal("20.00")),  # multi-item order
            SalesLine("O2", day1, "Electronics", Decimal("30.00")),  # 2nd order same day
            SalesLine("O3", day3, "Furniture", Decimal("50.00")),
        ]

        self.assertEqual(
            expected_kpis(sample, None, None, None),
            (3, 4, Decimal("110.00"), Decimal("36.67")),
        )
        self.assertEqual(
            expected_trend(sample, None, None, None),
            [
                (day1, 2, 3, Decimal("60.00"), Decimal("30.00")),
                (day3, 1, 1, Decimal("50.00"), Decimal("50.00")),
            ],
        )
        self.assertEqual(
            expected_kpis(sample, day1, day1, None),
            (2, 3, Decimal("60.00"), Decimal("30.00")),
        )
        self.assertEqual(
            expected_kpis(sample, None, None, "Electronics"),
            (2, 3, Decimal("60.00"), Decimal("30.00")),
        )
        self.assertEqual(expected_trend(sample, gap_day, gap_day, None), [])
        self.assertEqual(
            expected_kpis(sample, gap_day, gap_day, None),
            (0, 0, Decimal("0"), None),
        )
        self.assertEqual(
            expected_kpis(sample, None, None, "Unknown Category"),
            (0, 0, Decimal("0"), None),
        )

        cases = [
            (None, None, None),          # full range
            (day1, day1, None),          # single day
            (None, None, "Electronics"), # category filter
            (day3, day3, None),          # single day away from multi-order day
            (gap_day, gap_day, None),    # empty date range
            (None, None, "Unknown Category"),
        ]
        for date_from, date_to, category in cases:
            with self.subTest(date_from=date_from, date_to=date_to, category=category):
                trend = expected_trend(sample, date_from, date_to, category)
                summary = expected_kpis(sample, date_from, date_to, category)
                reconcile_trend_with_summary(trend, summary)

    def test_expected_categories_filtering(self):
        day1 = date(2023, 1, 1)
        gap_day = date(2023, 1, 2)
        day3 = date(2023, 1, 3)
        sample = [
            SalesLine("O1", day1, "Electronics", Decimal("10.00")),
            SalesLine("O2", day1, "Furniture", Decimal("20.00")),
            SalesLine("O3", day1, "Electronics", Decimal("30.00")),  # duplicate category
            SalesLine("O4", day3, "Watches Gifts", Decimal("40.00")),
            SalesLine("O5", day3, "Electronics", Decimal("50.00")),  # duplicate across days
        ]

        # Full range returns sorted, distinct categories.
        self.assertEqual(
            expected_categories(sample, None, None),
            ["Electronics", "Furniture", "Watches Gifts"],
        )

        # Single-day ranges return only that day's categories, still sorted/distinct.
        self.assertEqual(
            expected_categories(sample, day1, day1),
            ["Electronics", "Furniture"],
        )
        self.assertEqual(
            expected_categories(sample, day3, day3),
            ["Electronics", "Watches Gifts"],
        )

        # Gap day and inverted bounds both produce an empty list.
        self.assertEqual(expected_categories(sample, gap_day, gap_day), [])
        self.assertEqual(expected_categories(sample, day3, day1), [])

    def test_period_aov_uses_totals_not_mean_of_daily_aovs(self):
        day1 = date(2023, 1, 1)
        day2 = date(2023, 1, 2)
        sample = [SalesLine("A", day1, "X", Decimal("100.00"))]
        sample += [
            SalesLine(f"B{i}", day2, "X", Decimal("10.00")) for i in range(9)
        ]

        _, _, _, aov = expected_kpis(sample, None, None, None)
        self.assertEqual(aov, Decimal("19.00"))
        self.assertNotEqual(aov, Decimal("55.00"))  # not the mean of daily AOVs

        trend = expected_trend(sample, None, None, None)
        self.assertEqual(
            trend,
            [
                (day1, 1, 1, Decimal("100.00"), Decimal("100.00")),
                (day2, 9, 9, Decimal("90.00"), Decimal("10.00")),
            ],
        )

        # Total-based AOV reconciles.
        reconcile_trend_with_summary(
            trend, (10, 10, Decimal("190.00"), Decimal("19.00"))
        )
        # Simplified "average of daily AOVs" must be rejected.
        with self.assertRaises(RuntimeError):
            reconcile_trend_with_summary(
                trend, (10, 10, Decimal("190.00"), Decimal("55.00"))
            )

    def test_find_multi_date_orders_detects_violation(self):
        day1 = date(2023, 1, 1)
        day2 = date(2023, 1, 2)

        valid = [
            SalesLine("A", day1, "X", Decimal("10.00")),
            SalesLine("B", day2, "X", Decimal("20.00")),
        ]
        self.assertEqual(find_multi_date_orders(valid), {})

        invalid = [
            SalesLine("A", day1, "X", Decimal("10.00")),
            SalesLine("A", day2, "X", Decimal("20.00")),
            SalesLine("B", day2, "X", Decimal("30.00")),
        ]
        self.assertEqual(find_multi_date_orders(invalid), {"A": [day1, day2]})

    def test_reconcile_trend_with_summary_raises_on_mismatch(self):
        day1 = date(2023, 1, 1)
        sample = [SalesLine("A", day1, "X", Decimal("10.00"))]
        trend = expected_trend(sample, None, None, None)

        # Sanity: the correctly-summarised totals pass.
        reconcile_trend_with_summary(
            trend, (1, 1, Decimal("10.00"), Decimal("10.00"))
        )

        mismatched = [
            (2, 1, Decimal("10.00"), Decimal("10.00")),  # orders
            (1, 2, Decimal("10.00"), Decimal("10.00")),  # units
            (1, 1, Decimal("20.00"), Decimal("20.00")),  # revenue
            (1, 1, Decimal("10.00"), Decimal("99.00")),  # AOV
        ]
        for summary in mismatched:
            with self.subTest(summary=summary):
                with self.assertRaises(RuntimeError):
                    reconcile_trend_with_summary(trend, summary)

    def test_sql_contract_parity(self):
        for name in (
            "olist_sales_kpis.sql",
            "olist_sales_trend.sql",
            "olist_sales_order_date_consistency.sql",
        ):
            with self.subTest(sql=name):
                sql = (QUERY_DIR / name).read_text(encoding="utf-8")

                params = set(re.findall(r"%\((\w+)\)s", sql))
                self.assertEqual(
                    params, {"date_from", "date_to", "product_category"}
                )

                self.assertIn("dw.v_olist_sales_lines", sql)
                self.assertIn("source_order_status = 'delivered'", sql)
                self.assertIn("source_order_id IS NOT NULL", sql)

                # Inclusive bounds against the supplied filters.
                self.assertRegex(sql, r">=\s*(?:\w+\.)?date_from")
                self.assertRegex(sql, r"<=\s*(?:\w+\.)?date_to")

        trend_sql = (QUERY_DIR / "olist_sales_trend.sql").read_text(encoding="utf-8")
        self.assertRegex(trend_sql, r"ORDER\s+BY[^;]*purchase_date\s+ASC")
        self.assertNotIn("generate_series", trend_sql.lower())

    def test_real_csv_samples_100_and_1000_reconcile(self):
        source_dir = Path("data/olist/raw")
        if not (source_dir / "olist_orders_dataset.csv").exists():
            self.skipTest(f"CSV fixture not available at {source_dir}")

        for limit in (100, 1000):
            with self.subTest(limit=limit):
                sample, _splits = read_sample(source_dir, limit)
                self.assertEqual(
                    find_multi_date_orders(sample),
                    {},
                    f"multi-date orders detected at limit={limit}",
                )

                cases = build_test_cases(sample)
                for label, date_from, date_to, category in cases:
                    with self.subTest(limit=limit, case=label):
                        trend = expected_trend(sample, date_from, date_to, category)
                        summary = expected_kpis(sample, date_from, date_to, category)
                        reconcile_trend_with_summary(trend, summary)

                if limit != 100:
                    continue

                self.assertEqual(
                    expected_kpis(sample, None, None, None),
                    (83, 100, Decimal("13074.86"), Decimal("157.53")),
                )

                categories = expected_categories(sample, None, None)
                self.assertEqual(len(categories), 23)
                self.assertEqual(categories[0], "Air Conditioning")
                self.assertEqual(categories[-1], "Watches Gifts")

                first_day = min(line.purchase_date for line in sample)
                empty_day = first_day - timedelta(days=1)
                self.assertEqual(
                    expected_categories(sample, empty_day, empty_day), []
                )

                gap_case = None
                for case in cases:
                    if case[0] == "multi-day gap range":
                        gap_case = case
                        break
                self.assertIsNotNone(gap_case, "'multi-day gap range' case is missing")

                _, df, dt, cat = gap_case
                self.assertIsNotNone(df)
                self.assertIsNotNone(dt)
                trend = expected_trend(sample, df, dt, cat)
                span_days = (dt - df).days + 1
                self.assertGreater(
                    span_days,
                    len(trend),
                    "multi-day gap range must contain at least one gap day",
                )

    def test_categories_sql_contract(self):
        sql = (QUERY_DIR / "olist_sales_categories.sql").read_text(encoding="utf-8")

        params = set(re.findall(r"%\((\w+)\)s", sql))
        self.assertEqual(params, {"date_from", "date_to"})

        self.assertIn("dw.v_olist_sales_lines", sql)
        self.assertIn("source_order_status = 'delivered'", sql)
        self.assertIn("source_order_id IS NOT NULL", sql)

        # Inclusive bounds against the supplied filters.
        self.assertRegex(sql, r">=\s*(?:\w+\.)?date_from")
        self.assertRegex(sql, r"<=\s*(?:\w+\.)?date_to")

        # Distinct category projection sorted ascending for the filter dropdown.
        self.assertRegex(sql, r"SELECT\s+DISTINCT\s+(?:\w+\.)?product_category")
        self.assertRegex(sql, r"ORDER\s+BY[^;]*product_category\s+ASC")

    def test_warehouse_api_privilege_guardrails(self):
        repo_root = Path(__file__).resolve().parents[3]

        configure_sql = (
            repo_root / "core/db/roles/configure_warehouse.sql"
        ).read_text(encoding="utf-8")

        # Lock down every schema/table the API could otherwise reach.
        self.assertRegex(
            configure_sql,
            r"REVOKE\s+ALL\s+ON\s+ALL\s+TABLES\s+IN\s+SCHEMA[^;]*FROM\s+warehouse_api",
        )
        self.assertRegex(
            configure_sql,
            r"REVOKE\s+ALL\s+ON\s+SCHEMA[^;]*FROM\s+warehouse_api",
        )

        # Grant only the read surface the dashboard needs.
        self.assertRegex(
            configure_sql,
            r"GRANT\s+SELECT\s+ON\s+TABLE\s+dw\.v_olist_sales_lines\s+TO\s+warehouse_api",
        )

        privileges_sql = (
            repo_root / "core/db/tests/check_warehouse_api_privileges.sql"
        ).read_text(encoding="utf-8")
        self.assertIn("current_user = 'warehouse_api'", privileges_sql)

        # The view must be readable; every other relation must be denied.
        self.assertIn("dw.v_olist_sales_lines", privileges_sql)
        self.assertIn("insufficient_privilege", privileges_sql)

        for relation in (
            "bronze.orders_raw",
            "silver.orders_clean",
            "dw.fact_sales",
            "etl.batch_run",
            "dq.check_results",
        ):
            with self.subTest(relation=relation):
                self.assertIn(relation, privileges_sql)

        self.assertRegex(privileges_sql, r"INSERT\s+INTO\s+dw\.fact_sales")

        workflow = (
            repo_root / ".github/workflows/flyway-ci.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("check_warehouse_api_privileges.sql", workflow)
        self.assertRegex(workflow, r"-U\s+warehouse_api")

    def test_v8_migration_gold_view_contract(self):
        repo_root = Path(__file__).resolve().parents[3]
        migration_name = "V8__materialize_source_lineage_on_fact_sales.sql"
        migration_path = repo_root / "core/db/migration" / migration_name

        self.assertTrue(
            migration_path.is_file(),
            f"missing V8 migration: {migration_path}",
        )
        sql = migration_path.read_text(encoding="utf-8")
        sql_lower = sql.lower()

        # The materialized fact gains explicit lineage back to the source rows.
        alter_blocks = re.findall(
            r"alter\s+table\s+dw\.fact_sales\b[\s\S]*?;",
            sql_lower,
        )
        self.assertTrue(alter_blocks, "V8 must ALTER dw.fact_sales")

        alter_sql = "\n".join(alter_blocks)
        for column in (
            "source_dataset",
            "source_order_id",
            "source_order_item_id",
            "source_order_status",
        ):
            with self.subTest(column=column):
                self.assertIn(column, alter_sql)

        # Existing rows are backfilled from the silver/bronze source of truth.
        update_blocks = re.findall(
            r"update\s+dw\.fact_sales\b[\s\S]*?;",
            sql_lower,
        )
        self.assertTrue(update_blocks, "V8 must backfill dw.fact_sales")
        self.assertTrue(
            any(
                "silver.orders_clean" in block and "bronze.orders_raw" in block
                for block in update_blocks
            ),
            "backfill UPDATE dw.fact_sales must reference silver.orders_clean "
            "and bronze.orders_raw",
        )

        # The gold view is redefined to read only from the materialized fact.
        view_match = re.search(
            r"create\s+or\s+replace\s+view\s+dw\.v_olist_sales_lines\s+as\b",
            sql_lower,
        )
        self.assertIsNotNone(
            view_match,
            "V8 must redefine CREATE OR REPLACE VIEW dw.v_olist_sales_lines AS",
        )

        view_sql = sql_lower[view_match.start():]
        self.assertIn("dw.fact_sales", view_sql)
        self.assertIn("dw.dim_date", view_sql)
        self.assertIn("dw.dim_product", view_sql)
        self.assertRegex(view_sql, r"source_dataset\s*=\s*'olist'")
        self.assertNotIn("bronze.orders_raw", view_sql)
        self.assertNotIn("silver.orders_clean", view_sql)

        # Compose applies V8 as part of database initialization.
        compose = (repo_root / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertRegex(
            compose,
            rf"{re.escape(migration_name)}[\s\S]{{0,400}}/docker-entrypoint-initdb\.d/"
            rf"|/docker-entrypoint-initdb\.d/[\s\S]{{0,400}}{re.escape(migration_name)}",
        )

    def test_legacy_flyway_baseline_scripts_contract(self):
        repo_root = Path(__file__).resolve().parents[3]

        # 1. adopt_ownership.sql must exist and transfer schema ownership to
        #    warehouse_migrator via a dynamic \gexec, while staying compatible
        #    with V1-V6 init.sql databases that predate dw.v_olist_sales_lines.
        adopt_path = repo_root / "core/db/roles/adopt_ownership.sql"
        self.assertTrue(
            adopt_path.is_file(),
            f"missing ownership adoption script: {adopt_path}",
        )
        adopt_sql = adopt_path.read_text(encoding="utf-8")
        adopt_lower = adopt_sql.lower()

        for schema in ("bronze", "silver", "dw", "etl", "dq"):
            with self.subTest(schema=schema):
                self.assertRegex(
                    adopt_lower,
                    rf"alter\s+schema\s+{schema}\s+owner\s+to\s+warehouse_migrator",
                )

        self.assertIn("\\gexec", adopt_sql)
        self.assertNotIn(
            "dw.v_olist_sales_lines",
            adopt_lower,
            "adopt_ownership.sql must not reference dw.v_olist_sales_lines so "
            "it runs on V1-V6 init.sql databases before V7 is applied",
        )

        # 2. check_legacy_baseline_state.sql must exist and probe the flyway
        #    history, the V7+ gold view, and the source lineage columns used to
        #    recommend a baseline version.
        check_path = repo_root / "core/db/roles/check_legacy_baseline_state.sql"
        self.assertTrue(
            check_path.is_file(),
            f"missing legacy baseline statecheck script: {check_path}",
        )
        check_sql = check_path.read_text(encoding="utf-8")
        check_lower = check_sql.lower()

        for needle in (
            "flyway_schema_history",
            "dw.v_olist_sales_lines",
            "source_dataset",
            "recommended_baseline_version",
        ):
            with self.subTest(needle=needle):
                self.assertIn(needle, check_lower)

        # 3. The legacy baseline runbook must exist and walk operators through
        #    the full set of role/baseline helper scripts.
        runbook_path = repo_root / "docs/FLYWAY_LEGACY_BASELINE.md"
        self.assertTrue(
            runbook_path.is_file(),
            f"missing legacy baseline runbook: {runbook_path}",
        )
        runbook = runbook_path.read_text(encoding="utf-8")
        for script in (
            "adopt_ownership.sql",
            "check_legacy_baseline_state.sql",
            "configure_warehouse.sql",
            "check_warehouse_api_privileges.sql",
        ):
            with self.subTest(script=script):
                self.assertIn(script, runbook)


if __name__ == "__main__":
    unittest.main()
