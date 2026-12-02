# Tuần 1 · Baseline Olist và định nghĩa KPI

## Mẫu dữ liệu đối chiếu

Olist công bố bộ dữ liệu trên Kaggle với giấy phép CC BY-NC-SA 4.0. Dùng đường dẫn này để ghi công trong README và bản demo. [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce)

Mẫu gồm 100 dòng mặt hàng đầu tiên của các đơn `delivered`, sắp theo `order_purchase_timestamp`, `order_id` và `order_item_id`, giống thứ tự của importer. Phép tính dưới đây đọc trực tiếp `olist_orders_dataset.csv` và `olist_order_items_dataset.csv`, dùng giá kiểu decimal. Khoảng ngày mua của mẫu là **15/09/2016–05/10/2016**.

| Chỉ số | Kỳ vọng tính từ CSV | Đối chiếu PostgreSQL |
| --- | ---: | ---: |
| Dòng mặt hàng | 100 | 100 |
| Đơn Olist gốc | 83 | 83 |
| Doanh thu hàng hóa | 13.074,86 BRL | 13.074,86 BRL |
| Giá trị đơn trung bình | 157,53 BRL | 157,53 BRL |

Mẫu CSV có 10 đơn gồm nhiều mặt hàng. Giới hạn 100 dòng của mẫu này không cắt giữa một đơn. Với các giới hạn khác, tổng tiền và AOV có thể phản ánh phần đơn đã được chọn.

## Kết quả chạy baseline ngày 01/12/2026

- Batch `455413c2-c79c-4681-a09e-76ab4f7450aa` thành công trên Docker Compose, với MongoDB 7.0 và PostgreSQL 16.16. Snapshot mẫu chạy trên stack riêng, dùng database trống.
- Bronze đọc 100 bản ghi, Silver nhận 100 và loại 0, Gold nạp 100. Cả 100 dòng Gold truy được tới đơn Olist gốc với trạng thái `delivered`.
- Cả 15 kiểm tra chất lượng đều đạt. Ba truy vấn SCD2 có sẵn cũng không trả dòng vi phạm trên mẫu này.
- `etl.batch_run` ghi 1,069 giây từ lúc ETL bắt đầu đến lúc hoàn tất và ghi kết quả kiểm tra chất lượng. Thời gian này tính riêng ETL PostgreSQL, sau khi CSV đã được import vào MongoDB.

## Luồng và định danh dữ liệu

1. [Importer](../core/etl/import_olist_to_mongo.py) ghép đơn, mặt hàng, khách hàng, sản phẩm, người bán và bản ghi thanh toán đầu tiên của mỗi đơn. Mặc định importer chỉ chọn trạng thái `delivered`. Bản ghi MongoDB giữ `source.source_order_id`, `source.source_order_item_id` và `source.source_order_status`.
2. ETL lưu payload MongoDB trong `bronze.orders_raw`, chuẩn hóa dòng hợp lệ vào `silver.orders_clean`, ghi dòng bị loại vào `silver.orders_rejected` rồi upsert vào `dw.fact_sales`.
3. Với Olist, mỗi dòng `dw.fact_sales` là một dòng mặt hàng. Khóa `dw.fact_sales.order_id` là khóa tổng hợp của dòng hàng dù tên cột là `order_id`. Có thể lấy ID đơn gốc qua `fact_sales.silver_id → orders_clean.bronze_id → orders_raw.payload.source.source_order_id`.
4. ETL ghi trạng thái và số dòng trong `etl.batch_run`, còn kết quả từng quy tắc chất lượng nằm trong `dq.check_results`.

## Định nghĩa KPI cho bản đầu

| Chỉ số | Quy tắc tính |
| --- | --- |
| Doanh thu hàng hóa | `SUM((price - discount + tax) * quantity)` theo BRL. Importer hiện gán `discount = 0`, `tax = 0` và `quantity = 1` cho mỗi dòng Olist. Giá trị vận chuyển và số tiền thanh toán không thuộc chỉ số này. |
| Số đơn | `COUNT(DISTINCT source_order_id)` trong phạm vi lọc. Chỉ đếm dòng Olist có ID nguồn. Dòng thiếu ID nguồn được báo riêng để kiểm tra coverage. |
| Số mặt hàng | `SUM(quantity)` trong cùng tập dòng hợp lệ. |
| Giá trị đơn trung bình (AOV) | Doanh thu hàng hóa chia cho số đơn gốc trong cùng phạm vi lọc, làm tròn hai chữ số khi hiển thị. Trả giá trị trống khi không có đơn. |
| Ngày nghiệp vụ | Ngày mua từ `dw.dim_date.full_date`. Khoảng ngày bao gồm cả ngày đầu và cuối. |

