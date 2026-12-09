# HotelGenie WP1 · Phase 3 · Booking Event Consumer

## Triển khai và hợp đồng

Nhánh `feat/week14-redis-integration`, HEAD `837095b`. Đã đối chiếu bàn giao Phase 1/2, execution plan W14, SAD ADR-03, Event Contracts và migration hiện có. Booking có outbox nhưng chưa có processed-event ledger. Worker mới dùng Redis client, codec v1 và bootstrap group của Phase 1. Outbox Relay Phase 2 tiếp tục phát event Booking.

Lead đã xác nhận ADR-03 cho W14 và quyết định đã được ghi trong [Decision Log](../../week13/decision-log.md). Ba cặp stream/group đã chốt là `hotelgenie:events:booking` / `booking-audit-v1`, `hotelgenie:events:review-submitted` / `ai-moderation-v1` và `hotelgenie:events:review-moderated` / `review-moderation-v1`. Group bắt đầu từ `0-0`, key DLQ theo mẫu `hotelgenie:events:dlq:<group>`. Mỗi entry nghiệp vụ chứa field `event` theo schema v1 hiện hành. UUID trong envelope dùng để dedupe, Redis entry ID dùng để ACK. Delivery **at-least-once**.

## Giao diện consumer

| Giao diện | Cách dùng |
| --- | --- |
| `ConsumerSettings.from_env(socket_timeout)` | Đọc batch size và thời gian BLOCK. Kiểm tra BLOCK thấp hơn socket timeout. |
| `StreamConsumer(client, stream=..., handlers=..., settings=..., consumer_name=None)` | Lấy group từ topology và tạo tên instance từ hostname và UUID nếu caller bỏ trống. `handlers` ánh xạ event type sang callback nhận envelope đã validate. |
| `run(stop)` | Bootstrap group idempotent, đọc batch với `XREADGROUP`, chờ Redis bằng BLOCK khi rỗng, chờ một giây khi Redis lỗi và dừng theo `threading.Event`. |
| `consume_once(stop=None)` | Đọc một batch event mới với ID `>`, trả về số entry được Redis xác nhận ACK. |
| `process_entry(entry_id, fields)` | Validate và dispatch một entry đã giao. Chỉ ACK khi handler trả `processed` hoặc `duplicate`, tức đã hoàn tất durable commit. Test harness có thể dùng giao diện này cho pending entry đã claim. |
| `BookingEventAudit(session_factory, model, group)` | Xử lý `booking.created` và `booking.cancelled` bằng ledger Booking, trả kết quả sau transaction commit. |

Consumer dùng client với `decode_responses=False` để lệnh Redis vẫn nhận đủ batch khi có field chứa UTF-8 lỗi. Codec xử lý JSON từ bytes và chỉ giữ entry sai trong PEL. Phase 1 vẫn mặc định decode thành chuỗi cho các caller hiện có. Log JSON ghi stream, group, instance, entry ID, event UUID/type khi hợp lệ, outcome hoặc mã lỗi đã lọc. Payload, correlation tự do trong envelope và nội dung exception không xuất hiện trong log.

## Migration và thứ tự ACK

`004_booking_event_audit.sql` tạo `booking.event_audit` với primary key `(consumer_group, event_id)`. Hàng audit chỉ giữ group, UUID, event type, correlation ID và timestamp xử lý. Migration runner áp dụng theo checksum và cấp quyền theo schema hiện có. Worker dùng role `hg_booking`, phản ánh riêng ledger và giữ nguyên Booking domain records cùng outbox. Migration 001/003 và event schemas giữ nguyên.

1. `XREADGROUP` đưa entry vào pending entries list (PEL). Codec kiểm tra envelope/type/version trước khi dispatch.
2. Handler mở transaction PostgreSQL và chạy `INSERT ... ON CONFLICT DO NOTHING RETURNING event_id`. Hàng audit đồng thời là claim UUID. Hai giao dịch cạnh tranh trên cùng UUID/group được unique index phân xử, và chỉ một hàng có thể commit.
3. Handler chỉ trả kết quả sau commit. Consumer dùng Redis entry ID để XACK, kể cả với một UUID đã commit trước đó.
4. Handler/DB lỗi giữ entry trong PEL và rollback audit. Nếu ACK lỗi sau commit, khi entry được giao lại handler nhận diện duplicate theo ledger và có thể ACK mà vẫn giữ một audit row. Envelope sai hoặc type/version ngoài contract cũng ở lại PEL.

## Triển khai và cấu hình

`booking-consumer` build từ Booking Dockerfile, chạy `python -m app.event_consumer` và chỉ kết nối mạng backend. Worker phụ thuộc migration và Redis healthy. Profile `consumer` cho phép bật tắt độc lập với HTTP API và profile `relay`.

