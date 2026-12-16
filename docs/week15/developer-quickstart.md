# HotelGenie — Hướng dẫn Bắt đầu nhanh cho Developer (Developer Quickstart & Consistency Audit)

**Ngày:** 15/12/2026 · **Nhánh tài liệu:** `docs/w15-lifecycle-product` · **Baseline kỹ thuật:** `integration/w15-product` (`f4c60fa`)  
**Hợp đồng API:** [`openapi-public.yaml`](../contracts/openapi-public.yaml) (17 public operations) · **Ví dụ JSON đã kiểm chứng schema:** [`docs/week15/examples/`](./examples/01-auth-register.request.json)

---

## 1. Cài đặt và Khởi chạy

### 1.1. Yêu cầu môi trường
- **Docker Desktop** (chế độ Linux containers) & **Docker Compose v2+**
- **Python 3.12+** (chạy script khởi tạo `.env`, validator, import GeoData)
- **Git** & công cụ gọi API (`curl.exe` / PowerShell `Invoke-RestMethod` / Postman)

### 1.2. Khởi chạy chế độ 1: Demo Tiêu chuẩn (Offline Seed — Khuyến nghị để tích hợp nhanh)

Chế độ này tự động seed 2 khách sạn mẫu (Hà Nội, Đà Nẵng) cùng 8 phòng từ [`002_demo_seed.sql`](../data-design/002_demo_seed.sql), chạy `AI_PROVIDER=fake` và `PLACES_PROVIDER=seed` nên **không phụ thuộc mạng ngoài hay Gemini API key**.

```powershell
# 1. Sinh file .env cục bộ với mật khẩu/JWT secret ngẫu nhiên (chỉ chạy lần đầu hoặc chọn --output riêng)
python -B scripts/init_local_env.py

# 2. Kiểm tra cấu hình và dựng toàn bộ stack (thêm --profile moderation nếu muốn worker AI duyệt review)
docker compose -p hotelgenie-dev config --quiet
docker compose -p hotelgenie-dev --profile moderation up --build -d --wait --wait-timeout 150

# 3. Kiểm tra trạng thái container & Gateway healthz
docker compose -p hotelgenie-dev ps -a
curl.exe -fsS http://127.0.0.1:8080/healthz
```

Kết quả mong đợi từ `/healthz`:
```json
{"status":"ok","service":"gateway"}
```

### 1.3. Khởi chạy chế độ 2: Demo Đà Nẵng GeoData + Recommendation Engine (Offline)

Nếu bạn muốn tích hợp `POST /api/v1/ai/recommendations` hoặc xem dữ liệu 9 khách sạn / 18 phòng Đà Nẵng kèm OpenStreetMap snapshot ([`AI-RECOMMENDATION-ACCEPTANCE.md`](../../AI-RECOMMENDATION-ACCEPTANCE.md)):

```powershell
$project = 'hotelgenie-geo-recommendation'
$envFile = '.env.geo-recommendation'
$env:GATEWAY_PORT = '18367'
$env:AI_PROVIDER = 'fake'
$env:DEMO_SEED = '0'
if (!(Test-Path $envFile)) { python -B scripts/init_local_env.py --output $envFile --gateway-port 18367 }

$dc = @('--env-file', $envFile, '-p', $project, '-f', 'compose.yaml', '-f', 'compose.geo.yaml', '-f', 'compose.recommendation.yaml')
docker compose @dc up --build -d --wait --wait-timeout 180
python -B scripts/geodata.py import --project $project --env-file $envFile
```
Gateway lúc này lắng nghe tại `http://127.0.0.1:18367`.

### 1.4. Khởi chạy chế độ 3: Demo Booking–Review & Frontend MVP (`frontend/`)

Từ baseline `f4c60fa`, repo đã tích hợp ứng dụng **Frontend MVP** (React 19 + Vite 6 + React Router 7 + Leaflet trong [`frontend/`](../../frontend/README.md)) và kịch bản **Booking–Review** ([`docs/booking-review-demo.md`](../booking-review-demo.md)):

