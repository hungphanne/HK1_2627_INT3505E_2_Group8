# Nghiệm thu tích hợp sản phẩm tuần 15

**READY.** Demo offline đạt nghiệm thu, 286 ca hồi quy đạt và lượt xác minh live ngày 15/12/2026 xác nhận Gemini 3.5 Flash Lite trả phòng đã xác minh từ catalog nhập. Trong 5 yêu cầu live, một yêu cầu trả HTTP 503 sau khi hết lượt retry. Mức sẵn sàng của Gemini phụ thuộc nhà cung cấp. Mẫu này ghi nhận hành vi trong lượt xác minh, không thiết lập SLA.

## Baseline đã kiểm tra

Worktree `D:\HK1_2627_INT3505E_2_Group8\.worktrees\w15-product`, nhánh `integration/w15-product`, HEAD `809131bbc3dcef051beab079cfa8f4612803c4e4`. Working tree sạch khi bắt đầu. Chuỗi merge có các parent sau.

| Nhánh nguồn | Commit nguồn | Merge commit |
| --- | --- | --- |
| `origin/fix/booking-concurrency` | `45cd595ddfdf371403b2cb5ed75e86fcb45ea4e1` | `de17c5aa5d70f815f22f079337d62493a04fa58b` |
| `origin/feat/danang-geodata` | `c21e62d6776b85908162c2c401b0186e4f73534a1` | `af5e4653dfc9b20194930752e771f4b21472d15d` |
| `origin/fix/ai-resilience` | `6f5a123ad8ef48945625d5005f4f9694f73534a1` | `809131bbc3dcef051beab079cfa8f4612803c4e4` |

- Trong `services/ai-service/app/api/routes.py`, hai diff theo first parent cho thấy GeoData thêm lựa chọn Places và header Nearby, còn AI Resilience thêm cấu hình Gemini, deadline của Hotel Client và xử lý lỗi Search. Nhánh Nearby gọi Hotel Client với deadline mặc định. Nhánh Search live truyền deadline 13 giây cho các lượt đọc danh mục và phòng. Hai luồng giữ đúng cấu hình riêng và không phát hiện xung đột ngữ nghĩa do merge.
- Nearby snapshot giữ enum public `source=osm` và `is_fallback=false`, kèm header `X-HotelGenie-Places-Origin: osm_snapshot`. Search giữ hợp đồng lỗi 429, 502, 503 và 504. Validator đạt cho 15 operation public, 2 operation internal, 2 ví dụ HTTP, 4 schema sự kiện và 4 ví dụ sự kiện.
- Booking lấy khóa idempotency trước khóa advisory theo room trong cùng transaction, rồi mới insert. Kiểm tra cạnh tranh xác nhận đúng một booking, một idempotency key và một outbox event.
- Compose mount snapshot chỉ đọc. Cấu hình xác nhận trong container: `PLACES_PROVIDER=osm_snapshot`, `GEMINI_MODEL=gemini-3.5-flash-lite`, timeout mỗi lượt Search 5,5 giây và ngân sách retry 9 giây. Các ngưỡng này áp dụng khi `AI_PROVIDER=gemini`. Demo dùng adapter fake trong chế độ offline và đã trở về chế độ đó sau lượt xác minh live. Không sửa mã nguồn hoặc hợp đồng API trong lần nghiệm thu này. `git diff --check` trên diff tích hợp ghi nhận bốn dòng khoảng trắng có sẵn trong `BOOKING-001-FIX.md`.

## Môi trường và kết quả

Docker Desktop trên Windows, PostgreSQL 16 Alpine, Redis 7 Alpine với AOF, Nginx 1.28 Alpine, Python 3.12 trong container và Python 3.14 chạy pytest trên máy host. Demo `hotelgenie-geo-w15-product` có 14 container đang chạy, gồm 5 backend API, Gateway, PostgreSQL, Redis và 6 worker. Migration thoát mã 0. Các project `hotelgenie-geo-dn-7f43`, `hotelgenie-live` và `hotelgenie-w15-perf` vẫn chạy 8 container mỗi project.

