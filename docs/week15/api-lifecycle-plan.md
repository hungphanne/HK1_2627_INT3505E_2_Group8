# HotelGenie — Kế hoạch Vòng đời API & Vận hành Dịch vụ (API Lifecycle & Service Operation Plan)

**Ngày:** 15/12/2026 · **Nhánh tài liệu:** `docs/w15-lifecycle-product` · **Baseline kỹ thuật:** `integration/w15-product` (`f4c60fa`)  
**Nguồn đối chiếu:** [`W15-RELEASE-AUDIT.md`](../../W15-RELEASE-AUDIT.md), [`docs/04-api-events.md`](../04-api-events.md), [`openapi-public.yaml`](../contracts/openapi-public.yaml), [`openapi-internal.yaml`](../contracts/openapi-internal.yaml), [`gateway/nginx.conf`](../../gateway/nginx.conf), [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml), [`AI-RESILIENCE.md`](../../AI-RESILIENCE.md), [`BOOKING-001-FIX.md`](../../BOOKING-001-FIX.md), [`docs/booking-review-demo.md`](../booking-review-demo.md).

> **Nguyên tắc minh bạch:** Tài liệu này tách bạch rõ phần **Đã triển khai** trong mã nguồn tại baseline `f4c60fa` với phần **Đề xuất / Kế hoạch tương lai** cho giai đoạn vận hành và phiên bản kế tiếp.

---

## Phần A. API Versioning & Lifecycle

### 1. Chiến lược Versioning hiện tại (Đã triển khai)

HotelGenie đang áp dụng chiến lược **URI Major Versioning** kết hợp **Event Schema Versioning** và **Sequential DB Migration**:

| Tầng | Cơ chế đã triển khai | Vị trí trong mã nguồn | Ghi chú |
| --- | --- | --- | --- |
| Public REST API | Tiền tố `/api/v1/...` (17 operations / 15 paths) | [`openapi-public.yaml`](../contracts/openapi-public.yaml), [`gateway/nginx.conf`](../../gateway/nginx.conf) | Nginx chỉ forward route khớp allowlist regex `/api/v1/...` (đã mở thêm `/api/v1/reviews/me`); mọi route khác trả `404` Problem JSON. |
| Internal REST API | Tiền tố `/internal/v1/...` (3 operations) | [`openapi-internal.yaml`](../contracts/openapi-internal.yaml), `hotel-service`, `booking-service` | Chỉ mở trên Docker network `backend` (`internal: true`), gồm `booking-snapshot`, `availability/check`, và `bookings/{booking_id}/review-eligibility`; Gateway chặn `404` từ ngoài. |
| Async Events (Redis Streams) | Trường `event_version: 1` cố định (`const: 1`) trong envelope | [`docs/contracts/events/*.schema.json`](../contracts/events/booking.created.schema.json), [`services/shared/redis_streams.py`](../../services/shared/redis_streams.py) | Consumer kiểm tra `Draft202012Validator`; sai `event_version` sẽ bị đánh dấu `unsupported_event_version` và chuyển DLQ. |
| OpenAPI Spec Version | `openapi: 3.0.3`, `info.version: 1.0.0` | [`openapi-public.yaml`](../contracts/openapi-public.yaml) | Quản lý qua Git và kiểm tra tĩnh bởi [`validate_contracts.py`](../contracts/validate_contracts.py). |
| Database Schema | SQL migration đánh số tuần tự `001`–`007` | [`infra/db/migrate.py`](../../infra/db/migrate.py), [`docs/data-design/`](../data-design/001_initial.sql), [`007_review_booking.sql`](../data-design/007_review_booking.sql) | Bảng `migration_meta.versions` ghi nhận lịch sử nâng cấp schema lưu trữ (không phải API version). |

**Vì sao chọn URI Versioning (`/api/v1`) thay vì Header/Query Versioning?**
1. **Định tuyến minh bạch ở Gateway:** [`gateway/nginx.conf`](../../gateway/nginx.conf) tách route theo regex path (`^/api/v1/...`) rất rõ ràng, dễ bật song song `/api/v1` và `/api/v2` tới cùng hoặc khác upstream container.
2. **Thân thiện Developer Experience:** Developer nhìn thấy ngay version trên URL, Swagger UI, curl và Postman collection mà không cần cấu hình thêm custom header `Accept` hay `X-API-Version`.
3. **Tách log, metric và cache dễ dàng:** Mỗi request đều có đường dẫn mang version, thuận tiện thống kê lượng consumer còn gọi `v1` trước khi ngừng hỗ trợ (sunset).

---

### 2. Phân biệt Backward-Compatible Changes và Breaking Changes

Trong HotelGenie, hầu hết schema trong [`openapi-public.yaml`](../contracts/openapi-public.yaml) đặt `additionalProperties: false` (ví dụ `Hotel`, `Room`, `Booking`, `NearbyResponse`, `AISearchResponse`, `RecommendationResponse`). Điều này đồng nghĩa các bộ kiểm thử strict schema như Postman/Newman (Ajv) hoặc `OAS30Validator` sẽ báo lỗi ngay nếu response phát sinh trường lạ chưa khai báo trong spec.

