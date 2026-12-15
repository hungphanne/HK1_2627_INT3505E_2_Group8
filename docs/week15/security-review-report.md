# HotelGenie Week 15 — Security Review Report

**Phiên bản sản phẩm đánh giá (SHA):** `f4c60fa` (`origin/integration/w15-product`, hợp nhất trên `docs/w15-quality` tại `ff0721781b3c265848e3e4147b4a4d59eb7d265f`)  
**Nhánh làm việc:** `docs/w15-quality` (PR vào `integration/w15-product`)  
**Ngày thực hiện:** 15–16/12/2026  
**Người thực hiện:** Bạch Mai Phương (`24021599`)

---

## 1. Phạm vi và phương pháp đánh giá

Đánh giá kết hợp hai phương pháp:
1. **Static Code & Configuration Review:** rà soát trực tiếp mã nguồn thật tại `services/shared/security.py`, `services/shared/factory.py`, `services/shared/http.py`, `services/shared/validation.py`, `services/shared/internal.py`, `services/shared/database.py`, `services/auth-service/app/api/routes.py`, `services/booking-service/app/api/routes.py`, `services/review-service/app/api/routes.py`, `services/ai-service/app/api/routes.py`, `gateway/nginx.conf`, `compose.yaml` và các `Dockerfile`.
2. **Dynamic Live Verification qua Gateway:** chạy kịch bản [scripts/run-week15-security-demo.py](../../scripts/run-week15-security-demo.py) trên stack Docker cô lập (`http://127.0.0.1:18188`, catalog tích hợp Đà Nẵng + seed) và lưu bằng chứng không chứa secret tại [evidence/security/security-demo.json](evidence/security/security-demo.json) và [security-demo.txt](evidence/security/security-demo.txt).

---

## 2. Đánh giá chi tiết từng khía cạnh bảo mật

### 2.1. Authentication (Xác thực)
- **Cơ chế triển khai (`services/shared/security.py`, `services/auth-service/app/api/routes.py`):**
  - Sử dụng Bearer JWT ký bằng **HS256**, thời hạn ngắn `ACCESS_TOKEN_SECONDS = 900` (15 phút).
  - Xác thực bắt buộc toàn bộ claims `iss` (`hotelgenie`), `aud` (`hotelgenie-api`), `sub` (phải parse thành UUID hợp lệ), `exp`, chữ ký, và giới hạn độ dài token tối đa `4096` byte (`bearer_is_valid`).
  - Khóa bí mật `JWT_SECRET` và `INTERNAL_JWT_SECRET` được tách riêng; cả hai bắt buộc tối thiểu **32 bytes** khi khởi động service (`require_key` trong `services/shared/factory.py`).
  - Mật khẩu băm bằng `werkzeug.security.generate_password_hash` (mặc định `scrypt` trên Werkzeug 3.x); khi email không tồn tại vẫn chạy `check_password_hash(DUMMY_HASH, password)` để giảm chênh lệch thời gian (chống timing-based account enumeration) và trả cùng mã lỗi `401 INVALID_CREDENTIALS`.
  - Mọi phản hồi `401` đều trả `application/problem+json` kèm header `WWW-Authenticate: Bearer`.
  - `GET /api/v1/users/me` kiểm tra lại trạng thái `user.active` và `user.role == "customer"` trong DB mỗi lần gọi.
- **Kiểm chứng thực tế:** Đã xác nhận `401 + WWW-Authenticate: Bearer` khi thiếu token trên cả 5 endpoint yêu cầu đăng nhập (`GET /users/me`, `GET /bookings`, `POST /bookings`, `GET /reviews/me`, `POST /reviews`), khi gửi token sai định dạng, `alg=none`, chữ ký bị sửa, và khi sai mật khẩu / email không tồn tại (trả cùng lỗi `INVALID_CREDENTIALS`).

### 2.2. Authorization & Ownership (Phân quyền & Chống truy cập chéo IDOR)
- **Phân biệt Authentication vs Authorization trong HotelGenie:**
  - *Authentication* xác minh danh tính từ chữ ký JWT → gán `g.user_id = UUID(claims["sub"])`.
  - *Authorization / Ownership* quyết định người dùng `g.user_id` có quyền đọc/ghi tài nguyên mục tiêu hay không.