```powershell
# 1. Dựng stack demo Booking–Review (Gateway tại cổng 18285) và seed lượt lưu trú đủ điều kiện đánh giá
$demo = @('--env-file', 'tests/booking-review-demo.env', '-p', 'hotelgenie-phase2-mod-booking-review', '-f', 'compose.yaml', '-f', 'tests/compose.booking-review-demo.yaml', '--profile', 'moderation')
docker compose @demo up --build -d --wait
python -B scripts/seed_booking_review_demo.py

# 2. Chạy Frontend MVP (Node.js 20+), Vite tự proxy /api và /healthz sang Gateway
$env:HOTELGENIE_GATEWAY = 'http://127.0.0.1:18285'
Set-Location frontend
npm.cmd ci
npm.cmd test
npm.cmd run build
npm.cmd run dev -- --port 15285
```
*(Nếu chạy Frontend MVP với Chế độ 1 hoặc Chế độ 2, đặt `$env:HOTELGENIE_GATEWAY` tương ứng là `http://127.0.0.1:8080` hoặc `http://127.0.0.1:18367` và chạy `npm.cmd run dev` tại `http://127.0.0.1:5173`.)*

### 1.5. Xem Swagger UI hoặc chạy Mock Server (Không cần Docker)
```powershell
# Xem tài liệu tương tác Swagger UI
python -m http.server 8000 --directory docs/contracts
# Mở http://localhost:8000/swagger.html

# Hoặc chạy Prism mock server tại http://127.0.0.1:4010
npx @stoplight/prism-cli mock docs/contracts/openapi-public.yaml
```

---

## 2. Đăng ký, Đăng nhập và Sử dụng JWT

Các endpoint riêng tư (`/api/v1/users/me`, `/api/v1/bookings*`, `POST /api/v1/reviews`) yêu cầu header `Authorization: Bearer <access_token>`.

> **Lưu ý từ mã nguồn ([`services/shared/security.py`](../../services/shared/security.py)):**
> - Token ký bằng **HS256** (`iss: "hotelgenie"`, `aud: "hotelgenie-api"`).
> - Thời hạn thực tế là **`expires_in: 900` (15 phút)**. Hiện v1 chưa có Refresh Token; khi hết hạn (`401 UNAUTHORIZED`), client gọi lại `POST /api/v1/auth/token`.

### Bước A: Đăng ký tài khoản (`POST /api/v1/auth/register`)

Request ([`01-auth-register.request.json`](./examples/01-auth-register.request.json)):
```powershell
$base = "http://127.0.0.1:8080/api/v1"
$regBody = '{"email":"an.demo@example.com","password":"MatKhauDemo123","full_name":"Nguyễn Văn An"}'
Invoke-RestMethod -Uri "$base/auth/register" -Method Post -ContentType "application/json; charset=utf-8" -Body $regBody
```

Response `201 Created` ([`01-auth-register.response.json`](./examples/01-auth-register.response.json)):
```json
{
  "id": "30000000-0000-4000-8000-000000000001",
  "email": "an.demo@example.com",
  "full_name": "Nguyễn Văn An",
  "role": "customer"
}
```

### Bước B: Đăng nhập nhận JWT (`POST /api/v1/auth/token`)

Request ([`02-auth-token.request.json`](./examples/02-auth-token.request.json)):
```powershell
$loginBody = '{"email":"an.demo@example.com","password":"MatKhauDemo123"}'
$auth = Invoke-RestMethod -Uri "$base/auth/token" -Method Post -ContentType "application/json; charset=utf-8" -Body $loginBody
$headers = @{ Authorization = "Bearer $($auth.access_token)" }
```

Response `200 OK` (`Cache-Control: no-store`, [`02-auth-token.response.json`](./examples/02-auth-token.response.json)):
```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "token_type": "Bearer",
  "expires_in": 900
}
```

### Bước C: Kiểm tra hồ sơ hiện tại (`GET /api/v1/users/me`)
```powershell
Invoke-RestMethod -Uri "$base/users/me" -Method Get -Headers $headers
```

---

## 3. Workflow Tích hợp Hoàn chỉnh: Tìm kiếm → Đặt phòng → Xem → Hủy

Ví dụ dưới đây dùng bộ seed chuẩn ở Chế độ 1 (`http://127.0.0.1:8080/api/v1`) và các ngày tương lai `2027-01-10` → `2027-01-12` (2 đêm). Mọi payload JSON đều đã được kiểm chứng với OpenAPI 3.0.3 trong [`docs/week15/examples/`](./examples/03-hotels-list.response.json).

