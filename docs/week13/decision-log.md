# HotelGenie · Nhật ký quyết định Phase 1

Các lựa chọn dưới đây áp dụng cho môi trường phát triển Phase 1. Chúng là mặc định đề xuất từ SAD và kế hoạch tuần 12, chưa có biên bản nhóm hay phản hồi giảng viên xác nhận.

| Vấn đề | Mặc định Phase 1 và lý do | Phương án khác và hệ quả |
| --- | --- | --- |
| D-01/ADR-01–02 · Inventory | Giữ SQL đã có với một phòng vật lý mỗi booking, khoảng nửa mở và exclusion constraint chỉ trên booking confirmed. Giữ nguyên giá snapshot, idempotency và outbox. | Room type/quantity cần thiết kế lại API, locking và mô hình tồn kho. Chốt chính sách hủy/timezone trước nghiệp vụ. |
| D-11/ADR-04 · DB ownership | Một PostgreSQL 16 với năm schema. Năm login runtime có CRUD riêng trong schema của mình. Role `hg_owner` NOLOGIN sở hữu schema, object và ledger. | DB riêng mỗi service cách ly mạnh hơn, tăng chi phí vận hành và khó dùng chung runner. Chuyển ownership cần migration riêng. |
| D-11 · Migration identity | Job một lần dùng bootstrap admin của PostgreSQL local để tạo role và grant, rồi `SET LOCAL ROLE hg_owner` trước DDL, grants và seed. Một transaction và advisory lock ngăn hai runner chạy đồng thời. Ledger lưu SHA-256 theo version. Runtime không nhận mật khẩu admin. | Khi triển khai ngoài local, tách bootstrap và credential runner có quyền SET ROLE, quản lý bằng secret store. Alembic có thể tiếp quản version mới sau khi thống nhất cách stamp baseline. |
| D-10/ADR-05 · Gateway và config | Nginx là ingress duy nhất, bind loopback, cho phép đúng các mẫu public. Endpoint internal và readiness ở mạng Docker. Flask dùng cấu hình qua environment; README mô tả cách tạo secret local. | Ingress công khai cần TLS, chính sách CORS, quản lý secret tập trung và network policy theo môi trường. Chưa kiểm chứng deployment từ xa. |
| D-04/ADR-06 · JWT người dùng | Verifier HS256 cho scaffold local, kiểm tra issuer, audience, subject UUID và hết hạn. Chưa có issuer, register/token/me hoặc chính sách refresh. | RS256 tách quyền ký và verify, phù hợp hơn nếu nhiều service nhận JWT. Chốt thuật toán, rotation, TTL, claims và authorization trước Auth integration. |
| D-05 · Service credential | Verifier JWT internal dùng khóa khác JWT người dùng, audience đúng service nhận và subject đúng service gọi. Dùng header Bearer hiện có trong hợp đồng. | Shared key local không phân tách quyền ký giữa các service giữ key. Cân nhắc key theo caller, issuer riêng hoặc mTLS trước production. |
| D-06/D-12 · Redis Streams | Giữ Redis, các schema event, outbox và dedupe. Smoke chỉ thử XADD/XLEN trên key thử nghiệm cô lập. | Chốt consumer group, reclaim, retry, DLQ, retention, persistence, ACL và tương quan UUID DB với ID envelope trước relay/worker. |

Chưa chốt hợp đồng nghiệp vụ về hủy booking, replay sau hủy, eligibility review, availability pagination, Gemini và Places. Các tệp OpenAPI, event schema và DDL tuần 12 vẫn là baseline. Không có thay đổi operation ID hoặc semantics đã mô tả.

## Phase 2 · Chính sách triển khai local

Những lựa chọn dưới đây dùng cho bản triển khai và kiểm thử Phase 2. Các nội dung còn mở ở Phase 1 vẫn cần xác nhận trước khi coi là chính sách production.

