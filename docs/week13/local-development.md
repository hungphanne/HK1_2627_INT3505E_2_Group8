# HotelGenie · Chạy core API trên Windows

Cần Docker Desktop với Linux containers, Docker Compose v2+ và Python 3.12. Chạy trong root repo HotelGenie. Tạo file môi trường một lần. Lệnh tạo file sẽ báo lỗi nếu file đã tồn tại để tránh đổi mật khẩu của volume đang dùng.

```powershell
python scripts/init_local_env.py
docker compose -p hotelgenie-dev config --quiet
docker compose -p hotelgenie-dev up --build -d --wait --wait-timeout 150
docker compose -p hotelgenie-dev ps -a
curl.exe -fsS http://127.0.0.1:8080/healthz
curl.exe -i http://127.0.0.1:8080/api/v1/hotels
curl.exe -i http://127.0.0.1:8080/api/v1/users/me
curl.exe -i -X POST http://127.0.0.1:8080/internal/v1/availability/check
python tests/smoke.py --project hotelgenie-dev
```

Health và catalog trả 200. Hồ sơ thiếu token trả 401 và internal từ ingress trả 404. Review, AI và Places còn scaffold. Dùng `docker compose -p hotelgenie-dev logs migrate` để xem trạng thái version và seed. `docker compose -p hotelgenie-dev run --rm --no-deps migrate` kiểm tra chạy lại trên cùng DB. Nâng cấp baseline Phase 1 bằng `up --build` cùng env và project để migration 003 áp dụng trên volume hiện có.

Chỉ Gateway publish port. Dùng `--gateway-port` khi tạo env khác và `--gateway` tương ứng khi chạy smoke. `DEMO_SEED=1` bật catalog minh họa; `DEMO_SEED=0` dùng schema trống và không chạy bài smoke đếm 2 khách sạn/8 phòng. Dùng lại cùng ENV và Compose project để giữ volume PostgreSQL và Redis qua `down` rồi `up`. Tránh `down -v` với development. Nếu nâng cấp stack cũ còn gắn anonymous volume cho Redis, chuyển dữ liệu trước lần recreate đầu tiên. [Runbook chuyển volume Redis](../week14/wp1/REDIS-HANDOVER.md#chuyển-anonymous-volume-sang-named-volume)

Bootstrap dùng mật khẩu PostgreSQL admin chỉ trong DB và job migration. Năm app dùng DB login theo schema, cùng JWT key local chỉ truyền tới các service cần xác minh. Cấu hình local không dùng cho production. Không chia sẻ file env, output của `docker compose config` đầy đủ hoặc output inspect chứa environment.

Kiểm tra hợp đồng trong virtual environment riêng.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r docs/contracts/requirements.txt
.\.venv\Scripts\python.exe -B docs/contracts/validate_contracts.py
```

## Kiểm thử tích hợp trên stack riêng

Bộ Pytest gọi Gateway thực, dùng SQL kiểm tra PostgreSQL và tạm dừng các service của stack test để xác minh 503. Dùng tên project riêng bắt đầu bằng `hotelgenie-phase2-`, file env riêng và port loopback còn trống. Chỉ chạy suite trên DB thử nghiệm có seed.

```powershell
python -B scripts/init_local_env.py --output .env.phase2-core --gateway-port 18084
docker compose --env-file .env.phase2-core -p hotelgenie-phase2-core up --build -d --wait --wait-timeout 150
.\.venv\Scripts\python.exe -m pip install -r tests/phase2-requirements.txt
$env:HOTELGENIE_TEST_PROJECT = 'hotelgenie-phase2-core'
$env:HOTELGENIE_TEST_ENV = '.env.phase2-core'
$env:HOTELGENIE_TEST_GATEWAY = 'http://127.0.0.1:18084'
.\.venv\Scripts\python.exe -B -m pytest -q -s -rA tests/test_core_api.py
python -B tests/smoke.py --project hotelgenie-phase2-core --env-file .env.phase2-core --gateway http://127.0.0.1:18084
```

Suite hiển thị method, path, status và mã lỗi. Token, mật khẩu và nội dung login chỉ được giữ trong bộ nhớ. Tắt stack bằng `docker compose --env-file .env.phase2-core -p hotelgenie-phase2-core down` nếu cần giải phóng port. Lệnh này giữ volume.