- **Bảo vệ dữ liệu chéo giữa 2 tài khoản trên Booking & Review (`services/booking-service/app/api/routes.py`, `services/review-service/app/api/routes.py`):**
  - **Booking:** `owned_booking()` truy vấn bắt buộc `WHERE id = :booking_id AND user_id = g.user_id` và trả **`404 NOT_FOUND`** nếu không khớp chủ sở hữu (chống IDOR đồng thời không tiết lộ sự tồn tại của booking người khác). `GET /api/v1/bookings` lọc cứng theo `g.user_id`.
  - **Review (cập nhật quan trọng ở `f4c60fa`):**
    - `POST /api/v1/reviews` bắt buộc truyền `booking_id` và gọi kiểm tra nội bộ `POST /internal/v1/bookings/{booking_id}/review-eligibility` xác minh booking thuộc đúng `g.user_id`, thuộc đúng `hotel_id`, trạng thái `confirmed` (chưa hủy) và đã đến ngày checkout; nếu không đạt trả **`409 BOOKING_NOT_ELIGIBLE`**. Ràng buộc duy nhất `reviews_booking_id_unique` (`007_review_booking.sql`) chặn review trùng (`409 BOOKING_ALREADY_REVIEWED`).
    - `GET /api/v1/reviews/me` chỉ trả các review có `user_id == g.user_id` kèm header `Cache-Control: private, no-store`.
  - Danh tính chủ sở hữu luôn lấy từ `g.user_id` của JWT, không bao giờ nhận từ JSON body.
- **Tách biệt quyền nội bộ (Service-to-Service):**
  - Ba tuyến nội bộ (`/internal/v1/availability/check`, `/internal/v1/rooms/{id}/booking-snapshot`, `/internal/v1/bookings/{id}/review-eligibility`) yêu cầu **Internal JWT riêng** (`INTERNAL_JWT_SECRET`, `iss=hotelgenie-internal`, `lifetime=30s`) kèm kiểm tra chính xác `sub` của service được phép. User JWT không có quyền gọi internal API.
  - Ở lớp biên mạng, `gateway/nginx.conf` dùng allowlist chặt chỉ proxy đúng 17 tuyến public `/api/v1/*` và `/healthz`; mọi yêu cầu tới `/internal/*`, `/internal%2fv1/*` hoặc `/readyz` bị Nginx chặn trả `404`. Mạng `backend` trong `compose.yaml` đặt `internal: true`.
- **Kiểm chứng thực tế:** Tài khoản B cố tình gọi `GET`/`PATCH` lên `booking_id` của Tài khoản A nhận **`404 NOT_FOUND`**, không thấy booking của A trong `GET /bookings`, và khi B dùng `booking_id` của A để gọi `POST /api/v1/reviews` bị chặn bằng **`409 BOOKING_NOT_ELIGIBLE`**.

### 2.3. Input Validation & Anti-Tampering
- **Lớp Gateway (`gateway/nginx.conf`):** giới hạn `client_max_body_size 64k`, `proxy_connect_timeout 2s`, `proxy_read_timeout 15s`.
- **Lớp ứng dụng (`services/shared/validation.py` và các routes):**
  - Allowlist trường body chính xác (`body_fields(...)`) và query parameter (`query_args(...)`): từ chối `400 INVALID_REQUEST` nếu client gửi thiếu trường bắt buộc (như `POST /api/v1/reviews` thiếu `booking_id` — breaking change từ `f4c60fa`) hoặc gửi thêm trường giả mạo (`user_id`, `total_price_vnd`, `moderation_status` — chống Mass Assignment).
  - `resource_id()` kiểm tra regex UUID chuẩn trước khi truy vấn DB; SQLAlchemy ORM dùng tham số hóa hoàn toàn (chống SQL Injection).
  - Ràng buộc miền giá trị: mật khẩu 8–1024 byte UTF-8, `full_name` 1–120 ký tự không chứa null-byte/surrogate, review `rating` 1–5 và `content` 1–3000 ký tự, AI `prompt` 1–1000 ký tự, `radius_m` 100–5000, `per_page` 1–100.
  - `total_price_vnd` luôn được `booking-service` tính phía server từ `room_snapshot` của `hotel-service`.

