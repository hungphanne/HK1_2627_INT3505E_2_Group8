# HotelGenie Frontend — Boutique Luxury × AI Travel

**Trạng thái:** source MVP đã triển khai, kiểm tra tĩnh và 5 unit test API client đạt. Chưa nghiệm thu build hoặc trình duyệt với backend thật.

Nguồn hợp đồng: `docs/contracts/openapi-public.yaml` trong archive HotelGenie tại commit `c59a772f83d09db0860bffbd36011621f7d70a07`. Gói chỉ thêm thư mục `frontend/`, không sửa Backend, Docker Compose hoặc dữ liệu.

## Khởi động

Yêu cầu Node.js 20+ và npm; gateway đang chạy. Trong PowerShell:

```powershell
cd frontend
$env:HOTELGENIE_GATEWAY = 'http://127.0.0.1:18367'
npm install
npm test
npm run build
npm run dev
```

Mở http://127.0.0.1:5173. Nếu dùng gateway khác, thay cổng trước khi chạy Vite. Có thể tạo `.env.local` từ `.env.example`. Không đưa Gemini API key vào frontend. Vite proxy `/api` và `/healthz` đến gateway; không cần sửa CORS. Port 18367 là stack Recommendation đã nghiệm thu; có thể dùng 18187 nếu stack tích hợp được cập nhật để có endpoint Recommendation. Không tự động dựng hoặc dừng Docker.

## Thiết kế

- Nền trắng kem, xanh ngọc đậm, accent vàng champagne; Playfair Display và Be Vietnam Pro (Google Fonts, có fallback).
- Minh họa vector tự tạo cho điểm đến, không dùng ảnh giả làm ảnh của khách sạn thật.
- Landing page, kết quả AI và bản đồ split view, trang chi tiết phòng, tài khoản và đơn đặt phòng. Responsive CSS; Lucide icons; không thêm Tailwind/shadcn để giảm dependency.
- Leaflet dùng tile OpenStreetMap, yêu cầu kết nối internet để tải nền bản đồ; marker và vòng bán kính lấy tọa độ từ API. Không biến khoảng cách đường chim bay thành thời gian đi bộ.

## Tích hợp hợp đồng

| Luồng | HTTP API |
|---|---|
| AI Recommendation | POST /api/v1/ai/recommendations |
| Tìm thường | GET /api/v1/hotels, GET /api/v1/hotels/{hotel_id}/rooms |
| Chi tiết | GET /api/v1/hotels/{hotel_id}, GET /api/v1/hotels/{hotel_id}/nearby-places |
| Tài khoản | POST /api/v1/auth/register, POST /api/v1/auth/token, GET /api/v1/users/me |
| Đặt/hủy | POST /api/v1/bookings, GET /api/v1/bookings, PATCH /api/v1/bookings/{booking_id} |
| Tên phòng trong lịch sử | GET /api/v1/rooms/{room_id} |
| Đánh giá | GET /api/v1/hotels/{hotel_id}/reviews, POST /api/v1/reviews (yêu cầu `booking_id`), GET /api/v1/reviews/me |

Không có mock response trong ứng dụng. JWT lưu trong bộ nhớ; refresh trang sẽ mất phiên. Booking gửi Idempotency-Key, giữ nguyên key khi thử lại cùng lựa chọn trong màn hình xác nhận. Sau lỗi mạng không rõ kết quả, kiểm tra My Bookings trước khi tạo yêu cầu đặt mới. Backend quyết định tồn phòng, quyền truy cập và tổng giá. Các test API client dùng fetch giả lập riêng trong test, không phải nghiệm thu end-to-end. Không có thanh toán, quản trị hay ảnh khách sạn thật vì không có hợp đồng/dữ liệu tương ứng.

## Smoke test cần thực hiện trên máy có backend

1. `Invoke-RestMethod http://127.0.0.1:18367/healthz` trước khi chạy Vite.
2. Trang chủ: dùng câu mẫu, kiểm tra AI trả điều kiện và xếp hạng, nhấn marker xem POI chứng cứ. Nếu dùng fake provider, dùng câu mẫu có ngày và số khách rõ ràng. Nếu không hiểu mẫu, dùng prompt đã nghiệm thu trong AI-RECOMMENDATION-ACCEPTANCE.md.
3. Thử câu thiếu dữ kiện; giao diện hiển thị trường cần bổ sung. Thử khi Gemini không khả dụng; chuyển sang tìm thường.
4. Chọn khách sạn, kiểm tra phòng, giá mô phỏng và Nearby; đổi bán kính/nhóm.
5. Đăng ký tài khoản demo mới, đăng nhập, đặt một phòng cho ngày tương lai; xem đơn và hủy. Kiểm tra tìm kiếm lại và xác minh trạng thái phòng.
6. Xem/gửi review nếu tài khoản được phép; moderation do backend xử lý.
7. Kiểm tra trình duyệt desktop và mobile; xem console lỗi và request Network.

## Giới hạn nghiệm thu

Sandbox không kết nối được npm registry (EAI_AGAIN), vì vậy chưa cài dependency, chưa tạo lockfile và chưa chạy Vite build. Đã kiểm tra cú pháp JSX/JS bằng TypeScript parser và chạy 5/5 test API client bằng Node.js 22.16.0. Không tuyên bố browser E2E PASS hoặc UI đã được review bằng trình duyệt. Cần `npm install`, `npm run build` và smoke test trước khi commit/release. Sau khi npm install thành công, commit `package-lock.json` cùng source.
