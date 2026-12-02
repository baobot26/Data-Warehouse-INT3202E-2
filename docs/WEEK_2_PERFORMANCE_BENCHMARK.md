# Tuần 2: Benchmark Hiệu năng PostgreSQL 16.16 (10.000 dòng)

Tài liệu này khớp cấu trúc với [WEEK_1_BASELINE.md](WEEK_1_BASELINE.md) và [WEEK_2_DATA_CONTRACT.md](WEEK_2_DATA_CONTRACT.md). Số đo thực tế được chạy trên PostgreSQL 16.16 trong Docker Compose ngày 2026-12-02, kèm phân tích nguyên nhân gốc từ `EXPLAIN (ANALYZE, BUFFERS)`.

**Môi trường đo:**

- `PostgreSQL 16.16 on x86_64-pc-linux-musl` (Docker Compose).
- `dw.fact_sales = 10.000` dòng, batch `f6122f5e-3e4e-4778-90a0-08a3e49a2bd4`.
- Sau chuỗi nạp `100 -> 1.000 -> 10.000`, `bronze.orders_raw` và `silver.orders_clean` có `11.100` dòng.
- Thời điểm đo: `2026-12-02T15:57:15+00:00`.

## 1. Bối cảnh & Hiện trạng index trong schema (V1–V7)

