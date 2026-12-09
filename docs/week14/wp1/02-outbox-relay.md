# HotelGenie WP1 · Phase 2 · Transactional Outbox Relay

## Tóm tắt triển khai

Nhánh `feat/week14-redis-integration`, HEAD `837095b`, tiếp tục trên thay đổi Phase 1 trong working tree. Đã đối chiếu execution plan W14, SAD ADR-03, Event Contracts, model `Outbox` và DDL Booking. Docker Engine 29.8.2 Linux chạy được trong môi trường kiểm thử.

`booking-relay` là tiến trình riêng, build từ Dockerfile Booking và chạy `python -m app.outbox_worker` với role `hg_booking`. Worker chỉ phản ánh `booking.outbox` và kết nối mạng backend. Nó tạo group `booking-audit-v1` từ `0-0` khi khởi động và phát `booking.created`, `booking.cancelled` vào `hotelgenie:events:booking`. PostgreSQL giữ lại toàn bộ outbox rows. DDL hiện tại đã có cột `published_at` và partial index theo `created_at,id` cho pending, đủ cho relay. Booking domain transaction và event schemas giữ nguyên.

Topology dùng các mặc định Phase 1. ADR-03 chờ lead xác nhận trước khi ghi Decision Log.

| Stream | Group hoặc quy ước |
| --- | --- |
| `hotelgenie:events:booking` | `booking-audit-v1` |
| `hotelgenie:events:review-submitted` | `ai-moderation-v1` |
| `hotelgenie:events:review-moderated` | `review-moderation-v1` |
| `hotelgenie:events:dlq:<group>` | Tên dự kiến theo group |

## Giao diện và cấu hình

| Giao diện | Hành vi |
| --- | --- |
| `RelaySettings.from_env()` | Đọc và kiểm tra cấu hình relay. |
| `outbox_envelope(row, producer)` | Dựng envelope từ các cột outbox hiện có. Lấy `id` làm UUID `event_id`, chuẩn hóa `created_at` sang UTC và giữ nguyên JSONB payload. |
| `OutboxRelay(session_factory, model, client, *, producer, stream, settings)` | Mỗi tiến trình tạo một relay với session factory và model của schema sở hữu. Tái sử dụng `create_redis_client()` và `publish_event()` của Phase 1. |
| `poll_once(stop=None)` | Xử lý một batch, trả về số hàng đã duyệt, gồm hàng schema sai. Lỗi Redis ném `RedisUnavailableError`. Lỗi transaction truyền theo SQLAlchemy. |
| `run(stop)` | Bootstrap group của stream, theo dõi tín hiệu dừng qua `threading.Event` và lặp poll với backoff. |

| Biến môi trường | Mặc định hoặc nguồn |
| --- | --- |
| `OUTBOX_RELAY_BATCH_SIZE` | `20`, chấp nhận số nguyên từ 1 đến 100 |
| `OUTBOX_RELAY_POLL_INTERVAL_SECONDS` | `1`, hữu hạn và dương |
| `OUTBOX_RELAY_MAX_BACKOFF_SECONDS` | `15`, hữu hạn và ít nhất bằng poll interval |
| `REDIS_URL`, `REDIS_CONNECT_TIMEOUT_SECONDS`, `REDIS_SOCKET_TIMEOUT_SECONDS` | Theo Phase 1, lần lượt là URL nội bộ của Compose, 2 và 5 giây |
| `DB_HOST`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Cấu hình Booking. Compose truyền `hg_booking` và `BOOKING_DB_PASSWORD`. |

Khởi động và dừng worker độc lập với Booking HTTP bằng hai lệnh dưới đây. Thêm `--env-file` và `-p` của môi trường trước tên lệnh con khi dùng project riêng. Profile `relay` giúp stack mặc định chạy với worker tắt. Worker chỉ tham gia backend và không mở cổng.

```powershell
docker compose --profile relay up --build -d booking-relay
docker compose --profile relay stop booking-relay
```

## Vòng đời giao dịch và đảm bảo giao nhận

1. Mỗi poll mở một transaction PostgreSQL. Truy vấn `published_at IS NULL` theo `created_at,id`, có `LIMIT` và `FOR UPDATE SKIP LOCKED`. Các replica có thể xử lý những hàng khác nhau khi khóa còn hiệu lực.
2. Relay dựng envelope, kiểm tra đúng stream và validate schema v1 qua codec Phase 1 rồi `XADD` field `event`. Chỉ đặt `published_at` sau khi Redis xác nhận. Event sai schema vẫn pending, ghi lỗi theo UUID/correlation và tiếp tục xử lý các hàng sau.
3. Khi Redis lỗi, relay đóng batch và commit các marker của những XADD đã xác nhận trước đó. Hàng thất bại và các hàng chưa xử lý vẫn pending. Backoff bắt đầu từ poll interval, tăng gấp đôi tới giới hạn và đặt lại sau poll thành công. Lỗi PostgreSQL rollback transaction qua context manager.
4. Cursor theo cặp `created_at,id` dịch qua các hàng đã xét sau khi commit và quay về đầu khi quét hết. Vì vậy ngay cả khi một batch chỉ chứa event sai, batch tiếp theo vẫn đến được các event hợp lệ phía sau.
5. Sau commit, log JSON ghi `event_id`, `correlation_id` và `redis_entry_id` cho publish thành công. Log lỗi chỉ chứa mã thông báo, ID và loại exception. SIGTERM/SIGINT ngắt vòng chờ, cho phép lệnh đang chạy kết thúc và commit marker đã xác nhận trước khi đóng kết nối.

