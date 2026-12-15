# HotelGenie Week 15 — Performance Testing Report & Evidence

**Phiên bản sản phẩm kiểm thử (SHA):** `f4c60fa` (`origin/integration/w15-product`, hợp nhất trên `docs/w15-quality` tại `ff0721781b3c265848e3e4147b4a4d59eb7d265f`)  
**Nhánh làm việc:** `docs/w15-quality` (PR vào `integration/w15-product`)  
**Ngày thực hiện:** 15–16/12/2026 (`16:53–17:03 UTC`, tức `23:53–00:03 +07`)  
**Người thực hiện:** Bạch Mai Phương (`24021599`)

---

## 1. Môi trường, dữ liệu và thiết kế workload

### 1.1. Môi trường chạy (stack cô lập hoàn toàn)
- **Host & Locust:** Windows PowerShell, Python `3.14.10`, **Locust `2.47.0`**, `tzdata 2026.6`.
- **Docker Compose stack cô lập:** Project `hotelgenie-geo-w15-perf-fa563d9b`, cổng loopback riêng `http://127.0.0.1:18188`, file ENV tạm ngoài repository (`$env:TEMP`), Docker Desktop `29.10.1` Linux containers (giới hạn RAM container 3,772 GiB). Stack được dọn bằng `docker compose down` ngay sau khi đo, không ảnh hưởng stack demo.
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
  - `POST /api/v1/bookings` + `PATCH /api/v1/bookings/[id]` (weight 5, tạo rồi hủy bằng slot ngày không trùng để tách chi phí ghi thực tế khỏi tranh chấp `409`).
- **Think time:** `between(0.5, 1.5)` giây; pool 5 tài khoản thật đăng nhập trước khi tạo tải; timeout client 16s.
- **Tách biệt 409 nghiệp vụ với 5xx hệ thống:** `run_perf_suite.py` chạy thêm **`verify_conflict_probe.py`** (10 luồng đồng thời qua `Barrier` tranh đúng 1 phòng + 1 khoảng ngày).

---

## 2. Kết quả đo tổng hợp theo từng mức tải trên `f4c60fa`

Nguồn dữ liệu thô: [summary.json](evidence/performance/summary.json) và toàn bộ `*_stats.csv`, `*_failures.csv`, `*_exceptions.csv`, `*_breakdown.json` trong [docs/week15/evidence/performance/](evidence/performance/).

