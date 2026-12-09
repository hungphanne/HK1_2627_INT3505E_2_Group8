# HotelGenie W14 · Redis handover cho WP2 và WP3

## Contract

| Event | Stream | Consumer group | Owner xử lý |
| --- | --- | --- | --- |
| `booking.created`, `booking.cancelled` | `hotelgenie:events:booking` | `booking-audit-v1` | Booking |
| `review.submitted` | `hotelgenie:events:review-submitted` | `ai-moderation-v1` | AI |
| `review.moderated` | `hotelgenie:events:review-moderated` | `review-moderation-v1` | Review |

Group mới đọc từ `0-0`. Entry nghiệp vụ có field `event` là JSON envelope theo schema v1. Delivery là **at-least-once**. Giữ nguyên `event_id` khi relay phát lại. Dedupe theo UUID trong phạm vi group. Dùng Redis entry ID khi XACK và chỉ ACK sau durable commit hoặc sau khi ghi DLQ thành công. [Decision Log](../../week13/decision-log.md)

## Giao diện và ownership

| Module | Giao diện |
| --- | --- |
| `shared.redis_streams` | `RedisSettings.from_env()`, `create_redis_client(settings, decode_responses=False)` cho worker đọc raw bytes, `initialize_consumer_groups(client, stream=...)`, `validate_event`, `serialize_event`, `deserialize_event`, `publish_event`. `publish_event` định tuyến theo event type và trả entry ID. Dùng `STREAM_GROUPS`, `EVENT_STREAMS`, `EVENT_FIELD` để tránh nhân bản tên. |
| `shared.outbox_relay` | `OutboxRelay(db.session, outbox_model, client, producer=..., stream=..., settings=RelaySettings.from_env())`. `run(stop)` vận hành worker. `poll_once()` dùng trong test. Relay đọc pending theo `created_at,id` với `FOR UPDATE SKIP LOCKED` và cập nhật `published_at` sau XADD. |
| `shared.stream_consumer` | `ConsumerSettings.from_env(redis_settings.socket_timeout)`, `StreamConsumer` cho transport cơ bản. `consume_once()` đọc batch mới. `process_entry()` xử lý entry đã giao. Dùng lớp reliability cho worker triển khai. |
| `shared.stream_reliability` | `ReliableStreamConsumer(..., store=..., policy=..., handlers=..., processed_check=...)`, `ReliabilitySettings.from_env(redis_settings)`, `TransientEventError`, `PermanentEventError`. Handler trả `processed` hoặc `duplicate` sau commit. `processed_check(event)` đọc dấu xử lý đã commit theo group/UUID để phân giải cửa sổ crash ở lượt cuối. |
| `shared.stream_retry_store` | `StreamRetryStore(db.session, retry_table, stream, group)`. WP2/WP3 tạo bảng cùng layout với migration 005 trong schema riêng. State theo `(stream, consumer_group, entry_id)` và giữ lịch retry qua restart. |

WP2 dùng role Review và chỉ ghi Review/outbox/ledger/retry table của Review. WP3 dùng role AI và ghi moderation result, processed-event marker và outbox output trong transaction của AI. Image của mỗi service cần đóng gói các schema dùng chung như Dockerfile trong PR và giữ loader schema riêng nếu handler nhánh đang dùng. WP2/WP3 điều phối số migration sau 005. [Migration 005](../../data-design/005_booking_stream_retry.sql)

## Ví dụ wiring

WP2 có thể dùng đoạn dưới trong entrypoint Review riêng. `db` dùng role Review, `retry_table` là SQLAlchemy Table của schema Review và `stop` là `threading.Event` được SIGTERM/SIGINT đặt. `apply_moderation` hiện trả `applied`, `stale` hoặc `duplicate`. Hai outcome đầu chỉ chuyển thành `processed` khi handler đã commit dấu xử lý.

```python
from uuid import UUID

from shared.outbox_relay import OutboxRelay, RelaySettings
from shared.redis_streams import (
    REVIEW_MODERATED_STREAM, REVIEW_SUBMITTED_STREAM, STREAM_GROUPS,
    RedisSettings, create_redis_client,
)
from shared.stream_consumer import ConsumerSettings
from shared.stream_reliability import ReliabilitySettings, ReliableStreamConsumer
from shared.stream_retry_store import StreamRetryStore


def run_review_consumer(db, retry_table, apply_moderation, stop):
    stream = REVIEW_MODERATED_STREAM
    group = STREAM_GROUPS[stream]

    def handle(event):
        outcome = apply_moderation(db, event)
        return "processed" if outcome in ("applied", "stale") else outcome

    def processed_check(event):
        with db.session() as session:
            return session.get(db.orm["ProcessedEvent"], (group, UUID(event["event_id"]))) is not None

    redis_settings = RedisSettings.from_env()
    with create_redis_client(redis_settings, decode_responses=False) as client:
        ReliableStreamConsumer(
            client, stream=stream, handlers={"review.moderated": handle},
            settings=ConsumerSettings.from_env(redis_settings.socket_timeout),
            policy=ReliabilitySettings.from_env(redis_settings),
            store=StreamRetryStore(db.session, retry_table, stream, group),
            processed_check=processed_check,
        ).run(stop)


def run_review_relay(db, stop):
    with create_redis_client() as client:
        OutboxRelay(
            db.session, db.orm["Outbox"], client, producer="review-service",
            stream=REVIEW_SUBMITTED_STREAM, settings=RelaySettings.from_env(),
        ).run(stop)
```

