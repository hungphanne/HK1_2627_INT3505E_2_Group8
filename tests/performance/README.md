# HotelGenie TV3 — Performance Test Suite (`tests/performance`)

Suite Locust dùng để đo hiệu năng API HotelGenie trên stack Docker Compose cô lập (không dùng DB/volume development, không gọi live Gemini hoặc live OSM/Overpass).

## 1. Cài đặt phụ thuộc

> Bắt buộc có `tzdata` để `ZoneInfo("Asia/Ho_Chi_Minh")` hoạt động trên Windows (Python 3.13/3.14) không phát sinh exception.

```powershell
.\.venv\Scripts\python.exe -m pip install -r tests/performance/requirements.txt
```

## 2. Khởi chạy stack test cô lập

Tạo file `.env` tạm ngoài repository (trong `$env:TEMP`) với cổng riêng (`18088`), `DEMO_SEED=1`, `AI_PROVIDER=fake`, `PLACES_PROVIDER=seed`:

```powershell
$perfEnv = Join-Path $env:TEMP "hotelgenie-w15-perf.env"
.\.venv\Scripts\python.exe -B scripts/init_local_env.py --output $perfEnv --gateway-port 18088
docker compose --env-file $perfEnv -p hotelgenie-w15-perf up --build -d --wait --wait-timeout 180
```

## 3. Chế độ dữ liệu (`--catalog-mode`) & Điều kiện nghiệm thu

- `--catalog-mode auto` *(mặc định)*: tự động gọi phân trang `GET /api/v1/hotels` và `GET /api/v1/hotels/{id}/rooms` để lấy toàn bộ `hotel_id`, `room_id` active và danh sách `city` đang có (phù hợp với dataset mới 20–30 khách sạn tại Đà Nẵng).
- `--catalog-mode seed`: dùng cố định 2 khách sạn / 8 phòng theo `002_demo_seed.sql` để tái hiện đúng baseline cũ.
- Khi `POST /api/v1/bookings` trả HTTP `201`, script kiểm tra bắt buộc `id` phải là UUID hợp lệ trước khi ghi nhận thành công và chạy `PATCH` hủy phòng.
- `run_perf_suite.py` kiểm tra preflight timezone + điều kiện nghiệm thu bắt buộc **`total_exceptions == 0`** (từ `*_exceptions.csv`), `smoke` không có HTTP failure, và `conflict_probe` pass ở mode `full`.

## 4. Chạy bộ đo tự động (`full` / `smoke`) hoặc unit test offline

```powershell
# Kiểm tra helper offline (không cần Docker)
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/performance/test_perf_helpers.py

# Chạy toàn bộ bộ đo benchmark (Warm-up -> Smoke -> 10u -> 50u x2 -> 100u -> Conflict Probe)
.\.venv\Scripts\python.exe -B tests/performance/run_perf_suite.py `
  --host http://127.0.0.1:18088 `
  --project hotelgenie-w15-perf `
  --output-dir docs/week15/evidence/performance `
  --mode full `
  --catalog-mode auto
```

## 5. Kịch bản Live Demo ngắn cho TV1 (Locust Web UI)

Chạy an toàn ở mức tải nhẹ (`10 users`, `Ramp up = 2`, `Run time = 45s`) để quan sát biểu đồ trực tiếp:

```powershell
# Tùy chọn nếu muốn ép seed cố định thay vì auto: $env:PERF_CATALOG_MODE = "seed"
.\.venv\Scripts\locust.exe -f tests/performance/locustfile.py `
  --host http://127.0.0.1:18088 `
  --web-host 127.0.0.1 --web-port 8089
```

Mở trình duyệt tại `http://127.0.0.1:8089`, nhập **Number of users = 10**, **Ramp up = 2**, **Run time = 45s**, nhấn **Start** và theo dõi tab **Charts** (*Total Requests per Second*, *Response Times (ms) - 50%/95%*, *Number of Users*, *Failures/s*) cùng tab **Exceptions** (`0`).

Hoặc chạy bản headless nhanh lưu vào `$env:TEMP\hotelgenie-live-demo`:

```powershell
.\.venv\Scripts\python.exe -B tests/performance/run_perf_suite.py `
  --host http://127.0.0.1:18088 `
  --project hotelgenie-w15-perf `
  --output-dir "$env:TEMP\hotelgenie-live-demo" `
  --mode live-demo `
  --catalog-mode auto
```

## 6. Dọn dẹp stack cô lập sau khi đo

```powershell
docker compose --env-file $perfEnv -p hotelgenie-w15-perf down --volumes
Remove-Item -LiteralPath $perfEnv -ErrorAction SilentlyContinue
```
