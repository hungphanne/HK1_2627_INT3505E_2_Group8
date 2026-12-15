# Nghiệm thu gợi ý khách sạn theo sở thích — 15/12/2026

**READY trong phạm vi demo Đà Nẵng.** Endpoint, xếp hạng địa lý, Booking và preview đã được xác minh đầu cuối ở chế độ offline. Xác minh Gemini live với gemini-3.5-flash-lite đã thành công cho schema intent mới.

## Hành vi đã triển khai

Gateway chuyển `POST /api/v1/ai/recommendations` tới AI Service. Body bắt buộc là `{"prompt":"…"}`, tối đa 1.000 ký tự. Adapter fake hỗ trợ các mẫu tiếng Việt ở bảng demo. Adapter live gửi đúng một tác vụ trích ý định cho mỗi prompt, dùng chung đường HTTP, phân loại lỗi, retry/backoff và jitter với Search. Tối đa ba attempt, timeout mặc định 5,5 giây/attempt, ngân sách Gemini 9 giây và deadline live 13 giây. Hotel Service nhận toàn bộ điều kiện lọc và kiểm tồn với Booking. AI đọc đủ trang khách sạn và phòng rồi chấm các ứng viên cục bộ. Không có cuộc gọi mạng để đếm POI, chấm điểm hoặc viết lời giải thích.

Hợp đồng chuẩn ở `docs/contracts/openapi-public.yaml` (operationId `recommendHotels`). Mọi trường khai báo trong đối tượng kết quả đều bắt buộc. Giá trị có thể thiếu được biểu diễn bằng null hoặc mảng rỗng:

| Trường trả về | Ý nghĩa |
|---|---|
| filters | city, check_in, check_out, guests cần đủ để kiểm tồn. min_price_vnd và max_price_vnd tùy chọn, tính theo đêm. |
| preferences, radius_m | Danh sách target/priority. Các loại gồm cafe, restaurant, bar, pub, nightclub, nightlife, attraction, park, transport. normal có trọng số 1, high có trọng số 2. Bán kính hiệu lực 100–5.000 m, mặc định 1.000 m. |
| unresolved | Cụm gốc với reason=ambiguous hoặc unsupported, ví dụ “yên tĩnh”. Người dùng có thể sửa prompt. |
| needs_clarification, clarification_fields, availability_verified | Thiếu trường cứng trả 200 với danh sách cần bổ sung, chưa gọi Hotel, verified=false. Đủ trường nhưng hết phòng trả 200 với verified=true, recommendations=[]. |
| snapshot | origin=osm_snapshot, snapshot_utc và attribution nếu có chấm địa lý. Trường này null khi không cần snapshot. |
| recommendations | Mỗi khách sạn đi kèm UUID, tọa độ catalog, danh sách Room khả dụng có giá và sức chứa, score, evidence và explanation. Phòng/giá trong demo được mô phỏng. Bằng chứng có count và nearest hoặc null. |

Dữ liệu AI sai cấu trúc hoặc thêm trường catalog bị bác bằng 502. Body lỗi trả 400/422. Ngoài phạm vi snapshot trả 422. Giới hạn Gemini trả 429 với Retry-After, hết thời gian provider trả 504. Gemini hoặc dependency không sẵn sàng trả 503. Các lỗi dùng Problem Details. Lỗi giữa quá trình duyệt catalog không trả một phần danh sách.

## Phép tính và điểm khác với thiết kế

Với mỗi target, đếm toàn bộ POI theo kind trong vòng tròn, khử trùng provider_id trước khi lập chỉ mục. Nếu n>0, q=0,4×min(n/5,1)+0,6×(1−d/R) với d là khoảng cách Haversine nhỏ nhất chưa làm tròn. Nếu n=0 thì q=0. Điểm là 100×Σ(wq)/Σw. So sánh điểm trước làm tròn, sau đó giá khả dụng thấp nhất và UUID tăng dần. Không có sở thích đo được thì score=null. Đây là điểm phù hợp theo quy tắc. Khoảng cách trong giải thích tính theo đường chim bay. Giờ mở cửa, chất lượng, độ an toàn và thời gian đi đường nằm ngoài dữ liệu.

- Khi “nightlife” đi cùng loại cụ thể, loại cụ thể nhận POI tương ứng, nhóm chung chỉ tính phần còn lại. Nếu cả ba loại đã tách riêng, bỏ nhóm chung. Mỗi POI chỉ đóng góp một lần cho một khách sạn.
- Thêm latitude và longitude vào nearest của **endpoint mới**, từ chính POI được chọn. Leaflet vẽ được điểm chứng cứ dù Nearby chỉ trả 20 mục. Giao diện hiển thị nguồn, trạng thái cần bổ sung, loại chưa xử lý và giá phòng mô phỏng.
- Index snapshot cache theo đường dẫn và mtime, tối đa hai phiên bản trong mỗi process. Chỉ đọc snapshot khi có cả phòng và sở thích địa lý. Mỗi khách sạn vẫn cần truy vấn danh sách phòng khả dụng, giống luồng catalog của Search.