| Quyết định | Chính sách và lý do | Kiểm tra |
| --- | --- | --- |
| D-02 và ngày lưu trú · Tạm thời | Ngày nghiệp vụ theo `Asia/Ho_Chi_Minh`. POST nhận ngày check-in từ hôm nay, check-out phải sau check-in. Chỉ chuyển từ confirmed sang cancelled trước ngày check-in theo đề xuất SRS DEC-04. PATCH lần nữa vẫn 200. Search/availability nhận cặp ngày hợp lệ, dùng khoảng nửa mở. | `test_invalid_booking_and_cancellation_cutoff`, `test_gateway_end_to_end` |
| D-04 · Mặc định Phase 1 + TTL tạm thời | Giữ HS256, issuer `hotelgenie`, audience `hotelgenie-api`, subject UUID. Access token sống 900 giây. Scope Booking lấy từ subject. Auth chuẩn hóa email, kiểm tra cú pháp, dùng scrypt của Werkzeug. API giới hạn password 1.024 ký tự để kiểm soát đầu vào. Refresh/revoke chưa triển khai. | `test_authentication`, `test_concurrent_duplicate_email` và probe Phase 1 |
| D-05 · Giữ guard Phase 1 | JWT máy dùng khóa riêng, issuer `hotelgenie-internal`, audience service nhận và subject service gọi, TTL 30 giây. HTTP client đặt timeout socket 2 giây, không tự retry; dependency lỗi/malformed trả 503. | `test_internal_operations_and_dependency_failures` và probe Phase 1 |
| D-10 · Phân trang | Hotel nhận sort theo whitelist, thêm ID để ổn định. Room sắp theo giá tăng và ID. Availability lọc trước khi phân trang, batch tối đa 100 phòng. Booking list chỉ có page/per_page, mặc định 1/20, mới nhất trước và tie-break bằng ID. Khai báo bổ sung 400 cho tham số list Booking sai. | `test_catalog_and_filters`, `test_gateway_end_to_end` |
| Replay và outbox | Scope key theo owner + route. Chuẩn hóa UUID/ngày trước khi hash. Advisory lock theo scope bảo vệ request đồng thời, unique PK giữ bất biến. Migration 003 lưu body 201 gốc. UUID request cục bộ dùng làm correlation ID. Ghi outbox cùng transaction, publisher xử lý ở Phase 3. | E2E, hai ca cạnh tranh PostgreSQL và test rollback |

## W14 · ADR-03 · Redis Streams đã chốt

Lead xác nhận topology W14 tại WP1 Phase 3.

| Stream | Consumer group |
| --- | --- |
| `hotelgenie:events:booking` | `booking-audit-v1` |
| `hotelgenie:events:review-submitted` | `ai-moderation-v1` |
| `hotelgenie:events:review-moderated` | `review-moderation-v1` |

- Tạo group mới từ `0-0`. Mỗi entry nghiệp vụ chứa field `event` là JSON envelope theo schema v1 hiện hành.
- Delivery **at-least-once**. Giữ nguyên UUID `event_id` khi publish lại và dùng UUID để dedupe trong phạm vi group. Redis entry ID do Redis cấp và dùng để ACK.
- ACK sau khi durable processing đã commit, kể cả khi xử lý lại một UUID đã commit trước đó.
- Chốt quy ước tên DLQ `hotelgenie:events:dlq:<group>`. Retry, reclaim, retention và vòng đời DLQ triển khai trong phase sau.

## W14 · WP1 Phase 6A.1 · D-10 về cận trên phân trang Booking

Ngày 2026-12-08, lead chốt `GET /api/v1/bookings` nhận `per_page` từ 1 đến 100 theo OpenAPI hiện hành. Mặc định vẫn là trang 1, 20 mục. Trước khi sửa, handler bỏ qua `maximum` nên `per_page=101` trả 200 và phản hồi giá trị 101. Handler truyền `maximum=100` qua helper hiện có. Request đó nay trả 400 `application/problem+json`. Hai lượt Newman đều 214/214 assertions PASS, Core Pytest 16/16 và contract validator PASS. Blocker phân trang đã đóng. [Thay đổi và bằng chứng](../week14/wp1/06a-newman-core.md)
