# HotelGenie — Tài liệu Sản phẩm API (API Product Document)

**Ngày:** 15/12/2026 · **Nhánh tài liệu:** `docs/w15-lifecycle-product` · **Baseline kỹ thuật:** `integration/w15-product` (`f4c60fa`)  
**Nguồn đối chiếu:** [`docs/00-project-brief.md`](../00-project-brief.md), [`docs/01-Project-Charter-Scope.md`](../01-Project-Charter-Scope.md), [`docs/02-SRS.md`](../02-SRS.md), [`openapi-public.yaml`](../contracts/openapi-public.yaml), [`frontend/README.md`](../../frontend/README.md), [`docs/booking-review-demo.md`](../booking-review-demo.md), [`W15-RELEASE-AUDIT.md`](../../W15-RELEASE-AUDIT.md), [`W15-INTEGRATION-ACCEPTANCE.md`](../../W15-INTEGRATION-ACCEPTANCE.md), [`AI-RECOMMENDATION-ACCEPTANCE.md`](../../AI-RECOMMENDATION-ACCEPTANCE.md).

---

## 1. API as a Product khác gì với việc chỉ xây dựng Backend?

Xây dựng backend thuần túy thường dừng ở việc "endpoint chạy đúng yêu cầu nội bộ của một màn hình". Tiếp cận **API as a Product** xem bộ API công khai (`/api/v1/*`) là một **sản phẩm hoàn chỉnh** có khách hàng (API Consumers), cam kết ổn định, vòng đời nâng cấp và chỉ số đo lường thành công:

| Tiêu chí | Xây dựng Backend thuần túy | API as a Product (HotelGenie `/api/v1`) |
| --- | --- | --- |
| **Đối tượng phục vụ** | Chủ yếu phục vụ 1 UI nội bộ tại thời điểm code | Phục vụ nhiều **API Consumer** (React UI, Postman/QA, đối tác OTA/Affiliate tương lai) |
| **Hợp đồng & Ổn định** | Đổi JSON/URL tùy tiện theo nhu cầu dev backend | **Contract-first** (OpenAPI 3.0.3 + JSON Schema), tách DTO khỏi DB model, lỗi chuẩn RFC 9457 |
| **Trải nghiệm Developer (DX)** | Dev tự đọc code hoặc hỏi miệng mới tích hợp được | Có Swagger UI, Prism mock server, Quickstart, ví dụ đã kiểm chứng & mã lỗi rõ ràng |
| **Vòng đời & Tương thích** | Sửa đè endpoint cũ, dễ làm gãy client đang chạy | Versioning rõ (`/api/v1`), chính sách không phá vỡ hợp đồng cũ & lộ trình deprecation v1 → v2 |
| **Đo lường thành công** | Chỉ quan tâm "API trả 200 là xong" | Có bộ **KPI** (tuân thủ contract, độ trễ p95, tỷ lệ lỗi 5xx, thời gian tích hợp, tỷ lệ đặt phòng an toàn) |
| **Ranh giới dịch vụ** | Có thể lộ chi tiết nội bộ hoặc coupling chéo DB | Gateway allowlist chỉ public 17 route; ẩn `/internal/v1/*` và DB schema riêng từng service |

---

## 2. Tổng quan Sản phẩm API HotelGenie

HotelGenie cung cấp bộ **17 public REST operations** (qua API Gateway `/api/v1/*`) trên 5 nhóm năng lực nghiệp vụ, kết hợp **3 internal operations** (`/internal/v1/*`) và **4 async events** trên Redis Streams:

| Miền sản phẩm | Số endpoint public | Năng lực cốt lõi cung cấp cho Consumer |
| --- | :---: | --- |
| **Auth & Identity** | 3 | Đăng ký tài khoản, cấp JWT Bearer (`HS256`, TTL 900s), truy vấn hồ sơ `/users/me`. |
| **Hotels & Catalog** | 4 | Tìm kiếm khách sạn theo thành phố/ngày/số khách/giá, phân trang chuẩn & sắp xếp ổn định, xem chi tiết phòng. |
| **Bookings (Core Transaction)** | 4 | Tạo booking chống overbook (`Idempotency-Key` + khóa giao dịch PostgreSQL), xem danh sách/chi tiết của mình, hủy booking idempotent. |
| **Reviews & Moderation** | 3 | Gửi đánh giá gắn `booking_id` đã lưu trú (`pending`), xem lịch sử review cá nhân `/reviews/me` (mọi trạng thái), và lấy danh sách đã duyệt (`approved`) theo khách sạn. |
| **AI & Geo Intelligence** | 3 | Tìm phòng bằng tiếng Việt (`ai/searches`), gợi ý địa điểm lân cận có gắn nguồn dữ liệu (`nearby-places`), xếp hạng khách sạn theo sở thích địa lý (`ai/recommendations`). |