Trong [WEEK_1_BASELINE.md](WEEK_1_BASELINE.md#kết-quả-đối-chiếu-tuần-2), truy vấn `coverage` trên mẫu 10.000 dòng ngay sau ETL mất >49 giây, nhưng khi lặp lại bằng `EXPLAIN ANALYZE` chỉ còn 568 ms. Phần này kiểm kê chính xác cấu trúc index hiện tại để phục vụ phân tích nguyên nhân.

### 1.1. Các index join đã có

- **`dw.fact_sales`**:
  - `idx_fact_sales_silver_id` (trên `silver_id`)
  - `idx_fact_sales_date_key` (trên `date_key`)
  - `idx_fact_sales_product_key` (trên `product_key`)
  - `idx_fact_sales_batch_id` (trên `batch_id`)
  - *Ngoài ra:* PK trên `order_id` và các index FK cho `customer_key`, `retailer_key`, `address_key`, `payment_key` (V2).
- **`silver.orders_clean`**:
  - Primary Key trên `silver_id`
  - UNIQUE constraint trên `bronze_id` (tự động tạo B-tree index)
  - `idx_silver_orders_batch` (`batch_id`), `idx_silver_orders_order_id` (`order_id`)
- **`bronze.orders_raw`**:
  - Primary Key trên `bronze_id`
  - `idx_bronze_orders_batch` (`batch_id`)
  - `idx_bronze_orders_order_id` (expression index trên `(payload ->> 'order_id')`)

### 1.2. Những điểm nghẽn tiềm ẩn chưa xử lý

1. **Thiếu lệnh `ANALYZE` cuối ETL:** [etl_legacy.py](../core/etl/etl_legacy.py) (`run_pipeline`) không gọi `ANALYZE` sau khi load Gold; thống kê planner phụ thuộc hoàn toàn vào chu kỳ autovacuum mặc định (`autovacuum_naptime = 60s`).
2. **Thiếu expression index trên `bronze.orders_raw`:** [V7__create_olist_sales_lines_view.sql](../core/db/migration/V7__create_olist_sales_lines_view.sql) lọc bằng `b.payload #>> '{source,dataset}' = 'olist'` và truy vấn KPI lọc `source_order_status = 'delivered'`, nhưng bảng Bronze chưa có index cho các đường dẫn JSONB này.
3. **View giải nén JSONB ở mỗi truy vấn:** `dw.v_olist_sales_lines` join 5 bảng (`fact_sales`, `orders_clean`, `orders_raw`, `dim_date`, `dim_product`) và trích xuất JSONB runtime thay vì đọc từ cột vật lý trên Gold.

## 2. Ba giả thuyết cần kiểm chứng bằng `EXPLAIN (ANALYZE, BUFFERS)`

- **Giả thuyết A — Thống kê planner cũ:** Ngay sau ETL nạp 10.000 dòng, `pg_stat_user_tables.last_autoanalyze` chưa kịp cập nhật. Planner ước lượng sai `Plan Rows` so với `Actual Rows`, chọn Nested Loop kém hiệu quả thay vì Hash Join.
- **Giả thuyết B — Cold buffer reads + giải nén TOAST/JSONB:** Lần đọc đầu ngay sau ETL phải đọc từ đĩa vào shared buffers (`Shared Read Blocks` cao) và giải nén TOAST cho cột `bronze.orders_raw.payload`. Ở lần chạy `warm`, dữ liệu đã nằm trong RAM (`Shared Hit Blocks` chiếm ưu thế).
- **Giả thuyết C — Chi phí join ngược về Bronze & thiếu index lọc:** Ngay cả khi `warm` và sau `ANALYZE`, việc join 5 bảng + đọc JSONB trên `bronze.orders_raw` vẫn chiếm phần lớn thời gian thực thi và buffer I/O.

## 3. Quy trình chạy benchmark 10.000 dòng (Reproducible)

Script benchmark đặt tại [benchmark_olist_queries.py](../core/db/tests/benchmark_olist_queries.py), chạy tách biệt 3 pha (`cold` ngay sau ETL trước khi chạm view, `warm` lặp lại, và `post_analyze` sau `ANALYZE` tường minh) cho đủ `coverage`, `summary`, `trend`, `categories`.

Chạy bằng tài khoản `warehouse_migrator` (chủ sở hữu bảng) để có quyền chạy `ANALYZE` tường minh ở pha 3:

```powershell
if (-not (Test-Path -LiteralPath '.env')) { Copy-Item .env.example .env }
$sampleSize = 10000
$previousLimit = $env:OLIST_LIMIT

try {
    # Bước 1: Nạp 10.000 dòng vào PostgreSQL
    $env:OLIST_LIMIT = "$sampleSize"
    docker compose --profile tools run --rm --build olist-pipeline
    if ($LASTEXITCODE -ne 0) { throw 'ETL 10k không thành công' }

    # Bước 2: Chạy benchmark ngay sau ETL (cold -> warm -> ANALYZE -> post_analyze)
    docker compose --profile tools run --rm `
        -e POSTGRES_USER=warehouse_migrator `
        -e POSTGRES_PASSWORD=$env:POSTGRES_MIGRATOR_PASSWORD `
        olist-pipeline `
        python -m core.db.tests.benchmark_olist_queries `
        --runs 3 --analyze `
        --md-out /data/benchmark_10k.md `
        --json-out /data/benchmark_10k.json
    if ($LASTEXITCODE -ne 0) { throw 'Benchmark thất bại' }
} finally {
    $env:OLIST_LIMIT = $previousLimit
}
```

## 4. Số đo thực tế trên PostgreSQL 16.16

> **Trạng thái: Đã chạy trên PostgreSQL 16.16 (Docker Compose), lúc `2026-12-02T15:57:15+00:00`.**

### 4.1. Bảng thống kê số đo từng truy vấn

Ghi chú: `cold` = run 1; `warm` = trung bình run 2–3; `post_analyze` = trung bình run 1–3. Cột Execution ghi `avg (min–max)` theo đơn vị ms (dấu `.` là thập phân).

| Truy vấn | Pha | Planning (ms) | Execution (ms) | Shared Hits | Shared Reads | Est/Actual Rows | Scan & Join Nodes |
| :--- | :--- | ---: | ---: | ---: | ---: | --- | :--- |
| `coverage` | `cold` | `5.445` | `90.238` | `110,505` | `0` | `1/1` | `Nested Loop, Seq Scan, Index Scan, Index Only Scan` |
| `coverage` | `warm` | `avg 6.755` | `209.576 (206.233–212.919)` | `110,505` | `0` | `1/1` | `Nested Loop, Seq Scan, Index Scan, Index Only Scan` |
| `coverage` | `post_analyze` | `avg 2.833` | `174.256 (111.769–294.963)` | `110,505` | `0` | `1/1` | `Nested Loop, Seq Scan, Index Scan, Index Only Scan` |
| `summary_all` | `cold` | `2.096` | `258.204` | `100,406` | `0` | `1/1` | `Subquery Scan, Nested Loop, Seq Scan, Index Scan, Index Only Scan` |
| `summary_all` | `warm` | `avg 2.877` | `398.401 (278.220–518.581)` | `100,406` | `0` | `1/1` | `Subquery Scan, Nested Loop, Seq Scan, Index Scan, Index Only Scan` |
| `summary_all` | `post_analyze` | `avg 2.419` | `444.156 (320.120–525.757)` | `100,406` | `0` | `1/1` | `Subquery Scan, Nested Loop, Seq Scan, Index Scan, Index Only Scan` |
| `trend_all` | `cold` | `1.866` | `897.874` | `90,411` | `0` | `1/138` | `Subquery Scan, Nested Loop, Index Scan, Seq Scan, Index Only Scan` |
| `trend_all` | `warm` | `avg 1.714` | `1134.944 (952.202–1317.686)` | `90,408` | `0` | `1/138` | `Subquery Scan, Nested Loop, Index Scan, Seq Scan, Index Only Scan` |
| `trend_all` | `post_analyze` | `avg 3.175` | `2094.400 (1456.960–2523.083)` | `90,408` | `0` | `1/138` | `Subquery Scan, Nested Loop, Index Scan, Seq Scan, Index Only Scan` |
| `categories_all` | `cold` | `2.045` | `418.145` | `107,720` | `0` | `1/67` | `Nested Loop, Seq Scan, Index Scan` |
| `categories_all` | `warm` | `avg 1.649` | `259.851 (191.936–327.765)` | `107,720` | `0` | `1/67` | `Nested Loop, Seq Scan, Index Scan` |
| `categories_all` | `post_analyze` | `avg 2.159` | `401.251 (244.314–578.654)` | `107,720` | `0` | `1/67` | `Nested Loop, Seq Scan, Index Scan` |
| `summary_filtered` | `warm` | `avg 2.530` | `211.421 (205.191–217.651)` | `107,720` | `0` | `1/1` | `Subquery Scan, Nested Loop, Seq Scan, Index Scan` |
| `summary_filtered` | `post_analyze` | `avg 3.857` | `518.859 (402.763–712.339)` | `107,720` | `0` | `1/1` | `Subquery Scan, Nested Loop, Seq Scan, Index Scan` |
| `trend_filtered` | `warm` | `avg 1.678` | `922.245 (903.474–941.015)` | `97,722` | `0` | `1/132` | `Subquery Scan, Nested Loop, Index Scan, Seq Scan` |
| `trend_filtered` | `post_analyze` | `avg 4.725` | `1194.886 (1007.693–1472.576)` | `97,722` | `0` | `1/132` | `Subquery Scan, Nested Loop, Index Scan, Seq Scan` |

### 4.2. Bảng kích thước & thống kê `pg_stat_user_tables`

| Bảng | Kích thước | `n_live_tup` | `last_autoanalyze` (Trước) | `last_analyze` (Sau) | Seq Scans (Trước → Sau) | Idx Scans (Trước → Sau) |
| :--- | ---: | ---: | :--- | :--- | ---: | ---: |
| `bronze.orders_raw` | 19 MB | `11,100` | `2026-12-02 15:56` | `2026-12-02 15:57` | `29 → 48` | `24,742 → 24,780` |
| `silver.orders_clean` | 7,112 kB | `11,100` | `2026-12-02 15:57` | `2026-12-02 15:57` | `8 → 8` | `38,027 → 248,965` |
| `dw.fact_sales` | 4,056 kB | `10,000` | `2026-12-02 15:57` | `2026-12-02 15:57` | `44 → 44` | `25,633 → 236,613` |
| `dw.dim_product` | 1,168 kB | `4,752` | `2026-12-02 15:57` | `2026-12-02 15:57` | `8 → 8` | `26,961 → 216,999` |
| `dw.dim_date` | 40 kB | `138` | `2026-12-02 15:57` | `2026-12-02 15:57` | `4,003 → 104,003` | `19,445 → 59,458` |

### 4.3. Phân tích nguyên nhân gốc từ `EXPLAIN (ANALYZE, BUFFERS)` (2026-12-02)

**Bác bỏ giả thuyết A & B là nguyên nhân gốc:**

- `Shared Reads = 0` trên mọi truy vấn benchmark — dữ liệu đã nằm trong buffer pool, nên cold disk read không phải nguyên nhân chính.
- Chạy `ANALYZE` tường minh **không cải thiện tốc độ**; `trend_all` vẫn ở mức `1,457–2,523 ms`, thậm chí `4,251 ms` khi chạy riêng kèm `EXPLAIN (ANALYZE, BUFFERS)`.

**Xác nhận nguyên nhân gốc — Cardinality misestimation 11.100× do JSONB không có thống kê + `Materialize` tràn `temp` disk:**

1. PostgreSQL `ANALYZE` **không thu thập thống kê** cho các biểu thức đường dẫn JSONB chưa đánh index:
   - `payload #>> '{source,dataset}'`
   - `payload #>> '{source,source_order_status}'`
   - `payload #>> '{source,source_order_id}'`
