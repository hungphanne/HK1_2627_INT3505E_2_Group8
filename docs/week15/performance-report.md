# HotelGenie Week 15 — Performance Testing Report & Evidence

**Phiên bản kiểm thử (SHA):** `4d18679b637c17ce01d3460b71edd61d4c4a5ee2` (`origin/integration/w15-product`)  
**Nhánh làm việc:** `docs/w15-quality` (PR vào `integration/w15-product`)  
**Ngày thực hiện:** 15/12/2026 (`15:39–15:48 UTC`)  
**Người thực hiện:** Bạch Mai Phương (`24021599`)

---

## 1. Môi trường, dữ liệu và thiết kế workload

### 1.1. Môi trường chạy (stack cô lập hoàn toàn)
- **Host & Locust:** Windows PowerShell 5.1, Python `3.14.10`, **Locust `2.47.0`**, `tzdata 2026.6`.
- **Docker Compose stack cô lập:** Project `hotelgenie-geo-w15-perf-912c603c`, cổng loopback riêng `http://127.0.0.1:18188`, file ENV tạm ngoài repository (`$env:TEMP`), Docker Desktop `29.10.1` Linux containers (giới hạn RAM container 3,772 GiB). Stack được tắt bằng `docker compose down` ngay sau khi đo, không chạm stack demo.
- **Cấu hình runtime của các service (`compose.yaml` & Dockerfiles):**
  - Gateway: `nginx:1.28-alpine` (`proxy_connect_timeout 2s`, `proxy_read_timeout 15s`, `client_max_body_size 64k`).
  - Mỗi Flask service (`auth-service`, `hotel-service`, `booking-service`, `review-service`, `ai-service`): **`gunicorn --workers 1 --threads 4`** (1 process × 4 threads).
  - Database & cache: `postgres:16-alpine`, `redis:7-alpine` (`--appendonly yes --appendfsync always`).
  - Provider: `AI_PROVIDER=fake`, `PLACES_PROVIDER=seed` (không gọi API Gemini/OSM ngoài).
- **Dataset (Catalog tích hợp — `--catalog-mode auto`):**
  - `DEMO_SEED=1` (2 khách sạn / 8 phòng) **+ `scripts/geodata.py import`** (9 khách sạn Đà Nẵng / 18 phòng từ `docs/data-design/danang_snapshot.json`) = **11 khách sạn / 26 phòng active** được `locustfile.py` tự động phát hiện qua API phân trang công khai.

### 1.2. Thiết kế workload (`tests/performance/locustfile.py`)
- **Tỷ lệ đọc/ghi mục tiêu: 90% Read / 10% Write** (mỗi 95 lượt task sinh ~100 HTTP requests khi 0% lỗi):
  - `GET /api/v1/hotels` (weight 25) — duyệt catalog khách sạn.
  - `GET /api/v1/hotels [availability]` (weight 15) — tìm khách sạn còn phòng theo ngày (gọi nội bộ `hotel-service` → `booking-service`).
  - `GET /api/v1/hotels/[id]/rooms [availability]` (weight 25) — kiểm tra phòng trống của khách sạn (gọi nội bộ `hotel-service` → `booking-service`).
  - `GET /api/v1/hotels/[id]` (weight 20) — xem chi tiết khách sạn.
  - `GET /api/v1/rooms/[id]` (weight 5) — xem chi tiết phòng.
  - `POST /api/v1/bookings` + `PATCH /api/v1/bookings/[id]` (weight 5, tạo rồi hủy bằng slot ngày không trùng nhau để đo chi phí ghi thực tế tách biệt khỏi tranh chấp `409`).
- **Think time:** `between(0.5, 1.5)` giây; pool 5 tài khoản thật đăng nhập trước khi tạo tải; timeout client 16s.
- **Tách biệt 409 nghiệp vụ với 5xx hệ thống:** Ngoài 6 tier tải chính, `run_perf_suite.py` chạy thêm **`verify_conflict_probe.py`** (10 luồng đồng thời qua `Barrier` tranh đúng 1 phòng + 1 khoảng ngày).

---

## 2. Kết quả đo tổng hợp theo từng mức tải

Nguồn dữ liệu thô: [summary.json](evidence/performance/summary.json) và các file `*_stats.csv`, `*_failures.csv`, `*_exceptions.csv`, `*_breakdown.json` trong [docs/week15/evidence/performance/](evidence/performance/).

