# Demo Booking–Review

Chạy từ thư mục gốc worktree bằng PowerShell. Project `hotelgenie-phase2-mod-booking-review` có volume, mạng và cổng Gateway riêng (`18285`). File env chỉ chứa thông tin dành cho demo cục bộ. Nếu hai subnet trong file Compose dành cho demo đã được dùng trên máy khác, chọn hai subnet trống cho project này.

```powershell
$demo = @('--env-file', 'tests/booking-review-demo.env', '-p', 'hotelgenie-phase2-mod-booking-review', '-f', 'compose.yaml', '-f', 'tests/compose.booking-review-demo.yaml', '--profile', 'moderation')
docker compose @demo up --build --wait
python scripts/seed_booking_review_demo.py
$env:HOTELGENIE_GATEWAY = 'http://127.0.0.1:18285'
Set-Location frontend
npm.cmd ci
npm.cmd run dev -- --port 15285
```

Mở `http://127.0.0.1:15285` và đăng nhập bằng `booking-review-demo@example.com` / `HotelGenieDemo2026!`. Trang **Đặt phòng của tôi** có bốn nhóm. Lượt đã trả phòng có check-out đúng ngày chạy fixture theo giờ Việt Nam và có nút **Viết đánh giá**. Ba lượt còn lại lần lượt là sắp tới, đang lưu trú và đã hủy. Sau khi gửi, xem trạng thái trong **Lịch sử đánh giá**. Fixture dùng ID cố định để chạy lại an toàn trên cùng volume. Để diễn lại từ lúc chưa gửi hoặc tạo lại ngày lưu trú theo ngày diễn, bắt đầu với volume mới của đúng project demo.

## Thay đổi API

- **Breaking** — `POST /api/v1/reviews` yêu cầu thêm `booking_id` lấy từ `GET /api/v1/bookings`. Giữ `hotel_id`, `rating` và `content`. Gửi thiếu `booking_id` trả `400`. Booking không đủ điều kiện hoặc đã được dùng để đánh giá trả `409` với mã tương ứng `BOOKING_NOT_ELIGIBLE` hoặc `BOOKING_ALREADY_REVIEWED`.
- `GET /api/v1/reviews/me` yêu cầu Bearer token, hỗ trợ `page` và `per_page`, và trả đánh giá của tài khoản đăng nhập ở mọi trạng thái kiểm duyệt. Review cũ có `booking_id: null` vì dữ liệu trước migration không lưu quan hệ đó.
- Luồng công khai `GET /api/v1/hotels/{hotel_id}/reviews` chỉ trả đánh giá đã duyệt. Booking kiểm tra quyền sở hữu, ngày và khách sạn qua API nội bộ. Review và outbox được ghi cùng transaction. Cấu hình Review service cần `INTERNAL_JWT_SECRET` dùng chung với Booking theo cấu hình Compose.

Ví dụ gửi từ lượt lịch sử của tài khoản demo, trước khi lượt này có đánh giá:

```powershell
$base = 'http://127.0.0.1:18285/api/v1'
$login = Invoke-RestMethod "$base/auth/token" -Method Post -ContentType 'application/json' -Body (@{
    email = 'booking-review-demo@example.com'
    password = 'HotelGenieDemo2026!'
} | ConvertTo-Json)
$headers = @{ Authorization = "Bearer $($login.access_token)" }
Invoke-RestMethod "$base/reviews" -Method Post -Headers $headers -ContentType 'application/json' -Body (@{
    booking_id = '51000000-0000-4000-8000-000000000001'
    hotel_id = '10000000-0000-4000-8000-000000000001'
    rating = 5
    content = 'Excellent stay'
} | ConvertTo-Json)
Invoke-RestMethod "$base/reviews/me" -Headers $headers
```

## Chạy kiểm thử trên project demo

Các bài kiểm thử API ghi dữ liệu QA vào PostgreSQL của project riêng. Tạm dừng relay khi chạy các test tự áp dụng kết quả kiểm duyệt, rồi bật lại để kiểm tra luồng Redis Streams.

```powershell
python -m pip install -r tests/review-requirements.txt
$env:HOTELGENIE_TEST_PROJECT = 'hotelgenie-phase2-mod-booking-review'
$env:HOTELGENIE_TEST_ENV = 'tests/booking-review-demo.env'
$env:HOTELGENIE_TEST_GATEWAY = 'http://127.0.0.1:18285'
$env:COMPOSE_FILE = 'compose.yaml;tests/compose.booking-review-demo.yaml'
python -m pytest -p no:cacheprovider -q tests/test_review_service.py tests/test_ai_moderation.py
python docs/contracts/validate_contracts.py
python tests/smoke.py --project $env:HOTELGENIE_TEST_PROJECT --env-file $env:HOTELGENIE_TEST_ENV --gateway $env:HOTELGENIE_TEST_GATEWAY
docker compose @demo stop review-relay
try {
    python -m pytest -p no:cacheprovider -q tests/test_core_api.py tests/test_review_api.py
} finally {
    docker compose @demo start review-relay
}
python -m pytest -p no:cacheprovider -q tests/test_review_moderation_integration.py
Push-Location frontend
npm.cmd test
npm.cmd run build
Pop-Location
```
