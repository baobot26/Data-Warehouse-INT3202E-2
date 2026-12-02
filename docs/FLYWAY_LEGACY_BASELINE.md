# Flyway baseline cho database cũ

Tài liệu này mô tả quy trình đưa database PostgreSQL đã tạo từ [`init.sql`](../core/db/init.sql) vào quản lý Flyway mà không mất dữ liệu. Luôn diễn tập trên bản sao trước khi chạy trên database chính.

## 1. Phạm vi áp dụng

- Dùng cho database PostgreSQL đã được khởi tạo trước đó bằng [`init.sql`](../core/db/init.sql), hoặc `init.sql` + V7, và **chưa có** bảng `public.flyway_schema_history`.
- Database mới trống **không cần baseline**: chỉ chạy [`provision.sql`](../core/db/roles/provision.sql) → Flyway `migrate` (V1–V8) → [`configure_warehouse.sql`](../core/db/roles/configure_warehouse.sql), đúng theo [flyway-ci.yml](../.github/workflows/flyway-ci.yml).
- Nếu `public.flyway_schema_history` đã tồn tại, dừng lại: database đã được Flyway quản lý, không chạy baseline lần nữa.

## 2. Nguyên tắc an toàn

- Luôn sao lưu bằng `pg_dump -Fc` và **diễn tập trước trên bản sao/container thử nghiệm**.
- Chỉ chạy trên database chính sau khi bản sao đạt đủ kiểm tra: schema, số dòng, phân quyền và KPI.
- Không chạy [`configure_warehouse.sql`](../core/db/roles/configure_warehouse.sql) trước `flyway migrate` trên database V6 (chỉ có `init.sql`). View `dw.v_olist_sales_lines` chưa tồn tại cho đến khi V7 chạy, nên câu `GRANT SELECT ON dw.v_olist_sales_lines` sẽ thất bại.
- Trước khi chạy Flyway trên database V6, dùng [`adopt_ownership.sql`](../core/db/roles/adopt_ownership.sql) để bàn giao quyền sở hữu cho `warehouse_migrator`.

## 3. Quy trình 5 bước

Các lệnh dưới đây dùng PowerShell, client PostgreSQL 16 và container diễn tập `flyway-baseline-rehearsal`. Thay giá trị mật khẩu bằng biến môi trường tương ứng của môi trường đang chạy.

### Bước 1 · Sao lưu & dựng bản sao diễn tập

Tạo dump từ database cũ:

```powershell
$dump = Join-Path (Get-Location) ("backup\warehouse-{0}.dump" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Force -Path (Split-Path $dump) | Out-Null

$env:PGPASSWORD = $env:POSTGRES_PASSWORD
pg_dump -h localhost -p 5432 -U warehouse -d warehouse -Fc -f $dump
if ($LASTEXITCODE -ne 0) { throw "pg_dump thất bại: $dump" }
Write-Host "Dump: $dump"
```

Khởi tạo container PostgreSQL 16 thử nghiệm và phục hồi dump:

```powershell
docker run --name flyway-baseline-rehearsal -d `
  -e POSTGRES_DB=warehouse_rehearsal `
  -e POSTGRES_USER=warehouse `
  -e POSTGRES_PASSWORD=$env:POSTGRES_PASSWORD `
  -p 55433:5432 postgres:16-alpine

do {
  docker exec flyway-baseline-rehearsal pg_isready -U warehouse -d warehouse_rehearsal
  Start-Sleep -Seconds 2
} until ($LASTEXITCODE -eq 0)

$env:PGPASSWORD = $env:POSTGRES_PASSWORD
pg_restore -h localhost -p 55433 -U warehouse -d warehouse_rehearsal `
  --no-owner --no-acl $dump