**Ví dụ snapshot thật.** Trong 500 m, Hanami có 75 quán cà phê, gần nhất Me45 Coffee ở 31,420 m. Điểm = 100×(0,4+0,6×(1−31,420/500)) = **96,23**. Sunshine có 10 quán, gần nhất My Home Coffee ở 186,399 m, đạt **77,63**. Cả hai được kiểm tra với snapshot ngày 14/12/2026, © OpenStreetMap contributors. Loại địa điểm lấy từ dữ liệu OSM dù tên thương mại có thể gợi loại khác.

## Bằng chứng HTTP và preview

Nhập 27 hàng mới bằng importer của repo vào DB riêng. Sáu câu đầu dùng tiền tố **“Đà Nẵng, 2 người từ 10/01/2027 đến 12/01/2027”**. Cột đầu là phần còn lại của prompt. Gửi qua proxy preview vào gateway với AI_PROVIDER=fake. Cả bảy yêu cầu trả HTTP 200.

| Phần thêm vào câu | Kết quả đứng đầu | Bằng chứng trong response |
|---|---|---|
| ưu tiên cà phê trong 500 m | Lagom Boutique Hotel · 99,46 | 90 quán, 369 Family Restaurant cách 4 m |
| gần nhà hàng trong 500 m | Hanami Hotel DaNang · 97,46 | 71 nhà hàng, Everyday Vegan cách 21 m |
| vui chơi về đêm trong 500 m | Hanami Hotel DaNang · 96,00 | 23 địa điểm, Armor cách 33 m |
| gần điểm tham quan trong 500 m | Iris Hotel · 39,28 | 1 điểm, Chợ Cồn cách 239 m |
| ưu tiên công viên và nhà hàng trong 500 m | New Orient Hotel · 45,37 | 1 công viên, Công viên Đầm Rong cách 392 m. 12 nhà hàng, Bread of Life cách 48 m |
| Để trống phần thêm | Iris Hotel · null | 9 khách sạn, xếp theo giá và UUID |
| Câu độc lập “Gần cà phê” | 0 khách sạn | clarification_fields=["city","check_in","check_out","guests"] |

Một đoạn JSON thực tế của phần tử đầu tiên khi tìm cà phê được trích bên dưới.

```json
{
  "evidence": [
    {
      "count": 90,
      "nearest": {
        "distance_m": 4,
        "latitude": 16.05205,
        "longitude": 108.244237,
        "name": "369 Family Restaurant",
        "provider_id": "osm-snapshot-cafe-node-13914106801"
      },
      "target": "cafe"
    }
  ],
  "explanation": "Snapshot ghi nhận 90 quán cà phê trong 500 m. Gần nhất là 369 Family Restaurant, cách khoảng 4 m theo đường chim bay.",
  "hotel": {
    "id": "47ee5bf1-b5d5-5096-abde-652362062750",
    "latitude": 16.052011,
    "longitude": 108.244247,
    "name": "Lagom Boutique Hotel"
  },
  "rooms": [
    {
      "active": true,
      "capacity": 2,
      "hotel_id": "47ee5bf1-b5d5-5096-abde-652362062750",
      "id": "2e39d96f-3921-598c-a10c-d45de611897d",
      "name": "Standard",
      "price_per_night_vnd": 850000
    },
    {
      "active": true,
      "capacity": 4,
      "hotel_id": "47ee5bf1-b5d5-5096-abde-652362062750",
      "id": "ba65bf40-f5c4-50dd-8d0f-e4045a93f16c",
      "name": "Family",
      "price_per_night_vnd": 1450000
    }
  ],
  "score": 99.46
}
```

Log sáu yêu cầu hoàn chỉnh ở trên ghi nhận thời gian trích intent fake lần lượt 4,13 / 0,24 / 0,20 / 0,29 / 0,22 / 0,17 ms. Thời gian xử lý địa lý và xếp hạng cục bộ lần lượt 28,44 / 7,80 / 2,47 / 0,86 / 5,84 / 0,03 ms. Mẫu đầu gồm nạp snapshot. Hai phép đo loại thời gian chờ catalog khỏi phép đo chấm điểm.

Trong Edge headless, submit câu cà phê hiển thị 9 thẻ. Chọn Lagom hiển thị marker khách sạn, marker POI chứng cứ và vòng bán kính 500 m (ba lớp Leaflet). Đã kiểm tra GET preview, POST qua proxy và cú pháp JavaScript bằng Node. API key chỉ được cấp cho backend.

