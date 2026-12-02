# Hợp đồng dữ liệu Tuần 2 — Lớp SQL và API Overview

## Mục tiêu & Nguồn dữ liệu

Hợp đồng này chốt dạng dữ liệu dùng chung giữa ba lớp:

- **Lớp SQL Warehouse** — view `dw.v_olist_sales_lines` cùng các truy vấn [`olist_sales_kpis.sql`](../core/db/queries/olist_sales_kpis.sql), [`olist_sales_trend.sql`](../core/db/queries/olist_sales_trend.sql), [`olist_sales_categories.sql`](../core/db/queries/olist_sales_categories.sql) và [`olist_sales_order_date_consistency.sql`](../core/db/queries/olist_sales_order_date_consistency.sql).
- **FastAPI `core/api/` (Tuần 3)** — các endpoint `/health/live`, `/health/ready`, `/api/v1/summary`, `/api/v1/sales/trend`, `/api/v1/categories`.
- **React Overview `frontend/` (Tuần 4)** — dùng chung bộ lọc ngày và danh mục cho thẻ KPI và biểu đồ.

Mọi truy vấn API chạy bằng tài khoản chỉ đọc `warehouse_api` và tham số hóa SQL qua `psycopg` 3 (kiểu `date`, `str`, `None`). Không nối chuỗi SQL từ đầu vào người dùng.

## Quy ước đầu vào & Validation

- `date_from`, `date_to`: định dạng `YYYY-MM-DD` (ISO-8601). **Tính cả hai đầu (inclusive).** Truyền bỏ trống hoặc `null` để không giới hạn đầu mút tương ứng.
- Nếu định dạng ngày không hợp lệ hoặc `date_from > date_to`: API trả HTTP `422 Unprocessable Entity` kèm thông báo validation rõ ràng, **không gọi xuống PostgreSQL**.
- `product_category`: chuỗi chính xác khớp một giá trị có trong `dw.v_olist_sales_lines.product_category` (danh sách lấy từ `GET /api/v1/categories`). Truyền bỏ trống hoặc `null` để lấy tất cả danh mục.

## Quy ước tiền tệ & Giá trị rỗng

- Đơn vị tiền tệ cố định: `BRL`.
- **Biểu diễn JSON của `Decimal`:** thống nhất trả **chuỗi thập phân cố định 2 chữ số** (ví dụ `"13074.86"`, `"157.53"`, `"0.00"`), làm tròn `ROUND_HALF_UP`. Không trả số kiểu float để tránh sai số IEEE 754 trong JSON/JavaScript.
- Khi khoảng lọc không có đơn hợp lệ: `order_count = 0`, `units_sold = 0`, `merchandise_revenue_brl = "0.00"`, `avg_order_value_brl = null`.

## Quy ước ngày trống (Zero-sales days)

- SQL [olist_sales_trend.sql](../core/db/queries/olist_sales_trend.sql) trả **dạng thưa (sparse)**: chỉ trả những ngày có ít nhất 1 đơn `delivered` có `source_order_id`. Khoảng không có đơn trả 0 dòng.
- Tầng FastAPI (`GET /api/v1/sales/trend`):
  - Khi **có đủ `date_from` và `date_to`**: lấp đầy toàn bộ các ngày lịch trong `[date_from, date_to]` theo thứ tự tăng dần. Ngày không có đơn có `order_count: 0`, `units_sold: 0`, `merchandise_revenue_brl: "0.00"`, `avg_order_value_brl: null`. Trường `zero_filled` là `true`.
  - Khi **thiếu một hoặc cả hai đầu mút ngày**: trả đúng mảng thưa từ SQL (trả `[]` nếu không có đơn). Trường `zero_filled` là `false`.
- AOV toàn kỳ (`GET /api/v1/summary`) **luôn** lấy từ tổng doanh thu chia tổng số đơn của cả kỳ, không lấy trung bình cộng `avg_order_value_brl` theo ngày.

## Hợp đồng Endpoint bản Overview (Tuần 3)

### `GET /health/live`

Xác nhận tiến trình đang chạy, không chạm PostgreSQL.

```http
200 {"status": "ok"}
```

### `GET /health/ready`

`200 {"status": "ready"}` khi kết nối được PostgreSQL bằng `warehouse_api` và truy vấn kiểm tra thành công; `503 {"status": "unavailable"}` khi mất kết nối. Không rò rỉ chuỗi kết nối hoặc stack trace trong response.

### `GET /api/v1/summary`

Dùng [olist_sales_kpis.sql](../core/db/queries/olist_sales_kpis.sql).

**Query params:**

| Tên | Kiểu | Bắt buộc | Ghi chú |
| --- | --- | --- | --- |
| `date_from` | `YYYY-MM-DD` | Không | Inclusive; bỏ trống = không giới hạn đầu |
| `date_to` | `YYYY-MM-DD` | Không | Inclusive; bỏ trống = không giới hạn cuối |
| `product_category` | `string` | Không | Khớp chính xác giá trị trong view; bỏ trống = tất cả |

**JSON schema:**

```json
{
  "currency": "BRL",
  "date_from": "2016-09-15",
  "date_to": "2016-10-05",
  "product_category": null,
  "order_count": 83,
  "units_sold": 100,
  "merchandise_revenue_brl": "13074.86",
  "avg_order_value_brl": "157.53"
}
```

