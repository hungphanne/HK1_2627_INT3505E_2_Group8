# HotelGenie — Nghiệm thu cuối Tuần 15

**Ngày nghiệm thu:** 16/12/2026 (Asia/Bangkok)
**Khuyến nghị:** **GO cho bảo vệ học thuật**, với kịch bản demo cục bộ và các giới hạn dưới đây.

## Ứng viên và phạm vi

- Nhánh cục bộ `release/w15-final`, ứng viên đã nghiệm thu `6f934310ab80468989ff3a8d45ee896c5e1a5f96`, từ `integration/w15-product@f4c60fa`. Tích hợp nguyên lịch sử PR #26 (`4ca4f58`) và PR #27 (`241bec5`) bằng hai merge commit cục bộ.
- Runtime backend, Gateway, Compose và frontend giữ nguyên nội dung từ `f4c60fa`. Các lần build stack và kiểm tra ban đầu đi trước commit ví dụ cuối. Delta từ `78fece6` đến ứng viên chỉ gồm runbook và ba JSON Review; ví dụ đã sửa được chạy lại qua Gateway và suite schema được chạy lại. Commit lưu báo cáo và artifact nằm sau SHA ứng viên.
- Các stack riêng dùng `hotelgenie-phase2-mod-w15-final` (:19485, seed và moderation), `hotelgenie-geo-w15-final` (:19486, 11 khách sạn / 26 phòng, đo Core) và `hotelgenie-geo-w15-final-rec` (:19487, snapshot-only với 9 khách sạn / 18 phòng). Thành phần Docker được build từ worktree ứng viên và đối chiếu bằng [ID image/container](docs/week15/evidence/rc/images.txt). Các subnet riêng được cấp qua override tạm vì pool Docker mặc định đã hết.

## Kết quả thực tế

| Phạm vi | Kết quả | Bằng chứng |
| --- | --- | --- |
| OpenAPI, events và ví dụ | **17 public / 3 internal**, 3 ví dụ OpenAPI được chọn, 4 event schemas, 4 ví dụ event PASS. **19/19** JSON Quickstart đạt schema theo operation/status. | [Validator](docs/week15/evidence/rc/contracts.txt), [ví dụ](docs/week15/evidence/rc/examples.txt) |
| Hồi quy Python offline | **229 PASS**, 0 fail/skip. Một cảnh báo gevent monkey-patch SSL trong lượt chạy chung. | [JUnit](docs/week15/evidence/rc/offline.xml) |
| Smoke và migration | **PASS**. Gateway kiểm tra 16 public routes và chặn 3 internal operations; xác minh `007_review_booking.sql` và unique constraint `reviews_booking_id_unique`. File 002 là seed, nằm ngoài ledger migration. | [Smoke](docs/week15/evidence/rc/smoke.txt), [ledger](docs/week15/evidence/rc/migration.txt) |
| Core và Booking–Review | **27/27 PASS**. Gồm JWT, cô lập tài khoản, điều kiện booking, race review trùng và private history. Tương thích Review cũ có booking_id null được xác minh ở suite offline. | [JUnit](docs/week15/evidence/rc/core-review.xml) |
| Newman Core + Review | **57 request / 235 assertion PASS**, 0 fail/skip. Phủ 14/17 public operations. Fixture dùng booking vừa hủy để xác minh 409; ca checkout thành công chạy riêng. | [Newman](docs/week15/evidence/rc/newman.json) |
| Security và ví dụ Review chạy thật | **29/29** kiểm tra script PASS. Ví dụ Quickstart trả **201 pending**, sau đó owner đọc lịch sử **200** và gửi lại nhận **409 BOOKING_ALREADY_REVIEWED**. Kiểm tra quyền sở hữu trên booking thực sự đủ điều kiện nằm trong suite Core/Review. | [Security JSON](docs/week15/evidence/rc/security.json), [Quickstart](docs/week15/evidence/rc/quickstart-review.txt) |
| Moderation và AI qua Gateway | **6/6** ca moderation tích hợp. **3/3** ca Recommendation kiểm tra ranking, availability và ảnh hưởng của đặt/hủy. **3/3** kiểm tra Search/Nearby gồm truy vấn catalog, clarification và nguồn OSM snapshot. | [Moderation](docs/week15/evidence/rc/moderation.xml), [Recommendation](docs/week15/evidence/rc/recommendation.txt), [Search/Nearby](docs/week15/evidence/rc/search-nearby.txt) |
| Frontend và generator | `npm ci --offline` cài 71 package từ lockfile. **6/6** API client, **4/4** generator, `--check` sinh đúng 57 request trong 8 thư mục. Vite build **PASS**, 1.596 module. | [Node](docs/week15/evidence/rc/node-tests.txt), [build](docs/week15/evidence/rc/frontend-build.txt) |