WP3 dùng cấu trúc trên với consumer `REVIEW_SUBMITTED_STREAM` và handler `review.submitted`, còn relay dùng `producer="ai-service"` và `REVIEW_MODERATED_STREAM`. Đảm bảo claim UUID atomically trong transaction lưu durable result/outbox. Output giữ correlation ID của input, `submission_event_id` bằng UUID input, `submission_version` giữ nguyên và UUID output cố định qua các lần phát lại. Review giữ submitted outbox để đối chiếu moderation. Lỗi dependency tạm thời nên raise `TransientEventError`; lỗi nghiệp vụ terminal đã phân loại dùng `PermanentEventError`. [Quy tắc chi tiết và evidence](04-reliability.md)

## Cấu hình, chạy worker và test

| Nhóm | Biến và mặc định |
| --- | --- |
| Redis | `REDIS_URL`, `REDIS_CONNECT_TIMEOUT_SECONDS=2`, `REDIS_SOCKET_TIMEOUT_SECONDS=5` |
| Relay | `OUTBOX_RELAY_BATCH_SIZE=20`, `OUTBOX_RELAY_POLL_INTERVAL_SECONDS=1`, `OUTBOX_RELAY_MAX_BACKOFF_SECONDS=15` |
| Consumer | `STREAM_CONSUMER_BATCH_SIZE=10`, `STREAM_CONSUMER_BLOCK_MS=1000` |
| Reliability | `STREAM_MAX_ATTEMPTS=5`, `STREAM_RETRY_DELAYS_SECONDS=30,60,120,240`, `STREAM_RECLAIM_IDLE_MS=30000`, `STREAM_RECLAIM_BATCH_SIZE=10`, `STREAM_RECLAIM_INTERVAL_SECONDS=1`, `STREAM_HANDLER_TIMEOUT_MS=10000` |

BLOCK thấp hơn socket timeout. Giới hạn toàn bộ handler/provider theo budget đã cấu hình, và bảo đảm handler budget cộng timeout kết nối/socket Redis nhỏ hơn reclaim idle. DLQ `hotelgenie:events:dlq:<group>` chứa field `metadata` đã lọc. Source index `<DLQ>:source-index` và Lua giữ idempotency theo entry nguồn. Giữ hai key này cùng tuổi thọ. Quy tắc Lua hiện dùng Redis standalone. [Chi tiết durability](04-reliability.md)

Dùng các lệnh worker dưới đây cho stack mới hoặc stack đã hoàn tất chuyển AOF. Worker của service thành viên dùng profile riêng tương tự và không publish cổng.

```powershell
docker compose --profile relay --profile consumer up --build -d booking-relay booking-consumer
docker compose --profile relay --profile consumer stop booking-consumer booking-relay
```

