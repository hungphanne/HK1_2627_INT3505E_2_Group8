# HotelGenie · Chạy core API trên Windows

Cần Docker Desktop với Linux containers, Docker Compose v2+ và Python 3.12. Chạy trong root repo HotelGenie. Tạo file môi trường một lần. Lệnh tạo file sẽ báo lỗi nếu file đã tồn tại để tránh đổi mật khẩu của volume đang dùng.

```powershell
if (-not (Test-Path .env)) { python -B scripts/init_local_env.py }
docker compose --env-file .env -p hotelgenie-dev config --quiet
docker compose --env-file .env -p hotelgenie-dev up --build -d --wait --wait-timeout 150
docker compose --env-file .env -p hotelgenie-dev ps -a
curl.exe -fsS http://127.0.0.1:8080/healthz
curl.exe -i http://127.0.0.1:8080/api/v1/hotels
curl.exe -i http://127.0.0.1:8080/api/v1/users/me
curl.exe -i -X POST http://127.0.0.1:8080/internal/v1/availability/check
python tests/smoke.py --project hotelgenie-dev --env-file .env
```

Health và catalog trả 200. Hồ sơ thiếu token trả 401 và internal từ ingress trả 404. Review, AI và Places còn scaffold. Dùng `docker compose --env-file .env -p hotelgenie-dev logs migrate` để xem trạng thái version và seed. `docker compose --env-file .env -p hotelgenie-dev run --rm --no-deps migrate` kiểm tra chạy lại trên cùng DB. Nâng cấp baseline Phase 1 bằng `up --build` cùng env và project để migration 003 áp dụng trên volume hiện có.

Cần Docker Desktop với Linux containers, Docker Compose v2+ và Python 3.12. Chạy trong root repo HotelGenie.

Chỉ Gateway publish port. Dùng `--gateway-port` khi tạo ENV khác và `--gateway` tương ứng khi chạy smoke. `DEMO_SEED=1` bật catalog minh họa; `DEMO_SEED=0` dùng schema trống và không chạy bài smoke đếm 2 khách sạn/8 phòng.

Dùng lại cùng file ENV và Compose project để giữ volume PostgreSQL và Redis qua `down` rồi `up`. Không sử dụng `down -v` khi muốn giữ dữ liệu development.

Nếu nâng cấp stack cũ còn gắn anonymous volume cho Redis, chuyển dữ liệu trước lần recreate đầu tiên. Tham khảo [Runbook chuyển volume Redis](../week14/wp1/REDIS-HANDOVER.md#chuyển-anonymous-volume-sang-named-volume).

Bootstrap dùng mật khẩu PostgreSQL admin chỉ trong DB và job migration. Năm app dùng DB login theo schema, cùng JWT key local chỉ truyền tới các service cần xác minh. Cấu hình local không dùng cho production. Không chia sẻ file env, output của `docker compose config` đầy đủ hoặc output inspect chứa environment.

Kiểm tra hợp đồng trong virtual environment riêng.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r docs/contracts/requirements.txt
.\.venv\Scripts\python.exe -B docs/contracts/validate_contracts.py
```

## Kiểm thử tích hợp trên stack riêng

Dùng project mới có tiền tố `hotelgenie-phase2-`, cổng loopback còn trống, ENV dưới `$env:TEMP` và DB test có seed. Pytest có ca tạm dừng service để xác minh 503. Cài `tests/phase2-requirements.txt` vào venv trước khi chạy. Nếu cần IPAM override, đặt `COMPOSE_FILE` cho toàn phiên để tiến trình Compose con của Pytest cùng dùng cấu hình đó.

```powershell
$runId = [guid]::NewGuid().ToString('N').Substring(0, 10)
$project = "hotelgenie-phase2-core-$runId"
$port = 18084 # Chọn cổng loopback đang trống.
$testEnv = Join-Path $env:TEMP "$project.env"
$reportDir = Join-Path $env:LOCALAPPDATA "HotelGenie\test-reports\$project"
New-Item -ItemType Directory -Path $reportDir | Out-Null
$compose = @('--env-file', $testEnv, '-p', $project)
python -B scripts/init_local_env.py --output $testEnv --gateway-port $port
if ($LASTEXITCODE) { throw 'Không tạo được ENV kiểm thử' }
try {
    docker compose @compose up --build -d --wait --wait-timeout 150
    if ($LASTEXITCODE) { throw 'Không khởi động được stack kiểm thử' }
    $env:HOTELGENIE_TEST_PROJECT = $project
    $env:HOTELGENIE_TEST_ENV = $testEnv
    $env:HOTELGENIE_TEST_GATEWAY = "http://127.0.0.1:$port"
    .\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider "--junitxml=$reportDir\core.xml" tests/test_core_api.py
    if ($LASTEXITCODE) { throw 'Core Pytest thất bại. Xem JUnit report.' }
} finally {
    docker compose @compose ps -a | Set-Content -Encoding utf8 "$reportDir\compose-status.txt"
    docker compose @compose down
    if ($LASTEXITCODE) { Write-Warning 'Compose cleanup chưa hoàn tất. Giữ ENV để thử lại.' }
    else { Remove-Item -LiteralPath $testEnv }
}
```

Lưu JUnit, Newman JSON và trạng thái Compose trước khi chạy `down`. Giữ report ngoài TEMP nếu cần tra cứu lại. Chỉ giữ stack khi cần điều tra cụ thể và ghi rõ lý do. `down` dọn container và network của project test. Trước khi xóa một volume, xác minh nó được tạo cho đúng project của lần test này, chỉ chứa dữ liệu test có thể tái tạo và không còn container tham chiếu. Xóa theo tên volume đã xác minh. Giữ ENV cần thiết trong archive riêng nếu còn giữ volume để điều tra. Duy trì một `.env` development tại root và giữ `.env.example` trong Git.
