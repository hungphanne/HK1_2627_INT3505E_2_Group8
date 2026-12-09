# HotelGenie WP1 · Phase 4 · Redis Reliability

## Triển khai

Nhánh `feat/week14-redis-integration`, baseline `837095b`. Đã đối chiếu execution plan, bàn giao Phase 1–3, SAD ADR-03 và [Decision Log](../../week13/decision-log.md). Booking dùng `hotelgenie:events:booking` / `booking-audit-v1` với group bắt đầu từ `0-0`. Review và AI giữ topology đã chốt. Mỗi entry nguồn vẫn chứa field `event` theo schema v1 và delivery là **at-least-once**.

Worker `booking-consumer` dùng `ReliableStreamConsumer` trên nền reader, codec và bootstrap group Phase 1/3. Handler Booking giữ ledger `booking.event_audit` và upsert dedupe theo group/UUID. Outbox Relay và nghiệp vụ Booking giữ nguyên. Worker thuộc profile `consumer` và chỉ tham gia mạng backend.

## Retry và reclaim

1. Với entry mới hoặc entry reclaim, dùng transaction-level advisory lock PostgreSQL theo bộ `stream, consumer_group, entry_id`. Sau khi có lock, kiểm tra entry vẫn pending và làm mới idle bằng `XCLAIM` trước khi chạy handler. Các thay đổi retry state và transaction handler commit riêng với transaction giữ lock. Hai worker tranh cùng entry chỉ có một worker giữ lock. Redis ownership có thể chuyển nếu handler vượt budget, khi đó PostgreSQL guard và dedupe nghiệp vụ vẫn bảo vệ side effects.
2. Ghi lượt xử lý vào retry state trước khi gọi handler. Handler trả `processed` hoặc `duplicate` sau durable commit. Lưu trạng thái `ack` rồi XACK source. Nếu ACK lỗi, xử lý lại chỉ cần hoàn tất ACK.
3. Khi có lỗi retry được, PostgreSQL ghi lý do, first/last failure và `next_retry_at` theo đồng hồ PostgreSQL. Poller quét tối đa một batch đến hạn rồi lấy entry từ PEL. Kiểm tra lại `next_retry_at` dưới lock trước khi chạy handler. Retry tiếp tục trên entry nguồn trong PEL.
4. `XAUTOCLAIM` với cursor và batch size hữu hạn thu hồi entry của instance đã dừng. Entry có lịch trong tương lai vẫn đợi đúng hạn dù Redis đã đổi owner. Worker dùng XREADGROUP với BLOCK khi rỗng và chờ ngắn khi Redis hoặc retry store không truy cập được. SIGTERM/SIGINT dừng giữa các entry.
5. Nếu process chết trong lượt cuối, worker tra ledger bền vững qua `processed_check`. Nếu thấy commit nghiệp vụ thì ACK. Nếu không có kết quả đã commit thì ghi DLQ với mã `attempt_interrupted`. Lượt bị gián đoạn đã được ghi nhận vẫn được tính vào ngân sách.

### Retry state

Migration `005_booking_stream_retry.sql` tạo `booking.stream_retry`, primary key `(stream, consumer_group, entry_id)`, và partial index cho trạng thái retry theo hạn. Bảng giữ attempt count, trạng thái, first/last failure timestamp, next retry timestamp, reason code và JSONB metadata terminal. Booking truy cập bằng `hg_booking`. Review và AI có thể triển khai bảng cùng layout trong schema riêng của mình. Migrations trước đó và ledger Booking giữ nguyên.

| Phân loại | Hành vi |
| --- | --- |
| `TransientEventError` hoặc exception handler chưa phân loại | Retry theo ngân sách. Log reason code cố định và loại bỏ nội dung exception. |
| `PermanentEventError` hoặc handler trả outcome ngoài hợp đồng | Ghi DLQ ngay. |
| Invalid JSON/schema hoặc unsupported type/version | Ghi DLQ ngay, không gọi handler. |
| UUID đã có durable outcome | ACK duplicate, không ghi audit lần hai và không thêm lỗi nghiệp vụ. |
| PostgreSQL/Redis lỗi trong handler | Retry nếu ghi được state. |
| Retry store, Redis transport, DLQ write hoặc XACK lỗi | Giữ entry pending khi ACK chưa thành công. Nếu ACK đã được Redis áp dụng nhưng phản hồi bị mất, trạng thái bền vững vẫn phản ánh outcome. |

## DLQ và durability

Khi terminal, commit metadata vào PostgreSQL trước. Một Lua script chạy `HGET` trên source index, `XADD` vào `hotelgenie:events:dlq:<group>` và lưu kết quả bằng `HSET` ngay trong cùng lần gọi. Identity chứa đủ stream/group/entry ID. Sau khi Redis trả DLQ ID mới hoặc ID đã có, worker mới ACK source. Retry sau lỗi ACK dùng lại DLQ ID. Không có thao tác trim/delete stream nguồn trong worker.