| Loại thay đổi | Định nghĩa | Ví dụ cụ thể trên HotelGenie | Tác động tới Consumer v1 |
| --- | --- | --- | --- |
| **Backward-Compatible (Non-breaking)** | Consumer đang tích hợp v1 vẫn chạy đúng mà **không cần sửa code** | • Thêm endpoint mới (như đã thêm `POST /api/v1/ai/recommendations` ở baseline trước và `GET /api/v1/reviews/me` ở commit `628c699`).<br>• Thêm query parameter tùy chọn có giá trị mặc định (ví dụ thêm `?sort=` hoặc `?radius_m=` có default).<br>• Thêm trường request **optional** không bắt buộc.<br>• Sửa bug hiệu năng/concurrency nội bộ (ví dụ thêm advisory lock ở [`BOOKING-001-FIX.md`](../../BOOKING-001-FIX.md) mà giữ nguyên HTTP `201`/`409`).<br>• Thêm migration DB kiểu **Expand-only** (như `007_review_booking.sql` thêm cột `booking_id` nullable). | Không gãy client cũ; Postman/Newman chỉ cần cập nhật khi test endpoint/trường mới. |
| **Breaking Change** | Thay đổi làm client v1 **lỗi runtime, parse sai hoặc đổi ngữ nghĩa nghiệp vụ** nếu không sửa code | • Thêm field **bắt buộc** mới vào request (như commit `628c699` thêm `booking_id` required vào `POST /api/v1/reviews`).<br>• Đổi tên, xóa hoặc di chuyển trường bắt buộc trong response (ví dụ bỏ `total_price_vnd` hoặc lồng vào object `pricing`).<br>• Đổi kiểu dữ liệu của field (ví dụ `total_price_vnd` từ `integer` sang `string` hoặc `float`).<br>• Đổi hoặc bổ sung trạng thái lỗi nghiệp vụ làm lệch luồng xử lý client (ví dụ thêm `409 BOOKING_NOT_ELIGIBLE`, `BOOKING_ALREADY_REVIEWED`).<br>• Thu hẹp enum hoặc đổi URL path/HTTP method (`PATCH /bookings/{id}` → `DELETE /bookings/{id}`). | Client v1 gửi request cũ bị `400`/`422`, parse ra `undefined`/sai kiểu, hoặc lỗi khi xử lý response. **Nếu đã có consumer ngoài độc lập, bắt buộc mở `/api/v2`.** |

---

### 3. Phân tích Breaking Change Thực tế trên HotelGenie: Bắt buộc `booking_id` tại `POST /api/v1/reviews` (`628c699` / `f4c60fa`)

Thay vì chỉ giả định lý thuyết, lịch sử phát triển trên `integration/w15-product` (commit `628c699` gộp vào `f4c60fa`) cung cấp một **ví dụ breaking change thực tế 100%** khi nhóm hoàn thiện quy tắc nghiệp vụ *"chỉ khách đã lưu trú xong mới được đánh giá khách sạn"*.

#### 3.1. Đối chiếu thay đổi trước và sau `628c699`

| Thành phần | Trước (`4d18679`) | Sau (`628c699` → `f4c60fa`) | Phân loại thay đổi |
| --- | --- | --- | --- |
| **Request `POST /api/v1/reviews`** | `{"hotel_id", "rating", "content"}` | `{"booking_id", "hotel_id", "rating", "content"}` (`booking_id` **required**, UUID) | **Breaking Change** (thêm field bắt buộc; `body_fields(...)` trả `400` nếu thiếu) |
| **Response `POST /api/v1/reviews` (`201`)** | Schema `Review` (không có `booking_id`) | Schema `OwnedReview` (bắt buộc thêm `booking_id`) | **Breaking** với validator strict schema (`additionalProperties: false`) |
| **Lỗi nghiệp vụ mới trên `POST /reviews`** | `400`, `401`, `404`, `422`, `500` | Thêm `409 BOOKING_NOT_ELIGIBLE`, `409 BOOKING_ALREADY_REVIEWED`, `503 DEPENDENCY_UNAVAILABLE` | **Breaking / Thay đổi hành vi** (user chưa có booking hợp lệ từng gửi được nay bị chặn `409`) |
| **Endpoint `GET /api/v1/reviews/me`** | Chưa tồn tại | Mới thêm: trả tất cả review của user (mọi trạng thái kiểm duyệt) | **Backward-Compatible** (endpoint cộng thêm, không chạm consumer cũ) |
| **Migration `007_review_booking.sql`** | Chưa có cột `booking_id` | Thêm `booking_id uuid` **nullable** + `UNIQUE (booking_id)` | **Backward-Compatible (Expand-only)** — các review cũ giữ nguyên `booking_id: null` |