Dashboard bản đầu dùng đơn `delivered` để khớp mặc định của importer. Với bộ lọc danh mục, doanh thu chỉ cộng mặt hàng thuộc danh mục được chọn và số đơn là số đơn có ít nhất một mặt hàng thuộc nhóm đó. Một đơn có thể xuất hiện trong nhiều nhóm, vì vậy tổng số đơn theo nhóm có thể lớn hơn số đơn chung.

Truy vấn của [dashboard cũ](../core/dashboard/app.py) dùng `COUNT(*)` cho số đơn và lấy trung bình theo dòng hàng. Khi chạy logic dashboard trên mẫu bootstrap, kết quả là 100 đơn và AOV 130,75 BRL. Dùng định nghĩa đã đối chiếu ở trên cho API và trang Overview mới.

## Chạy lại baseline bằng Docker Compose

Chạy trên môi trường dev riêng với kho dữ liệu trống. Pipeline có thao tác reset prefix dữ liệu Olist trong MongoDB, vì vậy hãy dùng database dành riêng cho phép đo.

```powershell
if (-not (Test-Path -LiteralPath '.env')) { Copy-Item .env.example .env }
$previousOlistLimit = $env:OLIST_LIMIT
$env:OLIST_LIMIT = '100'
try {
    docker compose --profile tools run --rm olist-pipeline
} finally {
    $env:OLIST_LIMIT = $previousOlistLimit
}
```

Truy vấn sau kiểm tra batch gần nhất, trạng thái DQ và chỉ số Gold. Mở `psql` bằng `docker compose exec postgres psql -U warehouse -d warehouse` với cấu hình mặc định của repo.

```sql
SELECT batch_id, status, extracted_count, silver_accepted_count,
       silver_rejected_count, gold_loaded_count,
       ROUND(EXTRACT(EPOCH FROM finished_at - started_at)::numeric, 3) AS elapsed_seconds
FROM etl.batch_run
ORDER BY started_at DESC, batch_id DESC
LIMIT 1;

SELECT status, severity, COUNT(*) AS checks
FROM dq.check_results
WHERE batch_id = (
    SELECT batch_id FROM etl.batch_run ORDER BY started_at DESC, batch_id DESC LIMIT 1
)
GROUP BY status, severity
ORDER BY status, severity;

WITH recent_batch AS (
    SELECT batch_id FROM etl.batch_run ORDER BY started_at DESC, batch_id DESC LIMIT 1
), gold AS (
    SELECT NULLIF(b.payload #>> '{source,source_order_id}', '') AS source_order_id,
           b.payload #>> '{source,dataset}' = 'olist'
               AND b.payload #>> '{source,source_order_status}' = 'delivered' AS eligible,
           d.full_date,
           f.quantity,
           (f.price - f.discount + f.tax) * f.quantity AS line_revenue
    FROM dw.fact_sales f
    JOIN recent_batch r ON r.batch_id = f.batch_id
    JOIN dw.dim_date d ON d.date_key = f.date_key
    LEFT JOIN silver.orders_clean s ON s.silver_id = f.silver_id
    LEFT JOIN bronze.orders_raw b ON b.bronze_id = s.bronze_id
)
SELECT COUNT(*) AS gold_rows,
       COUNT(*) FILTER (WHERE eligible IS NOT TRUE OR source_order_id IS NULL) AS excluded_rows,
       COALESCE(SUM(quantity) FILTER (WHERE eligible AND source_order_id IS NOT NULL), 0) AS units,
       COUNT(DISTINCT source_order_id) FILTER (WHERE eligible) AS orders,
       COALESCE(SUM(line_revenue) FILTER (WHERE eligible AND source_order_id IS NOT NULL), 0) AS revenue_brl,
       ROUND(SUM(line_revenue) FILTER (WHERE eligible AND source_order_id IS NOT NULL)
             / NULLIF(COUNT(DISTINCT source_order_id) FILTER (WHERE eligible), 0), 2) AS aov_brl,
       MIN(full_date) AS first_purchase_date,
       MAX(full_date) AS last_purchase_date
FROM gold;
```