**Tuyên ngôn giá trị cốt lõi (Value Proposition):**
> *“AI hỗ trợ hiểu nhu cầu tự nhiên và giải thích gợi ý, nhưng **mọi phòng, giá, tình trạng trống và địa điểm đều được xác thực từ dữ liệu thực** của Hotel/Booking Service và Geo Snapshot; đồng thời **mọi giao dịch đặt phòng đều được bảo vệ chống trùng lặp và quá bán (overbooking)**.”*

---

## 3. Xác định API Consumer của HotelGenie

### 3.1. Nhóm Consumer hiện tại (Đã phục vụ trên `integration/w15-product`)

| Persona Consumer | Vai trò | API đang tiêu thụ | Nhu cầu & Kỳ vọng chính |
| --- | --- | --- | --- |
| **1. Frontend Web App (`frontend/`: React 19 + Vite 6 + React Router 7 + Leaflet)** *(Internal First-Party — Đã tích hợp trên `f4c60fa`)* | Ứng dụng đặt phòng cho khách du lịch: trang chủ AI search/recommendation, bản đồ split view, chi tiết phòng/nearby, tài khoản, lịch sử booking phân nhóm & viết/xem đánh giá | Toàn bộ **17 public endpoints** `/api/v1/*` (qua Vite proxy `/api` & `/healthz`) | Hợp đồng ổn định, JSON nhất quán, lỗi RFC 9457, `needs_clarification`, `Idempotency-Key` ở màn hình xác nhận, `booking_id` và `GET /reviews/me` cho luồng đánh giá sau lưu trú. |
| **2. QA / Automation & Integration Consumers** | Bộ kiểm thử Postman/Newman (52 requests Core), Pytest Gateway, Locust load suite | Các public endpoints qua Gateway `:8080` / `:18285` | Schema chặt (`additionalProperties: false`), status code nhất quán (`201`, `401`, `404`, `409`, `422`), header `X-Request-ID` và `Idempotent-Replayed`. |
| **3. Internal Service Consumers** *(Service-to-Service)* | `booking-service` ↔ `hotel-service`, `review-service` → `booking-service`, `ai-service` → `hotel-service`, `review-service` ↔ `ai-service` | `/internal/v1/rooms/{id}/booking-snapshot`, `/internal/v1/availability/check`, `/internal/v1/bookings/{id}/review-eligibility`, Redis Streams | Tách biệt hoàn toàn JWT người dùng và `INTERNAL_JWT_SECRET`, timeout ngân sách chặt (2s internal, 13s AI), at-least-once + idempotent consumer. |

### 3.2. Nhóm Consumer mục tiêu trong tương lai (Đề xuất mở rộng)

| Persona Consumer | Động lực tích hợp | Giá trị API mang lại | Khoảng trống hiện tại (Chưa triển khai) |
| --- | --- | --- | --- |
| **4. Đối tác OTA / Travel Aggregator / Chatbot du lịch** | Nhúng tính năng tìm kiếm tiếng Việt & xếp hạng khách sạn theo POI của HotelGenie vào kênh bán ngoài | Giảm chi phí xây dựng NLP + Geo ranking; dùng thẳng `ai/searches`, `ai/recommendations`, `bookings`. | Cần thêm cơ chế cấp API Key / OAuth2 client credentials cho đối tác, Rate limiting theo tenant và Webhook khi booking/review đổi trạng thái. |
| **5. Hotelier / PMS (Quản lý khách sạn)** | Đồng bộ danh mục phòng, cập nhật giá và theo dõi đánh giá/công suất | Tự động đẩy phòng lên HotelGenie, nhận phản hồi kiểm duyệt review. | Hiện chưa có API CRUD cho `hotelier`/`admin` (`role` trong `auth-service` hiện chỉ mở cho `"customer"`). |

