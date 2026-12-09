# HotelGenie WP1 · Phase 1 · Redis Foundation

## Kiểm tra đầu vào

- Nhánh `feat/week14-redis-integration`, HEAD `837095b`. Lúc bắt đầu có ba báo cáo W14 chưa được Git theo dõi, gồm execution plan, baseline và progress audit. Nội dung các báo cáo được giữ nguyên.
- Đối chiếu execution plan mục A, C và D/WP1, baseline W14, SAD, Event Contracts và bốn schema v1. Compose đã có `redis:7-alpine` nội bộ, healthcheck `redis-cli ping` và `REDIS_URL=redis://redis:6379/0`. Docker Engine 29.8.2 (Linux) hoạt động sau khi khởi động Docker Desktop.
- Booking đã ghi `booking.created` và `booking.cancelled` vào `booking.outbox` trong cùng giao dịch với thay đổi nghiệp vụ. Outbox lưu UUID `id`, loại/phiên bản event, aggregate, correlation, JSONB payload, thời điểm tạo và trạng thái publish. Model `Outbox` phản ánh bảng từ PostgreSQL. Khi xây relay, ánh xạ `id → event_id`, `created_at → occurred_at` (UTC), thêm `producer=booking-service` và chuyển UUID sang chuỗi. [Booking routes](../../../services/booking-service/app/api/routes.py) · [DDL](../../data-design/001_initial.sql) · [Event Contracts](../../04-api-events.md)

## Triển khai và quyết định kỹ thuật

| Stream mặc định | Group mặc định | Event |
| --- | --- | --- |
| `hotelgenie:events:booking` | `booking-audit-v1` | `booking.created`, `booking.cancelled` |
| `hotelgenie:events:review-submitted` | `ai-moderation-v1` | `review.submitted` |
| `hotelgenie:events:review-moderated` | `review-moderation-v1` | `review.moderated` |

- **Chờ lead xác nhận theo ADR-03** cho ba cặp stream/group, mốc tạo group `0-0` và quy ước `hotelgenie:events:dlq:<group>` trước khi dùng làm giao kèo tích hợp chung. Foundation dùng các giá trị đề xuất trên. `0-0` cho phép group mới đọc backlog. `XGROUP CREATE ... MKSTREAM` tạo stream khi cần và bỏ qua đúng lỗi `BUSYGROUP` để giữ nguyên tiến độ của group đã tồn tại.
- Tạo client theo tiến trình từ `REDIS_URL` bắt buộc, hỗ trợ `redis://` và `rediss://`. Timeout kết nối và socket mặc định lần lượt là 2 và 5 giây, cấu hình qua `REDIS_CONNECT_TIMEOUT_SECONDS` và `REDIS_SOCKET_TIMEOUT_SECONDS`. Giá trị phải hữu hạn và dương. URL dùng path để chọn database và không nhận query options, để timeout và hành vi client có một nguồn cấu hình.
- Mỗi entry có field `event` chứa JSON envelope v1. Foundation dùng trực tiếp JSON Schema Draft 2020-12 và kiểm tra format UUID/date-time. Các image Booking, Review và AI đóng gói schema từ `docs/contracts/events`. Giữ UUID `event_id` khi phát lại để dedupe nghiệp vụ. Dùng Redis entry ID do `XADD` trả về để ACK/reclaim.
- Lỗi kết nối/timeout của helper tạo group và publish chuyển thành `RedisUnavailableError`, với các trường log `redis_operation`, `redis_stream`, `redis_error_type`. Log loại lỗi và tên stream, loại trừ URL, payload và nội dung exception gốc. Client dùng zero retry cho command. Một timeout khi publish để ngỏ khả năng Redis đã ghi entry, vì vậy relay phải giữ UUID khi thử lại.
- Phạm vi bàn giao gồm client, cấu hình, codec, topology, bootstrap group và lệnh publish đơn lẻ. Relay, business consumer, retry/reclaim/DLQ lifecycle thuộc các phase tiếp theo. Booking routes, database model và event schemas giữ nguyên.

## Giao diện dùng chung

Import từ `shared.redis_streams` trong service image.

| Giao diện | Cách dùng |
| --- | --- |
| `RedisSettings.from_env()`, `create_redis_client(settings=None)` | Tạo client có pool theo nhu cầu. Dùng lại trong worker và gọi `close()` khi dừng. Cấu hình sai báo `RedisConfigurationError`. |
| `STREAM_GROUPS`, `EVENT_STREAMS`, `EVENT_FIELD` | Tra group theo stream, stream theo loại event và key `event` trong entry. |
| `initialize_consumer_groups(client, stream=...)` | Tạo group cho stream của worker. Bỏ tham số `stream` để bootstrap toàn bộ topology. |
| `validate_event(envelope)`, `serialize_event(envelope)`, `deserialize_event(raw_event)` | Validate hoặc chuyển đổi dict ↔ JSON. Decode nhận `str` hoặc `bytes`. JSON hoặc envelope sai báo `InvalidEventError`. |
| `publish_event(client, envelope)` | Validate, định tuyến bằng `event_type` và gọi `XADD`. Trả Redis entry ID dạng chuỗi với client của Foundation. |
| `dlq_stream(group)` | Tạo tên key DLQ theo quy ước. |

