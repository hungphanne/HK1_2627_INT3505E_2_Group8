# Bàn giao TV3 — Performance Testing

- **Thành viên / vai trò:** TV3 — Performance Testing (Tuần 15)
- **Baseline SHA / final SHA:**
  - Baseline `origin/project`: `3aba9e168e4300c3f710efef79f593731606b2fc` (PR #21)
  - Evidence baseline commit: `96b6d83` (lần chạy đo toàn bộ số liệu trong `docs/week15/evidence/performance/`)
  - Final SHA hiện tại: commit mới nhất trên nhánh `feat/w15-performance` (bổ sung auto-discovery catalog, contract check `201`, `tzdata` + preflight/exception gate, sửa link & giả thuyết; giữ nguyên evidence baseline `96b6d83` chờ chạy lại khi có dataset mới trên final release)
- **Branch / PR:** `feat/w15-performance`
- **Việc đã làm:**
  - Thiết kế và triển khai bộ kiểm thử tải Locust trong [tests/performance/](../../tests/performance/) (tổng trọng số task = `95`, tương ứng `90%` đọc / `10%` ghi HTTP khi `0%` lỗi; think time `0.5–1.5s`; auth pool trước phép đo; cấp phát slot booking duy nhất + `Idempotency-Key` + hủy booking giải phóng tồn kho; phân tách `409` business conflict với `5xx` system error).
  - Bổ sung chế độ `PERF_CATALOG_MODE=auto` (mặc định) tự động phân trang `GET /api/v1/hotels` và `GET /api/v1/hotels/{id}/rooms` để hỗ trợ dataset mới 20–30 khách sạn tại Đà Nẵng, đồng thời giữ `PERF_CATALOG_MODE=seed` để tái hiện baseline 2 khách sạn / 8 phòng.
  - Bổ sung kiểm tra schema `id` (UUID hợp lệ) trong response `201` của `POST /api/v1/bookings`, đánh dấu `contract_error` nếu thiếu/sai định dạng thay vì tính là thành công.
  - Bổ sung dependency `tzdata>=2024.1` vào [requirements.txt](../../tests/performance/requirements.txt), thêm preflight kiểm tra `ZoneInfo("Asia/Ho_Chi_Minh")` trên cả runner Python và Python của Locust, và bổ sung điều kiện nghiệm thu bắt buộc `total_exceptions == 0` từ `*_exceptions.csv` trong `run_perf_suite.py`.
  - Tạo script probe tranh chấp đồng thời (`verify_conflict_probe.py`) hỗ trợ cả `auto` và `seed`, cùng unit test `test_perf_helpers.py` kiểm chứng các helper mới.
  - Chạy toàn bộ chuỗi đo baseline trên stack Docker Compose cô lập `hotelgenie-w15-perf` (Warm-up `10u/20s`, Smoke `5u/30s`, `10u/60s`, `50u/120s` × 2 lần lặp, `100u/120s`, Conflict Probe) và viết báo cáo đầy đủ [performance-test-report.md](./performance-test-report.md).
- **Việc chưa xong / blocker:**
  - Chưa chạy lại benchmark trên dataset 20–30 khách sạn tại Đà Nẵng (sẽ chạy lại sau khi TV làm dữ liệu hoàn tất và tích hợp final release).
  - Chưa trực tiếp buổi hướng dẫn chạy thử cùng TV1 (cần thực hiện theo mục 7 báo cáo trước khi chốt bảo vệ).
  - Mức `200 users` chủ động không chạy vì máy đo có `5.95 GB` RAM host (`2.814 GiB` RAM Docker VM) và tại `100 users` `p95` đã tăng lên `2,300 ms` kèm lỗi `503`.
- **File và hàm quan trọng (đường dẫn + giải thích):**
  - [tests/performance/requirements.txt](../../tests/performance/requirements.txt) — Khóa phiên bản `locust==2.47.0` và `tzdata>=2024.1`.
  - [tests/performance/locustfile.py](../../tests/performance/locustfile.py) — Chứa `_verify_timezone()`, `_ensure_catalog()`, `_discover_catalog()`, `_ensure_auth_pool()`, `_allocate_unique_slot()`, `_parse_valid_booking_id()`, `_handle_response()`, `on_test_start()`, `on_quitting()`, và lớp `HotelGenieUser`.
  - [tests/performance/verify_conflict_probe.py](../../tests/performance/verify_conflict_probe.py) — Chứa `_verify_timezone()`, `_resolve_target_room()`, `_parse_valid_uuid()`, `main()` bắn 10 thread đồng thời qua `Barrier(10)` vào cùng phòng/ngày để xác minh `1 × 201` và `9 × 409 BOOKING_OVERLAP`.
  - [tests/performance/run_perf_suite.py](../../tests/performance/run_perf_suite.py) — Chứa `_verify_timezone_environment()`, `_preflight()`, `_capture_docker_stats()`, `_parse_stats_csv()`, `_parse_exceptions_csv()`, `_evaluate_acceptance()`, `_run_tier()`, `main()` điều phối các mode `full` / `smoke` / `live-demo` và gate `total_exceptions == 0`.
  - [tests/performance/test_perf_helpers.py](../../tests/performance/test_perf_helpers.py) — Unit test offline kiểm tra timezone preflight, auto-discovery 25 khách sạn, contract check `201`, parser exceptions và acceptance gate.
  - [tests/performance/README.md](../../tests/performance/README.md) — Hướng dẫn cài đặt, chạy full benchmark (`auto` / `seed`), chạy live demo Web UI và dọn dẹp stack.
  - [docs/week15/performance-test-report.md](./performance-test-report.md) — Báo cáo kiểm thử hiệu năng TV3 hoàn chỉnh.
- **Lệnh chạy từ repository root (thống nhất với Report & README):**
  - Cài phụ thuộc (bắt buộc có `tzdata`):
    ```powershell
    .\.venv\Scripts\python.exe -m pip install -r tests/performance/requirements.txt
    ```
  - Dựng stack test cô lập:
    ```powershell
    $perfEnv = Join-Path $env:TEMP "hotelgenie-w15-perf.env"
    .\.venv\Scripts\python.exe -B scripts/init_local_env.py --output $perfEnv --gateway-port 18088
    docker compose --env-file $perfEnv -p hotelgenie-w15-perf up --build -d --wait --wait-timeout 180
    ```
  - Chạy unit test offline cho helper Locust (không cần Docker):
    ```powershell
    .\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/performance/test_perf_helpers.py
    ```
  - Chạy toàn bộ bộ đo với dataset mới (`auto`) hoặc tái hiện seed cũ (`seed`):
    ```powershell
    .\.venv\Scripts\python.exe -B tests/performance/run_perf_suite.py --host http://127.0.0.1:18088 --project hotelgenie-w15-perf --output-dir docs/week15/evidence/performance --mode full --catalog-mode auto
    ```
  - Chạy kịch bản live demo Web UI trực tiếp cho TV1 (`http://127.0.0.1:8089`, đặt **10 users / Ramp up = 2 / Run time = 45s**):
    ```powershell
    .\.venv\Scripts\locust.exe -f tests/performance/locustfile.py --host http://127.0.0.1:18088 --web-host 127.0.0.1 --web-port 8089
    ```
  - Hoặc chạy live demo headless kiểm tra gate `exceptions == 0` ra thư mục tạm:
    ```powershell
    .\.venv\Scripts\python.exe -B tests/performance/run_perf_suite.py --host http://127.0.0.1:18088 --project hotelgenie-w15-perf --output-dir "$env:TEMP\hotelgenie-live-demo" --mode live-demo --catalog-mode auto
    ```
  - Dọn dẹp stack cô lập:
    ```powershell
    docker compose --env-file $perfEnv -p hotelgenie-w15-perf down --volumes
    Remove-Item -LiteralPath $perfEnv -ErrorAction SilentlyContinue
    ```
- **Môi trường / dữ liệu / provider:**
  - Windows 11 (`NT 10.0.26300.0`), AMD Ryzen 5 3500U (4C/8T), `5.95 GB` RAM; Docker Engine `29.9.2` (`8` CPUs, `2.814 GiB` RAM VM), Docker Compose `v5.6.1`, Python `3.13.12`, Locust `2.47.0`, `tzdata 2026.6`.
  - Baseline seed: PostgreSQL `16-alpine` với `DEMO_SEED=1` (2 khách sạn, 8 phòng); Redis `7-alpine`; `AI_PROVIDER=fake`, `PLACES_PROVIDER=seed` (không gọi Gemini/OSM live).
- **Kết quả thực tế PASS/FAIL/SKIP hoặc chỉ số đo:**
  - Unit tests `test_perf_helpers.py`: **PASS** (`5 passed`).
  - Baseline benchmark (commit `96b6d83`, `DEMO_SEED=1`):
    - `Warm-up (10u/20s)`: 155 reqs, 0 lỗi (0.00%), `0` exceptions, `8.65 req/s`, `p50=20.0ms`, `p95=82.0ms`.
    - `Smoke (5u/30s)`: **PASS** — 132 reqs, 0 lỗi (0.00%), `0` exceptions, `4.71 req/s`, `p50=19.0ms`, `p95=44.0ms`.
    - `10u/60s`: **PASS** — 565 reqs, 0 lỗi (0.00%), `0` exceptions, `9.67 req/s`, `p50=20.0ms`, `p95=46.0ms`.
    - `50u/120s (Run 1)`: 5,566 reqs, 2 lỗi `503` trên `POST /bookings` (0.04%), `0` exceptions, `46.82 req/s`, `p50=33.0ms`, `p95=290.0ms`.
    - `50u/120s (Run 2)`: 5,595 reqs, 0 lỗi (0.00%), `0` exceptions, `47.51 req/s`, `p50=31.0ms`, `p95=250.0ms`.
    - `100u/120s`: 7,599 reqs, 65 lỗi `503 DEPENDENCY_UNAVAILABLE` (0.86%: 59 trên `POST /bookings`, 3 trên `GET /hotels [availability]`, 3 trên `GET /hotels/[id]/rooms [availability]`), `0` exceptions, `64.07 req/s`, `p50=210.0ms`, `p95=2,300.0ms`.
    - `Conflict Probe (10 threads)`: **PASS** — `1 × 201 CREATED`, `9 × 409 BOOKING_OVERLAP`, `0` lỗi hệ thống, hủy sạch `200`.
    - `Live Demo verification (10u/30s)`: **PASS** — 254 reqs, 0 lỗi (0.00%), `9.07 req/s`, `p50=18.0ms`, `p95=37.0ms`.
- **Evidence (đường dẫn trong repo):**
  - [performance-test-report.md](./performance-test-report.md)
  - [environment.txt](./evidence/performance/environment.txt)
  - [summary.json](./evidence/performance/summary.json)
  - [conflict_probe.json](./evidence/performance/conflict_probe.json)
  - Các file CSV (`*_stats.csv`, `*_failures.csv`, `*_exceptions.csv`), HTML, raw `.txt`, `_breakdown.json` và `docker_stats_*.txt` trong [docs/week15/evidence/performance/](./evidence/performance/).
- **Hạn chế / khuyến nghị:**
  - Baseline seed chỉ có 2 khách sạn / 8 phòng, Locust chạy chung máy host qua loopback, và `docker stats --no-stream` chỉ là snapshot đơn điểm — không dùng để khẳng định năng lực production hay nguyên nhân duy nhất chưa kiểm chứng.
  - Đề xuất tối ưu (chỉ đề xuất cho bước sau, chưa sửa backend): thử tăng Gunicorn workers cho `hotel-service` và `booking-service`, đưa `room_snapshot()` ra ngoài `db.session.begin()`, bổ sung HTTP connection pool nội bộ trong `services/shared/internal.py` và `keepalive` trong `gateway/nginx.conf`.
- **Kế hoạch tiếp theo / người chịu trách nhiệm:**
  - Sau khi hoàn tất dataset mới (20–30 khách sạn tại Đà Nẵng) và merge các nhánh liên quan, chạy lại `run_perf_suite.py --catalog-mode auto` trên final release.
  - TV3 trực tiếp hướng dẫn TV1 chạy thử kịch bản demo Web UI `10u / 45s` và đọc biểu đồ trước buổi bảo vệ.

## 5 câu hỏi bảo vệ

1. **Tại sao chọn bộ tải 90% đọc / 10% ghi và giới hạn tối đa 100 users thay vì 200 users?** — Trong `locustfile.py`, tổng task weight là `95`, nhưng `booking_create_and_cancel` (`weight=5`) phát 2 HTTP call nên tỷ trọng HTTP lý thuyết ở `0%` lỗi là `90%` đọc / `10%` ghi; think time `0.5–1.5s`, pre-seed auth pool để không lẫn chi phí `scrypt`, và dừng ở `100u` vì host chỉ có `5.95 GB` RAM (`2.814 GiB` Docker VM) đồng thời `100u` đã ghi nhận `p95=2,300ms` và `65` lỗi `503` — bằng chứng: `locustfile.py`, `environment.txt`, `tier_100u_120s_stats.csv`.
2. **Làm sao kiểm soát tồn kho khi benchmark `POST /api/v1/bookings`, kiểm tra contract `201` và phân biệt `409` với lỗi hệ thống?** — `_ensure_catalog()` hỗ trợ `auto` (lấy toàn bộ hotel/room active qua API) hoặc `seed` (baseline); `_allocate_unique_slot()` cấp `(room_id, check_in, check_out)` duy nhất theo `PERF_DAY_OFFSET` và `_SLOT_COUNTER`; `_parse_valid_booking_id()` bắt buộc response `201` phải có UUID `id` hợp lệ trước khi tính `success` và hủy ngay bằng `PATCH` để giải phóng exclusion constraint `no_overlapping_confirmed_booking`; `verify_conflict_probe.py` kiểm chứng 10 luồng đặt trùng trả `1 × 201` + `9 × 409` + `0 × 5xx` — bằng chứng: `locustfile.py`, `001_initial.sql#L65-L67`, `conflict_probe.json`.
3. **Throughput, p50 và p95 thay đổi thế nào qua các mức tải?** — Tăng gần tuyến tính từ `10u` (`9.67 req/s`, `p50=20ms`, `p95=46ms`, `0%` lỗi) lên `50u` (`46.82–47.51 req/s`, `p50=31–33ms`, `p95=250–290ms`, `0–0.04%` lỗi), rồi tăng chậm ở `100u` (`64.07 req/s`, `p50=210ms`, `p95=2,300ms`, `0.86%` lỗi) — bằng chứng: `summary.json`, `tier_10u_60s_stats.csv`, `tier_50u_120s_run1_stats.csv`, `tier_50u_120s_run2_stats.csv`, `tier_100u_120s_stats.csv`.
4. **Lỗi ở `100u` tập trung ở đâu và giả thuyết nguyên nhân là gì?** — Quan sát: toàn bộ `65` lỗi đều là `503 DEPENDENCY_UNAVAILABLE` trên 3 endpoint có gọi REST liên service, còn `PATCH /bookings/[id]` đạt `p95=79ms` và `0%` lỗi; snapshot `docker stats --no-stream` giữa kỳ ghi nhận `hotel-service` (`130.15% CPU`) và `booking-service` (`103.01% CPU`) cao hơn `postgres` (`24.63%`) và `gateway` (`5.56%`). Giả thuyết cần kiểm chứng thêm: `--workers 1 --threads 4` (`Dockerfile`), `internal_request(..., timeout=2)` (`internal.py#L20`), và gọi `room_snapshot()` bên trong `db.session.begin()` (`booking routes.py#L80-L97`) — bằng chứng: `tier_100u_120s_failures.csv`, `tier_100u_120s_breakdown.json`, `docker_stats_tier_100u_120s.txt`.
5. **Đề xuất cải tiến ưu tiên và yêu cầu nghiệm thu tool đo trên Windows là gì?** — Đề xuất tối ưu (cho bước sau): tăng `--workers` Gunicorn, tách `room_snapshot()` ra ngoài `db.session.begin()`, dùng HTTP connection pool nội bộ và `keepalive` tại Nginx. Về nghiệm thu tool đo: phải cài `tzdata` trong `requirements.txt` để `ZoneInfo("Asia/Ho_Chi_Minh")` chạy được trên Windows/Python 3.14, và `run_perf_suite.py` bắt buộc `total_exceptions == 0` mới PASS — bằng chứng: `requirements.txt`, `run_perf_suite.py`, `test_perf_helpers.py`.

## Xác nhận

- [x] Đã tự chạy lại lệnh bàn giao (offline helpers + baseline trên stack cô lập).
- [ ] Đã hướng dẫn TV1 chạy và giải thích.
- [x] Evidence không chứa thông tin nhạy cảm.
- [x] Phân biệt rõ kết quả thực tế, giả thuyết cần kiểm chứng, đề xuất và hạn chế.
