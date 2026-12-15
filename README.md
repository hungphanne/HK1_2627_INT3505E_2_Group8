# HK1_2627_INT3505E_2_Group8 – HotelGenie

Repo Nhóm 8, học phần INT3505E 2 – Kiến trúc hướng dịch vụ, HK1 2026–2027.

> Nhánh `project` chứa bài tập lớn HotelGenie. Nhánh `main` giữ bài tập `tasks-api` làm trước khi bắt đầu project.

HotelGenie là hệ thống đặt phòng khách sạn theo kiến trúc hướng dịch vụ (SOA), có 4 tính năng AI (17 public operations, 3 internal operations). AI chỉ hỗ trợ: phòng, giá, tình trạng trống và địa điểm luôn lấy từ dữ liệu thật của các service và Geo Snapshot.

| Tính năng AI | Endpoint |
| --- | --- |
| Tìm phòng bằng câu tiếng Việt | `POST /api/v1/ai/searches` |
| Xếp hạng khách sạn theo sở thích địa lý | `POST /api/v1/ai/recommendations` |
| Phân tích cảm xúc và kiểm duyệt review (yêu cầu `booking_id`, kèm `GET /api/v1/reviews/me`) | `POST /api/v1/reviews` → event `review.submitted` → AI → `review.moderated` |
| Gợi ý đi lại, ăn uống, giải trí gần khách sạn | `GET /api/v1/hotels/{hotel_id}/nearby-places` |

## Thành viên và vai trò

Vai trò TV1–TV5 theo `docs/07-implementation-plan.md`.

| STT | Mã sinh viên | Họ và tên | Vai trò | Phụ trách chính |
| --- | --- | --- | --- | --- |
| 1 | 21021503 | Nguyễn Phan Hùng | TV1 | Repo, Docker Compose, Gateway, CI, React, tích hợp |
| 2 | 24021485 | Lã Việt Hoàng | TV3 | Hotel Service, OpenAPI/event contracts, dữ liệu |
| 3 | 24021380 | Nguyễn Minh Ánh | TV5 | AI Service: tìm phòng, kiểm duyệt review |
| 4 | 24021599 | Bạch Mai Phương | TV2 | Auth Service, Review Service |
| 5 | 21020628 | Doãn Minh Hoàng | TV4 | Booking Service, dữ liệu địa điểm gần khách sạn |

## Kiến trúc

```mermaid
flowchart LR
    FE[React frontend] --> GW[API Gateway]
    GW --> AUTH[Auth Service]
    GW --> HOTEL[Hotel Service]
    GW --> BOOK[Booking Service]
    GW --> REV[Review Service]
    GW --> AI[AI Service]
    BOOK -->|REST: room snapshot| HOTEL
    HOTEL -->|REST: availability| BOOK
    AI -->|REST: tìm phòng, toạ độ| HOTEL
    BOOK -->|booking.created / cancelled| RS[(Redis Streams)]
    REV -->|review.submitted| RS
    RS --> AI
    AI -->|review.moderated| RS
    RS --> REV
    AI --> GEM[Gemini API]
    AI --> PL[Places provider / seed]
```

- 5 service Flask, mỗi service sở hữu một schema PostgreSQL riêng; không có khoá ngoại xuyên service.
- REST cho truy vấn và lệnh cần kết quả ngay; Redis Streams cho sự kiện, có outbox và consumer idempotent.
- Chống đặt trùng phòng bằng exclusion constraint PostgreSQL trong transaction; `POST /bookings` có `Idempotency-Key`.

Chi tiết: `docs/03-SAD.md`.

## Công nghệ

| Thành phần | Lựa chọn |
| --- | --- |
| Backend | Python, Flask, SQLAlchemy |
| Database / messaging | PostgreSQL, Redis Streams |
| AI | Gemini API qua Provider Interface (có fake adapter để test) |
| Places | Places Provider Interface: `osm_snapshot` (`compose.geo.yaml`), OSM Overpass live + Seed fallback bắt buộc (`docs/data-design/places_seed.json`) |
| Frontend | React 19 + Vite 6 + React Router 7 + Leaflet (`frontend/`) |
| Hợp đồng API | OpenAPI 3.0.3, JSON Schema 2020-12 cho event |
| Triển khai | Docker, Docker Compose |
| Kiểm thử | Pytest, Postman/Newman, Prism mock |

