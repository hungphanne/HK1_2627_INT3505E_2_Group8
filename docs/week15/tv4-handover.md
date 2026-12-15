# Bàn giao Tuần 15 — TV4 (Security Review & API Lifecycle)

- **Thành viên / vai trò:** Doan Minh Hoang (`@Mackiedesu`) / TV4 — Security Review & API Lifecycle
- **Baseline SHA / final SHA:** Baseline `0df40db99c309a757a500705abf19e6e93c26cab` (`origin/project`, PR #24) / Head commit: `68b284f` (và commit cập nhật metadata PR trên `feat/w15-security-lifecycle`)
- **Branch / PR:** `feat/w15-security-lifecycle` — PR #28 (`base: project`): https://github.com/hungphanne/HK1_2627_INT3505E_2_Group8/pull/28
- **Việc đã làm:**
  1. Audit toàn bộ source code Auth, Booking, Review, Hotel, AI, Shared, Gateway Nginx, DB Migration và Compose.
  2. Xây dựng và chạy bộ kiểm thử bảo mật tự động `tests/test_w15_security.py` (12/12 PASS trên Flask apps thật, bao phủ 32 biến thể JWT lỗi, IDOR User A/B, mass assignment, payload 413, server-generated `X-Request-ID`, fail-fast key < 32B).
  3. Xây dựng kịch bản Live Security Scenario `scripts/demo_w15_security.py` (hỗ trợ cả `--mode live --base-url ...` cho Docker stack và `--mode in-process`, tự động redact token/password; 10/10 PASS ở chế độ in-process).
  4. Lập báo cáo bảo mật & Risk Register (8 rủi ro thật có bằng chứng file/dòng code) tại `docs/week15/security-review.md`.
  5. Lập kế hoạch API Lifecycle, phân tích breaking change `v1 → v2` (page-based → cursor-based pagination), migration/deprecation/sunset/rollback, release/monitoring/incident/maintenance tại `docs/week15/api-lifecycle-plan.md`, kèm ví dụ JSON và script minh họa ảnh hưởng consumer `scripts/demo_w15_lifecycle_v1_v2.py` (PASS).
- **Việc chưa xong / blocker:**
  - **BLOCKED (môi trường cục bộ không có Docker):** Chưa chạy được `scripts/demo_w15_security.py --mode live` trên stack Docker Compose thật (Nginx Gateway + PostgreSQL roles `hg_*`) và probe kiểm chứng không có rate limiting tải nhỏ (10 req) qua Nginx. Đã chuẩn bị sẵn lệnh hoàn chỉnh trong `docs/week15/security-review.md` mục 5.2 để TV1 chạy trên máy có Docker và lưu `security-scenario-live.json`.
  - Chưa trực tiếp diễn tập hướng dẫn TV1 chạy demo (cần thực hiện ở bước phối hợp nhóm).
- **File và hàm quan trọng (đường dẫn + giải thích):**
  - `services/auth-service/app/api/routes.py` — `register()` (L39–57), `login()` (L60–72), `me()` (L75–81), `DUMMY_HASH` (L12): hash mật khẩu bằng `scrypt`, chống timing attack, `Cache-Control: no-store`.
  - `services/shared/security.py` — `issue_jwt()` (L16–22), `bearer_is_valid()` (L25–40): tách `JWT_SECRET` (user, 900s) và `INTERNAL_JWT_SECRET` (internal, 30s), pin `HS256`, bắt buộc `iss/aud/sub/exp`.
  - `services/shared/factory.py` — `create_service()` (L15–65), `require_key()` (L68–71): ép `JWT_SECRET`/`INTERNAL_JWT_SECRET` ≥ 32 bytes, trả `401` kèm `WWW-Authenticate: Bearer`.
  - `services/booking-service/app/api/routes.py` — `owned_booking()` (L123–128), `list_bookings()` (L138–150), `cancel_booking()` (L153–166): lọc `user_id == g.user_id`, trả `404 NOT_FOUND` khi user khác truy cập/hủy booking (chống IDOR & enumeration).
  - `services/review-service/app/api/routes.py` — `submit_review()` (L19–43), `list_reviews()` (L46–61): chỉ public review `approved`; chưa kiểm tra điều kiện đã booking (R-06).
  - `services/shared/validation.py` — `body_fields()` (L15–19), `query_args()` (L53–57), `resource_id()` (L22–31): chống mass assignment, HPP, và input sai kiểu.
  - `services/shared/http.py` — `configure_http()` (L19–47): sinh UUIDv4 `X-Request-ID` phía server, structured JSON log không ghi token/password.
  - `gateway/nginx.conf` (L1–41) & `infra/db/migrate.py` (L30–85): allowlist route, giới hạn 64KB, 5 DB roles tách schema (chưa có rate limiting và đang `access_log off`).
- **Lệnh chạy từ repository root (đã thử):**
  ```powershell
  .\.venv\Scripts\python.exe -B -m pytest -v tests/test_w15_security.py
  .\.venv\Scripts\python.exe -B scripts/demo_w15_security.py --mode in-process --json-out docs/week15/evidence/security/security-scenario-inprocess.json
  .\.venv\Scripts\python.exe -B scripts/demo_w15_lifecycle_v1_v2.py
  .\.venv\Scripts\python.exe -B docs/contracts/validate_contracts.py
  ```
- **Môi trường / dữ liệu / provider:**
  - Windows 11, Python `3.12.10` (`.venv`), `pytest 9.2.0`, SQLite in-memory cho in-process Flask apps (`tests/test_w15_security.py`, `scripts/demo_w15_security.py --mode in-process`). Không cần external AI/OSM provider.
- **Kết quả thực tế PASS/FAIL/SKIP hoặc chỉ số đo:**
  - `tests/test_w15_security.py`: **12/12 PASS** (4.96s)
  - `scripts/demo_w15_security.py --mode in-process`: **10/10 PASS**
  - `scripts/demo_w15_lifecycle_v1_v2.py`: **PASS** (tái hiện trùng lặp ở v1, 0 trùng lặp ở v2, consumer v1 crash `KeyError('pagination')` khi gọi v2)
  - `docs/contracts/validate_contracts.py`: **PASS** (15 public ops, 2 internal ops, 4 event schemas, 6 examples)
  - Live Docker stack security & Nginx rate-limit probe: **BLOCKED** (host không có Docker)
- **Evidence (đường dẫn hoặc link):**
  - `docs/week15/security-review.md`
  - `docs/week15/api-lifecycle-plan.md`
  - `docs/week15/evidence/security/pytest-w15-security.txt`
  - `docs/week15/evidence/security/security-scenario-inprocess.txt`
  - `docs/week15/evidence/security/security-scenario-inprocess.json`
  - `docs/week15/evidence/lifecycle/v1-to-v2-demo.txt`
  - `docs/week15/examples/lifecycle/v1-bookings-list.response.json`
  - `docs/week15/examples/lifecycle/v2-bookings-list.response.json`
  - `tests/test_w15_security.py`, `scripts/demo_w15_security.py`, `scripts/demo_w15_lifecycle_v1_v2.py`
- **Hạn chế / khuyến nghị:**
  - Chưa có rate limiting ở Gateway/app (R-01), chưa bật TLS/security headers ở Nginx (R-02), Redis chưa bật ACL/password (R-03), JWT stateless không thu hồi trước 15 phút (R-04), Nginx đang `access_log off` (R-05), Review tại `0df40db` chưa kiểm tra đã booking (R-06). Tất cả đã ghi rõ trong Risk Register, không tuyên bố đã có.
- **Kế hoạch tiếp theo / người chịu trách nhiệm:**
  - TV4 mở PR nhánh `feat/w15-security-lifecycle` vào `project` (hoặc đồng bộ với TV1 nếu gộp vào nhánh tích hợp W15).
  - TV1 chạy `scripts/demo_w15_security.py --mode live --base-url http://127.0.0.1:18084` trên stack Docker Compose test riêng trước buổi bảo vệ để bổ sung `security-scenario-live.json`.

---

## 5 câu hỏi bảo vệ (dựa trên code & test thật)

1. **Auth & JWT — HotelGenie ngăn chặn tấn công `alg: none`, token giả mạo và dùng nhầm token giữa user với internal service bằng cách nào?**
   - **Trả lời:** Trong `services/shared/security.py`, `bearer_is_valid()` cố định `algorithms=["HS256"]`, bắt buộc đủ các claim `["iss", "aud", "sub", "exp"]`, và tách hoàn toàn 2 khóa + 2 issuer: `JWT_SECRET` (`iss="hotelgenie"`, `aud="hotelgenie-api"`, TTL `900s`) cho user và `INTERNAL_JWT_SECRET` (`iss="hotelgenie-internal"`, `aud=<target-service>`, `sub=<caller-service>`, TTL `30s`) cho gọi nội bộ. Khi khởi động, `require_key()` (`factory.py:68–71`) ép khóa phải ≥ 32 bytes. Mật khẩu được hash bằng `scrypt` (`werkzeug.security`) kèm `DUMMY_HASH` chống timing attack.
   - **Bằng chứng:** `services/shared/security.py:10–40`, `services/auth-service/app/api/routes.py:12,47,66`, và `tests/test_w15_security.py` (32 case JWT bất hợp lệ + `test_user_jwt_rejected_on_internal_availability_endpoint` đều PASS).

2. **Ownership (IDOR/BOLA) — Tại sao khi User B gọi `GET` hoặc `PATCH /api/v1/bookings/{id}` của User A thì hệ thống trả `404 NOT_FOUND` thay vì `403 Forbidden`?**
   - **Trả lời:** `owned_booking()` trong `services/booking-service/app/api/routes.py:123–128` truy vấn `WHERE id = booking_id AND user_id = g.user_id` (lấy `g.user_id` từ JWT đã xác thực). Nếu không khớp bản ghi nào, hệ thống trả `404 NOT_FOUND` thống nhất cho cả "booking không tồn tại" lẫn "booking thuộc user khác". Cách làm này khớp hợp đồng OpenAPI và ngăn kẻ tấn công dò đoán (enumerate) sự tồn tại của booking ID hợp lệ.
   - **Bằng chứng:** `services/booking-service/app/api/routes.py:123–128`, `tests/test_w15_security.py::test_cross_user_booking_access_and_cancel_return_404_not_found`, và `docs/week15/evidence/security/security-scenario-inprocess.txt` (bước 7–8 PASS).

3. **Rate Limiting — Hệ thống hiện đã có rate limiting chưa? Tại sao `ai-service` vẫn có mã `429 AI_RATE_LIMITED`?**
   - **Trả lời:** **Chưa.** Cả `gateway/nginx.conf` lẫn các service nội bộ (`auth-service`, `booking-service`, `review-service`, `ai-service`) đều chưa cài đặt rate limiter riêng (đã ghi nhận là rủi ro **R-01 [High]** trong Risk Register). Mã `429 AI_RATE_LIMITED` trong `services/ai-service/app/api/routes.py:200,232` chỉ là ánh xạ khi nhà cung cấp bên ngoài (Gemini API hoặc OSM Overpass) trả về lỗi rate-limit. Khuyến nghị cho bản sau là cấu hình Nginx `limit_req_zone` theo route (chặt nhất ở `/api/v1/auth/token` và `/api/v1/ai/searches`) kèm Redis lockout.
   - **Bằng chứng:** `gateway/nginx.conf:1–41`, `services/ai-service/app/api/routes.py:196–202,230–234`, `docs/week15/security-review.md` (R-01).

4. **Backward Compatibility & Breaking Changes — Tại sao chuyển `GET /api/v1/bookings` từ phân trang `page/per_page` sang `cursor/limit` bắt buộc phải lên `/api/v2/bookings`, và nó ảnh hưởng gì tới consumer?**
   - **Trả lời:** Thay đổi này là **breaking change** vì vừa đổi query parameters (`page/per_page` → `cursor/limit`), vừa đổi cấu trúc JSON response (`data` → `items`, `pagination.{page,per_page,total,total_pages}` → `page_info.{limit,next_cursor,has_more}`). Nếu thay đổi trực tiếp trên `/api/v1/bookings`, mọi consumer cũ (như Frontend MVP) sẽ crash ngay (`KeyError('pagination')` hoặc `undefined`). Đổi sang cursor-based trên `/api/v2/bookings` giúp loại bỏ lỗi trùng lặp bản ghi khi có booking mới chèn vào giữa 2 lần lật trang và tận dụng trực tiếp index `ix_bookings_user_created(user_id, created_at DESC, id DESC)`.
   - **Bằng chứng:** `services/booking-service/app/api/routes.py:138–150`, `docs/data-design/001_initial.sql:69`, `scripts/demo_w15_lifecycle_v1_v2.py`, và `docs/week15/evidence/lifecycle/v1-to-v2-demo.txt`.

5. **Deprecation & Sunset/Rollback — Khi triển khai `/api/v2/bookings`, làm thế nào để ngừng `/api/v1/bookings` an toàn mà không làm gián đoạn consumer?**
   - **Trả lời:** Chạy song song `v1` và `v2` tối thiểu 6 tháng trên cùng DB schema (`booking.bookings`), gắn chuẩn header `Deprecation: true`, `Sunset: <HTTP-date>`, và `Link: </api/v2/bookings>; rel="successor-version"` trên response `v1`, kèm thông báo và brownout có báo trước. Chỉ thực hiện sunset (trả `410 Gone`) khi đạt đủ điều kiện: hết thời hạn thông báo, traffic `v1` < 1% trong 14 ngày liên tiếp, và `v2` ổn định (`5xx` < 0.5%). Nếu sự cố xảy ra sau sunset, rollback route tại `gateway/nginx.conf` trong < 2 phút mà không phải rollback database.
   - **Bằng chứng:** `docs/week15/api-lifecycle-plan.md` (mục 3.1–3.2), `scripts/demo_w15_lifecycle_v1_v2.py` (minh họa header Deprecation/Sunset/Link).

---

## Xác nhận
- [x] Đã tự chạy lại lệnh bàn giao (`pytest`, `demo_w15_security.py --mode in-process`, `demo_w15_lifecycle_v1_v2.py`, `validate_contracts.py`).
- [ ] Đã hướng dẫn TV1 chạy và giải thích *(chờ bước phối hợp nhóm & chạy `--mode live` trên máy có Docker)*.
- [x] Evidence không chứa thông tin nhạy cảm (không có JWT, password, API key).
- [x] Phân biệt rõ kết quả thực tế, đề xuất và hạn chế.