Ví dụ trên khớp mẫu 100 dòng: 83 đơn gốc, 100 mặt hàng, 13.074,86 BRL doanh thu và 157,53 BRL AOV.

**Khoảng trống** (ví dụ lọc một khoảng ngày không có đơn):

```json
{
  "currency": "BRL",
  "date_from": "2016-01-01",
  "date_to": "2016-01-02",
  "product_category": "Air Conditioning",
  "order_count": 0,
  "units_sold": 0,
  "merchandise_revenue_brl": "0.00",
  "avg_order_value_brl": null
}
```

### `GET /api/v1/sales/trend`

Dùng [olist_sales_trend.sql](../core/db/queries/olist_sales_trend.sql).

**Query params:** giống `GET /api/v1/summary` (`date_from`, `date_to`, `product_category`).

**JSON schema (ví dụ có đủ `date_from` và `date_to` kèm ngày trống):**

```json
{
  "currency": "BRL",
  "date_from": "2016-09-15",
  "date_to": "2016-09-16",
  "product_category": null,
  "zero_filled": true,
  "points": [
    {
      "purchase_date": "2016-09-15",
      "order_count": 1,
      "units_sold": 3,
      "merchandise_revenue_brl": "134.97",
      "avg_order_value_brl": "134.97"
    },
    {
      "purchase_date": "2016-09-16",
      "order_count": 0,
      "units_sold": 0,
      "merchandise_revenue_brl": "0.00",
      "avg_order_value_brl": null
    }
  ]
}
```

Khi thiếu một hoặc cả hai đầu mút ngày, `zero_filled` là `false` và `points` chỉ chứa các ngày có đơn từ SQL (hoặc `[]` nếu không có đơn).

### `GET /api/v1/categories`

Dùng [olist_sales_categories.sql](../core/db/queries/olist_sales_categories.sql).

**Query params:** `date_from`, `date_to` (optional, cùng định dạng và quy ước inclusive; bỏ trống để liệt kê trên toàn bộ view).

**JSON schema:**

```json
{
  "categories": [
    "Air Conditioning",
    "Auto",
    "Baby",
    "Bed Bath Table",
    "Computers Accessories",
    "Watches Gifts"
  ]
}
```

Danh sách trả về đúng các giá trị xuất hiện trong `dw.v_olist_sales_lines.product_category` trên miền lọc, sắp tăng dần. Trên mẫu 100 dòng có 23 danh mục, từ `Air Conditioning` đến `Watches Gifts`.

## Phân quyền `warehouse_api` (Least-Privilege) & Cách kiểm chứng

Cấu hình tại [configure_warehouse.sql](../core/db/roles/configure_warehouse.sql) thu hồi toàn bộ quyền của `warehouse_api` trên các schema ETL rồi chỉ cấp đúng những gì API cần.

| Đối tượng / thao tác | `warehouse_api` |
| --- | --- |
| `USAGE` schema `dw` | ✅ ALLOWED |
| `SELECT` trên `dw.v_olist_sales_lines` (KPI, trend, categories, order_date_consistency) | ✅ ALLOWED |
| `bronze.orders_raw`, `silver.orders_clean`, `silver.orders_rejected` | ❌ DENIED |
| `dw.fact_sales`, `dw.dim_customer`, các `dw.dim_*` còn lại | ❌ DENIED |
| `etl.batch_run`, `dq.check_results` | ❌ DENIED |
| `USAGE` schema `bronze`, `silver`, `etl`, `dq` | ❌ DENIED |
| `INSERT` / `UPDATE` / `DELETE` / `CREATE` trên mọi schema | ❌ DENIED |

View được tạo bởi `warehouse_migrator` và đọc lineage bằng quyền owner, nên `warehouse_api` vẫn thấy đủ dữ liệu cần thiết mà không cần quyền trên Bronze/Silver.

**Chạy kiểm tra quyền thủ công trên Docker Compose local** (dùng tài khoản `warehouse_api` với `POSTGRES_API_PASSWORD` từ `.env`):

```powershell
Get-Content core/db/tests/check_warehouse_api_privileges.sql -Raw |
    docker compose exec -T postgres sh -ec 'PGPASSWORD="$POSTGRES_API_PASSWORD" psql -X -v ON_ERROR_STOP=1 -U warehouse_api -d "$POSTGRES_DB"'
```

Script [check_warehouse_api_privileges.sql](../core/db/tests/check_warehouse_api_privileges.sql) xác nhận `current_user = 'warehouse_api'`, chạy thử các mẫu `SELECT` trên `dw.v_olist_sales_lines` (`kpis`, `trend`, `categories`), rồi kiểm tra từng thao tác bị cấm (`SELECT` trên Bronze/Silver/fact/audit/DQ, `INSERT`/`DELETE`/`CREATE`) đều bị từ chối với `insufficient_privilege`. Nếu có bất kỳ quyền vượt phạm vi nào, script báo lỗi và dừng ngay.

Script cũng được **tích hợp tự động** trong [workflow Flyway](../.github/workflows/flyway-ci.yml) ngay sau bước cấp quyền `configure_warehouse.sql`.
