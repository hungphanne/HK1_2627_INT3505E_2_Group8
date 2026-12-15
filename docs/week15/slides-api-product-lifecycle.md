# HotelGenie — 3 Slide Trình bày Tuần 15: API Product, Lifecycle & Developer Experience

**Phạm vi phụ trách:** API Product, API Versioning & Lifecycle, Service Operation và Developer Quickstart  
**Baseline:** `integration/w15-product` (`f4c60fa`) · **Tài liệu chi tiết:** [`api-product-document.md`](./api-product-document.md), [`api-lifecycle-plan.md`](./api-lifecycle-plan.md), [`developer-quickstart.md`](./developer-quickstart.md)

---

## Slide 1: HotelGenie API as a Product — Consumer, Giá trị & KPI

### Thông điệp chính
> **API `/api/v1` là một sản phẩm phục vụ đa Consumer — có hợp đồng rõ ràng, bảo toàn tính đúng đắn dữ liệu và bộ KPI đánh giá minh bạch.**

### 1. API Consumer của HotelGenie
- **Frontend MVP (`frontend/`, đã hợp nhất ở `f4c60fa`):** React 19 + Vite 6 + React Router 7 + Leaflet; tiêu thụ đủ **17 public operations** qua Vite proxy (`/api`, `/healthz`).
- **QA & Internal Services:** Postman/Newman (52 reqs Core), Pytest, Locust; **3 internal operations** `/internal/v1/*` (`booking-snapshot`, `availability/check`, `review-eligibility`) và Redis Streams.
- **Mục tiêu tương lai (Đề xuất):** Đối tác OTA / Chatbot du lịch; Hệ thống PMS/Hotelier (chưa có API admin).

### 2. Giá trị cốt lõi trên 17 Public Operations (5 domains)
- **Đặt phòng an toàn:** `Idempotency-Key` + PostgreSQL advisory lock & GiST chống overbook (`0` overlap).
- **AI trung thực dữ liệu:** `ai/searches`, `ai/recommendations`, `nearby-places` luôn đối chiếu Catalog & Geo Snapshot.
- **Review xác thực lưu trú:** `POST /reviews` yêu cầu `booking_id` đã check-out; `GET /reviews/me` xem lịch sử cá nhân; AI duyệt bất đồng bộ qua Outbox + Redis Streams.

### 3. KPI đánh giá thành công (Tách bạch Đã đo vs. Đề xuất)

