# HotelGenie · Runbook Chạy Sạch & Demo Nearby Places (OSM Live + Replay Seed Dự Phòng)

Tài liệu này hướng dẫn chạy kiểm thử từ checkout sạch và thực hiện hai kịch bản demo bắt buộc của **WP4 (Nearby Places)**:
1. **Demo OSM Live** (khi môi trường có kết nối mạng tới Overpass API và lead xác nhận cấu hình `PLACES_PROVIDER=osm`).
2. **Demo Replay Offline bằng Seed bắt buộc** (deterministic, không cần mạng ngoài, chạy ổn định trong mọi điều kiện báo cáo/bảo vệ) và kịch bản **Fallback khi live provider timeout/lỗi/quota**.

---

## 1. Kiểm thử nhanh không cần Docker (Checkout sạch + Python)

Phù hợp khi xác minh logic Nearby, kiểm tra hợp đồng OpenAPI và chạy replay dự phòng ngay trên máy local (Windows PowerShell):

```powershell
# 1. Tạo môi trường ảo và cài gói kiểm thử
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r tests/nearby-requirements.txt

# 2. Kiểm tra hợp đồng OpenAPI & Event schemas
.\.venv\Scripts\python.exe -B docs/contracts/validate_contracts.py

# 3. Chạy đầy đủ kiểm thử Nearby (unit, OSM mock, AI explainer & grounding guard, timeout NaN/Infinity, HTTP 200/400/404/429/503/fallback, contract parity)
.\.venv\Scripts\python.exe -B -m pytest -q tests/test_ai_nearby.py

# 4. Chạy kịch bản replay offline bằng seed + mô phỏng fallback timeout/429 (không cần mạng)
.\.venv\Scripts\python.exe -B scripts/demo_nearby_replay.py --mode seed
.\.venv\Scripts\python.exe -B scripts/demo_nearby_replay.py --mode fallback

# 5. (Tuỳ chọn, khi có mạng) Thử gọi OSM Overpass live thật và quan sát source="osm" hoặc fallback tự động
.\.venv\Scripts\python.exe -B scripts/demo_nearby_replay.py --mode osm --osm-timeout 8
```

---

## 2. Chạy toàn bộ hệ thống bằng Docker Compose từ checkout sạch

Yêu cầu: Docker Desktop (Linux containers), Docker Compose v2+ và Python 3.12+.

```powershell
# 1. Tạo file .env local một lần (không ghi đè nếu đã tồn tại, không in secret)
python -B scripts/init_local_env.py

# 2. Kiểm tra cấu hình Compose và dựng toàn bộ stack (PostgreSQL, Redis, migrate, 5 services, Nginx Gateway)
docker compose -p hotelgenie-dev config --quiet
docker compose -p hotelgenie-dev up --build -d --wait --wait-timeout 150
docker compose -p hotelgenie-dev ps -a

# 3. Kiểm tra health và smoke test toàn hệ thống
curl.exe -fsS http://127.0.0.1:8080/healthz
python -B tests/smoke.py --project hotelgenie-dev
```

> **Lưu ý bảo mật:** Không commit `.env`, không dán nội dung `.env` hoặc output `docker compose config` đầy đủ vào PR/báo cáo.

---

## 3. Kịch bản Demo 1 — Replay Offline bằng Seed (Bắt buộc)

Mặc định `.env.example` đặt `PLACES_PROVIDER=seed` để khởi động sạch luôn ổn định và tái lập 100% không phụ thuộc mạng ngoài.

Khách sạn demo từ `docs/data-design/002_demo_seed.sql`:
- Hà Nội: `10000000-0000-4000-8000-000000000001` (`21.0288, 105.8522`)
- Đà Nẵng: `10000000-0000-4000-8000-000000000002` (`16.0614, 108.2240`)

