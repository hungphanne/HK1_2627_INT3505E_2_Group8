# Báo cáo Kiểm thử Hiệu năng (TV3 — Performance Testing)

**Hệ thống:** HotelGenie (Tuần 15 — Final Defense)  
**Nhánh làm việc:** `feat/w15-performance`  
**Baseline SHA:** `3aba9e168e4300c3f710efef79f593731606b2fc` (PR #21 trên `origin/project`)  
**Ngày thực hiện đo:** 2026-12-14 (`06:47Z–07:13Z`, tức `13:47–14:13` giờ Việt Nam)  
**Công cụ đo:** Locust `2.47.0` (`Python 3.13.12`)

---

## 1. Mục tiêu và Phạm vi

Mục tiêu của kiểm thử hiệu năng (theo `NFR-09` trong [02-SRS.md](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/02-SRS.md#L334) và checklist TV3) là đo baseline thực tế của HotelGenie trên môi trường Docker Compose cô lập với dữ liệu seed chuẩn, thu thập đầy đủ các chỉ số `p50`, `p95`, `throughput (req/s)`, `error rate (%)` và chi tiết theo từng endpoint, phát hiện ít nhất một điểm nghẽn có bằng chứng dữ liệu và chuẩn bị kịch bản live demo an toàn cho người bảo vệ chính (TV1).

> [!NOTE]
> Báo cáo này **không** tự đặt ngưỡng SLO production và **không** ngoại suy năng lực chịu tải production từ dữ liệu seed nhỏ trên một máy laptop cục bộ.

---

## 2. Môi trường đo và Điều kiện thí nghiệm

Thông tin phần cứng và runtime được ghi trực tiếp trong [environment.txt](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/environment.txt):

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
| **Database Seed** | PostgreSQL `16-alpine`, `DEMO_SEED=1` ([002_demo_seed.sql](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/data-design/002_demo_seed.sql)): **2 khách sạn**, **8 phòng** |
| **Messaging / Cache** | Redis `7-alpine` (`--appendonly yes --appendfsync always`) |
| **Provider AI & Places** | `AI_PROVIDER=fake`, `PLACES_PROVIDER=seed` — **không** gọi Gemini API hoặc OSM/Overpass live |
| **Cấu hình Worker dịch vụ** | Gunicorn mặc định trong các `Dockerfile`: `--workers 1 --threads 4` cho mỗi service Flask |
| **Nhiễu nền** | Trước khi đo đã dừng 5 container cũ đang restart lặp của project `hotelgenie-phase2-team` (không xóa volume) và không chạy test Pytest/Newman khác song song |

---

## 3. Thiết kế Workload và Cấu hình đã chốt

Cấu hình tải được chốt trước khi đo trong [locustfile.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/tests/performance/locustfile.py) và [run_perf_suite.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/tests/performance/run_perf_suite.py):

### 3.1. Tỷ trọng request theo nghiệp vụ (90% Đọc / 10% Ghi)

| Nhóm nghiệp vụ | Endpoint (tên trong Locust) | Trọng số | Tỷ lệ kỳ vọng | Mục đích & dữ liệu sử dụng |
|---|---|---:|---:|---|
| Danh mục khách sạn | `GET /api/v1/hotels` | 25 | 25% | Xoay vòng không filter, `?city=Hà Nội`, `?city=Đà Nẵng`, `?sort=-name&page=1&per_page=10` |
| Lọc khách sạn theo ngày | `GET /api/v1/hotels [availability]` | 15 | 15% | Lọc theo `check_in`/`check_out` (`today + 5..20d`, 2 đêm) + `guests=2`; kích hoạt RPC nội bộ sang `booking-service` |
| Tìm phòng theo khách sạn & ngày | `GET /api/v1/hotels/[id]/rooms [availability]` | 25 | 25% | Lọc phòng thuộc 2 khách sạn seed theo `check_in`/`check_out`, `guests=1..2`, `max_price_vnd=2000000` |
| Chi tiết khách sạn | `GET /api/v1/hotels/[id]` | 20 | 20% | Đọc chi tiết theo UUID của 2 khách sạn seed |
| Chi tiết phòng | `GET /api/v1/rooms/[id]` | 5 | 5% | Đọc chi tiết theo UUID của 8 phòng seed |
| Tạo & hủy booking | `POST /api/v1/bookings` + `PATCH /api/v1/bookings/[id]` | 5 (×2 HTTP calls) | 10% | Tạo 1 booking rồi hủy ngay để giải phóng tồn kho |

### 3.2. Lý do lựa chọn các tham số và cơ chế kiểm soát

1. **Tại sao chọn Locust:** Hỗ trợ mô tả hành trình người dùng bằng Python, thu trực tiếp `p50`/`p95`/`p99`, RPS, CSV lịch sử theo giây và HTML report có biểu đồ tương tác phục vụ live demo cho TV1.
2. **Think time (`0.5s – 1.5s`):** Mô phỏng khoảng dừng đọc kết quả của người dùng và tránh vòng lặp kín `0ms` chỉ đo giới hạn socket loopback trên một laptop.
3. **Tách auth khỏi steady-state workload:** Hook `events.test_start` đăng ký/đăng nhập trước 5 tài khoản khách hàng (`PERF_AUTH_POOL_SIZE=5`) vào bộ nhớ để lấy JWT trước khi sinh tải, tránh chi phí hash mật khẩu `scrypt` của `auth-service` làm nhiễu phép đo luồng catalog/search/booking.
4. **Kiểm soát tồn kho booking và `Idempotency-Key`:**
   - Mỗi lần gọi `POST /api/v1/bookings` cấp phát một slot `(room_id, check_in, check_out)` duy nhất bằng bộ đếm tăng đơn điệu (`_SLOT_COUNTER`) dịch theo `PERF_DAY_OFFSET` riêng từng mức tải (`100`, `200`, `400`, `800`, `1200` ngày sau `hotel_today()`) và `Idempotency-Key` duy nhất (`perf-<run_tag>-<uuid4>`).
   - Ngay khi tạo thành công (`201`), tác vụ gọi `PATCH /api/v1/bookings/{id}` (`{"status": "cancelled"}`) để giải phóng constraint `no_overlapping_confirmed_booking` (`WHERE status = 'confirmed'`).
5. **Phân biệt Business Conflict dự kiến với Lỗi hệ thống:**
   - Bộ tracker trong `locustfile.py` phân loại từng response vào 4 nhóm: `success` (`2xx`), `expected_business_conflict` (`409` với mã `BOOKING_OVERLAP`, `IDEMPOTENCY_KEY_REUSED`, `CANCELLATION_CLOSED`), `client_error` (`4xx` khác), và `system_error` (`5xx` hoặc timeout/kết nối lỗi).
   - Ngoài tải steady-state dùng slot duy nhất, [verify_conflict_probe.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/tests/performance/verify_conflict_probe.py) bắn đồng thời `10` thread vào **cùng 1 phòng và cùng 1 ngày** với 10 `Idempotency-Key` khác nhau để chứng minh hệ thống trả đúng `1 × 201 Created` và `9 × 409 BOOKING_OVERLAP` (`0` lỗi `5xx`).
6. **Lý do thang tải và ngưỡng trần 100 users (không chạy 200 users):**
   - Bổ sung bước **Warm-up (`10 users / 20s`)** trước phép đo chính để các container nạp xong lazy ORM metadata (`db.orm` trong [database.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/services/shared/database.py#L17-L22)) và pool kết nối ban đầu; kết quả warm-up được ghi riêng, không gộp vào bảng so sánh chính.
   - Bổ sung **2 lần lặp tại `50 users / 120s`** (`Run 1`, `Run 2`) với 10s cooldown giữa các mức để kiểm tra tính lặp lại (repeatability).
   - **Không chạy mức `200 users`** vì máy chạy chung cả Docker Desktop (`2.814 GiB` RAM VM / `5.95 GB` host RAM) lẫn Locust, và ngay tại mức `100 users` hai service cốt lõi (`hotel-service` và `booking-service`) đã bão hòa CPU (>100% CPU ở chế độ 1 worker Gunicorn) và bắt đầu phát sinh lỗi timeout nội bộ `503 DEPENDENCY_UNAVAILABLE`.

---

## 4. Kết quả đo thực tế

### 4.1. Bảng tổng hợp theo mức tải

Số liệu trích nguyên văn từ [summary.json](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/summary.json) và các file `*_stats.csv`:

| Mức tải | Users / Spawn / Thời gian | Requests | Failures | Error Rate (%) | Throughput (req/s) | Avg (ms) | p50 (ms) | p95 (ms) | p99 (ms) | Max (ms) | Ghi chú |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| *Warm-up (loại khỏi so sánh)* | `10 / 5s⁻¹ / 20s` | 155 | 0 | 0.00% | 8.65 | 26.83 | 20.0 | 82.0 | 170.0 | 173.6 | Làm nóng ORM/connection pool |
| **Smoke** | `5 / 5s⁻¹ / 30s` | 132 | 0 | 0.00% | 4.71 | 19.88 | 19.0 | 44.0 | 83.0 | 86.3 | Đạt điều kiện sanity check |
| **Tier 1 — Tải nhẹ** | `10 / 5s⁻¹ / 60s` | 565 | 0 | 0.00% | 9.67 | 21.20 | 20.0 | 46.0 | 74.0 | 84.3 | Tuyến tính ổn định |
| **Tier 2 — Tải trung (Run 1)** | `50 / 10s⁻¹ / 120s` | 5,566 | 2 | 0.04% | 46.82 | 80.14 | 33.0 | 290.0 | 890.0 | 2,271.8 | 2 lỗi `503` trên `POST /bookings` |
| **Tier 2 — Tải trung (Run 2)** | `50 / 10s⁻¹ / 120s` | 5,595 | 0 | 0.00% | 47.51 | 61.95 | 31.0 | 250.0 | 460.0 | 669.6 | Lặp lại ổn định (~1.5% chênh RPS) |
| **Tier 3 — Tải cao** | `100 / 20s⁻¹ / 120s` | 7,599 | 65 | 0.86% | 64.07 | 554.08 | 210.0 | 2,300.0 | 5,400.0 | 6,036.1 | Quá tải hàng đợi, p95 tăng ~8× |

### 4.2. Chỉ số tài nguyên container giữa các mức tải (`docker stats --no-stream`)

Trích từ `docker_stats_tier_*.txt` (đo tại giữa thời lượng chạy của từng tier):

| Container | `10u` CPU% / Mem | `50u Run 1` CPU% / Mem | `50u Run 2` CPU% / Mem | `100u` CPU% / Mem |
|---|---|---|---|---|
| `gateway` (nginx) | `2.32%` / `14.62 MiB` | `5.70%` / `12.43 MiB` | `8.19%` / `12.38 MiB` | `5.56%` / `12.89 MiB` |
| `hotel-service` | `6.11%` / `80.67 MiB` | `83.30%` / `81.09 MiB` | **`128.91%`** / `81.75 MiB` | **`130.15%`** / `80.81 MiB` |
| `booking-service` | `19.84%` / `89.30 MiB` | `84.77%` / `80.18 MiB` | **`104.73%`** / `80.34 MiB` | **`103.01%`** / `92.01 MiB` |
| `postgres` | `8.07%` / `91.43 MiB` | `25.86%` / `91.77 MiB` | `44.11%` / `92.95 MiB` | `24.63%` / `93.18 MiB` |
| `redis` | `0.76%` / `9.25 MiB` | `7.02%` / `9.45 MiB` | `2.48%` / `10.09 MiB` | `0.62%` / `9.75 MiB` |

*(Ghi chú quan sát: Trong một số snapshot như `review-service` ở `10u` = `44.98%` hoặc `auth-service` ở `50u` = `77–105%` dù Net I/O gần như đứng yên; nguyên nhân do `compose.yaml` chạy `healthcheck` bằng lệnh `python -c ...` mỗi 5 giây nên trùng thời điểm chụp `docker stats` sẽ thấy CPU spike tức thời của tiến trình healthcheck.)*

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
   - Tổng số lỗi ghi nhận được ở `50u Run 1` (`2` lỗi) và `100u` (`65` lỗi) **100% là lỗi hệ thống `HTTP 503` với mã `DEPENDENCY_UNAVAILABLE`** (xem [tier_50u_120s_run1_failures.csv](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/tier_50u_120s_run1_failures.csv) và [tier_100u_120s_failures.csv](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/tier_100u_120s_failures.csv)).
   - Toàn bộ 65 lỗi ở `100u` rơi đúng vào **3 endpoint có gọi REST đồng bộ liên service**: `POST /api/v1/bookings` (59/406 = `14.53%`), `GET /api/v1/hotels [availability]` (3/1,141 = `0.26%`), và `GET /api/v1/hotels/[id]/rooms [availability]` (3/1,978 = `0.15%`). Các endpoint chỉ đọc một service (`GET /hotels`, `GET /hotels/[id]`, `GET /rooms/[id]`, `PATCH /bookings/[id]`) đều đạt **0% lỗi** ở cả `100u`.
   - Không có bất kỳ `409 BOOKING_OVERLAP` ngẫu nhiên nào trong tải steady-state nhờ cơ chế cấp phát slot duy nhất.
2. **Trong bài kiểm chứng tranh chấp đồng thời có kiểm soát ([conflict_probe.json](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/conflict_probe.json)):**
   - Gửi `10` request `POST /api/v1/bookings` đồng thời (dùng `Barrier(10)`) cùng `room_id=20000000-0000-4000-8000-000000000001` và ngày `2033-10-18..2033-10-19`:
     - **`1 × HTTP 201 CREATED`** (thành công tạo 1 booking duy nhất, sau đó hủy sạch bằng `PATCH` trả `200`)
     - **`9 × HTTP 409 BOOKING_OVERLAP`** (business conflict dự kiến do PostgreSQL GiST exclusion constraint)
     - **`0` lỗi `5xx` hoặc timeout**

---

## 5. Phân tích Điểm nghẽn và Đề xuất Cải tiến

Phần dưới đây tách bạch nghiêm ngặt giữa **dữ liệu quan sát thực tế** và **giả thuyết nguyên nhân từ mã nguồn**.

### 5.1. Quan sát thực tế (Observed)

1. **Đường cong bão hòa (knee of the curve) nằm giữa 50 và 100 users:** Từ `10u` lên `50u`, số user tăng `5×` và throughput tăng gần tuyến tính (`9.67` → `46.82–47.51 req/s`, tức `~4.9×`), trong khi `p50` tăng nhẹ (`20ms` → `31–33ms`). Nhưng từ `50u` lên `100u` (tăng `2×` user), throughput chỉ tăng `1.35×` (`47.51` → `64.07 req/s`), `p50` nhảy vọt `~6.5×` (`31ms` → `210ms`), `p95` nhảy vọt `~8–9×` (`250–290ms` → `2,300ms`), và tỷ lệ lỗi tăng từ `0–0.04%` lên `0.86%`.
2. **Nút cổ chai tập trung ở `hotel-service` và `booking-service`, không phải ở Nginx hay PostgreSQL:** Tại `100u`, `hotel-service` dùng `130.15% CPU` và `booking-service` dùng `103.01% CPU`, trong khi `gateway` chỉ `5.56% CPU`, `postgres` chỉ `24.63% CPU`, và `redis` chỉ `0.62% CPU`.
3. **Chênh lệch rõ giữa `POST /bookings` và `PATCH /bookings/[id]` trên cùng `booking-service`:** Ở `100u`, `PATCH /api/v1/bookings/[id]` đạt `p50=39ms`, `p95=79ms`, `0%` lỗi; trong khi `POST /api/v1/bookings` có `p50=260ms`, `p95=2,900ms`, và **`14.53%` lỗi `503 DEPENDENCY_UNAVAILABLE`**.

### 5.2. Giả thuyết nguyên nhân từ mã nguồn (Hypothesized Root Causes)

1. **Giới hạn `1 worker × 4 threads` trên mỗi container Flask + Python GIL:**
   - [services/hotel-service/Dockerfile](file:///d:/_UET%202026-2027/SOA/HotelGenie/services/hotel-service/Dockerfile#L11) và [services/booking-service/Dockerfile](file:///d:/_UET%202026-2027/SOA/HotelGenie/services/booking-service/Dockerfile#L13) đều chạy `gunicorn --bind 0.0.0.0:8000 --workers 1 --threads 4 wsgi:app`.
   - Một tiến trình Python đơn bị giới hạn bởi GIL và chỉ có tối đa 4 luồng xử lý đồng thời; khi lưu lượng vượt khả năng 4 luồng (đặc biệt khi các luồng đang chờ I/O đồng bộ), request phải xếp hàng ở socket listen backlog của Gunicorn, đẩy `p95` của mọi endpoint trên `hotel-service` (kể cả `GET /hotels/[id]`) lên `2,200–3,600ms`.
2. **Chuỗi gọi REST đồng bộ chéo service có timeout `2s` trong lúc giữ DB session/transaction:**
   - Trong [services/shared/internal.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/services/shared/internal.py#L17-L42), `internal_request()` mở mới một kết nối `http.client.HTTPConnection(host, port=8000, timeout=2)` cho **mỗi lần gọi** (không dùng connection pool/HTTP keep-alive) và ném `unavailable()` (`503 DEPENDENCY_UNAVAILABLE`) nếu quá 2 giây.
   - Trong [services/booking-service/app/api/routes.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/services/booking-service/app/api/routes.py#L80-L97), `create_booking()` mở transaction PostgreSQL (`db.session.begin()`), lấy `pg_advisory_xact_lock`, rồi **khi đang giữ transaction và kết nối DB** lại gọi đồng bộ `room_snapshot()` sang `hotel-service`. Khi `hotel-service` đang nghẽn hàng đợi ở 100 users (>2s), lời gọi nội bộ vượt ngưỡng `timeout=2s`, giải thích trực tiếp 59 lỗi `503` trên `POST /bookings` (và sự đối lập hoàn toàn với `PATCH /bookings/[id]` vốn không gọi sang `hotel-service`).
   - Ngược lại, trong [services/hotel-service/app/api/routes.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/services/hotel-service/app/api/routes.py#L71-L109), `list_hotels()` và `list_rooms()` khi có `check_in`/`check_out` cũng giữ DB session trong khi gọi đồng bộ `available_ids()` sang `booking-service` (giải thích 6 lỗi `503` trên 2 endpoint availability này), đồng thời tải toàn bộ kết quả `.all()` về Python trước khi phân trang qua `page_response()`.
3. **Chi phí `pool_pre_ping=True` và không có HTTP keep-alive tại upstream Nginx:**
   - [services/shared/database.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/services/shared/database.py#L9-L10) bật `pool_pre_ping=True` với cấu hình `pool_size=5, max_overflow=10` mặc định của SQLAlchemy (mỗi request checkout thêm 1 round-trip `SELECT 1` tới Postgres).
   - [gateway/nginx.conf](file:///d:/_UET%202026-2027/SOA/HotelGenie/gateway/nginx.conf#L3-L7) định nghĩa các khối `upstream` chưa cấu hình `keepalive`, tạo kết nối TCP mới tới Gunicorn cho mỗi request qua Gateway.

### 5.3. Đề xuất cải tiến ưu tiên (chưa áp dụng trong tuần 15 để giữ nguyên baseline)

| Ưu tiên | Hạng mục cải tiến | Tác động kỳ vọng | Cần kiểm chứng lại |
|---|---|---|---|
| **P1** | Tăng worker Gunicorn cho `hotel-service` và `booking-service` (ví dụ `--workers 2 --threads 4` hoặc tham số hóa qua biến môi trường `GUNICORN_WORKERS`) | Vượt giới hạn GIL đơn tiến trình, tăng concurrency từ 4 lên 8–16 request xử lý song song và giảm hàng đợi dưới ngưỡng `timeout=2s` | Đo lại `50u` và `100u`, theo dõi RAM vì thêm worker nhân bản mức nhớ (~80 MiB/worker) |
| **P1** | Tách lời gọi `room_snapshot(room_id)` trong `create_booking()` ra **trước** `with db.session.begin()` (chỉ vào DB transaction sau khi đã có snapshot phòng, kiểm tra dữ liệu hợp lệ ở ngoài lock) | Giảm thời gian giữ kết nối DB pool và transaction lock khi `hotel-service` chậm | Kiểm tra lại unit/integration test `test_core_api.py` và đo lại p95 `POST /bookings` |
| **P2** | Tái sử dụng kết nối HTTP nội bộ (`urllib3.PoolManager` / `requests.Session` thread-local hoặc `httpx` client pool) trong `services/shared/internal.py` và bật `keepalive` trong `gateway/nginx.conf` | Giảm overhead TCP handshake nội bộ ở tải cao | Đo lại `100u` |
| **P3** | Đẩy `LIMIT/OFFSET` và `COUNT(*)` xuống SQL trong `list_hotels()` / `list_rooms()` (tương tự cách `list_bookings()` đang làm), đặc biệt khi mở rộng seed lớn hơn 2 khách sạn / 8 phòng | Tránh đọc `.all()` vào RAM Python khi catalog tăng quy mô | Kiểm tra parity với OpenAPI pagination tests |

---

## 6. Giới hạn của Phép đo Cục bộ (Local Test Limitations)

- **Dữ liệu seed nhỏ (`2` khách sạn, `8` phòng):** Chỉ số đo phản ánh chi phí framework, serialization, network nội bộ và cơ chế đồng bộ giữa các service, **không** phản ánh chi phí truy vấn/index PostgreSQL khi bảng `hotels`, `rooms`, `bookings` có hàng chục nghìn đến hàng triệu bản ghi.
- **Chạy chung một máy laptop (`5.95 GB` RAM, `2.814 GiB` Docker VM):** Locust (load generator) và toàn bộ 8 container SUT cùng chia sẻ CPU và bộ nhớ loopback trên một máy Windows 11 + WSL2, nên có cạnh tranh CPU ở mức `100u`.
- **Không đo live Gemini / live OSM:** `AI_PROVIDER=fake` và `PLACES_PROVIDER=seed` để loại nhiễu mạng/quota bên ngoài, do đó latency của các endpoint AI thực tế với provider ngoài nằm ngoài phạm vi benchmark này.
- **Không chạy `auth` và `moderation` trong steady-state:** Chỉ benchmark luồng trọng tâm Catalog, Search/Availability và Booking; việc đăng ký/đăng nhập liên tục (`scrypt`) hoặc pipeline worker Redis Streams cần kịch bản đo riêng nếu mở rộng sau này.

---

## 7. Hướng dẫn Live Demo ngắn cho TV1 (An toàn, Có thể tái lập)

Kịch bản demo trực tiếp sử dụng mức tải an toàn **`10 users`, `spawn rate = 2 users/s`, `45–60 giây`** (`~9–10 req/s`, `0%` lỗi trên kết quả đo thực tế, không làm treo máy khi trình chiếu).

### Bước 1: Khởi chạy stack cô lập (nếu chưa bật)

```powershell
$perfEnv = Join-Path $env:TEMP "hotelgenie-demo-perf.env"
python -B scripts/init_local_env.py --output $perfEnv --gateway-port 18088
docker compose --env-file $perfEnv -p hotelgenie-demo-perf up --build -d --wait --wait-timeout 180
```

### Bước 2: Mở Locust Web UI cho người xem quan sát biểu đồ

```powershell
.\.venv\Scripts\locust.exe -f tests/performance/locustfile.py --host http://127.0.0.1:18088 --web-host 127.0.0.1 --web-port 8089
```

1. Mở trình duyệt tại `http://127.0.0.1:8089`.
2. Nhập: **Number of users** = `10`, **Ramp up** = `2`, **Run time** = `45s` (trong *Advanced options*), rồi nhấn **Start**.
3. Chuyển sang tab **Charts** và chỉ vào 3 biểu đồ:
   - **Total Requests per Second (RPS):** Đường xanh tăng đều theo ramp-up lên khoảng `9–10 req/s`, đường đỏ (`Failures/s`) nằm sát `0`.
   - **Response Times (ms):** Hai đường `50th percentile` (~`20 ms`) và `95th percentile` (~`40–60 ms`) đi ngang ổn định, chứng tỏ hệ thống chưa chạm ngưỡng bão hòa.
   - **Number of Users:** Tăng từ `0` lên `10` theo bậc `2 users/s`.
4. Chuyển nhanh sang tab **Statistics** để chỉ tỷ trọng các endpoint đọc/ghi và cột `95% (ms)`, đồng thời mở sẵn file HTML đã lưu sẵn ([tier_50u_120s_run2.html](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/tier_50u_120s_run2.html) và [tier_100u_120s.html](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/tier_100u_120s.html)) để minh họa hiện tượng tăng `p95` và lỗi `503` khi đẩy lên `100 users`.

### Bước 3: Dọn dẹp sau demo

```powershell
docker compose --env-file $perfEnv -p hotelgenie-demo-perf down --volumes
Remove-Item -LiteralPath $perfEnv
```

---

## 8. Chỉ mục Evidence (trong `docs/week15/evidence/performance/`)

| Tệp | Nội dung |
|---|---|
| [environment.txt](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/environment.txt) | SHA, thông số Host/Docker/Python/Locust, seed, trạng thái Compose |
| [summary.json](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/summary.json) | Tổng hợp JSON đầy đủ tất cả tier và `conflict_probe` |
| `warmup_*` (`stats.csv`, `stats_history.csv`, `failures.csv`, `exceptions.csv`, `.html`, `_breakdown.json`, `.txt`) | Dữ liệu warm-up (`10u/20s`) |
| `smoke_*` | Dữ liệu smoke (`5u/30s`) |
| `tier_10u_60s_*` & [docker_stats_tier_10u_60s.txt](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/docker_stats_tier_10u_60s.txt) | Dữ liệu tải nhẹ `10u/60s` |
| `tier_50u_120s_run1_*` & `tier_50u_120s_run2_*` + `docker_stats_tier_50u_120s_run*.txt` | Dữ liệu 2 lần lặp `50u/120s` |
| `tier_100u_120s_*` & [docker_stats_tier_100u_120s.txt](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/docker_stats_tier_100u_120s.txt) | Dữ liệu tải cao `100u/120s` |
| [conflict_probe.json](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/conflict_probe.json) & [conflict_probe.txt](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/conflict_probe.txt) | Kết quả probe 10 luồng tranh cùng phòng/ngày (`1×201`, `9×409`, `0×5xx`) |

---

## 9. 5 Câu hỏi Bảo vệ và Trả lời (Dựa trên Code và Dữ liệu thật)

1. **Tại sao chọn bộ tải 90% đọc / 10% ghi, think time 0.5–1.5s và dừng ở 100 users thay vì 200 users?**  
   - *Trả lời:* Hệ thống đặt phòng có hành vi chủ yếu là duyệt/tìm phòng trước khi đặt; trọng số trong [locustfile.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/tests/performance/locustfile.py) phân bổ 90% cho `GET /hotels`, `GET /hotels/[id]`, `GET /hotels/[id]/rooms`, `GET /rooms/[id]` và 10% cho cặp `POST /bookings` + `PATCH /bookings/[id]`. Think time `0.5–1.5s` tránh tạo vòng lặp 0ms giả tạo. Không chạy 200 users vì Docker Desktop trên laptop `5.95 GB` RAM chỉ được cấp `2.814 GiB` RAM, và tại `100 users` trong [tier_100u_120s_stats.csv](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/tier_100u_120s_stats.csv) hệ thống đã bộc lộ rõ điểm bão hòa (`p95=2,300ms`, `hotel-service` đạt `130.15% CPU`, xuất hiện `503`).

2. **Khi benchmark `POST /api/v1/bookings`, làm sao kiểm soát tồn kho để không bị `409` giả và phân biệt thế nào với lỗi hệ thống?**  
   - *Trả lời:* Trong [locustfile.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/tests/performance/locustfile.py), `_allocate_unique_slot()` dùng bộ đếm thread-safe `_SLOT_COUNTER` xoay qua 8 phòng seed và tăng ngày lưu trú theo từng tier (`PERF_DAY_OFFSET`), kèm `Idempotency-Key` duy nhất và hủy booking ngay sau khi tạo để giải phóng exclusion constraint `no_overlapping_confirmed_booking` ([001_initial.sql](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/data-design/001_initial.sql#L65-L67)). Bộ đếm `_STATUS_COUNTS` phân tách `409 BOOKING_OVERLAP` (`expected_business_conflict`) khỏi `5xx` (`system_error`). Ngoài ra, [verify_conflict_probe.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/tests/performance/verify_conflict_probe.py) chứng minh khi cố tình cho 10 thread đặt trùng cùng phòng/ngày, DB chặn đúng `1 × 201` và `9 × 409 BOOKING_OVERLAP` với `0` lỗi hệ thống ([conflict_probe.json](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/conflict_probe.json)).

3. **Thông lượng (throughput) và p95 thay đổi thế nào khi tăng từ 10 lên 50 và 100 users?**  
   - *Trả lời:* Theo [summary.json](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/summary.json): ở `10u`, đạt `9.67 req/s`, `p50=20ms`, `p95=46ms`, `0%` lỗi. Ở `50u` (2 lần lặp), throughput tăng ~`4.9×` lên `46.82–47.51 req/s`, `p50=31–33ms`, `p95=250–290ms`, lỗi `0.00–0.04%`. Lên `100u`, throughput chỉ tăng lên `64.07 req/s` (`+35%` dù user tăng gấp đôi) trong khi `p50` vọt lên `210ms` (`~6.5×`) và `p95` vọt lên `2,300ms` (`~8–9×`), cho thấy hàng đợi request đã tích tụ.

4. **Các lỗi ở mức tải 50 và 100 users đến từ đâu? Tại sao `PATCH /bookings/[id]` không lỗi mà `POST /bookings` lỗi tới 14.53%?**  
   - *Trả lời:* Theo [tier_100u_120s_failures.csv](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/tier_100u_120s_failures.csv) và [tier_100u_120s_breakdown.json](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/tier_100u_120s_breakdown.json), toàn bộ `65` lỗi ở `100u` đều là `503 DEPENDENCY_UNAVAILABLE` trên 3 endpoint có gọi REST liên service (`59` lỗi ở `POST /bookings`, `3` ở `GET /hotels [availability]`, `3` ở `GET /hotels/[id]/rooms [availability]`). Trong `create_booking()` ([booking routes.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/services/booking-service/app/api/routes.py#L80-L97)), `booking-service` mở transaction Postgres rồi gọi đồng bộ `room_snapshot()` sang `hotel-service` với `timeout=2` giây ([internal.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/services/shared/internal.py#L20)); khi `hotel-service` nghẽn CPU (`130.15%`) và trễ vượt 2s, `booking-service` trả `503`. Trong khi đó `PATCH /bookings/[id]` chỉ cập nhật local DB của `booking-service` nên đạt `p95=79ms` và `0%` lỗi.

5. **Nếu được phép sửa code để cải thiện hiệu năng ở bước tiếp theo, đề xuất thay đổi nào đầu tiên và dựa trên bằng chứng gì?**  
   - *Trả lời:* Ưu tiên một là tăng `--workers` của Gunicorn cho `hotel-service` và `booking-service` (hiện đang cố định `--workers 1 --threads 4` tại [hotel Dockerfile](file:///d:/_UET%202026-2027/SOA/HotelGenie/services/hotel-service/Dockerfile#L11) và [booking Dockerfile](file:///d:/_UET%202026-2027/SOA/HotelGenie/services/booking-service/Dockerfile#L13)) vì `docker_stats_tier_100u_120s.txt` cho thấy hai service này bão hòa CPU ở mức `103–130%` trong khi Postgres mới ở `24.63%` và Nginx ở `5.56%`. Ưu tiên hai là đưa `room_snapshot()` ra ngoài block `with db.session.begin()` trong `create_booking()` để không giữ transaction/lock PostgreSQL suốt thời gian chờ HTTP sang `hotel-service`, và dùng HTTP connection pool thay vì mở/đóng `HTTPConnection` mới mỗi lần gọi trong `internal_request()`.
