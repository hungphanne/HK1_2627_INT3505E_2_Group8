## Mục đích

Đưa hạ tầng và core API HotelGenie tuần 13 vào `project` để nhóm có thể chạy luồng đặt phòng trên PostgreSQL và tiếp tục tích hợp các giai đoạn sau.

## Phạm vi

- Giữ năm Flask service độc lập với Nginx, PostgreSQL, Redis và Docker Compose.
- Triển khai **13 operation** gồm 11 public và 2 internal. Core hỗ trợ đăng ký, login, hồ sơ, tìm khách sạn/phòng, tạo/xem/liệt kê/hủy booking và xác minh availability.
- PostgreSQL chống đặt trùng, khóa idempotency theo owner + route + key, replay trả nguyên phản hồi tạo sau khi hủy. Booking và outbox được ghi cùng giao dịch.
- Migration 003 thêm body JSONB của phản hồi 201 và backfill bản ghi tương thích. Ledger ghi checksum; SQL 001 và seed 002 giữ nguyên.

## Bảo mật

Auth lưu hash scrypt; service xác minh chữ ký, expiry, issuer, audience và subject JWT. JWT máy dùng khóa riêng và caller đúng service. Gateway chặn internal routes. Booking scope theo owner, trả 404 cho người khác. PostgreSQL runtime chỉ có quyền trên schema sở hữu.

## Kiểm chứng local

- 9/9 Pytest đạt trong 41,66 giây trên Compose project riêng. E2E qua Nginx đi từ đăng ký đến kiểm tra phòng trống sau hủy.
- Compose config/build/health, migration và seed lặp 2 khách sạn/8 phòng, smoke bảo mật và phân quyền, OpenAPI/event validation và actionlint đều đạt.
- Đã kiểm tra overlap cạnh tranh, replay đồng thời, rollback outbox và availability sau hủy. [Bằng chứng pre-PR](docs/week13/evidence/pre-pr/) · [Báo cáo Phase 2](docs/week13/02-core-api-report.md)

## Cách review

1. Dùng Compose project và env riêng theo hướng dẫn bàn giao. Chạy validator, smoke, Pytest và migration lặp.
2. Đi qua demo A/B theo API thực. Kiểm tra `Location`, `Idempotent-Replayed`, lỗi 409 trùng lịch và 404 khác owner.
3. Kiểm tra migration 003, semantics outbox và quyết định tạm thời về TTL/cutoff. [Bàn giao](docs/week13/03-team-handover.md) · [Pre-PR review](docs/week13/04-pre-pr-review.md)

Redis publisher/consumer, React, Review/AI/Places và hồ sơ trình bày thuộc backlog. Newman và GitHub Actions remote chưa chạy. Rubric chính thức đang chờ PDF.