| Nhóm KPI | Chỉ số | Thực tế (`f4c60fa`) / Mục tiêu đề xuất |
| --- | --- | --- |
| **Đã đo / Có công cụ** | Tuân thủ OpenAPI & Event Schema | **100%** (17 public, 3 internal, 4 events, 52 Postman Core reqs) |
| **Đã đo / Có công cụ** | Kiểm thử hồi quy & Frontend unit | **219/219** offline audit (`4d18679`); **0** overbooking; **5/5** Frontend API unit test |
| **Có công cụ (chờ đo SHA cuối)** | Độ trễ p95 & Tỷ lệ lỗi `5xx` (Locust) | Mục tiêu Core p95 `< 300 ms`, `5xx < 0.5%` *(PR #22 cũ: 50u p95 250–290 ms)* |
| **Đề xuất (Production)** | TTFSB, Uptime, Moderation p95, v1→v2 % | TTFSB `< 15 phút`, Uptime `>= 99.5%`, Moderation `< 5s` |

---

## Slide 2: Developer Experience — Quickstart & Tính nhất quán Hợp đồng

### Thông điệp chính
> **Từ checkout sạch, developer khởi chạy được cả Backend + Frontend MVP trong vài phút và tích hợp theo 19 ví dụ JSON chuẩn hóa.**

### 1. Hành trình Tích hợp Hoàn chỉnh (End-to-End trong Quickstart)

```
[1. Khởi chạy] init_local_env.py + docker compose up (+ frontend npm run dev) ──► /healthz 200
      │
[2. Tìm phòng] GET /api/v1/hotels → GET /api/v1/hotels/{id}/rooms (lọc ngày, khách, giá)
      │
[3. Xác thực]  POST /auth/register → POST /auth/token ──► JWT HS256 (TTL 900s)
      │
[4. Đặt phòng] POST /api/v1/bookings + Bearer + Idempotency-Key ──► 201 + Location (409 nếu trùng)
      │
[5. Hủy & ĐG]  GET/PATCH /bookings/{id} → POST /reviews (booking_id) & GET /reviews/me
```

### 2. Công cụ Self-Service & Ví dụ đã kiểm chứng
- **3 Chế độ Demo & Swagger/Prism:** Offline Seed (`:8080`), GeoData Đà Nẵng (`:18367`), Booking–Review + Frontend (`:18285` / `:15285`), cùng Swagger UI (`docs/contracts/swagger.html`).
- **19 Ví dụ JSON chuẩn hóa ([`docs/week15/examples/`](./examples/01-auth-register.request.json)):** Pass 100% `OAS30Validator` trên `f4c60fa` (bao gồm `POST /reviews` có `booking_id`, `GET /reviews/me`, `409 BOOKING_NOT_ELIGIBLE`) và `FakeGeminiAdapter`.

### 3. Kết quả kiểm toán tính nhất quán (README ↔ OpenAPI ↔ Implementation)
- **Đã cập nhật vào `README.md`:** Bổ sung `17 public / 3 internal ops`, `booking_id`, `GET /reviews/me`, hướng dẫn chạy `frontend/`, `docs/booking-review-demo.md`.
- **Ghi nhận minh bạch để đồng bộ contract:** OpenAPI example ghi `expires_in: 3600` (code `900s`), `Problem` thực tế trả `type: "about:blank"`, code trả thêm `X-Request-ID`, `Cache-Control: private, no-store` (`/reviews/me`), `X-HotelGenie-Places-Origin`, và `GET /hotels` (`422`) vs. `/hotels/{id}/rooms` (`400`).

---

## Slide 3: API Lifecycle (v1 → v2) & Service Operation

### Thông điệp chính
> **Phân tích từ breaking change thực tế (`booking_id` trên `POST /reviews`) đến thiết kế migration v1 → v2 an toàn và vận hành bền vững.**

### 1. Breaking Change Thực tế & Lộ trình Migration v1 → v2
- **Case study thực tế (`628c699` / `f4c60fa`):** `POST /api/v1/reviews` thêm `booking_id` bắt buộc (`400 INVALID_REQUEST` nếu thiếu, `409 BOOKING_NOT_ELIGIBLE` nếu chưa check-out) → buộc cập nhật đồng bộ `frontend/src/main.jsx` & test; trong khi `GET /api/v1/reviews/me` (endpoint mới) và `007_review_booking.sql` (`booking_id` nullable) là **backward-compatible**.
- **Bài học Post-GA & Kịch bản `Booking` v1 → v2 (Đề xuất):** Khi đã có đối tác ngoài, breaking change (như đổi `total_price_vnd` → `pricing{}` & `stay{}`) **không được sửa đè v1**; phải Dual-Run `/api/v1` + `/api/v2` chung DB (Expand–Contract) + header `Deprecation: true`, `Sunset`, `Link` (RFC 8594/9745) qua 5 giai đoạn.

### 2. Vận hành Dịch vụ: Đã triển khai vs. Đề xuất & Xử lý Sự cố / Rollback

| Hạng mục | Đã triển khai (`f4c60fa`) | Đề xuất Production / Thao tác khi sự cố |
| --- | --- | --- |
| **Release & CI** | 7 jobs CI, `validate_contracts.py`, `smoke.py` (16/17 public + 3/3 internal + `007`), QA, Locust & `frontend` unit/build | SemVer image tag bất biến, Staging gate + Frontend E2E, Canary/Rolling |
| **Monitoring & Logs** | `/healthz`, `/readyz` nội bộ, JSON log + `X-Request-ID`, AI/Stream logs | Bật Nginx JSON access log (`access_log off;` hiện tại), `duration_ms`, Prometheus/Grafana |
| **Incident & Rollback** | Gemini retry/budget, Nearby fallback, `review-service` → `booking-service` (`503` nếu lỗi), Redis AOF + DLQ | Đổi `AI_PROVIDER=fake` / `osm_snapshot`; Rollback: `pg_dump` → `git checkout <SHA>` → `compose up` (cấm `down -v`) → `smoke.py` |