#### 3.2. Tác động thực tế lên Consumer & Lý do phải sửa đồng bộ
1. **Payload cũ bị từ chối ngay tại tầng validation:** Mọi client cũ gửi `{"hotel_id", "rating", "content"}` tới `POST /api/v1/reviews` lập tức nhận HTTP **`400 INVALID_REQUEST`** vì hàm `body_fields("booking_id", "hotel_id", "rating", "content")` trong [`services/review-service/app/api/routes.py`](../../services/review-service/app/api/routes.py) kiểm tra tập khóa chính xác.
2. **Buộc các consumer hiện hữu phải nâng cấp đồng bộ (Lockstep Update):** Khi thay đổi trực tiếp trên `/api/v1/reviews`, cùng một đợt tích hợp phải cập nhật cả [`frontend/src/main.jsx`](../../frontend/src/main.jsx) (thêm luồng chọn booking đã trả phòng để lấy `booking_id`) lẫn các bài test [`tests/test_review_api.py`](../../tests/test_review_api.py) và [`tests/test_review_moderation_integration.py`](../../tests/test_review_moderation_integration.py).
3. **Bài học quản trị vòng đời API (Pre-GA vs. Post-GA):**
   - *Trước khi phát hành công khai (Pre-GA / nội bộ nhóm như tuần 15):* Cho phép cập nhật in-place trên `/api/v1/reviews` vì 100% consumer là nội bộ (`frontend/` + bộ test trong cùng monorepo) được sửa đồng bộ trong cùng milestone, kết hợp migration DB **Expand-only** (`booking_id` nullable cho dữ liệu lịch sử).
   - *Sau khi đã có đối tác ngoài tích hợp (Post-GA):* Một thay đổi thêm trường bắt buộc như `booking_id` **không được phép sửa đè lên `/api/v1/reviews`** vì sẽ làm gãy toàn bộ ứng dụng đối tác đang chạy. Khi đó bắt buộc giữ `/api/v1/reviews` hoạt động (hoặc chuyển sang quy trình Deprecation/Sunset) và phát hành **`/api/v2/reviews`** theo đúng lộ trình ở Mục 4–6 bên dưới.

---

### 4. Kịch bản đề xuất mở rộng API từ v1 sang v2 (Thiết kế `Booking` v2 — Chưa triển khai)

> **Lưu ý phạm vi:** Theo yêu cầu Week 15, nhóm **không triển khai mã nguồn API v2**. Mục dưới đây là kịch bản thiết kế đầy đủ để minh họa bài học B9 (API Versioning & Compatibility) trên bài toán thực tế của HotelGenie.

**Bối cảnh nghiệp vụ:** Khi HotelGenie mở rộng từ sản phẩm demo nội địa (chỉ hỗ trợ `VND`, một chính sách hủy cứng `check_in <= today`) sang phục vụ đối tác OTA đa tiền tệ và có chi tiết bảng giá/lý do hủy phòng, resource `Booking` hiện tại ở v1 gặp hạn chế:
- Giá chỉ là một số nguyên phẳng `total_price_vnd` (khó hỗ trợ ngoại tệ hoặc tách thuế/phí/số đêm).
- `check_in`, `check_out` nằm phẳng ở root, thiếu thông tin `nights` hoặc `timezone` khách sạn (`Asia/Ho_Chi_Minh`).
- Khi hủy booking qua `PATCH /api/v1/bookings/{booking_id}`, response v1 không trả `cancelled_at` hay `cancellation_reason`, và request `BookingPatch` không cho truyền lý do hủy.

#### So sánh hợp đồng `Booking` v1 (Hiện tại) vs. v2 (Đề xuất)

| Tiêu chí | `/api/v1/bookings` (Đã triển khai) | `/api/v2/bookings` (Đề xuất) | Tính chất thay đổi |
| --- | --- | --- | --- |
| Trường giá | `total_price_vnd: 2200000` (int) | `pricing: { currency: "VND", nightly_rate: 1100000, nights: 2, total_amount: 2200000 }` | **Breaking** (xóa/đổi cấu trúc `total_price_vnd`) |
| Trường ngày lưu trú | `check_in: "2027-01-10"`, `check_out: "2027-01-12"` | `stay: { check_in: "2027-01-10", check_out: "2027-01-12", nights: 2, timezone: "Asia/Ho_Chi_Minh" }` | **Breaking** (di chuyển vị trí `check_in`/`check_out`) |
| Yêu cầu hủy phòng (`PATCH`) | `{"status": "cancelled"}` | `{"status": "cancelled", "reason": "GUEST_CHANGE_OF_PLANS"}` (`reason` optional/enum mới) | **Non-breaking** nếu `reason` optional; **Breaking** nếu response bỏ field cũ hoặc đổi `status` enum |
| Thông tin hủy trong response | Không có `cancelled_at` | Có `cancellation: { cancelled_at, reason }` (nullable) | Cần v2 vì schema v1 đặt `additionalProperties: false` |

---

### 5. Minh họa ảnh hưởng của thay đổi API đối với ứng dụng Consumer v1

Giả sử một ứng dụng Frontend hoặc đối tác OTA đang chạy ổn định trên hợp đồng `v1` với đoạn code hiển thị hóa đơn đặt phòng:

```javascript
// Consumer v1 đang hoạt động với POST /api/v1/bookings
async function renderBookingReceipt(booking) {
  const formattedTotal = booking.total_price_vnd.toLocaleString("vi-VN") + " đ";
  const period = `${booking.check_in} → ${booking.check_out}`;
  return { period, formattedTotal, status: booking.status };
}
```