Truy vấn đối chiếu theo batch dùng cho baseline trên warehouse mới. Báo cáo ứng dụng cần đọc các dòng Gold hiện hành theo phạm vi ngày và danh mục, vì một warehouse đã chạy nhiều batch có thể chứa dữ liệu từ nhiều batch khác nhau.

## View báo cáo Olist

[View `dw.v_olist_sales_lines`](../core/db/migration/V7__create_olist_sales_lines_view.sql) trả một dòng cho mỗi mặt hàng Gold có `source.dataset = 'olist'` trong Bronze. `sales_line_id` là khóa của dòng Gold. `source_order_id` và `source_order_item_id` là hai ID gốc lấy qua lineage và trả về dưới dạng text. ID thiếu hoặc chỉ chứa dấu cách được biểu diễn bằng `NULL`. View giữ cả những dòng Olist này để có thể kiểm tra độ đầy đủ của dữ liệu. Bộ lọc theo trạng thái dùng `source_order_status` tại lớp báo cáo.

[Truy vấn coverage](../core/db/queries/olist_sales_line_coverage.sql) đếm riêng dòng thiếu từng ID và dòng thiếu ít nhất một ID. `gold_rows_outside_olist_view` cho biết số dòng Gold nằm ngoài tập Olist xác định được, gồm dòng từ nguồn khác và dòng chưa xác định được nguồn.

Đối chiếu view trên mẫu 100 dòng cho đúng 100 khóa dòng duy nhất và 83 đơn gốc. Mẫu này có đủ cả hai ID nguồn trên mọi dòng.

Docker Compose tự chạy V7 ngay sau `init.sql` khi khởi tạo volume PostgreSQL mới. Với database do Flyway quản lý, chạy `migrate` để ghi nhận V7 trong lịch sử migration.

Với volume local đã khởi tạo từ Compose trước khi có V7 và chưa dùng Flyway, có thể áp dụng file V7 trực tiếp bằng tài khoản có quyền tạo view trong `dw`. Các lệnh dưới đây dùng cấu hình mặc định của repo.

```powershell
Get-Content core/db/migration/V7__create_olist_sales_lines_view.sql -Raw |
    docker compose exec -T postgres psql -X -U warehouse -d warehouse -v ON_ERROR_STOP=1
Get-Content core/db/queries/olist_sales_line_coverage.sql -Raw |
    docker compose exec -T postgres psql -X -U warehouse -d warehouse -v ON_ERROR_STOP=1
```

## Truy vấn KPI dùng chung

[Truy vấn KPI Olist](../core/db/queries/olist_sales_kpis.sql) đọc `dw.v_olist_sales_lines`. Cả bốn KPI dùng cùng tập dòng `delivered` có `source_order_id`. Hai mốc ngày đều được tính. Truyền `None` để bỏ qua từng bộ lọc. Danh mục được so khớp theo giá trị trong view.

Ví dụ gọi từ một cursor psycopg khi chạy ở thư mục gốc của repo.

```python
from datetime import date
from pathlib import Path

query = Path("core/db/queries/olist_sales_kpis.sql").read_text(encoding="utf-8")
cursor.execute(query, {
    "date_from": date(2016, 9, 15),
    "date_to": date(2016, 10, 5),
    "product_category": None,
})
row = cursor.fetchone()
```

Truy vấn luôn trả một dòng gồm `order_count`, `units_sold`, `merchandise_revenue_brl` và `avg_order_value_brl`. Khi bộ lọc không có đơn, ba chỉ số đầu bằng 0 và AOV là `NULL`. AOV được làm tròn đến hai chữ số thập phân.

Trên mẫu 100 dòng, lọc ngày `2016-10-03` cùng danh mục `Furniture Decor` trả 2 đơn, 2 mặt hàng, doanh thu 194,80 BRL và AOV 97,40 BRL. Các giá trị khớp phép tính độc lập từ CSV.

### Truy vấn xu hướng theo ngày và quy ước ngày trống

