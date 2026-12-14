# Bàn giao TV3 — Performance Testing

- **Thành viên / vai trò:** TV3 — Performance Testing (Tuần 15)
- **Baseline SHA / final SHA:** Baseline `3aba9e168e4300c3f710efef79f593731606b2fc` (PR #21 trên `origin/project`) / Final SHA: commit đầu tiên trên nhánh `feat/w15-performance` (xem `git log -1` trên nhánh này)
- **Branch / PR:** `feat/w15-performance` (chưa merge vào `project`, chưa tạo PR)
- **Việc đã làm:**
  - Thiết kế và triển khai bộ kiểm thử tải Locust trong `tests/performance/` (tỷ trọng 90% đọc / 10% ghi, think time `0.5–1.5s`, auth pool trước phép đo, cấp phát slot booking duy nhất + `Idempotency-Key` + hủy booking giải phóng tồn kho, phân tách `409` business conflict với `5xx` system error).
  - Tạo script probe tranh chấp đồng thời (`verify_conflict_probe.py`) kiểm chứng 10 luồng đặt trùng cùng phòng/ngày.
  - Tạo runner tự động (`run_perf_suite.py`) dựng báo cáo CSV, HTML, `docker stats` snapshot, breakdown JSON và `summary.json`.
  - Chạy toàn bộ chuỗi đo trên stack Docker Compose cô lập `hotelgenie-w15-perf` (Warm-up `10u/20s`, Smoke `5u/30s`, `10u/60s`, `50u/120s` × 2 lần lặp, `100u/120s`, Conflict Probe) và xác minh lại lệnh live demo `10u/30s`.
  - Viết báo cáo đầy đủ [performance-test-report.md](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/performance-test-report.md) kèm phân tích điểm nghẽn (tách rõ quan sát vs giả thuyết), đề xuất cải tiến, hướng dẫn live demo cho TV1 và 5 câu hỏi bảo vệ.
- **Việc chưa xong / blocker:**
  - Chưa mở PR vào `project` (giữ ở nhánh `feat/w15-performance` để nhóm review).
  - Chưa trực tiếp buổi hướng dẫn chạy thử cùng TV1 (cần TV3/nhóm tự chạy cùng TV1 theo mục 7 báo cáo trước khi chốt bảo vệ).
  - Mức `200 users` chủ động không chạy vì máy đo có `5.95 GB` RAM host (`2.814 GiB` RAM Docker VM) và hệ thống đã bão hòa ở `100 users`.
- **File và hàm quan trọng (đường dẫn + giải thích):**
  - [tests/performance/requirements.txt](file:///d:/_UET%202026-2027/SOA/HotelGenie/tests/performance/requirements.txt) — Khóa phiên bản `locust==2.47.0`.
  - [tests/performance/locustfile.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/tests/performance/locustfile.py) — Chứa `_ensure_auth_pool()`, `_allocate_unique_slot()`, `_handle_response()`, `on_test_start()`, `on_quitting()`, và lớp `HotelGenieUser` với 6 tác vụ mô phỏng workload.
  - [tests/performance/verify_conflict_probe.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/tests/performance/verify_conflict_probe.py) — Chứa `main()` bắn 10 thread đồng thời qua `Barrier(10)` vào cùng phòng/ngày để xác minh `1 × 201` và `9 × 409 BOOKING_OVERLAP`.
  - [tests/performance/run_perf_suite.py](file:///d:/_UET%202026-2027/SOA/HotelGenie/tests/performance/run_perf_suite.py) — Chứa `_preflight()`, `_capture_docker_stats()`, `_parse_stats_csv()`, `_run_tier()`, `main()` điều phối các mode `full` / `smoke` / `live-demo`.
  - [tests/performance/README.md](file:///d:/_UET%202026-2027/SOA/HotelGenie/tests/performance/README.md) — Hướng dẫn cài đặt, chạy full benchmark, chạy live demo Web UI và dọn dẹp stack.
  - [docs/week15/performance-test-report.md](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/performance-test-report.md) — Báo cáo kiểm thử hiệu năng TV3 hoàn chỉnh.
- **Lệnh chạy từ repository root (đã thử):**
  - Cài phụ thuộc: `.\.venv\Scripts\python.exe -m pip install -r tests/performance/requirements.txt`
  - Dựng stack test cô lập:
    ```powershell
    $perfEnv = Join-Path $env:TEMP "hotelgenie-w15-perf.env"
    python -B scripts/init_local_env.py --output $perfEnv --gateway-port 18088
    docker compose --env-file $perfEnv -p hotelgenie-w15-perf up --build -d --wait --wait-timeout 180
    ```
  - Chạy toàn bộ bộ đo:
    ```powershell
    .\.venv\Scripts\python.exe -B tests/performance/run_perf_suite.py --host http://127.0.0.1:18088 --project hotelgenie-w15-perf --output-dir docs/week15/evidence/performance --mode full
    ```
  - Chạy kịch bản live demo an toàn (headless đã xác minh `exit=0`):
    ```powershell
    .\.venv\Scripts\python.exe -B tests/performance/run_perf_suite.py --host http://127.0.0.1:18088 --project hotelgenie-w15-perf --output-dir "$env:TEMP\hotelgenie-live-demo" --mode live-demo
    ```
  - Hoặc mở Locust Web UI trực tiếp cho TV1 trình chiếu (`http://127.0.0.1:8089`, đặt 10 users / ramp-up 2 / 45s):
    ```powershell
    .\.venv\Scripts\locust.exe -f tests/performance/locustfile.py --host http://127.0.0.1:18088 --web-host 127.0.0.1 --web-port 8089
    ```
  - Dọn dẹp stack cô lập:
    ```powershell
    docker compose --env-file $perfEnv -p hotelgenie-w15-perf down --volumes
    Remove-Item -LiteralPath $perfEnv
    ```
- **Môi trường / dữ liệu / provider:**
  - Windows 11 (`NT 10.0.26300.0`), AMD Ryzen 5 3500U (4C/8T), `5.95 GB` RAM; Docker Engine `29.9.2` (`8` CPUs, `2.814 GiB` RAM VM), Docker Compose `v5.6.1`, Python `3.13.12`, Locust `2.47.0`.
  - Seed: PostgreSQL `16-alpine` với `DEMO_SEED=1` (2 khách sạn, 8 phòng); Redis `7-alpine`; `AI_PROVIDER=fake`, `PLACES_PROVIDER=seed` (không gọi Gemini/OSM live).
- **Kết quả thực tế PASS/FAIL/SKIP hoặc chỉ số đo:**
  - `Warm-up (10u/20s)`: 155 reqs, 0 lỗi (0.00%), `8.65 req/s`, `p50=20.0ms`, `p95=82.0ms`.
  - `Smoke (5u/30s)`: **PASS** — 132 reqs, 0 lỗi (0.00%), `4.71 req/s`, `p50=19.0ms`, `p95=44.0ms`.
  - `10u/60s`: **PASS** — 565 reqs, 0 lỗi (0.00%), `9.67 req/s`, `p50=20.0ms`, `p95=46.0ms`.
  - `50u/120s (Run 1)`: 5,566 reqs, 2 lỗi `503` trên `POST /bookings` (0.04%), `46.82 req/s`, `p50=33.0ms`, `p95=290.0ms`.
  - `50u/120s (Run 2)`: 5,595 reqs, 0 lỗi (0.00%), `47.51 req/s`, `p50=31.0ms`, `p95=250.0ms`.
  - `100u/120s`: 7,599 reqs, 65 lỗi `503 DEPENDENCY_UNAVAILABLE` (0.86%: 59 trên `POST /bookings`, 3 trên `GET /hotels [availability]`, 3 trên `GET /hotels/[id]/rooms [availability]`), `64.07 req/s`, `p50=210.0ms`, `p95=2,300.0ms`, `hotel-service` `130.15% CPU`, `booking-service` `103.01% CPU`.
  - `Conflict Probe (10 threads)`: **PASS** — `1 × 201 CREATED`, `9 × 409 BOOKING_OVERLAP`, `0` lỗi hệ thống, hủy sạch `200`.
  - `Live Demo verification (10u/30s)`: **PASS** — 254 reqs, 0 lỗi (0.00%), `9.07 req/s`, `p50=18.0ms`, `p95=37.0ms`.
- **Evidence (đường dẫn hoặc link):**
  - [docs/week15/performance-test-report.md](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/performance-test-report.md)
  - [docs/week15/evidence/performance/environment.txt](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/environment.txt)
  - [docs/week15/evidence/performance/summary.json](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/summary.json)
  - [docs/week15/evidence/performance/conflict_probe.json](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance/conflict_probe.json)
  - Các file CSV, HTML, raw `.txt`, `_breakdown.json` và `docker_stats_*.txt` trong [docs/week15/evidence/performance/](file:///d:/_UET%202026-2027/SOA/HotelGenie/docs/week15/evidence/performance).
- **Hạn chế / khuyến nghị:**
  - Seed chỉ có 2 khách sạn / 8 phòng và Locust chạy chung máy host với Docker qua loopback, nên **không** dùng số liệu này để kết luận năng lực production.
  - Đề xuất tối ưu (chỉ đề xuất, chưa sửa code trong phạm vi đo baseline): tăng Gunicorn workers cho `hotel-service` và `booking-service`, đưa `room_snapshot()` ra ngoài `db.session.begin()`, bổ sung HTTP connection pool nội bộ trong `services/shared/internal.py` và `keepalive` trong `gateway/nginx.conf`.
- **Kế hoạch tiếp theo / người chịu trách nhiệm:**
  - TV3 hướng dẫn trực tiếp TV1 chạy kịch bản demo Web UI `10u / 45s` và đọc biểu đồ trước buổi bảo vệ.
  - Nhóm xem xét mở PR từ `feat/w15-performance` vào `project` sau khi review xong các file báo cáo/test.

## 5 câu hỏi bảo vệ

1. **Tại sao chọn bộ tải 90% đọc / 10% ghi và giới hạn tối đa 100 users thay vì 200 users?** — Chọn tỷ trọng đọc cao phản ánh hành vi tìm/xem phòng trước khi đặt (`locustfile.py`), think time `0.5–1.5s`, pre-seed auth pool để không lẫn chi phí `scrypt`, và dừng ở `100u` vì host chỉ có `5.95 GB` RAM (`2.814 GiB` Docker VM) đồng thời `100u` đã bão hòa CPU service (`130.15%` / `103.01%`) và phát sinh `503` — bằng chứng: `environment.txt`, `docker_stats_tier_100u_120s.txt`, `tier_100u_120s_stats.csv`.
2. **Làm sao kiểm soát tồn kho khi benchmark `POST /api/v1/bookings` và phân biệt `409` nghiệp vụ với lỗi hệ thống?** — `_allocate_unique_slot()` cấp `(room_id, check_in, check_out)` duy nhất theo `PERF_DAY_OFFSET` và `_SLOT_COUNTER`, dùng `Idempotency-Key` duy nhất và hủy ngay bằng `PATCH` để giải phóng exclusion constraint `no_overlapping_confirmed_booking`; `_STATUS_COUNTS` tách `409 BOOKING_OVERLAP` khỏi `5xx`, và `verify_conflict_probe.py` kiểm chứng 10 luồng đặt trùng trả `1 × 201` + `9 × 409` + `0 × 5xx` — bằng chứng: `locustfile.py`, `001_initial.sql#L65-L67`, `conflict_probe.json`.
3. **Throughput, p50 và p95 thay đổi thế nào qua các mức tải?** — Tăng gần tuyến tính từ `10u` (`9.67 req/s`, `p50=20ms`, `p95=46ms`, `0%` lỗi) lên `50u` (`46.82–47.51 req/s`, `p50=31–33ms`, `p95=250–290ms`, `0–0.04%` lỗi), rồi chạm ngưỡng bão hòa ở `100u` (`64.07 req/s`, `p50=210ms`, `p95=2,300ms`, `0.86%` lỗi) — bằng chứng: `summary.json`, `tier_10u_60s_stats.csv`, `tier_50u_120s_run1_stats.csv`, `tier_50u_120s_run2_stats.csv`, `tier_100u_120s_stats.csv`.
4. **Điểm nghẽn ở 100 users nằm ở thành phần nào và nguyên nhân giả thuyết từ code là gì?** — Quan sát: `hotel-service` (`130.15% CPU`) và `booking-service` (`103.01% CPU`) bão hòa trong khi Postgres (`24.63%`) và Nginx (`5.56%`) còn dư tải; toàn bộ `65` lỗi `503 DEPENDENCY_UNAVAILABLE` rơi vào 3 endpoint có gọi REST đồng bộ liên service, còn `PATCH /bookings/[id]` (local DB) đạt `p95=79ms` và `0%` lỗi. Giả thuyết: Gunicorn chỉ có `--workers 1 --threads 4` (`Dockerfile`), `internal_request()` mở mới `HTTPConnection(..., timeout=2)` mỗi lần gọi (`internal.py#L20`), và `create_booking()` gọi `room_snapshot()` khi đang giữ `db.session.begin()` (`booking routes.py#L80-L97`) — bằng chứng: `docker_stats_tier_100u_120s.txt`, `tier_100u_120s_failures.csv`, `tier_100u_120s_breakdown.json`.
5. **Đề xuất cải tiến ưu tiên là gì và vì sao?** — (1) Tăng `--workers` Gunicorn cho `hotel-service`/`booking-service` để vượt giới hạn GIL 1 tiến trình; (2) Tách `room_snapshot()` ra trước `with db.session.begin()` để không giữ transaction/lock DB khi chờ HTTP; (3) Thêm connection pool nội bộ trong `internal.py` và `keepalive` ở `gateway/nginx.conf` — bằng chứng: `services/hotel-service/Dockerfile#L11`, `services/booking-service/Dockerfile#L13`, `services/booking-service/app/api/routes.py#L80-L97`, `services/shared/internal.py#L17-L42`, `gateway/nginx.conf#L3-L7`.

## Xác nhận

- [x] Đã tự chạy lại lệnh bàn giao.
- [ ] Đã hướng dẫn TV1 chạy và giải thích.
- [x] Evidence không chứa thông tin nhạy cảm.
- [x] Phân biệt rõ kết quả thực tế, đề xuất và hạn chế.