**At-least-once.** Redis và PostgreSQL commit độc lập. Nếu XADD thành công nhưng transaction cập nhật marker rollback hoặc process chết, lần xử lý sau có thể tạo Redis entry ID khác với cùng envelope UUID và payload. Consumer tương lai dùng UUID để dedupe, entry ID để ACK.

## File tạo hoặc sửa

| Thay đổi | File |
| --- | --- |
| Tạo logic relay dùng chung và entrypoint Booking | `services/shared/outbox_relay.py`, `services/booking-service/app/outbox_worker.py` |
| Cấu hình deploy và env mẫu | `compose.yaml`, `.env.example` |
| Suite relay, override Compose loopback chỉ cho test và dependency host | `tests/test_outbox_relay.py`, `tests/compose.outbox-relay.yaml`, `tests/phase2-requirements.txt` |
| Báo cáo | `docs/week14/wp1/02-outbox-relay.md` |

## Lệnh kiểm thử

Chạy từ gốc repo trong PowerShell. Cài dependency host từ `tests/phase2-requirements.txt`. Lượt thực tế dùng `PYTHONPATH=.venv/relay-packages;.venv/phase2-packages`. Dùng project rỗng và cổng mới cho mỗi lượt chạy lại. Override relay chỉ bind PostgreSQL/Redis trên loopback với cổng test ngẫu nhiên.

```powershell
python -B scripts/init_local_env.py --output .env.phase2-relay-9e72 --gateway-port 18334
$env:COMPOSE_FILE = 'compose.yaml;tests/compose.outbox-relay.yaml'
$env:HOTELGENIE_TEST_PROJECT = 'hotelgenie-phase2-relay-9e72'
$env:HOTELGENIE_TEST_ENV = '.env.phase2-relay-9e72'
$env:HOTELGENIE_TEST_GATEWAY = 'http://127.0.0.1:18334'
docker compose --env-file $env:HOTELGENIE_TEST_ENV -p $env:HOTELGENIE_TEST_PROJECT config --quiet
docker compose --env-file $env:HOTELGENIE_TEST_ENV -p $env:HOTELGENIE_TEST_PROJECT up --build -d --wait --wait-timeout 120
docker compose --env-file $env:HOTELGENIE_TEST_ENV -p $env:HOTELGENIE_TEST_PROJECT --profile relay build booking-relay
python -B -m pytest -q -s -p no:cacheprovider tests/test_outbox_relay.py
Remove-Item Env:COMPOSE_FILE

docker run -d --name hotelgenie-wp1p2-foundation-9e72 -p 127.0.0.1:18336:6379 redis:7-alpine redis-server --save "" --appendonly no
$env:HOTELGENIE_TEST_REDIS_URL = 'redis://127.0.0.1:18336/0'
python -B -m pytest -q -p no:cacheprovider tests/test_redis_streams.py
python -B docs/contracts/validate_contracts.py

python -B scripts/init_local_env.py --output .env.phase2-wp1p2-core-9e72 --gateway-port 18335
$env:HOTELGENIE_TEST_PROJECT = 'hotelgenie-phase2-wp1p2-core-9e72'
$env:HOTELGENIE_TEST_ENV = '.env.phase2-wp1p2-core-9e72'
$env:HOTELGENIE_TEST_GATEWAY = 'http://127.0.0.1:18335'
docker compose --env-file $env:HOTELGENIE_TEST_ENV -p $env:HOTELGENIE_TEST_PROJECT up --build -d --wait --wait-timeout 120
python -B -m pytest -q -p no:cacheprovider tests/test_core_api.py
```

## Kết quả thực tế

| Kiểm tra | Trạng thái |
| --- | --- |
| Compose config, build và khởi động hai stack riêng | **PASS**, migration exit 0 và Gateway healthy ở cả hai stack. |
| Relay unit và integration | **PASS 11/11** trong 7,56 giây, exit 0. Gồm cấu hình, backoff, A/B, C, D, E và F. |
| Redis Foundation | **PASS 33/33** trong 0,74 giây, exit 0. |
| Contract validator | **PASS**, exit 0. Gồm 15 public và 2 internal operations, 2 ví dụ Booking, 4 event schemas và 4 event examples. |
| Core regression với relay tắt | **PASS 9/9** trong 42,35 giây, exit 0. |

