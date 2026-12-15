# Báo cáo Kiểm thử Hiệu năng (TV3 — Performance Testing)

**Hệ thống:** HotelGenie (Tuần 15 — Final Defense)  
**Nhánh làm việc:** `feat/w15-performance`  
**Baseline SHA:** `3aba9e168e4300c3f710efef79f593731606b2fc` (PR #21 trên `origin/project`)  
**Evidence Baseline Commit:** `96b6d83` (giữ nguyên toàn bộ raw evidence hiện tại để làm baseline; sau khi dataset 20–30 khách sạn tại Đà Nẵng hoàn tất sẽ chạy lại cho final release)  
**Ngày thực hiện đo baseline:** 2026-12-14 (`06:47Z–07:13Z`, tức `13:47–14:13` giờ Việt Nam)  
**Công cụ đo:** Locust `2.47.0` + `tzdata` (`Python 3.13.12`)

---

## 1. Mục tiêu và Phạm vi

Mục tiêu của kiểm thử hiệu năng (theo `NFR-09` trong [02-SRS.md](../02-SRS.md#L334) và checklist TV3) là đo baseline thực tế của HotelGenie trên môi trường Docker Compose cô lập với dữ liệu seed chuẩn, thu thập đầy đủ các chỉ số `p50`, `p95`, `throughput (req/s)`, `error rate (%)` và chi tiết theo từng endpoint, nhận diện vấn đề hiệu năng dựa trên dữ liệu đo và chuẩn bị kịch bản live demo an toàn cho người bảo vệ chính (TV1).

> [!NOTE]
> Báo cáo này **không** tự đặt ngưỡng SLO production và **không** ngoại suy năng lực chịu tải production từ dữ liệu seed nhỏ trên một máy laptop cục bộ.

---

## 2. Môi trường đo và Điều kiện thí nghiệm

Thông tin phần cứng và runtime được ghi trực tiếp trong [environment.txt](./evidence/performance/environment.txt):

| Thành phần | Giá trị đo thực tế |
|---|---|
| **Baseline Commit SHA** | `3aba9e168e4300c3f710efef79f593731606b2fc` |
| **Hệ điều hành Host** | `Microsoft Windows NT 10.0.26300.0` (Windows 11) |
| **CPU Host** | AMD Ryzen 5 3500U with Radeon Vega Mobile Gfx (4 cores / 8 logical processors) |
| **RAM Host khả dụng** | `5.95 GB` |
| **Docker Engine / Compose** | Docker Server `29.9.2` (`Docker Desktop`), Docker Compose `v5.6.1` |
| **Tài nguyên cấp cho Docker VM** | `8` CPUs, `3,021,643,776` bytes (~`2.814 GiB` RAM) |
| **Load Generator** | Locust `2.47.0` trên Python `3.13.12` chạy cùng máy host qua loopback (`http://127.0.0.1:18088`) |
| **Compose Project cô lập** | `hotelgenie-w15-perf` (tạo từ `.env` tạm trong `$env:TEMP`, cổng Gateway riêng `18088`, không dùng volume dev) |
| **Database Seed** | PostgreSQL `16-alpine`, `DEMO_SEED=1` ([002_demo_seed.sql](../data-design/002_demo_seed.sql)): **2 khách sạn**, **8 phòng** |
| **Messaging / Cache** | Redis `7-alpine` (`--appendonly yes --appendfsync always`) |
| **Provider AI & Places** | `AI_PROVIDER=fake`, `PLACES_PROVIDER=seed` — **không** gọi Gemini API hoặc OSM/Overpass live |
| **Cấu hình Worker dịch vụ** | Gunicorn mặc định trong các `Dockerfile`: `--workers 1 --threads 4` cho mỗi service Flask |
| **Nhiễu nền** | Trước khi đo đã dừng 5 container cũ đang restart lặp của project `hotelgenie-phase2-team` (không xóa volume) và không chạy test Pytest/Newman khác song song |

---

## 3. Thiết kế Workload và Cấu hình đã chốt

Cấu hình tải được định nghĩa trong [locustfile.py](../../tests/performance/locustfile.py) và [run_perf_suite.py](../../tests/performance/run_perf_suite.py).

### 3.1. Phân biệt Task Weight với Tỷ trọng HTTP Request thực tế

Trong Locust, mỗi method `@task(w)` được chọn ngẫu nhiên theo trọng số `w` (**tổng trọng số task = 95**). Tuy nhiên, riêng task `booking_create_and_cancel` (`@task(5)`) phát ra **2 HTTP request tuần tự** (`POST /api/v1/bookings`, rồi nếu `201` hợp lệ mới gọi `PATCH /api/v1/bookings/[id]`). Vì vậy, khi tỷ lệ lỗi `POST` bằng `0%`, mỗi 95 lần chọn task sẽ tạo ra **100 HTTP request** (90% Đọc / 10% Ghi); còn khi `POST /bookings` lỗi ở tải cao (bỏ qua bước `PATCH`), tỷ trọng HTTP thực tế đo được sẽ lệch nhẹ so với tỷ trọng lý thuyết:

| Task trong Locust | Task Weight | Tỷ lệ chọn task (`w / 95`) | HTTP calls / lần chạy | HTTP Request (tên trong Locust) | Tỷ trọng HTTP lý thuyết (`0%` lỗi) | Tỷ trọng HTTP thực đo (`50u Run 2` / `100u`) |
|---|---:|---:|---:|---|---:|---:|
| `list_hotels_catalog` | 25 | 26.32% | 1 | `GET /api/v1/hotels` | 25.00% | 25.33% / 23.56% |
| `list_hotels_availability` | 15 | 15.79% | 1 | `GET /api/v1/hotels [availability]` | 15.00% | 15.19% / 15.02% |
| `search_hotel_rooms` | 25 | 26.32% | 1 | `GET /api/v1/hotels/[id]/rooms [availability]` | 25.00% | 25.84% / 26.03% |
| `get_hotel_detail` | 20 | 21.05% | 1 | `GET /api/v1/hotels/[id]` | 20.00% | 19.55% / 20.29% |
| `get_room_detail` | 5 | 5.26% | 1 | `GET /api/v1/rooms/[id]` | 5.00% | 4.38% / 5.20% |
| `booking_create_and_cancel` | 5 | 5.26% | 2 (nếu `201` hợp lệ) | `POST /api/v1/bookings` + `PATCH /api/v1/bookings/[id]` | 10.00% (5% + 5%) | 9.71% (`4.86%`+`4.84%`) / 9.91% (`5.34%`+`4.57%`) |

*(Ở `100u`, `POST /api/v1/bookings` có `406` request nhưng `59` request trả `503` nên `PATCH` chỉ chạy `347` lần, làm tỷ trọng HTTP thực đo của `PATCH` giảm từ `~5%` xuống `4.57%`.)*

### 3.2. Hỗ trợ Dataset động, Kiểm tra Contract, Timezone & Điều kiện Nghiệm thu

Sau review PR, suite bổ sung các cơ chế sau mà **không** sửa backend và **không** làm thay đổi evidence baseline `96b6d83`:

1. **Tự động lấy `hotel_id` / `room_id` / `city` qua API (`PERF_CATALOG_MODE=auto|seed`):**
   - Mặc định `auto` gọi phân trang `GET /api/v1/hotels?page=...&per_page=100` và `GET /api/v1/hotels/{id}/rooms?page=...&per_page=100` trong `events.test_start` (trước khi sinh user ảo) để tự nạp toàn bộ khách sạn, thành phố đang có (ví dụ dataset 20–30 khách sạn tại Đà Nẵng) và các phòng `active=true`.
   - Chế độ `seed` (`--catalog-mode seed`) giữ nguyên 2 khách sạn / 8 phòng cố định theo [002_demo_seed.sql](../data-design/002_demo_seed.sql) để tái hiện đúng baseline hiện tại.
2. **Kiểm tra `id` booking trong response `201`:**
   - `_parse_valid_booking_id()` kiểm tra JSON trả về của `POST /api/v1/bookings` khi HTTP `201` phải là object có trường `id` parse được thành UUID hợp lệ. Nếu thiếu hoặc sai định dạng UUID, request bị đánh dấu **failure** (`contract_error`, mã `INVALID_BOOKING_ID`) và không gọi `PATCH`, tránh tình trạng response sai contract vẫn được tính thành công.
3. **Khắc phục lỗi `tzdata` trên Windows / Python 3.14 & điều kiện nghiệm thu `exceptions == 0`:**
   - [requirements.txt](../../tests/performance/requirements.txt) ghim thêm `tzdata>=2024.1` để `ZoneInfo("Asia/Ho_Chi_Minh")` hoạt động ổn định trên Windows (Python 3.13/3.14).
   - `_preflight()` kiểm tra trực tiếp `ZoneInfo("Asia/Ho_Chi_Minh")` ở cả runner Python lẫn Python chạy `locust` trước khi bắt đầu tải.
   - `run_perf_suite.py` đọc tất cả `*_exceptions.csv` và đặt điều kiện nghiệm thu bắt buộc **`total_exceptions == 0`** (bên cạnh kiểm tra `smoke` có `0` HTTP failure và `conflict_probe` pass ở mode `full`); nếu phát sinh bất kỳ Locust task exception nào, runner sẽ trả exit code `1`.

### 3.3. Lý do lựa chọn các tham số baseline đã chốt

1. **Tại sao chọn Locust:** Hỗ trợ mô tả hành trình người dùng bằng Python, thu trực tiếp `p50`/`p95`/`p99`, RPS, CSV lịch sử theo giây, exceptions CSV và HTML report có biểu đồ tương tác phục vụ live demo cho TV1.
2. **Think time (`0.5s – 1.5s`):** Mô phỏng khoảng dừng đọc kết quả của người dùng và tránh vòng lặp kín `0ms` chỉ đo giới hạn socket loopback trên một laptop.
3. **Tách auth khỏi steady-state workload:** Hook `events.test_start` đăng ký/đăng nhập trước 5 tài khoản khách hàng (`PERF_AUTH_POOL_SIZE=5`) vào bộ nhớ để lấy JWT trước khi sinh tải, tránh chi phí hash mật khẩu `scrypt` của `auth-service` làm nhiễu phép đo luồng catalog/search/booking.
4. **Kiểm soát tồn kho booking và `Idempotency-Key`:**
   - Mỗi lần gọi `POST /api/v1/bookings` cấp phát một slot `(room_id, check_in, check_out)` duy nhất bằng bộ đếm tăng đơn điệu (`_SLOT_COUNTER`) dịch theo `PERF_DAY_OFFSET` riêng từng mức tải (`100`, `200`, `400`, `800`, `1200` ngày sau `hotel_today()`) và `Idempotency-Key` duy nhất (`perf-<run_tag>-<uuid4>`).
   - Ngay khi tạo thành công (`201`) với UUID hợp lệ, tác vụ gọi `PATCH /api/v1/bookings/{id}` (`{"status": "cancelled"}`) để giải phóng constraint `no_overlapping_confirmed_booking` (`WHERE status = 'confirmed'`).
5. **Phân biệt Business Conflict dự kiến với Lỗi hệ thống:**
   - Bộ tracker trong `locustfile.py` phân loại từng response vào 5 nhóm: `success` (`2xx`), `expected_business_conflict` (`409` với mã `BOOKING_OVERLAP`, `IDEMPOTENCY_KEY_REUSED`, `CANCELLATION_CLOSED`), `contract_error` (`201` sai schema), `client_error` (`4xx` khác), và `system_error` (`5xx` hoặc timeout/kết nối lỗi).
   - Ngoài tải steady-state dùng slot duy nhất, [verify_conflict_probe.py](../../tests/performance/verify_conflict_probe.py) bắn đồng thời `10` thread vào **cùng 1 phòng và cùng 1 ngày** với 10 `Idempotency-Key` khác nhau để chứng minh hệ thống trả đúng `1 × 201 Created` và `9 × 409 BOOKING_OVERLAP` (`0` lỗi `5xx`).
6. **Lý do thang tải và ngưỡng trần 100 users (không chạy 200 users):**
   - Bổ sung bước **Warm-up (`10 users / 20s`)** trước phép đo chính để các container nạp xong lazy ORM metadata (`db.orm` trong [database.py](../../services/shared/database.py#L17-L22)) và pool kết nối ban đầu; kết quả warm-up được ghi riêng, không gộp vào bảng so sánh chính.
   - Bổ sung **2 lần lặp tại `50 users / 120s`** (`Run 1`, `Run 2`) với 10s cooldown giữa các mức để kiểm tra tính lặp lại (repeatability).
   - **Không chạy mức `200 users`** vì máy chạy chung cả Docker Desktop (`2.814 GiB` RAM VM / `5.95 GB` host RAM) lẫn Locust, và ngay tại mức `100 users` độ trễ `p95` đã tăng lên `2,300 ms` kèm lỗi timeout nội bộ `503 DEPENDENCY_UNAVAILABLE`.

---

## 4. Kết quả đo thực tế (Baseline trên dataset `DEMO_SEED=1`)

### 4.1. Bảng tổng hợp theo mức tải

Số liệu trích nguyên văn từ [summary.json](./evidence/performance/summary.json) và các file `*_stats.csv` / `*_exceptions.csv`:

| Mức tải | Users / Spawn / Thời gian | Requests | Failures | Exceptions | Error Rate (%) | Throughput (req/s) | Avg (ms) | p50 (ms) | p95 (ms) | p99 (ms) | Max (ms) | Ghi chú |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| *Warm-up (loại khỏi so sánh)* | `10 / 5s⁻¹ / 20s` | 155 | 0 | 0 | 0.00% | 8.65 | 26.83 | 20.0 | 82.0 | 170.0 | 173.6 | Làm nóng ORM/connection pool |
| **Smoke** | `5 / 5s⁻¹ / 30s` | 132 | 0 | 0 | 0.00% | 4.71 | 19.88 | 19.0 | 44.0 | 83.0 | 86.3 | Đạt điều kiện sanity check |
| **Tier 1 — Tải nhẹ** | `10 / 5s⁻¹ / 60s` | 565 | 0 | 0 | 0.00% | 9.67 | 21.20 | 20.0 | 46.0 | 74.0 | 84.3 | Tuyến tính ổn định |
| **Tier 2 — Tải trung (Run 1)** | `50 / 10s⁻¹ / 120s` | 5,566 | 2 | 0 | 0.04% | 46.82 | 80.14 | 33.0 | 290.0 | 890.0 | 2,271.8 | 2 lỗi `503` trên `POST /bookings` |
| **Tier 2 — Tải trung (Run 2)** | `50 / 10s⁻¹ / 120s` | 5,595 | 0 | 0 | 0.00% | 47.51 | 61.95 | 31.0 | 250.0 | 460.0 | 669.6 | Lặp lại ổn định (~1.5% chênh RPS) |
| **Tier 3 — Tải cao** | `100 / 20s⁻¹ / 120s` | 7,599 | 65 | 0 | 0.86% | 64.07 | 554.08 | 210.0 | 2,300.0 | 5,400.0 | 6,036.1 | Quá tải hàng đợi, p95 tăng ~8× |

*(Tất cả `*_exceptions.csv` của bài đo baseline đều rỗng — `0` exceptions.)*

### 4.2. Snapshot tài nguyên container (`docker stats --no-stream`)

Trích từ `docker_stats_tier_*.txt` (mỗi file là **1 lần chụp tại giữa thời lượng chạy** của từng tier, chỉ dùng làm tín hiệu tham khảo tại thời điểm chụp):

| Container | `10u` CPU% / Mem | `50u Run 1` CPU% / Mem | `50u Run 2` CPU% / Mem | `100u` CPU% / Mem |
|---|---|---|---|---|
| `gateway` (nginx) | `2.32%` / `14.62 MiB` | `5.70%` / `12.43 MiB` | `8.19%` / `12.38 MiB` | `5.56%` / `12.89 MiB` |
| `hotel-service` | `6.11%` / `80.67 MiB` | `83.30%` / `81.09 MiB` | `128.91%` / `81.75 MiB` | `130.15%` / `80.81 MiB` |
| `booking-service` | `19.84%` / `89.30 MiB` | `84.77%` / `80.18 MiB` | `104.73%` / `80.34 MiB` | `103.01%` / `92.01 MiB` |
| `postgres` | `8.07%` / `91.43 MiB` | `25.86%` / `91.77 MiB` | `44.11%` / `92.95 MiB` | `24.63%` / `93.18 MiB` |
| `redis` | `0.76%` / `9.25 MiB` | `7.02%` / `9.45 MiB` | `2.48%` / `10.09 MiB` | `0.62%` / `9.75 MiB` |

> [!WARNING]
> `docker stats --no-stream` chỉ là **ảnh chụp tức thời tại một điểm thời gian** (không phải chuỗi log/profiler liên tục). Ví dụ: trong snapshot `10u`, `review-service` hiển thị `44.98% CPU`, còn ở `50u Run 2` `auth-service` hiển thị `105.60% CPU` dù gần như không có lưu lượng nghiệp vụ (`Net I/O` chỉ ~`200 KB`), do trùng thời điểm `compose.yaml` kích hoạt `healthcheck` (`python -c ...`) mỗi 5 giây. Do đó, mọi kết luận về nguyên nhân bên dưới được ghi nhận ở mức **giả thuyết cần kiểm chứng thêm**.

### 4.3. Chi tiết theo Endpoint tại các mức tải chính

#### Mức `10 users / 60s` (0 lỗi)

| Endpoint | Requests | Failures | Err% | RPS | p50 (ms) | p95 (ms) | Max (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|
| `GET /api/v1/hotels` | 123 | 0 | 0.00% | 2.11 | 12.0 | 29.0 | 57.9 |
| `GET /api/v1/hotels [availability]` | 79 | 0 | 0.00% | 1.35 | 24.0 | 37.0 | 83.3 |
| `GET /api/v1/hotels/[id]` | 118 | 0 | 0.00% | 2.02 | 12.0 | 35.0 | 63.1 |
| `GET /api/v1/hotels/[id]/rooms [availability]` | 168 | 0 | 0.00% | 2.88 | 24.0 | 58.0 | 84.3 |
| `GET /api/v1/rooms/[id]` | 31 | 0 | 0.00% | 0.53 | 11.0 | 19.0 | 24.1 |
| `POST /api/v1/bookings` | 23 | 0 | 0.00% | 0.39 | 41.0 | 56.0 | 58.9 |
| `PATCH /api/v1/bookings/[id]` | 23 | 0 | 0.00% | 0.39 | 20.0 | 26.0 | 26.6 |

#### Mức `50 users / 120s` (Run 1 vs Run 2)

| Endpoint | Run 1 Reqs / Fails | Run 1 p50 / p95 (ms) | Run 2 Reqs / Fails | Run 2 p50 / p95 (ms) |
|---|---:|---:|---:|---:|
| `GET /api/v1/hotels` | 1,403 / 0 | 23.0 / 290.0 | 1,417 / 0 | 20.0 / 190.0 |
| `GET /api/v1/hotels [availability]` | 821 / 0 | 46.0 / 410.0 | 850 / 0 | 41.0 / 320.0 |
| `GET /api/v1/hotels/[id]` | 1,143 / 0 | 21.0 / 250.0 | 1,094 / 0 | 20.0 / 200.0 |
| `GET /api/v1/hotels/[id]/rooms [availability]` | 1,339 / 0 | 45.0 / 390.0 | 1,446 / 0 | 41.0 / 290.0 |
| `GET /api/v1/rooms/[id]` | 292 / 0 | 22.0 / 250.0 | 245 / 0 | 21.0 / 200.0 |
| `POST /api/v1/bookings` | 285 / **2** (`0.70%`) | 56.0 / 260.0 | 272 / 0 | 58.0 / 340.0 |
| `PATCH /api/v1/bookings/[id]` | 283 / 0 | 30.0 / 66.0 | 271 / 0 | 28.0 / 110.0 |

#### Mức `100 users / 120s` (điểm bão hòa)

| Endpoint | Requests | Failures | Err% | RPS | Avg (ms) | p50 (ms) | p95 (ms) | p99 (ms) | Max (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `GET /api/v1/hotels` | 1,790 | 0 | 0.00% | 15.09 | 556.40 | 200.0 | 3,200.0 | 5,700.0 | 5,921.9 |
| `GET /api/v1/hotels [availability]` | 1,141 | **3** | 0.26% | 9.62 | 622.15 | 250.0 | 2,300.0 | 4,100.0 | 5,900.3 |
| `GET /api/v1/hotels/[id]` | 1,542 | 0 | 0.00% | 13.00 | 517.44 | 200.0 | 2,200.0 | 4,000.0 | 5,845.9 |
| `GET /api/v1/hotels/[id]/rooms [availability]` | 1,978 | **3** | 0.15% | 16.68 | 617.15 | 240.0 | 3,600.0 | 5,700.0 | 6,036.1 |
| `GET /api/v1/rooms/[id]` | 395 | 0 | 0.00% | 3.33 | 482.68 | 200.0 | 2,200.0 | 5,600.0 | 5,915.3 |
| `POST /api/v1/bookings` | 406 | **59** | **14.53%** | 3.42 | 672.79 | 260.0 | 2,900.0 | 3,900.0 | 5,211.5 |
| `PATCH /api/v1/bookings/[id]` | 347 | 0 | 0.00% | 2.93 | 63.91 | 39.0 | 79.0 | 1,800.0 | 1,981.2 |

### 4.4. Phân loại lỗi và Kiểm chứng Business Conflict (`409` vs `503`)

1. **Trong toàn bộ các tier steady-state:**
   - Tổng số lỗi ghi nhận được ở `50u Run 1` (`2` lỗi) và `100u` (`65` lỗi) **100% là lỗi hệ thống `HTTP 503` với mã `DEPENDENCY_UNAVAILABLE`** (xem [tier_50u_120s_run1_failures.csv](./evidence/performance/tier_50u_120s_run1_failures.csv) và [tier_100u_120s_failures.csv](./evidence/performance/tier_100u_120s_failures.csv)).
   - Toàn bộ 65 lỗi ở `100u` rơi vào **3 endpoint có gọi REST đồng bộ liên service**: `POST /api/v1/bookings` (59/406 = `14.53%`), `GET /api/v1/hotels [availability]` (3/1,141 = `0.26%`), và `GET /api/v1/hotels/[id]/rooms [availability]` (3/1,978 = `0.15%`). Các endpoint chỉ đọc một service (`GET /hotels`, `GET /hotels/[id]`, `GET /rooms/[id]`, `PATCH /bookings/[id]`) đều ghi nhận **0% lỗi** ở cả `100u`.
   - Không có bất kỳ `409 BOOKING_OVERLAP` ngẫu nhiên nào trong tải steady-state nhờ cơ chế cấp phát slot duy nhất.
2. **Trong bài kiểm chứng tranh chấp đồng thời có kiểm soát ([conflict_probe.json](./evidence/performance/conflict_probe.json)):**
   - Gửi `10` request `POST /api/v1/bookings` đồng thời (dùng `Barrier(10)`) cùng `room_id=20000000-0000-4000-8000-000000000001` và ngày `2033-10-18..2033-10-19`:
     - **`1 × HTTP 201 CREATED`** (thành công tạo 1 booking duy nhất, sau đó hủy sạch bằng `PATCH` trả `200`)
     - **`9 × HTTP 409 BOOKING_OVERLAP`** (business conflict dự kiến do PostgreSQL GiST exclusion constraint)
     - **`0` lỗi `5xx` hoặc timeout**

---

## 5. Phân tích Điểm nghẽn (Tách rõ Quan sát vs Giả thuyết) và Đề xuất Cải tiến

Phần dưới đây tách bạch nghiêm ngặt giữa **số liệu quan sát trực tiếp** và **các giả thuyết nguyên nhân từ đọc mã nguồn (chưa được chứng minh bằng profiling liên tục hoặc A/B test)**.

### 5.1. Quan sát thực tế từ số liệu đo (Observed)

1. **Hiệu năng phi tuyến giữa 50 và 100 users:** Từ `10u` lên `50u`, số user tăng `5×` và throughput tăng gần tuyến tính (`9.67` → `46.82–47.51 req/s`, tức `~4.9×`), trong khi `p50` tăng nhẹ (`20ms` → `31–33ms`). Nhưng từ `50u` lên `100u` (tăng `2×` user), throughput chỉ tăng `1.35×` (`47.51` → `64.07 req/s`), `p50` tăng `~6.5×` (`31ms` → `210ms`), `p95` tăng `~8–9×` (`250–290ms` → `2,300ms`), và tỷ lệ lỗi tăng từ `0–0.04%` lên `0.86%`.
2. **Lỗi `503 DEPENDENCY_UNAVAILABLE` chỉ xuất hiện trên 3 endpoint liên service:** Trong `tier_100u_120s_breakdown.json`, `100%` số lỗi (`65/65`) là HTTP `503 DEPENDENCY_UNAVAILABLE` tại `POST /api/v1/bookings` (`59` lỗi / `14.53%`), `GET /api/v1/hotels [availability]` (`3` lỗi / `0.26%`) và `GET /api/v1/hotels/[id]/rooms [availability]` (`3` lỗi / `0.15%`).
3. **Sự khác biệt rõ rệt giữa `POST /bookings` và `PATCH /bookings/[id]`:** Trên cùng `booking-service` ở `100u`, `PATCH /api/v1/bookings/[id]` đạt `p50=39ms`, `p95=79ms`, `0%` lỗi; trong khi `POST /api/v1/bookings` có `p50=260ms`, `p95=2,900ms`, và `14.53%` lỗi `503`.
4. **Tín hiệu snapshot tài nguyên:** Tại thời điểm chụp giữa kỳ ở `50u Run 2` và `100u`, `hotel-service` (`128.91%` / `130.15% CPU`) và `booking-service` (`104.73%` / `103.01% CPU`) ghi nhận mức CPU cao hơn rõ rệt so với `gateway` (`5.56–8.19%`), `postgres` (`24.63–44.11%`) và `redis` (`0.62–2.48%`). Vì đây chỉ là snapshot đơn điểm, cần đo chuỗi thời gian nếu muốn kết luận mức độ bão hòa CPU kéo dài.

### 5.2. Giả thuyết nguyên nhân từ mã nguồn (Cần kiểm chứng thêm)

1. **Giả thuyết 1 — Giới hạn `1 worker × 4 threads` trên mỗi container Flask + Python GIL:**
   - *Cơ sở mã nguồn:* [services/hotel-service/Dockerfile](../../services/hotel-service/Dockerfile#L11) và [services/booking-service/Dockerfile](../../services/booking-service/Dockerfile#L13) đều cấu hình `gunicorn --bind 0.0.0.0:8000 --workers 1 --threads 4 wsgi:app`.
   - *Cơ chế giả thuyết:* Một tiến trình Python đơn chỉ có tối đa 4 luồng xử lý đồng thời và dùng chung GIL; khi lưu lượng đồng thời tăng lên 100 users, các request trên `hotel-service` (kể cả endpoint chỉ đọc đơn giản như `GET /hotels/[id]` với `p95=2,200ms`) có thể đang phải xếp hàng chờ thread rảnh ở Gunicorn backlog.
   - *Cách kiểm chứng:* Thử tăng `--workers` lên `2` hoặc `4` trên stack test và đo lại ở `100u` (kèm thu `docker stats` theo chu kỳ 1s) để xem `p95` và CPU có cải thiện tỷ lệ thuận hay không.
2. **Giả thuyết 2 — Chuỗi gọi REST đồng bộ liên service (`timeout=2s`) trong lúc giữ DB session/transaction:**
   - *Cơ sở mã nguồn:* Trong [services/shared/internal.py](../../services/shared/internal.py#L17-L42), `internal_request()` mở mới `http.client.HTTPConnection(host, port=8000, timeout=2)` cho mỗi lần gọi (không dùng connection pool) và ném `503 DEPENDENCY_UNAVAILABLE` nếu vượt 2 giây. Trong [services/booking-service/app/api/routes.py](../../services/booking-service/app/api/routes.py#L80-L97), `create_booking()` gọi `room_snapshot()` **bên trong** `with db.session.begin()` sau khi đã lấy `pg_advisory_xact_lock`. Tương tự, [services/hotel-service/app/api/routes.py](../../services/hotel-service/app/api/routes.py#L71-L109) gọi `available_ids()` bên trong `with db.session()`.
   - *Cơ chế giả thuyết:* Khi một service phía hạ nguồn chậm >2s (hoặc đang xếp hàng chờ Gunicorn thread), lời gọi nội bộ chạm `timeout=2s` và trả `503`, đồng thời giữ connection pool SQLAlchemy lâu hơn cho các request đang mở transaction. Điều này phù hợp với quan sát `PATCH /bookings/[id]` (không gọi liên service) vẫn giữ `p95=79ms` và `0%` lỗi ở `100u`.
   - *Cách kiểm chứng:* Ghi log thời gian từng pha (DB wait vs `internal_request` duration) hoặc tách `room_snapshot()` ra ngoài `db.session.begin()` rồi chạy lại `100u` để đo mức giảm lỗi `503`.
3. **Giả thuyết 3 — Overhead TCP mới và `pool_pre_ping=True` ở tải cao:**
   - *Cơ sở mã nguồn:* [services/shared/database.py](../../services/shared/database.py#L9-L10) bật `pool_pre_ping=True` (`pool_size=5, max_overflow=10` mặc định) và [gateway/nginx.conf](../../gateway/nginx.conf#L3-L7) chưa cấu hình `keepalive` cho upstream. Ngoài ra `list_hotels()` / `list_rooms()` hiện gọi `.all()` và phân trang trên Python (ít tác động với seed 2 khách sạn/8 phòng, nhưng có thể ảnh hưởng khi mở rộng dataset 20–30 khách sạn hoặc lớn hơn).
   - *Cách kiểm chứng:* Profiling từng request hoặc A/B test bật upstream `keepalive` / `urllib3.PoolManager` và đo lại độ trễ tail latency (`p95`/`p99`).

### 5.3. Đề xuất cải tiến ưu tiên (chưa áp dụng trong nhánh này để giữ nguyên baseline)

| Ưu tiên | Hạng mục cải tiến | Tác động kỳ vọng | Cần kiểm chứng lại |
|---|---|---|---|
| **P1** | Tham số hóa và tăng worker Gunicorn cho `hotel-service` và `booking-service` (ví dụ `--workers 2 --threads 4`) | Kiểm chứng giả thuyết GIL/thread queue; tăng concurrency từ 4 lên 8 luồng xử lý song song | Đo lại `50u` và `100u` với `docker stats` liên tục, theo dõi mức RAM tăng thêm (~80 MiB/worker) |
| **P1** | Tách lời gọi `room_snapshot(room_id)` trong `create_booking()` ra **trước** `with db.session.begin()` | Giảm thời gian giữ kết nối DB pool và transaction lock khi `hotel-service` chậm | Chạy lại `test_core_api.py` và đo lại p95 + tỷ lệ `503` của `POST /bookings` |
| **P2** | Dùng HTTP connection pool trong `services/shared/internal.py` và bật `keepalive` trong `gateway/nginx.conf` | Giảm overhead TCP handshake nội bộ ở tải cao | A/B test tại `100u` |
| **P3** | Đẩy `LIMIT/OFFSET` và `COUNT(*)` xuống SQL trong `list_hotels()` / `list_rooms()` (đặc biệt khi mở rộng lên 20–30+ khách sạn) | Tránh đọc `.all()` vào RAM Python khi catalog tăng quy mô | Kiểm tra parity với OpenAPI pagination tests |

---

## 6. Giới hạn của Phép đo Cục bộ (Local Test Limitations)

- **Dữ liệu seed baseline nhỏ (`2` khách sạn, `8` phòng):** Kết quả đo hiện tại phản ánh chi phí framework, serialization, network nội bộ và cơ chế đồng bộ giữa các service, **không** phản ánh chi phí truy vấn/index PostgreSQL khi bảng `hotels`, `rooms`, `bookings` có quy mô lớn. Khi dataset mới (20–30 khách sạn tại Đà Nẵng) hoàn tất, cần chạy lại toàn bộ suite bằng chế độ `--catalog-mode auto` trên final release.
- **Chạy chung một máy laptop (`5.95 GB` RAM, `2.814 GiB` Docker VM):** Locust (load generator) và toàn bộ 8 container SUT cùng chia sẻ CPU và bộ nhớ loopback trên một máy Windows 11 + WSL2, nên có cạnh tranh CPU ở mức `100u`.
- **Snapshot `docker stats --no-stream` đơn điểm:** Chỉ chụp 1 lần ở giữa mỗi tier (và trùng chu kỳ `healthcheck` 5s của một số container), không thay thế giám sát liên tục.
- **Không đo live Gemini / live OSM:** `AI_PROVIDER=fake` và `PLACES_PROVIDER=seed` để loại nhiễu mạng/quota bên ngoài.
- **Không chạy `auth` và `moderation` trong steady-state:** Chỉ benchmark luồng trọng tâm Catalog, Search/Availability và Booking.

---

## 7. Hướng dẫn Live Demo ngắn (Thống nhất giữa Report, README & Bàn giao)

Kịch bản demo trực tiếp sử dụng mức tải an toàn **`10 users`, `spawn rate = 2 users/s`, `45 giây`** (`~9–10 req/s`, `0%` lỗi và `0` exceptions trên kết quả đo thực tế).

### Bước 1: Cài đặt phụ thuộc (chỉ làm 1 lần)

```powershell
.\.venv\Scripts\python.exe -m pip install -r tests/performance/requirements.txt
```

### Bước 2: Khởi chạy stack test cô lập (không dùng volume development)

```powershell
$perfEnv = Join-Path $env:TEMP "hotelgenie-w15-perf.env"
.\.venv\Scripts\python.exe -B scripts/init_local_env.py --output $perfEnv --gateway-port 18088
docker compose --env-file $perfEnv -p hotelgenie-w15-perf up --build -d --wait --wait-timeout 180
```

*(Tùy chọn chế độ dữ liệu: mặc định `PERF_CATALOG_MODE=auto` tự động lấy toàn bộ hotel/room đang có qua API; nếu muốn tái hiện đúng seed 2 khách sạn / 8 phòng của baseline cũ thì đặt `$env:PERF_CATALOG_MODE = "seed"` hoặc `--catalog-mode seed`.)*

### Bước 3: Mở Locust Web UI cho TV1 trình chiếu

```powershell
.\.venv\Scripts\locust.exe -f tests/performance/locustfile.py --host http://127.0.0.1:18088 --web-host 127.0.0.1 --web-port 8089
```

1. Mở trình duyệt tại `http://127.0.0.1:8089`.
2. Nhập: **Number of users** = `10`, **Ramp up** = `2`, **Run time** = `45s` (trong *Advanced options*), rồi nhấn **Start**.
3. Chuyển sang tab **Charts** và chỉ vào 3 biểu đồ:
   - **Total Requests per Second (RPS):** Đường xanh tăng đều theo ramp-up lên khoảng `9–10 req/s`, đường đỏ (`Failures/s`) nằm sát `0`.
   - **Response Times (ms):** Hai đường `50th percentile` (~`20 ms`) và `95th percentile` (~`40–60 ms`) đi ngang ổn định.
   - **Number of Users:** Tăng từ `0` lên `10` theo bậc `2 users/s`.
4. Kiểm tra tab **Failures** và **Exceptions** đều bằng `0`, sau đó mở thêm [tier_50u_120s_run2.html](./evidence/performance/tier_50u_120s_run2.html) và [tier_100u_120s.html](./evidence/performance/tier_100u_120s.html) để minh họa đường cong bão hòa ở `50u`/`100u`.

*(Nếu muốn chạy bản headless tự động kiểm tra điều kiện `exceptions == 0` và `smoke_zero_failures` ra thư mục tạm `$env:TEMP\hotelgenie-live-demo`:)*

```powershell
.\.venv\Scripts\python.exe -B tests/performance/run_perf_suite.py --host http://127.0.0.1:18088 --project hotelgenie-w15-perf --output-dir "$env:TEMP\hotelgenie-live-demo" --mode live-demo --catalog-mode auto
```

### Bước 4: Dọn dẹp stack cô lập sau demo

```powershell
docker compose --env-file $perfEnv -p hotelgenie-w15-perf down --volumes
Remove-Item -LiteralPath $perfEnv -ErrorAction SilentlyContinue
```

---

## 8. Chỉ mục Evidence (trong `docs/week15/evidence/performance/`)

| Tệp | Nội dung |
|---|---|
| [environment.txt](./evidence/performance/environment.txt) | SHA, thông số Host/Docker/Python/Locust, seed, trạng thái Compose |
| [summary.json](./evidence/performance/summary.json) | Tổng hợp JSON đầy đủ tất cả tier và `conflict_probe` của lần đo baseline (`96b6d83`) |
| `warmup_*` (`stats.csv`, `stats_history.csv`, `failures.csv`, `exceptions.csv`, `.html`, `_breakdown.json`, `.txt`) | Dữ liệu warm-up (`10u/20s`) |
| `smoke_*` | Dữ liệu smoke (`5u/30s`) |
| `tier_10u_60s_*` & [docker_stats_tier_10u_60s.txt](./evidence/performance/docker_stats_tier_10u_60s.txt) | Dữ liệu tải nhẹ `10u/60s` |
| `tier_50u_120s_run1_*` & `tier_50u_120s_run2_*` + `docker_stats_tier_50u_120s_run*.txt` | Dữ liệu 2 lần lặp `50u/120s` |
| `tier_100u_120s_*` & [docker_stats_tier_100u_120s.txt](./evidence/performance/docker_stats_tier_100u_120s.txt) | Dữ liệu tải cao `100u/120s` |
| [conflict_probe.json](./evidence/performance/conflict_probe.json) & [conflict_probe.txt](./evidence/performance/conflict_probe.txt) | Kết quả probe 10 luồng tranh cùng phòng/ngày (`1×201`, `9×409`, `0×5xx`) |

---

## 9. 5 Câu hỏi Bảo vệ và Trả lời (Dựa trên Code và Dữ liệu thật)

1. **Tại sao chọn bộ tải 90% đọc / 10% ghi, think time 0.5–1.5s và dừng ở 100 users thay vì 200 users?**  
   - *Trả lời:* Trong [locustfile.py](../../tests/performance/locustfile.py), tổng trọng số task là `95`, nhưng do task `booking_create_and_cancel` (`weight=5`) phát `2` HTTP request (`POST` rồi `PATCH`) nên tại trạng thái `0%` lỗi tỷ trọng HTTP đạt `90%` đọc / `10%` ghi (sát hành vi tìm/xem phòng nhiều hơn đặt phòng). Think time `0.5–1.5s` tránh tạo vòng lặp 0ms giả tạo; auth pool được đăng nhập trước ở `test_start` để không lẫn chi phí `scrypt`. Không chạy 200 users vì Docker Desktop trên laptop `5.95 GB` RAM chỉ có `2.814 GiB` RAM VM, và tại `100u` trong [tier_100u_120s_stats.csv](./evidence/performance/tier_100u_120s_stats.csv) hệ thống đã tăng `p95` lên `2,300 ms` và xuất hiện `65` lỗi `503`.

2. **Làm sao kiểm soát tồn kho khi benchmark `POST /api/v1/bookings`, kiểm tra contract `201`, và phân biệt `409` với lỗi hệ thống?**  
   - *Trả lời:* Trong [locustfile.py](../../tests/performance/locustfile.py), `_ensure_catalog()` tự động lấy toàn bộ phòng/khách sạn đang active (`auto` mode cho dataset mới) hoặc dùng seed cố định (`seed` mode). `_allocate_unique_slot()` dùng `_SLOT_COUNTER` chia slot `(room_id, check_in, check_out)` duy nhất theo `PERF_DAY_OFFSET`, kèm `Idempotency-Key` duy nhất; khi nhận HTTP `201`, `_parse_valid_booking_id()` bắt buộc response phải chứa `id` là UUID hợp lệ (nếu sai sẽ báo `contract_error` và không chạy `PATCH`), sau đó gọi `PATCH` hủy để giải phóng exclusion constraint `no_overlapping_confirmed_booking` ([001_initial.sql](../data-design/001_initial.sql#L65-L67)). Ngoài ra [verify_conflict_probe.py](../../tests/performance/verify_conflict_probe.py) kiểm chứng 10 luồng đặt trùng trả đúng `1 × 201` + `9 × 409 BOOKING_OVERLAP` + `0 × 5xx` ([conflict_probe.json](./evidence/performance/conflict_probe.json)).

3. **Thông lượng (throughput) và p95 thay đổi thế nào khi tăng từ 10 lên 50 và 100 users?**  
   - *Trả lời:* Theo [summary.json](./evidence/performance/summary.json): ở `10u`, đạt `9.67 req/s`, `p50=20ms`, `p95=46ms`, `0%` lỗi. Ở `50u` (2 lần lặp), throughput tăng ~`4.9×` lên `46.82–47.51 req/s`, `p50=31–33ms`, `p95=250–290ms`, lỗi `0.00–0.04%`. Lên `100u`, throughput chỉ tăng lên `64.07 req/s` (`+35%` dù user tăng gấp đôi) trong khi `p50` vọt lên `210ms` (`~6.5×`) và `p95` vọt lên `2,300ms` (`~8–9×`), cho thấy hàng đợi request đã tích tụ.

4. **Các lỗi ở mức tải 50 và 100 users là lỗi gì và giả thuyết nguyên nhân từ code là gì?**  
   - *Trả lời:* Theo [tier_100u_120s_failures.csv](./evidence/performance/tier_100u_120s_failures.csv) và [tier_100u_120s_breakdown.json](./evidence/performance/tier_100u_120s_breakdown.json), toàn bộ `65` lỗi ở `100u` đều là `503 DEPENDENCY_UNAVAILABLE` trên 3 endpoint có gọi REST liên service (`59` lỗi ở `POST /bookings`, `3` ở `GET /hotels [availability]`, `3` ở `GET /hotels/[id]/rooms [availability]`), trong khi `PATCH /bookings/[id]` đạt `p95=79ms` và `0%` lỗi. **Giả thuyết** từ đọc mã nguồn là do `hotel-service` và `booking-service` chạy `--workers 1 --threads 4` ([hotel Dockerfile](../../services/hotel-service/Dockerfile#L11), [booking Dockerfile](../../services/booking-service/Dockerfile#L13)) kết hợp lời gọi đồng bộ `internal_request(..., timeout=2)` ([internal.py](../../services/shared/internal.py#L20)) nằm trong transaction `create_booking()` ([booking routes.py](../../services/booking-service/app/api/routes.py#L80-L97)); tuy nhiên vì `docker stats --no-stream` chỉ là snapshot đơn điểm, cần chạy thêm profiling/A-B test với số worker lớn hơn để xác nhận chắc chắn.

5. **Nếu tối ưu ở bước tiếp theo thì ưu tiên gì, và cách nghiệm thu suite trên Windows cần lưu ý gì?**  
   - *Trả lời:* Về tối ưu (chỉ đề xuất cho giai đoạn sau): (1) thử tăng `--workers` Gunicorn cho `hotel-service`/`booking-service` để kiểm chứng giả thuyết hàng đợi thread/GIL; (2) đưa `room_snapshot()` ra trước `with db.session.begin()`; (3) thêm connection pool HTTP nội bộ trong `internal.py` và `keepalive` tại `gateway/nginx.conf`. Về vận hành kiểm thử trên Windows/Python 3.14: bắt buộc cài `tzdata` trong [requirements.txt](../../tests/performance/requirements.txt) để `ZoneInfo("Asia/Ho_Chi_Minh")` không văng exception, và runner [run_perf_suite.py](../../tests/performance/run_perf_suite.py) kiểm tra điều kiện nghiệm thu `total_exceptions == 0` chứ không chỉ nhìn HTTP failure rate.