if ($LASTEXITCODE -ne 0) { throw 'pg_restore thất bại' }
```

`--no-owner --no-acl` tránh lỗi khi role hoặc grant cũ chưa tồn tại trong container thử nghiệm. Quyền sở hữu và grant sẽ được thiết lập lại ở Bước 3 và Bước 5.

### Bước 2 · Kiểm tra trạng thái schema & số dòng hiện có

```powershell
Get-Content core/db/roles/check_legacy_baseline_state.sql -Raw |
  docker exec -i flyway-baseline-rehearsal psql -X -U warehouse -d warehouse_rehearsal -v ON_ERROR_STOP=1
```

Ghi lại các giá trị `fact_sales_rows`, `silver_clean_rows`, `bronze_raw_rows` và `recommended_baseline_version`:

| Giá trị | Trạng thái database | Hành động |
| --- | --- | --- |
| `6` | Chỉ có `init.sql` | `baseline 6` → `migrate` áp dụng V7, V8 |
| `7` | Có `init.sql` + V7 | `baseline 7` → `migrate` áp dụng V8 |
| `8` | Đã có V8 | `baseline 8` → `migrate` không còn version mới |
| `already_managed` | Đã có `public.flyway_schema_history` | Dừng, không baseline |

### Bước 3 · Tạo tài khoản & chuyển quyền sở hữu (Admin)

Chạy [`provision.sql`](../core/db/roles/provision.sql) để tạo các role, sau đó chạy [`adopt_ownership.sql`](../core/db/roles/adopt_ownership.sql) để chuyển quyền sở hữu các đối tượng hiện có cho `warehouse_migrator`:

```powershell
Get-Content core/db/roles/provision.sql -Raw |
  docker exec -i `
    -e POSTGRES_MIGRATOR_PASSWORD=$env:POSTGRES_MIGRATOR_PASSWORD `
    -e POSTGRES_ETL_PASSWORD=$env:POSTGRES_ETL_PASSWORD `
    -e POSTGRES_API_PASSWORD=$env:POSTGRES_API_PASSWORD `
    -e POSTGRES_DASHBOARD_PASSWORD=$env:POSTGRES_DASHBOARD_PASSWORD `
    flyway-baseline-rehearsal psql -X -U warehouse -d warehouse_rehearsal -v ON_ERROR_STOP=1

Get-Content core/db/roles/adopt_ownership.sql -Raw |
  docker exec -i flyway-baseline-rehearsal psql -X -U warehouse -d warehouse_rehearsal -v ON_ERROR_STOP=1
```

### Bước 4 · Ghi nhận Flyway baseline và chạy migrate (`warehouse_migrator`)

Đặt `$baselineVersion` theo kết quả Bước 2 (`6`, `7` hoặc `8`). Mount thư mục migration ở chế độ chỉ đọc và chạy Flyway bằng `warehouse_migrator`:

```powershell
$baselineVersion = 6  # thay bằng giá trị ở Bước 2
$migrationPath = (Resolve-Path core/db/migration).Path

function Invoke-Flyway {
    param([string[]]$FlywayArgs)

    docker run --rm --add-host=host.docker.internal:host-gateway `
      -e FLYWAY_PASSWORD=$env:POSTGRES_MIGRATOR_PASSWORD `
      --mount "type=bind,source=$migrationPath,target=/flyway/sql,readonly" `
      flyway/flyway:10-alpine `
      -url="jdbc:postgresql://host.docker.internal:55433/warehouse_rehearsal" `
      -user="warehouse_migrator" `
      -locations="filesystem:/flyway/sql" `
      -connectRetries=60 `
      @FlywayArgs
}

Invoke-Flyway -FlywayArgs @(
  'baseline',
  "-baselineVersion=$baselineVersion",
  '-baselineDescription=Legacy init.sql schema'
)
Invoke-Flyway -FlywayArgs @('migrate')
Invoke-Flyway -FlywayArgs @('info')
```

Với database chỉ có `init.sql` (baseline 6), `migrate` áp dụng V7 và V8; V8 tự backfill cột nguồn trên `dw.fact_sales`. Với baseline 7, `migrate` chỉ áp dụng V8. `info` phải hiển thị lịch sử migration hợp lệ, không có trạng thái `FAILED`.