2. Planner ước lượng sai nghiêm trọng số dòng trả về từ `bronze.orders_raw`:
   - Trong `trend_all`: `Seq Scan on bronze.orders_raw` ước lượng **`rows=1`** trong khi thực tế **`rows=11,100`** — sai lệch **11.100×**.
   - Trong `coverage`: ước lượng **`rows=56`** so với thực tế **`rows=11,100`** — sai lệch **198×**.
3. Vì tin rằng chỉ có 1 dòng từ Bronze, planner chọn kế hoạch **Nested Loop 5 bảng** thay vì **Hash Join**:
   - Với `trend_all`: `Materialize` 10.000 dòng mang theo cột `payload` rộng `1.456 byte`, lặp qua 138 ngày (`loops=138`), sinh ra **`1,370,000` `Rows Removed by Join Filter`**; tràn `work_mem` ra đĩa tạm với **`temp read=249,340 written=1,820`** (~**1,99 GB** đọc temp disk chỉ cho 10.000 dòng) và **`90,414` shared hits**.
   - Với `coverage`: `Nested Loop` 5 bảng lặp 11.100 lần qua `silver.orders_clean` (33.300 hits), `dw.fact_sales` (32.200 hits), `dw.dim_date` (20.000 hits), `dw.dim_product` (22.686 hits) → tổng **`110,418` shared hits** (~883 MB buffer accesses) cho chỉ 10.000 dòng.
