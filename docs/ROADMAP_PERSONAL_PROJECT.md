# Roadmap Olist Analytics

Mục tiêu là một ứng dụng phân tích bán hàng có URL demo, dùng dữ liệu Olist thật và cho người xem đi từ dashboard doanh số đến lịch sử nạp dữ liệu. Repository cần cho thấy cả cách xây ứng dụng lẫn cách triển khai, phát hiện lỗi và khôi phục hệ thống.

Ước lượng **10 tuần với khoảng 6–8 giờ mỗi tuần**, cộng 1–2 tuần dự phòng cho lần đầu cấu hình AWS. Các tuần là ước lượng. Dùng tiêu chí hoàn thành cuối mỗi giai đoạn để quyết định khi chuyển sang bước tiếp theo.

## Phạm vi bản 1.0

| Màn hình | Tính năng |
| --- | --- |
| Overview | Doanh thu hàng hóa, số đơn, số mặt hàng, giá trị đơn trung bình, biểu đồ theo thời gian và bộ lọc ngày |
| Sales Explorer | Doanh thu theo danh mục, danh sách đơn phân trang, chi tiết các mặt hàng trong một đơn |
| Data Pipeline | Thời điểm ETL thành công gần nhất, khoảng ngày của dữ liệu, lịch sử batch, dòng bị loại và kết quả kiểm tra chất lượng (DQ) |
| Vận hành | Deploy từ GitHub, HTTPS, migration có phiên bản, cảnh báo batch lỗi, backup và hướng dẫn khôi phục |

Bản demo công khai có quyền đọc. Người vận hành chạy ETL thủ công từ AWS hoặc workflow được cấp quyền. Một bộ dữ liệu lịch sử vẫn đủ để demo nạp lại và khôi phục pipeline.

## Kiến trúc đã chốt

| Lớp | Công nghệ |
| --- | --- |
| Frontend | React, TypeScript, Vite, Recharts. Dùng TanStack Query khi nhiều màn hình dùng chung API và bộ lọc. |
| Backend | FastAPI, Pydantic, psycopg 3 và SQL tham số hóa |
| Warehouse | PostgreSQL, star schema và SCD Type 2 sẵn có. Dùng Flyway cho migration có phiên bản. |
| Ingestion và ETL | Python, pandas. MongoDB là nguồn landing local hiện tại. Trên AWS, CSV nằm trong S3 và Python ETL chạy dưới dạng ECS task. |
| Chạy local | Docker Compose với PostgreSQL, MongoDB, API, frontend và ETL chạy theo yêu cầu |
| Deploy AWS | S3 riêng tư và CloudFront cho frontend, Application Load Balancer và ECS Fargate cho API, RDS PostgreSQL cho warehouse, ECR cho Docker images |
| CI/CD | GitHub Actions và GitHub OIDC để xác thực với AWS. Terraform quản lý hạ tầng. |
| Vận hành | Secrets Manager, CloudWatch, ECS task events và RDS automated backups |

```text
CSV Olist → MongoDB local hoặc S3 cloud → Python ETL → PostgreSQL
                                                       │
                                           FastAPI đọc Gold và audit
                                                       │
                                             Dashboard React

CloudFront → S3 frontend
CloudFront /api/* → ALB → ECS API → RDS PostgreSQL
S3 dữ liệu → ECS ETL task ─────────→ RDS PostgreSQL
```

## Giai đoạn 0 · Chạy baseline và chốt phạm vi · Tuần 1

Tài liệu đối chiếu của giai đoạn này nằm ở [Baseline và định nghĩa KPI tuần 1](WEEK_1_BASELINE.md).

**Đầu việc theo thứ tự**

1. Đọc [README](../README.md), tạo cấu hình local từ `.env.example` và ghi lại các phiên bản runtime mà repo thực sự dùng. Xác nhận nơi lấy CSV và điều khoản phân phối trước khi đưa dữ liệu vào bản demo công khai.
2. Khởi động PostgreSQL và MongoDB. Chạy pipeline với `OLIST_LIMIT` nhỏ trong môi trường dev. Ghi một lần chạy có dữ liệu bằng `batch_id`, thời gian chạy, số dòng Bronze/Silver/Gold và số dòng bị loại.
3. Đọc [importer](../core/etl/import_olist_to_mongo.py), [schema](../core/db/init.sql) và [dashboard cũ](../core/dashboard/app.py). Ghi rõ bảng, khóa, nguồn và phép tính dùng cho từng KPI.
4. Tạo backlog theo thứ tự trong roadmap. Mở issue đầu tiên cho định danh đơn và metric, issue thứ hai cho đường dẫn Flyway và issue thứ ba cho API Overview.