DLQ field `metadata` gồm source stream/group/entry ID, reason code, attempt count, timestamp, UUID event/correlation khi nhận dạng được, và type/version thuộc mẫu an toàn. Type lạ và correlation dạng text tự do được loại khỏi metadata. Ledger và DLQ không sao chép payload, review content, JWT, hoặc exception text.

Compose trước Phase 4 dùng cấu hình Redis mặc định với snapshot RDB. Phase 4 bật AOF với `appendfsync always` trên `/data` của Redis. Giả định triển khai giữ volume đó khi thay container và PostgreSQL giữ dữ liệu đã commit. Với Redis đã có stream đang chạy theo RDB, bật AOF **trên tiến trình đang chạy** trước khi cập nhật Compose, đợi lần tạo AOF thành công và giữ nguyên mount `/data`. Các lệnh dưới đây là quy trình cập nhật môi trường đã có dữ liệu, chưa áp dụng lên stack cũ trong phase này.

```powershell
docker compose exec redis redis-cli CONFIG SET appendfsync always
docker compose exec redis redis-cli CONFIG SET appendonly yes
docker compose exec redis redis-cli INFO persistence
```

Kiểm tra `aof_enabled:1`, `aof_rewrite_in_progress:0` và `aof_last_bgrewrite_status:ok` trước khi recreate. Dữ liệu broker vẫn phụ thuộc volume và chính sách backup. Mất toàn bộ broker storage cần quy trình phục hồi từ PostgreSQL/outbox. Dedupe DLQ dùng Lua hai key trên Redis standalone hiện tại. Với Redis Cluster cần thiết kế hai key cùng hash slot.

## Cấu hình và vận hành

| Biến môi trường | Mặc định |
| --- | --- |
| `STREAM_MAX_ATTEMPTS` | 5, gồm lượt đầu |
| `STREAM_RETRY_DELAYS_SECONDS` | `30,60,120,240`, chuỗi phân tách bằng dấu phẩy |
| `STREAM_RECLAIM_IDLE_MS` | 30000 |
| `STREAM_RECLAIM_BATCH_SIZE` | 10 |
| `STREAM_RECLAIM_INTERVAL_SECONDS` | 1 |
| `STREAM_HANDLER_TIMEOUT_MS` | 10000, Booking dùng PostgreSQL statement timeout |
| `STREAM_CONSUMER_BATCH_SIZE` / `STREAM_CONSUMER_BLOCK_MS` | 10 / 1000 |
| `REDIS_CONNECT_TIMEOUT_SECONDS` / `REDIS_SOCKET_TIMEOUT_SECONDS` | 2 / 5 |

Worker kiểm tra handler budget cộng hai Redis timeout nhỏ hơn reclaim idle. BLOCK phải thấp hơn socket timeout. WP2/WP3 cần thực thi timeout ở handler/provider theo budget này. Các ca thử dùng delay 0,4/0,6 giây và reclaim idle 750 ms cho Compose worker.

```powershell
docker compose --profile consumer up --build -d booking-consumer
docker compose --profile consumer stop booking-consumer
docker compose --profile consumer logs --no-log-prefix booking-consumer
docker compose exec redis redis-cli XPENDING hotelgenie:events:booking booking-audit-v1
docker compose exec redis redis-cli XLEN hotelgenie:events:dlq:booking-audit-v1
docker compose exec redis redis-cli XRANGE hotelgenie:events:dlq:booking-audit-v1 - + COUNT 10
```

Với phiên PostgreSQL có quyền Booking, kiểm tra attempt và ledger bằng các truy vấn sau.

```sql
SELECT state, reason_code, attempt_count, count(*)
FROM booking.stream_retry GROUP BY 1, 2, 3 ORDER BY 1, 2, 3;
SELECT consumer_group, event_type, count(*)
FROM booking.event_audit GROUP BY 1, 2 ORDER BY 1, 2;
```

Log JSON dùng `event_id`, `correlation_id` khi là UUID, `redis_stream`, `consumer_group`, `redis_entry_id`, `attempt`, `outcome`, `reason_code` và `processing_ms` khi metadata có sẵn. DLQ thành công ghi thêm `dlq_entry_id`.

## Tái sử dụng cho WP2 và WP3