4. Ngoài ra, mỗi lần nạp lại ETL làm tăng số dòng lịch sử trong `bronze.orders_raw` và `silver.orders_clean` (`11,100 > 10,000`), khiến chi phí quét Bronze phình dần theo số lần chạy batch.

## 5. Kết luận & quyết định: CHỌN KỊCH BẢN 2 — TẠO MIGRATION V8

### Căn cứ quyết định

- `summary_all` đạt `398–444 ms` ở pha `warm`/`post_analyze`.
- `trend_all` đạt `1,135–2,094 ms`, đỉnh `4,251 ms`.
- Cả hai vượt xa ngưỡng `200–300 ms` ngay ở mốc 10.000 dòng; khi lên đủ ~110.000 dòng sẽ có nguy cơ timeout và tràn temp disk.
- `EXPLAIN (ANALYZE, BUFFERS)` chứng minh `ANALYZE` thường không sửa được lỗi cardinality trên biểu thức JSONB.

### Đề xuất Migration V8 (Phương án 2 — Đưa thuộc tính nguồn lên Gold `dw.fact_sales`)

1. **Bổ sung cột nguồn vào Gold:** thêm `source_dataset`, `source_order_id`, `source_order_item_id`, `source_order_status` trực tiếp vào `dw.fact_sales`.
   - Backfill từ lineage Bronze/Silver hiện có trong V8.
   - Cập nhật [etl_legacy.py](../core/etl/etl_legacy.py) để ghi thẳng các cột này khi load Gold.
   - Thêm index lọc nếu số đo sau V8 cho thấy cần.
