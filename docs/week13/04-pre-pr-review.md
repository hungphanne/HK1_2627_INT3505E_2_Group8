# HotelGenie · Rà soát cuối trước Pull Request

**Head:** `feat/week13-core-api` · **Base:** `project` (`42693b3`) · **Trạng thái:** READY

## Phát hiện

| Mức | Phát hiện | Xử lý |
| --- | --- | --- |
| Cao · đã sửa | Cấu hình Pytest có thể chọn DB của project thử và gửi HTTP đến Gateway của project khác. | Fixture đối chiếu URL với port loopback do chính project publish trước mọi request. |
| Trung bình · đã sửa | Snapshot trả HTTP 200 với JSON `null` bị diễn giải thành 404. | Chỉ chuyển 404 cho Problem JSON xác nhận từ Hotel. Body 200 sai schema trả 503. Ca hồi quy chạy trong Booking container. |
| Trung bình · đã sửa | Lượt Pytest pre-PR đầu đạt 8/9, ca dependency thất bại sau khi khởi động lại Booking. Ca thử tiếp theo có thể gặp cache DNS của Gateway. | Khởi động lại Gateway giữa hai lần ngắt dependency trong project thử để ca test đo lỗi từ service nhận đúng request. |
| Trung bình · đã sửa | Pytest trên Windows gặp handle stdin không hợp lệ khi bật capture và gọi Docker mà không cần stdin. | Dùng `DEVNULL` cho lệnh không có input; vẫn gửi input cho probe và psql. |
| Thấp · đã sửa | Tệp `demo` ở root là scratch Prism với token ví dụ, phòng không thuộc seed và khoảng ngày rỗng. | Bỏ scratch khỏi diff cuối với `project`. Giữ tài liệu mock tuần 12 và demo chạy thật trong bàn giao. |
| Thấp · còn mở | Python và image dịch vụ dùng version range/tag; catalog lọc availability theo batch nhưng gom ứng viên trước. | Build local đạt; khóa phiên bản theo nhu cầu triển khai và đo catalog lớn ở Phase 4. |
| Thấp · còn mở | Khóa HS256 chia sẻ giữa các verifier local; cutoff hủy và TTL tạm thời. | Giữ mặc định đã ghi nhận. Chốt policy ký, xoay khóa, timeout/hiệu năng và quản trị token trước triển khai ngoài local. |

Rà soát Auth chuẩn hóa email và scrypt, JWT user và JWT máy tách secret/issuer, và quyền Booking theo subject. Xác minh handler snapshot/availability không gọi vòng hoặc truy cập schema khác. Kiểm tra advisory lock, exclusion constraint, khóa row khi hủy, replay body 201 bất biến và vị trí ghi outbox trong transaction. Runner kiểm tra version/checksum và seed lặp. Compose dùng đường dẫn tương đối; gateway port có thể cấu hình và chỉ bind loopback. Internal host mặc định dùng DNS Compose, port phù hợp WSGI. Đối chiếu primary dependencies từ requirements và Dockerfile. Không có diff với coursework `tasks-api/` hoặc SQL 001/002. Phạm vi OpenAPI giữ các operation, thêm khai báo 400 cho phân trang Booking sai.

## Kết quả thực chạy

Rerun ngày 01/12/2026 trên project riêng `hotelgenie-phase2-prepr`, Gateway `127.0.0.1:18085` và volume mới. Không xóa volume phát triển.

| Trạng thái | Kiểm tra |
| --- | --- |
| PASS | OpenAPI semantic 15 public, 2 internal; 4 schema event, 4 ví dụ event và 2 fixture Booking. [Contracts](evidence/pre-pr/contracts.txt) |
| PASS | `docker compose config --quiet`, build 6 image, 5 Flask service/Gateway/PostgreSQL/Redis healthy. [Compose](evidence/pre-pr/compose.txt) |
| PASS | Áp dụng 001/003 trên DB mới, chạy lại migration qua ledger, seed 2 hotel/8 room. Backfill từ dữ liệu theo schema cũ đã được chứng minh ở Phase 2. [Rerun](evidence/pre-pr/migration.txt) · [Backfill Phase 2](evidence/phase2/migrations.txt) |
| PASS | Smoke local kiểm tra quyền DB theo schema, guard JWT, internal ingress 404, SQLSTATE 23P01 và Redis XADD/XLEN trên key test. [Smoke](evidence/pre-pr/smoke.txt) |
| PASS | 9/9 Pytest trong 41,66 giây. E2E thật qua Nginx, 404 khác owner, trùng lịch 201/409, cùng key 201/201 với một bản ghi, replay sau hủy và rollback outbox đều đạt. Snapshot 200 malformed trả 503. [Pytest và HTTP](evidence/pre-pr/pytest.txt) |
| PASS | Actionlint 1.7.7 cho workflow CI. [CI lint](evidence/pre-pr/ci-lint.txt) |
| PASS | Cấu hình Gateway sai project bị chặn trước HTTP. [Isolation guard](evidence/pre-pr/test-isolation.txt) |
| PASS | Rà tên file tracked/staged/untracked, ignore và quét mẫu JWT, credential, DB dump, cache và log trên các tệp ứng viên, kể cả evidence UTF-16 cũ. Không phát hiện mẫu bí mật hay artifact local trong danh sách vào PR. |
| NOT RUN | GitHub Actions remote, Newman, chuyển event nghiệp vụ qua Redis. |

Có thể tái tạo bằng [lệnh bàn giao](03-team-handover.md), thay project thành `hotelgenie-phase2-prepr` và env thành `.env.prepr-review`. Vẫn thiếu PDF rubric. Giữ Phase 3 Redis relay, React, QA/Newman, hồ sơ tuần 13 và Review/AI/Places trong backlog. Docker tag/range và cache DNS ngắn hạn khi thay backend là giới hạn local cần biết.

## Tệp đưa vào PR

- Hạ tầng `.dockerignore`, `.env.example`, `.gitignore`, `.github/workflows/ci.yml`, `compose.yaml`, `gateway/`, `infra/db/`, `scripts/`.
- `services/` và `tests/` gồm mã, Dockerfile, manifests, smoke/Pytest. SQL version 003 và hợp đồng/examples/validators đã chỉnh.
- README, tài liệu API/development, tài liệu tuần 13 và log kiểm chứng đã lọc. Stage deletion của `demo` để loại nó khỏi diff cuối.
- Loại `.env`/mọi `.env.*` trừ `.env.example`, JWT/credential thật, dump, `.venv/`, `.pytest_cache/`, `__pycache__/`, logs tạm, file build và raw HTTP/token/config dumps. Tại lúc rà soát ban đầu index trống.

## Git đề xuất cho người mở PR

Chạy từ feature branch hiện tại. Xem lại danh sách staged trước commit, đặc biệt các thư mục evidence.

```powershell
git branch --show-current
git status --short
git diff project --check
git add -- .dockerignore .env.example .gitignore .github/workflows/ci.yml README.md compose.yaml gateway infra/db scripts services tests
git add -- docs/04-api-events.md docs/08-development-testing.md docs/contracts docs/data-design/003_booking_creation_response.sql docs/week13
git add -u -- demo
git diff --cached --check
git diff --cached --name-status
git diff --cached
git commit -m "feat: complete HotelGenie Week 13 core API"
git push -u origin feat/week13-core-api
gh pr create --base project --head feat/week13-core-api --title "HotelGenie: triển khai core API tuần 13" --body-file docs/week13/05-pr-description.md
```

Kiểm tra CI thật sau khi mở PR. [Nội dung PR](05-pr-description.md)