### Tích hợp WP2 và WP3

- **WP2 Review** dùng `REVIEW_MODERATED_STREAM` và group từ `STREAM_GROUPS` khi bootstrap worker nhận moderation. Sau khi đọc, gọi `deserialize_event(fields[EVENT_FIELD])` và kiểm tra loại `review.moderated` trước khi chuyển vào `apply_moderation`. ACK bằng entry ID sau kết quả xử lý đã commit. Giữ outbox `review.submitted` để đối chiếu submission. Relay tương lai gọi `publish_event` với envelope được dựng từ outbox đã commit.
- **WP3 AI** dùng `REVIEW_SUBMITTED_STREAM` và group tương ứng. Validate rồi kiểm tra loại `review.submitted`. Dedupe theo submitted UUID và lưu kết quả/outbox bền vững trước ACK. Envelope `review.moderated` giữ correlation ID, chép `submission_version`, đặt `submission_event_id` bằng UUID đầu vào và giữ UUID output ổn định khi relay phát lại.
- Worker tự gọi các lệnh đọc/ACK từ client. Đặt thời gian `BLOCK` hữu hạn thấp hơn socket timeout và xử lý exception Redis ở vòng đọc.

## File tạo hoặc sửa

| Thay đổi | File |
| --- | --- |
| Tạo module dùng chung | `services/shared/redis_streams.py` |
| Đóng gói bốn schema v1 | `.dockerignore`, `services/{booking,review,ai}-service/Dockerfile` |
| Dependency validation cho Review và AI | `services/{review,ai}-service/requirements.txt` |
| Cấu hình timeout | `.env.example`, `compose.yaml` |
| Kiểm thử và dependency Redis client | `tests/test_redis_streams.py`, `tests/phase2-requirements.txt` |
| Báo cáo | `docs/week14/wp1/01-redis-foundation.md` |

## Lệnh kiểm thử

Chạy từ gốc repo. Đây là các lệnh PowerShell với dependency host có sẵn trong `.venv/phase2-packages`. Với môi trường mới, dùng dependency từ `tests/phase2-requirements.txt`.

```powershell
$env:PYTHONPATH = '.venv/phase2-packages'
docker run -d --name hotelgenie-wp1-redis-82e403 -p 127.0.0.1:18325:6379 redis:7-alpine redis-server --save "" --appendonly no
$env:HOTELGENIE_TEST_REDIS_URL = 'redis://127.0.0.1:18325/0'
python -B -m pytest -q -p no:cacheprovider tests/test_redis_streams.py
python -B docs/contracts/validate_contracts.py

python -B scripts/init_local_env.py --output .env.phase2-w14-wp1-82e403 --gateway-port 18324
docker compose --env-file .env.phase2-w14-wp1-82e403 -p hotelgenie-phase2-wp1-82e403 up --build -d --wait --wait-timeout 150
$env:HOTELGENIE_TEST_PROJECT = 'hotelgenie-phase2-wp1-82e403'
$env:HOTELGENIE_TEST_ENV = '.env.phase2-w14-wp1-82e403'
$env:HOTELGENIE_TEST_GATEWAY = 'http://127.0.0.1:18324'
python -B -m pytest -q -p no:cacheprovider tests/test_core_api.py
```

Mỗi lần lặp integration suite cần một Redis thử nghiệm mới và rỗng. Dùng tên container và cổng riêng cho lần chạy mới.

## Kết quả thực tế

| Kiểm tra | Kết quả |
| --- | --- |
| Docker Engine và Compose thử nghiệm | **PASS**, build sáu image, migration exit 0, gateway và các service healthy. |
| Redis Foundation trên host | **PASS**, 33/33 trong 0,53 giây, exit 0. Gồm cấu hình, codec bốn event v1, envelope sai, group init, init lặp, Redis connection failure và một ca Redis 7 thật đi qua cả ba stream với đọc/ACK và giữ nguyên tiến độ group. |
| OpenAPI và event contract validator | **PASS**, exit 0. 15 public và 2 internal operations, 2 ví dụ Booking, 4 event schema và 4 event example. |
| Core regression trên Compose riêng | **PASS**, 9/9 trong 49,53 giây, exit 0. |
| Kiểm tra trong image Booking, Review và AI | **PASS**, 3/3 import module, nạp bốn schema và PING Redis. Lượt kiểm tra đầu gặp Booking đã dừng do ca mô phỏng lỗi dependency của core suite. Chạy lại `docker compose ... up -d --wait --wait-timeout 60` trước khi kiểm tra cả ba image. |

Các suite trên có 0 FAIL và 0 SKIP.

## Blockers và kết luận

**READY cho Phase 2 của WP1.** Có thể bắt đầu relay Booking trên baseline `837095b`. Lead cần xác nhận topology theo ADR-03 trước khi WP2/WP3 dùng các giá trị này làm giao kèo tích hợp chung.
