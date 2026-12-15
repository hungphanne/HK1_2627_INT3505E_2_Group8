# TV2 — Functional Testing & Coverage (Bàn giao Tuần 15)

## Thông tin bàn giao

- **Thành viên / vai trò:** Bạch Mai Phương (`24021599`) — TV2 (Automated Testing & Coverage); người nhận bàn giao: Nguyễn Phan Hùng (TV1).
- **Baseline SHA / final SHA:** Baseline `3aba9e168e4300c3f710efef79f593731606b2fc` (`project`, PR #21); final SHA chưa có (working tree chưa commit/push).
- **Branch / PR:** Nhánh `feat/w15-qa`; PR chưa mở. Thay đổi và evidence được chạy trên working tree sau baseline, không gán kết quả working tree cho nguyên trạng baseline.
- **Việc đã làm:**
  - Kiểm kê toàn bộ 13 file Pytest trong `tests/`, `tests/smoke.py` (CI verify), Newman Core (`tests/postman/`), Node generator tests và contract validator (`docs/contracts/validate_contracts.py`); xác minh trạng thái nhãn `Phase 7A`/`Phase 6C`.
  - Tái hiện và sửa lỗi Postman Runner từ nguồn `tests/postman/generate-collection.cjs` (gỡ script chung cấp collection, nhúng script tự chứa vào từng request), sinh lại `hotelgenie-core.postman_collection.json`, bổ sung test regression và xác nhận 214 assertions PASS trên cả Newman và Postman Desktop.
  - Chạy đầy đủ regression toàn bộ 8 nhóm suite trên stack disposable qua `scripts/run-week15-tests.ps1 -Suite all` (run-id `b10678a0f9`) và chạy lại `-Suite demo` (run-id `2ae2afd8b0`) sau khi bổ sung thêm 12 ca HTTP cho AI Search.
  - Bổ sung 22 testcase còn thiếu (không viết trùng test đã có): 2 ca biên Review, 18 ca AI Search (6 ca biên filter giá + 12 ca HTTP validation/boundary/error mapping), 2 ca biên radius Nearby.
  - Đo line/branch coverage trên host bằng `pytest-cov` cho `services/review-service/app` và `services/ai-service/app`; ghi rõ phạm vi đo và phần không đo được.
  - Chuẩn hóa lệnh và script PowerShell (`scripts/run-week15-tests.ps1`) + `tests/week15-requirements.txt`, gồm lệnh demo ngắn không cần Docker/API ngoài và bảo toàn toàn bộ CI gates trong `.github/workflows/ci.yml`.
- **Việc chưa xong / blocker:**
  - Chưa commit/push nhánh `feat/w15-qa`, chưa mở PR và chưa chạy lại CI trên GitHub Actions (Python 3.12).
  - Chưa trực tiếp hướng dẫn TV1 chạy thử lệnh demo/full trên máy bảo vệ và chưa có xác nhận nghiệm thu từ TV1.
  - Sau khi thêm 12 ca unit AI Search và sửa thông báo thiếu `.venv` trong `run-week15-tests.ps1`, chỉ chạy lại `-Suite demo` (`2ae2afd8b0`) và `npm run check`; các suite Docker/Newman (`b10678a0f9`) chưa chạy lại vì toàn bộ file integration test và `hotelgenie-core.postman_collection.json` không đổi (CI khi mở PR sẽ chạy lại đầy đủ trên Python 3.12).
  - Không tìm thấy nhãn `Phase 7A`/`Phase 6C` trong tài liệu/source ở baseline `3aba9e1` (`docs/week14/WP1-PROGRESS.md` chỉ ghi tới `6A.1 · Booking pagination` và nhắc `READY cho Phase 6B`). Chưa đủ bằng chứng xác nhận nghiệm thu Phase 7A; số 238 Pytest và 214 Newman trong tài liệu phân công là evidence lịch sử, không phải kết quả mới.

## File và hàm quan trọng

| Đường dẫn | Hàm / thành phần chính | Vai trò & giải thích |
| --- | --- | --- |
| `scripts/run-week15-tests.ps1` | `Invoke-Pytest`, `Invoke-StackSuite` | Runner chuẩn hóa trên Windows PowerShell: chuyển working directory về root, cô lập ENV/port/Compose project theo `run-id`, fail ngay nếu có test `skipped`, dọn container/network bằng `down` không xóa volume, lưu ENV riêng ngoài repo. |
| `tests/week15-requirements.txt` | Danh sách phụ thuộc Python | Kế thừa `tests/review-requirements.txt` (bao gồm contract validator, `pytest`, `redis`, `SQLAlchemy`, `psycopg`, `Flask`, `PyJWT`, `jsonschema`) và bổ sung `pytest-cov>=7,<8`. |
| `tests/postman/generate-collection.cjs` | `add`, `buildCommonChecks` | Nguồn sinh bộ Postman Core (52 requests, 7 folders) từ `docs/contracts/openapi-public.yaml`. Gộp expectation/schema vào 1 Post-response script tự chứa cho từng request thay vì script cấp collection. |
| `tests/postman/hotelgenie-core.postman_collection.json` | 52 requests / 214 assertions | Collection sinh tự động từ `generate-collection.cjs`; đạt 214 PASS trên cả Newman và Postman Desktop. |
| `tests/postman/generate-collection.test.cjs` | `each request has one self-contained post-response script`, LF/CRLF checks | Kiểm tra regression generator: không còn `collection.event`, đủ 52 requests, đúng 1 Post-response/request, có `jsonSchema`, parse hợp lệ qua `node:vm`, ổn định với LF/CRLF. |
| `tests/postman/README.md` | Mục `Bảo trì` | Cập nhật cơ chế script tự chứa, lệnh kiểm tra `node --test` và liên kết báo cáo TV2. |
| `tests/test_review_service.py` | `test_review_content_accepts_contract_boundaries` | Bổ sung 2 ca biên hợp lệ `content` độ dài 1 và 3000 ký tự, xác nhận ghi đồng thời `Review` và `Outbox`. |
| `tests/test_ai_search.py` | `test_ai_price_filters_reject_non_integer_and_negative_values`, `_create_search_test_app`, `test_search_route_rejects_invalid_prompt_and_payload`, `test_search_route_accepts_prompt_at_max_length_boundary`, `test_search_route_maps_ai_and_dependency_errors`, `test_search_route_rejects_unsupported_ai_provider` | Bổ sung 6 ca biên filter giá (`min_price_vnd`/`max_price_vnd` nhận `True`, `-1`, `1.5`) và 12 ca HTTP route `POST /api/v1/ai/searches` (400/422 validation, biên 1000 ký tự, mapping lỗi 429 + `Retry-After: 5`, 504, 503, 502 và `AI_PROVIDER` không hợp lệ). |
| `tests/test_ai_nearby.py` | `test_http_api_accepts_radius_contract_boundaries` | Bổ sung 2 ca biên `radius_m` hợp lệ (100 và 5000) và kiểm tra response khớp OpenAPI `NearbyResponse`. |
| `docs/week15/evidence/*` | `results.json`, `*.xml`, `newman-*.json`, `coverage.json` | Bằng chứng JUnit, Newman metadata, branch coverage JSON và SHA-256 của các file source đã kiểm thử (không chứa secret). |

## Môi trường / dữ liệu / provider

- **Hệ điều hành & runtime local:** Windows PowerShell 5.1, host Python `3.14.10` trong `.venv`, Node `>=20` và `npm`. CI khai báo Python `3.12` (`.github/workflows/ci.yml`); không coi kết quả host Python 3.14 là chứng nhận Python 3.12 cho đến khi CI chạy trên PR.
- **Stack tích hợp disposable:** Docker Desktop (Linux containers, Compose v2) với PostgreSQL 16, Redis 7, Nginx Gateway và 5 service Flask qua loopback `127.0.0.1:<Port>`.
- **Dữ liệu & provider:** `DEMO_SEED=1`, `AI_PROVIDER=fake`, `PLACES_PROVIDER=seed`. Unit tests giả lập dependency; không gọi Gemini hay OSM live trong demo và full regression.
- **Kiểm kê toàn bộ suite hiện có:** 13 file Pytest (`test_review_service.py`, `test_ai_search.py`, `test_ai_nearby.py`, `test_ai_moderation.py`, `test_core_api.py`, `test_review_api.py`, `test_search_nearby_api.py`, `test_review_moderation_integration.py`, `test_redis_streams.py`, `test_outbox_relay.py`, `test_booking_consumer.py`, `test_stream_reliability.py`, `test_redis_persistence.py`), `tests/smoke.py` (được CI job `verify` chạy 2 lần trước và sau `migrate` để kiểm tra `/healthz`, 15 public routes, chặn `/internal/*`, 5 `service_probe.py` và migration ledger), Newman Core (`tests/postman/`), Node generator tests (`generate-collection.test.cjs`) và contract validator (`docs/contracts/validate_contracts.py`).

## Lệnh chạy từ repository root (đã thử)

Yêu cầu: Docker Desktop Linux containers/Compose v2 (chỉ cần cho các suite tích hợp), Python tương thích dependencies (khuyến nghị Python 3.12 giống CI khi tạo môi trường mới), Node `>=20` và `npm`.

```powershell
# Tạo venv nếu chưa có: py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r tests/week15-requirements.txt

# Demo ngắn: không cần Docker hoặc API ngoài; đã diễn tập PASS (179 unit + 4 Node + contracts).
& ./scripts/run-week15-tests.ps1 -Suite demo

# Full suite: chạy tuần tự toàn bộ 8 nhóm, project/port/ENV mới cho từng suite.
& ./scripts/run-week15-tests.ps1 -Suite all

# Chạy lẻ từng nhóm: unit/core/moderation/foundation/relay/consumer/reliability/persistence.
& ./scripts/run-week15-tests.ps1 -Suite core -Port 18100

# Xác minh collection Postman khớp generator (không cần Docker).
npm --prefix tests/postman run check
```

Working directory được script chuyển về root và khôi phục khi xong. Mặc định report lưu ở `%LOCALAPPDATA%/HotelGenie/week15-reports/<run-id>` (`-ReportRoot` đổi nơi lưu). `-Port` chọn cổng Gateway trống; PostgreSQL/Redis dùng hai cổng kế tiếp (`Port+1`, `Port+2`). Không chạy đồng thời hai lần nghiệm thu trùng cổng.

Script xóa ảnh hưởng của ENV test/Compose/worker cũ trong phạm vi process rồi khôi phục sau khi chạy; Compose project luôn dùng tiền tố `hotelgenie-phase2-` kèm `run-id` mới. Mọi suite có `SKIP` hoặc exit code khác 0 đều làm runner thất bại. Khối `finally` dọn container/network bằng `down` và **không xóa volume**; file ENV lưu riêng ngoài repo (chứa secrets, không đưa vào evidence công khai) để vẫn truy cập được volume nếu cần điều tra. Chỉ xóa volume sau khi xác minh đúng project test; không dùng `docker volume prune` toàn cục.

Core chạy ba file HTTP/SQL và Newman hai lượt liên tiếp trên cùng DB để phát hiện phụ thuộc dữ liệu cũ (lưu ý `-Suite core` gọi `npm ci` trong `tests/postman` nên cần mạng hoặc npm cache sẵn). Messaging/Moderation chạy database riêng; worker chỉ bật tại thời điểm test yêu cầu. Reliability dùng retry/timeout nhanh đúng cấu hình CI. Persistence tự chạy `down/up` để kiểm tra cùng named volume.

## Kết quả thực tế PASS/FAIL/SKIP

- **Lần chạy full local (`run-week15-tests.ps1 -Suite all`, run-id `b10678a0f9`):** PASS toàn bộ 8 nhóm (**277 lượt Pytest / 273 testcase duy nhất, 0 FAIL/ERROR/SKIP**), 2 lượt Newman (**52 requests, 214 assertions/lượt, 0 FAIL/SKIP**), 4 Node generator tests PASS, Contract validator PASS. Container/network của từng project đã được dọn, volume không bị xóa.
- **Lần chạy lại demo/unit sau khi bổ sung 12 ca HTTP AI Search (`run-week15-tests.ps1 -Suite demo`, run-id `2ae2afd8b0`):** PASS toàn bộ (**179 Pytest unit tests, 0 FAIL/ERROR/SKIP**, 4 Node generator tests PASS, Contract validator PASS, `npm --prefix tests/postman run check` PASS). Toàn bộ file integration test và `hotelgenie-core.postman_collection.json` không thay đổi giữa hai lần chạy.
- **Tổng hợp kết hợp hai lần chạy (8 nhóm, không cộng dồn Newman assertions vào số testcase Pytest):** **289 lượt Pytest, 285 testcase duy nhất, 0 FAIL/ERROR/SKIP** (chênh lệch 4 do `test_ai_moderation.py` chạy ở cả nhóm `unit` và `moderation`).

Chi tiết JUnit, metadata Newman, coverage và SHA-256 của từng file source nằm trong [results.json](evidence/results.json):

| Nhóm qua runner | Run ID | Testcase chạy | FAIL/ERROR/SKIP | Thời gian JUnit |
| --- | --- | ---: | --- | ---: |
| `unit` (Review/Search/Nearby/Moderation) | `2ae2afd8b0` | 179 | 0/0/0 | 15,919 s |
| `core` (Core/Review/Search-Nearby Gateway) | `b10678a0f9` | 22 | 0/0/0 | 99,259 s |
| `moderation` (4 unit + 6 E2E) | `b10678a0f9` | 10 | 0/0/0 | 124,286 s |
| `foundation` | `b10678a0f9` | 33 | 0/0/0 | 1,665 s |
| `relay` | `b10678a0f9` | 11 | 0/0/0 | 17,462 s |
| `consumer` | `b10678a0f9` | 14 | 0/0/0 | 39,724 s |
| `reliability` | `b10678a0f9` | 19 | 0/0/0 | 29,287 s |
| `persistence` | `b10678a0f9` | 1 | 0/0/0 | 50,211 s |

Các thời gian trên chỉ tính phần thực thi test trong JUnit, không gồm build/startup/cleanup hay Newman; không suy ra hiệu năng production từ runtime của suite chức năng.

Bảng chi tiết theo từng suite và lịch sử kiểm chứng (phân biệt rõ lần người chạy xác nhận và lần agent chạy):

| Suite | Testcase/Assertion | Kết quả đã quan sát |
| --- | ---: | --- |
| Review unit, gồm 2 ca mới | 32 | PASS trong demo (`2ae2afd8b0`) |
| AI Search unit, gồm 18 ca mới | 38 | PASS trong demo (`2ae2afd8b0`) |
| Nearby unit/API giả lập, gồm 2 ca mới | 105 | PASS trong demo (`2ae2afd8b0`) |
| Moderation unit | 4 | PASS trong demo (`2ae2afd8b0`); lượt riêng 4 PASS/4,20 s |
| Core + Review + Search/Nearby Gateway | 22 | PASS trong `b10678a0f9` (99,26 s); lượt người chạy xác nhận trước đó PASS/99,03 s |
| Moderation integration | 6 | PASS trong `b10678a0f9`; lượt người chạy xác nhận trước đó PASS/142,89 s |
| Redis Foundation | 33 | PASS trong `b10678a0f9`; lượt người chạy xác nhận PASS/2,58 s |
| Outbox Relay | 11 | PASS trong `b10678a0f9`; lượt người chạy xác nhận PASS/30,09 s |
| Booking Consumer | 14 | Lượt lịch sử `b12d0ae3`: **9 PASS / 5 FAIL**; lượt mới `45b10081`: 14 PASS/51,44 s; `b10678a0f9`: 14 PASS/39,72 s |
| Reliability | 19 | PASS trong `b10678a0f9` (29,29 s); lượt lẻ trước đó PASS/31,14 s |
| Persistence | 1 | PASS trong `b10678a0f9` (50,21 s); lượt lẻ trước đó PASS/47,97 s |
| Generator regression | 4 Node tests | PASS (`2ae2afd8b0`), gồm LF/CRLF và script tự chứa |
| Newman Core sau sửa | 52 requests, 214 assertions × 2 lượt | PASS trong `b10678a0f9` (8,41 s và 6,94 s); lượt người chạy xác nhận PASS/7,9 s |
| Postman Desktop sau sửa | 214 assertions | Người chạy xác nhận PASS; không có screenshot 214 assertion lưu trong repo |
| Contract validator | Public 15 operations + internal 2 | PASS (`2ae2afd8b0`); schema và example events PASS |
| `tests/smoke.py` | Smoke 15 public + chặn internal + 5 probes + migration ledger | Chạy bởi CI job `verify` (chưa chạy lại trên nhánh này; chưa gọi trong `run-week15-tests.ps1`) |

## Lỗi và thay đổi

### Postman Runner

1. **Môi trường & phạm vi biến (`base_url`, `collectionVariables` vs Environment):** Lượt đầu chọn `Environment: none`, request đi vào collection variable mặc định `http://127.0.0.1:8080` không có response vì Gateway test thực tế ở `18084`. Chọn environment và cấu hình đúng `base_url` là điều kiện bắt buộc nhưng không tự giải quyết lỗi script tiếp theo.
2. **Tái hiện lỗi script, thứ tự request và chuỗi lỗi dừng sớm / `Invalid UUID`:** Sau khi chọn đúng environment, request đăng ký trả 201 nhưng Post-response cấp collection báo `SyntaxError: missing ) after argument list` và 0 assertion. Khi script của một request đầu chuỗi không chạy được (ví dụ không lưu `access_token`, `hotel_id`, `room_id`, `booking_id` vào `pm.collectionVariables`), các request phụ thuộc phía sau trong thứ tự 7 folder nhận giá trị rỗng `""` nên bị lỗi dây chuyền (`401`, `404` hoặc `400 Invalid UUID`) hoặc Runner dừng sớm nếu bật tùy chọn dừng khi lỗi. Các script cũ vẫn parse được bằng Node và Newman vẫn PASS; không đủ bằng chứng khẳng định chính xác lỗi parser nội bộ của Postman Desktop.
3. **Cô lập nguyên nhân:** Vô hiệu hóa script cấp collection thì test riêng request PASS; rút gọn script chung chỉ giữ schema `User` thì 4 assertion PASS; bản probe ghép kiểm tra chung vào từng request đạt 214 PASS (một lượt tưởng probe lỗi đã được người chạy đính chính là import nhầm file và không dùng làm kết luận).
4. **Sửa từ nguồn generator:** Sửa [generate-collection.cjs](../../tests/postman/generate-collection.cjs) và sinh lại [hotelgenie-core.postman_collection.json](../../tests/postman/hotelgenie-core.postman_collection.json): bỏ hoàn toàn `collection.event`, mỗi request có đúng một Post-response tự chứa expectation/schema của chính nó rồi đến kiểm tra nghiệp vụ (`put`/`get`/`read` trên `pm.collectionVariables`). Không sửa backend, không bỏ assertion, không thay OpenAPI. Collection sau sửa đạt 214 PASS trên cả Postman Desktop và Newman. File `hotelgenie.postman_environment.json` giữ mặc định `8080` cho development; khi import chạy test phải chỉnh `base_url` theo cổng stack test.
5. **Regression test generator:** [generate-collection.test.cjs](../../tests/postman/generate-collection.test.cjs) kiểm tra không còn `collection.event`, đủ 52 requests, đúng một Post-response/request, có schema assertion, parse hợp lệ qua `node:vm`, sinh ổn định với LF/CRLF. Test này không thay thế kiểm chứng thực tế trên Desktop.

### Booking Consumer timeout (lịch sử fail)

Lượt project `hotelgenie-phase2-consumer-b12d0ae3`: **9 PASS, 5 FAIL / 77,97 s**. Ca đầu timeout đợi log ACK; các ca sau gặp `NOGROUP`. Log worker lần đầu ghi nhận `started`/`stopped` sát nhau trước khi ACK; worker ở ca sau ACK được. Thời điểm kiểm tra có 37 container test cùng chạy trong khi Docker chỉ được cấp khoảng 3,77 GiB RAM. Sau khi dừng các stack đã xong và tạo project mới `hotelgenie-phase2-consumer-45b10081`, giữ nguyên code và timeout: **14 PASS / 51,44 s** (và lặp lại **14 PASS / 39,72 s** trong `b10678a0f9`). Đây là tương quan với tải/startup, chưa kết luận một nguyên nhân duy nhất. Không giấu lượt fail, không tự ý tăng timeout để ép PASS.

### Test mới đã bổ sung

- **Review (`tests/test_review_service.py`, +2 ca):** chấp nhận `content` đúng cận hợp lệ 1 và 3000 ký tự; xác nhận giữ nguyên nội dung và ghi đồng thời `Review`/`Outbox`. Ca 3001 đã có sẵn nên không viết lại.
- **AI Search (`tests/test_ai_search.py`, +18 ca):**
  - 6 ca unit từ chối boolean (`True`), số âm (`-1`) và số thập phân (`1.5`) ở cả `min_price_vnd` và `max_price_vnd` theo oracle `AIProviderResponseError`.
  - 12 ca HTTP route `POST /api/v1/ai/searches`: 5 ca validation input (`{}`, `prompt` toàn khoảng trắng, `prompt` sai kiểu, thừa trường body → `400 INVALID_REQUEST`; `prompt` dài 1001 ký tự → `422 VALIDATION_ERROR`), 1 ca biên hợp lệ `prompt` đúng 1000 ký tự (validate khớp OpenAPI `AISearchResponse`), 5 ca mapping lỗi dependency/AI (`429 AI_RATE_LIMITED` kèm header `Retry-After: 5`, `504 AI_PROVIDER_TIMEOUT`, `503 AI_PROVIDER_UNAVAILABLE`, `502 AI_PROVIDER_ERROR`, `503 DEPENDENCY_UNAVAILABLE`) và 1 ca `AI_PROVIDER` không hỗ trợ (`503 AI_PROVIDER_UNAVAILABLE`).
- **Nearby (`tests/test_ai_nearby.py`, +2 ca):** chấp nhận `radius_m` đúng cận 100 và 5000 và xác thực response theo OpenAPI `NearbyResponse` (cận sai 99/5001 đã có). Khi phát triển test, assertion ban đầu dùng nhầm trường `distance_m` không thuộc public response; đã sửa oracle theo schema, không thay backend.

## Coverage: phạm vi và giới hạn

Đo bằng `pytest-cov`/`coverage.py`, bật `--cov-branch`, chỉ trên `services/review-service/app` và `services/ai-service/app` qua 179 unit tests trên host (run-id `2ae2afd8b0`). Số liệu chi tiết trong [coverage.json](evidence/coverage.json):

| Service | Line/statement coverage | Branch coverage |
| --- | --- | --- |
| Review app (`services/review-service/app`) | 105/107 = **98,13%** | 21/24 = **87,50%** |
| AI app (`services/ai-service/app`) | 941/1216 = **77,38%** | 301/438 = **68,72%** |

Riêng `services/ai-service/app/api/routes.py` tăng từ 75% lên **88%** sau khi bổ sung 12 ca HTTP cho AI Search.

**Giới hạn phạm vi đo:** Không gọi đây là coverage toàn hệ thống hoặc coverage HTTP integration. Code chạy trong Docker, `auth-service`, `hotel-service`, `booking-service`, `services/shared`, Nginx Gateway và frontend không nằm trong phép đo này. `moderation_worker.py` (40 statements) và `gemini_moderation_live.py` (65 statements) có 0% trong phép đo host; suite E2E `moderation` kiểm tra hành vi worker trong Docker chứ không cộng vào `coverage.json` host. Không đồng nhất PASS 100% với code coverage 100%; không đặt threshold tùy ý hoặc sửa CI gate.

## Requirement/operation → test → kết quả

Các route public có tiền tố `/api/v1`; nhóm Core gồm 11 operation được Newman kiểm tra status, media type, OpenAPI schema và business assertions.

| Yêu cầu/endpoint | Test/Oracle | Kết quả |
| --- | --- | --- |
| `POST auth/register`, `POST auth/token`, `GET users/me` | `test_core_api.py::test_authentication`, `test_concurrent_duplicate_email`; Newman Authentication/Security | PASS |
| `GET hotels`, `GET hotels/{id}`, `GET hotels/{id}/rooms`, `GET rooms/{id}` | `test_catalog_and_filters`; Newman Hotels/Rooms, đối chiếu response trước | PASS |
| `POST bookings`, `GET bookings`, `GET bookings/{id}`, `PATCH bookings/{id}` | `test_gateway_end_to_end`, `test_booking_list_per_page`, concurrent booking, rollback; Newman Bookings/Validation/Business Rules | PASS |
| Internal room snapshot/availability | `test_internal_operations_and_dependency_failures`, gateway chặn `/internal/*` (`tests/smoke.py`, `test_core_api.py`) | PASS |
| `POST reviews` | `test_review_service.py` (gồm biên 1/3000), `test_review_api.py::test_review_auth_missing_hotel_and_input`; JWT owner, validation, transaction/outbox | PASS |
| `GET hotels/{id}/reviews` | `test_review_roundtrip_and_concurrent_replay`, `test_review_nonapproved_hidden_and_stale_ignored`; chỉ `approved` công khai, chống `OFFSET` overflow | PASS |
| `POST ai/searches` | `test_ai_search.py` (eval, filter validation, HTTP 400/422/429/502/503/504, biên 1000 ký tự), `test_search_nearby_api.py` | PASS |
| `GET hotels/{id}/nearby-places` | `test_ai_nearby.py` (whitelist, biên radius 100/5000, schema, fallback/errors), `test_nearby_seed_response_and_errors` | PASS |
| Review submitted → moderated | `test_ai_moderation.py`, `test_review_moderation_integration.py`; event/schema, audit, trạng thái, replay và rollback | PASS |
| Redis transport, outbox, audit, recovery, persistence | Foundation/Relay/Consumer/Reliability/Persistence; ACK, PEL, UUID dedupe, PostgreSQL commit, DLQ, same-volume recreation | PASS (có lịch sử Consumer FAIL đã ghi rõ) |

## Evidence

- Tổng hợp kết quả, run-id và SHA-256 của các file source: `docs/week15/evidence/results.json`.
- JUnit XML của 8 nhóm: `docs/week15/evidence/unit.xml` (`2ae2afd8b0`), `core.xml`, `moderation.xml`, `foundation.xml`, `relay.xml`, `consumer.xml`, `reliability.xml`, `persistence.xml` (`b10678a0f9`).
- Metadata Newman 2 lượt liên tiếp: `docs/week15/evidence/newman-1.json`, `docs/week15/evidence/newman-2.json` (`b10678a0f9`).
- Báo cáo coverage chi tiết theo file/nhánh: `docs/week15/evidence/coverage.json` (`2ae2afd8b0`).

## Hạn chế / khuyến nghị

- Môi trường chạy local dùng Python `3.14.10`, khác Python `3.12` của CI; cần xem kết quả GitHub Actions trên PR là nguồn xác nhận Python 3.12 và `tests/smoke.py`.
- Không lưu screenshot 214 PASS của Postman Desktop trong repo; khuyến nghị TV1 hoặc TV2 chụp màn hình kết quả Runner khi tổng duyệt nếu cần chèn vào slide.
- Coverage host chỉ đo `review-service` và `ai-service`; nếu cần coverage của `auth`/`hotel`/`booking` trong tương lai phải instrument bên trong container hoặc tách service-level unit tests.
- `-Suite core` gọi `npm ci` trong `tests/postman` nên cần kết nối mạng hoặc npm cache sẵn ở lần đầu chạy trên máy bảo vệ.
- Frontend, kiểm thử hiệu năng (TV3) và đánh giá bảo mật chuyên sâu (TV4) không thuộc phạm vi báo cáo functional TV2 này.

## Kế hoạch tiếp theo / người chịu trách nhiệm

1. **TV2 (Bạch Mai Phương):** Commit, push nhánh `feat/w15-qa`, mở PR vào `project`, theo dõi CI (Python 3.12) xanh, cập nhật `final SHA` và link PR vào báo cáo này.
2. **TV2 + TV1 (Nguyễn Phan Hùng):** TV2 trực tiếp hướng dẫn TV1 chạy `& ./scripts/run-week15-tests.ps1 -Suite demo` và giải thích cấu trúc test, coverage, Postman generator và 5 câu hỏi bảo vệ; TV1 tự chạy lại trên máy bảo vệ rồi xác nhận nghiệm thu.
3. **TV1 (sau khi merge toàn bộ PR TV2–TV5):** Chạy regression tổng hợp trên SHA tích hợp cuối trước khi tạo tag/release.

## 5 câu hỏi bảo vệ

1. **Test oracle là gì?** — Là nguồn xác định expected result thay vì chỉ kiểm tra HTTP 200. Ở HotelGenie, generator lấy response schema trực tiếp từ OpenAPI; Core còn đối chiếu snapshot phòng, quyền sở hữu user, idempotency và chống overlap; AI Search kiểm tra mã lỗi Problem + `Retry-After` + OpenAPI schema; Nearby chặn ID ngoài whitelist. — **Bằng chứng:** `tests/postman/generate-collection.cjs`, `tests/test_core_api.py`, `tests/test_ai_search.py`, `tests/test_ai_nearby.py`.
2. **214 assertions khác 52 requests thế nào?** — Một request có nhiều assertion: HTTP status, Content-Type, JSON Schema từ OpenAPI, Problem fields/request ID và các kiểm tra nghiệp vụ riêng. Sau khi gộp script cấp collection vào từng request, collection có đúng 52 Post-response scripts nhưng vẫn giữ nguyên 214 assertions. — **Bằng chứng:** `docs/week15/evidence/newman-1.json`, `tests/postman/generate-collection.cjs`, `tests/postman/generate-collection.test.cjs`.
3. **Vì sao test PASS 100% không đồng nghĩa với coverage 100%?** — PASS chỉ chứng minh các ca đã viết khớp oracle; coverage đo số statements/branches thực sự được thực thi trong phạm vi có instrument. Ví dụ `unit` PASS 179/179 nhưng `ai-service/app` đạt 77,38% line / 68,72% branch vì `moderation_worker.py` và `gemini_moderation_live.py` không chạy trong unit host (được kiểm tra hành vi riêng bằng Docker E2E). — **Bằng chứng:** `docs/week15/evidence/coverage.json`, `scripts/run-week15-tests.ps1`.
4. **Làm sao biết việc sửa lỗi Postman Runner không làm mất regression?** — Giữ nguyên toàn bộ kiểm tra status, Content-Type, OpenAPI JSON Schema và nghiệp vụ (vẫn 214 assertions), thêm test tự động kiểm tra 52 requests có đúng 1 script tự chứa parse hợp lệ và tương thích LF/CRLF, đồng thời chạy lại đạt 214 PASS trên cả Newman (2 lượt liên tiếp) và Postman Desktop. Chưa suy diễn nguyên nhân parser nội bộ của Desktop khi chưa có bằng chứng. — **Bằng chứng:** `tests/postman/generate-collection.test.cjs`, `docs/week15/evidence/newman-1.json`, `newman-2.json`.
5. **Vì sao cần disposable stack và chạy các suite tuần tự?** — Các suite tích hợp có ca dừng Redis/PostgreSQL đột ngột, thao tác pending/retry/DLQ và tái tạo Compose container để kiểm tra volume persistence; fixture yêu cầu dữ liệu sạch và tiền tố project `hotelgenie-phase2-*`. Thực tế khi nhiều stack chạy song song trong RAM hạn chế đã xuất hiện timeout ở Booking Consumer. Runner tạo `run-id`, port và ENV riêng, chạy tuần tự, dọn container/network nhưng không xóa volume và không chạm stack demo. — **Bằng chứng:** `tests/test_stream_reliability.py`, `tests/test_redis_persistence.py`, `scripts/run-week15-tests.ps1`, `docs/week15/evidence/results.json`.

## Xác nhận

- [x] Đã tự chạy lại lệnh bàn giao (`-Suite demo` / `2ae2afd8b0`, `-Suite all` / `b10678a0f9`, `npm --prefix tests/postman run check`).
- [ ] Đã hướng dẫn TV1 chạy và giải thích (chờ phiên bàn giao trực tiếp với TV1 trên máy bảo vệ).
- [x] Evidence không chứa thông tin nhạy cảm (không có JWT, password, API key hoặc file `.env`).
- [x] Phân biệt rõ kết quả thực tế, đề xuất và hạn chế.
