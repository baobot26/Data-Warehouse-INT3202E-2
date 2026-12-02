# Tuần 3 — Danh sách GitHub Issue sẵn sàng mở

> Giai đoạn 2 · Xây API Overview. Căn cứ [`docs/ROADMAP_PERSONAL_PROJECT.md`](./ROADMAP_PERSONAL_PROJECT.md) (Tuần 3) và [`docs/WEEK_2_DATA_CONTRACT.md`](./WEEK_2_DATA_CONTRACT.md). Mỗi issue dưới đây có thể copy trực tiếp vào GitHub hoặc tạo bằng `gh issue create`.

---

## Issue 1 · `feat(api): bootstrap FastAPI service with health checks and Compose integration`

**Labels:** `backend`, `api`, `week-3`, `infra`
**Milestone:** Tuần 3 · Khởi động API

### Bối cảnh
API là lớp đọc dữ liệu giữa warehouse (PostgreSQL) và React Overview. Issue này dựng khung service `core/api/`, kết nối chỉ đọc, health check và chạy được từ Docker Compose — chưa có endpoint nghiệp vụ.

### Phạm vi (Scope)
- [ ] Tạo package `core/api/` gồm: `main.py` (khởi tạo `FastAPI`), `config.py` (settings từ env), `db.py` (pool kết nối), `errors.py` (handler lỗi), `routers/`.
- [ ] Cấu hình đọc biến môi trường: `PGHOST`, `PGPORT`, `POSTGRES_DB`, `POSTGRES_USER=warehouse_api`, `POSTGRES_PASSWORD` (`POSTGRES_API_PASSWORD`), `API_STATEMENT_TIMEOUT_MS` (mặc định `5000`).
- [ ] Dùng **`psycopg` 3 + `psycopg_pool.ConnectionPool`** tạo pool lúc startup (`lifespan`), đóng pool lúc shutdown. Không mở kết nối trên mỗi request.
- [ ] Đặt **`statement_timeout`** qua `options="-c statement_timeout=<ms>"`; bật `row_factory=dict_row`.
- [ ] Error handling: bắt lỗi DB, trả `503` với thông điệp chung chung (không lộ chuỗi kết nối / stack trace); log chi tiết ra nội bộ.
- [ ] Endpoint `GET /health/live` → `200 {"status": "ok"}` (không chạm PostgreSQL).
- [ ] Endpoint `GET /health/ready` → `200 {"status": "ready"}` khi `SELECT 1` qua pool thành công; `503 {"status": "unavailable"}` khi mất kết nối.
- [ ] Tạo Dockerfile hoặc build target riêng cho API (tách dependency khỏi ETL), chạy `uvicorn core.api.main:app --host 0.0.0.0 --port 8000`.
- [ ] Thêm service `api` vào `docker-compose.yml`: phụ thuộc `postgres` healthy, publish cổng `8000`, truyền `POSTGRES_USER=warehouse_api` và `POSTGRES_API_PASSWORD`.
- [ ] Swagger hiển thị ở `/docs` (và `/openapi.json`) trong môi trường dev.

### Acceptance Criteria
- [ ] `docker compose up -d api` khởi động service và API sẵn sàng phục vụ.
- [ ] `GET /health/live` → `200 {"status":"ok"}`.
- [ ] `GET /health/ready` → `200 {"status":"ready"}` khi warehouse chạy.
- [ ] Khi dừng `postgres`: `/health/ready` trả `503 {"status":"unavailable"}`, `/health/live` **vẫn** `200`.
- [ ] Response lỗi readiness **không** chứa connection string hay traceback.
- [ ] Mở `http://localhost:8000/docs` thấy Swagger UI.

---

## Issue 2 · `feat(api): implement GET /api/v1/summary and GET /api/v1/categories`

**Labels:** `backend`, `api`, `week-3`, `endpoint`
**Milestone:** Tuần 3 · Summary
**Depends on:** Issue 1

### Bối cảnh
Hai endpoint đọc KPI tổng và danh sách danh mục theo cùng bộ lọc ngày/danh mục, thống nhất cách biểu diễn `Decimal` và khoảng trống theo [hợp đồng dữ liệu Tuần 2](./WEEK_2_DATA_CONTRACT.md).