- Tạo migration retry store riêng của service với các cột và khóa như Booking. Khởi tạo `StreamRetryStore(session_factory, table, stream, group)` bằng role sở hữu. Chọn stream/group từ Phase 1.
- Khởi tạo `ReliableStreamConsumer(client, stream=..., handlers=..., settings=..., store=..., policy=..., processed_check=...)`. Handler WP2 nhận `review.moderated`; handler WP3 nhận `review.submitted`. Mỗi handler chỉ trả `processed` hoặc `duplicate` sau transaction commit. Dùng exception transient/permanent để khai báo lỗi. `processed_check(event)` chỉ xác nhận khi ledger nghiệp vụ đã commit.
- Review lưu dấu dedupe cùng cập nhật review. AI lưu dấu dedupe cùng moderation result/outbox. Dùng UUID event để dedupe và giữ correlation/submission như contract. Cấp quyền Redis cho đọc group, reclaim, XACK, Lua và các key DLQ/source index của group sở hữu.

## File tạo hoặc sửa

| Phạm vi | File |
| --- | --- |
| Retry/reclaim/DLQ dùng chung | `services/shared/stream_reliability.py`, `services/shared/stream_retry_store.py` |
| Worker và handler Booking | `services/booking-service/app/event_consumer.py`, `services/booking-service/app/event_audit.py` |
| Migration và đóng gói | `docs/data-design/005_booking_stream_retry.sql`, `infra/db/migrate.py`, `infra/db/Dockerfile`, `.dockerignore` |
| Cấu hình | `.env.example`, `compose.yaml` |
| Kiểm thử và báo cáo | `tests/test_stream_reliability.py`, `tests/compose.outbox-relay.yaml`, `docs/week14/wp1/04-reliability.md` |

## Lệnh kiểm thử

Chạy với dependencies trong `tests/phase2-requirements.txt`, PowerShell tại gốc repo. Lượt thực tế dùng `.venv/relay-packages;.venv/phase2-packages`. Override thử nghiệm loopback ở `tests/compose.outbox-relay.yaml`. Docker của workspace đã hết dải IP mặc định, nên lượt chạy dùng lại `.venv/wp1p3-test-ipam.yaml` để cấp hai subnet riêng.

```powershell
$env:PYTHONPATH = '.venv/relay-packages;.venv/phase2-packages'
$env:COMPOSE_FILE = 'compose.yaml;tests/compose.outbox-relay.yaml;.venv/wp1p3-test-ipam.yaml'
$env:HG_WP1_TEST_BACKEND_SUBNET = '10.253.139.128/28'
$env:HG_WP1_TEST_EDGE_SUBNET = '10.253.139.144/28'
$env:HOTELGENIE_TEST_PROJECT = 'hotelgenie-phase2-reliability-f4c9-final'
$env:HOTELGENIE_TEST_ENV = '.env.phase2-reliability-f4c9-final'
$env:HOTELGENIE_TEST_GATEWAY = 'http://127.0.0.1:18359'
$env:HOTELGENIE_TEST_PG_PORT = '18360'
$env:HOTELGENIE_TEST_REDIS_PORT = '18361'
python -B scripts/init_local_env.py --output $env:HOTELGENIE_TEST_ENV --gateway-port 18359
docker compose --env-file $env:HOTELGENIE_TEST_ENV -p $env:HOTELGENIE_TEST_PROJECT up --build -d --wait --wait-timeout 120
docker compose --env-file $env:HOTELGENIE_TEST_ENV -p $env:HOTELGENIE_TEST_PROJECT --profile consumer build booking-consumer
$env:REDIS_CONNECT_TIMEOUT_SECONDS = '0.2'
$env:REDIS_SOCKET_TIMEOUT_SECONDS = '0.2'
$env:STREAM_CONSUMER_BLOCK_MS = '60'
$env:STREAM_MAX_ATTEMPTS = '3'
$env:STREAM_RECLAIM_IDLE_MS = '750'
$env:STREAM_RETRY_DELAYS_SECONDS = '0.4,0.6'
$env:STREAM_RECLAIM_INTERVAL_SECONDS = '0.05'
$env:STREAM_HANDLER_TIMEOUT_MS = '200'
python -B -m pytest -q -s -p no:cacheprovider tests/test_stream_reliability.py
docker compose --env-file $env:HOTELGENIE_TEST_ENV -p $env:HOTELGENIE_TEST_PROJECT run --rm --no-deps migrate
```

Regressions chạy trên các project mới với cấu hình worker mặc định. Consumer suite build cả `booking-relay` và `booking-consumer` trên gateway :18355, relay suite build `booking-relay` trên :18356, core suite chỉ chạy stack mặc định trên :18357. Foundation dùng container Redis 7 riêng tại :18358.

```powershell
python -B -m pytest -q -p no:cacheprovider tests/test_booking_consumer.py
python -B -m pytest -q -p no:cacheprovider tests/test_outbox_relay.py
python -B -m pytest -q -p no:cacheprovider tests/test_core_api.py
$env:HOTELGENIE_TEST_REDIS_URL = 'redis://127.0.0.1:18358/0'
python -B -m pytest -q -p no:cacheprovider tests/test_redis_streams.py
python -B docs/contracts/validate_contracts.py
```