| Cấu hình | Giá trị |
| --- | --- |
| `STREAM_CONSUMER_BATCH_SIZE` | Mặc định 10, giới hạn 1–100 |
| `STREAM_CONSUMER_BLOCK_MS` | Mặc định 1000 ms, giới hạn 1–60000 ms và phải thấp hơn Redis socket timeout |
| `REDIS_URL`, `REDIS_CONNECT_TIMEOUT_SECONDS`, `REDIS_SOCKET_TIMEOUT_SECONDS` | Theo Phase 1, mặc định Compose dùng Redis nội bộ và timeout 2/5 giây |
| `DB_HOST`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | Cấu hình Booking với role `hg_booking` và credential Booking |

```powershell
docker compose --profile consumer up --build -d booking-consumer
docker compose --profile consumer stop booking-consumer
```

Compose cho worker 30 giây graceful shutdown. Giữ BLOCK và thời gian xử lý trong cửa sổ này hoặc cấu hình lại thời gian dừng khi tăng timeout. Worker nhận SIGTERM/SIGINT, kết thúc việc xử lý entry đang chạy và bỏ các entry đã giao nhưng chưa xử lý trong PEL.

## File tạo hoặc sửa

| Thay đổi | File |
| --- | --- |
| Consumer dùng chung và bổ sung tùy chọn bytes/mã validation trong Foundation | `services/shared/stream_consumer.py`, `services/shared/redis_streams.py` |
| Worker và handler Booking | `services/booking-service/app/event_consumer.py`, `services/booking-service/app/event_audit.py` |
| Migration, runner và build context | `docs/data-design/004_booking_event_audit.sql`, `infra/db/migrate.py`, `infra/db/Dockerfile`, `.dockerignore` |
| Deploy và cấu hình mẫu | `compose.yaml`, `.env.example` |
| Kiểm thử | `tests/test_booking_consumer.py` |
| Tài liệu | `docs/week13/decision-log.md`, `docs/week14/wp1/03-booking-consumer.md` |

## Lệnh kiểm thử

Chạy từ gốc repo với dependencies trong `tests/phase2-requirements.txt`. Lượt thực tế dùng `PYTHONPATH=.venv/relay-packages;.venv/phase2-packages`. Mỗi suite integration dùng project rỗng. Override `tests/compose.outbox-relay.yaml` chỉ mở PostgreSQL và Redis cho test qua loopback. Docker hết subnet cấp phát tự động, nên các project thử dùng override cục bộ `.venv/wp1p3-test-ipam.yaml` đặt subnet IPAM riêng cho hai network backend/edge bằng `HG_WP1_TEST_BACKEND_SUBNET` và `HG_WP1_TEST_EDGE_SUBNET`.

```powershell
$env:COMPOSE_FILE = 'compose.yaml;tests/compose.outbox-relay.yaml;.venv/wp1p3-test-ipam.yaml'
$env:HG_WP1_TEST_BACKEND_SUBNET = '10.253.138.96/28'
$env:HG_WP1_TEST_EDGE_SUBNET = '10.253.138.112/28'
$env:HOTELGENIE_TEST_PROJECT = 'hotelgenie-phase2-consumer-38a2-final'
$env:HOTELGENIE_TEST_ENV = '.env.phase2-consumer-38a2-final'
$env:HOTELGENIE_TEST_GATEWAY = 'http://127.0.0.1:18348'
python -B scripts/init_local_env.py --output $env:HOTELGENIE_TEST_ENV --gateway-port 18348
docker compose --env-file $env:HOTELGENIE_TEST_ENV -p $env:HOTELGENIE_TEST_PROJECT up --build -d --wait --wait-timeout 120
docker compose --env-file $env:HOTELGENIE_TEST_ENV -p $env:HOTELGENIE_TEST_PROJECT --profile relay --profile consumer build booking-relay booking-consumer
python -B -m pytest -q -s -p no:cacheprovider tests/test_booking_consumer.py
docker compose --env-file $env:HOTELGENIE_TEST_ENV -p $env:HOTELGENIE_TEST_PROJECT run --rm --no-deps migrate
```

Lặp bước tạo env và `up --build` cho từng project regression với cấu hình bên dưới. Foundation dùng Redis 7 riêng tại `127.0.0.1:18347`. Trên daemon còn subnet mặc định, có thể bỏ IPAM override.

| Suite | Project / env file | Gateway / subnet backend và edge | Profile |
| --- | --- | --- | --- |
| Relay | `hotelgenie-phase2-relay-38a2-ipam` / `.env.phase2-relay-38a2` | `127.0.0.1:18345` / `10.253.138.32/28`, `10.253.138.48/28` | Giữ loopback override, build `booking-relay` như lệnh consumer. Suite tự bật và dừng relay. |
| Core | `hotelgenie-phase2-core-38a2-ipam` / `.env.phase2-core-38a2` | `127.0.0.1:18346` / `10.253.138.64/28`, `10.253.138.80/28` | Bỏ loopback override, chạy với relay và consumer tắt. |