#### Điều gì xảy ra nếu sửa trực tiếp v1 thay vì tách v2?

```json
// Payload trả về theo cấu trúc mới (v2)
{
  "id": "50000000-0000-4000-8000-000000000001",
  "user_id": "30000000-0000-4000-8000-000000000001",
  "room_id": "20000000-0000-4000-8000-000000000003",
  "stay": {
    "check_in": "2027-01-10",
    "check_out": "2027-01-12",
    "nights": 2,
    "timezone": "Asia/Ho_Chi_Minh"
  },
  "guests": 2,
  "pricing": {
    "currency": "VND",
    "nightly_rate": 1100000,
    "nights": 2,
    "total_amount": 2200000
  },
  "status": "confirmed",
  "cancellation": null,
  "created_at": "2026-12-15T15:00:00+00:00"
}
```

**Hậu quả cụ thể lên Consumer v1 nếu phá vỡ hợp đồng tại `/api/v1/bookings`:**
1. **Crash giao diện / Runtime TypeError:** `booking.total_price_vnd` trở thành `undefined`; lệnh `booking.total_price_vnd.toLocaleString(...)` ném `TypeError: Cannot read properties of undefined (reading 'toLocaleString')` → trang xác nhận đặt phòng trắng màn hình.
2. **Hiển thị sai dữ liệu:** `period` hiển thị `"undefined → undefined"`.
3. **Gãy bộ kiểm thử tự động / đối tác:** Newman collection (`tests/postman/hotelgenie-core.postman_collection.json`) kiểm tra `additionalProperties: false` và các trường bắt buộc `total_price_vnd`, `check_in`, `check_out` sẽ fail hàng loạt.
4. **Rủi ro tài chính/vận hành:** Khách hàng đã tạo booking thành công ở DB (`201 Created`) nhưng app báo lỗi nên bấm đặt lại với `Idempotency-Key` mới (hoặc gọi hỗ trợ vì không thấy mã đặt phòng).

**Kết luận minh họa:** Việc giữ nguyên `/api/v1/bookings` và phát hành song song `/api/v2/bookings` bảo vệ toàn bộ consumer v1 đang chạy, đồng thời cho phép consumer mới nhận cấu trúc v2.

---

### 6. Đề xuất Migration, Deprecation và Thông báo API Consumer (Đề xuất)

#### 6.1. Kiến trúc Dual-Run (Chạy song song v1 & v2 an toàn)

```
Client v1 ──► /api/v1/bookings ──┐
                                 ├─► Gateway (nginx.conf) ─► Booking Service ─► PostgreSQL (schema booking)
Client v2 ──► /api/v2/bookings ──┘                              ├─ Serializer v1 (booking_json_v1)
                                                                └─ Serializer v2 (booking_json_v2)
```

1. **Tầng Database (Expand–Contract):** Không xóa/đổi tên cột cũ (`total_price_vnd`, `check_in`, `check_out`) trong khi v1 còn chạy. Nếu cần cột mới (ví dụ `currency`, `cancellation_reason`), dùng migration **chỉ thêm cột nullable hoặc có DEFAULT** (`ALTER TABLE booking.bookings ADD COLUMN ...`), tương tự cách các migration `003`–`006` hiện tại đang làm.
2. **Tầng Service (Adapter / Serializer):** `booking-service` giữ chung domain logic & exclusion constraint `no_overlapping_confirmed_booking` (tránh overbook xuyên phiên bản — một phòng không thể bị đặt trùng giữa client v1 và client v2!). Chỉ tách hàm serialize DTO đầu ra và parser đầu vào theo route `/api/v1/bookings` vs. `/api/v2/bookings`.
3. **Tầng Gateway (`gateway/nginx.conf`):** Bổ sung rule `location ~ ^/api/v2/bookings(/[^/]+)?$` trỏ cùng `http://booking_api`, và gắn header cảnh báo trên riêng nhánh `v1` khi bước vào giai đoạn Deprecation.

#### 6.2. Chuẩn HTTP Header cảnh báo Deprecation & Sunset (Theo RFC 8594 / RFC 9745)

Khi `/api/v1/bookings` chuyển sang trạng thái `deprecated`, Gateway hoặc `booking-service` bổ sung các header chuẩn vào mọi phản hồi của v1 (không làm thay đổi JSON body của v1):

```http
HTTP/1.1 200 OK
Content-Type: application/json
Deprecation: @1806537599
Sunset: Wed, 30 Jun 2027 23:59:59 GMT
Link: <https://docs.hotelgenie.local/migrations/v1-to-v2>; rel="deprecation"; type="text/html"
```

Mốc Sunset theo HTTP-date và đứng sau mốc Deprecation (Structured Field Date).

#### 6.3. Lộ trình chuyển đổi 5 giai đoạn & Kênh thông báo Consumer