### 2.4. Xử lý dữ liệu nhạy cảm, cô lập hạ tầng và Logging
- **Không lộ bí mật qua API:** `public_user()` loại bỏ `password_hash`; `/api/v1/auth/token` gắn `Cache-Control: no-store`; `/api/v1/reviews/me` gắn `Cache-Control: private, no-store`.
- **Structured Logging an toàn (`services/shared/http.py`):**
  - `g.request_id` được sinh cục bộ bằng `uuid4()` (chống log injection từ header client).
  - Log hoàn tất request chỉ ghi `{event, service, operation, status, request_id}` — không ghi `Authorization`, mật khẩu, body JSON hay nội dung review.
  - Exception chưa lường trước chỉ log `kind = type(error).__name__` và trả `500 INTERNAL_ERROR` tổng quát; SQLAlchemy bật `hide_parameters=True` (`services/shared/database.py`).
- **Cô lập container & database:** Tất cả 5 service chạy non-root `USER 10001:10001`; PostgreSQL tách 5 schema và 5 tài khoản riêng (`hg_auth`, `hg_hotel`, `hg_booking`, `hg_review`, `hg_ai`).
- **Điểm yếu về Logging phát hiện được:** `gateway/nginx.conf` dòng 11 đặt **`access_log off;`** — làm mất nhật ký truy cập ở lớp biên (IP nguồn, chuỗi 401/404 dò quét).

### 2.5. Đánh giá Rate Limiting & Rủi ro còn tồn tại

| Mức độ | Hạng mục / Rủi ro còn lại | Bằng chứng kiểm chứng | Tác động & Đề xuất khắc phục |
| --- | --- | --- | --- |
| **Cao** | **Chưa có Rate Limiting ở Gateway hoặc Auth/AI endpoints** | Probe 15 lần đăng nhập sai liên tiếp trên `POST /api/v1/auth/token`: **0/15 trả `429`** (15/15 trả `401`); `gateway/nginx.conf` không có `limit_req_zone`. | Dễ bị brute-force mật khẩu, spam tạo tài khoản và lạm dụng/đội chi phí API Gemini live. **Đề xuất:** bật Nginx `limit_req_zone` theo IP (`10r/m` cho `/auth/token`, `30r/m` cho `/ai/*`) + lockout/backoff theo tài khoản. |
| **Cao** | **Chưa có TLS/HTTPS & HSTS ở Gateway** | `gateway/nginx.conf` chỉ lắng nghe HTTP cổng `8080` (hiện chỉ bind `127.0.0.1` local). | Nếu mở ra mạng công khai sẽ lộ mật khẩu và Bearer JWT dạng plaintext. **Đề xuất:** bắt buộc TLS termination (HTTPS + `Strict-Transport-Security`) trước khi deploy ngoài loopback. |
| **Trung bình** | **Dùng chung khóa đối xứng `JWT_SECRET` (HS256) giữa nhiều service & lệch tài liệu** | `compose.yaml` cấp cùng `JWT_SECRET` cho `auth`, `booking`, `review`; `docs/04-api-events.md` mục 9 vẫn ghi *"RS256 vs HS256 chưa phê duyệt"*. | Nếu 1 service tiêu thụ token bị lộ `JWT_SECRET`, kẻ tấn công có thể tự ký JWT giả. **Đề xuất:** đồng bộ tài liệu mục 9 với HS256 hiện tại và nâng cấp sang **RS256/EdDSA** (JWKS public key). |
| **Trung bình** | **Không có cơ chế thu hồi JWT (revocation) & Refresh Token** | `booking-service` và `review-service` xác thực JWT stateless trong suốt 15 phút TTL. | Token bị đánh cắp vẫn dùng được cho tới khi hết `exp` (15 phút). **Đề xuất:** thêm danh sách đen `jti` trên Redis khi logout/revoke và bổ sung Refresh Token rotation hậu MVP. |
| **Trung bình** | **Thiếu Security Response Headers & tắt Access Log ở Gateway** | Live probe trên `GET /api/v1/hotels`: vắng mặt `X-Content-Type-Options`, `X-Frame-Options`, `Content-Security-Policy`, `HSTS`; `nginx.conf` có `access_log off;`. | Giảm lớp phòng vệ trình duyệt và thiếu audit trail lớp biên. **Đề xuất:** thêm `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, CORS tường minh và bật Nginx JSON access log (không log `Authorization`). |
| **Thấp** | **Chưa có phân quyền RBAC quản trị (admin/staff)** | `auth-service` hiện chỉ triển khai 1 vai trò duy nhất `role == "customer"`. | Đúng phạm vi MVP; cần bổ sung RBAC rõ ràng nếu mở rộng tính năng quản trị khách sạn/kiểm duyệt thủ công. *(Lưu ý: rủi ro spam review không qua booking đã được đóng ở `f4c60fa` nhờ kiểm tra `booking_id` + checkout.)* |

---

## 3. Kết quả chạy kịch bản Security Live Demo (`29/29 PASS` trên `f4c60fa`)

Script: [scripts/run-week15-security-demo.py](../../scripts/run-week15-security-demo.py)  
Bằng chứng chạy thật trên `f4c60fa` (`ff07217`, `http://127.0.0.1:18188`): [evidence/security/security-demo.json](evidence/security/security-demo.json), [security-demo.txt](evidence/security/security-demo.txt).