Recommendation theo sở thích địa lý yêu cầu catalog nằm trong vùng snapshot. Lượt đầu trên stack trộn seed và GeoData trả 422; lượt đúng cấu hình Quickstart tắt seed và import riêng snapshot đã qua. Ví dụ Review lượt đầu trả 409 do sai khách sạn; đã khớp lại với phòng thuộc booking fixture và xác minh thành công.

## Số liệu cho báo cáo và slide

- **Ứng viên, Core Locust 2.47.0.** 50 users, ramp 10 users/s, 120 giây: **5.858 request**, **49,12 RPS**, p50 **21 ms**, p95 **96 ms**, **0 lỗi**. Riêng tạo booking **305 request**, p95 **150 ms**, 0 lỗi. Probe độc lập 10 luồng: **1×201, 9×409 BOOKING_OVERLAP, 0×5xx**, hủy phiên thắng HTTP 200. Đã chạy warm-up và smoke; lặp lại một tier 50 users. Dùng cùng workload và catalog như baseline nhưng điều kiện tải máy không được kiểm soát như một thí nghiệm so sánh. [Tổng hợp Locust](docs/week15/evidence/rc/benchmark/summary.json) · [Probe](docs/week15/evidence/rc/benchmark/conflict_probe.json)
- **Lịch sử PR #26 trên sản phẩm `f4c60fa` (QA head `ff07217`).** 347 lượt Pytest / 343 ca duy nhất. Coverage unit theo statement/branch: Review **92,65% / 71,88%**, AI **83,16% / 74,22%**. Hai lượt Newman Core cũ đều 52 request / 214 assertion. Locust 50u p95 **200–230 ms**, **0–0,04% lỗi**; 100u p95 **3.800 ms**, **99 HTTP 503 (1,36%)**. Tạo booking ở 100u p95 **3.500 ms**, **72/404 lỗi (17,82%)**. Dữ liệu này mô tả lỗi và tải quan sát được; nguyên nhân HTTP 503 chưa được xác định. [QA và coverage](docs/week15/test-report.md) · [Hiệu năng và baseline cũ](docs/week15/performance-report.md)

## Bàn giao và giới hạn

- Hồ sơ học thuật gồm [Testing](docs/week15/test-report.md), [Performance](docs/week15/performance-report.md), [Security](docs/week15/security-review-report.md), [API Product](docs/week15/api-product-document.md), [Lifecycle](docs/week15/api-lifecycle-plan.md), [Quickstart](docs/week15/developer-quickstart.md), [slide Markdown](docs/week15/slides-api-product-lifecycle.md) và [deck PPTX](docs/week15/HotelGenie_W15_API_Product_Lifecycle_3Slides.pptx). Kiểm tra 148 liên kết tương đối trong các tài liệu bàn giao đều trỏ đến file hiện có; deck có đủ 3 slide. Đây là các deliverable Week 15 xác định được từ review. Chưa có rubric A5 riêng để đối chiếu.
- Review v1 yêu cầu nâng cấp đồng bộ client nội bộ với mốc tích hợp `628c699` / `f4c60fa`. Client cũ thiếu `booking_id` nhận 400. Lịch sử Review cũ giữ `booking_id: null`. Chưa có hồ sơ xác nhận từ consumer ngoài nhóm.
- Phạm vi nghiệm thu không có browser E2E, Gemini/Overpass live, tier 100 users trên RC hoặc CI GitHub trên nhánh cục bộ. Khi chuẩn bị mở dịch vụ ngoài loopback, đưa monitoring, rate limiting, TLS, restore rehearsal và chiến lược triển khai vào backlog vận hành.
- Báo cáo phục vụ chốt ứng viên cục bộ. Quyết định merge vào `project`, push, tag hoặc xuất bản cần phê duyệt riêng.
