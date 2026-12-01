# HotelGenie · Báo cáo Phase 1

[Repository HotelGenie](https://github.com/hungphanne/HK1_2627_INT3505E_2_Group8/tree/project) · Nhánh project tại baseline cục bộ 42693b3.

## Kết quả và phạm vi

Nền tảng Phase 1 chạy trên Docker Desktop với Python 3.12 và PostgreSQL 16. Dự án kiểm chứng `hotelgenie-phase1-verify` dùng volume mới và Gateway tại `127.0.0.1:18083`. Năm service có factory, blueprint, health/readiness, Problem JSON, logging và SQLAlchemy. Route nghiệp vụ đã phân tuyến nhưng trả `501`; route cần bearer trả `401` khi token thiếu hoặc sai. Review và AI ở mức scaffold.

Không tìm thấy PDF `SOA-report-T13.pdf` trong repo hoặc các vị trí liên quan đã kiểm tra. Ma trận dùng bản yêu cầu do người dùng cung cấp. Chưa có biên bản phản hồi tuần 12 nên hạng mục ghi nhận nội dung và tác động của phản hồi ở trạng thái **BLOCKED**. [Ma trận kiểm toán](00-repository-audit.md)

## Kiểm chứng

| Trạng thái | Kiểm tra | Kết quả |
| --- | --- | --- |
| PASS | Hợp đồng | Script gốc chạy sau khi cài PyYAML và JSON Schema. Semantic validator chấp nhận hai YAML OpenAPI 3.0.3 với 15 public và 2 internal operation. Script mới kiểm tra 4 schema/4 ví dụ event và 2 fixture booking. |
| PASS | Compose và image | `config --quiet`, build 5 Flask image và 1 image migration, `up --wait` trên volume mới. PostgreSQL nhận kết nối, Redis PONG, Nginx config hợp lệ. Chỉ Gateway publish port, bind loopback. |
| PASS | HTTP và guard | 5/5 health và readiness qua HTTP; 15 public route tới đúng service. Gateway trả 404 cho cả hai internal endpoint và URI internal mã hóa. Smoke kiểm tra Problem JSON và các JWT thiếu, hết hạn, sai chữ ký hoặc audience. |
| PASS | Migration và seed | Lần đầu áp dụng `001_initial.sql`, có `btree_gist` và `pgcrypto`. Lần hai nhận version đã áp dụng và chạy lại seed, catalog vẫn 2 khách sạn/8 phòng. |
| PASS | ORM, phân quyền và constraint | 11 bảng được map dưới đúng 5 runtime role. Mỗi role có DML trên schema mình, không có CREATE và bị PostgreSQL từ chối đọc năm schema ngoài phạm vi kiểm tra. Booking chồng lấn trả SQLSTATE 23P01; lịch liền kề và booking cancelled hợp lệ. Test rollback dữ liệu thử. Kiểm tra catalog PostgreSQL xác nhận 0 FK xuyên schema và owner hg_owner. Redis Streams XADD/XLEN chạy trên key cô lập. |
| FAIL → PASS | Lượt smoke đầu | Câu SQL của test dùng tham số status đồng thời như varchar và text, gây `AmbiguousParameter`. Sửa test để bind `cancelled_at` riêng, sau đó chạy lại đầy đủ. Không sửa DDL. |
| NOT RUN | GitHub Actions remote, CRUD/E2E nghiệp vụ, worker | CI mới lint cục bộ và chạy các bước tương đương. Chưa push. API nghiệp vụ, token issuance, ownership và xử lý outbox là backlog. |

### Lệnh đã chạy

Chạy từ root repo. `--env-file` trỏ tới file local bị Git bỏ qua, và `-p` phân tách volume với dự án khác.

```powershell
python -B scripts/init_local_env.py --output .env.phase1-local --gateway-port 18083
docker compose --env-file .env.phase1-local -p hotelgenie-phase1-verify config --quiet
docker compose --env-file .env.phase1-local -p hotelgenie-phase1-verify build
docker compose --env-file .env.phase1-local -p hotelgenie-phase1-verify up -d --wait --wait-timeout 150
docker compose --env-file .env.phase1-local -p hotelgenie-phase1-verify ps -a
docker compose --env-file .env.phase1-local -p hotelgenie-phase1-verify logs --no-color migrate
docker compose --env-file .env.phase1-local -p hotelgenie-phase1-verify exec -T postgres pg_isready -h 127.0.0.1 -U postgres -d hotelgenie
docker compose --env-file .env.phase1-local -p hotelgenie-phase1-verify exec -T redis redis-cli ping
docker compose --env-file .env.phase1-local -p hotelgenie-phase1-verify exec -T gateway nginx -t
python -B tests/smoke.py --project hotelgenie-phase1-verify --env-file .env.phase1-local --gateway http://127.0.0.1:18083
docker compose --env-file .env.phase1-local -p hotelgenie-phase1-verify run --rm --no-deps migrate
python -B tests/smoke.py --project hotelgenie-phase1-verify --env-file .env.phase1-local --gateway http://127.0.0.1:18083
docker run --rm --mount type=bind,source=D:/HK1_2627_INT3505E_2_Group8,target=/src,readonly -w /src python:3.12-slim sh -ec 'python -m pip install -q -r docs/contracts/requirements.txt && python -B docs/contracts/validate_contracts.py'
docker run --rm --mount type=bind,source=D:/HK1_2627_INT3505E_2_Group8,target=/repo,readonly -w /repo rhysd/actionlint:1.7.7 .github/workflows/ci.yml
```

[Bằng chứng hợp đồng](evidence/contracts.txt) · [Hạ tầng và lần migration đầu](evidence/infrastructure.txt) · [Smoke](evidence/smoke.txt) · [Migration lặp](evidence/repeat-migration.txt) · [Smoke sau reseed](evidence/smoke-after-reseed.txt) · [Ownership và FK](evidence/db-boundaries.txt)

## Thay đổi và điều kiện cho Phase 2

- Hạ tầng mới nằm trong `compose.yaml`, `gateway/`, `infra/db/`, `services/`, `scripts/`, `tests/`, `.github/workflows/ci.yml`, `.env.example` và các file ignore.
- Hợp đồng được kiểm tra bởi `docs/contracts/validate_contracts.py` và manifest mới. Thêm ba fixture event minh họa. Giữ nguyên hai YAML, event schema và hai file SQL tuần 12. Đối chiếu trước khi sửa cho thấy YAML hợp lệ, còn tài liệu tuần 12 có khác biệt về `availability_verified` và timeout Booking. Phase 1 giữ YAML làm mốc. Mapping correlation ID dạng string sang UUID outbox vẫn cần chốt.
- Cập nhật README, audit, runbook và nhật ký quyết định. Không ghi nhận issue, PR, commit hoặc đóng góp cá nhân mới khi chưa có bằng chứng. Backlog hiện có vẫn nằm trong `docs/implementation/tasks.csv`. [Quyết định và vấn đề mở](decision-log.md)
- Hạ tầng **sẵn sàng để bắt đầu Phase 2**. Ưu tiên chốt JWT/service credential, tiếp theo triển khai register/token/me, Hotel catalog và internal snapshot/availability, rồi Booking create/read/cancel với ownership và idempotency. Cần test API nghiệp vụ, demo ít nhất ba thao tác liên quan và một ca lỗi, xác nhận tiến độ 60–70% MVP, hoàn thiện slide 5–7 trang và hồ sơ nộp sau khi có kết quả thật.
