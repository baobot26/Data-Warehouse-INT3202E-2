WITH olist_coverage AS (
    SELECT
        COUNT(*) AS olist_rows,
        COUNT(*) FILTER (WHERE source_order_id IS NULL) AS missing_source_order_id_rows,
        COUNT(*) FILTER (WHERE source_order_item_id IS NULL) AS missing_source_order_item_id_rows,
        COUNT(*) FILTER (
            WHERE source_order_id IS NULL OR source_order_item_id IS NULL
        ) AS missing_any_source_id_rows
    FROM dw.v_olist_sales_lines
), gold_total AS (
    SELECT COUNT(*) AS gold_rows
    FROM dw.fact_sales
)
SELECT
    gold.gold_rows,
    olist.olist_rows,
    gold.gold_rows - olist.olist_rows AS gold_rows_outside_olist_view,
    olist.missing_source_order_id_rows,
    olist.missing_source_order_item_id_rows,
    olist.missing_any_source_id_rows
FROM olist_coverage olist
CROSS JOIN gold_total gold;