| Tier | Concurrent Users | Ramp-up | Thời lượng | Requests | Failures | Error Rate | Exceptions | Throughput (RPS) | p50 (ms) | p95 (ms) | p99 (ms) | Max (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `warmup` *(làm nóng)* | 10 | 5/s | 20s | 170 | 0 | 0,00% | 0 | 9,49 | 20 | 70 | 110 | 121 |
| `smoke` | 5 | 5/s | 30s | 137 | 0 | 0,00% | 0 | 4,85 | 21 | 54 | 62 | 73 |
| `tier_10u_60s` | 10 | 5/s | 60s | 578 | 0 | 0,00% | 0 | 9,83 | 20 | 72 | 130 | 222 |
| `tier_50u_120s_run1` | 50 | 10/s | 120s | 5.766 | 0 | 0,00% | 0 | 48,65 | 27 | 140 | 270 | 409 |
| `tier_50u_120s_run2` | 50 | 10/s | 120s | 5.809 | 0 | 0,00% | 0 | 48,99 | 27 | 150 | 360 | 811 |
| **`tier_100u_120s`** | **100** | **20/s** | **120s** | **9.962** | **19** | **0,19%** | **0** | **83,78** | **76** | **480** | **2.300** | **4.264** |

- **Điều kiện nghiệm thu (`summary.json` → `acceptance`):** **`PASSED`** (`total_exceptions = 0`, `smoke_zero_failures = true`, `conflict_probe_passed = true`).
- **Độ ổn định ở mức 50 users:** Hai lượt lặp `tier_50u_120s_run1` và `run2` cho kết quả rất nhất quán (`48,65` vs `48,99 RPS`, `p50 = 27 ms`, `p95 = 140–150 ms`, **0 lỗi**).

### 2.1. Chi tiết từng endpoint ở mức tải cao (`50u Run 1` vs `100u`)

| Endpoint | 50u Run 1: p50 / p95 (ms) | 50u Run 1: Fail | 100u: Reqs | 100u: p50 / p95 / p99 (ms) | 100u: Fail (Rate) | Loại lỗi quan sát |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `GET /api/v1/hotels` | 19 / 110 | 0 | 2.548 | 62 / 480 / 3.600 | 0 (0,00%) | — |
| `GET /api/v1/hotels [availability]` | 39 / 170 | 0 | 1.477 | 100 / **670** / 2.400 | **1** (0,07%) | `503 DEPENDENCY_UNAVAILABLE` |
| `GET /api/v1/hotels/[id]` | 17 / 110 | 0 | 2.001 | 57 / 430 / 2.200 | 0 (0,00%) | — |
| `GET /api/v1/hotels/[id]/rooms [availability]` | 37 / 170 | 0 | 2.510 | 93 / **530** / 2.400 | **2** (0,08%) | `503 DEPENDENCY_UNAVAILABLE` |
| `GET /api/v1/rooms/[id]` | 17 / 77 | 0 | 504 | 66 / 420 / 2.300 | 0 (0,00%) | — |
| `PATCH /api/v1/bookings/[id]` | 24 / 73 | 0 | 453 | **34 / 88 / 160** | **0 (0,00%)** | — |
| **`POST /api/v1/bookings`** | **51 / 250** | **0** | **469** | **120 / 1.000 / 2.700** | **16 (3,41%)** | **`503 DEPENDENCY_UNAVAILABLE`** |

### 2.2. Kết quả Conflict Probe (phân biệt 409 nghiệp vụ với 5xx hệ thống)
Nguồn: [conflict_probe.json](evidence/performance/conflict_probe.json).
- **Kịch bản:** 10 luồng đồng thời tranh đặt cùng 1 phòng Đà Nẵng (`994ef93e-9051-57d0-ad6c-0a6e1af7e5cd`), cùng ngày `2033-10-19 → 2033-10-20`, với 10 `Idempotency-Key` khác nhau.
- **Kết quả:** Đúng **1 × HTTP `201 CREATED`** (UUID hợp lệ), **9 × HTTP `409 BOOKING_OVERLAP`**, **0 × HTTP `5xx`**, và dọn hủy trả về `200`. Xác nhận exclusion constraint + advisory lock hoạt động chính xác dưới tranh chấp đồng thời.

---

## 3. Biểu đồ hiệu năng (sinh từ `summary.json` thật)

![Latency p50 vs p95 Across Load Tiers](evidence/performance/charts/latency_by_tier.png)

![Throughput (RPS) and Error Rate Across Load Tiers](evidence/performance/charts/throughput_and_errors.png)

![Per-Endpoint p95 Latency Comparison (50u vs 100u)](evidence/performance/charts/endpoint_p95_comparison.png)

---

## 4. So sánh với baseline cũ (`3aba9e1` trong PR #22)

| Tiêu chí | Baseline lịch sử PR #22 (`3aba9e1`, seed 2 KS / 8 phòng) | **Bản tích hợp hiện tại (`4d18679`, catalog Đà Nẵng + seed = 11 KS / 26 phòng)** |
| --- | --- | --- |
| `50 users` (120s) — p95 | 250–290 ms | **140–150 ms** (0% lỗi, 48,65–48,99 RPS) |
| `100 users` (120s) — p95 | 2.300 ms | **480 ms** (p99 = 2.300 ms, 83,78 RPS) |
| `100 users` (120s) — Lỗi HTTP 503 | 65 lỗi HTTP 503 | **19 lỗi HTTP 503 (0,19%)** (`16 POST /bookings` + `3 availability GET`) |
| `Conflict Probe` (10 luồng) | 1 × 201 + 9 × 409 | **1 × 201 + 9 × 409, 0 × 5xx** |

*(Lưu ý: hai lần đo khác phiên bản code, khác kích thước catalog và chạy trên máy/tải host khác thời điểm, nên bảng so sánh dùng để đối chiếu xu hướng hành vi hệ thống chứ không coi là benchmark phần cứng giống hệt nhau.)*

---

## 5. Phân tích nút thắt hiệu năng (Bottleneck) & Đề xuất cải tiến

### 5.1. Bằng chứng tài nguyên container tại điểm nghẽn (`docker_stats_tier_100u_120s.txt`)

| Container | CPU % (100u midpoint) | RAM Usage / Limit | Nhận định |
| --- | ---: | --- | --- |
| **`hotel-service`** | **112,65%** | 78,37 MiB / 3,772 GiB | **Bão hòa CPU + GIL + 4 threads** |
| **`booking-service`** | **60,32%** *(đạt 137,29% ở 50u Run 1)* | 79,92 MiB / 3,772 GiB | Chịu tải cao ở các lượt gọi đồng thời |
| `postgres` | 30,78% | 68,48 MiB / 3,772 GiB | Dư dả — DB không phải nút thắt chính |
| `gateway` (Nginx) | 11,08% | 7,77 MiB / 3,772 GiB | Rất nhẹ — Gateway không phải nút thắt |
| `redis` | 7,43% | 3,92 MiB / 3,772 GiB | Rất nhẹ |

### 5.2. Nguyên nhân gốc rễ (Root Cause — đối chiếu trực tiếp source code)
1. **Bão hòa single-process Gunicorn (`--workers 1 --threads 4`) trên `hotel-service` và `booking-service`** ([services/hotel-service/Dockerfile](../../services/hotel-service/Dockerfile#L11), [services/booking-service/Dockerfile](../../services/booking-service/Dockerfile#L13)):
   - Mỗi service chỉ có **1 worker process Python (chịu GIL) và 4 luồng xử lý đồng thời**. Khi đạt 100 concurrent users (~83,8 RPS, trong đó `hotel-service` gánh ~90% lượng đọc), `hotel-service` chạm **112,65% CPU** và request phải xếp hàng.
2. **Gọi HTTP nội bộ đồng bộ hai chiều không có connection pooling với timeout cứng 2 giây** ([services/shared/internal.py](../../services/shared/internal.py#L17-L42)):
   - Mỗi lần `POST /api/v1/bookings` chạy, `booking-service` mở transaction PostgreSQL + giữ `pg_advisory_xact_lock`, rồi gọi HTTP đồng bộ `room_snapshot` sang `hotel-service` bằng `http.client.HTTPConnection(..., timeout=2)` (mở kết nối TCP mới mỗi request).
   - Bằng chứng rõ nhất nằm ở sự đối lập ngay trong `booking-service` ở 100u: **`PATCH /api/v1/bookings/[id]`** (không gọi `hotel-service`) chỉ mất **p95 = 88 ms, 0% lỗi**, trong khi **`POST /api/v1/bookings`** (cùng service, cùng DB, nhưng có gọi `hotel-service`) tăng vọt lên **p95 = 1.000 ms** và hứng **16/19 lỗi `503 DEPENDENCY_UNAVAILABLE`** (`3,41%`).
   - Ngược lại, các endpoint `GET ... [availability]` trên `hotel-service` gọi sang `booking-service` (`/internal/v1/availability/check`) cũng chịu timeout 2s khi hàng đợi tăng, gây ra **3/19 lỗi 503** còn lại.
3. **Overhead kiểm tra kết nối DB (`pool_pre_ping=True`)** ([services/shared/database.py](../../services/shared/database.py#L9)): Mỗi lần mượn connection SQLAlchemy thực hiện thêm 1 roundtrip `SELECT 1` và giữ `pool_size` mặc định (5).

### 5.3. Đề xuất cải tiến cụ thể (theo thứ tự ưu tiên)
1. **Tăng concurrency đa tiến trình cho Gunicorn (ưu tiên cao nhất, ít rủi ro):** Chuyển từ `--workers 1 --threads 4` lên `--workers 2 --threads 4` (hoặc `3–4` workers trên máy nhiều core) cho `hotel-service` và `booking-service` để vượt qua giới hạn Python GIL.
2. **Tái sử dụng kết nối HTTP nội bộ (HTTP Keep-Alive pooling) & tách gọi `room_snapshot` ra ngoài transaction giữ lock:**
   - Thay `http.client.HTTPConnection` tạo mới mỗi request trong `services/shared/internal.py` bằng `urllib3.PoolManager` / `requests.Session` dùng lại TCP connection.
   - Trong `create_booking` (`services/booking-service/app/api/routes.py`), đọc `room_snapshot` trước khi mở transaction giữ `pg_advisory_xact_lock` (hoặc cache ngắn hạn metadata phòng 5–30s ở Redis với invalidation khi đổi giá/trạng thái) để không giữ khóa DB trong lúc chờ mạng nội bộ.
3. **Cache đọc catalog tĩnh ở Redis (Read-through cache TTL ngắn 30–60s):** Các truy vấn `GET /api/v1/hotels`, `GET /api/v1/hotels/{id}`, `GET /api/v1/rooms/{id}` chiếm ~50% tổng lưu lượng đọc và hiếm thay đổi; cache ngắn tại Redis sẽ giảm mạnh CPU cho `hotel-service`.
4. **Cân chỉnh DB pool & `pool_pre_ping`:** Cấu hình `pool_size` khớp số thread/worker (ví dụ `pool_size=8, max_overflow=8`) và theo dõi mức độ cần thiết của `pool_pre_ping` trong mạng nội bộ ổn định.

---

## 6. Lệnh tái hiện đầy đủ (Windows PowerShell)

```powershell
# 1. Cài đặt phụ thuộc Locust + matplotlib (nếu muốn vẽ lại biểu đồ)
.\.venv\Scripts\python.exe -m pip install -r tests/performance/requirements.txt matplotlib

# 2. Dựng stack Docker cô lập riêng (cổng 18188) và import catalog Đà Nẵng
$perfProject = "hotelgenie-geo-w15-perf-$([guid]::NewGuid().ToString('N').Substring(0,8))"
$perfEnv = Join-Path $env:TEMP "$perfProject.env"
$env:DEMO_SEED = '1'; $env:AI_PROVIDER = 'fake'; $env:PLACES_PROVIDER = 'seed'; $env:GATEWAY_PORT = '18188'
.\.venv\Scripts\python.exe -B scripts/init_local_env.py --output $perfEnv --gateway-port 18188
docker compose --env-file $perfEnv -p $perfProject up --build -d --wait --wait-timeout 180
.\.venv\Scripts\python.exe -B scripts/geodata.py import --project $perfProject --env-file $perfEnv

# 3. Chạy bộ benchmark đầy đủ (warmup -> smoke -> 10u -> 50u x2 -> 100u -> conflict_probe)
.\.venv\Scripts\python.exe -B tests/performance/run_perf_suite.py `
  --host http://127.0.0.1:18188 `
  --project $perfProject `
  --output-dir docs/week15/evidence/performance `
  --mode full `
  --catalog-mode auto

# 4. Vẽ lại 3 biểu đồ PNG từ summary.json
.\.venv\Scripts\python.exe -B scripts/plot-week15-performance.py `
  --summary docs/week15/evidence/performance/summary.json `
  --out-dir docs/week15/evidence/performance/charts

# 5. Dọn dẹp container/network sau khi đo (giữ nguyên volume, không dùng prune toàn cục)
docker compose --env-file $perfEnv -p $perfProject down
```
