# Khả năng phục hồi của AI Search

## Sự cố và bằng chứng ban đầu

Gemini `gemini-3.5-flash-lite` trả HTTP 503 gián đoạn. Gọi trực tiếp từ Windows trả HTTP 200, gọi từ Docker trả HTTP 200 trong 1,596 giây, và LiveGeminiAdapter trả JSON có cấu trúc trong 3,665 giây. AI Search qua Gateway từng trả HTTP 200 với bộ lọc đúng và phòng còn trống.

| Lần | HTTP | Thời gian đầu cuối (giây) |
| --- | --- | --- |
| 1 | 503 | 1,271 |
| 2 | 200 | 1,190 |
| 3 | 200 | 4,508 |
| 4 | 503 | 4,433 |
| 5 | 200 | 5,006 |

Tỷ lệ quan sát trước thay đổi là 3/5 thành công (60%) và 2/5 lỗi (40%). Log `ai_provider_unavailable: Gemini API HTTP 503` xác nhận Gemini trả 503. Trước thay đổi, adapter chuyển lỗi từ lần gọi duy nhất thành HTTP 503 của AI Search. Nguyên nhân bên trong Gemini chưa xác định và năm mẫu không đủ để quy kết cho hạn mức Free Tier.

## Retry, hợp đồng API và log

- AI Search gọi Gemini tối đa ba lần cho HTTP 500, 502, 503 và lỗi kết nối có thể phục hồi, ví dụ reset, refused hoặc DNS tạm thời. Timeout mạng và HTTP 504 chỉ được thử lại khi còn đủ ngân sách.
- Chờ 0,5 giây rồi 1 giây, mỗi lần cộng jitter đều từ 0 đến 0,25 giây. Sau khoảng chờ phải dự kiến còn ít nhất một giây. HTTP 400, 401, 403, 404, 429, lỗi TLS chứng chỉ và JSON hoặc bộ lọc sai không vào vòng retry.
- Khi dừng, HTTP 503 từ Gemini vẫn trả `503 AI_PROVIDER_UNAVAILABLE`. Timeout trả `504 AI_PROVIDER_TIMEOUT`, lỗi dữ liệu hoặc HTTP vĩnh viễn trả `502 AI_PROVIDER_ERROR`, và giới hạn tần suất trả `429 AI_RATE_LIMITED` cùng `Retry-After: 5`. Hotel Service lỗi vẫn trả `503 DEPENDENCY_UNAVAILABLE`.
- Vòng retry chỉ bao quanh thao tác đọc bộ lọc Gemini. AI Search dùng Hotel Service để lấy khách sạn và phòng. Tìm kiếm thủ công đi thẳng đến Hotel Service qua Gateway. AI Search dùng provider fake khi được cấu hình rõ ràng hoặc theo mặc định offline.
- Log JSON `gemini_search_attempt` theo từng lần gọi gồm ID yêu cầu do dịch vụ tạo, provider, model, số lần, HTTP upstream nếu có, nhóm lỗi, độ trễ, thời gian chờ và kết quả `retry`, `success` hoặc `failure`. `success` tại đây là Gemini trả bộ lọc hợp lệ. HTTP cuối của AI Search nằm trong sự kiện `request_completed`.
- Khóa Gemini Search nằm trong header xác thực và không được ghi log. Adapter Search bỏ log thân phản hồi và không chép chi tiết exception sang log route. Hotel client bỏ query và nội dung exception khỏi log. Adapter giải thích Nearby và adapter moderation bỏ thân lỗi HTTP khỏi exception.

## Ngân sách thời gian

| Thành phần | Ngân sách |
| --- | --- |
| `AI_SEARCH_ATTEMPT_TIMEOUT_SECONDS` | 5,5 giây mặc định. Timeout socket bằng giá trị nhỏ nhất giữa cấu hình này, `AI_REQUEST_TIMEOUT_SECONDS` và ngân sách Gemini còn lại. |
| `AI_SEARCH_RETRY_BUDGET_SECONDS` | 9 giây mặc định, tối đa 10 giây qua cấu hình route, bao gồm chờ retry. |
| AI Search live | 13 giây từ khi vào route. Các lượt đọc danh mục và phòng chia sẻ phần còn lại, mỗi lượt tối đa 8 giây và không mở lượt mới sau deadline. |
| Booking | Hotel Service gọi kiểm tra availability với timeout socket 2 giây. AI Service không gọi trực tiếp Booking. |
| Nginx | Kết nối upstream 2 giây và chờ đọc upstream 15 giây. Ngân sách Search 13 giây chừa khoảng đệm cho Gateway. |
| Gunicorn | Một worker và bốn thread theo Dockerfile, timeout mặc định 30 giây cho worker. Đây là cơ chế giám sát worker. |

