# HotelGenie W14 · WP1 · Pre-PR checkpoint

**READY FOR PR** vào `project`. Nhánh `feat/week14-redis-integration`, local HEAD và `origin/project` cùng ở `837095b` sau fetch. Phase 1–4 và ba tài liệu Phase 5A đang ở working tree. Index được giữ nguyên và chưa có file WP1 staged.

## Kết quả rà soát

| Phạm vi | Kết quả |
| --- | --- |
| Git | `git status --short --branch --untracked-files=all`, diff từ `837095b`, index và `git diff --check 837095b` đã kiểm tra. Các file mới trong danh sách stage được rà riêng về whitespace và dấu conflict. |
| Nội dung | Redis client/codec, Booking outbox relay, Booking audit consumer, PostgreSQL retry state, reclaim/DLQ, tùy chọn Compose, tests và bàn giao nằm trong scope WP1. Booking HTTP routes và OpenAPI/event contracts không đổi. |
| Migration | 001, 002, 003 giữ nguyên so với baseline. 004 thêm Booking audit ledger. 005 thêm Booking retry state. Runner và Dockerfile chỉ bổ sung hai migration mới. |
| Secrets và artifacts | `.env.example` giữ credential trống. Quét mẫu credential trong các file ứng viên không thấy kết quả. Env chạy thật, `.venv/`, pytest cache và log thử nghiệm nằm ngoài danh sách stage. |
| Ngoài scope | Giữ ba tài liệu gốc `HOTELGENIE_PROGRESS_AUDIT_W14.md`, `HOTELGENIE_W14_BASELINE.md`, `HOTELGENIE_W14_EXECUTION_PLAN.md` trong working tree. Đây là tài liệu lập kế hoạch/preflight, không cần đưa vào PR Redis. |

## Acceptance evidence

Tổng hợp từ bốn báo cáo Phase 1–4. Các hàng dưới dùng kết quả regression mới nhất đã ghi trong Phase 4. Phase 5A chỉ thêm tài liệu. Cổng cố định trong override test được xác minh ở lượt reliability cuối. Khi bỏ cấu hình cổng cố định, normalized Compose config của override mới và cũ khớp nhau. Không có source thay đổi cần chạy lại test trong checkpoint này.