## Xác minh Gemini live

Theo phản hồi API và log do người vận hành cung cấp, gemini-3.5-flash-lite trích đúng Đà Nẵng, 2 khách, nhận phòng 2027-01-10, trả phòng 2027-01-12, sở thích cafe và bán kính 500 m. API trả 9 khách sạn đã xếp hạng và 18 phòng mô phỏng còn trống, với availability_verified=true.

| Hạng | Khách sạn | Điểm phù hợp |
|---:|---|---:|
| 1 | Lagom Boutique Hotel | 99,46 |
| 2 | Iris Hotel | 97,24 |
| 3 | New Orient Hotel | 97,21 |
| 4 | Hanami Hotel DaNang | 96,23 |
| 5 | TA Boutique Hotel | 94,70 |
| 6 | Faifo Hotel | 92,97 |
| 7 | Khách sạn G8 Luxury | 86,84 |
| 8 | Sunshine Hotel | 77,63 |
| 9 | King Garden Hotel | 75,26 |

| Request ID | HTTP upstream theo lượt | intent_ms | local_ms |
|---|---|---:|---:|
| a37956a5-ecda-4f30-8fe4-1f3ce55ce97b | 503 → 200 | 6035,65 | 42,88 |
| be702ed0-603e-4698-91a7-3e5cdbf8c3b8 | 200 | 1317,43 | 11,73 |

Lượt đầu phục hồi sau một lần retry. intent_ms gồm thời gian gọi provider và chờ retry nếu có. local_ms đo xử lý địa lý và xếp hạng sau khi truy vấn catalog. Đã khôi phục thành công adapter fake sau xác minh. Hai lượt này xác nhận luồng demo cho câu đã thử. Độ chính xác trên các câu tiếng Việt khác và cam kết mức dịch vụ (SLA) nằm ngoài phạm vi của mẫu này.

## Kiểm thử

| Nhóm đã chạy | Đạt | Lỗi | Bỏ qua |
|---|---:|---:|---:|
| Search, Nearby, Moderation và Review offline | 173 | 0 | 0 |
| Recommendation offline | 28 | 0 | 0 |
| Core, Search/Nearby và Review qua gateway | 29 | 0 | 0 |
| Moderation integration | 6 | 0 | 0 |
| Outbox relay và Redis Streams | 44 | 0 | 0 |
| Booking consumer | 14 | 0 | 0 |
| Stream reliability | 19 | 0 | 0 |
| Redis persistence | 1 | 0 | 0 |
| Recommendation qua gateway với dữ liệu Đà Nẵng | 3 | 0 | 0 |
| **Tổng** | **317** | **0** | **0** |

286 ca hồi quy baseline và 31 ca mới. Sáu nhóm tích hợp baseline dùng project tạm với seed, theo ma trận trong W15-INTEGRATION-ACCEPTANCE.md, trỏ image sang project demo vừa build. Project kiểm thử tạm đã được dừng. Ba ca gateway của recommendation xác nhận đặt rồi hủy phòng làm phòng biến mất rồi xuất hiện lại, thay sở thích làm đổi kết quả đứng đầu, và công thức định luật cosin cầu độc lập cho cùng điểm và thứ tự trên cả chín khách sạn với hai sở thích.

Validator OpenAPI 3.0.3 đạt 16 operation public, hai operation internal, ba ví dụ HTTP, bốn schema sự kiện và bốn ví dụ sự kiện.

## Tái lập demo bằng PowerShell 7

Chạy trong worktree hiện tại. Ví dụ dùng project riêng, hai subnet trong compose.recommendation.yaml và cổng gateway 18367. Khi project demo đã có env file, dùng lại file đó.

```powershell
$project = 'hotelgenie-geo-recommendation'
$envFile = '.env.geo-recommendation'
$env:GATEWAY_PORT = '18367'
$env:AI_PROVIDER = 'fake'
$env:GEMINI_MODEL = 'gemini-3.5-flash-lite'
if (!(Test-Path $envFile)) { python scripts/init_local_env.py --output $envFile --gateway-port 18367 }
$dc = @('--env-file',$envFile,'-p',$project,'-f','compose.yaml','-f','compose.geo.yaml','-f','compose.recommendation.yaml')
docker compose @dc up --build -d --wait
if ($LASTEXITCODE) { throw 'Compose startup failed' }
python -B scripts/geodata.py import --project $project --env-file $envFile
$url = 'http://127.0.0.1:18367/api/v1/ai/recommendations'
$prompt = 'Đà Nẵng, 2 người từ 10/01/2027 đến 12/01/2027 ưu tiên cà phê trong 500 m'
$body = @{prompt=$prompt} | ConvertTo-Json -Compress
Invoke-RestMethod $url -Method Post -ContentType 'application/json; charset=utf-8' -Body $body | ConvertTo-Json -Depth 12
# Trong terminal riêng nếu preview chưa chạy
python scripts/geo_preview.py --gateway-port 18367 --port 18368
```