Đồng hồ monotonic dùng để tính ngân sách, thời gian chờ và độ trễ. Mốc 5,5 giây bao phủ độ trễ đầu cuối dài nhất trong mẫu đã cung cấp (5,006 giây) trong khi lần gọi đầu còn có thể nhường ngân sách cho retry. Mặc định 9 giây cho Gemini để lại khoảng 4 giây cho danh mục và availability khi dùng hết ngân sách provider. `AI_REQUEST_TIMEOUT_SECONDS=10` tiếp tục áp dụng cho Nearby và cấu hình worker moderation dùng timeout riêng 6 giây.

## Kiểm thử và đối chiếu

Fixture offline cố định jitter ở 0,125 giây, dùng đồng hồ và sleep giả, và mô phỏng trực tiếp kết quả HTTP của Gemini. Các ca bao gồm thành công ngay, 503 rồi thành công, 500 và 502 rồi thành công, ba lần 503, reset/refused, timeout rồi thành công, timeout hết ngân sách, lỗi HTTP vĩnh viễn, 429, JSON sai, bộ lọc sai, hợp đồng API, log đã lọc, và ngân sách dùng chung cho các lượt đọc Hotel. Bộ hồi quy Search hiện có kiểm tra provider fake và cách xử lý danh mục.

| Bộ kiểm thử đã chạy | Đạt | Lỗi | Bỏ qua |
| --- | ---: | ---: | ---: |
| Search, Nearby và moderation offline | 143 | 0 | 0 |
| Search/Nearby Gateway và Core API trên Compose cách ly, dùng fake và seed | 19 | 0 | 0 |
| Lượt thử ngay sau khi tái tạo riêng container AI | 0 | 3 | 0 |
| Search/Nearby Gateway và Core API sau khi khởi động lại toàn bộ project với image cuối | 19 | 0 | 0 |

Lần chạy offline đầu tiên bằng Python hệ thống dừng khi thu thập bài kiểm thử vì thiếu Flask. Sau khi cài dependency vào môi trường ảo, toàn bộ bộ kiểm thử offline chạy thành công. Build Compose từ thư mục gốc của worktree gặp lỗi truy cập cache pytest trên Windows. Build từ bản sao đầu vào Git trong worktree thành công và dùng volume PostgreSQL mới. Khi chỉ tái tạo container AI giữa các lượt kiểm tra, Gateway trả `503 SERVICE_UNAVAILABLE` ở ba ca trỏ tới AI dù container AI đã healthy. Kết quả này phù hợp với việc Gateway còn giữ địa chỉ upstream cũ sau khi container được thay thế.

Sau lượt kiểm tra cuối, dừng AI Service trong project cách ly rồi gọi `GET /api/v1/hotels?per_page=1` qua Gateway vẫn trả HTTP 200. Project kiểm thử đã được dừng và các container đã được gỡ.

| Phép thử | Trước thay đổi | Sau thay đổi |
| --- | --- | --- |
| 503 rồi 200, mô phỏng | Dừng ở 503 đầu tiên theo luồng cũ | HTTP 200 sau hai lần gọi |
| 500, 502 rồi 200, mô phỏng | Dừng ở 500 upstream đầu tiên theo luồng cũ | HTTP 200 sau ba lần gọi |
| 503 liên tục, mô phỏng | HTTP 503 sau một lần gọi | HTTP 503 sau ba lần gọi nếu đủ ngân sách |

### Kết quả live sau triển khai

Lượt xác minh sau triển khai gọi tuần tự năm request AI Search qua Gateway với model `gemini-3.5-flash-lite`. Project Docker Compose cách ly khởi động và dọn dẹp thành công. Tìm kiếm khách sạn thủ công qua Gateway trả HTTP 200.

| Lần | HTTP đầu cuối | Độ trễ (ms) | Số lần gọi Gemini | HTTP upstream quan sát | `RetryRecovered` | `AvailabilityVerified` |
| --- | ---: | ---: | ---: | --- | --- | --- |
| 1 | 200 | 1380 | 1 | — | False | True |
| 2 | 200 | 1105 | 1 | — | False | True |
| 3 | 200 | 4575 | 1 | — | False | True |
| 4 | 200 | 2562 | 2 | 503 → 200 | True | True |
| 5 | 200 | 1103 | 1 | — | False | True |

