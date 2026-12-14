# HotelGenie TV3 — Performance Test Suite (`tests/performance`)

Suite Locust dùng để đo hiệu năng API HotelGenie trên stack Docker Compose cô lập (không dùng DB/volume development, không gọi live Gemini hoặc live OSM/Overpass).

## 1. Cài đặt phụ thuộc

```powershell
.\.venv\Scripts\python.exe -m pip install -r tests/performance/requirements.txt
```

## 2. Khởi chạy stack test cô lập

Tạo file `.env` tạm ngoài repository (trong `$env:TEMP`) với cổng riêng (ví dụ `18088`), `DEMO_SEED=1`, `AI_PROVIDER=fake`, `PLACES_PROVIDER=seed`:

```powershell
$perfEnv = Join-Path $env:TEMP "hotelgenie-w15-perf.env"
python -B scripts/init_local_env.py --output $perfEnv --gateway-port 18088
docker compose --env-file $perfEnv -p hotelgenie-w15-perf up --build -d --wait --wait-timeout 180
```

## 3. Chạy toàn bộ bộ đo benchmark (`full`)

```powershell
python -B tests/performance/run_perf_suite.py `
  --host http://127.0.0.1:18088 `
  --project hotelgenie-w15-perf `
  --output-dir docs/week15/evidence/performance `
  --mode full
```

Suite chạy theo thứ tự: Warm-up (`10u/20s`) → Smoke (`5u/30s`) → `10u/60s` → `50u/120s` (Run 1) → `50u/120s` (Run 2) → `100u/120s` → Concurrency conflict probe (`10` threads cùng phòng/ngày kiểm tra phân biệt `409 BOOKING_OVERLAP` với `5xx`).

## 4. Kịch bản Live Demo ngắn cho TV1 (Locust Web UI)

Chạy an toàn ở mức tải nhẹ (`10 users`, spawn `2/s`, `45–60s`) để quan sát biểu đồ trực tiếp:

```powershell
.\.venv\Scripts\locust.exe -f tests/performance/locustfile.py `
  --host http://127.0.0.1:18088 `
  --web-host 127.0.0.1 --web-port 8089
```

Mở trình duyệt tại `http://127.0.0.1:8089`, nhập **Number of users = 10**, **Ramp up = 2**, **Run time = 45s**, nhấn **Start** và theo dõi tab **Charts** (*Total Requests per Second*, *Response Times (ms) - 50%/95%*, *Number of Users*, *Failures/s*).

Hoặc chạy bản headless nhanh lưu vào `$env:TEMP`:

```powershell
python -B tests/performance/run_perf_suite.py `
  --host http://127.0.0.1:18088 `
  --project hotelgenie-w15-perf `
  --output-dir "$env:TEMP\hotelgenie-live-demo" `
  --mode live-demo
```

## 5. Dọn dẹp stack cô lập sau khi đo

```powershell
docker compose --env-file $perfEnv -p hotelgenie-w15-perf down --volumes
Remove-Item -LiteralPath $perfEnv
```