```powershell
# 1. 200 — Ăn uống quanh khách sạn Đà Nẵng trong bán kính 1500m (trả Chợ Hàn ~720m và Chợ Cồn ~1,3 km)
curl.exe -i "http://127.0.0.1:8080/api/v1/hotels/10000000-0000-4000-8000-000000000002/nearby-places?category=food&radius_m=1500"

# 2. 200 — Tất cả nhóm quanh khách sạn Hà Nội trong bán kính mặc định 1000m (Hồ Hoàn Kiếm, Phố Tạ Hiện, Nhà hát Lớn)
curl.exe -i "http://127.0.0.1:8080/api/v1/hotels/10000000-0000-4000-8000-000000000001/nearby-places"

# 3. 200 — Giao thông quanh khách sạn Đà Nẵng trong bán kính 2000m (Ga Đà Nẵng ~1,9 km)
curl.exe -i "http://127.0.0.1:8080/api/v1/hotels/10000000-0000-4000-8000-000000000002/nearby-places?category=transport&radius_m=2000"

# 4. 400 — Category không hợp lệ (application/problem+json + X-Request-ID)
curl.exe -i "http://127.0.0.1:8080/api/v1/hotels/10000000-0000-4000-8000-000000000002/nearby-places?category=shopping"

# 5. 400 — Bán kính ngoài biên [100, 5000]
curl.exe -i "http://127.0.0.1:8080/api/v1/hotels/10000000-0000-4000-8000-000000000002/nearby-places?radius_m=50"

# 6. 404 — Khách sạn không tồn tại
curl.exe -i "http://127.0.0.1:8080/api/v1/hotels/10000000-0000-4000-8000-000000000999/nearby-places"
```

**Kỳ vọng kiểm tra:**
- Các lệnh 1–3 trả `HTTP 200`, `source: "seed"`, `is_fallback: true` ở **cả response và từng phần tử** trong `data`.
- Mọi địa điểm nằm đúng trong `radius_m` và `category`, có `explanation` bám sát khoảng cách thực tế.
- Các lệnh 4–6 trả `application/problem+json` có đủ `type`, `title`, `status`, `detail`, `code`, `request_id` trùng header `X-Request-ID`.

---

## 4. Kịch bản Demo 2 — OSM Live và Chuyển Dự Phòng (Fallback)

### 4.1. Bật OSM Live trên Docker Compose
Cập nhật trong `.env` (hoặc truyền biến môi trường) rồi khởi động lại riêng `ai-service`:

```powershell
# Trong .env: đặt PLACES_PROVIDER=osm và PLACES_TIMEOUT_SECONDS=8
docker compose -p hotelgenie-dev up -d --force-recreate ai-service

# Gọi API qua Gateway
curl.exe -i "http://127.0.0.1:8080/api/v1/hotels/10000000-0000-4000-8000-000000000002/nearby-places?category=food&radius_m=1000"
```

**Kỳ vọng khi OSM Overpass phản hồi thành công:**
- `HTTP 200`, `source: "osm"`, `is_fallback: false` ở cả response và từng phần tử `data`.
- Nếu khu vực/bán kính không có node phù hợp (ví dụ bán kính nhỏ `radius_m=100` cho `transport`), trả `{"data": [], "source": "osm", "is_fallback": false}` — **không tự fallback sang seed và không bịa địa điểm**.

### 4.2. Chứng minh Fallback khi OSM Timeout / Lỗi / Quá tải
Mô phỏng timeout thực bằng cách đặt `PLACES_TIMEOUT_SECONDS=0.01` (hoặc trỏ `OSM_OVERPASS_URL` tới host không phản hồi), recreate `ai-service` và gọi lại endpoint:

```powershell
# Kiểm tra response fallback
curl.exe -i "http://127.0.0.1:8080/api/v1/hotels/10000000-0000-4000-8000-000000000002/nearby-places?category=food&radius_m=1000"

# Xem log cấu trúc (đã lọc, không chứa secret)
docker compose -p hotelgenie-dev logs --tail=30 ai-service
```

**Kỳ vọng:**
- API vẫn trả `HTTP 200` với `source: "seed"`, `is_fallback: true` ở response và từng item (`seed-dn-004`).
- Log `ai-service` xuất hiện sự kiện `places_provider_fallback` ghi rõ `primary_source: "osm"`, `fallback_source: "seed"`, `error_type` (ví dụ `PlacesProviderTimeoutError` / `PlacesProviderRateLimitError`) và `nearby_places_resolved`.

### 4.3. Dọn dẹp sau demo
```powershell
# Đưa .env về PLACES_PROVIDER=seed nếu muốn dùng chế độ offline mặc định
docker compose -p hotelgenie-dev down
```