```powershell
python -B -m pytest -q -p no:cacheprovider tests/test_outbox_relay.py
python -B -m pytest -q -p no:cacheprovider tests/test_core_api.py
docker run -d --name hotelgenie-wp1p3-foundation-38a2 -p 127.0.0.1:18347:6379 redis:7-alpine redis-server --save "" --appendonly no
$env:HOTELGENIE_TEST_REDIS_URL = 'redis://127.0.0.1:18347/1'
python -B -m pytest -q -p no:cacheprovider tests/test_redis_streams.py
python -B docs/contracts/validate_contracts.py
```

## Kết quả thực tế

| Kiểm tra | Trạng thái |
| --- | --- |
| Booking Consumer | **PASS 14/14** trong 14,87 giây, exit 0. Gồm A–H, cấu hình và backoff Redis. |
| Outbox Relay | **PASS 11/11** trong 8,96 giây, exit 0. |
| Core API, worker tắt | **PASS 9/9** trong 49,98 giây, exit 0. |
| Redis Foundation | **PASS 33/33** trong 0,89 giây trên lượt xác minh cuối, exit 0. |
| Contract validator | **PASS**, exit 0. 15 public và 2 internal operations, 4 event schemas, 4 event examples. |
| Migration | **PASS**. Lượt chạy lại báo 001, 003 và 004 `already applied`. Seed vẫn có 2 hotel và 8 room. |

Các lượt xác minh cuối có 0 FAIL và 0 SKIP. Các lần dựng Compose đầu dừng trước khi chạy test vì dải địa chỉ mặc định của Docker đã hết. Lượt chạy với IPAM riêng thành công, giữ nguyên các network và dữ liệu của project đã có.

### Bằng chứng theo ca

| Ca | PostgreSQL và Redis |
| --- | --- |
| A/B · API create/cancel | POST 201 và PATCH 200 tạo hai outbox rows, relay phát đúng envelope. Hai hàng audit có group/type/correlation/timestamp đúng, Redis xác nhận ACK cho cả hai. Worker dừng theo SIGTERM. |
| C/D · Duplicate và concurrency | Mỗi ca đưa hai entry cùng UUID vào stream. PostgreSQL chỉ ghi một audit row cho UUID đó và Redis xác nhận cả hai ACK. Ca D dùng barrier khi hai transaction đã bắt đầu. |
| E · Lỗi DB | PostgreSQL ép lỗi trước commit, 0 audit row cho UUID và entry còn trong PEL. |
| F · Lỗi ACK | Truy vấn từ transaction khác thấy audit trước lần XACK lỗi. Harness XCLAIM đúng entry, xử lý duplicate rồi ACK. Ledger vẫn có 1 hàng. |
| G · Restart | Worker mới có consumer name khác. Replay UUID được ACK dưới outcome `duplicate`, timestamp audit giữ nguyên. |
| H · Validation | Sáu entry bị từ chối, gồm JSON lỗi, UTF-8 lỗi, payload sai, loại không hỗ trợ, version không hỗ trợ và event thuộc stream khác. Cả sáu ở PEL, 0 audit sai, log chỉ giữ mã lý do và metadata kỹ thuật. |

Sau suite, `booking.event_audit` có 6 hàng trong group `booking-audit-v1`, gồm 5 `booking.created` và 1 `booking.cancelled`. Hai outbox rows do Booking API tạo vẫn tồn tại. PostgreSQL xác nhận `hg_booking` có INSERT vào ledger và không có USAGE trên schema Review hoặc AI. Redis ghi nhận `XLEN=16`, `entries-read=16`, `lag=0` và 7 entry trong PEL, gồm 1 lỗi DB và 6 lỗi validation đã chủ động giữ lại. Container consumer dừng với mã 0.

## Bàn giao WP2 và WP3

- WP2 truyền `REVIEW_MODERATED_STREAM` và handler `review.moderated` tới `StreamConsumer`. Giữ kiểm tra version/submission và ghi dấu xử lý cùng transaction cập nhật Review. Trả `duplicate` khi đã xử lý và trả `processed` sau commit của một kết quả terminal hợp lệ theo policy Review.
- WP3 truyền `REVIEW_SUBMITTED_STREAM` và handler `review.submitted`. Ghi processed-event ledger và moderation result/outbox trong transaction của AI. Giữ correlation, submission UUID/version và UUID output ổn định khi phát lại.
- Mỗi service cấp session và role riêng. Handler báo lỗi bằng exception để giữ pending khi durable transaction thất bại. Redis consumer tránh đưa dữ liệu người dùng hoặc secret vào log.

## Giới hạn

- Phase 3 đọc entry mới bằng `>`. Pending entry sau DB/ACK lỗi, shutdown hoặc schema sai vẫn ở PEL, chờ Phase 4 xây recovery tự động. Test harness chỉ claim entry được chỉ định trong Redis cô lập.
- Chính sách retention, Redis persistence, cơ chế tái dựng broker state và vòng đời DLQ thuộc các bước sau.

## Blockers và kết luận

**READY cho Phase 4 của WP1.** ADR-03 đã chốt, migration và consumer đã kiểm chứng trên PostgreSQL và Redis thật. Phase 4 có thể xây reclaim, retry và DLQ dựa trên hành vi giữ pending đã được xác minh.
