# Review Service — bàn giao phần TV2 (Phương)

Nhánh: `feat/phuong-review`. Phạm vi tiếp nối [bàn giao Phase 2](03-team-handover.md).

## Đã triển khai

- `POST /api/v1/reviews`: dùng guard JWT hiện có, lấy user từ token, kiểm tra hotel qua public API của Hotel. Rating nguyên 1–5, content 1–3000 ký tự, không chấp nhận trường owner hoặc trạng thái do client tự đặt. Tạo review `pending` và outbox `review.submitted` trong cùng transaction.
- `GET /api/v1/hotels/{hotel_id}/reviews`: kiểm tra hotel, chỉ lấy `approved`, phân trang tối đa 100 dòng, thứ tự `created_at DESC, id DESC`.
- Bộ xử lý moderation: validate event schema, khóa dòng review, đối chiếu `submission_event_id` với outbox và `submission_version`. Cập nhật trạng thái và lưu event ID đã xử lý cùng transaction. Event trùng trả `duplicate`; version cũ hoặc review đã có kết quả trả `stale` để tránh ghi đè. Event thiếu review/submission hoặc liên kết sai ném lỗi, không đánh dấu đã xử lý.
- Dockerfile đóng gói hai event schema Review; thêm dependency jsonschema riêng cho Review.
- Cập nhật hai kỳ vọng smoke/probe vốn trả 501; thêm kiểm thử cục bộ, kiểm thử Gateway/PostgreSQL và các bước CI tương ứng.

Auth, Hotel, Booking, shared helpers, Compose, hợp đồng API/event và migration được giữ nguyên. Schema Review hiện tại đủ cho phần này. Các điểm chỉnh file dùng chung chỉ nằm ở CI và kỳ vọng smoke/probe.

## Ranh giới tích hợp với Phase 3 và AI

Đây là Review API + outbox + bộ xử lý nghiệp vụ nhận kết quả. Chưa có tiến trình Redis publisher/consumer chạy nền trong thay đổi này. Nhóm Phase 3 nối transport vào bộ xử lý; Ánh phụ trách tạo kết quả AI theo schema hiện có.

- Relay dựng envelope từ outbox: `event_id=id`, `event_type`, `event_version`, `occurred_at=created_at`, `correlation_id`, `producer=review-service`, `payload`. Giữ nguyên event ID khi retry; chỉ đánh dấu `published_at` theo giao kèo relay. Cần giữ bản ghi outbox để đối chiếu submission; chưa được xóa sau publish.
- Worker tin cậy gọi `app.events.apply_moderation(app.extensions['data'], envelope)`; ACK **sau khi hàm trả về**, kể cả `duplicate`/`stale`. Khi ném lỗi, dùng chính sách retry/reclaim/DLQ đã thống nhất của Phase 3, không ACK mất sự kiện.
- Handler không mở HTTP endpoint cho phép người dùng tự duyệt review. Trường `producer` trong JSON không phải bằng chứng xác thực; transport cần kiểm soát quyền publish/read stream.
- Review gọi `GET /api/v1/hotels/{hotel_id}` trực tiếp qua mạng service, timeout 2 giây, host mặc định `hotel-service:8000`; có thể dùng biến môi trường `HOTEL_SERVICE_HOST` khi debug. Không đọc DB Hotel. Hotel không tồn tại trả 404; lỗi dependency trả Problem 500 theo contract Review hiện tại.

## Chính sách prototype

Theo request contract hiện có, người dùng có JWT hợp lệ được gửi review; chưa thêm điều kiện booking đã hoàn tất hoặc giới hạn một review mỗi booking. Đây là mặc định prototype, chưa giải quyết quyết định eligibility của nhóm. Response giữ các trường moderation như OpenAPI hiện tại; không thêm endpoint đọc review pending.

## Kiểm chứng và giới hạn

Ngày 02/12/2026, môi trường local Python 3.14.10:

- Kiểm thử Review cục bộ dùng SQLite để kiểm tra HTTP, transaction rollback, filtering, pagination, event validation, dedupe và version. SQLite không chứng minh khóa cạnh tranh PostgreSQL.
- Validator hợp đồng OpenAPI và event chạy thành công, không thay đổi contract.
- Docker Engine local chưa chạy; kiểm thử Gateway/PostgreSQL chưa được thực thi. CI cấu hình Python 3.12 và stack thật; chưa có kết quả CI remote cho nhánh này.

Chạy từ gốc repo sau khi cài dependencies (dùng interpreter/venv của bạn; Windows có thể dùng `.venv\Scripts\python.exe` thay `python`):

```powershell
python -m pip install -r tests/review-requirements.txt
python -B -m pytest -q tests/test_review_service.py
python -B docs/contracts/validate_contracts.py
```

Khi Docker hoạt động, dùng [runbook stack thử](local-development.md) và cùng bộ biến `HOTELGENIE_TEST_PROJECT`, `HOTELGENIE_TEST_ENV`, `HOTELGENIE_TEST_GATEWAY` trong [bàn giao Phase 2](03-team-handover.md). Chỉ trỏ vào project thử có prefix `hotelgenie-phase2-`, build lại Review rồi chạy:

```powershell
python -B -m pytest -q -s -rA tests/test_core_api.py tests/test_review_api.py
```

Test Review trên stack thật kiểm tra API qua Gateway, dữ liệu/outbox thật và hai process đồng thời xử lý cùng moderation event. Toàn bộ suite core vẫn cần PASS trước khi merge. Chưa merge/push nhánh từ lượt triển khai local này.