| Nhóm kiểm thử | Số ca | Kết quả | Tóm tắt hành vi đã chứng minh trực tiếp |
| --- | ---: | --- | --- |
| **Authentication** | 9 | **9/9 PASS** | Chặn không token (`401 + WWW-Authenticate: Bearer`) trên 5 endpoint bảo vệ (gồm `GET /reviews/me`); chặn malformed JWT, `alg=none`, tampered signature (`401`); sai mật khẩu và email không tồn tại trả cùng `401 INVALID_CREDENTIALS`. |
| **Sensitive Data** | 3 | **3/3 PASS** | Response đăng ký không chứa `password`/`password_hash`; `/auth/token` có `Cache-Control: no-store` và `expires_in=900`; `/reviews/me` có `Cache-Control: private, no-store`. |
| **Authorization (Cross-Account A vs B)** | 6 | **6/6 PASS** | A đọc được booking của A (`200`); B gọi `GET`/`PATCH` booking của A bị chặn `404 NOT_FOUND`; `GET /bookings` của B không chứa bản ghi của A; booking của A vẫn `confirmed`; B dùng `booking_id` của A để review bị chặn `409 BOOKING_NOT_ELIGIBLE`. |
| **Gateway Perimeter** | 5 | **5/5 PASS** | Gateway chặn `/internal/v1/availability/check`, `/internal/v1/rooms/{id}/booking-snapshot`, `/internal/v1/bookings/{id}/review-eligibility`, `/internal%2fv1/availability/check` và `/readyz` bằng `404 NOT_FOUND` ngay cả khi gửi kèm user JWT hợp lệ. |
| **Input Validation & Anti-Mass-Assignment** | 6 | **6/6 PASS** | Chặn `POST /reviews` thiếu `booking_id` (`400`, breaking change `f4c60fa`), chặn giả mạo `user_id` (`400`), chặn giả mạo `total_price_vnd` (`400`), chặn chuỗi SQL-like ở path UUID (`404`), chặn AI prompt >1000 ký tự (`422`), chặn mật khẩu <8 ký tự (`422`). |
| **Posture Probes (ghi nhận lỗ hổng thật)** | 2 probes | **Đã xác minh** | 15 lượt đăng nhập sai liên tiếp: **0/15 trả `429`** (chưa có rate limit); response public thiếu security headers (`X-Content-Type-Options`, `X-Frame-Options`, `CSP`, `HSTS`). |

---

## 4. Lệnh chạy trực tiếp Security Live Demo (tái hiện khi bảo vệ)

Chạy trên bất kỳ stack Docker cô lập nào (không in/lưu JWT hay mật khẩu ra màn hình hoặc file JSON):

```powershell
# 1. Dựng stack cô lập
Remove-Item Env:COMPOSE_FILE, Env:COMPOSE_PROFILES -ErrorAction SilentlyContinue
$secProject = "hotelgenie-geo-w15-sec-$([guid]::NewGuid().ToString('N').Substring(0,8))"
$secEnv = Join-Path $env:TEMP "$secProject.env"
$env:DEMO_SEED = '1'; $env:AI_PROVIDER = 'fake'; $env:PLACES_PROVIDER = 'seed'; $env:GATEWAY_PORT = '18190'
.\.venv\Scripts\python.exe -B scripts/init_local_env.py --output $secEnv --gateway-port 18190
docker compose -f compose.yaml --env-file $secEnv -p $secProject up -d --wait --wait-timeout 180

# 2. Chạy Security Live Demo (29 checks + 2 posture probes, tự dọn booking demo sau khi xong)
.\.venv\Scripts\python.exe -B scripts/run-week15-security-demo.py `
  --base-url http://127.0.0.1:18190 `
  --json-out docs/week15/evidence/security/security-demo.json

# 3. Dọn dẹp container/network sau khi demo
docker compose -f compose.yaml --env-file $secEnv -p $secProject down
```