| Giai đoạn | Mốc thời gian đề xuất | Hành động kỹ thuật | Thông báo tới API Consumer |
| --- | --- | --- | --- |
| **1. Announce & Preview** | T0 (Phát hành v2 Beta) | Công bố `openapi-public-v2.yaml`, Prism mock v2 và Migration Guide (bảng mapping từng field v1 ↔ v2). | Email/Slack tới danh sách consumer đăng ký; Changelog trong repo & Swagger UI banner. |
| **2. Coexist (Dual-Run)** | T0 → T0 + 3 tháng | v1 và v2 chạy song song trên cùng DB; kiểm thử hồi quy chạy cả v1 (tương thích ngược) lẫn v2. | Tài liệu hóa trên README và Developer Portal; khuyến khích tích hợp mới dùng v2. |
| **3. Deprecate** | T0 + 3 tháng → T0 + 6 tháng | Đánh dấu `deprecated: true` trong OpenAPI v1; bật header `Deprecation`, `Sunset`, `Link`; đo tỷ lệ request v1 còn lại qua access log. | Thông báo định kỳ (T-90, T-30, T-7 ngày) kèm danh sách client ID vẫn gọi v1 nhiều nhất. |
| **4. Brownout (Thử tắt ngắn hạn)** | 2 tuần cuối trước Sunset | Tạm trả `410 Gone` hoặc `503` trong khung giờ thông báo trước (15–30 phút ngoài giờ cao điểm) để ép phát hiện client bỏ sót. | Cảnh báo trước 7 ngày cho tất cả consumer còn traffic v1. |
| **5. Sunset** | T0 + 6 tháng | Gỡ route v1 khỏi `gateway/nginx.conf` (hoặc trả `410 Gone` kèm link v2); thực hiện bước *Contract* dọn cột DB dư nếu không còn dùng. | Thông báo đóng hoàn toàn v1. |

> **Ghi nhận hiện trạng B9 (theo [`W15-RELEASE-AUDIT.md`](../../W15-RELEASE-AUDIT.md)):** Dự án đã có `/api/v1`, `/internal/v1`, `event_version: 1` và các migration DB `001`–`007`. Trong lịch sử đã có một thay đổi breaking thực tế ở pre-GA (`POST /api/v1/reviews` thêm `booking_id` bắt buộc ở `628c699`), nhưng **chưa có endpoint `/api/v2` được triển khai trong code**. Kịch bản ở mục 4–6 hoàn chỉnh phần thiết kế để sẵn sàng cho bước nâng cấp sau MVP.

---

## Phần B. Service Operation (Vận hành Dịch vụ)

### 1. Tổng quan: Đã triển khai vs. Đề xuất vận hành thực tế