**Hoàn thành khi** có một batch local thành công, đã lưu số liệu baseline và đã ghi lại luồng CSV → MongoDB → PostgreSQL → dashboard. Lưu baseline, SQL đối chiếu và lệnh chạy trong tài liệu repo để chạy lại được.

## Giai đoạn 1 · Chuẩn hóa dữ liệu và migrations · Tuần 1–2

**Đầu việc theo thứ tự**

1. Chốt grain. Importer hiện tạo `dw.fact_sales.order_id` theo cặp đơn Olist và dòng hàng. Giữ khóa dòng hàng để upsert, đồng thời đưa `source_order_id` và `source_order_item_id` vào Gold hoặc một view phục vụ báo cáo. Lấy giá trị từ metadata nguồn qua lineage nếu dữ liệu đủ, hoặc nạp lại một cách có kiểm soát. Kiểm tra coverage trước khi công bố KPI.
2. Tập trung logic KPI vào một lớp SQL dùng chung. Dùng số đơn Olist khác nhau cho **số đơn**, tổng `quantity` cho **số mặt hàng**, tổng giá hàng sau các điều chỉnh được mô hình hóa cho **doanh thu hàng hóa**. Tính **AOV** bằng doanh thu chia số đơn trong cùng phạm vi lọc. Ghi rõ BRL, chính sách với đơn hủy, ý nghĩa của bộ lọc danh mục và cách xử lý khoảng ngày không có dữ liệu. Chỉ thêm bộ lọc trạng thái khi trường trạng thái được mô hình hóa và đối chiếu.
3. Chuẩn bị một fixture nhỏ có một đơn nhiều mặt hàng, hai đơn trong cùng ngày và một ngày trống. Đối chiếu tổng tiền với các dòng nguồn, số đơn với ID nguồn và AOV với công thức đã chốt. So sánh tổng theo ngày với KPI tổng trong cùng khoảng ngày.
4. Sửa [workflow Flyway](../.github/workflows/flyway-ci.yml) để mount `core/db/migration`. So sánh schema từ chuỗi migration với schema từ `init.sql`, gồm bảng audit/DQ, constraint và SCD2. Dùng Flyway làm đường cập nhật schema cho môi trường deploy và lên quy trình baseline có kiểm tra cho database đã tạo từ `init.sql`.
5. Tách quyền truy cập PostgreSQL cho migration, ETL và API. API đọc các bảng/view cần cho dashboard. ETL có quyền ghi ở các schema pipeline. Chạy SQL kiểm tra SCD2 hiện có trên database dev.

**Hoàn thành khi** số đơn không tăng theo số dòng hàng, KPI khớp fixture và truy vấn nguồn, Flyway tạo được schema trên PostgreSQL trống và có hướng cập nhật rõ cho database đang dùng.

### Roadmap chốt tuần 2

**Đã hoàn thành.** View Olist giữ một dòng cho mỗi mặt hàng và lấy ID đơn gốc qua lineage. Flyway V7 đã được kiểm tra trên database V6 có dữ liệu và trên database trống. View trên volume Compose mới có cùng định nghĩa. Truy vấn KPI khớp CSV ở 100, 1.000 và 10.000 dòng, gồm 27 trường hợp lọc. Ba batch đều đạt 15 kiểm tra chất lượng. Các truy vấn SCD2 trên mẫu tuần 1 không trả dòng vi phạm. [Chi tiết đối chiếu](WEEK_1_BASELINE.md)

