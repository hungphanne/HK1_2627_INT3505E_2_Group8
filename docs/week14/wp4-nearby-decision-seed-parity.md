# WP4 · Nearby Places — Decision Note, Seed Canonical, FR-PLACE-04 & Contract Parity

**Nhánh:** `feat/ai-nearby-wp4` (tách từ `origin/feat/ai-nearby` để giữ nguyên nhánh owner `feat/ai-nearby`) · **Đích PR:** `project` (dự kiến rebase lại trên tip `project` ngay sau khi WP3 `feat/ai-search` được ghép)  
**Cơ sở nhánh:** `origin/feat/ai-nearby` (`ceaf1d8`), tách từ `origin/project` (`837095b`).  
**Trạng thái các quyết định mở:** Các đề xuất kỹ thuật bên dưới (OSM Overpass live provider, chọn `docs/data-design/places_seed.json` làm seed canonical, đề xuất bổ sung ví dụ/giới hạn toạ độ trong OpenAPI) **đang chờ lead / owner xác nhận — không tự coi là đã duyệt**.

---

## 1. Phạm vi triển khai và file dùng chung cần đồng review

### 1.1. File thuộc phạm vi WP4
- `services/ai-service/app/geo.py` — hàm tính khoảng cách Haversine (có chặn lỗi làm tròn dấu phẩy động), chuẩn hóa timeout hữu hạn/dương (`validate_timeout_seconds` chặn `NaN`, `Infinity`, `-Infinity`, `<= 0`, `bool`) và định dạng diễn giải khoảng cách tiếng Việt xác định.
- `services/ai-service/app/adapters/places_seed.py` — `SeedPlacesProvider` đọc từ nguồn seed canonical, lọc theo bán kính/category, kiểm tra tọa độ và chống trùng `provider_id`.
- `services/ai-service/app/adapters/places_osm.py` — `OsmPlacesProvider` gọi Overpass API (`node["name"]`), validate timeout hữu hạn/dương, phân loại `food|transport|entertainment`, ánh xạ lỗi HTTP `429`/`504`/`5xx`, `socket.timeout`, `URLError`, `HTTPException`, `OSError` và JSON lỗi sang `PlacesProviderError` để kích hoạt fallback.
- `services/ai-service/app/adapters/places_explainer_fake.py` & `services/ai-service/app/adapters/places_explainer_live.py` + `services/ai-service/app/prompts/nearby-explain-system-prompt.txt` — AI explainer mặc định cho `FR-PLACE-04` (`AI_PROVIDER=fake` chạy `FakePlacesExplainer` deterministic không cần API key; `AI_PROVIDER=gemini` chạy `LivePlacesExplainer` qua Gemini REST API với timeout hữu hạn/dương và prompt chống suy diễn).
- `services/ai-service/app/services/nearby_service.py` — điều phối lấy tọa độ từ `Hotel Service`, kiểm tra geo/category/radius/dedupe ở tầng service, xử lý fallback sang seed khi live lỗi/timeout/quota (không fallback khi live trả danh sách rỗng hợp lệ), cơ chế `rank_and_explain_places` và bộ lọc `verify_grounded_explanation` bảo đảm lời giải thích không chứa thông tin chưa được xác minh từ dữ liệu nguồn.
- `tests/test_ai_nearby.py` & `tests/nearby-requirements.txt` — bộ kiểm thử unit, adapter OSM, AI explainer fake/live, chặn thông tin chưa xác minh, kiểm tra timeout `NaN`/`Infinity`, `HttpHotelClient`, HTTP API (`200`/`400`/`404`/`429`/`503`/fallback) và đối chiếu schema OpenAPI.
- `scripts/demo_nearby_replay.py` — script tái lập demo offline bằng seed, fallback lỗi/timeout/quota và thử nghiệm OSM live có lọc log (không lộ secret).
- `docs/contracts/examples/nearby-places-*.json` — 5 file ví dụ JSON đã được kiểm chứng khớp schema `NearbyResponse` và `Problem` trong `openapi-public.yaml`.
- `README.md`, `docs/week14/nearby-demo-runbook.md`, `docs/week14/wp4-nearby-decision-seed-parity.md`.