Request ID của lần 4 là `d88af834-0a90-4f66-b351-260624880e7e`. Gemini trả HTTP 503 ở lần gọi đầu và HTTP 200 ở lần gọi lại. Gateway trả HTTP 200 cho request này. Toàn bộ mẫu có **1 request phục hồi nhờ retry**, và độ trễ đầu cuối trung bình là **2145 ms**.

| Mẫu live | Thành công | Lỗi |
| --- | ---: | ---: |
| Baseline trước thay đổi | 3/5 (60%) | 2/5 (40%) |
| Sau triển khai | 5/5 (100%) | 0/5 (0%) |

Mỗi mẫu chỉ có năm request. Tỷ lệ thành công 100% là kết quả quan sát của lượt kiểm thử này, chưa đủ để ước tính độ tin cậy dài hạn hay cam kết SLA 100%. Ca phục hồi ở lần 4 là quan sát từ Gemini thật, tách biệt với các ca mô phỏng ở trên.

### Giới hạn và rủi ro vận hành

Retry có thể tăng độ trễ, tăng số lần gọi Gemini và giữ thread lâu hơn trong sự cố diện rộng. Chỉ số phục hồi quan sát từ mô phỏng hoặc một mẫu live nhỏ không dự báo tỷ lệ thành công dài hạn. Timeout của urllib là timeout socket, nên DNS hệ điều hành, nhiều pha mạng hoặc phản hồi gửi từng phần có thể làm lời gọi đang chạy vượt mốc; kiểm tra monotonic chặn lượt mới và ngăn sử dụng kết quả thành công đã quá hạn. Gateway vẫn áp dụng timeout transport của nó. Nhiều khách sạn có thể dùng hết phần ngân sách downstream và trả `DEPENDENCY_UNAVAILABLE`.

## Tệp thay đổi

- `.env.example`, `compose.yaml` cung cấp hai biến môi trường riêng cho AI Search.
- `services/ai-service/app/adapters/gemini_live.py` xử lý retry, deadline và log.
- `services/ai-service/app/api/routes.py`, `services/ai-service/app/clients/hotel_client.py` áp dụng ngân sách Search và giữ hợp đồng HTTP.
- `services/ai-service/app/adapters/gemini_moderation_live.py`, `services/ai-service/app/adapters/places_explainer_live.py` lọc thân lỗi Gemini.
- `tests/test_ai_search.py` kiểm thử mô phỏng và hồi quy. `AI-RESILIENCE.md` ghi lại cấu hình, kiểm thử và lệnh chạy.

## Lệnh tái hiện PowerShell

```powershell
Set-Location 'D:\HK1_2627_INT3505E_2_Group8\.worktrees\ai-resilience'
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r tests/nearby-requirements.txt -r services/requirements.txt
.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider tests/test_ai_search.py tests/test_ai_nearby.py tests/test_ai_moderation.py

$env:HOTELGENIE_TEST_PROJECT = 'hotelgenie-phase2-ai-resilience-local'
$env:HOTELGENIE_TEST_ENV = '.env.ai-resilience-local'
$env:HOTELGENIE_TEST_GATEWAY = 'http://127.0.0.1:18094'
$env:GATEWAY_PORT = '18094'
$env:AI_PROVIDER = 'fake'
$env:PLACES_PROVIDER = 'seed'
python scripts/init_local_env.py --output $env:HOTELGENIE_TEST_ENV --gateway-port 18094
docker compose --env-file $env:HOTELGENIE_TEST_ENV -p $env:HOTELGENIE_TEST_PROJECT up --build -d --wait --wait-timeout 150
.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider tests/test_search_nearby_api.py tests/test_core_api.py
docker compose --env-file $env:HOTELGENIE_TEST_ENV -p $env:HOTELGENIE_TEST_PROJECT down
```

### Gemini thật qua Gateway

Chạy bằng PowerShell 7 trong worktree trên. Project riêng dùng cổng 18095 và volume PostgreSQL riêng. Lệnh sao chép đầu vào build đang được Git theo dõi sang thư mục tạm trong worktree để Docker không phải mở cache local. Nhập khóa ở lời nhắc ẩn. Tệp env chỉ chứa thông tin phát triển ngẫu nhiên và để trống khóa Gemini.