### Bước 1: Tìm kiếm khách sạn còn phòng trống (`GET /api/v1/hotels`)
```powershell
$hotels = Invoke-RestMethod -Uri "$base/hotels?city=%C4%90%C3%A0%20N%E1%BA%B5ng&check_in=2027-01-10&check_out=2027-01-12&guests=2&max_price_vnd=1200000"
$hotelId = $hotels.data[0].id   # 10000000-0000-4000-8000-000000000002
```
Response `200 OK` ([`03-hotels-list.response.json`](./examples/03-hotels-list.response.json)):
```json
{
  "data": [
    {
      "id": "10000000-0000-4000-8000-000000000002",
      "name": "HotelGenie Đà Nẵng Demo",
      "city": "Đà Nẵng",
      "address": "Hải Châu, Đà Nẵng, Việt Nam",
      "latitude": 16.0614,
      "longitude": 108.224,
      "description": "Dữ liệu minh họa, không phải khách sạn thật"
    }
  ],
  "pagination": { "page": 1, "per_page": 20, "total": 1, "total_pages": 1 }
}
```

### Bước 2: Xem danh sách phòng khả dụng của khách sạn (`GET /api/v1/hotels/{hotel_id}/rooms`)
```powershell
$rooms = Invoke-RestMethod -Uri "$base/hotels/$hotelId/rooms?check_in=2027-01-10&check_out=2027-01-12&guests=2&max_price_vnd=1200000"
$roomId = $rooms.data[1].id   # 20000000-0000-4000-8000-000000000003 (City View, 1,100,000 VND/đêm)
```
Response `200 OK` ([`04-hotel-rooms.response.json`](./examples/04-hotel-rooms.response.json)):
```json
{
  "data": [
    { "id": "20000000-0000-4000-8000-000000000007", "hotel_id": "10000000-0000-4000-8000-000000000002", "name": "Standard Double", "capacity": 2, "price_per_night_vnd": 800000, "active": true },
    { "id": "20000000-0000-4000-8000-000000000003", "hotel_id": "10000000-0000-4000-8000-000000000002", "name": "City View", "capacity": 2, "price_per_night_vnd": 1100000, "active": true }
  ],
  "pagination": { "page": 1, "per_page": 20, "total": 2, "total_pages": 1 }
}
```

### Bước 3: Đặt phòng có `Idempotency-Key` (`POST /api/v1/bookings`)
> **Quy tắc quan trọng:** Client **bắt buộc** sinh header `Idempotency-Key` (8–128 ký tự) cho mỗi lần đặt phòng mới. Nếu gửi lại đúng key + đúng payload khi bị mất mạng, server trả lại đúng booking cũ kèm header `Idempotent-Replayed: true`. Nếu dùng lại key cũ cho payload khác, server trả `409 IDEMPOTENCY_KEY_REUSED`.

```powershell
$idemKey = "quickstart-" + [guid]::NewGuid().ToString("N")
$bookingHeaders = @{
  Authorization     = "Bearer $($auth.access_token)"
  "Idempotency-Key" = $idemKey
}
$bookingReq = @{
  room_id   = $roomId
  check_in  = "2027-01-10"
  check_out = "2027-01-12"
  guests    = 2
} | ConvertTo-Json

$created = Invoke-RestMethod -Uri "$base/bookings" -Method Post -Headers $bookingHeaders -ContentType "application/json" -Body $bookingReq
$bookingId = $created.id
```

Response `201 Created` (`Location: /api/v1/bookings/{id}`, [`05-booking-create.response.json`](./examples/05-booking-create.response.json)):
```json
{
  "id": "50000000-0000-4000-8000-000000000001",
  "user_id": "30000000-0000-4000-8000-000000000001",
  "room_id": "20000000-0000-4000-8000-000000000003",
  "check_in": "2027-01-10",
  "check_out": "2027-01-12",
  "guests": 2,
  "total_price_vnd": 2200000,
  "status": "confirmed",
  "created_at": "2026-12-15T15:00:00+00:00"
}
```

