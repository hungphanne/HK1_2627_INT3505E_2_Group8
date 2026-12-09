# HotelGenie WP1 · Phase 6A · Newman Core API

**Trạng thái hiện tại · READY cho Phase 6B.** Xem kết quả Phase 6A.1 ở cuối báo cáo.

**Kết quả lịch sử Phase 6A · NOT READY cho Phase 6B.** Collection và runner đã hoàn tất. Hai lượt trên Gateway thật đều tái hiện một sai lệch contract của phân trang Booking. Gate Newman trả exit code 1 vì ca này. Core API Pytest hiện có vẫn PASS 9/9.

## Kiểm tra đầu vào và file tạo

Nhánh `feat/week14-api-testing`, HEAD `4330576`. Working tree đầu vào có ba tài liệu W14 chưa được Git theo dõi. Đã đối chiếu OpenAPI public với routes Auth, Hotel, Booking và suite [Core Pytest](../../../tests/test_core_api.py). Môi trường xác minh dùng Docker Engine 29.8.2 Linux, Node.js 24.21.0, npm 11.19.0 và Newman pin 6.2.3. Compose project Newman và Core regression dùng database riêng, gateway riêng, relay/consumer tắt.

| File tạo | Vai trò |
| --- | --- |
| `tests/postman/hotelgenie-core.postman_collection.json` | Collection v2.1 với 52 requests trong 7 thư mục. |
| `tests/postman/hotelgenie.postman_environment.json` | Environment mẫu chỉ có Gateway loopback. |
| `tests/postman/generate-collection.cjs` | Định nghĩa cases, trích response schemas từ OpenAPI public và sinh collection tất định. |
| `tests/postman/run-newman.cjs` | CLI reporter, JSON metadata, timeout hữu hạn và exit code theo kết quả Newman. |
| `tests/postman/package.json`, `tests/postman/package-lock.json` | Scripts và dependency pin để chạy lại bằng `npm ci`. |
| `tests/postman/.gitignore`, `tests/postman/README.md` | Bỏ qua dependency/report sinh ra và hướng dẫn demo, chạy test. |
| `docs/week14/wp1/06a-newman-core.md` | Báo cáo và blocker. |

## Operations và test cases

| Thư mục | Requests | Phạm vi |
| --- | ---: | --- |
| Authentication | 10 | `POST /auth/register` thành công và chuẩn hóa email, thiếu trường, email trùng, tài khoản thứ hai. `POST /auth/token` login hai tài khoản và sai credentials. `GET /users/me` đúng hồ sơ, thiếu JWT và JWT sai. |
| Hotels | 6 | `GET /hotels` lấy catalog, lọc city không phân biệt hoa thường và guests, trang 1 và 2 có kết quả khác nhau với cùng tổng. `GET /hotels/{hotel_id}` đối chiếu catalog và 404. |
| Rooms | 5 | `GET /hotels/{hotel_id}/rooms` lọc availability theo ngày và guests, lọc tối đa giá mỗi đêm, 404 cho hotel không tồn tại. `GET /rooms/{room_id}` đối chiếu phòng đã chọn và 404. |
| Bookings | 3 | `POST /bookings` kiểm tra owner, phòng, ngày, guests, giá snapshot, trạng thái và Location. `GET /bookings` đối chiếu phân trang và dữ liệu owner. `GET /bookings/{booking_id}` đối chiếu snapshot. |
| Security | 6 | Thiếu JWT khi tạo và list booking, token thứ hai trả đúng hồ sơ, đọc và hủy booking của người khác trả 404, list người thứ hai không lộ booking của owner. |
| Validation | 13 | Sort khách sạn không hợp lệ, hotel page size 101, guests bằng 0 khi list room, khoảng giá đảo, booking thiếu payload fields hoặc Idempotency-Key, khoảng ngày rỗng, check-in quá khứ, room hoặc booking không tồn tại, booking page 0, booking page size 100 và 101. |
| Business Rules | 9 | Replay tạo booking giữ nguyên body/Location và marker, reuse key với body khác, overlap với key mới, phòng đã đặt biến mất khỏi availability, `PATCH /bookings/{booking_id}` hủy, PATCH lặp lại, phòng xuất hiện lại, POST replay sau hủy và list xác nhận chỉ có một booking đã hủy. |