---

## 4. Phân tích Giá trị và Use Cases chính

| Use Case | Luồng API sử dụng | Vấn đề giải quyết cho Consumer | Điểm khác biệt của HotelGenie |
| --- | --- | --- | --- |
| **UC1: Tìm phòng & Đặt phòng an toàn** | `GET /hotels` → `GET /hotels/{id}/rooms` → `POST /auth/token` → `POST /bookings` → `GET /bookings` → `PATCH /bookings/{id}` | Tránh double-booking khi nhiều người đặt cùng phòng và tránh tạo trùng đơn khi mạng chập chờn retry. | Bắt buộc `Idempotency-Key` (replay trả `201` + `Idempotent-Replayed: true`), khóa advisory lock + GiST exclusion constraint trong PostgreSQL. |
| **UC2: Tìm phòng bằng tiếng Việt tự nhiên** | `POST /api/v1/ai/searches` | Người dùng nhập câu tự do (*“Đà Nẵng 2 người 10/01–12/01 dưới 1,2 triệu”*) thay vì bấm nhiều bộ lọc. | Không bịa phòng/giá; thiếu ngày hoặc thành phố thì trả `needs_clarification: true`, `availability_verified: false`, `rooms: []`. |
| **UC3: Gợi ý khách sạn theo sở thích địa lý & điểm lân cận** | `POST /api/v1/ai/recommendations` + `GET /api/v1/hotels/{id}/nearby-places` | Trả lời bài toán *“Khách sạn nào còn phòng và gần nhiều quán cà phê trong 500 m?”* kèm bằng chứng cụ thể. | Chấm điểm minh bạch (0–100) kèm `evidence` (số lượng POI, POI gần nhất, khoảng cách đường chim bay `m`, `snapshot` attribution) và fallback `seed`/`osm_snapshot`. |
| **UC4: Gửi & kiểm duyệt đánh giá xác thực lưu trú** | `GET /bookings` → `POST /api/v1/reviews` (`booking_id`) → `GET /api/v1/reviews/me` & `GET /api/v1/hotels/{id}/reviews` | Chỉ cho phép khách có booking `confirmed` đã qua ngày `check_out` đánh giá (mỗi booking 1 lần), theo dõi trạng thái duyệt cá nhân mà không chặn luồng ghi. | Kiểm tra điều kiện qua internal API `review-eligibility`, ghi `Outbox` → `Redis Streams` → `AI Worker` bất đồng bộ, tách lịch sử cá nhân (`/reviews/me`) khỏi review công khai đã duyệt. |

---

## 5. Hệ thống KPI đánh giá thành công API

Bảng KPI dưới đây phân biệt rạch ròi giữa **Nhóm A: KPI đã đo được / có công cụ đo trong repo** và **Nhóm B: KPI đề xuất cần telemetry Production**.

### 5.1. Nhóm A — KPI đã đo được / có công cụ đo trên baseline