| Nhóm pytest | Đạt | Lỗi | Bỏ qua |
| --- | ---: | ---: | ---: |
| AI Search, fault injection, Nearby, AI Moderation, Review offline | 173 | 0 | 0 |
| Gateway Core API, Auth, Hotel Search, Booking, deadlock, AI Search/Nearby, Review API | 29 | 0 | 0 |
| Review Moderation qua Gateway và worker | 6 | 0 | 0 |
| Redis Streams và Outbox Relay | 44 | 0 | 0 |
| Booking Consumer | 14 | 0 | 0 |
| Streams retry, reclaim, DLQ và khôi phục sau sự cố | 19 | 0 | 0 |
| Redis AOF qua tái tạo container | 1 | 0 | 0 |
| **Tổng ca duy nhất** | **286** | **0** | **0** |

Các phép thử sản phẩm bên dưới độc lập với tổng pytest. Lần thu thập đầu tiên thiếu Flask và SQLAlchemy. Sau khi cài dependencies cục bộ vào `.venv/w15`, 173 ca offline chạy xong. Docker từ chối đọc thư mục tạm pytest của lần chạy đầu và cạn dải địa chỉ mạng mặc định. Lượt tích hợp dùng lại đúng image demo, đặt thư mục tạm pytest ngoài build context và dùng IPAM riêng cho từng project kiểm thử.

Hai ca reliability lỗi ở lượt đầu vì reclaim 2 giây nhỏ hơn tổng timeout Redis mặc định và timeout handler. Worker không reclaim ca trước trong thời hạn, mục đang pending làm tăng số lần handler chạy ở ca sau. Với Redis connect/socket 0,5 giây mỗi ngưỡng và handler 0,5 giây, cả 19 ca đạt trên project mới. Ca Redis persistence ban đầu dừng ở `WinError 50` khi tiến trình con Docker kế thừa stdin của PowerShell job. Ca này đạt trên project mới với stdin chuyển sang `DEVNULL`. Bảng chỉ dùng kết quả mới nhất cho mỗi ca. JUnit và log cục bộ ở `.venv/w15-*.xml` và `.venv/w15-*-test.log`, bản xác minh lại có hậu tố `-r2`.

## Checklist sản phẩm

| Kiểm tra | Kết quả và bằng chứng |
| --- | --- |
| Dữ liệu Đà Nẵng | PostgreSQL trả `9\|18`. Snapshot mount trong AI Service có 1.898 POI, kiểm tra ID provider cho thấy 1.898 giá trị duy nhất. |
| Import lặp | Dry-run rollback 27 hàng. Lần import đầu thêm 27. Lần hai thêm 0 và báo 27 hàng đã có. |
| Hotel và room API | Danh sách theo thành phố trả 9 khách sạn. GET chi tiết, GET danh sách phòng từng khách sạn và GET chi tiết từng phòng trả HTTP 200 theo schema. Mỗi khách sạn có hai phòng hoạt động trong catalog mô phỏng. |
| Nearby Places | 81 request qua Gateway và 81 request qua proxy Leaflet, kiểm tra ID và tọa độ, nhóm POI, khoảng cách Haversine, source và header. Tổng lượt POI tại 100 / 1.000 / 5.000 m lần lượt là food 50 / 180 / 180, transport 1 / 9 / 53, entertainment 1 / 33 / 180. |
| Leaflet | Edge headless hiển thị 9 marker khách sạn và 12 tile OSM đã tải. |
| Booking đồng thời | 10 tài khoản tranh cùng phòng nhập, cùng ngày, 10 khóa riêng. Một HTTP 201, chín HTTP 409 `BOOKING_OVERLAP`. Replay trả lại cùng booking và có header replay. PostgreSQL đếm `1\|1\|1` cho booking, key và event. Booking thắng đã hủy. |
| AI Search qua catalog thật | HTTP 200 bằng adapter fake, `availability_verified=true`. Kiểm tra từng phòng trả về thuộc danh mục Đà Nẵng, đang hoạt động, đạt sức chứa và có giá khớp API phòng. |
| Tìm khách sạn thủ công | Gateway trả đủ 9 khách sạn khi chỉ AI Service của demo tạm dừng. AI Service đã khôi phục và healthy. |
| Gemini live | Ngày 15/12/2026, 4/5 yêu cầu trả HTTP 200 với phòng đã xác minh thuộc catalog nhập. Một yêu cầu phục hồi nhờ retry, một yêu cầu hết lượt retry và trả HTTP 503. Script hoàn tất các bước kiểm tra và khôi phục demo offline. |

## Kết quả Gemini và GeoData live ngày 15/12/2026

Baseline `809131b`, model `gemini-3.5-flash-lite`, catalog gồm 9 khách sạn, 18 phòng mô phỏng và 1.898 POI từ snapshot OSM.

