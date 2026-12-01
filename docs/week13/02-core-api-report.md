# HotelGenie · Phase 2 — Báo cáo triển khai core API

**Nhánh:** `feat/week13-core-api` · **Baseline Phase 1:** `3c42213` · **Kiểm chứng:** 01/12/2026, Docker Compose project `hotelgenie-phase2-core`, Gateway `127.0.0.1:18084`, PostgreSQL 16.

**Kết quả:** Hiện thực **13 operation theo OpenAPI**, gồm 11 public và 2 internal. Luồng đăng ký → đăng nhập → tìm phòng → đặt/xem/hủy → kiểm tra lại khả dụng đã chạy qua Nginx và PostgreSQL. Booking ghi outbox trong cùng giao dịch với thay đổi trạng thái. Publisher Redis thuộc Phase 3.

## 1. Chức năng theo dịch vụ

| Dịch vụ | Operation ID | Chức năng |
| --- | --- | --- |
| Auth · 3 public | `registerUser`, `issueToken`, `getCurrentUser` | Kiểm tra và chuẩn hóa email, lưu hash scrypt, chặn đăng ký trùng bằng index PostgreSQL, login bằng tài khoản lưu trong DB, cấp JWT, đọc hồ sơ theo subject. |
| Hotel · 4 public | `listHotels`, `getHotel`, `listHotelRooms`, `getRoom` | Truy vấn catalog thật. Lọc thành phố, số khách, giá, ngày theo operation, sắp xếp ổn định và tính total trên tập đã lọc. Public ẩn phòng và khách sạn inactive. |
| Hotel · 1 internal | `getRoomBookingSnapshot` | Đọc UUID, sức chứa, giá và trạng thái phòng/khách sạn từ Hotel DB. ID không tồn tại trả 404. Snapshot phản ánh inactive bằng `active=false` và chỉ dùng Hotel DB. |
| Booking · 4 public | `createBooking`, `listMyBookings`, `getMyBooking`, `cancelMyBooking` | Lấy snapshot qua REST, xác minh ngày/sức chứa, tính giá VND và ghi PostgreSQL. Booking của người khác trả 404. Hủy idempotent và giải phóng phòng. |
| Booking · 1 internal | `checkRoomAvailability` | Truy vấn booking confirmed giao với khoảng ngày nửa mở. Giới hạn 100 UUID mỗi batch. Hotel chọn phòng catalog hợp lệ trước khi gửi batch. |

Giữ Phase 1 với 5 Flask service, Nginx ingress, database role theo schema, Redis và scaffold Review/AI/Places. Hotel → Booking availability chỉ truy vấn Booking DB. Booking → Hotel snapshot chỉ truy vấn Hotel DB. Không thêm foreign key xuyên schema.

## 2. Nghiệp vụ và bảo mật

- JWT người dùng giữ cấu hình HS256 của Phase 1 và TTL tạm thời 15 phút. Kiểm tra chữ ký, expiry, issuer, audience và subject UUID. JWT máy dùng khóa riêng, TTL 30 giây, audience đúng service và subject đúng caller. Guard chạy ở service nhận và Gateway chặn ingress internal.
- Đăng ký email chuẩn hóa duy nhất theo index case-insensitive. Thông báo credential sai dùng chung. DTO public không chứa hash. Login trả access token theo hợp đồng và `Cache-Control: no-store`. Bằng chứng chỉ lưu method, path, status, mã lỗi và kết quả assertion.
- Khoảng lưu trú `[check_in, check_out)` cho phép lịch liền kề. Tạm thời cho phép check-in từ hôm nay theo `Asia/Ho_Chi_Minh`. Chuyển confirmed → cancelled chỉ trước ngày check-in theo đề xuất SRS DEC-04. PATCH đã hủy vẫn 200. Giá snapshot và số đêm quyết định tổng VND phía server.
- Hotel lọc availability trước pagination. HTTP nội bộ có timeout socket 2 giây. Dependency lỗi hoặc sai cấu trúc trả 503. Không có dữ liệu thay thế cho availability hay snapshot.
- POST booking serialize theo khóa owner + route + key bằng PostgreSQL advisory transaction lock. Hash dùng giá trị canonical của UUID/ngày/số khách. Key tương đương trả body 201 gốc và cùng `Location`, kèm `Idempotent-Replayed: true`; key cũ gửi payload khác trả 409. Exclusion constraint trên confirmed quyết định khi hai key khác nhau tranh cùng lịch.
- Booking và outbox được commit trong cùng giao dịch. Event có ID ổn định theo row, correlation UUID từ request và được kiểm tra theo JSON Schema trước khi ghi. Cancel dùng row lock để chỉ có một chuyển trạng thái và một event. [Chính sách tạm thời và các quyết định Phase 1](decision-log.md)