| Tên KPI | Công thức đo | Nguồn dữ liệu / Công cụ | Chu kỳ & Người phụ trách | Kết quả quan sát được (Ghi rõ phạm vi) | Mục tiêu đề xuất |
| --- | --- | --- | --- | --- | --- |
| **1. Tỷ lệ tuân thủ Hợp đồng API & Event** | `(Số operation & schema pass validate / Tổng số khai báo) × 100%` | `docs/contracts/validate_contracts.py` & `npm --prefix tests/postman run check` | Mỗi PR / CI (TV3 / QA) | **Đã đo trên `f4c60fa`:** `100%` (17/17 public ops, 3/3 internal ops, 4/4 event schemas & 52/52 Postman Core requests khớp spec). | `100%` |
| **2. Tỷ lệ đạt kiểm thử hồi quy tự động** | `(Số ca test đạt / Tổng ca test chạy) × 100%` | GitHub Actions CI + `scripts/run-week15-tests.ps1` + `frontend` unit test | Mỗi PR / Trước release (TV1 / QA) | **Đã đo:** `219/219` offline audit (`4d18679`); `317/317` baseline `c59a772`; `286/286` tích hợp `809131b`; Frontend có `5/5` API client unit test (`frontend/tests/api.test.js`, fetch mock). | `100%` (0 skipped) |
| **3. Tỷ lệ sai lệch đặt trùng phòng (Overbooking Rate)** | `Số cặp booking confirmed giao nhau trên cùng room_id / Tổng booking` | `tests/test_core_api.py` (concurrent booking test) + PostgreSQL GiST | Mỗi release (TV4) | **Đã đo:** `0` vi phạm overbooking trong các test cạnh tranh ([`BOOKING-001-FIX.md`](../../BOOKING-001-FIX.md)). | `0%` |
| **4. Độ trễ p95 & Tỷ lệ lỗi hệ thống dưới tải** | `p95(response_time_ms)` và `(Số request 5xx / Tổng request) × 100%` *(tách riêng `409` nghiệp vụ)* | `tests/performance/run_perf_suite.py` (Locust) | Trước release (TV3 / Member A) | **Có công cụ đo**, chưa có lượt đo mới trên `f4c60fa`. *Tham khảo lịch sử PR #22 (`3aba9e1`, seed 2 KS):* 50 users đạt p95 `250–290 ms`; 100 users đạt p95 `2.300 ms` và 65 lỗi `503`. | Core p95 `< 300 ms` ở tải mục tiêu; lỗi `5xx < 0.5%` |
| **5. Độ sẵn sàng AI Search khi gọi Gemini live** | `Số lần gọi live trả 200 đúng schema / Tổng số lần thử` | Kiểm chứng thủ công live Gemini | Trước demo live (TV5) | **Mẫu quan sát nhỏ (không phải SLA):** `4/5` thành công (1 lần `503`) ở `W15-INTEGRATION-ACCEPTANCE.md` (tăng so với `3/5` trước khi thêm retry ở `AI-RESILIENCE.md`). | `>= 95%` (phụ thuộc SLA nhà cung cấp) |

### 5.2. Nhóm B — KPI đề xuất cho giai đoạn vận hành thực tế (Chưa đo được vì thiếu Telemetry Production)

| Tên KPI | Công thức đo | Nguồn dữ liệu cần bổ sung | Chu kỳ & Người phụ trách | Mục tiêu đề xuất | Lý do chưa đo được hiện nay |
| --- | --- | --- | --- | --- | --- |
| **6. Time to First Successful Booking (TTFSB)** | Thời gian từ lúc developer mới mở Quickstart đến khi gọi thành công `POST /bookings` (`201`) | Onboarding survey / Sandbox log | Hàng quý / Product Owner | `< 15 phút` | Chưa có API Portal và chưa đo thử nghiệm với developer ngoài nhóm. |
| **7. Production API Availability (Uptime)** | `(Tổng phút Gateway trả != 502/503/504 / Tổng phút theo dõi) × 100%` | Nginx access log + Blackbox `/healthz` | Hàng tháng / Ops | `>= 99.5%` (Core API) | Chưa triển khai production; [`gateway/nginx.conf`](../../gateway/nginx.conf) đang tắt `access_log`. |
| **8. Moderation Turnaround Time (p95)** | `p95(review_moderated_at - review_created_at)` | Cột `created_at` & log `stream_event_acknowledged` | Hàng tuần / TV2 & TV5 | `< 5 giây` (AI live), DLQ rate `< 0.1%` | Chưa gắn pipeline thu thập metric từ log JSON lên Grafana/Prometheus. |
| **9. AI Clarification-to-Booking Conversion** | `Số phiên ai/searches hoặc ai/recommendations dẫn tới POST /bookings (201) / Tổng phiên AI` | Correlation ID / Analytics frontend | Hàng tuần / Product Owner | `>= 15%` | Chưa có tracking frontend kết nối với `request_id` của phiên tìm kiếm AI. |
| **10. Tỷ lệ chuyển đổi phiên bản (v1 → v2 Adoption)** | `Traffic /api/v2/* / (Traffic /api/v1/* + /api/v2/*) × 100%` | Nginx access log theo prefix `/api/v1` và `/api/v2` | Hàng tuần khi có v2 / API Lead | `>= 90%` trước khi Sunset v1 | Chưa triển khai `/api/v2` và chưa bật access log. |