| Khía cạnh vận hành | Đã triển khai tại `f4c60fa` | Đề xuất bổ sung cho môi trường Production |
| --- | --- | --- |
| **Release & CI/CD** | • GitHub Actions [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) với 7 job (`verify`, 5 suite `messaging`, `review-moderation`).<br>• Script kiểm tra contract (`validate_contracts.py`), Postman check (`npm run check`), PowerShell QA runner (`scripts/run-week15-tests.ps1`), unit/build check Frontend (`frontend/` `npm test`, `npm run build`), Docker Compose healthcheck & migration tự động (`infra/db/migrate.py`). | • Gắn Git tag SemVer (`v1.0.0`) và build image bất biến đẩy lên Container Registry (GHCR/Docker Hub) theo commit SHA.<br>• Staging gate chạy đủ Newman + Locust + Frontend E2E tự động trước khi promote.<br>• Chiến lược triển khai không gián đoạn (Blue–Green hoặc Rolling update nhiều replica). |
| **Health & Readiness** | • `/healthz` trên Gateway và 5 backend services.<br>• `/readyz` trên 5 backend services kiểm tra `PostgreSQL` + `Redis` (`503 NOT_READY` nếu lỗi), chỉ mở nội bộ cho Docker healthcheck (Gateway chặn `404` từ ngoài). | • Tách riêng liveness/readiness alert qua orchestrator (Kubernetes hoặc Docker Swarm/ECS). |
| **Logging & Tracing** | • JSON log chuẩn hóa trong [`services/shared/http.py`](../../services/shared/http.py): `request_completed`, `request_failed`, trả header `X-Request-ID` (UUID).<br>• Log chi tiết AI (`gemini_search_attempt`, `recommendation intent_ms`), Outbox (`outbox_published`, `outbox_publish_failed`), Stream (`stream_retry_scheduled`, `stream_event_acknowledged`, `processing_ms`).<br>• Đã ẩn secrets & raw review content khỏi log. | • Bật access log JSON trên [`gateway/nginx.conf`](../../gateway/nginx.conf) (hiện đang đặt `access_log off;`) để ghi `$request_time`, `$upstream_response_time`, `$status`.<br>• Bổ sung `duration_ms` vào `request_completed` của Flask và truyền `X-Request-ID` xuyên suốt từ Gateway → service → internal HTTP call.<br>• Tập trung log về Loki/ELK và dashboard Grafana. |
| **Metrics & Alerting** | • Chưa có Prometheus exporter / dashboard tự động; đo tải thủ công bằng Locust (`tests/performance/`). | • Thêm `/metrics` nội bộ (Prometheus) theo chuẩn RED (Rate, Errors, Duration) + Outbox lag + DLQ depth + Alertmanager. |
| **Resilience & Incident** | • Retry có jitter + timeout budget cho Gemini ([`AI-RESILIENCE.md`](../../AI-RESILIENCE.md)).<br>• Fallback Nearby sang `seed` / `osm_snapshot`.<br>• Booking advisory lock + GiST exclusion + Idempotency-Key ([`BOOKING-001-FIX.md`](../../BOOKING-001-FIX.md)).<br>• Redis AOF (`--appendonly yes --appendfsync always`), Outbox backoff `1s→15s`, `ReliableStreamConsumer` reclaim `30s`, retry `30/60/120/240s` (tối đa 5 lần), DLQ `hotelgenie:events:dlq:<group>`. | • Rate limiting theo IP/Consumer tại Gateway Nginx (`limit_req_zone`).<br>• Circuit breaker cho Gemini/OSM live.<br>• Runbook & công cụ CLI replay/inspect DLQ cho vận hành viên. |
| **Backup, Rollback & Security** | • Snapshot file chỉ đọc (`danang_snapshot.json`), DB migration ghi ledger `migration_meta.versions`.<br>• JWT HS256 tách `JWT_SECRET` (public) và `INTERNAL_JWT_SECRET` (internal). | • Backup tự động `pg_dump` hàng ngày + test restore định kỳ.<br>• TLS/HTTPS (Let's Encrypt/ACM) trước Gateway.<br>• Secret manager (Vault/AWS Secrets Manager) & quy trình xoay vòng key không downtime. |

---

### 2. Quy trình Release (Từ code đến triển khai)

#### 2.1. Quy trình đã triển khai (CI & Local/Demo Release)
1. **Kiểm tra trước khi mở PR (Local Preflight):**
   - Chạy `validate_contracts.py` (xác nhận OpenAPI + Event schema + ví dụ).
   - Chạy `npm --prefix tests/postman run check` (xác nhận collection khớp OpenAPI).
   - Chạy unit/offline test AI (`test_ai_search.py`, `test_ai_nearby.py`, `test_ai_moderation.py`, `test_ai_recommendations.py`, `test_review_service.py`).
2. **CI Gate trên Pull Request vào `project` (`.github/workflows/ci.yml`):**
   - Job `verify`: chạy offline tests + `validate_contracts.py` + dựng Docker Compose + chạy `tests/smoke.py` + chạy lại `migrate` (kiểm chứng tính lũy đẳng migration) + chạy HTTP integration tests (`test_core_api.py`, `test_review_api.py`, `test_search_nearby_api.py`).
   - 5 jobs `messaging`: kiểm thử Redis Streams `foundation`, `relay`, `consumer`, `reliability` (reclaim/DLQ/crash recovery), `relay-persistence` (Redis AOF restart).
   - Job `review-moderation`: chạy profile `--profile moderation` kiểm chứng luồng `review.submitted` → `ai-worker` → `review.moderated`.
3. **Nghiệm thu tích hợp trước khi chốt bản phát hành:**
   - Dựng stack cô lập (project/env/cổng riêng), chạy `tests/smoke.py`, Newman qua Gateway (`npm --prefix tests/postman test`), và kiểm thử hiệu năng Locust (`tests/performance/run_perf_suite.py`) trên đúng commit SHA phát hành.

#### 2.2. Quy trình Release đề xuất cho môi trường Production
1. **Freeze SHA & Build Artifact:** Merge PR → gắn tag `vX.Y.Z` → CI build Docker images cho 5 services + `migrate`, gắn tag theo commit SHA (không dùng `:latest` trên production).
2. **Database Migration trước (Backward-compatible):** Chạy backup snapshot PostgreSQL → chạy container `migrate` với nguyên tắc Expand-only (chỉ thêm bảng/cột tương thích với code cũ đang chạy).
3. **Deploy Staging & Smoke Gate:** Deploy lên Staging → tự động chạy `tests/smoke.py` + Newman + Locust smoke tier.
4. **Deploy Production (Canary / Rolling):** Cập nhật từng service không phụ thuộc breaking → xác nhận `/readyz` và log `request_completed` không tăng tỷ lệ `5xx` → mới chuyển `gateway`.
5. **Post-Release Verification (15 phút đầu):** Theo dõi tỷ lệ HTTP `5xx`, độ trễ p95, hàng đợi outbox chưa publish (`published_at IS NULL`) và độ dài stream DLQ.

---

### 3. Monitoring và Logging

#### 3.1. Cơ chế Logging & Healthcheck hiện có (Đã triển khai)
- **Structured JSON Logs (`services/shared/http.py`):** Mọi request công khai (trừ `/healthz`, `/readyz`) sinh một `request_id` (UUIDv4) cục bộ, gắn vào header phản hồi `X-Request-ID`, đồng thời log JSON:
  ```json
  {"event": "request_completed", "service": "booking-service", "operation": "api.createBooking", "status": 201, "request_id": "..."}
  ```
  Nếu phát sinh lỗi không lường trước, log `request_failed` kèm `kind` (tên class Exception) và trả `500 INTERNAL_ERROR` (không lộ stack trace ra client).
- **Bảo mật Log (Đã kiểm chứng):** Không ghi `GEMINI_API_KEY`, `JWT_SECRET`, mật khẩu, hoặc raw `content` của review vào log.
- **Giám sát luồng AI (`AI-RESILIENCE.md`):** Event log `gemini_search_attempt` ghi rõ `provider`, `model`, `attempt`, `upstream_status`, `error_kind`, `latency_ms`, `outcome` (`retry`/`success`/`failure`).
- **Giám sát luồng Async (`outbox_relay.py`, `stream_reliability.py`):**
  - Outbox ghi `outbox_published`, `outbox_publish_failed`, `outbox_invalid_event`, `outbox_relay_backoff`.
  - Consumer ghi `stream_retry_scheduled`, `stream_event_acknowledged` kèm `processing_ms`, `attempt`, `reason_code`, `dlq_entry_id`.
  - Bảng SQL `booking.stream_retries` / `review.stream_retries` / `ai.stream_retries` (migration `005`, `006`) lưu trạng thái từng event (`running`, `retry`, `ack`, `dead`, `orphaned`).

#### 3.2. Nâng cấp Monitoring & Alerting đề xuất
1. **Bật Nginx Access Log JSON:** Thay `access_log off;` trong [`gateway/nginx.conf`](../../gateway/nginx.conf) bằng log JSON ghi `$status`, `$request_time`, `$upstream_response_time`, `$uri`, `$http_x_request_id` để đo p95/p99 thực tế tại Gateway.
2. **Đo thời gian xử lý tại Flask (`duration_ms`):** Ghi thêm `duration_ms` trong hook `after_request` của `services/shared/http.py`.
3. **Ngưỡng cảnh báo (Alerting) đề xuất:**

| Chỉ số cần theo dõi | Nguồn dữ liệu | Ngưỡng cảnh báo (Warning / Critical) |
| --- | --- | --- |
| Tỷ lệ lỗi HTTP `5xx` tại Gateway | Nginx access log / Prometheus | Warning > 1% trong 5 phút · Critical > 5% trong 2 phút |
| Độ trễ p95 Core API (`/hotels`, `/bookings`) | Nginx `$upstream_response_time` | Warning > 400 ms · Critical > 1.000 ms |
| Độ trễ p95 AI Search / Recommendation | `ai-service` log / Prometheus | Warning > 6.000 ms · Critical > 10.000 ms |
| Outbox tồn đọng (`published_at IS NULL`) | Query `outbox_events` | Warning > 50 bản ghi quá 30s · Critical > 200 bản ghi |
| Độ dài DLQ (`XLEN hotelgenie:events:dlq:*`) | Redis CLI / Exporter | Warning >= 1 message mới (cần kiểm tra nguyên nhân) |
| Trạng thái `/readyz` | Docker healthcheck / Blackbox probe | Critical ngay khi bất kỳ service nào trả `503` quá 3 lần liên tiếp (15s) |

---

### 4. Xử lý sự cố (Incident Playbooks), Rollback và Bảo trì sau triển khai

#### 4.1. Playbook xử lý 4 nhóm sự cố điển hình

| Kịch bản sự cố | Triệu chứng nhận biết | Cơ chế tự phục hồi đã có trong code | Thao tác xử lý của người vận hành |
| --- | --- | --- | --- |
| **1. Gemini API lỗi 503 / Timeout / Hết quota** | Log `gemini_search_attempt` báo `503`/`429`/timeout; endpoint AI trả `503 AI_PROVIDER_UNAVAILABLE`, `504 AI_PROVIDER_TIMEOUT` hoặc `429 Retry-After: 5`. | Tối đa 3 lần thử lại cho 500/502/503, backoff 0.5s & 1s + jitter 0–0.25s, attempt timeout 5.5s, retry budget 9s, tổng deadline route 13s ([`AI-RESILIENCE.md`](../../AI-RESILIENCE.md)). | 1. Kiểm tra log `ai-service` xem lỗi từ Gemini quota hay mạng.<br>2. Xác nhận các endpoint Core (`GET /api/v1/hotels`, `POST /api/v1/bookings`) vẫn hoạt động bình thường (không bị kéo sập theo AI).<br>3. Nếu cần demo/cứu hộ khẩn: chuyển `AI_PROVIDER=fake` hoặc xoay `GEMINI_API_KEY` mới và restart riêng `ai-service` + `ai-worker`. |
| **2. Places OSM Overpass lỗi / chậm** | `GET /hotels/{id}/nearby-places` chậm hoặc log `places_provider_unavailable`. | Tự động fallback sang `SeedPlacesProvider` và gắn nhãn `source: "seed", is_fallback: true` (hoặc dùng `PLACES_PROVIDER=osm_snapshot`). | Chuyển cấu hình demo/vận hành sang `compose.geo.yaml` (`PLACES_PROVIDER=osm_snapshot`) để đảm bảo ổn định không phụ thuộc mạng ngoài. |
| **3. Booking / Hotel / Review eligibility mất kết nối hoặc tranh chấp** | Gateway trả `503 SERVICE_UNAVAILABLE`; Booking hoặc Review trả `503 DEPENDENCY_UNAVAILABLE` khi gọi `/internal/v1/...` (`booking-snapshot`, `availability/check`, `review-eligibility`); trùng ngày trả `409 BOOKING_OVERLAP`, chưa đủ điều kiện review trả `409 BOOKING_NOT_ELIGIBLE`. | Advisory lock theo `(user_id, route, key)` và theo `room_id`, kết hợp GiST exclusion constraint chống overbook tuyệt đối. `review-service` gọi `/internal/v1/bookings/{id}/review-eligibility` bằng `INTERNAL_JWT_SECRET` (lưu ý: theo `compose.yaml` mới ở `f4c60fa`, `review-service` đã được cấp `INTERNAL_JWT_SECRET`). | 1. Kiểm tra `docker compose ps` và `/readyz` nội bộ của `hotel-service`, `booking-service`, `review-service`, `postgres`.<br>2. Tra cứu theo `X-Request-ID` trong log container.<br>3. Phân biệt rõ `409` nghiệp vụ hợp lệ (`BOOKING_OVERLAP`, `BOOKING_NOT_ELIGIBLE`, `BOOKING_ALREADY_REVIEWED`) với `5xx` (lỗi kết nối DB/internal). |
| **4. Redis / Worker sự cố hoặc tồn đọng DLQ** | Review mãi ở trạng thái `pending`; log `outbox_relay_backoff` hoặc `stream_retry_scheduled`. | Redis bật AOF (`--appendonly yes --appendfsync always`); Outbox giữ event trong PostgreSQL và backoff 1s→15s; Consumer reclaim entry treo sau 30s, retry 30/60/120/240s tối đa 5 lần trước khi đẩy DLQ. | 1. Kiểm tra Redis container và dung lượng đĩa volume `redis-data`.<br>2. Khởi động lại worker (`booking-relay`, `booking-consumer`, `ai-worker`, `review-consumer`).<br>3. Đọc metadata ở DLQ `hotelgenie:events:dlq:<group>` (`correlation_id`, `reason_code`) để sửa lỗi và replay (đề xuất thêm script replay DLQ). |

#### 4.2. Quy trình Rollback (Khi bản phát hành mới gặp lỗi)

1. **Nguyên tắc an toàn dữ liệu:** Không chạy lệnh xóa bảng hay phá volume (`docker compose down -v` bị **cấm** trong quy trình rollback sự cố vì sẽ mất dữ liệu `postgres-data` và `redis-data`).
2. **Rollback tầng ứng dụng (Docker Compose theo Git SHA đã nghiệm thu):**
   ```powershell
   # 1. Sao lưu DB trước khi thao tác
   docker compose -p <project> exec -T postgres pg_dump -U postgres -d hotelgenie > backup_before_rollback.sql

   # 2. Quay về commit SHA đã nghiệm thu (ví dụ baseline f4c60fa)
   git checkout <last-good-sha>

   # 3. Dựng lại image và service, giữ nguyên volume dữ liệu
   docker compose --env-file <env-file> -p <project> up --build -d --wait --wait-timeout 150

   # 4. Kiểm chứng lại toàn bộ hệ thống sau rollback
   .\.venv\Scripts\python.exe -B tests/smoke.py --project <project> --env-file <env-file>
   ```
3. **Rollback Database (Nếu lỡ có thay đổi schema):** Vì `infra/db/migrate.py` áp dụng migration tiến một chiều (`001`–`007`), mọi thay đổi DB ở bản mới phải tuân thủ **Expand-only** (tương thích ngược với code cũ, như `007_review_booking.sql` thêm cột `booking_id` nullable) để code cũ sau rollback vẫn đọc/ghi được. Trường hợp bất khả kháng làm hỏng cấu trúc cột, chọn một DB riêng để restore bản dump tiền release. Nếu quay về code trước 007, quy tắc Review cũ có thể lại cho phép các bản ghi thiếu booking_id. Giữ schema 007 khi rollback ứng dụng và kiểm tra hành vi của SHA rollback. Rehearsal restore thuộc kế hoạch vận hành.

#### 4.3. Bảo trì sau triển khai (Post-Deployment Maintenance — Đề xuất)
- **Xoay vòng bí mật định kỳ (Secret Rotation):** Thay mới `JWT_SECRET`, `INTERNAL_JWT_SECRET` và `GEMINI_API_KEY` định kỳ (lưu ý: khi đổi `JWT_SECRET` ở bản v1 hiện tại dùng HS256 một khóa, mọi access token đang sống tối đa 15 phút sẽ bị từ chối `401` và người dùng cần đăng nhập lại; bản tương lai nên hỗ trợ dual-key `kid` để xoay vòng không gián đoạn).
- **Cập nhật dữ liệu địa lý (`GeoData`):** Chạy [`scripts/geodata.py`](../../scripts/geodata.py) với `--dry-run` trước khi import cập nhật catalog hoặc tạo bản `danang_snapshot.json` mới.
- **Kiểm thử hồi quy định kỳ:** Chạy lại bộ QA (`scripts/run-week15-tests.ps1`) và benchmark tải Locust (`tests/performance/`) sau mỗi đợt thay đổi cấu hình Nginx/Postgres/AI timeout.
