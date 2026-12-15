# HotelGenie — Week 15 Security Review & Risk Register (TV4)

- **Baseline SHA:** `0df40db99c309a757a500705abf19e6e93c26cab` (`origin/project`, PR #24)
- **Branch:** `feat/w15-security-lifecycle`
- **Phạm vi kiểm tra:** `auth-service`, `booking-service`, `review-service`, `hotel-service`, `ai-service`, `services/shared/*`, `gateway/nginx.conf`, `compose.yaml`, `infra/db/migrate.py`, `docs/data-design/001_initial.sql`, `scripts/init_local_env.py`.
- **Nguyên tắc báo cáo:** Phân biệt rõ **Cơ chế đã triển khai (Implemented)**, **Hạn chế/chưa có (Limitation/Gap)**, và **Khuyến nghị đề xuất (Proposed)**. Không chứa JWT, password, hay API key trong báo cáo và evidence.

---

## 1. Xác minh Implementation theo từng thành phần (Code Audit)

### 1.1 Password Hashing & Authentication (`auth-service`)
| Cơ chế | Trạng thái | File / Hàm dẫn chứng | Chi tiết xác minh |
|---|---|---|---|
| Password hashing | **Implemented** | `services/auth-service/app/api/routes.py` — `register()` (L47), `login()` (L66) | Dùng `werkzeug.security.generate_password_hash` (Werkzeug 3.x mặc định `scrypt:32768:8:1` + salt ngẫu nhiên 16 byte) và `check_password_hash`. Không bao giờ trả `password_hash` trong `public_user()` (L35–36). |
| Chống timing attack / user enumeration | **Implemented** | `services/auth-service/app/api/routes.py` — `DUMMY_HASH` (L12), `login()` (L66–68) | Luôn chạy `check_password_hash(user.password_hash if user else DUMMY_HASH, password)` kể cả khi email không tồn tại; trả đồng nhất `401 INVALID_CREDENTIALS` ("Invalid email or password") cho sai mật khẩu, email không tồn tại, tài khoản inactive hoặc sai role. |
| Chống cache token | **Implemented** | `services/auth-service/app/api/routes.py` — `login()` (L71) | Gắn header `Cache-Control: no-store` cho response `POST /api/v1/auth/token`. |
| Kiểm tra trạng thái tài khoản | **Implemented (một phần)** | `services/auth-service/app/api/routes.py` — `me()` (L79–80) | `/api/v1/users/me` kiểm tra `user is None or not user.active or user.role != "customer"` từ DB. Tuy nhiên `booking-service` và `review-service` chỉ xác thực stateless JWT (không truy vấn `auth.users.active`). |

### 1.2 JWT Issuance & Validation (`services/shared/security.py`, `factory.py`)
| Cơ chế | Trạng thái | File / Hàm dẫn chứng | Chi tiết xác minh |
|---|---|---|---|
| Thuật toán & khóa tách biệt | **Implemented** | `services/shared/security.py` — `token_settings()` (L10–13), `issue_jwt()` (L16–22), `bearer_is_valid()` (L25–40) | Khóa user (`JWT_SECRET`, `iss="hotelgenie"`, `aud="hotelgenie-api"`, TTL `900s`) tách biệt hoàn toàn với khóa nội bộ (`INTERNAL_JWT_SECRET`, `iss="hotelgenie-internal"`, `aud=<target>`, TTL `30s`, `sub=<caller>`). |
| Pin thuật toán HS256 & required claims | **Implemented** | `services/shared/security.py` — `bearer_is_valid()` (L32–34) | Cố định `algorithms=["HS256"]` (chống `alg: none` và algorithm confusion) và bắt buộc `options={"require": ["iss", "aud", "sub", "exp"]}`. |
| Kiểm tra độ dài token & định dạng `sub` | **Implemented** | `services/shared/security.py` (L27, L37) | Từ chối token > 4096 ký tự; parse `g.user_id = UUID(claims["sub"])` đối với user token; kiểm tra `claims["sub"] == policy` đối với internal token. |
| Kiểm tra độ mạnh secret khi khởi động | **Implemented** | `services/shared/factory.py` — `require_key()` (L68–71) | Fail-fast `RuntimeError` nếu `JWT_SECRET` hoặc `INTERNAL_JWT_SECRET` dưới 32 bytes. |
| Chuẩn `401` + `WWW-Authenticate` | **Implemented** | `services/shared/factory.py` (L50–51), `services/shared/http.py` — `problem()` (L14–15) | Trả `401 application/problem+json` với `code="UNAUTHORIZED"` và header `WWW-Authenticate: Bearer`. |
| Thu hồi token (Revocation / Logout) | **Not Implemented** | `services/shared/security.py` | Chưa có refresh token, logout endpoint hay JWT blocklist/revocation store (token sống tối đa 15 phút). |

### 1.3 Ownership & Authorization (`booking-service`, `review-service`)
| Cơ chế | Trạng thái | File / Hàm dẫn chứng | Chi tiết xác minh |
|---|---|---|---|
| Ownership trên Booking (IDOR/BOLA) | **Implemented** | `services/booking-service/app/api/routes.py` — `owned_booking()` (L123–128), `get_booking()` (L131–135), `cancel_booking()` (L153–166), `list_bookings()` (L138–150) | Lọc bắt buộc `model.id == booking_id, model.user_id == g.user_id`. Khi user B truy cập hoặc hủy booking của user A, trả **`404 NOT_FOUND`** (đúng contract OpenAPI, **không** trả `403`, tránh lộ sự tồn tại của booking ID). `list_bookings` lọc cứng `model.user_id == g.user_id`. |
| Gán `user_id` phía server | **Implemented** | `services/booking-service/app/api/routes.py` (L79, L103, L110); `services/review-service/app/api/routes.py` (L31) | `user_id` luôn lấy từ `g.user_id` sau khi xác thực JWT; idempotency key cũng được scope theo `(g.user_id, BOOKING_PATH, key)`. |
| Ẩn review chưa duyệt | **Implemented** | `services/review-service/app/api/routes.py` — `list_reviews()` (L52) | Endpoint công khai `GET /api/v1/hotels/<hotel_id>/reviews` chỉ trả `moderation_status == "approved"`. Không có public endpoint để sửa trạng thái kiểm duyệt (chỉ worker nội bộ gọi `apply_moderation()`). |
| Kiểm tra điều kiện đã đặt phòng khi review | **Not Implemented** (tại baseline `0df40db`) | `services/review-service/app/api/routes.py` — `submit_review()` (L19–43) | Bất kỳ user đã đăng nhập nào cũng có thể gửi không giới hạn review cho khách sạn tồn tại (chỉ kiểm tra `require_hotel(hotel_id)`). |

### 1.4 Input Validation & Mass Assignment (`services/shared/validation.py`)
| Cơ chế | Trạng thái | File / Hàm dẫn chứng | Chi tiết xác minh |
|---|---|---|---|
| Exact-key JSON body validation | **Implemented** | `services/shared/validation.py` — `body_fields()` (L15–19) | Kiểm tra `body.keys() != set(fields)` → chặn hoàn toàn mass assignment (ví dụ gửi thừa `role: "admin"`, `user_id`, `moderation_status: "approved"`, `total_price_vnd`). |
| Whitelist query parameters | **Implemented** | `services/shared/validation.py` — `query_args()` (L53–57) | Từ chối tham số lạ và tham số lặp (HTTP Parameter Pollution). |
| Validation kiểu chặt chẽ | **Implemented** | `services/shared/validation.py` — `resource_id()` (L22–31), `stay_dates()` (L34–46), `query_int()` (L60–72); `booking-service` (L72); `review-service` (L23–27) | Kiểm tra regex UUID, regex ngày `YYYY-MM-DD`, `type(x) is not int` (chặn `True`/`False`), chặn null byte `\x00` và UTF-16 surrogate. |
| Giới hạn kích thước payload | **Implemented** | `gateway/nginx.conf` (L12), `services/shared/config.py` (L19) | Giới hạn `64 KB` ở cả Nginx (`client_max_body_size 64k`) và Flask (`MAX_CONTENT_LENGTH = 64 * 1024`), trả `413` khi vượt ngưỡng. |
| Chống SQL Injection | **Implemented** | `services/shared/database.py`, các `routes.py`, `infra/db/migrate.py` | Toàn bộ truy vấn dùng SQLAlchemy parameterized queries (`select()`, `where()`); migration dùng `psycopg.sql.Identifier` / `sql.Literal`. |

---

## 2. Đánh giá Vận hành & Hạ tầng Bảo mật

1. **Rate Limiting:** **Chưa triển khai (Not Implemented)** ở cả Nginx Gateway (`gateway/nginx.conf` không có `limit_req_zone` / `limit_req`) lẫn tầng ứng dụng (`auth-service`, `booking-service`, `review-service`, `ai-service`). Lưu ý: `429 AI_RATE_LIMITED` trong `services/ai-service/app/api/routes.py` (L200, L232) chỉ được trả khi upstream provider (Gemini/OSM) trả rate-limit, **không phải** rate limiter nội bộ của HotelGenie.
2. **Logging & Request ID:**
   - **Đã triển khai:** `services/shared/http.py` (`configure_http`, L19–47) sinh `g.request_id = str(uuid4())` cục bộ (bỏ qua header `X-Request-ID` từ client để chống log injection), gắn vào response header `X-Request-ID` và structured JSON log (`event`, `service`, `operation`, `status`, `request_id`). Không ghi log token, mật khẩu hay request body. `DEBUG = False` cố định (`config.py:20`); `hide_parameters=True` trên SQLAlchemy engine (`database.py:9`).
   - **Hạn chế:** `gateway/nginx.conf:11` đang đặt `access_log off;` (mất audit log ở tầng edge cho request 404/503/IP client), và `services/shared/internal.py:22–23` chưa truyền `X-Correlation-ID` / `X-Request-ID` sang upstream nội bộ.
3. **Secret Management:**
   - **Đã triển khai:** `.env` và `.env.*` được ignore bởi `.gitignore` (L1–2); `scripts/init_local_env.py` sinh khóa 256-bit bằng `secrets.token_hex(32)` không in ra stdout; `compose.yaml` bắt buộc thiết lập tất cả mật khẩu/secret qua `${VAR:?Set VAR}` (fail-fast).
   - **Hạn chế:** Secret vẫn lưu dạng file `.env` cục bộ và env var container; chưa hỗ trợ JWT key rotation (`kid` header).
4. **Quyền Database & Cách ly mạng:**
   - **Đã triển khai:** `infra/db/migrate.py` (L30–85) tạo 5 schema riêng (`auth`, `hotel`, `booking`, `review`, `ai`) và 5 user DB riêng (`hg_auth`, `hg_hotel`, `hg_booking`, `hg_review`, `hg_ai`). Thu hồi `CONNECT, TEMPORARY` và `CREATE ON SCHEMA public` khỏi `PUBLIC`; mỗi user chỉ có `USAGE` và `SELECT, INSERT, UPDATE, DELETE` trong đúng schema của mình (không có quyền DDL hay truy cập chéo schema).
   - **Đã triển khai:** Tất cả Dockerfile chạy non-root `USER 10001:10001`; `postgres` và `redis` nằm trong mạng `backend` (`internal: true`); chỉ `gateway` mở cổng ra `127.0.0.1:${GATEWAY_PORT:-8080}:8080` với allowlist regex route chặt chẽ (không proxy `/internal/v1/*`).
   - **Hạn chế:** `redis` (`compose.yaml:39`) chưa bật `--requirepass` / ACL; `gateway` chạy HTTP thuần (chưa có TLS và security headers).

---

## 3. Kết quả Kiểm thử Bảo mật Thực tế (Security Test Evidence)

### 3.1 Môi trường & Phạm vi thực thi
- **SHA:** `0df40db99c309a757a500705abf19e6e93c26cab`
- **Môi trường cục bộ:** Windows 11, Python `3.12.10` (`.venv`), `pytest 9.2.0` (Docker chưa cài đặt trên máy cục bộ).
- **Lệnh tái lập:**
  ```powershell
  .\.venv\Scripts\python.exe -B -m pytest -v tests/test_w15_security.py
  .\.venv\Scripts\python.exe -B scripts/demo_w15_security.py --mode in-process --json-out docs/week15/evidence/security/security-scenario-inprocess.json
  .\.venv\Scripts\python.exe -B docs/contracts/validate_contracts.py
  ```

### 3.2 Bảng kết quả PASS / FAIL / BLOCKED
| Nhóm kiểm tra | Môi trường chạy | Kết quả | Chi tiết / Evidence |
|---|---|---|---|
| Password hashing (`scrypt:`) & không rò rỉ `password_hash` | In-process (real Flask apps) | **PASS** | `tests/test_w15_security.py::test_password_is_hashed_with_scrypt_and_never_returned` |
| Login sai mật khẩu / email không tồn tại (uniform `401` + `WWW-Authenticate`) | In-process (real Flask apps) | **PASS** | `tests/test_w15_security.py::test_login_rejects_wrong_password_and_unknown_email_uniformly` |
| Thiếu JWT, JWT sai cấu trúc, hết hạn, sai chữ ký, sai `aud`, sai `iss`, `alg=none`, dùng internal JWT trên public route (trên `/users/me`, `GET/POST /bookings`, `POST /reviews`) | In-process (real Flask apps) | **PASS** (4/4 endpoints × 8 biến thể = 32 case) | `docs/week15/evidence/security/pytest-w15-security.txt` |
| Dùng User JWT gọi `/internal/v1/availability/check` | In-process (real Flask apps) | **PASS** | Trả `401 UNAUTHORIZED` |
| Truy cập chéo User A/B (`GET /api/v1/bookings/{id}`, `PATCH /api/v1/bookings/{id}`, `GET /api/v1/bookings`) | In-process (real Flask apps) | **PASS** | User B nhận `404 NOT_FOUND` (đúng contract), không thấy booking A trong list; booking A vẫn `confirmed` |
| Input validation, mass assignment (`role=admin`, `user_id`, `moderation_status`), boolean `guests`, SQLi string UUID, null byte, rating > 5 | In-process (real Flask apps) | **PASS** | Trả đúng `400` / `404` / `422` theo contract |
| Payload vượt 64 KB (`413`) & server-generated `X-Request-ID` & fail-fast `JWT_SECRET < 32B` | In-process (real Flask apps) | **PASS** | 12/12 tests PASS (`docs/week15/evidence/security/pytest-w15-security.txt`) |
| Live Security Scenario script (10 bước, đã redact token/password) | In-process | **PASS (10/10)** | `docs/week15/evidence/security/security-scenario-inprocess.txt`, `security-scenario-inprocess.json` |
| Contract validation (`openapi-public.yaml`, `openapi-internal.yaml`, event schemas) | Local Python | **PASS** | 15 public ops, 2 internal ops, 4 event schemas PASS |
| Live Gateway (Nginx) + PostgreSQL role isolation + controlled low-load rate-limit probe | Isolated Docker Compose stack | **BLOCKED (local host không có Docker)** | Không bịa kết quả. Đã chuẩn bị sẵn lệnh cho TV1 chạy trên máy có Docker (mục 5.2). |

---

## 4. Risk Register (Sổ đăng ký Rủi ro)

| ID | Rủi ro | Bằng chứng (File / Thực nghiệm) | Mức độ | Trạng thái | Mitigation hiện có & Khuyến nghị (Proposed) |
|---|---|---|---|---|---|
| **R-01** | **Thiếu Rate Limiting / Brute-force protection** trên Auth (`POST /auth/token`, `/auth/register`) và AI (`POST /ai/searches`) | `gateway/nginx.conf` không có `limit_req_zone`/`limit_req`; các route trong `auth-service` và `ai-service` không có limiter | **High** | **Open (Hạn chế MVP)** | *Hiện có:* `scrypt` làm chậm brute-force. *Đề xuất:* Thêm Nginx `limit_req_zone` (vd: `5r/m` burst `5` cho `/api/v1/auth/token`, `10r/m` cho `/api/v1/ai/searches`, `60r/m` cho API chung) trả `429` + `Retry-After`; kết hợp lockout tạm thời theo email+IP bằng Redis. |
| **R-02** | **Truyền tải HTTP không mã hóa (No TLS) & thiếu HTTP Security Headers** ở Gateway | `gateway/nginx.conf:10` (`listen 8080;`), thiếu `HSTS`, `X-Content-Type-Options`, `X-Frame-Options`, `server_tokens off` | **High** (nếu expose ra mạng ngoài) | **Open (Chấp nhận cho local `127.0.0.1`)** | *Hiện có:* `compose.yaml:193` chỉ bind `127.0.0.1`. *Đề xuất:* Terminate TLS 1.2+ tại Reverse Proxy/Ingress khi deploy production; thêm `server_tokens off`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Strict-Transport-Security`. |
| **R-03** | **Redis không bật xác thực (`--requirepass` / ACL)** | `compose.yaml:39` (`redis-server --appendonly yes --appendfsync always`) | **Medium** | **Open (Giảm thiểu một phần)** | *Hiện có:* `redis` chỉ nằm trong mạng Docker `backend` (`internal: true`), không expose port ra host. *Đề xuất:* Bật Redis ACL riêng cho từng service (`booking-relay`, `review-relay`, `ai-worker`) và `--requirepass` từ secret. |
| **R-04** | **Stateless JWT không thể thu hồi trước khi hết hạn (15 phút)** | `services/shared/security.py:7` (`ACCESS_TOKEN_SECONDS = 900`), không có logout/blocklist; `booking-service`/`review-service` không kiểm tra `auth.users.active` | **Medium** | **Open (Trade-off thiết kế)** | *Hiện có:* TTL ngắn (15 phút), `Cache-Control: no-store`. *Đề xuất:* Nếu cần logout tức thì ở bản sau, thêm `jti` claim + Redis denylist TTL 15 phút và luồng refresh token xoay vòng. |
| **R-05** | **Tắt `access_log` ở Nginx & chưa truyền Correlation ID liên service** | `gateway/nginx.conf:11` (`access_log off;`); `services/shared/internal.py:22–23` không gửi `X-Request-ID` | **Medium** | **Open** | *Hiện có:* Service log structured JSON với `request_id` UUIDv4. *Đề xuất:* Bật JSON `access_log` tại Nginx (không log header `Authorization`), truyền `X-Correlation-ID` đã sanitize qua các lời gọi nội bộ. |
| **R-06** | **Review không kiểm tra điều kiện đã booking & không giới hạn số lượng/user** | `services/review-service/app/api/routes.py:19–43` chỉ gọi `require_hotel(hotel_id)` | **Medium** | **Open (tại `0df40db`)** | *Hiện có:* Review mới luôn ở trạng thái `pending`, không hiển thị công khai trước khi AI kiểm duyệt. *Đề xuất:* Kiểm tra điều kiện đã có booking hợp lệ tại khách sạn và giới hạn 1 review/booking (hoặc quota theo ngày) để tránh spam & tốn phí Gemini API. |
| **R-07** | **Quản lý Secret qua `.env` cục bộ & chưa hỗ trợ JWT key rotation (`kid`)** | `.env.example`, `scripts/init_local_env.py`, `services/shared/security.py:32` chỉ đọc 1 `JWT_SECRET` | **Low-Medium** | **Open (Phù hợp local/MVP)** | *Hiện có:* `.env` được `.gitignore`, khóa 256-bit ngẫu nhiên, fail-fast < 32B. *Đề xuất:* Dùng Secret Manager (Vault/KMS/GitHub Environments) và hỗ trợ nhiều khóa ký theo `kid` để rotate không downtime. |
| **R-08** | **Endpoint AI (`/api/v1/ai/searches`, `/nearby-places`) công khai không cần JWT** | `services/ai-service/app/api/routes.py:252–253` (`policy=None`) | **Low-Medium** | **Open** | *Hiện có:* Mặc định chạy `AI_PROVIDER=fake`, `PLACES_PROVIDER=seed`, có timeout budget 9s/13s. *Đề xuất:* Khi bật `AI_PROVIDER=gemini` trên production, yêu cầu JWT hoặc áp đặt rate limit chặt theo IP/user để chống cạn kiệt quota API. |

---

## 5. Kịch bản Live Security Scenario (Dành cho Demo Bảo vệ)

### 5.1 Kịch bản trình chiếu (không lộ JWT / password)
1. **Unauthenticated & Invalid JWT:** Gọi `GET /api/v1/bookings` không có token và với token giả → cả hai đều trả **`401 UNAUTHORIZED`** kèm `WWW-Authenticate: Bearer`.
2. **Tạo 2 tài khoản độc lập:** Đăng ký & đăng nhập **User A** và **User B** (script tự sinh mật khẩu ngẫu nhiên, không in mật khẩu và redact toàn bộ token thành `<REDACTED>`).
3. **User A tạo booking:** `POST /api/v1/bookings` với `Idempotency-Key` → **`201 Created`**, nhận `booking_id`.
4. **User A đọc booking của mình:** `GET /api/v1/bookings/{booking_id}` → **`200 OK`**.
5. **User B truy cập trái phép (IDOR Read & Write):**
   - `GET /api/v1/bookings/{booking_id}` bằng token User B → **`404 NOT_FOUND`** (chống dò đoán ID).
   - `PATCH /api/v1/bookings/{booking_id}` (`{"status":"cancelled"}`) bằng token User B → **`404 NOT_FOUND`**.
   - `GET /api/v1/bookings` bằng token User B → **`200 OK`**, danh sách rỗng, không lộ booking của User A.
6. **Mass Assignment check:** `POST /api/v1/auth/register` kèm `"role": "admin"` → **`400 INVALID_REQUEST`**.

### 5.2 Lệnh chạy tái hiện
- **Chạy cục bộ không cần Docker (đã verify PASS 10/10):**
  ```powershell
  python -B scripts/demo_w15_security.py --mode in-process
  ```
- **Chạy Live trên stack Docker Compose test riêng (dành cho TV1 khi bảo vệ):**
  ```bash
  # 1. Khởi động stack test riêng trên port 18084 (không đụng volume dev/demo chính)
  python scripts/init_local_env.py --output .env.w15-sec --gateway-port 18084
  docker compose --env-file .env.w15-sec -p hotelgenie-w15-sec up --build -d --wait

  # 2. Chạy kịch bản live security (tự động redact token & password)
  python -B scripts/demo_w15_security.py --mode live --base-url http://127.0.0.1:18084 \
    --json-out docs/week15/evidence/security/security-scenario-live.json

  # 3. (Tùy chọn) Kiểm chứng kiểm soát rate limit tải nhỏ (10 request tuần tự vào /api/v1/auth/token)
  # Kỳ vọng ở baseline 0df40db: cả 10 request đều trả 401 (chưa có 429) -> xác nhận R-01.

  # 4. Dọn dẹp stack test
  docker compose --env-file .env.w15-sec -p hotelgenie-w15-sec down --volumes
  ```