---

## 6. Đối chiếu phạm vi MVP thực tế (Đã triển khai vs. Chưa hoàn thiện)

Theo [`W15-RELEASE-AUDIT.md`](../../W15-RELEASE-AUDIT.md) và cập nhật hợp nhất tại `f4c60fa`:
- **Đã triển khai trên `integration/w15-product` (`f4c60fa`):**
  - Toàn bộ 5 microservices backend (**17 public operations** qua Gateway, **3 internal operations**), PostgreSQL schema/migration (`001`–`007`), Redis Streams + Outbox/Consumer/DLQ, 4 tính năng AI (Search, Moderation, Nearby `seed`/`osm_snapshot`/`osm_live`, Recommendation Engine), ràng buộc review gắn `booking_id` + `GET /api/v1/reviews/me`, cùng bộ QA (Pytest + Postman/Newman) và công cụ đo tải Locust.
  - **Frontend MVP (`frontend/`):** Đã gộp mã nguồn React 19 + Vite 6 + React Router 7 + Leaflet (`package-lock.json` đầy đủ, 5/5 unit test API client với fetch mock) và tài liệu demo kết hợp [`docs/booking-review-demo.md`](../booking-review-demo.md).
- **Chưa hoàn thiện / Ngoài phạm vi cam kết:**
  1. **Nghiệm thu trình duyệt Frontend End-to-End:** Theo [`frontend/README.md`](../../frontend/README.md), kiểm thử trình duyệt end-to-end với backend thật là danh sách smoke test thủ công cần xác nhận khi chạy demo; không tự ý gắn nhãn browser E2E PASS khi chưa chạy đủ kịch bản.
  2. **Bằng chứng tải & Newman trên SHA cuối (`f4c60fa`):** Đang chờ chạy và lưu artifact vào `docs/week15/evidence/release/` trên đúng commit phát hành.
  3. **Thanh toán trực tuyến, ảnh khách sạn thật & Quản trị khách sạn:** Ngoài phạm vi MVP theo [`docs/01-Project-Charter-Scope.md`](../01-Project-Charter-Scope.md).

---

## 7. Định hướng phát triển API trong tương lai (Roadmap)

### Giai đoạn 1 — Hoàn thiện vận hành & mở rộng v1.x (Non-Breaking)
1. **Observability & Bảo mật Gateway:** Bật JSON access log trên Nginx, thêm `duration_ms` và Prometheus `/metrics`, bổ sung HTTPS/TLS và Rate Limiting theo IP/Consumer cho `/api/v1/ai/*`.
2. **Quản lý định danh nâng cao:** Bổ sung Refresh Token (giảm ma sát khi access token chỉ sống 15 phút), cơ chế API Key cho đối tác B2B, và hỗ trợ `kid` trong JWT để xoay vòng `JWT_SECRET` không downtime.
3. **Hotelier / Admin API (`/api/v1/partner/*`):** Mở rộng RBAC (`role: hotelier | admin`) để khách sạn tự tạo/cập nhật phòng, giá và xem trạng thái kiểm duyệt review.

### Giai đoạn 2 — Tiến hóa sản phẩm sang `/api/v2` (Breaking & Mở rộng hệ sinh thái)
1. **Booking v2 & Chính sách hủy linh hoạt:** Áp dụng cấu trúc `pricing` đa tiền tệ (tách `nightly_rate`, `nights`, thuế/phí), `stay` kèm timezone, `cancellation` kèm lý do và chính sách hoàn tiền theo từng loại phòng.
2. **Webhooks cho Đối tác:** Phát webhook bất đồng bộ (dựa trên hạ tầng Outbox + Redis Streams sẵn có) cho sự kiện `booking.created`, `booking.cancelled`, `review.moderated` thay vì bắt đối tác polling.
3. **Mở rộng GeoData đa thành phố & SDK:** Nhân rộng mô hình `danang_snapshot.json` sang Hà Nội, TP.HCM; sinh tự động TypeScript/Python SDK từ OpenAPI và cung cấp Developer Portal tự phục vụ.