### Bước 4: Xem danh sách và chi tiết booking (`GET /api/v1/bookings`, `GET /api/v1/bookings/{booking_id}`)
```powershell
# Danh sách booking của tài khoản hiện tại (mới nhất trước)
Invoke-RestMethod -Uri "$base/bookings?page=1&per_page=20" -Method Get -Headers $headers

# Chi tiết một booking (nếu ID thuộc user khác -> trả 404 NOT_FOUND để bảo vệ quyền riêng tư)
Invoke-RestMethod -Uri "$base/bookings/$bookingId" -Method Get -Headers $headers
```

### Bước 5: Hủy booking idempotent (`PATCH /api/v1/bookings/{booking_id}`)
```powershell
$cancelBody = '{"status":"cancelled"}'
Invoke-RestMethod -Uri "$base/bookings/$bookingId" -Method Patch -Headers $headers -ContentType "application/json" -Body $cancelBody
```

Response `200 OK` ([`06-booking-cancel.response.json`](./examples/06-booking-cancel.response.json)):
```json
{
  "id": "50000000-0000-4000-8000-000000000001",
  "user_id": "30000000-0000-4000-8000-000000000001",
  "room_id": "20000000-0000-4000-8000-000000000003",
  "check_in": "2027-01-10",
  "check_out": "2027-01-12",
  "guests": 2,
  "total_price_vnd": 2200000,
  "status": "cancelled",
  "created_at": "2026-12-15T15:00:00+00:00"
}
```
*(Gọi lại `PATCH` lần 2 trên booking đã `cancelled` vẫn trả `200 OK` an toàn. Tuy nhiên, hủy vào hoặc sau ngày `check_in` theo giờ Việt Nam sẽ trả `409 CANCELLATION_CLOSED`.)*

---

## 4. Tích hợp nhanh AI Search, Geo Recommendation, Nearby & Review

1. **Tìm phòng bằng ngôn ngữ tự nhiên (`POST /api/v1/ai/searches`):**
   - Request ([`08-ai-search.request.json`](./examples/08-ai-search.request.json)): `{"prompt":"Phòng ở Đà Nẵng cho 2 người từ 10/01/2027 đến 12/01/2027, dưới 1,2 triệu"}`
   - Response ([`08-ai-search.response.json`](./examples/08-ai-search.response.json)) trả `filters`, `rooms` xác thực từ Hotel/Booking Service và `availability_verified: true`. Nếu thiếu ngày/thành phố/số khách, `needs_clarification: true` và `rooms: []`.
2. **Xếp hạng theo sở thích địa lý (`POST /api/v1/ai/recommendations`):**
   - Chạy trên stack Chế độ 2 (`http://127.0.0.1:18367/api/v1/ai/recommendations`), xem [`09-ai-recommendation.request.json`](./examples/09-ai-recommendation.request.json) và [`09-ai-recommendation.response.json`](./examples/09-ai-recommendation.response.json).
3. **Địa điểm lân cận (`GET /api/v1/hotels/{hotel_id}/nearby-places?category=food&radius_m=1500`):**
   - Trả `source` (`osm` hoặc `seed`) và `is_fallback` (`false` nếu từ OSM/snapshot, `true` nếu fallback về seed).