## 3. Hợp đồng và migration

Hai YAML vẫn có 15 public và 2 internal operation, giữ path, operation ID, DTO, headers và các schema event. Bổ sung response 400 Problem JSON cho tham số phân trang sai của `listMyBookings`. Kiểm tra semantic OpenAPI và bốn schema/ví dụ event đều đạt. Pytest kiểm tra status, media type và schema cho cả 13 operation đã triển khai.

Migration `003_booking_creation_response.sql` thêm `response_body JSONB` vào `booking.idempotency_keys` và ràng buộc bản ghi thành công 201 cần body object và booking ID. Migration dựng lại bản ghi thành công cũ từ các trường bất biến với trạng thái tạo confirmed. Response mới được lưu trong cùng transaction và dùng để replay ngay cả khi booking đã hủy. Runner giữ advisory lock, checksum và ledger. `001_initial.sql` và `002_demo_seed.sql` giữ nguyên.

## 4. Tệp thay đổi

| Khu vực | Tệp |
| --- | --- |
| Handler | `services/{auth-service,hotel-service,booking-service}/app/api/routes.py` |
| Hạ tầng dùng chung | `services/shared/{database,factory,http,security,internal,validation}.py` |
| Build và migration | `.dockerignore`, `services/requirements.txt`, requirements Auth/Booking, Dockerfile Booking, `infra/db/{migrate.py,Dockerfile}`, `docs/data-design/003_booking_creation_response.sql` |
| QA và CI | `tests/{test_core_api.py,phase2-requirements.txt,smoke.py,service_probe.py}`, `.github/workflows/ci.yml` |
| Hợp đồng và hướng dẫn | `docs/contracts/openapi-public.yaml`, `README.md`, `docs/{04-api-events,08-development-testing}.md`, audit, decision log, runbook và báo cáo/bằng chứng Phase 2 |

## 5. Lệnh xác minh đã chạy

Kiểm tra backfill chạy psql trên database thử mới. Áp dụng SQL 001, thêm fixture booking cancelled và idempotency 201, áp dụng SQL 003, rồi kiểm tra body confirmed và tổng tiền.

Các lệnh dưới đây dùng file env local bị Git bỏ qua. Cùng project được dùng lại khi sửa lỗi và chạy lại migration, không xóa volume phát triển.

```powershell
docker info --format '{{.ServerVersion}}'
python -B scripts/init_local_env.py --output .env.phase2-core --gateway-port 18084
docker compose --env-file .env.phase2-core -p hotelgenie-phase2-core config --quiet
docker compose --env-file .env.phase2-core -p hotelgenie-phase2-core up --build -d --wait --wait-timeout 150
python -m pip --disable-pip-version-check install --target .venv/phase2-packages -r docs/contracts/requirements.txt 'pytest>=8,<10'
$env:PYTHONPATH = '.venv/phase2-packages'
$env:HOTELGENIE_TEST_PROJECT = 'hotelgenie-phase2-core'
python -X utf8 -B docs/contracts/validate_contracts.py
python -X utf8 -B -m pytest -q -x -s -rA --tb=short tests/test_core_api.py
docker compose --env-file .env.phase2-core -p hotelgenie-phase2-core ps -a
docker compose --env-file .env.phase2-core -p hotelgenie-phase2-core images
docker compose --env-file .env.phase2-core -p hotelgenie-phase2-core logs --no-color migrate
docker compose --env-file .env.phase2-core -p hotelgenie-phase2-core run --rm --no-deps migrate
python -X utf8 -B tests/smoke.py --project hotelgenie-phase2-core --env-file .env.phase2-core --gateway http://127.0.0.1:18084
docker run --rm --mount type=bind,source=D:/HK1_2627_INT3505E_2_Group8,target=/repo,readonly -w /repo rhysd/actionlint:1.7.7 .github/workflows/ci.yml
```

## 6. Kết quả