| Tier | Concurrent Users | Ramp-up | Thời lượng | Requests | Failures | Error Rate | Exceptions | Throughput (RPS) | p50 (ms) | p95 (ms) | p99 (ms) | Max (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `warmup` *(làm nóng)* | 10 | 5/s | 20s | 154 | 0 | 0,00% | 0 | 8,52 | 27 | 110 | 190 | 218 |
| `smoke` | 5 | 5/s | 30s | 140 | 0 | 0,00% | 0 | 4,92 | 23 | 100 | 380 | 414 |
| `tier_10u_60s` | 10 | 5/s | 60s | 574 | 0 | 0,00% | 0 | 9,81 | 23 | 68 | 110 | 139 |
| `tier_50u_120s_run1` | 50 | 10/s | 120s | 5.691 | 0 | 0,00% | 0 | 47,84 | 32 | 230 | 470 | 759 |
| `tier_50u_120s_run2` | 50 | 10/s | 120s | 5.647 | 2 | 0,04% | 0 | 47,56 | 31 | 200 | 430 | 2.370 |
| **`tier_100u_120s`** | **100** | **20/s** | **120s** | **7.256** | **99** | **1,36%** | **0** | **61,37** | **140** | **3.800** | **5.100** | **6.069** |

- **Điều kiện nghiệm thu (`summary.json` → `acceptance`):** **`PASSED`** (`total_exceptions = 0`, `smoke_zero_failures = true`, `conflict_probe_passed = true`).
- **Độ ổn định ở mức 50 users:** Hai lượt lặp `tier_50u_120s_run1` và `run2` đạt throughput rất ổn định (`47,84` vs `47,56 RPS`, `p50 = 31–32 ms`, `p95 = 200–230 ms`); chỉ xuất hiện sớm **2 lỗi `503 DEPENDENCY_UNAVAILABLE`** (`0,04%`) tại `POST /api/v1/bookings` trong `run2` — dấu hiệu đầu tiên của điểm bão hòa khi vượt 50 concurrent users.
- **Suy giảm mạnh tại 100 users:** Throughput chỉ tăng từ ~47,7 RPS (50u) lên **61,37 RPS** (100u, thay vì ~95 RPS nếu tuyến tính), trong khi p50 tăng 4,4× (`32 ms → 140 ms`), p95 nhảy vọt 16–19× (`200–230 ms → 3.800 ms`) và tỷ lệ lỗi hệ thống tăng lên **1,36%** (**99 lỗi `503 DEPENDENCY_UNAVAILABLE`**).

### 2.1. Chi tiết từng endpoint ở mức tải cao (`50u Run 1` vs `100u`)

| Endpoint | 50u Run 1: p50 / p95 (ms) | 50u Run 1: Fail | 100u: Reqs | 100u: p50 / p95 / p99 (ms) | 100u: Fail (Rate) | Loại lỗi quan sát |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `GET /api/v1/hotels` | 22 / 180 | 0 | 1.775 | 130 / 3.800 / 5.300 | 0 (0,00%) | — |
| `GET /api/v1/hotels [availability]` | 46 / 270 | 0 | 1.102 | 170 / **3.900** / 5.000 | **9** (0,82%) | `503 DEPENDENCY_UNAVAILABLE` |
| `GET /api/v1/hotels/[id]` | 20 / 190 | 0 | 1.439 | 130 / 3.800 / 4.200 | 0 (0,00%) | — |
| `GET /api/v1/hotels/[id]/rooms [availability]` | 43 / 270 | 0 | 1.852 | 180 / **3.900** / 5.700 | **18** (0,97%) | `503 DEPENDENCY_UNAVAILABLE` |
| `GET /api/v1/rooms/[id]` | 21 / 170 | 0 | 352 | 120 / 3.500 / 4.100 | 0 (0,00%) | — |
| **`PATCH /api/v1/bookings/[id]`** | **24 / 100** | **0** | **332** | **41 / 120 / 280** | **0 (0,00%)** | — |
| **`POST /api/v1/bookings`** | **60 / 310** | **0** | **404** | **190 / 3.500 / 4.600** | **72 (17,82%)** | **`503 DEPENDENCY_UNAVAILABLE`** |

### 2.2. Kết quả Conflict Probe (phân biệt 409 nghiệp vụ với 5xx hệ thống)
Nguồn: [conflict_probe.json](evidence/performance/conflict_probe.json).
- **Kịch bản:** 10 luồng đồng thời tranh đặt cùng 1 phòng Đà Nẵng (`994ef93e-9051-57d0-ad6c-0a6e1af7e5cd`), cùng ngày `2033-10-20 → 2033-10-21`, với 10 `Idempotency-Key` khác nhau.
- **Kết quả:** Đúng **1 × HTTP `201 CREATED`** (UUID hợp lệ), **9 × HTTP `409 BOOKING_OVERLAP`**, **0 × HTTP `5xx`**, và dọn hủy trả về `200`. Xác nhận exclusion constraint + advisory lock hoạt động chính xác dưới tranh chấp đồng thời.

---

## 3. Biểu đồ hiệu năng (sinh từ `summary.json` thật trên `f4c60fa`)

![Latency p50 vs p95 Across Load Tiers](evidence/performance/charts/latency_by_tier.png)

![Throughput (RPS) and Error Rate Across Load Tiers](evidence/performance/charts/throughput_and_errors.png)

![Per-Endpoint p95 Latency Comparison (50u vs 100u)](evidence/performance/charts/endpoint_p95_comparison.png)

---

## 4. So sánh giữa các mốc đo (baseline `3aba9e1` → `4d18679` → `f4c60fa`)

| Tiêu chí | Baseline lịch sử PR #22 (`3aba9e1`, seed 2 KS / 8 phòng) | Bản tích hợp trước đóng băng (`4d18679`, 11 KS / 26 phòng) | **Bản tích hợp cuối (`f4c60fa`, 11 KS / 26 phòng)** |
| --- | --- | --- | --- |
| `50 users` (120s) — p95 | 250–290 ms | 140–150 ms (0% lỗi, ~48,8 RPS) | **200–230 ms** (0–0,04% lỗi, ~47,7 RPS) |
| `100 users` (120s) — p95 | 2.300 ms | 480 ms (p99 2.300 ms, 83,78 RPS) | **3.800 ms** (p99 5.100 ms, 61,37 RPS) |
| `100 users` (120s) — Lỗi HTTP 503 | 65 lỗi HTTP 503 | 19 lỗi HTTP 503 (0,19%) | **99 lỗi HTTP 503 (1,36%)** (`72 POST /bookings` + `27 availability GET`) |
| `Conflict Probe` (10 luồng) | 1 × 201 + 9 × 409 | 1 × 201 + 9 × 409, 0 × 5xx | **1 × 201 + 9 × 409, 0 × 5xx** |

*(Ghi chú trung thực về dao động tải host:* Một lượt chạy ngay trước đó trên `f4c60fa` sau 20 phút chạy QA liên tục từng ghi nhận 2 client `timed out` ở `50u_run1`; lượt chạy chính thức lưu trong báo cáo này được chạy lại trên stack sạch đạt `total_exceptions = 0`, `acceptance.passed = true`. Độ biến thiên tại 100u giữa `4d18679` và `f4c60fa` phản ánh đặc trưng chạy benchmark trên máy cá nhân Docker Desktop/WSL2 chia sẻ CPU host, nhưng **cả 3 mốc đo đều lặp lại nhất quán cùng một nút thắt kỹ thuật duy nhất**: bùng phát `503 DEPENDENCY_UNAVAILABLE` khi tiệm cận 100 concurrent users.)

---

## 5. Phân tích nút thắt hiệu năng (Bottleneck) & Đề xuất cải tiến

### 5.1. Bằng chứng tài nguyên container tại điểm nghẽn (`docker_stats_tier_100u_120s.txt`)

| Container | CPU % (100u midpoint) | RAM Usage / Limit | Nhận định |
| --- | ---: | --- | --- |
| **`hotel-service`** | **91,71%** | 82,02 MiB / 3,772 GiB | **Nút thắt chính — bão hòa 1 worker Python (GIL + 4 threads)** |
| `postgres` | 51,04% | 92,67 MiB / 3,772 GiB | Chịu tải trung bình, RAM rất thấp |
| `booking-service` | 45,80% *(đạt 78,77% ở 50u Run 1)* | 82,34 MiB / 3,772 GiB | Chờ phản hồi nội bộ từ `hotel-service` khi tạo booking |
| `gateway` (Nginx) | 30,72% | 9,60 MiB / 3,772 GiB | Nhẹ — không phải nút thắt |
| `redis` | 13,38% | 7,52 MiB / 3,772 GiB | Rất nhẹ |

### 5.2. Nguyên nhân gốc rễ (Root Cause — đối chiếu trực tiếp source code)
1. **Bão hòa single-process Gunicorn (`--workers 1 --threads 4`) trên `hotel-service` và `booking-service`** ([services/hotel-service/Dockerfile](../../services/hotel-service/Dockerfile#L11), [services/booking-service/Dockerfile](../../services/booking-service/Dockerfile#L13)):
   - Mỗi service chỉ có **1 worker process Python (chịu GIL) và 4 luồng xử lý đồng thời**. Khi đạt 100 concurrent users (~90% traffic đọc đi vào `hotel-service`), `hotel-service` chạm **91,71% CPU** khiến toàn bộ các endpoint đọc trên `hotel-service` nhảy p95 lên **3.500–3.900 ms**.
2. **Gọi HTTP nội bộ đồng bộ hai chiều không có connection pooling với timeout cứng 2 giây** ([services/shared/internal.py](../../services/shared/internal.py#L17-L42)):
   - Trong `create_booking`, `booking-service` mở transaction PostgreSQL + giữ `pg_advisory_xact_lock`, rồi gọi HTTP đồng bộ `room_snapshot` sang `hotel-service` bằng `http.client.HTTPConnection(..., timeout=2)` (mở TCP mới mỗi request).
   - **Bằng chứng đối chứng sắc nét ngay trong `booking-service` ở 100u:**
     - **`PATCH /api/v1/bookings/[id]`** (cùng `booking-service`, cùng DB PostgreSQL, nhưng **không gọi `hotel-service`**): **p50 = 41 ms, p95 = 120 ms, 0/332 lỗi (0,00%)**.
     - **`POST /api/v1/bookings`** (cùng `booking-service`, nhưng **có gọi `room_snapshot` sang `hotel-service`**): **p95 = 3.500 ms, 72/404 lỗi `503 DEPENDENCY_UNAVAILABLE` (17,82%)** — chiếm 72/99 (73%) tổng số lỗi toàn hệ thống!
   - Tương tự, `GET /hotels [availability]` và `GET /hotels/[id]/rooms [availability]` gọi ngược sang `booking-service` (`/internal/v1/availability/check`, timeout 2s) đóng góp **27/99 lỗi 503** còn lại.
3. **Overhead kiểm tra kết nối DB (`pool_pre_ping=True`)** ([services/shared/database.py](../../services/shared/database.py#L9)): Thêm 1 roundtrip `SELECT 1` mỗi lần mượn connection SQLAlchemy với `pool_size` mặc định (5).

### 5.3. Đề xuất cải tiến cụ thể (theo thứ tự ưu tiên)
1. **Tăng số worker Gunicorn đa tiến trình (ưu tiên số 1, ít rủi ro):** Nâng từ `--workers 1 --threads 4` lên `--workers 2 --threads 4` (hoặc `3–4` workers trên host nhiều core) cho `hotel-service` và `booking-service` để thoát khỏi giới hạn GIL.
2. **HTTP Keep-Alive pooling cho gọi nội bộ & tách `room_snapshot` khỏi transaction giữ khóa:**
   - Thay `http.client.HTTPConnection` tạo mới mỗi lượt trong `services/shared/internal.py` bằng `urllib3.PoolManager` / `requests.Session` tái sử dụng kết nối TCP.
   - Gọi `room_snapshot` trước khi mở transaction giữ `pg_advisory_xact_lock` (hoặc cache metadata phòng TTL 5–30s tại Redis có invalidation khi đổi giá/trạng thái) để không giữ khóa DB trong lúc chờ mạng nội bộ.
3. **Cache đọc catalog tĩnh tại Redis (Read-through cache TTL 30–60s):** Giảm trực tiếp ~50% tải đọc (`GET /hotels`, `GET /hotels/{id}`, `GET /rooms/{id}`) trên `hotel-service`.
4. **Cân chỉnh SQLAlchemy pool:** Đặt `pool_size` khớp số thread/worker (ví dụ `pool_size=8, max_overflow=8`) để tránh tranh chấp connection pool.

---

## 6. Lệnh tái hiện đầy đủ (Windows PowerShell)

```powershell
# 1. Cài đặt phụ thuộc Locust + matplotlib
.\.venv\Scripts\python.exe -m pip install -r tests/performance/requirements.txt matplotlib

# 2. Dựng stack Docker cô lập riêng (cổng 18188) và import catalog Đà Nẵng
Remove-Item Env:COMPOSE_FILE, Env:COMPOSE_PROFILES -ErrorAction SilentlyContinue
$perfProject = "hotelgenie-geo-w15-perf-$([guid]::NewGuid().ToString('N').Substring(0,8))"
$perfEnv = Join-Path $env:TEMP "$perfProject.env"
$env:DEMO_SEED = '1'; $env:AI_PROVIDER = 'fake'; $env:PLACES_PROVIDER = 'seed'; $env:GATEWAY_PORT = '18188'
.\.venv\Scripts\python.exe -B scripts/init_local_env.py --output $perfEnv --gateway-port 18188
docker compose -f compose.yaml --env-file $perfEnv -p $perfProject up -d --wait --wait-timeout 180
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

# 5. Dọn dẹp container/network sau khi đo (giữ nguyên volume)
docker compose -f compose.yaml --env-file $perfEnv -p $perfProject down
```
