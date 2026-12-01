# HotelGenie · Bàn giao nhóm sau Phase 2

**Nhánh tính năng:** `feat/week13-core-api` · **Đích PR:** `project`.

## Trạng thái và kiến trúc

- **Phase 0:** Kiểm kê repository, đối chiếu tài liệu tuần 12, lập ma trận và backlog. Việc xác nhận rubric chính thức còn chờ `SOA-report-T13.pdf`.
- **Phase 1:** Docker Compose chạy năm Flask service, Nginx Gateway, PostgreSQL 16 và Redis. Migration có ledger/checksum và khóa giao dịch; mỗi service có database role giới hạn theo schema.
- **Phase 2:** 11 operation public và 2 internal đọc/ghi dữ liệu thật. Auth sở hữu user/JWT, Hotel sở hữu catalog và snapshot phòng, Booking sở hữu lịch đặt, giá snapshot, idempotency và outbox. Hotel gọi Booking để đọc availability; Booking gọi Hotel để đọc snapshot. Hai handler internal chỉ truy cập DB của service nhận.
- Review và AI có scaffold. Review sẽ sở hữu nội dung/trạng thái kiểm duyệt. AI sẽ xử lý tìm kiếm prompt, moderation và Nearby qua adapter Gemini/Places. React + Vite sẽ gọi Gateway. Redis hiện chạy smoke, các event Booking đang nằm trong outbox PostgreSQL. [Phase 1](01-infrastructure-report.md) · [Phase 2](02-core-api-report.md)

## API đã triển khai

| Service | Operation ID | Method và path |
| --- | --- | --- |
| Auth | registerUser | `POST /api/v1/auth/register` |
| Auth | issueToken | `POST /api/v1/auth/token` |
| Auth | getCurrentUser | `GET /api/v1/users/me` |
| Hotel | listHotels | `GET /api/v1/hotels` |
| Hotel | getHotel | `GET /api/v1/hotels/{hotel_id}` |
| Hotel | listHotelRooms | `GET /api/v1/hotels/{hotel_id}/rooms` |
| Hotel | getRoom | `GET /api/v1/rooms/{room_id}` |
| Hotel internal | getRoomBookingSnapshot | `GET /internal/v1/rooms/{room_id}/booking-snapshot` |
| Booking | createBooking | `POST /api/v1/bookings` |
| Booking | listMyBookings | `GET /api/v1/bookings` |
| Booking | getMyBooking | `GET /api/v1/bookings/{booking_id}` |
| Booking | cancelMyBooking | `PATCH /api/v1/bookings/{booking_id}` |
| Booking internal | checkRoomAvailability | `POST /internal/v1/availability/check` |

[Public OpenAPI](../contracts/openapi-public.yaml) · [Internal OpenAPI](../contracts/openapi-internal.yaml) · [Event schema](../contracts/events/)

## Clone, chạy và kiểm thử

Cần Docker Desktop chạy Linux containers, Docker Compose v2+ và Python 3.12. Clone từ Git remote của nhóm sau khi nhánh đã được đưa lên remote. Các lệnh dưới đây dùng project thử, volume riêng và port loopback 18085. Chọn tên/port khác nếu đang sử dụng chúng.

```powershell
git clone --branch feat/week13-core-api https://github.com/hungphanne/HK1_2627_INT3505E_2_Group8.git HotelGenie
cd HotelGenie
python -B scripts/init_local_env.py --output .env.team-test --gateway-port 18085
docker compose --env-file .env.team-test -p hotelgenie-phase2-team config --quiet
docker compose --env-file .env.team-test -p hotelgenie-phase2-team up --build -d --wait --wait-timeout 150
curl.exe -fsS http://127.0.0.1:18085/healthz
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r tests/phase2-requirements.txt
.\.venv\Scripts\python.exe -B docs/contracts/validate_contracts.py
python -B tests/smoke.py --project hotelgenie-phase2-team --env-file .env.team-test --gateway http://127.0.0.1:18085
$env:HOTELGENIE_TEST_PROJECT = 'hotelgenie-phase2-team'
$env:HOTELGENIE_TEST_ENV = '.env.team-test'
$env:HOTELGENIE_TEST_GATEWAY = 'http://127.0.0.1:18085'
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q -s -rA tests/test_core_api.py
```

Test có bước dừng service và tiêm lỗi outbox trong DB thử. Chỉ chạy trên project có seed và tên bắt đầu bằng `hotelgenie-phase2-`. Test kiểm tra Gateway trùng port đã publish của project. Để dừng stack, dùng `docker compose --env-file .env.team-test -p hotelgenie-phase2-team down` và giữ volume. [Runbook](local-development.md)

## Migration và seed

`up --build` chạy migration job trước service. Version `001_initial.sql` dựng schema và constraint; `003_booking_creation_response.sql` thêm body 201 bất biến cho replay, có backfill từ booking cũ. `DEMO_SEED=1` chạy `002_demo_seed.sql` với 2 khách sạn/8 phòng. Dùng cùng project và env để nâng cấp volume hiện có; file env mới có mật khẩu khác. Xem `logs migrate` hoặc chạy `docker compose --env-file .env.team-test -p hotelgenie-phase2-team run --rm --no-deps migrate` để kiểm tra ledger và seed lặp. [SQL](../data-design/) · [Log migration](evidence/pre-pr/migration.txt)