```powershell
Set-Location 'D:\HK1_2627_INT3505E_2_Group8\.worktrees\ai-resilience'
$project = 'hotelgenie-ai-resilience-live-check'
$envFile = '.env.ai-resilience-live-check'
if (-not (Test-Path -LiteralPath $envFile)) {
    python scripts/init_local_env.py --output $envFile --gateway-port 18095
    if ($LASTEXITCODE -ne 0) { throw 'Could not initialize isolated environment' }
}
$stage = '.venv/ai-live-docker-context'
New-Item -ItemType Directory -Path $stage -Force | Out-Null
git ls-files -- .dockerignore compose.yaml services infra docs/data-design docs/contracts/events gateway |
    ForEach-Object {
        $target = Join-Path $stage $_
        New-Item -ItemType Directory -Path (Split-Path $target) -Force | Out-Null
        Copy-Item -LiteralPath $_ -Destination $target -ErrorAction Stop
    }
$env:GATEWAY_PORT = '18095'
$env:AI_PROVIDER = 'gemini'
$env:PLACES_PROVIDER = 'seed'
$env:GEMINI_MODEL = 'gemini-3.5-flash-lite'
$env:AI_SEARCH_ATTEMPT_TIMEOUT_SECONDS = '5.5'
$env:AI_SEARCH_RETRY_BUDGET_SECONDS = '9'
$env:GEMINI_API_KEY = Read-Host 'Gemini API key' -MaskInput
if ([string]::IsNullOrWhiteSpace($env:GEMINI_API_KEY)) { throw 'Gemini API key is required' }
$composeArgs = @('compose', '-f', (Join-Path $stage 'compose.yaml'),
    '--env-file', (Resolve-Path -LiteralPath $envFile).Path, '-p', $project)
try {
    docker @composeArgs up --build -d --wait --wait-timeout 150
    if ($LASTEXITCODE -ne 0) { throw 'Compose startup failed' }
    $base = 'http://127.0.0.1:18095'
    $body = @{prompt = 'Tìm phòng ở Đà Nẵng cho 2 người từ ngày mai đến ngày kia'} | ConvertTo-Json -Compress
    $samples = foreach ($run in 1..5) {
        $timer = [System.Diagnostics.Stopwatch]::StartNew()
        $response = Invoke-WebRequest "$base/api/v1/ai/searches" -Method Post `
            -ContentType 'application/json; charset=utf-8' -Body $body `
            -TimeoutSec 20 -SkipHttpErrorCheck
        $timer.Stop()
        $requestId = [string]($response.Headers['X-Request-ID'] | Select-Object -First 1)
        $attempts = @(docker @composeArgs logs --no-color --no-log-prefix ai-service 2>&1 |
            ForEach-Object {
                if ("$_" -match '(\{"event": "gemini_search_attempt".*\})') {
                    $entry = $Matches[1] | ConvertFrom-Json
                    if ($entry.request_id -eq $requestId) { $entry }
                }
            })
        $status = [int]$response.StatusCode
        $result = $response.Content | ConvertFrom-Json
        [pscustomobject]@{
            Run = $run
            RequestId = $requestId
            Status = $status
            LatencyMs = [math]::Round($timer.Elapsed.TotalMilliseconds)
            Attempts = $attempts.Count
            UpstreamStatuses = ($attempts | ForEach-Object {
                if ($null -ne $_.http_status) { $_.http_status } else { $_.error_category }
            }) -join ','
            RetryRecovered = ($status -eq 200 -and $attempts.Count -gt 1)
            AvailabilityVerified = $result.availability_verified
        }
        if ($status -eq 429) { break }
        if ($run -lt 5) { Start-Sleep -Seconds 2 }
    }
    $samples | Format-Table -AutoSize
    $total = @($samples).Count
    $successes = @($samples | Where-Object Status -eq 200).Count
    [pscustomobject]@{
        Requests = $total
        RetryRecoveries = @($samples | Where-Object RetryRecovered).Count
        SuccessRate = '{0:P1}' -f ($successes / $total)
        ErrorRate = '{0:P1}' -f (($total - $successes) / $total)
    }
    $manual = Invoke-WebRequest "$base/api/v1/hotels?per_page=1" -TimeoutSec 10 -SkipHttpErrorCheck
    "Manual hotel search HTTP $($manual.StatusCode)"
} finally {
    docker @composeArgs down
    Remove-Item Env:GEMINI_API_KEY -ErrorAction SilentlyContinue
}
```