## Chạy nhanh từ checkout sạch

Yêu cầu: Python 3.12+, Docker Desktop (Linux containers) và Docker Compose v2+ (khi chạy full stack).

### 1. Kiểm tra hợp đồng & chạy test Nearby không cần Docker

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r tests/nearby-requirements.txt
.\.venv\Scripts\python.exe -B docs/contracts/validate_contracts.py
.\.venv\Scripts\python.exe -B -m pytest -q tests/test_ai_nearby.py
# Replay offline bắt buộc bằng seed + mô phỏng fallback timeout/quota (không cần mạng)
.\.venv\Scripts\python.exe -B scripts/demo_nearby_replay.py --mode seed
.\.venv\Scripts\python.exe -B scripts/demo_nearby_replay.py --mode fallback
```

### 2. Dựng toàn bộ hệ thống bằng Docker Compose

```powershell
python -B scripts/init_local_env.py
docker compose -p hotelgenie-dev config --quiet
docker compose -p hotelgenie-dev up --build -d --wait --wait-timeout 150
docker compose -p hotelgenie-dev ps -a
curl.exe -fsS http://127.0.0.1:8080/healthz
curl.exe -fsS "http://127.0.0.1:8080/api/v1/hotels"
curl.exe -fsS "http://127.0.0.1:8080/api/v1/hotels/10000000-0000-4000-8000-000000000002/nearby-places?category=food&radius_m=1500"
python -B tests/smoke.py --project hotelgenie-dev
```

### 3. Chạy Frontend MVP (`frontend/`)

Yêu cầu Node.js 20+ và Gateway đang chạy (mặc định `http://127.0.0.1:8080`, hoặc `18367` / `18285` tùy stack demo):

```powershell
cd frontend
$env:HOTELGENIE_GATEWAY = 'http://127.0.0.1:8080'
npm.cmd ci
npm.cmd test
npm.cmd run build
npm.cmd run dev
```

Mở `http://127.0.0.1:5173` (chi tiết và kịch bản Booking–Review xem [Frontend README](frontend/README.md) và [Demo Booking–Review](docs/booking-review-demo.md)).

- Mặc định `PLACES_PROVIDER=seed` đọc từ `docs/data-design/places_seed.json` (được đóng gói vào image `ai-service`), đảm bảo demo ổn định không phụ thuộc mạng ngoài.
- Hướng dẫn tích hợp API đầy đủ từ đăng ký, JWT đến tìm kiếm, đặt phòng, xem, hủy booking và đánh giá (`booking_id`, `/reviews/me`): xem [Developer Quickstart (Week 15)](docs/week15/developer-quickstart.md).
- Để chạy cấu hình demo **Đà Nẵng GeoData + Recommendation Engine** (offline, `PLACES_PROVIDER=osm_snapshot`), xem [Biên bản nghiệm thu Recommendation](AI-RECOMMENDATION-ACCEPTANCE.md) (`compose.yaml` + `compose.geo.yaml` + `compose.recommendation.yaml` + `scripts/geodata.py`).
- Để bật **OSM Overpass live** và kiểm chứng **fallback khi timeout/lỗi/quota**, xem hướng dẫn từng bước tại [Runbook demo Nearby Places](docs/week14/nearby-demo-runbook.md).
- Để chạy bộ integration test Core API trên stack thử nghiệm cô lập, xem [Runbook Windows/Docker Phase 2](docs/week13/local-development.md).
- **Preflight & Rollback khi phát hành:** Chạy `validate_contracts.py`, `npm --prefix tests/postman run check`, `tests/smoke.py` và bộ QA `scripts/run-week15-tests.ps1`. Khi sự cố cần quay lui, giữ nguyên volume (`pg_dump` trước khi thao tác, không `down -v`) và tham khảo quy trình tại [API Lifecycle & Service Operation Plan](docs/week15/api-lifecycle-plan.md).

## Tài liệu