## Kịch bản demo

1. Đăng ký A và B, kỳ vọng `201`. Login A và gọi `users/me` với JWT, kỳ vọng `200`; bỏ JWT nhận `401`.
2. Tra khách sạn/phòng theo ngày tương lai và sức chứa, kỳ vọng `200`. Dùng UUID và giá phòng từ response.
3. Tạo booking với `Idempotency-Key`, kỳ vọng `201`, `Location`, giá VND bằng giá đêm × số đêm. GET detail và list của A trả `200`.
4. Gửi lại đúng key/body, kỳ vọng `201`, cùng booking và header `Idempotent-Replayed: true`. Key cũ với body khác trả `409`. Key khác với lịch trùng trả `409 BOOKING_OVERLAP`.
5. Login B rồi xem/hủy booking của A, kỳ vọng `404`. A gửi PATCH với body `{"status":"cancelled"}` hai lần, cả hai trả `200`. Tra availability thấy phòng xuất hiện lại.
6. Trình bày hai ca chạy đồng thời và outbox PostgreSQL trong log. `published_at` vẫn rỗng cho đến khi Phase 3 có relay. [Kết quả HTTP và SQL](evidence/pre-pr/pytest.txt)

## Chính sách và giới hạn

Phòng vật lý, khoảng nửa mở, PostgreSQL exclusion constraint và giá snapshot là mặc định thiết kế đang dùng. HS256 user và JWT máy dùng hai khóa độc lập ở local, mỗi service xác minh credential nhận được. Access token sống 15 phút. Múi giờ `Asia/Ho_Chi_Minh`, ngày check-in từ hôm nay, chỉ hủy trước ngày check-in và `404` cho khác owner. TTL và cutoff cần xác nhận trước production. Cần chốt refresh/revoke, key rotation và chính sách khóa ký giữa service. Hotel batch tối đa 100 ID và cần đo khi catalog lớn. Trong lúc thay container backend, Nginx có thể trả 503 ngắn hạn khi cập nhật DNS. [Nhật ký quyết định](decision-log.md)

## Việc còn lại và nghiệm thu

Mọi vai trò TV1–TV5 là **đề xuất theo kế hoạch tuần 12**, cần nhóm xác nhận trên issue. Bảng này không ghi nhận người đã nhận việc hay đóng góp.

| Hạng mục | Phụ thuộc | Nghiệm thu | Đề xuất đầu mối |
| --- | --- | --- | --- |
| **Phase 3 · Redis Streams** | Booking outbox, schema event và chính sách stream/group | Publisher publish từ outbox với event ID ổn định, retry/backoff khi Redis lỗi; consumer ACK sau commit, reclaim pending, DLQ sau ngưỡng và dedupe theo event ID. Test lỗi publish, crash giữa publish và cập nhật, replay và recovery. | TV4 + TV1, TV3 review contract |
| **Frontend · React/Vite** | Public core API qua Gateway; UI có thể bắt đầu với mock | Login, tìm phòng, tạo/xem/hủy chạy qua Gateway; hiện loading/Problem, giữ key cho retry, cập nhật phòng trống sau hủy. | TV1, TV3 review |
| **Phase 4 · QA, Newman và CI** | Core/Redis contracts, stack thử và dataset | Collection đăng ký đến hủy qua Gateway; assert status/body/headers, owner và lỗi dependency; thêm ca dữ liệu biên/contract; chạy GitHub Actions từ PR thật và lưu kết quả thực. | Cả nhóm, TV1 điều phối, TV3 phụ trách hợp đồng |
| **Phase 5 · Báo cáo, slide, demo** | Evidence thật, PDF rubric, kết quả QA | Đối chiếu rubric, soạn báo cáo tuần 13 và slide, tập demo stack sạch, ghi đóng góp từ commit/issue/PR có thật. | Cả nhóm, TV1 điều phối theo đề xuất |
| **Review** | JWT, chốt eligibility và quyền xem moderation, Phase 3 cho moderation async | Submit pending, không lộ review chưa approved, ghi outbox, nhận moderation đúng version và dedupe. | TV2, TV5 review |
| **AI** | Hotel/Booking search, schema AI và event Review | Gemini adapter có fake, parse prompt thành filter; dữ liệu phòng/giá từ core API; kết quả moderation đúng schema và kiểm thử sự kiện lặp. | TV5, TV2 review |
| **Places** | Tọa độ Hotel, adapter và quyết định live provider | Nearby lọc theo bán kính, provider lỗi chuyển seed có cờ nguồn; test fake và công bố kết quả live riêng. | TV5 + TV4, TV3 review |

Mã nguồn theo `services/<service>/app/api/routes.py`; guard và REST client trong `services/shared/`; build/migration trong `compose.yaml`, `gateway/`, `infra/db/`; kiểm thử trong `tests/`. [Kế hoạch tuần 12](../07-implementation-plan.md) · [Audit](00-repository-audit.md) · [Kết quả pre-PR](04-pre-pr-review.md)