| Lượt | HTTP qua Gateway | Độ trễ đầu cuối (ms) | HTTP upstream theo thứ tự |
| ---: | ---: | ---: | --- |
| 1 | 200 | 1262 | 200 |
| 2 | 200 | 1721 | 200 |
| 3 | 503 | 4137 | 503 → 503 → 503 |
| 4 | 200 | 4369 | 503 → 503 → 200 |
| 5 | 200 | 883 | 200 |

Tỷ lệ thành công quan sát được là **80%**, tỷ lệ lỗi **20%**, độ trễ trung bình trên cả 5 yêu cầu **2474,4 ms**. Cả bốn phản hồi thành công trả về phòng đã xác minh thuộc catalog nhập. Có **một lượt phục hồi nhờ retry** và **một lượt hết retry**.

- Lượt 3, request ID `6052dfa4-590d-4f2d-9727-c6745f5056b3`, chờ backoff **532,8 ms** và **1059,7 ms** trước khi hết retry.
- Lượt 4, request ID `c7401cd0-5ca7-40b4-b120-d49592e51ab7`, chờ backoff **710,5 ms** và **1023,3 ms** trước khi nhận upstream HTTP 200.

Lần thử kết nối Gateway trước đó thất bại vì phiên PowerShell kế thừa `GATEWAY_PORT=18095`. Biến môi trường tiến trình được Compose ưu tiên hơn giá trị trong `.env.geo-w15-product`, khiến Gateway dùng cổng 18095 trong khi script gọi cổng 18187. Lỗi cấu hình này nằm ngoài 5 yêu cầu trong bảng. Script tái lập đặt rõ `GATEWAY_PORT=18187`.

## Mở demo