[Truy vấn trend theo ngày](../core/db/queries/olist_sales_trend.sql) đọc `dw.v_olist_sales_lines`, dùng đúng ba tham số `date_from`, `date_to`, `product_category` và cùng bộ lọc `delivered` + `source_order_id IS NOT NULL` như `olist_sales_kpis.sql`.

Trả một dòng cho mỗi ngày có đơn, sắp xếp theo `purchase_date ASC`: `purchase_date`, `order_count`, `units_sold`, `merchandise_revenue_brl` và `avg_order_value_brl` (AOV theo ngày).

**Quy ước ngày trống (sparse SQL):** SQL chỉ trả về các ngày có ít nhất một đơn hợp lệ; khoảng không có đơn trả 0 dòng. Khi có đủ `date_from` và `date_to`, lớp FastAPI (hoặc frontend) sẽ lấp 0 cho các ngày trống trong lịch để vẽ biểu đồ liên tục; khi thiếu một hoặc hai đầu mút ngày, API trả mảng thưa theo dữ liệu hiện có.

**Đối chiếu theo ngày với toàn kỳ:** trước khi cộng tổng `order_count` theo ngày để so với summary, kiểm tra mỗi `source_order_id` chỉ có đúng một `purchase_date` bằng [truy vấn kiểm tra nhất quán ngày đơn](../core/db/queries/olist_sales_order_date_consistency.sql) (kỳ vọng 0 dòng). AOV toàn kỳ luôn tính từ tổng doanh thu / tổng số đơn của cả kỳ, không lấy trung bình cộng AOV từng ngày.

## Hợp đồng dữ liệu cho API Tuần 3

Hợp đồng dùng chung giữa SQL Warehouse, FastAPI và React Overview nằm trong [hợp đồng dữ liệu tuần 2](WEEK_2_DATA_CONTRACT.md) — gồm quy ước ngày inclusive, biểu diễn `Decimal` dạng chuỗi 2 chữ số, quy ước ngày trống, JSON schema từng endpoint và phân quyền `warehouse_api`. Hai file bổ trợ:

- [Danh sách danh mục](../core/db/queries/olist_sales_categories.sql) phục vụ `GET /api/v1/categories` — 23 danh mục trên mẫu 100 dòng.
- [Kiểm tra phân quyền `warehouse_api`](../core/db/tests/check_warehouse_api_privileges.sql) xác nhận chỉ `SELECT` trên `dw.v_olist_sales_lines` được phép, mọi thao tác khác trên Bronze/Silver/fact bị từ chối; chạy tự động trong [workflow Flyway](../.github/workflows/flyway-ci.yml).

## Chạy lại đối chiếu KPI từ CSV

[Script đối chiếu](../core/db/tests/check_olist_sales_kpis.py) tính lại KPI trực tiếp từ CSV rồi so với kết quả truy vấn PostgreSQL, gồm cả summary và xu hướng theo ngày (kể cả khoảng nhiều ngày trống và kiểm tra nhất quán ngày đơn). Script cũng kiểm tra số dòng Gold và độ đầy đủ của ID nguồn. Chạy trên database dev chỉ chứa mẫu Olist tương ứng, với nguồn nhập mặc định `delivered`.

```powershell
$sampleSize = 100
$previousLimit = $env:OLIST_LIMIT
try {
    $env:OLIST_LIMIT = "$sampleSize"
    docker compose --profile tools run --rm --build olist-pipeline
    if ($LASTEXITCODE -ne 0) { throw 'ETL không thành công' }
    docker compose --profile tools run --rm `
        -e POSTGRES_USER=warehouse_migrator `
        -e POSTGRES_PASSWORD=$env:POSTGRES_MIGRATOR_PASSWORD `
        olist-pipeline `
        python -m core.db.tests.check_olist_sales_kpis --source-dir /data/olist/raw --limit $sampleSize
    if ($LASTEXITCODE -ne 0) { throw 'Đối chiếu KPI không thành công' }
} finally {
    $env:OLIST_LIMIT = $previousLimit
}
```

Vì `olist-pipeline` chạy bằng `warehouse_etl` (không có `SELECT` trên `dw.v_olist_sales_lines`), lệnh `check_olist_sales_kpis.py` phải chạy dưới `warehouse_migrator` bằng `-e POSTGRES_USER=warehouse_migrator -e POSTGRES_PASSWORD=$env:POSTGRES_MIGRATOR_PASSWORD` như trên.

