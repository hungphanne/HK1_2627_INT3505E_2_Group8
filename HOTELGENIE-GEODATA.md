# HotelGenie · Dữ liệu địa lý Đà Nẵng và bản đồ Leaflet

Triển khai trong repository root `D:\HK1_2627_INT3505E_2_Group8`, nhánh `project`, HEAD gốc `3aba9e1`. Worktree `.worktrees/danang-geodata` thuộc nhánh `feat/danang-geodata` và sạch khi kiểm tra. GeoData dùng project Compose `hotelgenie-geo-dn-7f43`. Lần kiểm tra Docker ghi nhận cả `hotelgenie-live` và `hotelgenie-w15-perf` vẫn chạy đủ 8 container.

## Dữ liệu và nguồn

GeoJSON đầu vào có 630 feature khách sạn và 2.592 feature POI, gồm cả bản ghi thiếu tên. GeoJSON ban đầu thiếu ID OSM ở feature đã kiểm tra. Osmium xuất lại hai PBF đã lọc với loại, ID, phiên bản và timestamp đối tượng. Header của PBF Việt Nam từ Geofabrik ghi snapshot **2026-12-14T21:21:21Z**, replication sequence 5000. Manifest trong JSON lưu nguồn, timestamp và SHA-256 của hai GeoJSON xuất lại. Timestamp từng đối tượng là thời điểm sửa trên OSM.

`scripts/geodata.py` dùng Shapely sửa hình học không hợp lệ và lấy tọa độ đại diện. Đường LineString dùng trung điểm dọc đường, vùng dùng điểm đại diện Shapely. Chuẩn hóa NFC và khoảng trắng. Gộp theo loại và ID OSM. Các biểu diễn trùng tên chuẩn hóa và loại trong ngưỡng xấp xỉ 30 m được gộp, lưu ID phụ trong aliases. Ưu tiên polygon rồi point. Đây là quy tắc gần đúng, có thể bỏ sót trường hợp đổi tên hoặc gộp nhầm hai địa điểm cùng tên cùng loại ở sát nhau.

Demo chọn khách sạn có tên và địa chỉ từ tags OSM ở vùng trung tâm, gần POI thuộc cả ba nhóm. Địa chỉ giữ phần có ghi trong OSM nên có thể chỉ gồm tên đường. City Đà Nẵng gán theo vùng trích xuất. Tọa độ đại diện không xác định lối vào. Mỗi khách sạn có hai phòng mô phỏng và ID UUIDv5 theo đối tượng OSM cùng mã phòng ổn định. Giá VND/đêm và sức chứa được tạo từ hai mẫu cố định.

| Dữ liệu | Số dòng |
|---|---:|
| Khách sạn demo | 9 |
| Phòng mô phỏng | 18 |
| POI food | 1.819 |
| POI transport | 10 |
| POI entertainment | 69 |
| POI tổng | 1.898 |