| Ưu tiên | Đầu việc còn lại | Tiêu chí hoàn thành |
| --- | --- | --- |
| 1 · Tách quyền PostgreSQL | **Đã hoàn thành.** Compose và Flyway dùng tài khoản riêng cho migrations, ETL và API. Dashboard cũ có tài khoản đọc riêng. [Cấu hình tài khoản](../README.md#44-tài-khoản-postgresql) | Flyway chạy đủ V1–V7 bằng `warehouse_migrator`. ETL nạp 100 dòng, đạt 15 kiểm tra DQ. `warehouse_api` đọc được KPI nhưng bị từ chối khi đọc Bronze hoặc ghi fact. |
| 2 · Đối chiếu KPI tổng và theo ngày | **Đã hoàn thành.** `check_olist_sales_kpis.py` (summary, trend, categories, order-date consistency, gap range, inverted range) đạt 100% trên PostgreSQL 16 live cho cả mẫu 100 và 1.000 dòng, cùng 12/12 unit test Python thuần và `check_warehouse_api_privileges.sql` (`warehouse_api_least_privilege_ok`) trên database trống lẫn database 10.000 dòng. [Hợp đồng dữ liệu tuần 2](WEEK_2_DATA_CONTRACT.md) | Mẫu 100 và 1.000 dòng khớp ở cả mức ngày và toàn kỳ. Ngày trống có quy ước rõ (sparse SQL, lấp 0 ở API/frontend) để dùng lại trong biểu đồ. |
| 3 · Đo lại truy vấn sau ETL | **Đã hoàn thành (đã triển khai V8).** Benchmark 10.000 dòng sau Migration V8: `trend_all` `2094 ms` / đỉnh `4251 ms` → `82.8 ms`; `trend_filtered` `922 ms` → `24.9 ms`; `Shared Hits` ~`100k` → `619`; `temp read` `249k` → `0`. [Benchmark hiệu năng tuần 2](WEEK_2_PERFORMANCE_BENCHMARK.md) | Có số đo tách riêng summary và coverage, đủ ngữ cảnh để quyết định có cần tối ưu. Có thể làm song song khi dựng API. |

Hoàn thành mục 1 và 2 là đủ để bàn giao phần dữ liệu cho API Overview. Giữ mẫu 100 dòng làm kiểm tra nhanh. Dùng mẫu 10.000 dòng khi rà lại hiệu năng hoặc thay đổi logic lineage.

Trước khi deploy, quy trình Flyway baseline cho database cũ đã được viết tại [Quy trình Flyway baseline cho database cũ](FLYWAY_LEGACY_BASELINE.md), kèm `adopt_ownership.sql` và `check_legacy_baseline_state.sql`. Quy trình đã được diễn tập thành công trên bản sao PostgreSQL 16.16 chứa 10.000 dòng: nâng từ `init.sql` V6 lên V8 không mất dữ liệu; luồng V1–V8 trên database trống cũng chạy đạt. Volume Compose cũ có thể áp dụng V7 trực tiếp theo [hướng dẫn local](WEEK_1_BASELINE.md#view-báo-cáo-olist).

## Giai đoạn 2 · Xây API và nối trang Overview · Tuần 3–4

### Thứ tự triển khai

| Mốc | Việc bàn giao | Kiểm tra đầu ra |
| --- | --- | --- |
| Tuần 3 · Khởi động API | Tạo `core/api/`, cấu hình kết nối PostgreSQL qua tài khoản chỉ đọc, thêm service `api` vào Docker Compose. Làm `/health/live` và `/health/ready`. | API khởi động từ Compose. Khi không kết nối được warehouse, readiness trả lỗi còn liveness vẫn phản ánh tiến trình đang chạy. |
| Tuần 3 · Summary | Làm `GET /api/v1/summary` dùng SQL KPI đã đối chiếu. Chốt `date_from`, `date_to`, `product_category`. Ngày theo `YYYY-MM-DD`, tính cả hai đầu. Ngày đảo ngược trả lỗi validation. | Mẫu tuần 1 trả 83 đơn, 100 mặt hàng, 13.074,86 BRL doanh thu và 157,53 BRL AOV. Khoảng trống trả 0 cho các số tổng và `null` cho AOV. Giữ tiền tệ chính xác bằng kiểu decimal và thống nhất biểu diễn JSON trong hợp đồng API. |
| Tuần 3 · Trend | Làm `GET /api/v1/sales/trend` theo ngày, dùng cùng tập dữ liệu và bộ lọc với summary. Chốt cách biểu diễn ngày trống để frontend vẽ đúng chuỗi thời gian. | Cộng doanh thu và số mặt hàng theo ngày khớp summary với cùng bộ lọc. Một khoảng ngày trống có phản hồi theo hợp đồng đã chốt. |
| Tuần 4 · Overview | Nối React với hai endpoint. Dùng chung bộ lọc ngày và danh mục cho thẻ KPI và biểu đồ. Hiển thị trạng thái đang tải, dữ liệu trống và lỗi. | Đổi bộ lọc một lần cập nhật cả hai phần. Người xem mở được trang local qua Compose và đối chiếu được số với Swagger và CSV baseline. |

**Backend**

- Tạo `core/api/` với cấu hình, route, schema phản hồi và truy vấn SQL. Dùng pool kết nối và tài khoản đọc. Dùng tham số SQL cho dữ liệu đầu vào, giới hạn thời gian truy vấn và trả thông báo lỗi phù hợp cho trình duyệt.
- Làm `/health/live` để xác nhận tiến trình đang chạy và `/health/ready` để kiểm tra API có thể truy cập warehouse. Giữ thông tin kết nối chi tiết trong log nội bộ.
- Viết `GET /api/v1/summary` và `GET /api/v1/sales/trend`. Chốt `date_from`, `date_to`, giá trị sắp xếp và quy ước khoảng ngày. Trả cấu trúc ổn định cho khoảng ngày trống và định dạng tiền có độ chính xác rõ ràng.
- Đối chiếu JSON với SQL baseline. Bao phủ ngày không hợp lệ, phạm vi không có dữ liệu và truy vấn bị lỗi.

**Frontend**

- Khởi tạo `frontend/` với React, TypeScript và Vite. Dùng một state chung cho khoảng ngày để thẻ KPI và biểu đồ cập nhật cùng nhau. Dùng API client có kiểu dữ liệu rõ ràng.
- Dựng KPI cards và biểu đồ theo ngày/tháng bằng Recharts. Hiển thị đơn vị BRL, khoảng ngày và ngày dữ liệu mới nhất. Lấy ngày mặc định theo khoảng có dữ liệu trong Olist.
- Làm trạng thái đang tải, không có dữ liệu, lỗi API và nút thử lại. Cấu hình proxy local cho `/api` và dùng đường dẫn tương đối trên frontend.
- Thêm API và frontend vào Compose. Dùng container và dependency riêng cho API và ETL để có thể build, chạy và deploy độc lập.

**Hoàn thành khi** người dùng chạy local từ Compose, mở Overview, đổi khoảng ngày và thấy KPI lẫn biểu đồ khớp truy vấn đối chiếu. Có Swagger tại `/docs` trong môi trường dev.

## Giai đoạn 3 · Hoàn thiện luồng sản phẩm local · Tuần 5

**Đầu việc theo thứ tự**

1. Làm Sales Explorer với doanh thu theo danh mục. Cho người dùng mở danh sách đơn và xem chi tiết dòng hàng. Phân trang có thứ tự ổn định và giới hạn kích thước trang. Giữ bộ lọc trong URL để chia sẻ và mở lại.
2. Thêm các endpoint danh sách batch, chi tiết batch và DQ theo `batch_id`. Dùng `etl.batch_run` và `dq.check_results` đang có. Chỉ trả thông tin phù hợp với bản demo công khai.
3. Dựng trang Data Pipeline. Hiển thị batch đang chạy, thành công hoặc thất bại, thời lượng, số dòng từng lớp và số dòng bị loại. Tách **thời điểm ETL thành công** khỏi **ngày nghiệp vụ mới nhất** vì Olist là dữ liệu lịch sử.
4. Chạy qua ba màn hình trên desktop và mobile. Đo các truy vấn chính trên bộ Olist đầy đủ bằng `EXPLAIN ANALYZE` ở môi trường dev. Thêm index khi kế hoạch thực thi và số đo cho thấy cần.

**Hoàn thành khi** có thể demo ba luồng bằng cùng một database local. Từ một lỗi DQ trên màn hình, người vận hành tra được batch tương ứng theo ID.

## Giai đoạn 4 · Làm ETL có thể chạy lại · Tuần 6

**Đầu việc theo thứ tự**

1. Giữ luồng MongoDB cho local. Trích phần đọc CSV, ghép dữ liệu Olist và tạo bản ghi khỏi đoạn mã ghi MongoDB để dùng lại cho nguồn S3. Cho phần nạp Bronze chấp nhận nguồn bản ghi thứ hai và giữ các bước Silver/Gold dùng chung. Bảo toàn metadata nguồn và khóa nghiệp vụ.
2. Định nghĩa manifest của một lần nạp gồm các file bắt buộc, định danh snapshot và checksum hoặc phiên bản đối tượng. Ghi manifest cùng thông tin audit. Giữ khóa dòng hàng ổn định và thiết kế việc chạy lại theo cùng snapshot. Với file thiếu hoặc không hợp lệ, đánh dấu lỗi batch và trả mã thoát khác 0.
3. Kiểm tra logic khi ETL dừng sau khi đã ghi một phần. Chọn cơ chế công bố Gold có ranh giới rõ, ví dụ ghi vào vùng staging rồi cập nhật các bảng phục vụ API trong cùng transaction cuối. Cập nhật watermark sau khi công bố thành công nếu pipeline có nạp tăng dần. Dashboard tiếp tục đọc bộ dữ liệu hoàn chỉnh trước đó trong lúc batch mới xử lý.
4. Chặn hai lần nạp cùng snapshot chạy đồng thời bằng khóa ở database hoặc ràng buộc nhận việc. Ghi log có `batch_id`, bước xử lý, thời lượng và số dòng. Giữ thao tác reset của importer cho môi trường dev và không dùng thao tác đó trong workflow deploy.
5. Cố ý dừng một batch trong dev. Chạy lại cùng đầu vào, kiểm tra số dòng Gold, doanh thu, số phiên bản SCD2 và audit. Xác nhận lỗi không làm đổi số liệu dashboard đang phục vụ.

**Hoàn thành khi** một batch lỗi có thể được chẩn đoán và chạy lại, dữ liệu đã công bố vẫn nhất quán, và cùng đầu vào không sinh thêm dòng Gold hoặc phiên bản SCD2 ngoài dự kiến.

## Giai đoạn 5 · Deploy từ GitHub lên AWS · Tuần 7–8

**Hạ tầng**

- Dùng Terraform tạo VPC, security groups, ECR, ECS, RDS, ALB, CloudWatch log groups và hai bucket S3 riêng cho frontend và dữ liệu nguồn. Chọn một region phù hợp, lập ước lượng chi phí riêng cho hạ tầng chạy liên tục và cấu hình AWS Budget. Ghi tài nguyên nào có thể tắt khi không demo. [AWS Budgets](https://docs.aws.amazon.com/cost-management/latest/userguide/budgets-managing-costs.html)
- Đặt RDS trong mạng riêng và giới hạn truy cập từ API, ETL và task migration. Dùng IAM role riêng cho task ETL đọc prefix S3 được phép. Lấy thông tin kết nối từ Secrets Manager. Cấu hình đường mạng để ECS tasks lấy image, ghi log và đọc nguồn.
- Cấu hình frontend từ S3 riêng tư qua CloudFront. Chuyển `/api/*` sang ALB, cấu hình chuyển tiếp query string cần thiết và tắt cache cho API trong bản đầu. Bật HTTPS, kiểm tra route tĩnh và deep link của frontend nếu dùng client-side routing. [CloudFront và S3](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-s3.html)

**Release**

- Workflow PR chạy lint, type check, các kiểm tra KPI và migration, sau đó build API, ETL và frontend. CI dùng dữ liệu nhỏ để chạy lặp lại nhanh.
- Workflow release xác thực AWS qua GitHub OIDC với role giới hạn cho repo/môi trường deploy. Build và push image gắn commit SHA; xác định được image nào đang phục vụ trước khi cập nhật. [GitHub Actions OIDC](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)
- Chạy Flyway bằng ECS task một lần. Xác nhận task đã dừng với mã thoát thành công trước khi cập nhật ECS service. Dùng migration tương thích với phiên bản API trước trong phạm vi một release có rollback. Bật rollback của ECS khi service mới không đạt health checks. [ECS deployment circuit breaker](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/deployment-circuit-breaker.html)
- Đưa một snapshot Olist lên S3 và chạy ECS ETL task thủ công. Xác nhận audit thành công và số liệu khớp baseline. Deploy frontend và kiểm tra URL HTTPS, API, bộ lọc ngày và liên kết giữa các trang.

**Hoàn thành khi** có URL demo HTTPS với dữ liệu thật, một release chạy được từ GitHub, migration có kết quả rõ và commit SHA của API có thể truy ngược từ release.

## Giai đoạn 6 · Giám sát, cảnh báo và khôi phục · Tuần 9

**Đầu việc theo thứ tự**

1. Tạo bảng giám sát cho HTTP 5xx, độ trễ API, số ECS tasks khỏe, thời lượng batch, số dòng bị loại và lần nạp thành công gần nhất. Bắt ECS task stop event để phát hiện container chết cả khi tiến trình không kịp cập nhật audit. Dùng audit để biết batch nghiệp vụ thành công hay thất bại.
2. Cấu hình cảnh báo cho API lỗi liên tục, batch lỗi và quá hạn dữ liệu nếu đang có lịch cập nhật. Đặt ngưỡng ban đầu theo số đo và ghi lý do chọn.
3. Giữ nút chạy trên AWS hoặc workflow nội bộ cho dữ liệu Olist tĩnh. Bật EventBridge Scheduler khi có lịch cập nhật thực tế hoặc khi demo một lịch có thời hạn. Phân biệt lỗi gửi lệnh chạy và lỗi bên trong container. Nếu có nhiều bước phụ thuộc, xem xét Step Functions sau khi một task chạy ổn định. [EventBridge Scheduler](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/tasks-scheduled-eventbridge-scheduler.html) · [ECS và Step Functions](https://docs.aws.amazon.com/step-functions/latest/dg/connect-ecs.html)
4. Diễn tập xử lý ba tình huống trong môi trường thử: ETL lỗi rồi chạy lại, API release không qua health check và khôi phục RDS từ backup sang instance thử. Sau khi restore, đối chiếu vài KPI và batch gần nhất. [RDS automated backups](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_WorkingWithAutomatedBackups.html)
5. Viết runbook ngắn ghi cách xem log theo batch, deploy image cũ, tìm snapshot nguồn, chạy lại pipeline và thu dọn hạ tầng thử.

**Hoàn thành khi** một alert thử dẫn đến log đúng batch, service có thể quay lại bản chạy được và có bằng chứng restore kiểm tra được.

## Giai đoạn 7 · Đóng gói portfolio và phát hành v1.0 · Tuần 10

- Cập nhật README với mô tả dự án, sơ đồ hệ thống, link demo, ảnh ba màn hình, cách chạy local trên Windows và cách lấy dữ liệu đúng nguồn. Tài liệu API, KPI và runbook đặt trong `docs/`.
- Chuẩn bị bản demo 3–5 phút theo một trình tự: lọc doanh số → mở một đơn nhiều mặt hàng → xem batch tạo dữ liệu → chỉ ra DQ/audit → xem một release GitHub Actions.
- Công bố các số đo thực tế đã ghi, gồm phạm vi ngày, số đơn, số dòng Gold, thời gian ETL và độ trễ API. Ghi rõ môi trường đo và kích thước dữ liệu.
- Chạy thử hướng dẫn từ bản clone sạch trong môi trường riêng. Kiểm tra URL demo và tài liệu trước khi gắn tag `v1.0.0`.

**Hoàn thành khi** một người xem có thể mở demo, hiểu KPI được tính thế nào, chạy local theo README và hiểu quy trình từ source file đến release và vận hành.

## Sprint đầu tiên

| Thứ tự | Issue | Kết quả có thể review |
| --- | --- | --- |
| 1 | Ghi nhận baseline local | Lệnh chạy, `batch_id`, số dòng từng lớp và truy vấn đối chiếu |
| 2 | Chốt grain và định nghĩa KPI | Tài liệu metric, một ví dụ đơn nhiều mặt hàng và đối chiếu số đơn Olist |
| 3 | Sửa đường dẫn Flyway trong CI | Workflow đọc migration trong `core/db/migration`, so sánh với schema local |
| 4 | Làm định danh đơn nguồn và API summary | Truy vấn báo cáo có `source_order_id`, API trả doanh thu và số đơn có thể đối chiếu |
| 5 | Nối trang Overview đầu tiên | Một màn hình dùng API thật và KPI đổi theo khoảng ngày |

Sau v1.0, ưu tiên tính năng theo mục tiêu tiếp theo. dbt phù hợp khi có nhiều phép biến đổi SQL cần quản lý và kiểm tra. Step Functions phù hợp khi pipeline tách thành nhiều task phụ thuộc. Phân quyền trong ứng dụng phù hợp khi có người dùng cần quyền quản trị. Cache và tối ưu sâu bắt đầu từ số đo truy vấn thực tế.
