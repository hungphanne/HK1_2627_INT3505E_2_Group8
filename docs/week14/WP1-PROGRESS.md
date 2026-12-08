# HotelGenie W14 · Tiến độ WP1 và các nhánh tích hợp

Checkpoint trên `feat/week14-redis-integration`, HEAD và baseline `837095b`. Đã chạy `git fetch --prune --no-tags origin` thành công. `origin/project` vẫn ở `837095bf86a9600c521ab9195e5c941143a0dffd`, có 0 commit mới từ baseline. Fetch dọn remote-tracking ref `origin/documentations` vì ref này đã bị xóa trên remote. Nhánh local `documentations` được giữ nguyên.

## WP1

| Pha | Trạng thái và bằng chứng |
| --- | --- |
| 1 · Foundation | Hoàn tất. Redis Foundation 33/33, gồm ca Redis 7 thật. [Báo cáo](wp1/01-redis-foundation.md) |
| 2 · Relay | Hoàn tất. Outbox Relay 11/11, gồm worker, rollback, Redis failure và lock PostgreSQL. [Báo cáo](wp1/02-outbox-relay.md) |
| 3 · Consumer | Hoàn tất. Booking Consumer 14/14, durable audit và xử lý lại sau lỗi ACK. [Báo cáo](wp1/03-booking-consumer.md) |
| 4 · Reliability | Hoàn tất. Reliability 19/19, Redis Foundation 33/33, Relay 11/11, Consumer 14/14, Core API 9/9, contract validator và migration rerun PASS. [Báo cáo](wp1/04-reliability.md) |
| 5A · Pre-PR | **READY FOR PR** vào `project`. Scope và danh sách stage nằm trong [review](wp1/05-pre-pr-review.md). Giao diện và AOF runbook nằm trong [handover](wp1/REDIS-HANDOVER.md). |
| 6A.1 · Booking pagination | **READY cho Phase 6B** trên `feat/week14-api-testing`. Hai lượt Newman đều 52 request, 214 PASS, 0 FAIL, 0 SKIP. Core Pytest 16/16, contract validator và `git diff --check` PASS. [Bằng chứng trước/sau](wp1/06a-newman-core.md) |

## Nhánh thành viên sau fetch

Số commit và file tính từ `837095b`. Trạng thái merge xét theo nhánh đích `origin/project`.

| Nhánh | Tip và delta | Merge | Tích hợp với WP1 |
| --- | --- | --- | --- |
| `origin/feat/phuong-review` | `69e0688ca1ca2c3b69b8e5f8a41bbc6f5657e663`. 1 commit, 12 file. Review API, persistence/outbox, `apply_moderation`, Hotel client, smoke và CI. | Chưa merge | Khớp contract submitted/moderated và group `review-moderation-v1`. WP2 cần nối relay/consumer, chuẩn hóa outcome đã commit và thêm retry table do Review sở hữu. |
| `origin/feat/ai-search` | `a209e5849702a1b49e6bcd8c5c6a70203ed7645a`. 3 commit, 15 file. Gemini fake/live, search service, clients, config runtime và test. Tip yêu cầu Search body trống trả 400. | Chưa merge | Có thể tích hợp phần Search sau khi đối chiếu config dùng chung. Nhánh hiện tại chưa có moderation worker hoặc wiring vào Redis cho vòng Review. |
| `origin/feat/ai-nearby` | `ceaf1d894b42be2b6bea53e5c3696e50c1a205b4`. 2 commit, 14 file. Places OSM/seed, Nearby service, config và test. Tip mới chỉnh smoke Search về 501 trên nhánh standalone. | Chưa merge | Nearby dùng chung module AI với Search. Khi hợp nhất, chỉnh smoke theo handler thực tế trên nhánh đích. |
| Frontend | Không tìm thấy remote ref frontend hoặc cây Vite/React trong các branch refs đã fetch. | Chưa có ref để xác minh | Chưa xác minh được tip, delta hay runtime frontend. |

## Điểm ghép cần xử lý

- **Review với WP1.** Hai nhánh cùng sửa Dockerfile và requirements của Review. Pin `jsonschema` giống nhau. Dockerfile WP1 chép schema vào `../shared/event_schemas/`, nhánh Review chép vào `./event_schemas/` cho loader trong `app/events.py`. Giữ cả hai đường dẫn khi ghép cho đến khi WP2 thống nhất loader. DDL Review hiện có nhận `consumer_name` trong ledger, có thể dùng lại group hiện tại để kiểm tra đã xử lý.
- **AI với WP1.** Search và Nearby cùng thêm biến cuối `.env.example`, nơi WP1 cũng thêm timeout, retry và reclaim. Cả ba chạm `compose.yaml`. Các hunk AI của hai nhánh ở environment của `ai-service`; WP1 thêm Redis defaults, AOF và Booking workers ở các vị trí khác. Giữ các nhóm biến và một giá trị thống nhất cho `HOTEL_SERVICE_URL`.
- **Search với Nearby.** Hai nhánh cùng sửa 9 file gồm `.env.example`, `compose.yaml`, `tests/smoke.py` và 6 file AI là adapters export, routes, clients export, Hotel client, ports và services export. Smoke của Review cũng chạm cùng file. Giữ cả Search lẫn Nearby operation, điều chỉnh smoke sau khi đã có đủ handler.
- **Migration và contract.** Ba nhánh thành viên chưa có delta trong `docs/contracts`, `docs/data-design` hoặc `infra/db` so với baseline. WP2/WP3 cần phối hợp số migration mới sau 005 và giữ schema ownership. Gate của bản ghép là build image, kiểm thử module và kiểm thử Review → AI → Review trên stack chung.

Khả năng tích hợp ở trên dựa trên so sánh refs và diff. Pha 5A chưa chạy suite trên stack ghép.
