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
