# HotelGenie — Week 15 API Lifecycle Plan & v1→v2 Migration Guide (TV4)

- **Baseline SHA:** `0df40db99c309a757a500705abf19e6e93c26cab` (`origin/project`, PR #24)
- **Branch:** `feat/w15-security-lifecycle`
- **Phân biệt trạng thái:**
  - **Đã triển khai (Implemented):** Versioning đường dẫn `/api/v1/` (public) và `/internal/v1/` (internal), hợp đồng OpenAPI 3.0.3 (`docs/contracts/openapi-public.yaml`, `openapi-internal.yaml`), event schema versioning (`event_version: 1` trong `docs/contracts/events/*.schema.json`), `validate_contracts.py` trong CI, health/readiness probes (`/healthz`, `/readyz`), outbox & Redis Streams retry/DLQ.
  - **Đề xuất (Proposed):** Phiên bản `/api/v2/bookings` (cursor-based pagination), bộ header `Deprecation`/`Sunset`/`Link`, quy trình sunset/rollback, monitoring dashboard tập trung và runbook xử lý sự cố.

---

## 1. Chiến lược Versioning (`/api/v1/`), Backward Compatibility & Breaking Changes

### 1.1 Chiến lược Versioning hiện tại (Implemented)
- **URI Path Major Versioning:** Toàn bộ public API đặt dưới `/api/v1/*` (15 operations trong `docs/contracts/openapi-public.yaml`, định tuyến bằng regex allowlist tại `gateway/nginx.conf:26–30`). Internal API đặt dưới `/internal/v1/*` (2 operations trong `docs/contracts/openapi-internal.yaml`).
- **Event Versioning:** Các domain event (`booking.created`, `booking.cancelled`, `review.submitted`, `review.moderated`) mang trường bắt buộc `"event_version": 1` và được validate bằng JSON Schema Draft 2020-12 trước khi ghi vào bảng `outbox`.
- **Contract-First Gate:** Mọi PR vào `project` phải vượt qua `docs/contracts/validate_contracts.py` trong `.github/workflows/ci.yml` (L37).

### 1.2 Phân loại thay đổi: Backward-Compatible vs Breaking Change

| Loại thay đổi | Ví dụ cụ thể trong HotelGenie | Có tăng major version (`/api/v2/`)? |
|---|---|---|
| **Backward-Compatible (Non-breaking)** | Thêm trường optional mới trong response (vd: `hotel.amenities`); thêm query parameter optional mới có default giữ nguyên hành vi cũ; thêm endpoint mới (`/api/v1/ai/recommendations`); nới lỏng giới hạn input (tăng `maxLength`); thêm mã lỗi mới theo chuẩn RFC 9457 `application/problem+json`. | **Không** — giữ nguyên `/api/v1/`, tăng minor version OpenAPI (`1.0.0` → `1.1.0`). |
| **Breaking Change** | Đổi tên/xóa trường trong request hoặc response (vd: `data` → `items`, `pagination` → `page_info`); đổi kiểu dữ liệu hoặc ngữ nghĩa phân trang (`page/per_page` → `cursor/limit`); thêm trường `required` mới vào request; đổi HTTP status code của luồng thành công/lỗi đã cam kết; thu hẹp ràng buộc validation khiến payload hợp lệ cũ bị từ chối. | **Có** — bắt buộc mở `/api/v2/` và chạy song song với `/api/v1/` trong thời gian chuyển đổi. |

> **Lưu ý đặc thù của HotelGenie:** Vì `services/shared/validation.py:body_fields()` kiểm tra chính xác tập khóa (`body.keys() != set(fields)`), việc thêm một trường optional mới vào request body phải được xử lý tường minh ở server (không dùng `body_fields` cứng nhắc) để không gây breaking change ngoài ý muốn.

---

## 2. Nghiên cứu tình huống v1 → v2: Page-Based sang Cursor-Based Pagination (Proposed)

### 2.1 Động lực kỹ thuật từ code thật
Trong `services/booking-service/app/api/routes.py` (`list_bookings`, L138–150) và `docs/data-design/001_initial.sql` (L69):
- Hiện tại `GET /api/v1/bookings` dùng `OFFSET` + `COUNT(*)` sắp xếp theo `(created_at DESC, id DESC)`:
  ```python
  total = session.scalar(select(func.count()).select_from(model).where(owner))
  rows = session.scalars(select(model).where(owner)
         .order_by(model.created_at.desc(), model.id.desc())
         .offset(offset).limit(min(per_page, total - offset))).all()
  ```
- **Hai vấn đề khi dữ liệu lớn hoặc có ghi đồng thời:**
  1. **Page drift / trùng lặp bản ghi:** Nếu người dùng đang xem `page=1` rồi có 1 booking mới được tạo trước khi gọi `page=2`, toàn bộ danh sách bị đẩy xuống 1 vị trí → bản ghi cuối của `page=1` xuất hiện lại ở đầu `page=2`.
  2. **Hiệu năng `OFFSET` lớn:** Khi số bản ghi tăng cao, `OFFSET N` phải quét và bỏ qua `N` dòng, cộng thêm `COUNT(*)` mỗi lần gọi.

### 2.2 So sánh Request / Response trước (v1 — Implemented) và sau (v2 — Proposed)

**Trước — `v1` (Page-based, hiện hành):**
- Request: `GET /api/v1/bookings?page=1&per_page=2`
- Response (`200 OK`) — xem file mẫu [v1-bookings-list.response.json](examples/lifecycle/v1-bookings-list.response.json):
  ```json
  {
    "data": [
      { "id": "30000000-0000-4000-8000-000000000004", "created_at": "2026-12-15T10:04:00+00:00", "status": "confirmed" },
      { "id": "30000000-0000-4000-8000-000000000003", "created_at": "2026-12-15T10:03:00+00:00", "status": "confirmed" }
    ],
    "pagination": {
      "page": 1,
      "per_page": 2,
      "total": 4,
      "total_pages": 2
    }
  }
  ```

**Sau — `v2` (Cursor-based / Keyset pagination, Đề xuất):**
- Request trang 1: `GET /api/v2/bookings?limit=2`
- Request trang kế: `GET /api/v2/bookings?limit=2&cursor=<opaque_base64url_token>` (mã hóa tuple `(created_at, id)` sử dụng trực tiếp index `ix_bookings_user_created(user_id, created_at DESC, id DESC)` bằng điều kiện `(created_at, id) < (:c_time, :c_id)`).
- Response (`200 OK`) — xem file mẫu [v2-bookings-list.response.json](examples/lifecycle/v2-bookings-list.response.json):
  ```json
  {
    "items": [
      { "id": "30000000-0000-4000-8000-000000000004", "created_at": "2026-12-15T10:04:00+00:00", "status": "confirmed" },
      { "id": "30000000-0000-4000-8000-000000000003", "created_at": "2026-12-15T10:03:00+00:00", "status": "confirmed" }
    ],
    "page_info": {
      "limit": 2,
      "next_cursor": "eyJjcmVhdGVkX2F0IjoiMjAyNi0xMi0xNVQxMDowMzowMCswMDowMCIsImlkIjoiMzAwMDAwMDAtMDAwMC00MDAwLTgwMDAtMDAwMDAwMDAwMDAzIn0",
      "has_more": true
    }
  }
  ```

### 2.3 Ảnh hưởng tới Consumer & Minh họa tái hiện được
- **Ảnh hưởng phá vỡ (Breaking impact):**
  1. Query params đổi từ `page`, `per_page` → `cursor`, `limit`.
  2. Top-level array đổi từ `data` → `items`; metadata đổi từ `pagination.{page, per_page, total, total_pages}` → `page_info.{limit, next_cursor, has_more}`.
  3. UI phân trang dạng "nhảy trực tiếp tới trang 5 / tổng số trang" phải chuyển sang nút **"Tải thêm (Load more)"** hoặc **"Trang tiếp (Next)"**.
  4. Consumer cũ gọi thẳng `/api/v2/bookings` sẽ crash ngay (ví dụ `KeyError('pagination')` / `undefined` trên frontend).
- **Lệnh chạy demo tái hiện ảnh hưởng consumer (đã verify PASS):**
  ```powershell
  python -B scripts/demo_w15_lifecycle_v1_v2.py
  ```
  Evidence thực tế lưu tại `docs/week15/evidence/lifecycle/v1-to-v2-demo.txt`:
  - `v1` bị **trùng lặp** booking `...0003` giữa page 1 và page 2 khi có booking `...0099` được chèn xen kẽ.
  - `v2` trả về **0 bản ghi trùng lặp** trên cùng kịch bản chèn đồng thời.
  - Consumer `v1` cũ parse response `v2` thất bại với `KeyError('pagination')`.

---

## 3. Kế hoạch Migration, Hỗ trợ Song song, Deprecation & Sunset/Rollback (Proposed)

### 3.1 Lộ trình 4 giai đoạn (6 tháng hỗ trợ song song)
| Giai đoạn | Thời gian đề xuất | Hành động kỹ thuật & Giao tiếp Consumer |
|---|---|---|
| **Phase 1 — Introduce v2** | Tháng 0 (`T+0`) | Phát hành `/api/v2/bookings` song song với `/api/v1/bookings` (Nginx định tuyến cả 2 prefix tới `booking-service`). Công bố OpenAPI v2, changelog, migration guide và ví dụ code client. |
| **Phase 2 — Deprecate v1** | Tháng 1 (`T+1` → `T+5`) | Gắn chuẩn RFC 8594/9745 headers trên mọi response `/api/v1/bookings`:<br>`Deprecation: true`<br>`Sunset: Wed, 30 Jun 2027 23:59:59 GMT`<br>`Link: </api/v2/bookings>; rel="successor-version"`<br>Thông báo qua email/changelog/release notes cho các consumer (Frontend, mobile, đối tác). Đo tỷ lệ traffic `v1` vs `v2`. |
| **Phase 3 — Brownout kiểm chứng** | 2 tuần trước Sunset | Thử nghiệm brownout ngắn có báo trước (vd: 15 phút khung giờ thấp điểm trả `410 Gone` trên staging/canary) để phát hiện consumer quên nâng cấp. |
| **Phase 4 — Sunset v1** | Tháng 6 (`T+6`) | Ngừng phục vụ `/api/v1/bookings`, trả `410 Gone` (`application/problem+json`, `code: "ENDPOINT_SUNSET"`, chỉ rõ đường dẫn `/api/v2/bookings`). |

### 3.2 Điều kiện Sunset & Chiến lược Rollback
- **Điều kiện Sunset (Exit criteria — phải đạt đủ):**
  1. Hết thời hạn thông báo tối thiểu (≥ 6 tháng kể từ ngày gắn `Deprecation` header).
  2. Traffic thực tế trên `/api/v1/bookings` < **1%** tổng traffic bookings trong 14 ngày liên tiếp và không còn consumer nội bộ (Frontend MVP) gọi `v1`.
  3. Tỷ lệ lỗi `5xx` của `/api/v2/bookings` < 0.5% và latency p95 ≤ p95 của `v1`.
- **Điều kiện & Quy trình Rollback:**
  - Nếu sau khi bật `v2` hoặc tắt `v1` (Phase 4) phát hiện `5xx` tăng đột biến > 2% trong 5 phút hoặc consumer trọng yếu bị lỗi do migration chưa hoàn tất:
    1. **Rollback route tại Gateway (`gateway/nginx.conf`):** Bật lại proxy pass cho `/api/v1/bookings` trong vòng < 2 phút (không cần rollback database vì `v1` và `v2` dùng chung bảng `booking.bookings` và index `ix_bookings_user_created`).
    2. Gia hạn header `Sunset` thêm 30 ngày và gửi thông báo sự cố + lịch sunset mới cho consumer.

---

## 4. Release Process, Monitoring, Incident Handling & Maintenance (Proposed)

### 4.1 Release Process (Quy trình phát hành)
1. **Branching & PR:** Phát triển trên feature branch (`feat/*`, `fix/*`, `docs/*`), mở PR vào `project`. Bắt buộc có review và pass toàn bộ GitHub Actions CI (`.github/workflows/ci.yml`: unit tests, `validate_contracts.py`, isolated Compose smoke + core/review/search/nearby pytest, Redis messaging matrix, review moderation).
2. **Semantic Versioning & Tagging:** Dùng SemVer `vMAJOR.MINOR.PATCH` (ví dụ `v1.0.0` cho bản Final Defense MVP). Mỗi release kèm release notes ghi rõ: tính năng mới, bug fix, thay đổi contract/schema, migration SQL mới (`infra/db/migrate.py` có checksum SHA-256 chống sửa file migration đã áp dụng).
3. **Database Migration an toàn:** Áp dụng mẫu **Expand-and-Contract** (chỉ thêm cột nullable / bảng / index mới trước khi deploy code mới; chỉ xóa cột cũ ở release sau khi code cũ đã dừng hẳn). `migrate` chạy với advisory lock (`LOCK_KEY = 108033649`) đảm bảo idempotent.

### 4.2 Monitoring & Alerting (Giám sát)
Dựa trên kiến trúc hiện có (Nginx Gateway + 5 Flask services + PostgreSQL + Redis Streams + 5 background workers):

| Nhóm chỉ số | Metric cụ thể cần thu thập | Ngưỡng cảnh báo đề xuất |
|---|---|---|
| **Latency (Độ trễ)** | HTTP p50 / p95 / p99 theo từng endpoint (`/bookings`, `/hotels`, `/ai/searches`) | p95 > 500ms (core CRUD) hoặc > 5s (AI Search) trong 5 phút |
| **Error Rate (Tỷ lệ lỗi)** | Tỷ lệ `5xx`, đột biến `401`/`409`/`429` theo service & `request_id` | `5xx` > 1% trong 5 phút; hoặc đột biến `401` > 50 req/phút/IP (dấu hiệu brute-force) |
| **Traffic (Lưu lượng)** | RPS theo route, phân tách `/api/v1/*` vs `/api/v2/*` (phục vụ theo dõi deprecation) | Đột biến > 3× baseline |
| **Worker & Queue Backlog** | Số dòng `published_at IS NULL` trong `booking.outbox`, `review.outbox`, `ai.outbox`; độ dài Redis Stream (`XLEN`), pending entries (`XPENDING`), và số message rơi vào DLQ (`stream_retry` đạt `STREAM_MAX_ATTEMPTS=5`) | Outbox backlog > 100 dòng hoặc tuổi dòng cũ nhất > 60s; bất kỳ message mới nào vào DLQ |
| **Health & Saturation** | `/healthz`, `/readyz` (check DB + Redis), CPU/RAM container, kết nối PostgreSQL | `/readyz` trả `503` liên tiếp 3 chu kỳ (15s) |

### 4.3 Incident Handling (Xử lý sự cố)
1. **Phân loại mức độ (Severity):**
   - **SEV-1 (Critical):** Gateway down, Auth/Booking không tạo được đơn (`5xx` diện rộng), nghi ngờ lộ secret/JWT. Phản hồi ≤ 15 phút.
   - **SEV-2 (High):** Worker moderation/relay dừng (backlog tăng), AI provider timeout kéo dài (đã có fallback/timeout budget 9s–13s), lỗi 1 endpoint phụ. Phản hồi ≤ 1 giờ.
   - **SEV-3 (Low):** Lỗi hiển thị nhỏ, cảnh báo deprecation, chậm cục bộ không ảnh hưởng luồng đặt phòng.
2. **Quy trình 4 bước:** *Detect* (alert từ `/readyz`, error rate, DLQ) → *Triage & Mitigate* (truy vết theo `X-Request-ID` / `correlation_id`; bật fallback `AI_PROVIDER=fake` hoặc `PLACES_PROVIDER=seed` nếu upstream Gemini/OSM lỗi; xoay vòng `JWT_SECRET` nếu nghi rò rỉ; rollback image/route nếu do release mới) → *Recover & Replay* (xử lý lại DLQ/outbox an toàn nhờ `processed_events` idempotent) → *Postmortem* (blameless, cập nhật test hồi quy & Risk Register).

### 4.4 Maintenance (Bảo trì định kỳ)
- **Hàng tuần:** Rà soát bản vá bảo mật dependency (`pip-audit` / Dependabot cho Flask, SQLAlchemy, PyJWT, psycopg, Nginx alpine, Postgres 16, Redis 7); kiểm tra kích thước bảng `outbox`, `idempotency_keys`, `processed_events` và lập lịch dọn dẹp (retention policy, ví dụ giữ `idempotency_keys` 7–30 ngày).
- **Hàng tháng:** Diễn tập backup & restore PostgreSQL (và kiểm tra Redis AOF), kiểm tra lại quyền DB roles (`hg_*`) và hiệu lực secret/API key.
- **Theo chu kỳ release:** Rà soát các endpoint đang ở trạng thái `Deprecation` để chuẩn bị sunset đúng lịch.
