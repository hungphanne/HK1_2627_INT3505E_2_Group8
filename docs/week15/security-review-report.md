# HotelGenie Week 15 — Security Review Report

**Phiên bản đánh giá (SHA):** `4d18679b637c17ce01d3460b71edd61d4c4a5ee2` (`origin/integration/w15-product`)  
**Nhánh làm việc:** `docs/w15-quality` (PR vào `integration/w15-product`)  
**Ngày thực hiện:** 15/12/2026  
**Người thực hiện:** Bạch Mai Phương (`24021599`)

---

## 1. Phạm vi và phương pháp đánh giá

Đánh giá kết hợp hai phương pháp:
1. **Static Code & Configuration Review:** rà soát trực tiếp mã nguồn thật tại `services/shared/security.py`, `services/shared/factory.py`, `services/shared/http.py`, `services/shared/validation.py`, `services/shared/internal.py`, `services/shared/database.py`, `services/auth-service/app/api/routes.py`, `services/booking-service/app/api/routes.py`, `services/review-service/app/api/routes.py`, `services/ai-service/app/api/routes.py`, `gateway/nginx.conf`, `compose.yaml` và các `Dockerfile`.
2. **Dynamic Live Verification qua Gateway:** chạy kịch bản [scripts/run-week15-security-demo.py](../../scripts/run-week15-security-demo.py) trên stack Docker cô lập `hotelgenie-geo-w15-perf-912c603c` (`http://127.0.0.1:18188`, catalog tích hợp Đà Nẵng + seed) và lưu bằng chứng không chứa secret tại [evidence/security/security-demo.json](evidence/security/security-demo.json) và [security-demo.txt](evidence/security/security-demo.txt).

---

## 2. Đánh giá chi tiết từng khía cạnh bảo mật

### 2.1. Authentication (Xác thực)
- **Cơ chế triển khai (`services/shared/security.py`, `services/auth-service/app/api/routes.py`):**
  - Sử dụng Bearer JWT ký bằng **HS256**, thời hạn ngắn `ACCESS_TOKEN_SECONDS = 900` (15 phút).
  - Xác thực bắt buộc toàn bộ claims `iss` (`hotelgenie`), `aud` (`hotelgenie-api`), `sub` (phải parse thành UUID hợp lệ), `exp`, chữ ký, và giới hạn độ dài token tối đa `4096` byte (`bearer_is_valid`).
  - Khóa bí mật `JWT_SECRET` và `INTERNAL_JWT_SECRET` được tách riêng biệt; cả hai bắt buộc tối thiểu **32 bytes** khi khởi động service (`require_key` trong `services/shared/factory.py`).
  - Mật khẩu được băm bằng `werkzeug.security.generate_password_hash` (mặc định `scrypt` trên Werkzeug 3.x); khi đăng nhập email không tồn tại vẫn chạy `check_password_hash(DUMMY_HASH, password)` để giảm chênh lệch thời gian (mitigate timing-based account enumeration) và trả cùng mã lỗi `401 INVALID_CREDENTIALS`.
  - Mọi phản hồi `401` đều trả `application/problem+json` kèm header `WWW-Authenticate: Bearer`.
  - `GET /api/v1/users/me` kiểm tra lại trạng thái `user.active` và `user.role == "customer"` trong DB mỗi lần gọi.
- **Kiểm chứng thực tế:** Đã xác nhận `401` khi thiếu token (4 endpoint bảo vệ), token sai định dạng, token không ký `alg=none`, token bị sửa chữ ký và đăng nhập sai mật khẩu/email không tồn tại (trả cùng lỗi `INVALID_CREDENTIALS`).

### 2.2. Authorization & Ownership (Phân quyền & Chống truy cập chéo IDOR)
- **Nguyên tắc phân biệt Authentication vs Authorization trong HotelGenie:**
  - *Authentication* trả lời "bạn là ai?" (JWT hợp lệ → gán `g.user_id = UUID(claims["sub"])`).
  - *Authorization / Ownership* trả lời "bạn có được đọc/sửa tài nguyên này không?".