Trong nhóm food có 48 bar, 37 pub và 9 nightclub. POI giữ subtype trong `kind` và mã provider để hiển thị chi tiết. Attribution **© OpenStreetMap contributors** và ODbL áp dụng cho phần dữ liệu OSM. Snapshot là bản trích xuất dẫn xuất, phục vụ demo. Bản đồ nền dùng tile OpenStreetMap và hiển thị attribution thường trực. [Nguồn Geofabrik](https://download.geofabrik.de/asia/vietnam.html) · [Bản quyền OSM và ODbL](https://www.openstreetmap.org/copyright) · [Chính sách sử dụng tile](https://operations.osmfoundation.org/policies/tiles/)

### Tạo lại snapshot

Từ PowerShell tại root, với Osmium trong WSL và Shapely trong Python. Các dòng xuất viết vào thư mục tạm trong repo. Dùng tên đầu ra mới nếu đã có file.

```powershell
New-Item -ItemType Directory -Force .venv | Out-Null
python -m pip install --target .venv/geo shapely
wsl -- osmium export -u type_id -a type,id,version,timestamp -o /mnt/d/HK1_2627_INT3505E_2_Group8/.venv/geo-hotels.geojson /mnt/d/HotelGenie-GeoData/danang-hotels.osm.pbf
wsl -- osmium export -u type_id -a type,id,version,timestamp -o /mnt/d/HK1_2627_INT3505E_2_Group8/.venv/geo-pois.geojson /mnt/d/HotelGenie-GeoData/danang-pois.osm.pbf
$env:PYTHONPATH='.venv/geo'
python -B scripts/geodata.py prepare .venv/geo-hotels.geojson .venv/geo-pois.geojson --snapshot 2026-12-14T21:21:21Z
```

## Chạy demo và mở bản đồ

Với project đã dựng, chạy ngay lệnh sau tại repository root rồi mở **[http://127.0.0.1:18175](http://127.0.0.1:18175)**. Gateway demo đang ở cổng 18174.

```powershell
python -B scripts/geo_preview.py --gateway-port 18174 --port 18175
```

Để tạo lại trên project mới, chọn hậu tố riêng và cổng trống. Ví dụ dưới dùng 18177 cho gateway và 18178 cho preview. Preview cần mạng để tải Leaflet và tile OSM. API Nearby đọc snapshot local. Proxy chỉ bind loopback và chỉ chuyển tiếp GET danh sách hotel và Nearby sang Gateway loopback.

```powershell
python scripts/init_local_env.py --output .env.geo-manual-01 --gateway-port 18177
$env:DEMO_SEED='0'
docker compose -f compose.yaml -f compose.geo.yaml --env-file .env.geo-manual-01 -p hotelgenie-geo-manual-01 up --build -d --wait --wait-timeout 150
python -B scripts/geodata.py import --project hotelgenie-geo-manual-01 --env-file .env.geo-manual-01 --dry-run
python -B scripts/geodata.py import --project hotelgenie-geo-manual-01 --env-file .env.geo-manual-01
python -B scripts/geodata.py import --project hotelgenie-geo-manual-01 --env-file .env.geo-manual-01
python -B scripts/geo_preview.py --gateway-port 18177 --port 18178
```

Mở `http://127.0.0.1:18178` khi dùng ví dụ tạo mới. Chọn marker khách sạn, đổi nhóm và bán kính, rồi chọn POI để xem subtype, nguồn và tọa độ. Có thể chạy `python -B scripts/verify_geo.py --base http://127.0.0.1:18178` ở terminal thứ hai.

Importer chỉ nhận project có tiền tố `hotelgenie-geo-`. Dữ liệu ghi bằng một transaction, dry-run thực thi đến hết rồi rollback, lần nhập thật dùng `ON CONFLICT (id) DO NOTHING`. Với snapshot đã cập nhật, các ID cũ vẫn giữ dữ liệu đã nhập. Import chỉ ghi hai bảng catalog. Demo dùng volume theo project và đặt `DEMO_SEED=0` khi khởi tạo. Seed test hiện có giữ nguyên.

## Tương thích Nearby

OpenAPI public định nghĩa enum `google | osm | seed` và cấm trường ngoài schema trong Nearby response. Snapshot trả `source=osm, is_fallback=false`, có header `X-HotelGenie-Places-Origin: osm_snapshot` kể cả kết quả rỗng và ID POI bắt đầu bằng `osm-snapshot-`. OSM live trả `source=osm` với header `osm_live`. Seed giữ `source=seed, is_fallback=true` và không có header OSM. Snapshot dùng lại lọc Haversine từ adapter đọc file, qua Nearby Service hiện có. Khi file lỗi, nhánh fallback seed vẫn hoạt động. Adapter Overpass và fake giữ nguyên.

## Evidence thực thi

- Dry-run `inserted/would insert 27 rows, existing 0`. Lần một `inserted 27`. Lần hai `inserted 0, existing 27`. Truy vấn PostgreSQL sau hai lần trả `9|18|0` cho hotel, room và booking.
- `python -B scripts/verify_geo.py` qua proxy kiểm tra 9 ID và tọa độ khách sạn khớp snapshot. Chạy lại qua Gateway cổng 18174 với kiểm tra khoảng cách Haversine độc lập và khớp tọa độ từng POI. Tổng lượt trả POI dưới đây cộng trên 9 khách sạn, có thể chứa cùng POI quanh nhiều khách sạn và chịu giới hạn 20 mỗi request.

| Nhóm | 100 m | 1.000 m | 5.000 m |
|---|---:|---:|---:|
| food | 50 | 180 | 180 |
| transport | 1 | 9 | 53 |
| entertainment | 1 | 33 | 180 |

- `python -B -m pytest --basetemp=$testTmp -p no:cacheprovider -q tests/test_ai_nearby.py tests/test_ai_search.py` với dependencies cục bộ và thư mục tạm mới. **123 passed in 8.11s**.
- Edge headless chạy với profile mới có đường dẫn tuyệt đối dưới `$env:TEMP`. DOM có **9 marker khách sạn và 12 tile OSM tải thành công**. Bản HTML DOM nằm tại `.venv/geo-dom-temp.html`. Ca tương tác qua Edge DevTools chọn Faifo Hotel, đổi sang food và 5.000 m. Status trả `Faifo Hotel · 20 địa điểm · OpenStreetMap snapshot`, lớp SVG có **21 hình** gồm vòng bán kính và 20 marker POI.
- SHA-256 của dataset chuẩn hóa là `57edf6236211fa97dfd85e488a6d7947adf3abed833c89456a8b88c5147ec7e0`.

## Danh sách file GeoData

| File | Vai trò |
|---|---|
| `HOTELGENIE-GEODATA.md` | Báo cáo, hướng dẫn, evidence |
| `compose.geo.yaml` | Mount dữ liệu chỉ đọc và chọn provider snapshot |
| `docs/data-design/danang_snapshot.json` | Hotel, room mô phỏng, POI và metadata nguồn |
| `scripts/geodata.py` | Chuẩn hóa và import catalog |
| `scripts/geo_preview.html` | Trang Leaflet |
| `scripts/geo_preview.py` | Local server và proxy |
| `scripts/verify_geo.py` | Kiểm tra API theo snapshot |
| `services/ai-service/app/adapters/places_snapshot.py` | Provider snapshot local |
| `services/ai-service/app/api/routes.py` | Chọn provider và thêm header nguồn Nearby |

Runtime sinh `.env.geo-dn-7f43` (ignored, chứa cấu hình riêng), bản xuất trung gian, dependencies và evidence dưới `.venv/`, profile trình duyệt dưới `$env:TEMP`, cùng volume Compose demo. Các file thuộc Booking Fix trước đó là `services/booking-service/app/api/routes.py`, `tests/test_core_api.py` và `BOOKING-001-FIX.md`.