Mở http://127.0.0.1:18368/ trong trình duyệt. Ngày trong các ví dụ là ngày cố định của đợt nghiệm thu; khi chạy sau kỳ lưu trú, chọn cặp ngày tương lai.

```powershell
python -m venv .venv
$py = '.venv/Scripts/python.exe'
& $py -m pip install -r services/requirements.txt -r tests/nearby-requirements.txt -r docs/contracts/requirements.txt
& $py -B docs/contracts/validate_contracts.py
& $py -B -m pytest -q -p no:cacheprovider --basetemp="$env:TEMP/rec-offline-$PID" tests/test_ai_recommendations.py tests/test_ai_search.py tests/test_ai_nearby.py tests/test_ai_moderation.py tests/test_review_service.py
$env:HOTELGENIE_TEST_PROJECT = $project
$env:HOTELGENIE_TEST_ENV = $envFile
$env:HOTELGENIE_TEST_GATEWAY = 'http://127.0.0.1:18367'
& $py -B -m pytest -q -p no:cacheprovider tests/test_recommendation_gateway.py
```

### Kiểm chứng Gemini live thủ công

Dùng các biến $dc, $url và $body ở trên. Chạy trong terminal riêng. Chỉ thay AI Service và reload gateway của project demo. Giữ key trong biến môi trường tiến trình và không ghi vào tài liệu.

```powershell
$ErrorActionPreference = 'Stop'
$env:GEMINI_API_KEY = Read-Host 'GEMINI_API_KEY' -MaskInput
if ([string]::IsNullOrWhiteSpace($env:GEMINI_API_KEY)) { throw 'Cần khóa Gemini' }
$env:GEMINI_MODEL = 'gemini-3.5-flash-lite'
$env:AI_PROVIDER = 'gemini'
try {
    docker compose @dc up -d --no-deps --wait ai-service
    if ($LASTEXITCODE) { throw 'AI Service chưa sẵn sàng' }
    docker compose @dc restart gateway
    if ($LASTEXITCODE) { throw 'Gateway chưa sẵn sàng' }
    $r = Invoke-WebRequest $url -Method Post -ContentType 'application/json; charset=utf-8' -Body $body -SkipHttpErrorCheck
    $r.StatusCode
    $r.Content
    docker compose @dc logs --since 2m --no-color ai-service | Select-String 'gemini_search_attempt|recommendation intent_ms'
} finally {
    Remove-Item Env:GEMINI_API_KEY
    $env:AI_PROVIDER = 'fake'
    docker compose @dc up -d --no-deps --wait ai-service
    docker compose @dc restart gateway
}
```

Điều kiện xác nhận live là ít nhất một 200 có intent đúng và phòng xác minh được, số đếm và thứ tự tái lập được từ snapshot. Lưu mã lỗi và số attempt nếu provider không thành công. Kết quả live cũ của AI Search chỉ áp dụng cho schema sáu bộ lọc cũ.

## Tệp thay đổi

- `services/ai-service/app/services/recommendation_service.py`, `adapters/places_snapshot.py`, `clients/hotel_client.py` xử lý intent, chỉ mục đầy đủ, xác minh ứng viên, điểm và giải thích.
- Trong cùng app, `adapters/gemini_live.py`, `adapters/gemini_fake.py`, `prompts/recommendation-system-prompt.txt`, `ports.py`, `api/routes.py` thêm thao tác trích intent và endpoint.
- `docs/contracts/openapi-public.yaml`, `docs/contracts/validate_contracts.py` mô tả và kiểm tra hợp đồng.
- `compose.recommendation.yaml`, `gateway/nginx.conf`, `scripts/geo_preview.py`, `scripts/geo_preview.html` phục vụ demo cách ly.
- `tests/test_ai_recommendations.py`, `tests/test_recommendation_gateway.py` bổ sung unit, adapter, HTTP, Booking và đối chiếu phép tính độc lập.
- Tài liệu nghiệm thu này đi kèm thiết kế đã duyệt `AI-RECOMMENDATION-DESIGN.md`.

Dữ liệu địa lý chỉ phủ catalog demo Đà Nẵng. Snapshot có thể lạc hậu và không phản ánh mọi địa điểm ngoài thực tế. Tồn phòng vẫn có thể đổi giữa truy vấn và thao tác đặt. Bộ fake phục vụ nghiệm thu các mẫu xác định. Chưa đánh giá độ chính xác ngôn ngữ tự nhiên của Gemini trên lưu lượng thực.
