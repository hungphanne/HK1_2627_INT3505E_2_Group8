# HotelGenie Week 15 — Automated Testing Report

**Phiên bản kiểm thử (SHA):** `4d18679b637c17ce01d3460b71edd61d4c4a5ee2` (`origin/integration/w15-product`)  
**Nhánh làm việc:** `docs/w15-quality` (PR vào `integration/w15-product`)  
**Ngày thực hiện:** 15/12/2026  
**Người thực hiện:** Bạch Mai Phương (`24021599`) — Phụ trách Đánh giá Chất lượng API (Automated Testing, Performance Testing, Security Review)

---

## 1. Mục tiêu và môi trường kiểm thử

Mục tiêu của đợt kiểm thử này là xác minh chất lượng toàn diện bản tích hợp sản phẩm Tuần 15 (`4d18679`, đã bao gồm GeoData Đà Nẵng, Booking Concurrency Fix, AI Resilience, Recommendation Engine, bộ QA từ PR #25 và bộ Performance từ PR #22) trên stack Docker cô lập hoàn toàn, **không sử dụng database/stack demo** và **không gọi API ngoài** (Gemini live / OSM live).

- **Host:** Windows PowerShell 5.1, Python `3.14.10` (`.venv`), Node `v26.13.1`, npm `11.20.0`.
- **Container runtime:** Docker Engine `29.10.1` (Linux containers), Docker Compose `v5.8.1`, PostgreSQL 16 Alpine, Redis 7 Alpine (AOF), Nginx 1.28 Alpine, 5 Flask services chạy Python `3.12`.
- **Cấu hình provider:** `DEMO_SEED=1`, `AI_PROVIDER=fake`, `PLACES_PROVIDER=seed`.
- **Cách ly môi trường:** Runner `scripts/run-week15-tests.ps1` cấp `run-id` riêng (`a64b60c736`), tiền tố Compose `hotelgenie-phase2-*`, cổng loopback riêng (`18120` cho Gateway, `18121` PostgreSQL, `18122` Redis), lưu file `.env` ngoài repository (`%LOCALAPPDATA%`), fail ngay nếu có bất kỳ test `SKIP` nào và dọn container/network bằng `docker compose down` (không xóa volume).

---

## 2. Tổng hợp kết quả theo nhóm kiểm thử (Functional, Integration & API)

Toàn bộ các nhóm kiểm thử tự động trên `4d18679` đạt **100% PASS, 0 FAIL, 0 ERROR, 0 SKIP**:

| Nhóm kiểm thử | Loại | Suite / công cụ | Số ca chạy | FAIL / ERROR / SKIP | Thời gian | Bằng chứng |
| --- | --- | --- | ---: | --- | ---: | --- |
| **Contract & Schema** | API Contract | `docs/contracts/validate_contracts.py` | 16 public + 2 internal ops, 3 HTTP examples, 4 event schemas, 4 event examples | 0 / 0 / 0 | — | Console run `a64b60c736` |
| **Postman Generator** | Regression | `node --test tests/postman/generate-collection.test.cjs` + `npm run check` | 4 Node tests (LF/CRLF, self-contained scripts) | 0 / 0 / 0 | 1,93 s | Console run `a64b60c736` |
| **Offline Unit (Review, Search, Nearby, Moderation, Recommendation)** | Functional / Unit | `unit.xml` (`test_review_service.py`, `test_ai_search.py`, `test_ai_nearby.py`, `test_ai_moderation.py`, `test_ai_recommendations.py`) | **223** | 0 / 0 / 0 | 18,33 s | [unit.xml](evidence/qa/unit.xml) |
| **Performance Helpers** | Unit | `tests/performance/test_perf_helpers.py` | **5** | 0 / 0 / 0 | 3,49 s | [perf-helpers.xml](evidence/qa/perf-helpers.xml) |
| **Gateway Smoke & Service Probes** | Smoke / Perimeter | `tests/smoke.py` (trên seed sạch cổng `18188`) | 15 public + chặn `/internal/*` + 5 `service_probe.py` + migration ledger `001–006` | 0 / 0 / 0 | — | [smoke.txt](evidence/qa/smoke.txt) |
| **Core + Review + Search/Nearby Gateway** | Integration / API | `core.xml` (`test_core_api.py`, `test_review_api.py`, `test_search_nearby_api.py`) | **29** | 0 / 0 / 0 | 97,13 s | [core.xml](evidence/qa/core.xml) |
| **Newman Core API (lượt 1 & lượt 2)** | API E2E (Client) | `tests/postman/run-newman.cjs` qua Gateway `127.0.0.1:18120` | **52 requests / 214 assertions × 2 lượt** | 0 / 0 / 0 | 6,77 s & 7,45 s | [newman-1.json](evidence/qa/newman-1.json), [newman-2.json](evidence/qa/newman-2.json) |
| **Review Moderation E2E** | Integration (Async) | `moderation.xml` (`test_ai_moderation.py` + `test_review_moderation_integration.py`) | **10** (4 unit + 6 E2E) | 0 / 0 / 0 | 83,04 s | [moderation.xml](evidence/qa/moderation.xml) |
| **Redis Foundation** | Integration (Messaging) | `foundation.xml` (`test_redis_streams.py`) | **33** | 0 / 0 / 0 | 0,90 s | [foundation.xml](evidence/qa/foundation.xml) |
| **Outbox Relay** | Integration (Messaging) | `relay.xml` (`test_outbox_relay.py`) | **11** | 0 / 0 / 0 | 13,00 s | [relay.xml](evidence/qa/relay.xml) |
| **Booking Consumer** | Integration (Messaging) | `consumer.xml` (`test_booking_consumer.py`) | **14** | 0 / 0 / 0 | 25,88 s | [consumer.xml](evidence/qa/consumer.xml) |
| **Stream Reliability (Retry/Reclaim/DLQ)** | Integration (Resilience) | `reliability.xml` (`test_stream_reliability.py`) | **19** | 0 / 0 / 0 | 21,51 s | [reliability.xml](evidence/qa/reliability.xml) |
| **Redis AOF Persistence** | Integration (Durability) | `persistence.xml` (`test_redis_persistence.py`) | **1** | 0 / 0 / 0 | 36,19 s | [persistence.xml](evidence/qa/persistence.xml) |

- **Tổng Pytest thực thi:** **345 lượt chạy / 341 testcase duy nhất** (4 ca unit `test_ai_moderation.py` chạy ở cả nhóm `unit` và `moderation`), **0 FAIL / 0 ERROR / 0 SKIP**.
- **Tổng API Client (Newman Core):** **2 lượt liên tiếp trên cùng DB** đều đạt **52/52 requests, 214/214 assertions PASS, 0 FAIL, 0 SKIP** — xác nhận bộ API Core không phụ thuộc trạng thái bẩn giữa các lần chạy liên tiếp. (Không cộng dồn số assertion Newman vào số testcase Pytest.)
- **Tổng hợp JSON:** [evidence/qa/results.json](evidence/qa/results.json).

---

## 3. Phân biệt kết quả baseline cũ vs bản tích hợp hiện tại (`4d18679`)

| Hạng mục | Baseline lịch sử (`Phase 6C`) | Baseline PR #25 (`3aba9e1` / `d85019e`) | Nghiệm thu tích hợp trước đó (`c59a772`, `AI-RECOMMENDATION-ACCEPTANCE.md`) | **Bản tích hợp hiện tại (`4d18679`, đợt chạy 15/12/2026)** |
| --- | --- | --- | --- | --- |
| Số public OpenAPI operations | 15 | 15 | 16 (thêm `recommendHotels`) | **16 public + 2 internal** (PASS validator) |
| Pytest duy nhất (tự động) | 238 (lịch sử) | 285 (179 unit + 106 Docker) | 317 (gồm 3 ca Recommendation Gateway Đà Nẵng) | **341** (223 unit + 113 Docker + 5 perf-helpers; 0 FAIL/SKIP) |
| `core.xml` (Gateway HTTP/SQL) | 16–22 | 22 | 29 (thêm ca deadlock/concurrency Booking PR #23) | **29** (PASS 100%) |
| Newman Core qua Gateway | 214 assertions (lịch sử) | 2 × 52 req / 214 assertions | Chưa chạy lại ở `c59a772` | **2 × 52 req / 214 assertions PASS** trên `4d18679` |
| Host unit coverage — `review-service/app` | Chưa đo | 98,13% line / 87,50% branch | Chưa đo | **98,13% line / 87,50% branch** (105/107; 21/24) |
| Host unit coverage — `ai-service/app` | Chưa đo | 77,38% line / 68,72% branch | Chưa đo | **83,16% line / 74,22% branch** (1269/1526; 429/578) |

Điểm thay đổi nổi bật từ `3aba9e1` lên `4d18679`:
1. Tăng **+56 testcase duy nhất** so với PR #25 nhờ hợp nhất các bài test mới của **AI Resilience** (fault injection/retry/deadline), **Booking Concurrency** (deadlock/contention), **AI Recommendation Engine** (unit + HTTP contract) và **Performance Helpers**.
2. Coverage nhánh của `services/ai-service/app` tăng từ **68,72% → 74,22%** và statement coverage tăng từ **77,38% → 83,16%** (trong đó `routes.py` đạt **90%**, `recommendation_service.py` đạt **93%**, `nearby_service.py` đạt **94%**, `gemini_live.py` tăng từ **15% → 84%** nhờ test fault-injection/retry).

---

## 4. Độ phủ mã nguồn (Coverage) và những phần CHƯA được kiểm thử

### 4.1. Độ phủ đã đo (`pytest-cov --cov-branch`, 223 unit tests trên host)

Nguồn: [evidence/qa/coverage.json](evidence/qa/coverage.json).

| Phạm vi đo | Line / Statement Coverage | Branch Coverage | Ghi chú nổi bật |
| --- | ---: | ---: | --- |
| `services/review-service/app` | 105 / 107 (**98,13%**) | 21 / 24 (**87,50%**) | `routes.py` đạt 100%, `events.py` 94%, `hotel_client.py` 92%. |
| `services/ai-service/app` | 1269 / 1526 (**83,16%**) | 429 / 578 (**74,22%**) | `routes.py` 90%, `recommendation_service.py` 93%, `nearby_service.py` 94%, `search_service.py` 87%, `gemini_live.py` 84%. |

### 4.2. Các phần CHƯA được đo coverage hoặc chưa nằm trong đợt chạy tự động này

Nguyên tắc báo cáo: **PASS 100% không đồng nghĩa với 100% coverage và không che giấu khoảng trống kiểm thử.**

1. **Không đo coverage cho code chạy bên trong Docker:** `auth-service`, `hotel-service`, `booking-service`, `services/shared`, `infra/db/migrate.py` và cấu hình Nginx Gateway được kiểm chứng hành vi qua integration/Newman/smoke chứ không có số liệu coverage host.
2. **2 module 0% trong phép đo host unit:** `services/ai-service/app/workers/moderation_worker.py` (40 statements) và `services/ai-service/app/adapters/gemini_moderation_live.py` (65 statements) không chạy trong unit host; hành vi `moderation_worker` được kiểm chứng E2E trong suite Docker `moderation` (6 ca E2E PASS).
3. **Collection Newman Core chỉ phủ 11/16 public operations Core** (Auth, Hotels, Rooms, Bookings): 5 endpoint còn lại (`POST /reviews`, `GET /hotels/{id}/reviews`, `POST /ai/searches`, `GET /hotels/{id}/nearby-places`, `POST /ai/recommendations`) được kiểm thử bằng Pytest (`test_review_api.py`, `test_search_nearby_api.py`, `test_ai_recommendations.py`, `test_recommendation_gateway.py`).
4. **`tests/test_recommendation_gateway.py` (3 ca E2E qua Gateway với snapshot Đà Nẵng):** Suite này yêu cầu riêng `compose.recommendation.yaml` và tên project `hotelgenie-geo-recommendation`; đã được xác nhận 3/3 PASS trong [AI-RECOMMENDATION-ACCEPTANCE.md](../../AI-RECOMMENDATION-ACCEPTANCE.md) (baseline `c59a772`) và không thay đổi code Recommendation từ `c59a772` tới `4d18679`.
5. **External Live Providers & Frontend UI:** Đợt chạy này dùng `AI_PROVIDER=fake` và `PLACES_PROVIDER=seed` để đảm bảo tính tất định/offline; live Gemini đã có bằng chứng riêng trong `W15-INTEGRATION-ACCEPTANCE.md` (4/5 thành công, 1 lỗi 503 khi hết retry). Frontend React chưa nằm trong nhánh tích hợp `integration/w15-product` nên chưa có kiểm thử UI end-to-end trong báo cáo này.

---

## 5. Lệnh tái hiện từ repository root (Windows PowerShell)

```powershell
# 1. Cài đặt phụ thuộc Python (khuyến nghị Python 3.12 giống CI nếu tạo venv mới)
.\.venv\Scripts\python.exe -m pip install -r tests/week15-requirements.txt -r tests/performance/requirements.txt

# 2. Demo ngắn offline (không cần Docker hoặc API ngoài): contracts + generator + 223 unit + coverage
& ./scripts/run-week15-tests.ps1 -Suite demo

# 3. Chạy đầy đủ 8 nhóm suite + 2 lượt Newman Core trên stack Docker cô lập
& ./scripts/run-week15-tests.ps1 -Suite all -Port 18120

# 4. Chạy 5 unit test helper của bộ Performance
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/performance/test_perf_helpers.py
```