- **Cơ chế bảo vệ dữ liệu chéo giữa 2 tài khoản (`services/booking-service/app/api/routes.py`, `services/review-service/app/api/routes.py`):**
  - Mọi hành động đọc/hủy booking đi qua `owned_booking()` với điều kiện SQL bắt buộc `WHERE id = :booking_id AND user_id = g.user_id`. Nếu không khớp chủ sở hữu, trả **`404 NOT_FOUND`** thay vì `403` để không tiết lộ sự tồn tại của `booking_id` thuộc người khác (chống IDOR + existence oracle).
  - `GET /api/v1/bookings` luôn lọc cứng `WHERE user_id = g.user_id`.
  - `POST /api/v1/bookings` và `POST /api/v1/reviews` lấy danh tính chủ sở hữu từ `g.user_id` của JWT, không bao giờ nhận `user_id` từ JSON body.
- **Tách biệt quyền nội bộ (Service-to-Service):**
  - Hai tuyến nội bộ (`/internal/v1/availability/check` và `/internal/v1/rooms/{id}/booking-snapshot`) yêu cầu **Internal JWT riêng** (`INTERNAL_JWT_SECRET`, `iss=hotelgenie-internal`, `lifetime=30s`) kèm kiểm tra chính xác `sub` là service được phép (`hotel-service` hoặc `booking-service`). User JWT không thể gọi internal API.
  - Ở lớp biên mạng, `gateway/nginx.conf` dùng allowlist chặt chỉ proxy đúng 16 tuyến public `/api/v1/*` và `/healthz`; mọi yêu cầu tới `/internal/*`, `/internal%2fv1/*` hoặc `/readyz` bị Nginx chặn trả `404`. Mạng `backend` trong `compose.yaml` đặt `internal: true`.
- **Kiểm chứng thực tế:** Tài khoản B cố tình gọi `GET` và `PATCH` lên `booking_id` của Tài khoản A đều nhận **`404 NOT_FOUND`**; `GET /api/v1/bookings` của Tài khoản B trả danh sách rỗng không chứa booking của A; trạng thái booking của A vẫn giữ nguyên `confirmed`.

### 2.3. Input Validation & Anti-Tampering
- **Lớp Gateway (`gateway/nginx.conf`):** giới hạn `client_max_body_size 64k`, `proxy_connect_timeout 2s`, `proxy_read_timeout 15s`.
- **Lớp ứng dụng (`services/shared/validation.py` và các routes):**
  - Allowlist trường body chính xác (`body_fields(...)`) và query parameter (`query_args(...)`): tự động từ chối `400 INVALID_REQUEST` nếu client cố tình gửi thêm trường (`user_id`, `total_price_vnd`, `moderation_status`, v.v. — chống Mass Assignment).
  - `resource_id()` kiểm tra regex UUID chuẩn trước khi truy vấn DB; SQLAlchemy ORM dùng tham số hóa hoàn toàn (chống SQL Injection).
  - Ràng buộc miền giá trị rõ ràng: mật khẩu 8–1024 byte UTF-8, `full_name` 1–120 ký tự không chứa null-byte/surrogate, review `rating` 1–5 và `content` 1–3000 ký tự, AI `prompt` 1–1000 ký tự, `radius_m` 100–5000, `per_page` 1–100.
  - Giá đặt phòng `total_price_vnd` luôn được `booking-service` tính phía server từ `room_snapshot` nội bộ của `hotel-service`, không tin tưởng giá từ client.

### 2.4. Xử lý dữ liệu nhạy cảm, cô lập hạ tầng và Logging
- **Không lộ bí mật qua API:** `public_user()` chỉ trả `id`, `email`, `full_name`, `role` (loại bỏ `password_hash`); `POST /api/v1/auth/token` gắn `Cache-Control: no-store`.
- **Structured Logging an toàn (`services/shared/http.py`):**
  - `g.request_id` được sinh cục bộ bằng `uuid4()` (không dùng header tùy ý của client để tránh log injection).
  - Log hoàn tất request chỉ ghi `{event, service, operation, status, request_id}` — không ghi `Authorization`, mật khẩu, body JSON hay nội dung review.
  - Exception chưa lường trước chỉ log `kind = type(error).__name__` và trả `500 INTERNAL_ERROR` tổng quát (không lộ stack trace); SQLAlchemy bật `hide_parameters=True` (`services/shared/database.py`) để tránh lộ tham số SQL khi có lỗi DB.
