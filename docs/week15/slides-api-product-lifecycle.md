# HotelGenie — 3 Slide Trình bày Tuần 15: API Product, Lifecycle & Developer Experience

**Phạm vi phụ trách:** API Product, API Versioning & Lifecycle, Service Operation và Developer Quickstart  
**Baseline:** `integration/w15-product` (`4d18679`) · **Tài liệu chi tiết:** [`api-product-document.md`](./api-product-document.md), [`api-lifecycle-plan.md`](./api-lifecycle-plan.md), [`developer-quickstart.md`](./developer-quickstart.md)

---

## Slide 1: HotelGenie API as a Product — Consumer, Giá trị & KPI

### Thông điệp chính
> **API không chỉ để 1 màn hình gọi — API `/api/v1` là một sản phẩm có hợp đồng, trải nghiệm tích hợp và thước đo thành công rõ ràng.**

### 1. API Consumer của HotelGenie
- **Hiện tại (Internal & QA):** React Web App (MVP), bộ kiểm thử tự động (Postman/Newman 52 reqs, Pytest, Locust), và Service-to-Service (`/internal/v1/*`, Redis Streams).
- **Mục tiêu tương lai (Đề xuất):** Đối tác OTA / Travel Aggregator / Chatbot du lịch; Hệ thống quản lý khách sạn (Hotelier/PMS — hiện chưa có API admin).

### 2. Giá trị cốt lõi trên 16 Public Operations (5 domains)
- **Đặt phòng an toàn:** `Idempotency-Key` + PostgreSQL advisory lock & GiST chống đặt trùng (`0` overbooking).
- **AI trung thực dữ liệu:** `ai/searches`, `ai/recommendations`, `nearby-places` luôn đối chiếu phòng/giá từ Hotel/Booking Service và Geo Snapshot (`availability_verified`, `snapshot`).
- **Tách luồng ghi & xử lý nặng:** `POST /reviews` trả `201 pending` ngay, AI duyệt bất đồng bộ qua Outbox + Redis Streams.

### 3. KPI đánh giá thành công (Tách bạch Đã đo vs. Đề xuất)

