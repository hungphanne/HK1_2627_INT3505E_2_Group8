# Review Service — bàn giao phần TV2 (Phương)

Nhánh: `feat/phuong-review`. Phạm vi tiếp nối [bàn giao Phase 2](03-team-handover.md).

## Đã triển khai

- `POST /api/v1/reviews`: dùng guard JWT hiện có, lấy user từ token, kiểm tra hotel qua public API của Hotel. Rating nguyên 1–5, content 1–3000 ký tự, không chấp nhận trường owner hoặc trạng thái do client tự đặt. Tạo review `pending` và outbox `review.submitted` trong cùng transaction.
- `GET /api/v1/hotels/{hotel_id}/reviews`: kiểm tra hotel, chỉ lấy `approved`, phân trang tối đa 100 dòng, thứ tự `created_at DESC, id DESC`, bỏ qua truy vấn `OFFSET` khi `(page - 1) * per_page >= total` để tránh PostgreSQL `OFFSET` overflow với số trang rất lớn.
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

Ngày 09/12/2026, môi trường local Python 3.14.10 (`.venv`) và Docker Engine `29.10.1` trên stack cô lập `hotelgenie-phase2-review` (PostgreSQL 16 + Redis 7 + Nginx Gateway + 5 Python 3.12 services):

- `tests/test_review_service.py`: **30 passed** (SQLite: HTTP 201/400/401/404/422/500, transaction rollback khi outbox/hotel/dedupe lỗi, approved-only filtering, pagination, event schema & version validation, missing review/submission, dedupe và stale version).
- `docs/contracts/validate_contracts.py`: **PASS** toàn bộ OpenAPI 3.0.3 (`openapi-public.yaml`, `openapi-internal.yaml`), 4 event schemas và 6 examples; không thay đổi contract.
- `tests/smoke.py --project hotelgenie-phase2-review`: **PASS** (Gateway `POST /api/v1/reviews -> 401`, `GET /api/v1/hotels/{id}/reviews -> 200`, schema isolation, JWT guards, Redis, migration ledger) và chạy lại `migrate` xác nhận idempotent (`001_initial.sql`, `003_booking_creation_response.sql: already applied`).
- `tests/test_core_api.py` + `tests/test_review_api.py`: **12 passed (9 core + 3 review), 0 failed, 0 skipped** trong 101.46s:
  - `test_review_roundtrip_and_concurrent_replay`: `POST /api/v1/reviews -> 201 pending` + `review.outbox`; review `pending` ẩn khỏi `GET /api/v1/hotels/{id}/reviews`; 2 process song song `apply_moderation` trả đúng `["applied", "duplicate"]`; giữ nguyên row `review.outbox`; review xuất hiện công khai sau khi `approved`; `page=10^25` trả `200` với `data=[]` (không overflow PostgreSQL `OFFSET`); event xung đột đến sau trả `"stale"` và không ghi đè PostgreSQL.
  - `test_review_nonapproved_hidden_and_stale_ignored`: review `flagged` ẩn khỏi danh sách công khai và event `approved` xung đột đến sau bị bỏ qua (`"stale"`).
  - `test_review_auth_missing_hotel_and_input`: `401 UNAUTHORIZED` (thiếu/sai JWT + `WWW-Authenticate: Bearer`), `404 NOT_FOUND`, `422 INVALID_RATING`/`INVALID_CONTENT`, `400 INVALID_REQUEST` đều khớp OpenAPI schema.
- Bằng chứng PostgreSQL sau khi chạy suite (trước khi dọn stack thử nghiệm):
  - `review.reviews`: 2 dòng (`approved`/`positive` và `flagged`/`negative`, `has_moderated_at = t`, không bị stale ghi đè).
  - `review.outbox`: 2 dòng `review.submitted` v1 được giữ nguyên (`published = f`, chờ relay Chặng 2).
  - `review.processed_events`: 4 dòng với `consumer_name = review-moderation-v1` (2 event `applied` + 2 event `stale`, không tạo bản sao khi duplicate).

Giới hạn còn lại cho PR 2 (nhánh tiếp nối sau khi PR 1 và Redis foundation của WP1 merge vào `project`): chưa nối tiến trình Redis outbox relay (`review-relay`) và moderation consumer (`review-consumer`), và quyết định **eligibility** vẫn dùng mặc định prototype chờ Lead xác nhận.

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