- **Cô lập container & database:**
  - Tất cả 5 service chạy với non-root `USER 10001:10001`.
  - PostgreSQL tách 5 schema và 5 tài khoản riêng (`hg_auth`, `hg_hotel`, `hg_booking`, `hg_review`, `hg_ai`) với mật khẩu riêng, không có khóa ngoại xuyên schema.
- **Điểm yếu về Logging phát hiện được:** `gateway/nginx.conf` dòng 11 đang đặt **`access_log off;`** — làm mất nhật ký truy cập ở lớp biên (IP nguồn, User-Agent, chuỗi 401/404 dò quét), gây khó khăn cho điều tra sự cố và phát hiện brute-force.

### 2.5. Đánh giá Rate Limiting & Rủi ro còn tồn tại

| Mức độ | Hạng mục / Rủi ro còn lại | Bằng chứng kiểm chứng | Tác động & Đề xuất khắc phục |
| --- | --- | --- | --- |
| **Cao** | **Chưa có Rate Limiting ở Gateway hoặc Auth/AI endpoints** | Probe 15 lần đăng nhập sai liên tiếp trên `POST /api/v1/auth/token`: **0/15 trả `429`** (15/15 trả `401`); `gateway/nginx.conf` không có `limit_req_zone`. | Dễ bị brute-force mật khẩu, spam tạo tài khoản và lạm dụng/đội chi phí API Gemini live. **Đề xuất:** bật Nginx `limit_req_zone` theo IP (ví dụ `10r/m` cho `/auth/token`, `30r/m` cho `/ai/*`) + lockout/backoff theo tài khoản. |
| **Cao** | **Chưa có TLS/HTTPS & HSTS ở Gateway** | `gateway/nginx.conf` chỉ lắng nghe HTTP cổng `8080` (hiện chỉ bind `127.0.0.1` local). | Nếu mở ra mạng công khai sẽ lộ mật khẩu và Bearer JWT ở dạng plaintext. **Đề xuất:** bắt buộc TLS termination (HTTPS + `Strict-Transport-Security`) ở reverse proxy/load balancer trước khi deploy ngoài loopback. |
| **Trung bình** | **Dùng chung khóa đối xứng `JWT_SECRET` (HS256) giữa nhiều service & lệch tài liệu** | `compose.yaml` cấp cùng `JWT_SECRET` cho `auth`, `booking`, `review`; `docs/04-api-events.md` mục 9 vẫn ghi *"RS256 vs HS256 chưa phê duyệt"*. | Nếu 1 service tiêu thụ token bị lộ `JWT_SECRET`, kẻ tấn công có thể tự ký JWT giả. **Đề xuất:** đồng bộ tài liệu mục 9 với HS256 hiện tại và nâng cấp sang **RS256/EdDSA** (chỉ `auth-service` giữ private key, các service khác xác thực bằng JWKS public key). |
| **Trung bình** | **Không có cơ chế thu hồi JWT (revocation) & Refresh Token** | `booking-service` và `review-service` xác thực JWT hoàn toàn stateless trong suốt 15 phút TTL. | Token bị đánh cắp vẫn gọi được Booking/Review cho tới khi hết hạn `exp` (15 phút). **Đề xuất:** giữ TTL ngắn (5–15p), thêm danh sách đen `jti` trên Redis khi logout/revoke và bổ sung Refresh Token rotation nếu mở rộng ngoài MVP. |
| **Trung bình** | **Thiếu Security Response Headers & tắt Access Log ở Gateway** | Live probe trên `GET /api/v1/hotels`: vắng mặt `X-Content-Type-Options`, `X-Frame-Options`, `Content-Security-Policy`, `HSTS`; `nginx.conf` có `access_log off;`. | Giảm lớp phòng vệ trình duyệt và thiếu audit trail lớp biên. **Đề xuất:** thêm `add_header X-Content-Type-Options nosniff;`, `X-Frame-Options DENY;`, cấu hình CORS tường minh và bật Nginx JSON access log (không log header `Authorization`). |
| **Thấp** | **Chưa có RBAC quản trị và kiểm tra điều kiện booking khi gửi review** | `auth-service` chỉ cho phép `role == "customer"`; `review-service` cho phép mọi user có JWT gửi review cho bất kỳ khách sạn tồn tại nào. | Đúng phạm vi prototype MVP nhưng có thể bị spam review ảo. **Đề xuất:** bổ sung kiểm tra booking đã hoàn tất (`completed`) khi nâng cấp hậu MVP. |

