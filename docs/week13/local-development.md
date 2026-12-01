# HotelGenie · Chạy Phase 1 trên Windows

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

Health trả 200, catalog là scaffold 501, hồ sơ thiếu token trả 401 và internal từ ingress trả 404. Dùng `docker compose -p hotelgenie-dev logs migrate` để xem trạng thái version và seed. `docker compose -p hotelgenie-dev run --rm --no-deps migrate` kiểm tra chạy lại trên cùng DB.

Chỉ Gateway publish port. Dùng `--gateway-port` khi tạo env khác và `--gateway` tương ứng khi chạy smoke. `DEMO_SEED=1` bật catalog minh họa; `DEMO_SEED=0` dùng schema trống và không chạy bài smoke đếm 2 khách sạn/8 phòng. Giữ cùng file môi trường khi dùng lại volume. `docker compose -p hotelgenie-dev down` dừng stack và giữ dữ liệu. Tránh tùy chọn xóa volume khi muốn giữ dữ liệu.

Bootstrap dùng mật khẩu PostgreSQL admin chỉ trong DB và job migration. Năm app dùng DB login theo schema, cùng JWT key local chỉ truyền tới các service cần xác minh. Cấu hình local không dùng cho production. Không chia sẻ file env, output của `docker compose config` đầy đủ hoặc output inspect chứa environment.

Kiểm tra hợp đồng trong virtual environment riêng.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r docs/contracts/requirements.txt
.\.venv\Scripts\python.exe -B docs/contracts/validate_contracts.py
```