4. **Đánh giá khách sạn theo lượt lưu trú (`POST /api/v1/reviews`, `GET /api/v1/reviews/me`, `GET /api/v1/hotels/{hotel_id}/reviews`):**
   - **Gửi review (`POST /api/v1/reviews`):** Yêu cầu JWT Bearer và **bắt buộc trường `booking_id`** (booking phải thuộc người gửi, trạng thái `confirmed`, đúng `hotel_id` và `check_out <= today` theo giờ `Asia/Ho_Chi_Minh`; mỗi booking chỉ được đánh giá 1 lần). Trả `201 Created` với schema `OwnedReview` (`moderation_status: "pending"`). Xem [`10-review-create.request.json`](./examples/10-review-create.request.json) và [`10-review-create.response.json`](./examples/10-review-create.response.json).
   Dùng Gateway và tài khoản fixture của chế độ 3. Chạy từ gốc repo sau khi đã seed lượt checkout.

   ```powershell
   $reviewBase = 'http://127.0.0.1:18285/api/v1'
   $reviewLogin = Invoke-RestMethod "$reviewBase/auth/token" -Method Post -ContentType 'application/json' -Body (@{
       email = 'booking-review-demo@example.com'
       password = 'HotelGenieDemo2026!'
   } | ConvertTo-Json)
   $reviewHeaders = @{ Authorization = "Bearer $($reviewLogin.access_token)" }
   $reviewReq = Get-Content docs/week15/examples/10-review-create.request.json -Raw -Encoding UTF8
   Invoke-RestMethod "$reviewBase/reviews" -Method Post -Headers $reviewHeaders -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($reviewReq))
   Invoke-RestMethod "$reviewBase/reviews/me" -Headers $reviewHeaders
   ```

   Lần gửi lại trả HTTP 409 BOOKING_ALREADY_REVIEWED.

   - **Xem lịch sử review cá nhân (`GET /api/v1/reviews/me`):** Yêu cầu JWT Bearer, hỗ trợ `page`/`per_page`, trả tất cả trạng thái (`pending`, `approved`, `flagged`, `rejected`) kèm header `Cache-Control: private, no-store`. Các review cũ trước migration `007` có `booking_id: null`. Xem [`11-reviews-me.response.json`](./examples/11-reviews-me.response.json).
   - **Xem review công khai (`GET /api/v1/hotels/{hotel_id}/reviews`):** Không cần JWT, chỉ trả đánh giá `approved` (không lộ `booking_id`). Khi bật `--profile moderation`, worker AI tự duyệt bất đồng bộ qua Redis Streams.

---

## 5. Lỗi thường gặp & Cách xử lý (Troubleshooting)

Mọi lỗi đều trả `Content-Type: application/problem+json` kèm `request_id` (khớp header `X-Request-ID`). Ví dụ [`07-error-booking-overlap.problem.json`](./examples/07-error-booking-overlap.problem.json):
```json
{
  "type": "about:blank",
  "title": "Conflict",
  "status": 409,
  "code": "BOOKING_OVERLAP",
  "detail": "Room is already booked for these dates",
  "request_id": "8f2a4c10-6b7d-4e9a-9c12-3456789abcde"
}
```

| Tình huống | HTTP & `code` | Nguyên nhân & Cách xử lý |
| --- | --- | --- |
| Chạy `init_local_env.py` báo file đã tồn tại | Lỗi FileExistsError | Script dùng mode tạo mới an toàn để tránh ghi đè secret; dùng `--output .env.new` hoặc giữ `.env` cũ. |
| Token hết hạn hoặc thiếu header `Bearer` | `401 UNAUTHORIZED` | Access token chỉ sống **900 giây**; gọi lại `POST /api/v1/auth/token`. |
| Đặt phòng trùng ngày hoặc trùng key khác body | `409 BOOKING_OVERLAP` / `409 IDEMPOTENCY_KEY_REUSED` | Phòng đã có booking `confirmed` hoặc bạn dùng lại `Idempotency-Key` cũ cho thông số đặt phòng khác. |
| Gửi review thiếu `booking_id` | `400 INVALID_REQUEST` | Từ baseline `f4c60fa`, `POST /api/v1/reviews` bắt buộc có `booking_id` hợp lệ (breaking change so với bản cũ). |
| Gửi review cho booking chưa đủ điều kiện hoặc đã review | `409 BOOKING_NOT_ELIGIBLE` / `409 BOOKING_ALREADY_REVIEWED` | Booking phải thuộc user, `confirmed`, đúng `hotel_id` và đã qua ngày `check_out` (`Asia/Ho_Chi_Minh`); xem [`12-error-booking-not-eligible.problem.json`](./examples/12-error-booking-not-eligible.problem.json). |
| Đưa thêm trường lạ trong JSON body | `400 INVALID_REQUEST` | Hàm `body_fields(...)` kiểm tra chính xác tập khóa được phép (`additionalProperties: false`). |
| Gọi API AI khi Gemini gặp sự cố/quá tải hoặc Booking eligibility lỗi | `429 AI_RATE_LIMITED` / `503 AI_PROVIDER_UNAVAILABLE` / `503 DEPENDENCY_UNAVAILABLE` / `504 AI_PROVIDER_TIMEOUT` | Với AI search/recommendation: chờ theo `Retry-After` hoặc chuyển sang `GET /api/v1/hotels`. Với `POST /reviews` `503`: `booking-service` nội bộ tạm thời không sẵn sàng. |

---

## 6. Kiểm tra tính nhất quán giữa README, OpenAPI và Implementation