## Kết quả thực tế

| Suite | Kết quả cuối |
| --- | --- |
| Reliability A–J và unit configuration | **PASS 19/19** trong 15,04 giây, exit 0. |
| Booking Consumer | **PASS 14/14** trong 18,71 giây, exit 0. |
| Outbox Relay | **PASS 11/11** trong 9,77 giây, exit 0. |
| Core API, relay và consumer tắt | **PASS 9/9** trong 48,66 giây, exit 0. |
| Redis Foundation | **PASS 33/33** trong 0,94 giây, exit 0. |
| Contract validator | **PASS**, exit 0. 15 public operations, 2 internal operations, 4 event schemas và 4 event examples. |
| Migration sạch và rerun | **PASS**. 005 có đúng một hàng trong migration ledger. Rerun báo 001, 003, 004, 005 `already applied` và seed vẫn có 2 hotel, 8 room. |

Lượt reliability đầu có 17 PASS và 1 FAIL. Redis 7.4.12 đã nạp lại AOF sau khi khởi động nhưng harness tiếp tục dùng cổng loopback động cũ. Override test được bổ sung tùy chọn cổng cố định cho ca restart và suite chạy lại trên project rỗng. Các lượt xác minh cuối có 0 FAIL và 0 SKIP.

| Ca | Bằng chứng |
| --- | --- |
| A/B/D · Retry, backoff, restart | Lần đầu lỗi vẫn nằm trong PEL. PostgreSQL ghi attempt 1, first/last failure và next retry cách 0,4 giây. Poller mới không gọi handler trước hạn. Sau hạn, attempt 2 commit audit rồi ACK. Unit test riêng xác minh scan có giới hạn và idle read vẫn BLOCK. |
| C · Reclaim consumer đã dừng | Harness đọc một entry bằng tên consumer bỏ lại. Container Booking Consumer thực tế XAUTOCLAIM entry, commit một audit row và ACK. |
| E · Exhaustion | Ba lượt thực tế, khoảng cách retry cấu hình 0,4/0,6 giây. Đúng một DLQ record với attempt count 3, sau đó source được ACK. |
| F · Validation | Payload sai, type lạ và version 2 đi DLQ từ lượt đầu. Không có audit row cho ba entry. Metadata không chứa text tùy ý từ event. |
| G/H · DLQ lỗi và cửa sổ ACK | Ép lỗi Redis Lua WRONGTYPE trước XADD, source còn pending. Sau recovery có một DLQ và source được ACK. Ca H gây lỗi ACK sau khi quan sát thấy DLQ. Recovery dùng lại cùng metadata và giữ đúng một DLQ record. |
| I · Đồng thời | Reclaim và delivery bản trùng chạy đồng thời, hai entry được ACK và cùng UUID chỉ có một audit row. Entry đang xử lý dưới budget giữ owner. Ca crash ở lượt cuối sau durable commit được ACK theo ledger. |
| J · Redis/PostgreSQL outage | Dừng và khởi động Redis thật, PEL và DLQ còn nguyên sau nạp AOF. Dừng PostgreSQL thật làm retry state không truy cập được, source vẫn pending. Khi PostgreSQL hoạt động lại, worker commit audit và ACK. |

Đối soát cuối lượt trên `hotelgenie-phase2-reliability-f4c9-final`: PostgreSQL có 8 retry rows trạng thái `ack`, 6 trạng thái `dead` và 7 audit rows. Redis ghi nhận 14 source entries, PEL bằng 0, 6 DLQ entries và 6 source-index records. Redis trả `appendonly=yes` và `appendfsync=always`.

Các project thử nghiệm đã dừng sau đối soát. Database, volume và network được giữ lại.

## Giới hạn

- Retry bắt đầu tại hoặc sau thời hạn PostgreSQL. Polling, cursor, lock và tải hệ thống có thể làm lần thử đến muộn. Lượt crash trước khi có kết quả tái xuất hiện sau reclaim idle và vẫn trừ vào ngân sách đã lưu.
- Retry state terminal và DLQ source index được giữ lại để đối soát và chống duplicate. Retention, cleanup, replay vận hành và phục hồi khi mất storage cần chính sách riêng. Worker ghi log khi Redis báo source đã bị xóa bên ngoài.
- Handler Booking chỉ làm audit. Review/AI business workers và provider timeout của WP2/WP3 thuộc người phụ trách tương ứng.

## Blockers và kết luận

**READY cho Phase 5 của WP1.** Retry, reclaim, DLQ và kiểm thử phục hồi đã đạt trên PostgreSQL và Redis thật. Stack Redis đã có dữ liệu cần làm bước chuyển AOF được mô tả ở trên trước khi recreate. Chính sách dọn trạng thái và phục hồi khi mất toàn bộ storage vẫn là công việc vận hành riêng.