---

## 3. Kết quả chạy kịch bản Security Live Demo (`24/24 PASS`)

Script: [scripts/run-week15-security-demo.py](../../scripts/run-week15-security-demo.py)  
Bằng chứng chạy thật trên `4d18679` (`http://127.0.0.1:18188`): [evidence/security/security-demo.json](evidence/security/security-demo.json), [security-demo.txt](evidence/security/security-demo.txt).

| Nhóm kiểm thử | Số ca | Kết quả | Tóm tắt hành vi đã chứng minh trực tiếp |
| --- | ---: | --- | --- |
| **Authentication** | 8 | **8/8 PASS** | Chặn không token (`401 + WWW-Authenticate: Bearer`) trên 4 endpoint bảo vệ; chặn malformed JWT, `alg=none`, tampered signature (`401`); sai mật khẩu và email không tồn tại trả cùng `401 INVALID_CREDENTIALS`. |
| **Sensitive Data** | 2 | **2/2 PASS** | Response đăng ký không chứa `password`/`password_hash`; `/auth/token` có `Cache-Control: no-store` và `expires_in=900`. |
| **Authorization (Cross-Account A vs B)** | 5 | **5/5 PASS** | A đọc được booking của A (`200`); B gọi `GET` và `PATCH` booking của A đều bị chặn `404 NOT_FOUND`; `GET /bookings` của B không thấy bản ghi của A; booking của A vẫn `confirmed` sau tấn công. |
| **Gateway Perimeter** | 4 | **4/4 PASS** | Gateway chặn `/internal/v1/availability/check`, `/internal/v1/rooms/{id}/booking-snapshot`, `/internal%2fv1/availability/check` và `/readyz` bằng `404 NOT_FOUND` ngay cả khi gửi kèm user JWT hợp lệ. |
| **Input Validation & Anti-Mass-Assignment** | 5 | **5/5 PASS** | Chặn giả mạo `user_id` khi review (`400`), chặn giả mạo `total_price_vnd` khi đặt phòng (`400`), chặn chuỗi SQL-like ở path UUID (`404`), chặn AI prompt >1000 ký tự (`422`), chặn mật khẩu <8 ký tự (`422`). |
| **Posture Probes (ghi nhận lỗ hổng thật)** | 2 probes | **Đã xác minh** | 15 lượt đăng nhập sai liên tiếp: **0/15 trả `429`** (chưa có rate limit); response public thiếu security headers (`X-Content-Type-Options`, `X-Frame-Options`, `CSP`, `HSTS`). |

---

## 4. Lệnh chạy trực tiếp Security Live Demo (tái hiện khi bảo vệ)

Chạy trên bất kỳ stack Docker cô lập nào (ví dụ cổng `18188`, không in/lưu JWT hay mật khẩu ra màn hình hoặc file JSON):

```powershell
# 1. Dựng stack cô lập (nếu chưa có sẵn)
$secProject = "hotelgenie-geo-w15-sec-$([guid]::NewGuid().ToString('N').Substring(0,8))"
$secEnv = Join-Path $env:TEMP "$secProject.env"
$env:DEMO_SEED = '1'; $env:AI_PROVIDER = 'fake'; $env:PLACES_PROVIDER = 'seed'; $env:GATEWAY_PORT = '18190'
.\.venv\Scripts\python.exe -B scripts/init_local_env.py --output $secEnv --gateway-port 18190
docker compose --env-file $secEnv -p $secProject up --build -d --wait --wait-timeout 180

# 2. Chạy Security Live Demo (24 checks + 2 posture probes, tự dọn booking demo sau khi xong)
.\.venv\Scripts\python.exe -B scripts/run-week15-security-demo.py `
  --base-url http://127.0.0.1:18190 `
  --json-out docs/week15/evidence/security/security-demo.json

# 3. Dọn dẹp container/network sau khi demo
docker compose --env-file $secEnv -p $secProject down
```