Các route trong bảng dùng tiền tố `/api/v1`. Phạm vi gồm **11/11 operation Core**. Mỗi request đối chiếu status, media type và schema response lấy từ OpenAPI, gồm required fields. Các lỗi Problem JSON đối chiếu status, mã lỗi và request ID. Ca 401 kiểm tra Bearer challenge. Các bước happy và edge kiểm tra dữ liệu liên request và business invariants. Runtime chỉ dùng để báo cáo.

## Lệnh kiểm thử

Chạy từ gốc repo. Project `hotelgenie-phase2-newman-52ce` dùng Gateway loopback `:18374`. Docker local đã hết dải subnet mặc định, nên lượt thực tế dùng override IPAM cục bộ `.venv/wp1p3-test-ipam.yaml` với backend `10.253.142.0/28` và edge `10.253.142.16/28`. Runner có deadline tổng 120 giây, request 8 giây và script 5 giây.

```powershell
npm.cmd --prefix tests/postman ci
npm.cmd --prefix tests/postman run check
python -B scripts/init_local_env.py --output .env.phase2-newman-52ce --gateway-port 18374
docker compose --env-file .env.phase2-newman-52ce -p hotelgenie-phase2-newman-52ce up --build -d --wait --wait-timeout 150
npm.cmd --prefix tests/postman test -- --base-url http://127.0.0.1:18374 --report .reports/52ce-run-1.json
npm.cmd --prefix tests/postman test -- --base-url http://127.0.0.1:18374 --report .reports/52ce-run-2.json
```

Core regression dùng project `hotelgenie-phase2-newman-regression-52ce`, env file `.env.phase2-newman-regression-52ce`, Gateway `http://127.0.0.1:18375` và subnet khác. Đặt lần lượt `HOTELGENIE_TEST_PROJECT`, `HOTELGENIE_TEST_ENV`, `HOTELGENIE_TEST_GATEWAY` theo các giá trị đó. Lượt thực tế dùng Python dependencies sẵn trong `.venv/phase2-packages`.

```powershell
python -B -m pytest -q -p no:cacheprovider tests/test_core_api.py
python -B docs/contracts/validate_contracts.py
git diff --check
```

## Kết quả thực tế

| Kiểm tra | Requests | Assertions | Kết quả | Runtime |
| --- | ---: | ---: | --- | ---: |
| Newman lượt 1 | 52 | 213 | **FAIL**, 210 PASS, 3 FAIL, 0 SKIP, exit 1 | 5,890 s |
| Newman lượt 2 | 52 | 213 | **FAIL**, 210 PASS, 3 FAIL, 0 SKIP, exit 1 | 5,980 s |
| Core API Pytest | — | — | **PASS 9/9**, 0 FAIL, 0 SKIP | 51,55 s |
| OpenAPI/event contract validator | — | — | **PASS**, exit 0 | — |
| Collection generator check, `git diff --check` | — | — | **PASS** | — |

Mỗi lượt Newman có 51 request đạt toàn bộ assertions, một request sai contract và 0 lỗi transport. Hai lượt cuối chạy nối tiếp trên cùng database sau lượt chẩn đoán. Tổng tài khoản tăng từ 2 lên 6 và booking từ 1 lên 3. Cả 3 booking đều `cancelled`, 0 `confirmed`. Sau lỗi ở thư mục Validation, runner vẫn hoàn thành Business Rules và hủy booking ở mỗi lượt.

Evidence JSON lưu ở `tests/postman/.reports/52ce-run-1.json` và `tests/postman/.reports/52ce-run-2.json`. CLI và JSON metadata đủ cho demo và đọc tự động. Report chỉ lưu kết quả và metadata, giữ token, body và credentials trong runtime. Hai Compose project thử nghiệm đã dừng và giữ lại database cùng volume.

## Contract mismatch và blocker