Bộ kiểm thử Python thuần kiểm tra logic KPI, xu hướng theo ngày, quy ước ngày trống và hợp đồng SQL có thể chạy độc lập không cần database:

```powershell
python -m unittest discover -s core/db/tests -v
```

Đổi `$sampleSize` thành `1000` hoặc `10000` để mở rộng mẫu. Nếu dùng lại cùng warehouse, chạy từ mẫu nhỏ đến mẫu lớn để các dòng từ lần nạp trước vẫn nằm trong phạm vi đối chiếu. Giới hạn áp dụng theo dòng mặt hàng nên có thể cắt giữa một đơn. Script báo trường hợp này và chỉ cộng phần doanh thu trong mẫu đã chọn.

Trên mẫu 100 dòng, khoảng `2016-09-15`–`2016-10-05` có 4 ngày có đơn và 17 ngày trống trên 21 ngày lịch. Mẫu 1.000 dòng, khoảng `2016-09-15`–`2017-01-27` có 33 ngày có đơn và 102 ngày trống trên 135 ngày lịch. Cả 6 unit test đều đạt; tổng theo ngày và AOV toàn kỳ khớp summary ở mọi trường hợp lọc.

### Kết quả đối chiếu tuần 2

| Dòng Gold | Đơn gốc | Doanh thu hàng hóa (BRL) | AOV (BRL) | Thời gian ETL PostgreSQL (giây) |
| ---: | ---: | ---: | ---: | ---: |
| 100 | 83 | 13.074,86 | 157,53 | 0,68 |
| 1.000 | 841 | 120.084,59 | 142,79 | 6,76 |
| 10.000 | 8.803 | 1.264.382,37 | 143,63 | 53,95 |

Chạy ba batch liên tiếp trên cùng một warehouse dev riêng. Tại mỗi mốc, cả 9 trường hợp lọc khớp CSV, Gold có đúng số dòng trong mẫu, không thiếu ID nguồn và cả 15 kiểm tra DQ đều đạt. Khoảng ngày hoặc danh mục trống trả số đơn, số mặt hàng và doanh thu bằng 0, AOV là `NULL`.

Trên mẫu 10.000 dòng, độ trễ truy vấn được phân tích trong [Benchmark hiệu năng tuần 2](WEEK_2_PERFORMANCE_BENCHMARK.md): nguyên nhân gốc là PostgreSQL ước lượng sai cardinality trên biểu thức JSONB (`rows=1` thay vì `11.100`), dẫn tới Nested Loop và temp spill.

Thời gian ETL trong bảng lấy từ audit của từng batch, sau bước import vào MongoDB. Ở mốc 10.000, lần truy vấn coverage đầu sau ETL chậm hơn 49 giây. Khi đo lại bằng `EXPLAIN ANALYZE`, thời gian thực thi là 568 ms. Đây là hai phép đo trong cùng lần chạy dev, nên cần đo thêm trước khi đặt ngưỡng hiệu năng.

## Kiểm tra migrations tuần 1

- [Workflow Flyway](../.github/workflows/flyway-ci.yml) đọc SQL từ `core/db/migration`. Bind mount yêu cầu đường dẫn nguồn tồn tại.
- Chạy Flyway `10.22.0` với PostgreSQL 16 trong database trống. Cả sáu migration từ V1 đến V6 đều được ghi nhận thành công.
- Đối chiếu schema khởi tạo bằng `init.sql` với schema tạo bằng V1–V6. Sau khi đồng bộ ràng buộc trạng thái trên `dw.etl_job_audit`, 228 định nghĩa cột, ràng buộc và chỉ mục của các bảng dự án khớp nhau. Kết quả áp dụng cho database mới. Database đã tồn tại cần hướng dẫn baseline Flyway riêng trước khi chuyển quy trình deploy sang Flyway.
- Khi bổ sung V7, database trống chạy đủ V1–V7 và `pg_get_viewdef` cho kết quả giống view do Compose tạo trên volume mới. Trên database V6 đã nạp mẫu Olist, Flyway chỉ áp dụng V7. Dữ liệu 100 dòng Gold giữ nguyên, và view trả về 100 dòng của 83 đơn gốc.
