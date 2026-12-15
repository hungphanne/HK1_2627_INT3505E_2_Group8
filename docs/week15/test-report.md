# HotelGenie Week 15 — Automated Testing Report

**Phiên bản sản phẩm kiểm thử (SHA):** `f4c60fa` (`origin/integration/w15-product`, hợp nhất trên `docs/w15-quality` tại `ff0721781b3c265848e3e4147b4a4d59eb7d265f`)  
**Nhánh làm việc:** `docs/w15-quality` (PR vào `integration/w15-product`)  
**Ngày thực hiện:** 15–16/12/2026  
**Người thực hiện:** Bạch Mai Phương (`24021599`) — Phụ trách Đánh giá Chất lượng API (Automated Testing, Performance Testing, Security Review)

---

## 1. Mục tiêu và môi trường kiểm thử

Xác minh toàn diện bản sản phẩm cuối đã đóng băng tính năng (`f4c60fa` — tích hợp Frontend MVP, kiểm tra điều kiện `booking_id` khi gửi review + `GET /api/v1/reviews/me` + migration `007_review_booking.sql`, GeoData Đà Nẵng, Booking Concurrency Fix, AI Resilience, Recommendation Engine, bộ QA PR #25 và bộ Performance PR #22) trên stack Docker cô lập, **không chạm stack demo** và **không gọi API ngoài** (Gemini live / OSM live).

- **Host:** Windows PowerShell, Python `3.14.10` (`.venv`), Node `v26.13.1`, npm `11.20.0`.
- **Container runtime:** Docker Engine `29.10.1` (Linux containers), Docker Compose `v5.8.1`, PostgreSQL 16 Alpine, Redis 7 Alpine (AOF), Nginx 1.28 Alpine, 5 Flask services chạy Python `3.12`.
- **Cấu hình provider:** `DEMO_SEED=1`, `AI_PROVIDER=fake`, `PLACES_PROVIDER=seed`.
- **Cách ly môi trường:** Runner `scripts/run-week15-tests.ps1` cấp `run-id` mới, tiền tố Compose `hotelgenie-phase2-*`, cổng loopback riêng (`18120` Gateway, `18121` PostgreSQL, `18122` Redis), lưu file `.env` ngoài repository (`%LOCALAPPDATA%`), fail ngay nếu có test `SKIP` và dọn container/network bằng `docker compose down` (không xóa volume).

---

## 2. Tổng hợp kết quả theo nhóm kiểm thử (Functional, Integration & API)

Toàn bộ các nhóm kiểm thử tự động trên `f4c60fa` đạt **100% PASS, 0 FAIL, 0 ERROR, 0 SKIP**:

| Nhóm kiểm thử | Loại | Suite / công cụ | Số ca chạy | FAIL / ERROR / SKIP | Thời gian | Bằng chứng |
| --- | --- | --- | ---: | --- | ---: | --- |
| **Contract & Schema** | API Contract | `docs/contracts/validate_contracts.py` | **17 public + 3 internal ops**, 3 HTTP examples, 4 event schemas, 4 event examples | 0 / 0 / 0 | — | Runner QA (`f4c60fa`) |
| **Postman Generator** | Regression | `node --test tests/postman/generate-collection.test.cjs` + `npm run check` | 4 Node tests (LF/CRLF, self-contained scripts) | 0 / 0 / 0 | — | Runner QA (`f4c60fa`) |
| **Offline Unit (Review, Search, Nearby, Moderation, Recommendation)** | Functional / Unit | `unit.xml` (`test_review_service.py` đã cập nhật `booking_id` + `GET /reviews/me`, `test_ai_search.py`, `test_ai_nearby.py`, `test_ai_moderation.py`, `test_ai_recommendations.py`) | **224** | 0 / 0 / 0 | 20,29 s | [unit.xml](evidence/qa/unit.xml) |
| **Performance Helpers** | Unit | `tests/performance/test_perf_helpers.py` | **5** | 0 / 0 / 0 | 2,12 s | [perf-helpers.xml](evidence/qa/perf-helpers.xml) |
| **Frontend API Client Unit** | Unit (JS) | `node --test frontend/tests/api.test.js` | **6** | 0 / 0 / 0 | 0,35 s | [frontend-test.txt](evidence/qa/frontend-test.txt) |
| **Gateway Smoke & Service Probes** | Smoke / Perimeter | `tests/smoke.py` (cập nhật `GET /reviews/me`, migration `001–007`) | Public routes + chặn `/internal/*` + 5 `service_probe.py` + migration ledger `001–007` | 0 / 0 / 0 | — | [smoke.txt](evidence/qa/smoke.txt) |
| **Core + Review + Search/Nearby Gateway** | Integration / API | `core.xml` (`test_core_api.py`, `test_review_api.py` đã cập nhật booking eligibility & `GET /reviews/me`, `test_search_nearby_api.py`) | **30** | 0 / 0 / 0 | 108,41 s | [core.xml](evidence/qa/core.xml) |
| **Newman Core API (lượt 1 & lượt 2)** | API E2E (Client) | `tests/postman/run-newman.cjs` qua Gateway `127.0.0.1:18120` | **52 requests / 214 assertions × 2 lượt** | 0 / 0 / 0 | 7,79 s & 7,63 s | [newman-1.json](evidence/qa/newman-1.json), [newman-2.json](evidence/qa/newman-2.json) |
| **Review Moderation E2E** | Integration (Async) | `moderation.xml` (`test_ai_moderation.py` + `test_review_moderation_integration.py` đã cập nhật `booking_id`) | **10** (4 unit + 6 E2E) | 0 / 0 / 0 | 95,42 s | [moderation.xml](evidence/qa/moderation.xml) |
| **Redis Foundation** | Integration (Messaging) | `foundation.xml` (`test_redis_streams.py`) | **33** | 0 / 0 / 0 | 0,87 s | [foundation.xml](evidence/qa/foundation.xml) |
| **Outbox Relay** | Integration (Messaging) | `relay.xml` (`test_outbox_relay.py`) | **11** | 0 / 0 / 0 | 15,94 s | [relay.xml](evidence/qa/relay.xml) |
| **Booking Consumer** | Integration (Messaging) | `consumer.xml` (`test_booking_consumer.py`) | **14** | 0 / 0 / 0 | 32,19 s | [consumer.xml](evidence/qa/consumer.xml) |
| **Stream Reliability (Retry/Reclaim/DLQ)** | Integration (Resilience) | `reliability.xml` (`test_stream_reliability.py`) | **19** | 0 / 0 / 0 | 24,04 s | [reliability.xml](evidence/qa/reliability.xml) |
| **Redis AOF Persistence** | Integration (Durability) | `persistence.xml` (`test_redis_persistence.py`) | **1** | 0 / 0 / 0 | 34,34 s | [persistence.xml](evidence/qa/persistence.xml) |

- **Tổng Pytest thực thi:** **347 lượt chạy / 343 testcase duy nhất** (4 ca unit `test_ai_moderation.py` chạy ở cả `unit` và `moderation`), **0 FAIL / 0 ERROR / 0 SKIP**.
- **Xác minh ảnh hưởng của breaking change `POST /api/v1/reviews` tới Postman/Newman:** Collection Postman Core (11 operations: Auth, Hotels, Rooms, Bookings) **không bị gãy**—`npm --prefix tests/postman run check`, 4 Node generator tests và **2 lượt Newman liên tiếp trên cùng DB** đều đạt **52/52 requests, 214/214 assertions PASS, 0 FAIL, 0 SKIP** trên `f4c60fa`. Các test Review (`test_review_service.py`, `test_review_api.py`, `test_review_moderation_integration.py`) và Security Demo (`scripts/run-week15-security-demo.py`) đều PASS theo contract mới bắt buộc `booking_id` và `GET /api/v1/reviews/me`.
- **Tổng hợp JSON:** [evidence/qa/results.json](evidence/qa/results.json).

---

## 3. Phân biệt kết quả baseline cũ vs bản tích hợp cuối (`f4c60fa`)

| Hạng mục | Baseline lịch sử (`Phase 6C`) | Baseline PR #25 (`3aba9e1` / `d85019e`) | Tích hợp trước đóng băng (`4d18679`) | **Bản tích hợp cuối (`f4c60fa`, 15–16/12/2026)** |
| --- | --- | --- | --- | --- |
| OpenAPI operations | 15 public + 2 internal | 15 public + 2 internal | 16 public + 2 internal | **17 public + 3 internal** (thêm `GET /reviews/me` & internal `review-eligibility`) |
| Migration SQL | `001–006` | `001–006` | `001–006` | **`001–007`** (thêm `007_review_booking.sql`) |
| Pytest duy nhất (tự động) | 238 (lịch sử) | 285 (179 unit + 106 Docker) | 341 (223 unit + 113 Docker + 5 perf) | **343** (224 unit + 114 Docker + 5 perf; 0 FAIL/SKIP) |
| `core.xml` (Gateway HTTP/SQL) | 16–22 | 22 | 29 | **30** (thêm kiểm chứng Review eligibility & `GET /reviews/me`) |
| Frontend unit tests (`api.test.js`) | Chưa có | Chưa có | Chưa có | **6/6 PASS** |
| Newman Core qua Gateway | 214 assertions (lịch sử) | 2 × 52 req / 214 assertions | 2 × 52 req / 214 assertions | **2 × 52 req / 214 assertions PASS** |
| Host unit coverage — `review-service/app` | Chưa đo | 98,13% line / 87,50% branch (105/107) | 98,13% line / 87,50% branch (105/107) | **92,65% line / 71,88% branch (126/136; 23/32)** |
| Host unit coverage — `ai-service/app` | Chưa đo | 77,38% line / 68,72% branch | 83,16% line / 74,22% branch | **83,16% line / 74,22% branch (1269/1526; 429/578)** |

*Giải thích sự thay đổi coverage của `review-service/app` từ `98,13%` (`4d18679`) sang `92,65%` (`f4c60fa`):* Bản `f4c60fa` bổ sung thêm logic mới (`require_eligible_booking` gọi nội bộ sang `booking-service`, xử lý lỗi trùng `reviews_booking_id_unique`, và `list_my_reviews` → tổng số statement tăng từ 107 lên 136). Phần giao tiếp thật với `booking-service` được xác minh ở tích hợp (`test_review_api.py` trong `core.xml` đạt 30/30 PASS) nên không cộng vào coverage unit trên host.

---

## 4. Độ phủ mã nguồn (Coverage) và những phần CHƯA được kiểm thử

Kết quả và collection trong báo cáo này thuộc baseline f4c60fa. Collection ứng viên mở rộng thành 57 request Core/Review. Xem [nghiệm thu ứng viên](../../W15-FINAL-ACCEPTANCE.md).

### 4.1. Độ phủ đã đo (`pytest-cov --cov-branch`, 224 unit tests trên host)
Nguồn: [evidence/qa/coverage.json](evidence/qa/coverage.json).

| Phạm vi đo | Line / Statement Coverage | Branch Coverage | Chi tiết nổi bật |
| --- | ---: | ---: | --- |
| `services/review-service/app` | 126 / 136 (**92,65%**) | 23 / 32 (**71,88%**) | `routes.py` 60/68 (82,9%), `events.py` 39/40 (94,2%), `hotel_client.py` 19/20 (92,3%), `__init__.py` 100%. |
| `services/ai-service/app` | 1269 / 1526 (**83,16%**) | 429 / 578 (**74,22%**) | `routes.py` 90%, `recommendation_service.py` 93%, `nearby_service.py` 94%, `search_service.py` 87%, `gemini_live.py` 84%. |

### 4.2. Các phần CHƯA được đo coverage hoặc ngoài phạm vi đợt chạy tự động này
Nguyên tắc báo cáo: **PASS 100% không đồng nghĩa với 100% coverage và không che giấu khoảng trống kiểm thử.**

1. **Không đo coverage cho code chạy trong Docker:** `auth-service`, `hotel-service`, `booking-service`, `services/shared`, `infra/db/migrate.py` và Nginx Gateway được kiểm chứng hành vi qua integration/Newman/smoke chứ không đo coverage host.
2. **2 module 0% trong phép đo host unit:** `services/ai-service/app/workers/moderation_worker.py` (40 statements) và `services/ai-service/app/adapters/gemini_moderation_live.py` (65 statements) không chạy trong unit host; hành vi `moderation_worker` được xác minh E2E trong suite `moderation` (6 ca E2E PASS).
3. **Phạm vi Newman Core (11/17 public operations):** Collection Postman hiện bao phủ nhóm Core (Auth, Hotels, Rooms, Bookings); 6 operation còn lại (`POST /reviews`, `GET /reviews/me`, `GET /hotels/{id}/reviews`, `POST /ai/searches`, `GET /hotels/{id}/nearby-places`, `POST /ai/recommendations`) được kiểm thử bằng Pytest (`test_review_api.py`, `test_search_nearby_api.py`, `test_ai_recommendations.py`, `test_recommendation_gateway.py`) và Security Demo script.
4. **`tests/test_recommendation_gateway.py` (3 ca E2E qua Gateway với snapshot Đà Nẵng):** Yêu cầu riêng `compose.recommendation.yaml` và project `hotelgenie-geo-recommendation`; đã được xác nhận 3/3 PASS trong [AI-RECOMMENDATION-ACCEPTANCE.md](../../AI-RECOMMENDATION-ACCEPTANCE.md) và mã Recommendation không thay đổi từ `c59a772` tới `f4c60fa`.
5. **External Live Providers & Browser UI E2E:** Đợt chạy tự động dùng `AI_PROVIDER=fake` và `PLACES_PROVIDER=seed` để đảm bảo tính tất định. Frontend đã có 6/6 unit test client (`frontend/tests/api.test.js`) PASS; chưa có bộ kiểm thử trình duyệt E2E tự động (Playwright/Cypress).

---

## 5. Lệnh tái hiện từ repository root (Windows PowerShell)

```powershell
# 1. Cài đặt phụ thuộc Python
.\.venv\Scripts\python.exe -m pip install -r tests/week15-requirements.txt -r tests/performance/requirements.txt

# 2. Demo ngắn offline (không cần Docker/API ngoài): contracts + generator + 224 unit + coverage
& ./scripts/run-week15-tests.ps1 -Suite demo

# 3. Chạy đầy đủ 8 nhóm suite + 2 lượt Newman Core trên stack Docker cô lập
& ./scripts/run-week15-tests.ps1 -Suite all -Port 18120

# 4. Chạy helper tests của Performance và Frontend unit tests
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/performance/test_perf_helpers.py
node --test frontend/tests/api.test.js
```