| File | Nội dung |
| --- | --- |
| `docs/00-project-brief.md` | Tóm tắt dự án 1–2 trang |
| `docs/01-Project-Charter-Scope.md` | Phạm vi, mục tiêu, rủi ro |
| `docs/02-SRS.md` | Yêu cầu chức năng / phi chức năng, use case |
| `docs/03-SAD.md` | Kiến trúc, ranh giới service, ADR |
| `docs/04-api-events.md` | Quy ước REST, Redis Streams event |
| `docs/05-data-design.md` | ERD, data ownership, chống đặt trùng |
| `docs/06-AI-Service-Specification.md` | Thiết kế AI Service |
| `docs/07-implementation-plan.md` | Kế hoạch, phân công, DoR/DoD |
| `docs/08-development-testing.md` | Cách chạy Swagger UI, mock server, kịch bản demo |
| `docs/diagrams/` | ERD, resource model |
| `docs/contracts/` | `openapi-public.yaml`, `openapi-internal.yaml`, event schemas, Swagger UI, `examples/` |
| `docs/ai/` | Prompt, schema kết quả AI, bộ câu kiểm thử |
| `docs/data-design/` | SQL migration, seed dữ liệu demo, `places_seed.json` (canonical) |
| `docs/implementation/` | Backlog (`tasks.csv`), mẫu PR, checklist prototype |
| `docs/week13/` | Runbook local, báo cáo hạ tầng & core API, bàn giao Phase 2, nhật ký quyết định |
| `docs/week14/` | Decision/seed/contract-parity note và runbook demo Nearby Places (OSM live + Seed replay) |
| `docs/week15/` | Tài liệu Tuần 15: API Product, API Lifecycle & Operation Plan, Developer Quickstart, ví dụ kiểm chứng & slide bảo vệ |
| `frontend/README.md`, `docs/booking-review-demo.md` | Hướng dẫn Frontend MVP (React + Vite + Leaflet) và demo luồng đánh giá gắn `booking_id` |
| `W15-RELEASE-AUDIT.md`, `W15-INTEGRATION-ACCEPTANCE.md` | Kiểm toán phát hành Tuần 15 và biên bản nghiệm thu tích hợp (`integration/w15-product`) |
| `AI-RECOMMENDATION-ACCEPTANCE.md`, `HOTELGENIE-GEODATA.md` | Nghiệm thu Recommendation Engine và GeoData Đà Nẵng (`osm_snapshot`) |
| `AI-RESILIENCE.md`, `BOOKING-001-FIX.md` | Cơ chế retry/timeout AI Search và chống deadlock/double-booking |

## Xem API contract nhanh

```bash
cd docs/contracts
python -m http.server 8000
# Swagger UI:  http://localhost:8000/swagger.html

npx @stoplight/prism-cli mock openapi-public.yaml
# Mock server: http://127.0.0.1:4010/api/v1/hotels
```

Chi tiết và kịch bản demo mock: `docs/08-development-testing.md`.

## Tiến độ

| Tuần | Mốc | Trạng thái |
| --- | --- | --- |
| 12 | Design Review: brief, resource model, ERD, kiến trúc, OpenAPI + Swagger/mock | Đã hoàn thành trên `project` |
| 13 | Hạ tầng và core API (Auth, Hotel, Booking + 2 internal operations) | Đã ghép vào `project` (PR #12) |
| 14 | 3 tính năng AI, Review + Redis Streams | Đã tích hợp trên `project` và `integration/w15-product` |
| 15 | Recommendation Engine, GeoData, Resilience, Frontend MVP, Booking–Review, QA/Locust & tài liệu Tuần 15 | Đã hợp nhất Frontend MVP + Booking–Review (`f4c60fa`); hoàn thiện gói tài liệu API Product/Lifecycle/Quickstart trên `integration/w15-product` |

Danh sách công việc: `docs/implementation/tasks.csv` (IMP-01 → IMP-16), mỗi dòng tương ứng một GitHub issue.

## Quy ước Git

- Không push thẳng lên `project` hay `main`; mỗi việc một nhánh, mở Pull Request vào `project`, cần 1 người khác approve.
- Tên nhánh: `docs/<việc>`, `feat/<service>-<việc>`, `fix/<việc>`.
- Commit message ngắn, nói rõ thay đổi, ví dụ `docs(openapi): add booking examples`.
- Merge bằng **Create a merge commit** để giữ lịch sử commit của từng người.
- PR ghi `Closes #<issue>` và liệt kê file đã sửa.
- Không commit `.env`, API key Gemini hay mật khẩu.

## Nghiệm thu cuối Tuần 15

Xem [kết quả kiểm thử, bằng chứng và giới hạn của ứng viên](W15-FINAL-ACCEPTANCE.md).