Đợt kiểm toán đối chiếu `README.md`, `docs/contracts/openapi-*.yaml`, `docs/04-api-events.md` với mã nguồn thực tế trên baseline `f4c60fa` (`gateway/nginx.conf`, `services/shared/*`, `services/*/app/api/routes.py`, `frontend/src/api.js`, `tests/smoke.py`) ghi nhận **8 điểm đối chiếu** sau:

| STT | Hạng mục đối chiếu | Hiện trạng trước kiểm toán | Thực tế trong Implementation (`f4c60fa`) | Trạng thái xử lý |
| :-: | --- | --- | --- | --- |
| 1 | `README.md` thiếu tính năng, Frontend MVP & tài liệu W14–W15 | Chỉ liệt kê 3 tính năng AI, tiến độ dừng ở tuần 14, chưa có `GET /reviews/me`, `booking_id` và `frontend/`. | Có **4 tính năng AI / 17 public ops**, **3 internal ops**, chế độ `osm_snapshot`, và **Frontend MVP** trong `frontend/`. | **Đã cập nhật trực tiếp trong `README.md` ở PR #27.** |
| 2 | Mô tả OpenAPI public/internal | Bản thiết kế ghi draft. | Public qua Gateway, API nội bộ xác thực JWT riêng. | Đã đồng bộ trong hai file YAML. |
| 3 | TTL JWT | Example cũ ghi 3600 giây. | Code và ví dụ hiện dùng 900 giây. | Đã đồng bộ OpenAPI, Quickstart và JSON. |
| 4 | Cấu trúc ví dụ `Problem` (RFC 9457) | Ví dụ OpenAPI dùng `type: https://hotelgenie.local/...`, có `instance` và `errors[]`. | [`services/shared/http.py`](../../services/shared/http.py) luôn trả `type: "about:blank"` và không gắn `instance`/`errors[]` (vẫn hợp lệ vì các field đó optional trong schema `Problem`). | Quickstart & [`07-error-booking-overlap.problem.json`](./examples/07-error-booking-overlap.problem.json), [`12-error-booking-not-eligible.problem.json`](./examples/12-error-booking-not-eligible.problem.json) phản ánh đúng JSON thực tế. |
| 5 | HTTP status cho bộ lọc ngày/giá trên Hotels vs. Rooms | Cùng logic kiểm tra `filters(...)`. | `GET /api/v1/hotels` truyền `range_status=422` (`422`), còn `GET /api/v1/hotels/{id}/rooms` truyền `range_status=400` (`400`) — khớp OpenAPI nhưng chưa đồng nhất giữa hai endpoint. | Ghi nhận làm điểm cần thống nhất khi nâng cấp UX/v2. |
| 6 | HTTP Response Headers thực tế | OpenAPI chỉ khai báo `Location`, `Idempotent-Replayed`, `Retry-After`. | Code trả thêm `X-Request-ID` (mọi endpoint Flask), `Cache-Control: no-store` (`auth/token`), `Cache-Control: private, no-store` (`reviews/me`), `WWW-Authenticate: Bearer` (`401`), `X-HotelGenie-Places-Origin` (`nearby-places`). | Đã tài liệu hóa trong Quickstart & Lifecycle Plan. |
| 7 | `docs/04-api-events.md` (mục 1, 3, 6, 9) | Mục 6 đã cập nhật `booking_id` và `GET /reviews/me`, nhưng mục 1 & 3 vẫn ghi 15 public ops và mục 9 vẫn ghi *"RS256 vs HS256 chưa phê duyệt"*. | Đã có 17 public operations, 3 internal operations và code dùng thống nhất **HS256** cho cả user và internal token. | Ghi nhận bổ sung khi cập nhật tài liệu kiến trúc tổng thể. |
| 8 | Độ phủ `tests/smoke.py` & Logging Gateway | `smoke.py` đã bổ sung kiểm tra `/api/v1/reviews/me`, `/internal/v1/bookings/{id}/review-eligibility` và `007_review_booking.sql` (16/17 public ops); `nginx.conf` bật `access_log off;`. | Endpoint #17 (`ai/recommendations`) được test riêng qua Gateway ở `tests/test_recommendation_gateway.py`. | Đã ghi nhận trong Service Operation Plan để bật access log khi vận hành. |