### Bước 5 · Cấp quyền runtime & xác minh sau chuyển đổi

Chạy [`configure_warehouse.sql`](../core/db/roles/configure_warehouse.sql) bằng Admin và kiểm tra quyền `warehouse_api` cùng coverage:

```powershell
Get-Content core/db/roles/configure_warehouse.sql -Raw |
  docker exec -i flyway-baseline-rehearsal psql -X -U warehouse -d warehouse_rehearsal -v ON_ERROR_STOP=1

Get-Content core/db/tests/check_warehouse_api_privileges.sql -Raw |
  docker exec -i -e PGPASSWORD=$env:POSTGRES_API_PASSWORD `
    flyway-baseline-rehearsal psql -X -U warehouse_api -d warehouse_rehearsal -v ON_ERROR_STOP=1

Get-Content core/db/queries/olist_sales_line_coverage.sql -Raw |
  docker exec -i -e PGPASSWORD=$env:POSTGRES_MIGRATOR_PASSWORD `
    flyway-baseline-rehearsal psql -X -U warehouse_migrator -d warehouse_rehearsal -v ON_ERROR_STOP=1
```

Xác nhận `check_warehouse_api_privileges.sql` trả `warehouse_api_least_privilege_ok`, số dòng `gold_rows` khớp Bước 2, `missing_any_source_id_rows = 0`, và đối chiếu KPI bằng `check_olist_sales_kpis.py` khớp CSV.

## 4. Kế hoạch quay lui (Rollback)

1. Dừng ứng dụng, ETL và dashboard để không có ghi mới.
2. Ngắt các kết nối còn mở tới database chính.
3. Khôi phục từ file `.dump` đã tạo ở Bước 1 (`pg_restore --clean --if-exists`).
4. Xác nhận lại `fact_sales_rows`, `silver_clean_rows`, `bronze_raw_rows` khớp số liệu gốc trước khi điều tra nguyên nhân.

## 5. Bằng chứng diễn tập

Diễn tập live ngày 2026-12-02 trên Docker với PostgreSQL 16.16 và Flyway OSS 10.22.0:

- **Diễn tập 1 — DB cũ `init.sql` (V6) có sẵn 10.000 dòng thật (`warehouse_rehearsal`):**
  - Trước chuyển đổi (`check_legacy_baseline_state.sql`): `has_flyway_history = f`, `has_v6_scd2 = t`, `has_v7_view = f`, `has_v8_source_columns = f`, `recommended_baseline_version = 6`, `fact_sales_rows = 10.000`, `silver_clean_rows = 21.100`, `bronze_raw_rows = 21.100`.
  - Chạy `provision.sql` → `adopt_ownership.sql` → `flyway baseline -baselineVersion=6` → `flyway migrate` (áp dụng V7 & V8, backfill 10.000 dòng Gold trong `2,467s`) → `flyway info` (`v6 Baseline`, `v7 Success`, `v8 Success`, schema version `8`).
  - Sau chuyển đổi: `configure_warehouse.sql` thành công; `check_warehouse_api_privileges.sql` trả `warehouse_api_least_privilege_ok`; `olist_sales_line_coverage.sql` trả `gold_rows = 10.000`, `olist_rows = 10.000`, `missing_any_source_id_rows = 0`; `check_legacy_baseline_state.sql` trả `recommended_baseline_version = already_managed` và giữ nguyên `10.000` dòng Gold; `check_olist_sales_kpis.py --limit 10000` đạt 100% (11/11 case lọc, 67 danh mục, 8.803 đơn, 1.264.382,37 BRL, AOV 143,63 BRL).
- **Diễn tập 2 — DB trống từ đầu (CI parity `flyway-ci.yml`):**
  - Chạy `provision.sql` → `flyway migrate` (áp dụng đủ V1–V8 trong `0,925s`) → `configure_warehouse.sql` → `check_warehouse_api_privileges.sql` trả `warehouse_api_least_privilege_ok`.
