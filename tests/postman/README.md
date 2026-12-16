# HotelGenie Core API · Postman và Newman

Collection v2.1 có 57 request trong 8 thư mục, phủ 11 operation Core và 3 operation Review qua Gateway. Thư mục Reviews kiểm tra JWT, lịch sử riêng, danh sách công khai, booking_id bắt buộc và booking đã hủy. Ca HTTP 201 dùng fixture checkout của suite Pytest. Collection chạy theo thứ tự thư mục để lấy token, khách sạn, phòng và booking từ response thực tế. Mỗi lượt tạo hai tài khoản ngẫu nhiên, chọn hai đêm trong tương lai theo giờ Việt Nam và hủy booking đã tạo ở cuối luồng. Tài khoản thử và booking đã hủy được giữ trong database cô lập.

## Chuẩn bị và chạy

Chạy từ gốc repo với Node.js 20 trở lên, npm và Docker Compose. Dùng tên project, env file và cổng loopback riêng cho database thử nghiệm. Hai worker Booking giữ tắt trong bài Core API.

```powershell
npm --prefix tests/postman ci
npm --prefix tests/postman run check

$runId = [guid]::NewGuid().ToString('N').Substring(0, 10)
$project = "hotelgenie-phase2-newman-$runId"
$port = 18374 # Chọn cổng loopback đang trống.
$testEnv = Join-Path $env:TEMP "$project.env"
$compose = @('--env-file', $testEnv, '-p', $project)
python -B scripts/init_local_env.py --output $testEnv --gateway-port $port
if ($LASTEXITCODE) { throw 'Không tạo được ENV kiểm thử' }
try {
    docker compose @compose up --build -d --wait --wait-timeout 150
    if ($LASTEXITCODE) { throw 'Không khởi động được stack kiểm thử' }
    npm --prefix tests/postman test -- --base-url "http://127.0.0.1:$port" --report ".reports/$runId-run-1.json"
    $firstExit = $LASTEXITCODE
    npm --prefix tests/postman test -- --base-url "http://127.0.0.1:$port" --report ".reports/$runId-run-2.json"
    if ($LASTEXITCODE -or $firstExit) { throw 'Newman thất bại. Xem cả hai báo cáo.' }
} finally {
    docker compose @compose down
    if ($LASTEXITCODE) { Write-Warning 'Compose cleanup chưa hoàn tất. Giữ ENV để thử lại.' }
    else { Remove-Item -LiteralPath $testEnv }
}
```

Trên PowerShell chặn script `npm.ps1`, dùng `npm.cmd`. Nếu dùng Bash có `set -e`, chạy hai lượt bằng hai lệnh riêng để mã lỗi lượt đầu không ngắt lượt thứ hai. Runner có timeout tổng 120 giây, timeout request 8 giây và timeout script 5 giây.

CLI hiển thị tiến độ Newman. Báo cáo JSON dưới `tests/postman/.reports/` ghi số request, assertion, thời gian, mã HTTP và tên kiểm tra thất bại. Báo cáo không xuất payload, token hoặc credentials. Runner trả mã khác 0 nếu thất bại, có assertion bị skip hoặc thiếu request. Các file báo cáo và `node_modules` được Git bỏ qua.

Ca `GET /api/v1/bookings?per_page=101` kiểm tra HTTP 400, Problem JSON và schema. Lưu JSON trước khi dọn stack. Xem hướng dẫn xác minh volume và cách chạy development. [Phase 6A.1](../../docs/week14/wp1/06a-newman-core.md) · [Vòng đời test](../../docs/week13/local-development.md)

## Demo trên Postman

Import `hotelgenie-core.postman_collection.json` và `hotelgenie.postman_environment.json`, chọn environment local và sửa `base_url` sang Gateway của stack thử. Chạy cả collection từ thư mục Authentication để tạo dữ liệu và khởi tạo biến. Mở tab kết quả Validation để xem ca giới hạn phân trang Booking, sau đó xem Business Rules để xác nhận conflict, replay và cancellation vẫn chạy đến cuối.

## Bảo trì

Mỗi request có một Post-response script tự chứa expectation và response schema cần dùng, ghép với assertion nghiệp vụ riêng của request. Không còn script chung cấp collection. Cách sinh này đã được chạy lại trên Postman Desktop và Newman; không bỏ kiểm tra schema hay giảm số assertion. Khi sửa generator, chạy thêm `node --test tests/postman/generate-collection.test.cjs`.

Lệnh chạy tuần tự trên Windows, báo cáo coverage và các giới hạn: [bàn giao TV2](../../docs/week15/functional-test-report.md).

Sửa các case trong `generate-collection.cjs`, rồi chạy `npm --prefix tests/postman run generate`. Generator đọc response schema trực tiếp từ OpenAPI public và resolve các tham chiếu Core và Review vào collection, để Newman và Postman chạy được độc lập sau khi import. `npm --prefix tests/postman run check` xác minh collection đã sinh khớp nguồn. [Postman Newman CLI](https://learning.postman.com/docs/reference/newman-cli/command-line-integration-with-newman/)