Cài dependency từ `tests/phase2-requirements.txt`. Test Foundation cần Redis thử nghiệm rỗng và `HOTELGENIE_TEST_REDIS_URL`. Mỗi suite worker cần Compose project cô lập riêng với prefix `hotelgenie-phase2-relay-`, `hotelgenie-phase2-consumer-` hoặc `hotelgenie-phase2-reliability-`, cùng `HOTELGENIE_TEST_PROJECT`, `HOTELGENIE_TEST_ENV` và `HOTELGENIE_TEST_GATEWAY`. Dùng `tests/compose.outbox-relay.yaml` cho các cổng loopback test và đặt `HOTELGENIE_TEST_PG_PORT`, `HOTELGENIE_TEST_REDIS_PORT` cố định cho test restart. Core chạy ở project riêng với hai worker tắt. [Lệnh dựng stack và migration](04-reliability.md#lệnh-kiểm-thử)

```powershell
python -B -m pytest -q -p no:cacheprovider tests/test_redis_streams.py
python -B -m pytest -q -p no:cacheprovider tests/test_outbox_relay.py
python -B -m pytest -q -p no:cacheprovider tests/test_booking_consumer.py
python -B -m pytest -q -p no:cacheprovider tests/test_stream_reliability.py
python -B -m pytest -q -p no:cacheprovider tests/test_core_api.py
python -B docs/contracts/validate_contracts.py
```

## Chuyển Redis đang có dữ liệu từ RDB sang AOF

Thực hiện trong cửa sổ bảo trì đã được phê duyệt, nhắm rõ project/env của Redis hiện tại. Pha 5A chỉ bàn giao quy trình.

1. Xác nhận container, mount `/data`, vị trí `dir` và `dbfilename` thực tế. Khi writer đã được tạm dừng có kiểm soát, ghi lại `DBSIZE`, `XLEN` và `XPENDING` của các stream/group tồn tại. Kiểm tra đĩa còn đủ chỗ cho snapshot và AOF rewrite.
2. Tạo hoặc lấy snapshot RDB mới nhất, xác minh `rdb_last_bgsave_status:ok` và timestamp sau khi snapshot hoàn tất. Sao lưu file RDB ra ngoài volume và xác minh bản sao có thể phục hồi.
3. Bật AOF trên **Redis đang chạy**. Trong các lệnh bên dưới, thay file env và tên project bằng đúng stack đã xác nhận.

```powershell
docker compose --env-file $env:HOTELGENIE_DEPLOY_ENV -p $env:HOTELGENIE_DEPLOY_PROJECT exec redis redis-cli CONFIG SET appendfsync always
docker compose --env-file $env:HOTELGENIE_DEPLOY_ENV -p $env:HOTELGENIE_DEPLOY_PROJECT exec redis redis-cli CONFIG SET appendonly yes
docker compose --env-file $env:HOTELGENIE_DEPLOY_ENV -p $env:HOTELGENIE_DEPLOY_PROJECT exec redis redis-cli INFO persistence
```

4. Đợi `aof_enabled:1`, `aof_rewrite_in_progress:0`, `aof_rewrite_scheduled:0`, `aof_last_bgrewrite_status:ok` và `aof_last_write_status:ok`. Xác nhận AOF nằm trong mount sẽ được giữ lại. Nếu chưa đạt, giữ tiến trình hiện tại và xử lý lỗi hoặc phục hồi theo bản sao trước khi triển khai.
5. Lưu cấu hình tương đương cho lần khởi động tiếp theo. Compose của WP1 dùng `redis-server --appendonly yes --appendfsync always`. Nếu stack cũ còn dùng anonymous volume, chuyển mount theo quy trình bên dưới trước khi áp dụng Compose mới.

AOF không thay thế backup. Khi mất toàn bộ storage, cần khôi phục broker hoặc tái phát có kiểm soát từ durable outbox. [Redis persistence và quy trình chuyển RDB sang AOF](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)

## Chuyển anonymous volume sang named volume

Compose mới gắn `redis-data` vào `/data`. Với project mặc định, Docker đặt tên `<project>_redis-data`. Stack mới dùng volume này ngay. Stack cũ có dữ liệu cần sao chép toàn bộ `/data` trước lần recreate đầu tiên. `down` giữ anonymous volume trên đĩa nhưng `up` không tự gắn lại nó.

1. Trong cửa sổ bảo trì đã duyệt, xác nhận đúng Docker context, project, ENV và Redis container. Đọc riêng `.Mounts` qua Docker inspect để ghi tên volume nguồn gắn vào `/data`. Dừng luồng ghi và worker, ghi mốc DBSIZE, stream IDs, group/PEL, DLQ và `published_at`. Hoàn tất backup có kiểm tra phục hồi và xác minh AOF ổn định theo mục trên.
2. Dừng Redis nguồn một cách graceful và xác nhận không còn tiến trình ghi vào nguồn. Ghi tên volume nguồn và giữ volume đó để rollback. Kiểm tra named volume đích chưa tồn tại hoặc do bảo trì tạo và xác nhận rỗng. Dùng đúng project, ENV và Compose file mới để chạy `docker compose ... create --no-deps redis`. Lệnh có thể thay container cũ, tạo named volume và để container mới ở trạng thái dừng. Xác nhận mount đích qua inspect trước khi chép.
3. Dùng container trợ giúp với mount nguồn **read-only** và mount đích read-write. Kiểm tra đích vẫn rỗng trong container. Sao chép toàn bộ nội dung (bao gồm file ẩn, quyền và owner), chẳng hạn chạy `cp -a /source/. /target/` trong image Redis Alpine với đúng hai mount đã xác minh. Với Redis 7, giữ nguyên cả thư mục AOF, manifest và các segment. So sánh file, kích thước và checksum trước khi khởi động Redis đích.
4. Khởi động riêng Redis với Compose mới. Kiểm tra mount gắn đúng named volume, AOF ở trạng thái tốt và dữ liệu khớp mốc ở bước 1, gồm PEL, DLQ và outbox marker. Sau khi khớp mới chạy lại workers và mở writer. Nếu lỗi, giữ writer dừng, dừng Redis đích, khởi động Redis từ volume nguồn và cấu hình cũ qua override mount tường minh, sau đó kiểm tra lại trước khi mở ghi.

Giữ backup và volume nguồn qua thời gian nghiệm thu. Không dùng `down -v` hoặc prune trong quy trình này. Không thực hiện chuyển dữ liệu trên volume thật trong lần kiểm thử hotfix.