| Nhóm KPI | Chỉ số | Thực tế (`4d18679`) / Mục tiêu đề xuất |
| --- | --- | --- |
| **Đã đo / Có công cụ** | Tuân thủ OpenAPI & Event Schema | **100%** (16 public, 2 internal, 4 events, 52 Postman reqs) |
| **Đã đo / Có công cụ** | Kiểm thử hồi quy & Overbooking | **219/219** offline audit (`4d18679`); **0** overlap |
| **Có công cụ (chờ đo SHA cuối)** | Độ trễ p95 & Tỷ lệ lỗi `5xx` (Locust) | Mục tiêu Core p95 `< 300 ms`, `5xx < 0.5%` *(PR #22 cũ: 50u p95 250–290 ms)* |
| **Đề xuất (Production)** | TTFSB, Uptime, Moderation p95, v1→v2 % | TTFSB `< 15 phút`, Uptime `>= 99.5%`, Moderation `< 5s` |

---

## Slide 2: Developer Experience — Quickstart & Tính nhất quán Hợp đồng

### Thông điệp chính
> **Developer mới chỉ cần Docker + 1 lệnh khởi tạo `.env` là chạy được luồng đặt phòng trọn vẹn qua Gateway và kiểm chứng bằng ví dụ chuẩn schema.**

### 1. Hành trình Tích hợp Hoàn chỉnh (End-to-End trong Quickstart)

```
[1. Khởi chạy] init_local_env.py + docker compose up --wait  ──► GET /healthz (200)
      │
[2. Tìm phòng] GET /api/v1/hotels → GET /api/v1/hotels/{id}/rooms (lọc ngày, khách, giá)
      │
[3. Xác thực]  POST /auth/register → POST /auth/token ──► JWT HS256 (TTL 900s)
      │
[4. Đặt phòng] POST /api/v1/bookings + Bearer + Idempotency-Key ──► 201 + Location
      │          (Gửi lại cùng key/body → Idempotent-Replayed: true | Trùng ngày → 409)
[5. Quản lý]   GET /api/v1/bookings/{id} → PATCH /api/v1/bookings/{id} (status: cancelled)
```

### 2. Công cụ Self-Service & Ví dụ đã kiểm chứng
- **Swagger UI & Prism Mock:** Xem và thử ngay 16 operations không cần DB (`docs/contracts/swagger.html`).
- **Bộ ví dụ chuẩn hóa ([`docs/week15/examples/`](./examples/01-auth-register.request.json)):** 15 file JSON khớp 100% `OAS30Validator` và `FakeGeminiAdapter`.

### 3. Kết quả kiểm toán tính nhất quán (README ↔ OpenAPI ↔ Code)
- **Đã cập nhật ngay vào `README.md`:** Bổ sung endpoint #16 `POST /api/v1/ai/recommendations`, chế độ `osm_snapshot`, tiến độ W14–W15 và link Quickstart/Lifecycle.
- **Ghi nhận minh bạch để đồng bộ contract:** OpenAPI example ghi `expires_in: 3600` (code thực tế `900s`), `Problem` thực tế trả `type: "about:blank"`, `info.description` vẫn ghi "draft", và code trả thêm `X-Request-ID`, `X-HotelGenie-Places-Origin`, `Cache-Control: no-store`.

---

## Slide 3: API Lifecycle (v1 → v2) & Service Operation

### Thông điệp chính
> **Không phá vỡ client v1 đang chạy khi nâng cấp tính năng, và giữ hệ thống an toàn bằng kiểm thử tự động, cô lập lỗi và quy trình rollback theo SHA.**

### 1. Chiến lược Versioning & Kịch bản v1 → v2 (Thiết kế đề xuất)
- **Hiện tại (Đã triển khai):** URI `/api/v1/*` + `/internal/v1/*` (Nginx allowlist), `event_version: 1`, `additionalProperties: false` trên hầu hết schema (nên xóa/đổi cấu trúc hoặc thêm field bắt buộc đều là **Breaking Change**).
- **Kịch bản Breaking Change (`Booking` v1 → v2):**
  - *v1:* `total_price_vnd` phẳng, `check_in`/`check_out` ở root.
  - *v2 (đề xuất):* `pricing: { currency, nightly_rate, nights, total_amount }`, `stay: { check_in, check_out, nights, timezone }`, `cancellation: { cancelled_at, reason }`.
  - *Nếu sửa thẳng trên v1:* Consumer v1 bị `TypeError` (`booking.total_price_vnd` là `undefined`) và gãy strict schema check!
- **Migration an toàn:** Dual-run `/api/v1` + `/api/v2` chung DB (Expand–Contract) + header `Deprecation: true`, `Sunset`, `Link` (RFC 8594/9745) qua 5 giai đoạn trước khi Sunset.

### 2. Vận hành Dịch vụ: Đã triển khai vs. Đề xuất & Xử lý Sự cố

| Hạng mục | Đã triển khai (`4d18679`) | Đề xuất Production |
| --- | --- | --- |
| **Release** | CI 7 jobs (`verify`, 5 `messaging`, `review-moderation`), `validate_contracts.py`, `smoke.py`, QA & Locust | SemVer image tag bất biến, Staging gate tự động, Canary/Rolling update |
| **Logging / Health** | `/healthz`, `/readyz` (nội bộ), JSON log + `X-Request-ID`, `gemini_search_attempt`, `stream_retry_scheduled` | Bật `nginx` JSON access log (`access_log off;` hiện tại), thêm `duration_ms`, Prometheus + Grafana |
| **Incident & Rollback** | Gemini retry/timeout (`AI-RESILIENCE`), Nearby `seed`/`osm_snapshot` fallback, Redis AOF + DLQ; Rollback bằng `pg_dump` + `git checkout <SHA>` + `smoke.py` | Alertmanager ngưỡng 5xx/p95/DLQ, script replay DLQ, xoay vòng JWT với `kid` |