Các lượt xác minh cuối có 0 FAIL và 0 SKIP. Lượt unit thử đầu tiên gặp 6 lỗi setup vì import fixture Compose tự chạy từ suite core. Fixture gateway được chuyển vào phần thiết lập riêng của integration relay trước khi chạy lại.

### Bằng chứng PostgreSQL và Redis

| Ca | Quan sát |
| --- | --- |
| A/B · POST 201 và PATCH 200 | Hai outbox rows ban đầu pending, sau worker có `published_at`. Redis có đúng hai envelope schema-valid cho hai UUID của booking, payload khớp PostgreSQL. Group bắt đầu `0-0`. Worker dừng bằng SIGTERM và thoát mã 0. |
| C · Mất kết nối Redis | Kết nối tới endpoint thử không lắng nghe làm XADD thất bại. Marker vẫn NULL và Redis thử chưa có entry cho UUID. Đổi lại endpoint Redis đang hoạt động rồi poll lại, marker có giá trị và Redis có một entry. |
| D · Lỗi sau XADD | Ép PostgreSQL lỗi trong bước commit sau khi flush marker. Marker rollback về NULL, Redis còn entry đầu. Relay mới tạo entry thứ hai với UUID/envelope giống hệt và Redis entry ID khác. Bảng Booking vẫn có một hàng cho ID đó. |
| E · Hai relay đồng thời | Dừng relay thứ nhất tại XADD khi còn giữ khóa. Relay thứ hai publish hàng tiếp theo có cùng thời điểm tạo. Sau khi nhả khóa, Redis có một entry cho mỗi UUID và cả hai marker được commit. |
| F · Schema sai | Hai outbox rows sai payload vẫn có marker NULL, có log lỗi theo UUID và không có entry Redis. Row tiếp theo được publish với batch size 1. |

Truy vấn cuối lượt trên project `hotelgenie-phase2-relay-9e72` ghi nhận 7 hàng published và 2 pending. `booking.created` có 2 published và 0 pending, `booking.cancelled` có 5 published và 2 pending. `XLEN hotelgenie:events:booking` trả 8 do ca D tạo thêm một entry. `XINFO GROUPS` trả `booking-audit-v1`, `last-delivered-id=0-0`, 0 consumer, 0 pending trong PEL và lag 8.

Đã dừng hai Compose project và Redis thử nghiệm sau khi thu thập bằng chứng. Database và volume được giữ lại.

## Bàn giao WP2 và WP3

- Mỗi service truyền model outbox của chính mình cùng session factory dùng DB role tương ứng. Model cần các cột `id`, `event_type`, `event_version`, `correlation_id`, `created_at`, `payload`, `published_at`. Index partial theo `created_at,id` hỗ trợ truy vấn pending.
- WP2 dùng `producer="review-service"` và `REVIEW_SUBMITTED_STREAM`. Giữ hàng đã publish vì Review cần đối chiếu submission khi nhận moderation.
- WP3 dùng `producer="ai-service"` và `REVIEW_MODERATED_STREAM`. Ghi kết quả và outbox cùng một transaction trước khi relay nhìn thấy hàng. Giữ correlation ID gốc, `submission_event_id` và `submission_version` theo contract. Mỗi lần publish lại dùng UUID output đã lưu.
- Mỗi service dùng một worker riêng tương tự Booking. Redis quyền của worker cần bao gồm XADD và bootstrap group cho stream tương ứng nếu dùng `run(stop)`.

## Giới hạn và blockers

- Nhiều replica có thể publish các hàng theo thứ tự khác nhau nếu một hàng đang bị khóa. Cursor nằm trong bộ nhớ của từng worker. Các hàng lỗi vẫn pending và có thể xuất hiện lại trong lần quét kế tiếp. `attempts` và `last_error` chưa được dùng để cách ly hàng lỗi dài hạn.
- Redis persistence và cách phát lại khi mất broker state vẫn thuộc quyết định vận hành ADR-03. Group được bootstrap khi worker khởi động. Broker mất dữ liệu sau khi PostgreSQL đã commit marker cần quy trình khôi phục riêng. Consumer, retry/reclaim dành cho consumer và vòng đời DLQ thuộc phase sau.
- Lead cần xác nhận topology trước khi ghi Decision Log hoặc khóa giao kèo cho các nhóm khác.

**READY cho Phase 3 của WP1.** Relay Booking đã kiểm chứng đường publish, rollback, phát lại và khóa hàng trên PostgreSQL/Redis thật. Xác nhận ADR-03 vẫn là bước cần hoàn tất trước khi dùng topology làm giao kèo chung.