### Phạm vi (Scope)
- [ ] Nối SQL [`core/db/queries/olist_sales_kpis.sql`](../core/db/queries/olist_sales_kpis.sql) cho `GET /api/v1/summary`.
- [ ] Nối SQL [`core/db/queries/olist_sales_categories.sql`](../core/db/queries/olist_sales_categories.sql) cho `GET /api/v1/categories`.
- [ ] Query params dùng chung: `date_from`, `date_to` (`YYYY-MM-DD`, inclusive, optional), `product_category` (optional, khớp chính xác). Tham số hóa SQL qua `psycopg` 3 — không nối chuỗi.
- [ ] Pydantic v2 response schemas:
  - `SummaryResponse`: `currency="BRL"`, `date_from`, `date_to`, `product_category`, `order_count`, `units_sold`, `merchandise_revenue_brl`, `avg_order_value_brl`.
  - `CategoriesResponse`: `categories: list[str]`.
- [ ] **`Decimal` serialized thành chuỗi thập phân cố định 2 chữ số** (`ROUND_HALF_UP`): ví dụ `"13074.86"`, `"157.53"`, `"0.00"`. Không trả float. `avg_order_value_brl` là `null` khi khoảng trống.
- [ ] Validation `422 Unprocessable Entity` khi định dạng ngày sai hoặc `date_from > date_to`, **không gọi xuống PostgreSQL**.
- [ ] Khoảng trống: `order_count=0`, `units_sold=0`, `merchandise_revenue_brl="0.00"`, `avg_order_value_brl=null`.

### Acceptance Criteria
- [ ] `GET /api/v1/summary?date_from=2016-09-15&date_to=2016-10-05` khớp baseline 100 dòng: `order_count=83`, `units_sold=100`, `merchandise_revenue_brl="13074.86"`, `avg_order_value_brl="157.53"`.
- [ ] `GET /api/v1/categories?date_from=2016-09-15&date_to=2016-10-05` trả `23` danh mục, sắp tăng dần.
- [ ] Khoảng trống trả `0 / 0 / "0.00" / null`.
- [ ] Ngày sai hoặc `date_from > date_to` → `422`, không truy vấn DB.
- [ ] Tất cả trường tiền tệ là JSON string 2 chữ số (không phải number).
- [ ] Có bộ test `pytest` + `TestClient` bao phủ happy path, khoảng trống, validation lỗi và danh mục.

---

## Issue 3 · `feat(api): implement GET /api/v1/sales/trend with bounded zero-fill`

**Labels:** `backend`, `api`, `week-3`, `endpoint`
**Milestone:** Tuần 3 · Trend
**Depends on:** Issue 2

### Bối cảnh
Chuỗi thời gian theo ngày cho biểu đồ frontend, dùng cùng tập dữ liệu và bộ lọc với `/api/v1/summary`. Quy ước lấp ngày trống (zero-fill) chỉ áp dụng khi có đủ cả hai đầu mút ngày.

### Phạm vi (Scope)
- [ ] Nối SQL [`core/db/queries/olist_sales_trend.sql`](../core/db/queries/olist_sales_trend.sql) cho `GET /api/v1/sales/trend`.
- [ ] Query params giống summary: `date_from`, `date_to`, `product_category`.
- [ ] Pydantic v2 `TrendResponse`: `currency="BRL"`, `date_from`, `date_to`, `product_category`, `zero_filled: bool`, `points: list[TrendPoint]`. `TrendPoint`: `purchase_date`, `order_count`, `units_sold`, `merchandise_revenue_brl`, `avg_order_value_brl`.
- [ ] **Zero-fill khi có đủ `date_from` và `date_to`:** lấp đầy toàn bộ ngày lịch trong `[date_from, date_to]` tăng dần; ngày không có đơn có `0 / 0 / "0.00" / null`, `zero_filled=true`.
- [ ] **Khi thiếu một hoặc cả hai đầu mút ngày:** trả đúng mảng thưa từ SQL (hoặc `[]`), `zero_filled=false`.
- [ ] Tái dùng validation ngày của Issue 2 (`422` khi ngày sai hoặc `date_from > date_to`).

### Acceptance Criteria
- [ ] Với `2016-09-15`–`2016-10-05` không lọc danh mục (mẫu 100 dòng): `zero_filled=true`, `len(points)=21` = **4 ngày có đơn + 17 ngày zero-filled** (`0 / 0 / "0.00" / null`).
- [ ] Với `?date_from=2016-09-15` (thiếu `date_to`): `zero_filled=false`, trả mảng thưa.
- [ ] **Reconciliation test:** tổng `order_count`, `units_sold`, `merchandise_revenue_brl` trên `points` khớp `/api/v1/summary` với cùng bộ lọc; AOV toàn kỳ = tổng doanh thu / tổng đơn.
- [ ] `pytest` + `TestClient` bao phủ: zero-fill, sparse, khoảng trống, reconciliation, validation `422`.