| Suite | Kết quả | Kiểu kiểm thử và bằng chứng |
| --- | --- | --- |
| Redis Foundation | **33/33 PASS**, 0,94 giây | 32 ca host cho config, codec, mock/connection failure và 1 ca Redis 7 thật cho cả ba stream/group. [Phase 1](01-redis-foundation.md) |
| Outbox Relay | **11/11 PASS**, 9,77 giây | 6 ca unit và 5 ca integration PostgreSQL/Redis thật. Ca API create/cancel bật Compose relay. Các ca DB failure, crash window và row lock dùng DB/Redis thật với fault injection có kiểm soát. [Phase 2](02-outbox-relay.md) |
| Booking Consumer | **14/14 PASS**, 18,71 giây | 7 ca unit/mock và 7 ca integration dùng PostgreSQL/Redis thật. Ca API bật relay và consumer, ca restart bật lại worker Compose. Các ca lỗi DB/ACK và pending replay có harness. [Phase 3](03-booking-consumer.md) |
| Redis Reliability | **19/19 PASS**, 15,04 giây | 7 ca unit/mock và 12 ca integration dùng PostgreSQL/Redis thật. Có Compose worker reclaim entry bỏ lại, harness gây lỗi DLQ/ACK và dừng/khởi động Redis cùng PostgreSQL thật. Đối soát 6 DLQ records, 0 pending. [Phase 4](04-reliability.md) |
| Core API | **9/9 PASS**, 48,66 giây | Stack API/PostgreSQL/Redis cô lập với relay và consumer tắt, giữ kiểm tra outbox pending của suite cũ. [Phase 4](04-reliability.md#kết-quả-thực-tế) |
| OpenAPI/event validator | **PASS** | Offline, 15 public operations, 2 internal operations, 2 Booking examples, 4 event schemas và 4 event examples. [Phase 4](04-reliability.md#kết-quả-thực-tế) |
| Migration sạch và rerun | **PASS** | PostgreSQL cô lập. Rerun nhận 001, 003, 004, 005 `already applied`, vẫn có 2 hotel và 8 room. [Phase 4](04-reliability.md#kết-quả-thực-tế) |

Lượt reliability đầu có 17 PASS và 1 FAIL ở kết nối từ harness sau Redis restart. Lượt cuối dùng cổng loopback cố định và có 0 FAIL, 0 SKIP. Workflow CI hiện chạy core, smoke và validator. Worker suites ở trên là evidence từ các Compose project cô lập trong workspace.

## Danh sách file cần stage

Danh sách này có 34 file, gồm 31 file WP1 hiện có và ba tài liệu Phase 5A. Các đường dẫn được liệt kê để stage chọn lọc khi chuẩn bị commit.

```text
.dockerignore
.env.example
compose.yaml
docs/data-design/004_booking_event_audit.sql
docs/data-design/005_booking_stream_retry.sql
docs/week13/decision-log.md
docs/week14/WP1-PROGRESS.md
docs/week14/wp1/01-redis-foundation.md
docs/week14/wp1/02-outbox-relay.md
docs/week14/wp1/03-booking-consumer.md
docs/week14/wp1/04-reliability.md
docs/week14/wp1/05-pre-pr-review.md
docs/week14/wp1/REDIS-HANDOVER.md
infra/db/Dockerfile
infra/db/migrate.py
services/ai-service/Dockerfile
services/ai-service/requirements.txt
services/booking-service/Dockerfile
services/booking-service/app/event_audit.py
services/booking-service/app/event_consumer.py
services/booking-service/app/outbox_worker.py
services/review-service/Dockerfile
services/review-service/requirements.txt
services/shared/outbox_relay.py
services/shared/redis_streams.py
services/shared/stream_consumer.py
services/shared/stream_reliability.py
services/shared/stream_retry_store.py
tests/compose.outbox-relay.yaml
tests/phase2-requirements.txt
tests/test_booking_consumer.py
tests/test_outbox_relay.py
tests/test_redis_streams.py
tests/test_stream_reliability.py
```

## Commit và PR đề xuất

**Commit message** `feat(redis): add shared streams and reliable booking workers`

**PR title** `WP1 W14 · Redis Streams infrastructure và Booking workers`

**Base** `project` · **Head** `feat/week14-redis-integration`

### PR description

WP1 bàn giao nền tảng Redis Streams dùng được cho Booking, Review và AI. PR đóng gói codec event v1 dùng chung, thêm Booking outbox relay và audit consumer chạy độc lập, cùng retry bền vững, reclaim và DLQ. Migration 004 và 005 thuộc schema Booking. PR giữ nguyên nghiệp vụ Booking, hợp đồng OpenAPI/event và các migration đã có.

- Kiểm thử trên Compose cô lập gồm Redis Foundation 33/33, Outbox Relay 11/11, Booking Consumer 14/14, Reliability 19/19 và Core API 9/9. Contract validator, migration sạch và rerun đều PASS.
- Runtime worker dùng profile `relay` và `consumer`. Các nhóm Review/AI có thể tái sử dụng shared interfaces, DB role và ledger của service mình. [Redis handover](REDIS-HANDOVER.md)
- Trước khi rollout lên stack Redis có dữ liệu RDB, chuyển sang AOF trên tiến trình đang chạy, xác minh AOF và giữ đúng volume `/data`. [Quy trình AOF](REDIS-HANDOVER.md#chuyển-redis-đang-có-dữ-liệu-từ-rdb-sang-aof)

## Merge risks và giới hạn

- `origin/project` vẫn ở baseline. Review có overlap tại Dockerfile và requirements. Hai nhánh AI overlap với WP1 ở `.env.example` và `compose.yaml`, đồng thời có hunk chồng nhau trong AI modules và smoke. Giữ wiring theo runtime đích khi xử lý các PR tiếp theo. [Refs, delta và shared files](../WP1-PROGRESS.md)
- Retry state terminal, DLQ source index và outbox cần chính sách retention. Recovery khi mất toàn bộ Redis storage và quy trình replay có chủ đích chưa được triển khai. Gate rollout stack cũ là hoàn tất chuyển AOF và xác minh dữ liệu.
- Nhánh thành viên chưa được ghép để chạy acceptance liên service. WP2/WP3 còn phải nối handler, migration retry table thuộc schema riêng và chạy vòng Review → AI → Review. WP1 đã sẵn sàng để review độc lập.