| Trạng thái | Hạng mục | Bằng chứng |
| --- | --- | --- |
| PASS | Build và khởi động Compose | 6 image ứng dụng/migration build được. 5 Flask service, PostgreSQL, Redis và Gateway healthy. Job migrate thoát mã 0. [Compose](evidence/phase2/compose.txt) |
| PASS | Migration và seed | Version 001/003 áp dụng trên volume mới, lần chạy lặp nhận cả hai version đã áp dụng. Seed giữ 2 hotel và 8 room. DB thử riêng với dữ liệu theo schema 001 xác nhận 003 backfill body 201 confirmed cho booking cancelled. [Migration](evidence/phase2/migrations.txt) |
| PASS | OpenAPI và event schemas | 15 public + 2 internal hợp lệ. Kiểm tra 4 event schema, 4 event example và 2 fixture booking. [Contracts](evidence/phase2/contracts.txt) |
| PASS | E2E qua Gateway | **9 Pytest đạt trong 39,84 giây**. Ca E2E đăng ký A/B, login, me, tìm ngày tương lai, POST 201 + Location, GET/list, replay, overlap 409, GET/PATCH chéo owner 404, PATCH hai lần 200 và phòng xuất hiện trở lại. Booking ID lấy từ response. SQL xác nhận owner, giá snapshot, tổng tiền và trạng thái. [Pytest/HTTP](evidence/phase2/pytest.txt) |
| PASS | Cạnh tranh PostgreSQL | Hai request cùng phòng/lịch, khác key trả 201/409. Cùng key trả 201/201 với một replay và cùng body. Mỗi ca xác nhận một booking confirmed, một idempotency row và một event created. Lịch liền kề được chấp nhận. [Pytest/HTTP](evidence/phase2/pytest.txt) |
| PASS | Outbox và rollback | Cố ý gây lỗi INSERT outbox trên DB thử nghiệm, HTTP 500 và SQL xác nhận 0 booking, 0 idempotency row, 0 outbox cho tài khoản test. Retry sau khi bỏ lỗi thành công. Hủy lặp và replay sau hủy để lại đúng một created và một cancelled; UUID event created giữ nguyên. Các hàng vẫn ở trạng thái unpublished. [Pytest/HTTP](evidence/phase2/pytest.txt) |
| PASS | Internal và dependency | Hai internal operation trả 401 khi thiếu credential, 200 với credential máy. Tạm dừng Booking rồi Hotel trên stack riêng, caller trả 503 và không trả dữ liệu thay thế. Khởi động lại và thử lại cùng key thành công. [Pytest/HTTP](evidence/phase2/pytest.txt) |
| PASS | Smoke và kiểm tra phân quyền | Kiểm tra Gateway 404 cho internal, đúng Problem JSON, năm service health/readiness, quyền schema tách riêng, exclusion constraint và Redis smoke trên key thử nghiệm. [Smoke](evidence/phase2/smoke.txt) |
| FAIL → PASS | Các lượt chạy trước | Catalog trả 500 do map ORM giữ tham chiếu yếu đến class khi reflect nhiều bảng. Giữ tham chiếu trong dict đã sửa lỗi. Lượt gọi ngay sau khi recreate backend nhận 503 trong thời gian Nginx cập nhật DNS. Assertion bộ lọc giá cũng được sửa để giữ điều kiện sức chứa của fixture. Smoke từng tìm request ID trong body 200; đã sửa sang kiểm tra header. Suite và smoke chạy lại đều đạt. |
| PASS | Kiểm tra workflow cục bộ | Actionlint 1.7.7 chấp nhận workflow đã thêm Pytest. [CI lint](evidence/phase2/ci-lint.txt) |
| NOT RUN | Redis business delivery, Newman và GitHub Actions remote | Redis smoke kiểm tra XADD/XLEN trên key riêng. Outbox booking đã xác minh trong PostgreSQL. Workflow đã thêm Pytest nhưng chưa chạy từ xa. |
| BLOCKED | Đối chiếu rubric học phần | Vẫn thiếu `SOA-report-T13.pdf`. |

## 7. Sẵn sàng sang Phase 3

Core đủ để Phase 3 xây relay Redis từ outbox. Cần chốt stream/group, retry, reclaim, DLQ và dedupe phía consumer. Tiếp theo là Review/AI/Places/frontend, Newman, kiểm chứng từ xa và xác nhận chính sách hủy/JWT trước production. JWT shared key vẫn là mặc định local. Hotel gom ứng viên trước khi gọi batch availability, phù hợp với catalog seed hiện tại; cần đo hiệu năng nếu tăng dữ liệu. Kịch bản nâng cấp riêng dùng bản ghi idempotency giả lập theo schema 001 trong PostgreSQL.