### 1.2. File AI/hạ tầng dùng chung cần đồng review WP3 / WP1
| File | Thay đổi trong nhánh WP4 (`feat/ai-nearby-wp4`) | Owner đồng review |
| --- | --- | --- |
| `.dockerignore` | Cho phép `!docs/data-design/places_seed.json` vào build context để `ai-service` đóng gói nguồn seed canonical | WP1 |
| `.github/workflows/ci.yml` | Cài `tests/nearby-requirements.txt` và chạy `python -B -m pytest -q -rA tests/test_ai_nearby.py` trực tiếp trong job `verify` | WP1 |
| `services/ai-service/Dockerfile` | Thêm `COPY docs/data-design/places_seed.json ./app/data/places_seed.json` (tương tự cách `review-service/Dockerfile` đóng gói schema sự kiện) | WP3 + WP1 |
| `services/ai-service/app/api/routes.py` | Triển khai `get_nearby_places`, tích hợp AI explainer mặc định (`_get_places_explainer` theo `AI_PROVIDER=fake\|gemini`), validate timeout hữu hạn/dương (`NaN`/`Infinity`/`<=0`), cố định fallback khi `PLACES_PROVIDER=seed` không tự fallback lặp | WP3 |
| `services/ai-service/app/ports.py` | Khai báo exception & protocol `PlacesProvider`, `PlacesExplainer`, `HotelCatalogClient.get_hotel` | WP3 |
| `services/ai-service/app/adapters/__init__.py` | Export `FakePlacesExplainer`, `LivePlacesExplainer`, `OsmPlacesProvider`, `SeedPlacesProvider` | WP3 |
| `services/ai-service/app/services/__init__.py` | Export `get_nearby_places_for_hotel`, `rank_and_explain_places`, `verify_grounded_explanation` | WP3 |
| `services/ai-service/app/clients/hotel_client.py` | Bổ sung `get_hotel(hotel_id)` ánh xạ `404 NOT_FOUND` và `503 DEPENDENCY_UNAVAILABLE`, validate timeout hữu hạn/dương | WP3 |
| `.env.example`, `compose.yaml`, `scripts/init_local_env.py` | Đồng bộ sẵn biến AI (`AI_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `AI_REQUEST_TIMEOUT_SECONDS`) khớp WP3 và biến Nearby (`HOTEL_SERVICE_URL`, `PLACES_PROVIDER`, `PLACES_TIMEOUT_SECONDS`, `PLACES_SEED_PATH`) | WP3 + WP1 |
| `tests/smoke.py` | Cập nhật kỳ vọng `GET /api/v1/hotels/{id}/nearby-places` từ `501` → `200` | WP3 + WP1 |

---

## 2. Kế hoạch đồng bộ với AI Search (PR #14) và Redis Infrastructure (PR #16)

Tại thời điểm cập nhật (`09/12/2026`), `origin/project` vẫn ở `837095b`; **PR #15** (`feat/ai-nearby`) đã được đóng để lấy **PR #18** (`feat/ai-nearby-wp4`) làm PR Nearby chính thức; còn **PR #14** (`feat/ai-search`) và **PR #16** (`feat/week14-redis-integration`) đang ở trạng thái Open (chưa merge vào `project`). Nhánh `feat/ai-nearby-wp4` đã **đồng bộ trước** bộ biến `AI_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `AI_REQUEST_TIMEOUT_SECONDS` và `scripts/init_local_env.py` khớp WP3, đồng thời tách adapter Nearby explainer sang các file riêng (`places_explainer_fake.py`, `places_explainer_live.py`) để không xung đột với `gemini_fake.py`/`gemini_live.py` (#14) và `gemini_moderation_*.py` (#17).

Ngay khi PR #16 và PR #14 được merge vào `project`, nhánh `feat/ai-nearby-wp4` sẽ được rebase lên tip `project` theo bảng hợp nhất dưới đây:

| # | File cần đồng bộ | Nguồn liên quan | Cách hợp nhất dự kiến |
| --- | --- | --- | --- |
| 1 | `.env.example` | PR #14 + PR #16 | Giữ đủ biến Redis Streams (#16), biến AI Search (#14 — đã đồng bộ tên/mặc định) và biến Nearby (`PLACES_PROVIDER=seed`, `PLACES_TIMEOUT_SECONDS=5`). |
| 2 | `compose.yaml` | PR #14 + PR #16 | Giữ cấu hình Redis persistence/relay (#16) và giữ đủ cả biến AI + Nearby trong `services.ai-service.environment` không lặp `HOTEL_SERVICE_URL`. |
| 3 | `.dockerignore` | PR #16 | Giữ cả migration `004`/`005` + `!docs/contracts/events/*.schema.json` (#16) và `!docs/data-design/places_seed.json` (WP4). |
| 4 | `.github/workflows/ci.yml` | PR #16 | Giữ toàn bộ matrix Redis messaging (#16) và bước chạy `pytest -q -rA tests/test_ai_nearby.py` (WP4) trong job `verify`. |
| 5 | `services/ai-service/Dockerfile` | PR #16 + PR #17 | Giữ COPY event schemas/worker (nếu cần) cùng `COPY docs/data-design/places_seed.json ./app/data/places_seed.json`. |
| 6 | `services/ai-service/app/adapters/__init__.py` | PR #14 | Export hợp nhất `FakeGeminiAdapter`, `LiveGeminiAdapter`, `FakePlacesExplainer`, `LivePlacesExplainer`, `OsmPlacesProvider`, `SeedPlacesProvider`. |
| 7 | `services/ai-service/app/api/routes.py` | PR #14 | Giữ cả `search_hotels_natural_language` (#14) và `get_nearby_places` (#18) trong `OPERATIONS`; dùng chung `_get_hotel_client()`. |
| 8 | `services/ai-service/app/clients/hotel_client.py` | PR #14 | Giữ bản `HttpHotelClient` đủ 3 method (`get_hotel`, `list_hotels`, `list_hotel_rooms`) kèm `validate_timeout_seconds`. |
| 9 | `services/ai-service/app/ports.py` | PR #14 | Giữ toàn bộ exception/protocol AI (#14) + Places (`PlacesProvider*`, `PlacesProvider`, `PlacesExplainer`) và `HotelCatalogClient` đủ 3 method. |
| 10 | `services/ai-service/app/services/__init__.py` | PR #14 | Export hợp nhất Search + Nearby (`get_nearby_places_for_hotel`, `rank_and_explain_places`, `verify_grounded_explanation`). |
| 11 | `tests/smoke.py` | PR #14 + PR #16 | Giữ migration ledger mới của Redis (#16) cùng cả hai kỳ vọng AI: `("POST", "/api/v1/ai/searches", 400)` và `("GET", hotel + "/nearby-places", 200)`. |

Sau khi rebase lên tip đã có #16 và #14, bắt buộc chạy lại toàn bộ CI (`validate_contracts.py`, `test_ai_search.py`, `test_ai_nearby.py`, `test_core_api.py`, Redis suites và `tests/smoke.py`).

---

## 3. Chốt Seed Canonical (`docs/data-design/places_seed.json`)

### 3.1. Quyết định đề xuất (chờ lead xác nhận)
- **Nguồn duy nhất (Single Source of Truth):** `docs/data-design/places_seed.json`.
- **Xóa bản trùng:** Đã xóa `services/ai-service/app/data/places_seed.json` (trước đây giống hệt 100% về nội dung nhưng tạo nguy cơ lệch dữ liệu khi cập nhật).
- **Đóng gói container:** `services/ai-service/Dockerfile` sao chép trực tiếp `COPY docs/data-design/places_seed.json ./app/data/places_seed.json` lúc build image.
- **Thứ tự tìm file tại runtime (`_resolve_seed_path`):**
  1. Nếu `PLACES_SEED_PATH` (hoặc tham số `seed_path`) được cấu hình rõ ràng: chỉ dùng đường dẫn đó; thiếu file sẽ ném `PlacesProviderUnavailableError` (`503`) thay vì âm thầm che lỗi cấu hình.
  2. Nếu không đặt `PLACES_SEED_PATH`: đọc `./app/data/places_seed.json` (trong container), sau đó tự fallback sang `docs/data-design/places_seed.json` khi chạy trực tiếp từ repo checkout.
- **Tự động kiểm tra:** `test_canonical_seed_single_source_and_valid_schema` trong `tests/test_ai_nearby.py` kiểm tra không còn file trùng, Dockerfile có lệnh `COPY` đúng và toàn bộ 14 bản ghi hợp lệ về `provider_id` duy nhất, `category`, và biên tọa độ.

### 3.2. Ma trận khoảng cách thực tế giữa 2 khách sạn demo (`002_demo_seed.sql`) và 14 địa điểm seed

| Khách sạn demo | Địa điểm seed | `provider_id` | Category | Khoảng cách Haversine | Khớp `radius_m` mặc định (`1000m`)? |
| --- | --- | --- | --- | ---: | --- |
| **Hà Nội** (`10000000-...-0001`, `21.0288, 105.8522`) | Hồ Hoàn Kiếm | `seed-hn-001` | `entertainment` | 23,5 m | Có |
| Hà Nội | Phố Tạ Hiện | `seed-hn-004` | `food` | 712,9 m | Có |
| Hà Nội | Nhà hát Lớn Hà Nội | `seed-hn-002` | `entertainment` | 736,7 m | Có |
| Hà Nội | Chợ Đồng Xuân | `seed-hn-005` | `food` | 1.074,2 m | Không (cần `>= 1100m`) |
| Hà Nội | Ga Hà Nội | `seed-hn-006` | `transport` | 1.237,8 m | Không (cần `>= 1300m`) |
| Hà Nội | Văn Miếu – Quốc Tử Giám | `seed-hn-003` | `entertainment` | 1.737,6 m | Không (cần `>= 1800m`) |
| Hà Nội | Sân bay quốc tế Nội Bài | `seed-hn-007` | `transport` | 21.694,9 m | Ngoài giới hạn max `5000m` |
| **Đà Nẵng** (`10000000-...-0002`, `16.0614, 108.2240`) | Bảo tàng Điêu khắc Chăm | `seed-dn-002` | `entertainment` | 119,1 m | Có |
| Đà Nẵng | Cầu Rồng | `seed-dn-001` | `entertainment` | 342,1 m | Có |
| Đà Nẵng | Chợ Hàn | `seed-dn-004` | `food` | 723,1 m | Có |
| Đà Nẵng | Chợ Cồn | `seed-dn-005` | `food` | 1.311,4 m | Không (cần `>= 1400m`) |
| Đà Nẵng | Ga Đà Nẵng | `seed-dn-006` | `transport` | 1.935,3 m | Không (cần `>= 2000m`) |
| Đà Nẵng | Bãi biển Mỹ Khê | `seed-dn-003` | `entertainment` | 2.578,0 m | Không (cần `>= 2600m`) |
| Đà Nẵng | Sân bay quốc tế Đà Nẵng | `seed-dn-007` | `transport` | 3.270,6 m | Không (cần `>= 3300m`) |

> **Lưu ý demo:** Ở bán kính mặc định `radius_m=1000`, nhóm `transport` trả `data: []` cho cả hai khách sạn seed (vì ga tàu gần nhất cách 1,24 km ở Hà Nội và 1,94 km ở Đà Nẵng). Khi demo nhóm `transport` bằng seed, dùng `radius_m=2000`.

---

## 4. Quyết định Live Places Provider (`DEC-06` / `AI-D04` — chờ lead xác nhận)

- **Lựa chọn đề xuất:** OpenStreetMap Overpass API (`OsmPlacesProvider`, `source="osm"`, `is_fallback=false`).
- **Lý do kỹ thuật:** Không yêu cầu thẻ thanh toán hay Google Places API key cho môi trường học phần; trả dữ liệu địa điểm thật theo tọa độ/bán kính/nhóm; tuân thủ giao diện `PlacesProvider` (`FR-PLACE-02`) nên có thể gắn `GooglePlacesProvider` sau này mà không đổi API nghiệp vụ.
- **Rủi ro & giảm thiểu:** Endpoint Overpass công khai có thể giới hạn tốc độ (`429`), chậm (`504`/timeout) hoặc không có mạng trong phòng thi. Khi xảy ra bất kỳ `PlacesProviderError` nào, `nearby_service` ghi log cảnh báo có cấu trúc (`places_provider_fallback`) và tự động chuyển sang `SeedPlacesProvider` (`source="seed"`, `is_fallback=true` ở cả response lẫn từng item).
- **Trạng thái:** Đề xuất kỹ thuật trong `feat/ai-nearby`; **chưa tự coi là đã duyệt cho tới khi lead xác nhận `DEC-06` / `AI-D04`**.

---

## 5. Chứng minh xếp hạng và diễn giải phù hợp `FR-PLACE-04` và `T-AI-12`

Theo `docs/02-SRS.md` (`FR-PLACE-04`) và `docs/06-AI-Service-Specification.md` (§5.2 bước 5, `T-AI-12`):
- **Tích hợp AI explainer vào stack mặc định (`routes._get_places_explainer`):**
  1. Stack mặc định (`AI_PROVIDER=fake`) luôn chạy `FakePlacesExplainer` thông qua `rank_and_explain_places` trên mọi request `GET /api/v1/hotels/{hotel_id}/nearby-places` (không còn bỏ trống `explainer=None`).
  2. Khi cấu hình `AI_PROVIDER=gemini` cùng `GEMINI_API_KEY` và `AI_REQUEST_TIMEOUT_SECONDS` hợp lệ, hệ thống chạy `LivePlacesExplainer` với system prompt chống suy diễn (`services/ai-service/app/prompts/nearby-explain-system-prompt.txt`); nếu thiếu key, timeout sai (`NaN`/`Infinity`/`<=0`) hoặc Gemini lỗi, hệ thống ghi log và tự hạ cấp an toàn về `FakePlacesExplainer` / thứ tự khoảng cách từ provider.
- **Tầng xác minh chống bịa địa điểm & chặn thông tin chưa xác minh (`rank_and_explain_places` + `verify_grounded_explanation`):**
  1. **Whitelist `provider_id`:** Mọi `provider_id` không nằm trong tập đầu ra của provider đều bị loại bỏ và ghi log `places_explainer_dropped_unknown_ids` → đảm bảo bất biến `output_ids ⊆ provider_ids` (0 địa điểm bịa).
  2. **Bất biến trường dữ liệu provider:** Các trường `provider_id`, `name`, `category`, `latitude`, `longitude`, `address`, `source`, `is_fallback` luôn được sao chép từ bản ghi gốc của provider; explainer không thể chỉnh sửa tọa độ, tên hay nguồn.
  3. **Chặn thông tin chưa được xác minh từ dữ liệu nguồn (`verify_grounded_explanation`):** Sau khi loại bỏ các chuỗi đã xác minh của bản ghi nguồn (`name`, `address` nếu có, và khoảng cách Haversine đo được), mọi lời giải thích chứa số liệu không có trong nguồn (số sao, giá tiền, giờ mở cửa `24/7`, khoảng cách sai), khẳng định chưa kiểm chứng (đánh giá, nổi tiếng, đặc sản, thực đơn, wifi, đỗ xe, giờ mở cửa), URL/markdown hoặc địa chỉ bịa khi provider không có `address` đều bị từ chối (ghi log `places_explainer_rejected_unverified_explanation`) và thay thế bằng lời giải thích chuẩn hóa chỉ từ `(category, distance_m, address)`.
  4. **An toàn khi AI lỗi hoặc trả định dạng sai:** Nếu explainer timeout/lỗi hoặc bịa toàn bộ ID, service giữ nguyên danh sách đã xếp hạng theo khoảng cách từ provider, không làm lỗi API Nearby.
- **Kiểm chứng tự động trong `tests/test_ai_nearby.py`:**
  - `test_http_api_default_stack_runs_ai_explainer_automatically`
  - `test_fr_place_04_explainer_ranks_and_explains_within_provider_whitelist`
  - `test_fr_place_04_t_ai_12_drops_hallucinated_ids_and_blocks_field_tampering`
  - `test_fr_place_04_rejects_unverified_claims_in_explanations`
  - `test_fr_place_04_blocks_invented_address_when_provider_has_no_address`
  - `test_provider_unverified_raw_explanation_is_replaced_with_grounded_explanation`
  - `test_fake_places_explainer_ranks_and_handles_simulated_errors` & `test_live_places_explainer_parses_gemini_json_and_maps_errors`
  - `test_fr_place_04_explainer_failure_or_ungrounded_preserves_provider_candidates`

---

## 6. Kiểm tra Contract Parity (`docs/contracts/openapi-public.yaml` vs Triển khai)

Không chỉnh sửa trực tiếp `openapi-public.yaml`, `openapi-internal.yaml` hay event schemas trong nhánh này (tuân thủ nguyên tắc không sửa contract khi chưa phối hợp owner TV3). Dưới đây là kết quả đối chiếu chi tiết cho `GET /api/v1/hotels/{hotel_id}/nearby-places`:

| Hạng mục hợp đồng | Đặc tả trong `openapi-public.yaml` | Triển khai hiện tại | Kết quả Parity |
| --- | --- | --- | --- |
| Route & method | `GET /api/v1/hotels/{hotel_id}/nearby-places` (Gateway định tuyến tới `ai-service`) | `routes.py` + `gateway/nginx.conf` dòng 28 | **KHỚP** |
| Path param `hotel_id` | `string`, `format: uuid`, required | `resource_id(hotel_id)` trả `404 NOT_FOUND` nếu sai UUID hoặc hotel không tồn tại (khớp `hotel-service`) | **KHỚP** |
| Query `category` | optional, enum `food \| transport \| entertainment` | `query_args` + kiểm tra `VALID_CATEGORIES`; giá trị rỗng hoặc ngoài enum trả `400 INVALID_REQUEST` | **KHỚP** |
| Query `radius_m` | optional integer `100..5000`, default `1000` | `query_int(..., minimum=100, maximum=5000, default=1000)`; sai kiểu/biên trả `400 INVALID_REQUEST` | **KHỚP** |
| Tham số lạ / trùng lặp | Không khai báo thêm query param | `query_args("category", "radius_m")` từ chối với `400 INVALID_REQUEST` | **KHỚP** |
| Response `200` (`NearbyResponse`) | `additionalProperties: false`, required `data`, `source (google\|osm\|seed)`, `is_fallback (bool)` | Khớp tuyệt đối, validate tự động bằng JSON Schema ở mọi test `200` | **KHỚP** |
| Item `NearbyPlace` | `additionalProperties: false`, required `provider_id, name, category, latitude, longitude, source, is_fallback`, optional `address, explanation` | Khớp tuyệt đối; các trường thừa từ provider bị cắt bỏ | **KHỚP** |
| Quy tắc live rỗng vs fallback | Spec §5.2: live rỗng giữ `source=<live>, is_fallback=false`; lỗi/timeout/quota chuyển `source=seed, is_fallback=true` ở cả response và items | Triển khai & test xác minh đầy đủ | **KHỚP** |
| Error `400` / `404` / `503` / `500` | `application/problem+json`, schema `Problem`, header `X-Request-ID` | Trả `Problem` chuẩn khớp schema + `X-Request-ID == body.request_id` | **KHỚP** |
| Error `429` | `Problem` + header `Retry-After` (integer) | Khi fallback bị tắt và gặp `PlacesProviderRateLimitError`, trả `429 AI_RATE_LIMITED` + `Retry-After: 5`; khi bật fallback, ưu tiên hạ cấp về `seed` (`200`) theo tiêu chí WP4 | **KHỚP** |
| Event schemas | Không thay đổi trong Phase 1 / WP4 | Giữ nguyên 4 schema và 4 example; `validate_contracts.py` PASS | **KHỚP** |

### Đề xuất hoàn thiện OpenAPI (chờ TV3 / lead duyệt, chưa sửa trực tiếp file contract)
1. Bổ sung ràng buộc biên `minimum: -90, maximum: 90` cho `NearbyPlace.latitude` và `minimum: -180, maximum: 180` cho `NearbyPlace.longitude` (đồng nhất với schema `Hotel`).
2. Chuyển `example` đơn sang `examples` nhiều kịch bản (`live_osm`, `live_empty`, `seed_fallback`) và bổ sung `400`/`404` Problem example trong `openapi-public.yaml` (đã soạn và kiểm chứng schema sẵn tại `docs/contracts/examples/nearby-places-*.json`).
3. Cập nhật `info.description` của `openapi-public.yaml` (hiện vẫn ghi `"chưa triển khai"`) sau khi toàn bộ các nhánh Phase 3/4 merge vào `project`.

---

## 7. Danh sách quyết định còn mở cần lead / owner xác nhận

| Mã | Nội dung | Đề xuất của WP4 | Người cần xác nhận | Trạng thái |
| --- | --- | --- | --- | --- |
| DEC-06 / AI-D04 | Chọn Live Places provider chính thức | OSM Overpass API + Seed fallback bắt buộc | Lead (TV1) & TV5 | Chờ xác nhận |
| WP4-SEED | Chọn `docs/data-design/places_seed.json` là file canonical duy nhất và COPY trong `services/ai-service/Dockerfile` | Áp dụng trong nhánh `feat/ai-nearby` | Lead (TV1), TV3, TV5 | Chờ xác nhận |
| WP4-OAS | Bổ sung `minimum/maximum` tọa độ `NearbyPlace` và multi-examples vào `openapi-public.yaml` | Đã chuẩn bị ví dụ hợp lệ ở `docs/contracts/examples/nearby-places-*.json`, chưa sửa YAML gốc | TV3 (contract owner) | Chờ xác nhận |
| WP4-REBASE | Đồng bộ PR #18 với Redis Infrastructure (PR #16) và AI Search (PR #14) | PR #15 đã đóng để lấy #18 làm PR Nearby chính thức; rebase ngay sau khi #16 và #14 merge vào `project` | Lead (TV1), WP1 & WP3 (TV5) | Chờ #16 và #14 merge |

---

## 8. Kết quả kiểm thử & bằng chứng thực tế (PASS / FAIL / SKIP)

Môi trường thực thi local: Windows, Python `3.14.7` (`.venv` cài `tests/nearby-requirements.txt`), cập nhật ngày `09/12/2026`. Base SHA trước chỉnh sửa WP4: `ceaf1d8`; CI trước trên PR #18 (`7e66057`): **PASS** (`1m 44s`).

| Hạng mục kiểm thử | Lệnh thực thi | Kết quả | Bằng chứng đã lọc |
| --- | --- | --- | --- |
| Pytest Nearby (unit, seed canonical, OSM mock, AI explainer fake/live, grounding guard chống thông tin chưa xác minh, timeout `NaN`/`Infinity`, `HttpHotelClient`, HTTP `200`/`400`/`404`/`429`/`503`/fallback, OpenAPI examples) | `.\.venv\Scripts\python.exe -B -m pytest -q -rA tests/test_ai_nearby.py` | **PASS** (101 passed) | `docs/week14/evidence/pytest-nearby.txt` |
| Kiểm tra tĩnh hợp đồng OpenAPI & Event schemas | `.\.venv\Scripts\python.exe -B docs/contracts/validate_contracts.py` | **PASS** (15 public ops, 2 internal ops, 4 event schemas, 4 event examples) | `docs/week14/evidence/contracts.txt` |
| Replay offline bắt buộc bằng Seed + API `200`/`400`/`404` (có `FakePlacesExplainer` mặc định) | `.\.venv\Scripts\python.exe -B scripts/demo_nearby_replay.py --mode seed` | **PASS** (6/6 kịch bản, `source=seed`, `is_fallback=true`, `Problem+JSON` chuẩn) | `docs/week14/evidence/api-seed-replay.txt` |
| Mô phỏng Fallback lỗi live (`Timeout` & `429 Quota`) | `.\.venv\Scripts\python.exe -B scripts/demo_nearby_replay.py --mode fallback` | **PASS** (2/2 kịch bản hạ cấp về `seed`, có log `places_provider_fallback`) | `docs/week14/evidence/api-fallback.txt` |
| Thử nghiệm OSM Overpass live thật (`overpass-api.de`) | `.\.venv\Scripts\python.exe -B scripts/demo_nearby_replay.py --mode osm --osm-timeout 18` | **FALLBACK PASS / LIVE BLOCKED** (`overpass-api.de` quá tải HTTP 502 / timeout tại thời điểm đo → tự động fallback về `seed` trả `200`, `source=seed`, `is_fallback=true`; nhánh live `source=osm, is_fallback=false` đã chứng minh qua mock Overpass trong pytest) | `docs/week14/evidence/osm-live-probe.txt` |
| Docker Compose + `tests/smoke.py` + `test_core_api.py` + `test_ai_nearby.py` trên CI | GitHub Actions `HotelGenie infrastructure / verify` (`.github/workflows/ci.yml`) | **PASS trên PR #18 (`7e66057`, `1m 44s`)** · Local **SKIP** (không có `docker`); CI mới đã bổ sung `pytest tests/test_ai_nearby.py` và sẽ chạy lại trên commit mới | GitHub Actions PR #18 |