- Gateway [http://127.0.0.1:18187/healthz](http://127.0.0.1:18187/healthz)
- Swagger UI [http://127.0.0.1:18189/swagger.html](http://127.0.0.1:18189/swagger.html)
- Leaflet [http://127.0.0.1:18188](http://127.0.0.1:18188)

Nếu cần khởi động lại hai server tĩnh, chạy mỗi lệnh trong một terminal riêng tại worktree.

```powershell
python -B scripts/geo_preview.py --gateway-port 18187 --port 18188
python -B -m http.server 18189 --bind 127.0.0.1 --directory docs/contracts
```

Swagger HTML và OpenAPI YAML đều trả HTTP 200. OpenAPI vẫn khai báo server mặc định `http://localhost:8080`. Dùng Gateway 18187 khi gọi API theo tài liệu, bằng PowerShell hoặc client HTTP. Leaflet và Swagger tải thư viện từ CDN, bản đồ nền cần truy cập tile OSM. Catalog phòng và giá là dữ liệu mô phỏng. Import giữ bản ghi cũ theo ID khi snapshot đổi. Smoke test đồng thời để lại tài khoản thử, booking đã hủy và các sự kiện tương ứng trong demo.

## Tái lập demo offline trên project mới

Chạy PowerShell 7 tại worktree. Chọn tên project có tiền tố `hotelgenie-geo-` và cổng loopback trống. Các subnet IPAM bên dưới dành cho ví dụ demo mới. Kiểm tra chúng còn trống trước khi chạy trên Docker host khác.

Chạy build từ checkout sạch trước khi tạo thư mục tạm pytest trong worktree. Trên worktree đã nghiệm thu, Docker Desktop có thể từ chối truy cập thư mục tạm `.venv/pytest-offline` tạo bởi lần chạy trong sandbox. Các lệnh hồi quy bên dưới dùng lại image đã build và đặt basetemp ngoài worktree.

```powershell
$project = 'hotelgenie-geo-w15-repro'
$envFile = '.env.geo-w15-repro'
$gateway = 'http://127.0.0.1:18197'
python scripts/init_local_env.py --output $envFile --gateway-port 18197
$env:DEMO_SEED = '0'
$env:GATEWAY_PORT = '18197'
$env:AI_PROVIDER = 'fake'
$env:GEMINI_MODEL = 'gemini-3.5-flash-lite'
New-Item -ItemType Directory -Force .venv | Out-Null
@'
networks:
  backend:
    ipam:
      config: [{ subnet: 10.253.99.0/27 }]
  edge:
    ipam:
      config: [{ subnet: 10.253.99.32/27 }]
'@ | Set-Content .venv/w15-demo-ipam.yaml
$compose = @('-f','compose.yaml','-f','compose.geo.yaml','-f','.venv/w15-demo-ipam.yaml',
             '--env-file',$envFile,'-p',$project)
docker compose @compose --profile relay --profile consumer --profile moderation up --build -d --wait --wait-timeout 180
if ($LASTEXITCODE) { throw 'Compose startup failed' }
python -B scripts/geodata.py import --project $project --env-file $envFile --dry-run
python -B scripts/geodata.py import --project $project --env-file $envFile
python -B scripts/geodata.py import --project $project --env-file $envFile
docker compose @compose exec -T postgres psql -U postgres -d hotelgenie -XAt -c 'select (select count(*) from hotel.hotels), (select count(*) from hotel.rooms);'
python -B scripts/verify_geo.py --base $gateway
Invoke-RestMethod "$gateway/api/v1/hotels?per_page=100"
Invoke-RestMethod "$gateway/api/v1/ai/searches" -Method Post -ContentType 'application/json; charset=utf-8' -Body (@{prompt='Tìm phòng ở Đà Nẵng cho 2 người ngày mai'} | ConvertTo-Json -Compress)
# Terminal riêng
python -B scripts/geo_preview.py --gateway-port 18197 --port 18198
```

Chạy smoke test booking sau khi cài dependencies theo phần hồi quy. Ví dụ này chạy trên demo nghiệm thu. Chọn offset khác nếu ngày đã có booking thử. Bài test yêu cầu relay dừng trong lúc đối chiếu outbox chưa publish. Chạy ở terminal PowerShell mới, chỉ thao tác trên project demo mới tạo cho nghiệm thu.

```powershell
$env:PYTHONPATH = "$PWD/.venv/w15;$PWD/tests"
$env:COMPOSE_FILE = 'compose.yaml;compose.geo.yaml'
$env:HOTELGENIE_TEST_PROJECT = 'hotelgenie-geo-w15-product'
$env:HOTELGENIE_TEST_ENV = '.env.geo-w15-product'
$env:HOTELGENIE_TEST_GATEWAY = 'http://127.0.0.1:18187'
$compose = @('--env-file',$env:HOTELGENIE_TEST_ENV,'-p',$env:HOTELGENIE_TEST_PROJECT,'--profile','relay')
docker compose @compose stop booking-relay
if ($LASTEXITCODE) { throw 'Không dừng được relay của demo' }
try {
    @'
import test_core_api as core
from test_search_nearby_api import test_search_uses_real_catalog_and_availability

test_search_uses_real_catalog_and_availability()
_, hotels, _ = core.http("GET", core.HOTELS)
hotel = hotels["data"][0]
_, rooms, _ = core.http("GET", f"{core.HOTELS}/{hotel['id']}/rooms")
core.test_booking_contention((hotel, rooms["data"][0]), 10, 0)
'@ | python -B -
    if ($LASTEXITCODE) { throw 'Smoke test thất bại' }
} finally {
    docker compose @compose start booking-relay
}
```

## Xác minh Gemini live bằng PowerShell 7

Chạy từ worktree. Lệnh sử dụng khóa trong phiên hoặc đọc từ prompt che ký tự. Compose nhận khóa qua môi trường tiến trình. Khởi tạo lại Gateway sau khi đổi container AI để Nginx phân giải lại upstream. Khối `finally` khôi phục chế độ offline của demo ngay cả khi một request live lỗi.

```powershell
$ErrorActionPreference = 'Stop'
$env:GATEWAY_PORT = '18187'
$compose = @('-f','compose.yaml','-f','compose.geo.yaml','--env-file','.env.geo-w15-product',
             '-p','hotelgenie-geo-w15-product','--profile','moderation')
$gateway = 'http://127.0.0.1:18187'
if ([string]::IsNullOrWhiteSpace($env:GEMINI_API_KEY)) {
    $env:GEMINI_API_KEY = Read-Host 'GEMINI_API_KEY' -MaskInput
}
if ([string]::IsNullOrWhiteSpace($env:GEMINI_API_KEY)) { throw 'Cần khóa Gemini' }
$env:AI_PROVIDER = 'gemini'
$env:GEMINI_MODEL = 'gemini-3.5-flash-lite'
$env:AI_SEARCH_ATTEMPT_TIMEOUT_SECONDS = '5.5'
$env:AI_SEARCH_RETRY_BUDGET_SECONDS = '9'
$body = @{prompt='Tìm phòng ở Đà Nẵng cho 2 người ngày mai'} | ConvertTo-Json -Compress
try {
    docker compose @compose up -d --no-deps --wait ai-service ai-worker
    if ($LASTEXITCODE) { throw 'AI startup failed' }
    docker compose @compose up -d --no-deps --force-recreate --wait gateway
    if ($LASTEXITCODE) { throw 'Gateway startup failed' }
    $hotels = (Invoke-RestMethod "$gateway/api/v1/hotels?per_page=100").data
    if ($hotels.Count -ne 9) { throw 'Catalog khác snapshot' }
    $livePass = 0
    1..5 | ForEach-Object {
        $watch = [Diagnostics.Stopwatch]::StartNew()
        $result = Invoke-RestMethod "$gateway/api/v1/ai/searches" -Method Post `
            -ContentType 'application/json; charset=utf-8' -Body $body `
            -SkipHttpErrorCheck -StatusCodeVariable status -TimeoutSec 20
        $valid = $status -eq 200 -and $result.availability_verified -and $result.rooms.Count -gt 0
        if ($valid) {
            foreach ($room in $result.rooms) {
                if ($room.hotel_id -notin $hotels.id) { throw 'Phòng ngoài catalog' }
            }
            $livePass++
        }
        [pscustomobject]@{Attempt=$_; HTTP=$status; Milliseconds=$watch.ElapsedMilliseconds; Code=$result.code; Verified=$valid}
    }
    docker compose @compose logs --since 10m --no-color ai-service |
        Select-String 'gemini_search_attempt|request_completed'
    $nearby = Invoke-WebRequest "$gateway/api/v1/hotels/$($hotels[0].id)/nearby-places?category=food&radius_m=1000"
    if ($nearby.Headers['X-HotelGenie-Places-Origin'] -ne 'osm_snapshot') { throw 'Sai Places provider' }
    if ($livePass -eq 0) { throw 'Chưa có lượt Gemini live trả phòng đã xác minh' }
} finally {
    Remove-Item Env:GEMINI_API_KEY -ErrorAction SilentlyContinue
    $env:AI_PROVIDER = 'fake'
    docker compose @compose up -d --no-deps --wait ai-service ai-worker
    if ($LASTEXITCODE) { throw 'Không khôi phục được AI offline' }
    docker compose @compose up -d --no-deps --force-recreate --wait gateway
    if ($LASTEXITCODE) { throw 'Không khôi phục được Gateway' }
}
```

## Tái lập hồi quy tự động

Chạy ở worktree. Phần tích hợp dùng đúng image đã build cho demo `hotelgenie-geo-w15-product`. Mỗi suite ghi JUnit riêng, dùng hostname Docker riêng và dữ liệu seed riêng. Redis Streams round-trip dùng DB 1, còn các bài relay dùng DB 0. Redis persistence dùng một project riêng vì bài kiểm tra tự tái tạo container Redis và yêu cầu outbox ban đầu rỗng. Các cổng 18201–18406 và subnet 10.253.1–6 trong ví dụ cần còn trống.

```powershell
python -m pip install --target .venv/w15 -r tests/phase2-requirements.txt -r tests/review-requirements.txt -r tests/nearby-requirements.txt
$env:PYTHONPATH = "$PWD/.venv/w15"
$run = [guid]::NewGuid().ToString('N').Substring(0,8)
$temp = Join-Path $env:TEMP "hotelgenie-w15-$run"
python -B docs/contracts/validate_contracts.py
python -B -m pytest -q -p no:cacheprovider --basetemp="$temp-offline" --junitxml=.venv/w15-offline.xml tests/test_ai_search.py tests/test_ai_nearby.py tests/test_ai_moderation.py tests/test_review_service.py

$suites = @(
    @{ Name='core'; Port=18201; Files=@('core_api','search_nearby_api','review_api') }
    @{ Name='mod'; Port=18202; Files=@('review_moderation_integration') }
    @{ Name='relay'; Port=18203; Files=@('outbox_relay','redis_streams'); Stores=$true }
    @{ Name='consumer'; Port=18204; Files=@('booking_consumer'); Stores=$true }
    @{ Name='reliability'; Port=18205; Files=@('stream_reliability'); Stores=$true }
    @{ Name='relay-persistence'; Port=18206; Files=@('redis_persistence'); Stores=$true }
)
$roles = @{
    'migrate'='migrate'; 'auth-service'='auth-service'; 'hotel-service'='hotel-service'
    'booking-service'='booking-service'; 'review-service'='review-service'; 'ai-service'='ai-service'
    'booking-relay'='booking-service'; 'booking-consumer'='booking-service'
    'review-relay'='review-service'; 'review-consumer'='review-service'
    'ai-relay'='ai-service'; 'ai-worker'='ai-service'
}
$env:DEMO_SEED = '1'
$env:AI_PROVIDER = 'fake'
$env:PLACES_PROVIDER = 'seed'
foreach ($suite in $suites) {
    $name = $suite.Name
    $port = $suite.Port
    $env:GATEWAY_PORT = [string]$port
    $project = "hotelgenie-phase2-$name-w15-$run"
    $envFile = ".env.w15-$name-$run"
    python scripts/init_local_env.py --output $envFile --gateway-port $port
    if ($LASTEXITCODE) { throw "Không tạo được cấu hình $name" }
    $octet = $port - 18200
    $ipam = ".venv/w15-$name-$run-ipam.json"
    @{
        networks = @{
            backend = @{ ipam = @{ config = @(@{ subnet = "10.253.$octet.0/27" }) } }
            edge = @{ ipam = @{ config = @(@{ subnet = "10.253.$octet.32/27" }) } }
        }
    } | ConvertTo-Json -Depth 9 | Set-Content $ipam
    $files = @('compose.yaml')
    if ($suite.Stores) {
        $files += 'tests/compose.outbox-relay.yaml'
        $env:HOTELGENIE_TEST_PG_PORT = [string]($port + 100)
        $env:HOTELGENIE_TEST_REDIS_PORT = [string]($port + 200)
    }
    $env:COMPOSE_FILE = ($files + $ipam) -join ';'
    $env:HOTELGENIE_TEST_PROJECT = $project
    $env:HOTELGENIE_TEST_ENV = $envFile
    $env:HOTELGENIE_TEST_GATEWAY = "http://127.0.0.1:$port"
    if ($name -eq 'relay') {
        $env:HOTELGENIE_TEST_REDIS_URL = "redis://127.0.0.1:$($port + 200)/1"
    }
    if ($name -eq 'reliability') {
        $env:REDIS_CONNECT_TIMEOUT_SECONDS = '0.5'
        $env:REDIS_SOCKET_TIMEOUT_SECONDS = '0.5'
        $env:STREAM_CONSUMER_BLOCK_MS = '100'
        $env:STREAM_RECLAIM_IDLE_MS = '2000'
        $env:STREAM_HANDLER_TIMEOUT_MS = '500'
        $env:STREAM_RECLAIM_INTERVAL_SECONDS = '0.1'
    }
    $compose = @('--env-file',$envFile,'-p',$project)
    if ($name -eq 'mod') { $compose += @('--profile','moderation') }
    foreach ($role in $roles.Keys) {
        docker image tag "hotelgenie-geo-w15-product-$($roles[$role])" "$project-$role"
        if ($LASTEXITCODE) { throw "Không gán được image $role" }
    }
    try {
        docker compose @compose up --no-build -d --wait --wait-timeout 180
        if ($LASTEXITCODE) { throw "Không khởi động được stack $name" }
        $testFiles = @($suite.Files | ForEach-Object { "tests/test_$_.py" })
        python -B -c "import subprocess,sys; raise SystemExit(subprocess.call([sys.executable,*sys.argv[1:]],stdin=subprocess.DEVNULL))" -B -m pytest -q -p no:cacheprovider --basetemp="$temp-$name" --junitxml=".venv/w15-$name-$run.xml" @testFiles
        Write-Output "$name pytest exit $LASTEXITCODE"
    } finally {
        docker compose @compose down
        Remove-Item Env:HOTELGENIE_TEST_REDIS_URL -ErrorAction SilentlyContinue
        if ($name -eq 'reliability') {
            Remove-Item Env:REDIS_CONNECT_TIMEOUT_SECONDS, Env:REDIS_SOCKET_TIMEOUT_SECONDS, Env:STREAM_CONSUMER_BLOCK_MS, Env:STREAM_RECLAIM_IDLE_MS, Env:STREAM_HANDLER_TIMEOUT_MS, Env:STREAM_RECLAIM_INTERVAL_SECONDS
        }
    }
}
```