2. **Đơn giản hóa view báo cáo:** cập nhật `dw.v_olist_sales_lines` chỉ join 3 bảng Gold (`dw.fact_sales`, `dw.dim_date`, `dw.dim_product`), loại bỏ hoàn toàn join ngược Bronze/Silver và loại bỏ trích xuất JSONB lúc đọc API.
3. **Kỳ vọng sau V8:**
   - Loại bỏ hoàn toàn `temp read` (`0`).
   - Giảm `Shared Hits` từ ~100.000 xuống vài trăm.
   - Đưa `summary` và `trend` về mức `< 20–50 ms` trên 10.000 dòng và mở rộng ổn định lên 110.000 dòng.

## 6. Kết quả thực tế sau Migration V8 (Trước vs Sau trên 10.000 dòng)

Migration [V8__materialize_source_lineage_on_fact_sales.sql](../core/db/migration/V8__materialize_source_lineage_on_fact_sales.sql) đã được áp dụng trực tiếp trên database 10.000 dòng (`UPDATE 10000`). [etl_legacy.py](../core/etl/etl_legacy.py) đã được cập nhật và chạy lại với `OLIST_LIMIT=10000`; `check_olist_sales_kpis.py --limit 10000` đạt 100% (11/11 trường hợp lọc, 67 danh mục, 8.803 đơn, 1.264.382,37 BRL, AOV 143,63 BRL); `check_warehouse_api_privileges.sql` trả về `warehouse_api_least_privilege_ok`; toàn bộ 13 unit/contract test đều đạt.

**Before V8 vs After V8 — 10.000 dòng, `PostgreSQL 16.16`:**

| Truy vấn (pha) | Trước V8 | Sau V8 | Mức cải thiện |
| :--- | ---: | ---: | ---: |
| `trend_all` (`post_analyze` avg) | `2094.4 ms` *(đỉnh `4251.1 ms`)* | **`82.8 ms`** *(min `73.7 ms`)* | **25.3× nhanh hơn** (đỉnh **51×**) |
| `trend_filtered` (`warm` avg) | `922.2 ms` *(post_analyze `1194.9 ms`)* | **`24.9 ms`** *(min `18.6 ms`)* | **37×–48× nhanh hơn** |
| `summary_all` (`post_analyze` avg) | `444.2 ms` | **`128.6 ms`** *(warm min `112.8 ms`)* | **3.5× nhanh hơn** |
| `summary_filtered` (`warm` avg) | `211.4 ms` *(post_analyze `518.9 ms`)* | **`21.1 ms`** *(post_analyze `32.2 ms`)* | **10×–16× nhanh hơn** |
| `categories_all` (`post_analyze` avg) | `401.3 ms` | **`40.8 ms`** *(warm min `35.2 ms`)* | **9.8× nhanh hơn** |
| `coverage` (`post_analyze` avg) | `174.3 ms` *(đỉnh `651.6 ms`)* | **`42.2 ms`** *(min `36.6 ms`)* | **4.1× nhanh hơn** |
| `Shared Hits` (`summary`/`trend`) | `90,408–107,720` | **`619`** | **giảm 99,3%** (~146×–174×) |
| `Shared Hits` (`categories`) | `107,720` | **`193`** | **giảm 99,8%** (~558×) |
| `Temp Reads` (`trend_all`) | `249,340` (~1,99 GB) | **`0`** | **loại bỏ 100%** |
| `Est/Actual Rows` (`trend_all`, `categories_all`) | `1/138`, `1/67` | **`138/138`**, **`67/67`** | **chính xác 100%**, chuyển hoàn toàn sang `Hash Join`, **0 lần chạm** `bronze.orders_raw` và `silver.orders_clean` dù Bronze đã tăng lên 21.100 dòng |