`GET /api/v1/bookings?per_page=101` có owner JWT hợp lệ. OpenAPI giới hạn `per_page` từ 1 đến 100 và khai báo 400 Problem JSON cho phân trang sai. Hai lượt thực tế trả `200 application/json` và `pagination.per_page=101`. Ba assertion fail lần lượt là HTTP 400, Content-Type `application/problem+json` và schema `Problem`. Ca biên `per_page=100` vẫn PASS. Booking routes gọi `pagination(...)` với mặc định `maximum=None`. Không sửa backend hoặc OpenAPI trong Phase 6A. [Public OpenAPI](../../contracts/openapi-public.yaml) · [Booking route](../../../services/booking-service/app/api/routes.py#L135) · [Validation helper](../../../services/shared/validation.py#L75)

Gate Phase 6B cần xử lý sai lệch phân trang theo quyết định contract rồi chạy lại hai lượt. Review, AI Search và Nearby ngoài scope và chưa được đưa vào collection. Hướng dẫn import và demo ở [README Postman](../../../tests/postman/README.md).

## Phase 6A.1 · Sửa phân trang Booking (2026-12-08)

**READY cho Phase 6B.** Lead chốt `per_page` từ 1 đến 100 theo OpenAPI. `list_bookings()` gọi `pagination()` với `maximum=None` mặc định, nên `query_int()` chỉ áp dụng cận dưới. Handler nay truyền `maximum=100`. Giá trị ngoài khoảng đi qua `InputError` và trình xử lý Problem JSON đã có. Giá trị mặc định vẫn là `page=1`, `per_page=20`; danh sách lấy theo chủ sở hữu và sắp xếp mới nhất trước, dùng id để phân thứ tự khi trùng thời điểm.

| Bằng chứng HTTP cho `GET /api/v1/bookings?per_page=101` | Trước | Sau |
| --- | --- | --- |
| Status và Content-Type | `200 application/json` | `400 application/problem+json` |
| Nội dung được kiểm tra | `pagination.per_page=101` | Schema `Problem`, `status=400`, `code=INVALID_REQUEST` |

Tệp thay đổi gồm `services/booking-service/app/api/routes.py`, `tests/test_core_api.py`, báo cáo này, `docs/week14/WP1-PROGRESS.md` và `docs/week13/decision-log.md`. Bảy ca mới gồm mặc định, 1, 100, 101, 0, -1 và 1.5. OpenAPI và các assertion Newman gốc được giữ.

| Kiểm tra | Kết quả |
| --- | --- |
| Newman lượt 1 | 52 request, 214 PASS, 0 FAIL, 0 SKIP, exit 0 |
| Newman lượt 2 | 52 request, 214 PASS, 0 FAIL, 0 SKIP, exit 0 |
| Core API Pytest | 16 PASS, gồm 9 ca cũ và 7 ca mới, exit 0 |
| Contract validator | PASS, exit 0 |
| Collection generator check | PASS, exit 0 |
| `git diff --check` | PASS, exit 0 |

Assertion thứ 214 đã có sẵn và chạy khi status cùng Content-Type khớp. Nó kiểm tra code, status và request ID của Problem. Hai lượt Newman chạy liên tiếp trên Gateway `http://127.0.0.1:18376` của project `hotelgenie-phase2-6a1-20261208`, với env file `.env.phase2-6a1-20261208` và IPAM test backend `10.253.211.0/28`, edge `10.253.211.16/28`. Metadata sau sửa nằm tại `tests/postman/.reports/6a1-20261208-run-1.json` và `tests/postman/.reports/6a1-20261208-run-2.json`. Lượt Core đầu đạt 15/16 vì tiến trình con khôi phục Booking service không nhận override IPAM. Một lần thử khởi động lại project Newman gặp `OperationalError` ở migration trước khi chạy Pytest. Lượt Core cuối dùng project riêng `hotelgenie-phase2-6a1-core-20261208`, Gateway `http://127.0.0.1:18377`, backend `10.253.212.0/28` và edge `10.253.212.16/28`. Biến `COMPOSE_FILE=compose.yaml;.venv/wp1p3-test-ipam.yaml` đưa cấu hình IPAM vào cả lệnh Compose con. Compose project được dừng sau kiểm thử, các volume được giữ.

Không còn blocker phân trang cho Phase 6B. Các API Review, AI Search và Nearby chưa được đánh giá ở Phase 6A.1.
