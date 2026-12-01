# HotelGenie — Kiểm toán repository trước Implementation Review

**Mốc kiểm toán:** 01/12/2026 · Nhánh `project` · HEAD `42693b3`.

**Cập nhật Phase 2:** Nhánh `feat/week13-core-api` triển khai 11 operation public và 2 internal của Auth, Hotel và Booking. Mục trạng thái bên dưới ghi lại mốc audit và Phase 1. Xem kết quả xác minh core, khoảng trống Redis relay, Review/AI/frontend và điều kiện sang Phase 3. [Báo cáo Phase 2](02-core-api-report.md)

**Kết luận:** Bộ thiết kế tuần 12 là nền tảng để triển khai. Nhánh dự án hiện chưa có dịch vụ chạy được, frontend, Compose hoặc bộ test runtime. Đường ngắn nhất đến demo là xác thực → tra cứu phòng → đặt/xem/hủy phòng, chứng minh chống đặt trùng và retry an toàn trên PostgreSQL, rồi quan sát sự kiện qua Redis Streams.

## 1. Phạm vi và bằng chứng

| Khu vực | Hiện trạng |
|---|---|
| Git | Đã kiểm kê working tree, cây Git và lịch sử các ref bằng `git status`, `git branch -avv`, `git ls-tree`, `git log --all`. `project` trùng ref cục bộ `origin/project`. Không fetch trong lần audit này. |
| Các nhánh | Ref `main` và `feat/tasks-api-openapi` ở `3f954ae`; ref `origin/main` ở `2d70145` sau revert `e308c06`. Cây `origin/main` có bài lab `tasks-api/` (Flask, bộ nhớ, token demo, OpenAPI), không có HotelGenie runtime. Nhánh `documentations` chứa bản nháp `e30f126`. Các ref docs trong lịch sử bổ sung brief, mock, hợp đồng AI/Auth/Review và chỉnh dữ liệu; merge `42693b3` nhận nhánh contract-consistency với cập nhật SQL `06be9c8`. Lấy `project` làm baseline. |
| Working tree | `frontend/`, `services/`, `tests/` có mặt nhưng trống. Tệp untracked `demo` đã có trước audit, gồm lệnh curl cho Prism, không kèm đầu ra. Không thấy Dockerfile, Compose, cấu hình Gateway, workflow CI, dependency manifest ứng dụng hoặc collection Newman. |
| Hồ sơ tuần 12 | [Brief](../00-project-brief.md), Charter, SRS, SAD, API/Event, Data Design, AI Spec, Implementation Plan và Development & Testing trong `docs/01…08`; [ERD](../diagrams/05-er-diagram.mmd) và sơ đồ Mermaid nhúng trong README/SAD/AI Spec. AI Spec §12 dẫn ba tệp sequence `06-*.mmd` chưa có; các luồng đã có sơ đồ nhúng. |
| Hợp đồng | [Public OpenAPI](../contracts/openapi-public.yaml) có 15 operation, [Internal OpenAPI](../contracts/openapi-internal.yaml) có 2 operation; bốn schema event, ví dụ booking/review, Swagger UI và hướng dẫn Prism. `docs/ai/` có prompt, schema kết quả moderation và bộ ca đánh giá tìm phòng. |
| Dữ liệu | [DDL baseline](../data-design/001_initial.sql) có 5 schema, UTC timestamps cho sự kiện/trạng thái, ràng buộc giá và lịch, outbox và dedupe cho Review/AI; [seed](../data-design/002_demo_seed.sql) chứa 2 khách sạn và 8 phòng. Chưa có model SQLAlchemy, migration runner hoặc thiết lập user/grant riêng. |
| Kiểm tra thực tế | Đã gọi `python -B docs/contracts/validate_contracts.py`. Lệnh dừng ngay tại `import yaml` với `ModuleNotFoundError`. Script chỉ kiểm tra cấu trúc/ref, schema event và ví dụ review submitted; không bao phủ OpenAPI semantic validation, ví dụ booking hay runtime. Chưa chạy PostgreSQL, Compose, Prism, Pytest hoặc Newman trong audit. |
| Nguồn tuần 13 | Không tìm thấy `SOA-report-T13.pdf` trong working tree, lịch sử Git có sẵn, thư mục gốc ổ D: hoặc các thư mục người dùng Downloads/Documents/Desktop đã kiểm tra. Tìm kiếm công khai theo tên tệp cũng chưa trả về bản xác thực. Cần PDF hoặc liên kết truy cập được để đối chiếu từng tiêu chí, xác nhận định dạng nộp và phạm vi bắt buộc. |

## 2. Quyết định kiến trúc cần giữ

- Stack đã được xác nhận trong đầu bài và được ghi trong [SRS §11](../02-SRS.md), [SAD](../03-SAD.md) và README: Flask/Python, React + Vite, PostgreSQL, SQLAlchemy, REST + OpenAPI 3.0.3, Redis Streams, JWT, Docker Compose, Pytest và Postman/Newman. Gemini đi qua adapter có fake cho test. Places đi qua adapter có seed fallback, live provider vẫn mở.
- Giữ ranh giới Auth, Hotel, Booking, Review, AI và Gateway theo SAD. Hotel sở hữu danh mục/phòng/giá hiện tại; Booking sở hữu lịch đặt, giá snapshot và availability; Review sở hữu trạng thái công khai; AI xử lý bộ lọc và đề xuất moderation. Mỗi service sở hữu dữ liệu của mình. UUID qua REST/event, không tạo FK xuyên service. Contract dùng `/api/v1`, `/internal/v1`, Problem JSON và event JSON Schema có phiên bản.
- SAD §13 và Plan §12 ghi ADR-01…10/D-01…12 với trạng thái đề xuất hoặc chưa chốt. DDL đã thể hiện phương án phòng vật lý, lịch nửa mở `[check_in, check_out)`, trạng thái `confirmed/cancelled`, exclusion constraint, schema riêng và outbox. Lấy phương án đó làm nền tảng rà soát trước merge. Nginx một ingress, JWT RS256/HS256, service credential, quyền DB/Alembic, retry/DLQ, quy tắc hủy/review và minh họa v1/v2 cần quyết định tương ứng trước tích hợp. Không có biên bản phê duyệt hay phản hồi giảng viên trong snapshot để đổi trạng thái ADR.
- Giữ phạm vi Charter/Brief: chưa có thanh toán thật, giá động, ứng dụng mobile hay trang admin P0. Tái sử dụng YAML, schema event, DDL, ERD và seed hợp lệ. Bài lab `tasks-api` chỉ dùng tham khảo cách tổ chức Flask.

## 3. Ma trận tuân thủ tuần 13

Cập nhật sau Phase 2 dựa trên bản yêu cầu tuần 13 do người dùng cung cấp. Chưa tìm thấy PDF để đối chiếu số trang hoặc mẫu nộp. Trạng thái đánh giá theo phạm vi milestone tuần 13.

| Yêu cầu | Trạng thái | Bằng chứng và khoảng trống |
|---|---|---|
| Phản hồi giảng viên tuần 12 và tác động | BLOCKED | Chưa có nội dung phản hồi hoặc biên bản kiểm chứng được. |
| Backend chạy được, phân module, kết nối DB thật | COMPLETE | Năm Flask service có health/readiness; mỗi service dùng một PostgreSQL login/schema. Compose chạy cùng Nginx và Redis. |
| Schema, migration và seed | COMPLETE | Version 001/003, checksum, extensions và grants được kiểm chứng trên volume mới. Seed lặp cho 2 khách sạn và 8 phòng. Backfill 003 đã kiểm tra trên DB thử riêng. |
| CRUD core và một luồng nghiệp vụ E2E | COMPLETE | 11 public và 2 internal operation. Gateway E2E đăng ký → login → tìm phòng → tạo/xem/hủy → kiểm tra availability. |
| Validation nghiệp vụ, mã HTTP, xử lý lỗi | COMPLETE | Core kiểm tra input và trả Problem JSON. PostgreSQL chống overlap; kiểm thử dependency gián đoạn trả 503. |
| Authentication, authorization core | COMPLETE | JWT user và service credential đã chạy; xác thực mật khẩu lưu dạng hash, scope Booking theo owner, chặn ingress internal. Refresh/revoke ngoài phạm vi hiện tại. |
| Bảo vệ cấu hình và credential | COMPLETE | Env example để trống secret, script sinh giá trị local, user DB phân quyền và ingress chỉ bind loopback. Chính sách production còn mở. |
| Happy-path và negative API tests core | COMPLETE | 9 Pytest đạt trên Nginx/PostgreSQL, có kiểm tra concurrency, replay, rollback và outbox. Newman chưa chạy. |
| OpenAPI đồng bộ với triển khai | PARTIAL | Hai hợp đồng semantic pass và core có test schema cho 13 operation. Bốn operation Review/AI/Places vẫn scaffold. |
| Backlog, issue, PR, commit và đóng góp | PARTIAL | Backlog tuần 12 và danh mục Phase 2 hiện diện. Chưa ghi issue/PR/commit mới hoặc xác nhận đóng góp cá nhân. |
| Mục tiêu 60–70% MVP | NOT RUN | Chưa chấm tỷ lệ toàn MVP. Kết quả Phase 2 đo phạm vi core. |
| Demo ít nhất ba API liên quan và một ca lỗi/quyền | COMPLETE | Kịch bản HTTP chạy các bước core và có 401, 404 khác owner, 409 overlap/idempotency. |
| Slide 5–7 trang và hồ sơ nộp | PARTIAL | Có báo cáo Phase 1, repo baseline, API spec và log đã lọc. Slide và báo cáo tiến độ toàn milestone chờ kết quả nghiệp vụ. |
| Frontend, AI và pipeline Redis hoàn chỉnh | PARTIAL | Phase 2 xác minh outbox PostgreSQL. Chưa triển khai relay/consumer, Review/AI/Places và giao diện. |

Chi tiết lệnh, trạng thái và log tại [báo cáo hạ tầng](01-infrastructure-report.md) và [báo cáo Phase 2](02-core-api-report.md).

## 4. Sai lệch và rủi ro

| Mức | Phát hiện và tác động | Hướng xử lý |
|---|---|---|
| P0 | Tài liệu 04 §§8/11 vẫn ghi `availability_verified` chưa có trong v1; schema AI Search đã yêu cầu trường này. 04 cũng nêu timeout snapshot có thể 503/504, POST booking chỉ liệt kê 503. | Giữ YAML hiện hành làm mốc giao kèo tích hợp; đồng bộ các mục tài liệu và kiểm thử cờ false khi chưa xác minh, mapper 503 theo v1. Chốt 400 cho request/query lỗi và 422 cho vi phạm nghiệp vụ theo từng operation. |
| P0 | DDL `booking.idempotency_keys` lưu hash, booking ID và status, thiếu snapshot body/headers. Dựng response từ booking sau khi bị hủy có thể đổi body của replay 201. | Chốt cách lưu response canonical hoặc tái dựng bất biến, phạm vi owner/route/key, chuẩn hóa hash và retention. Kiểm thử cùng key đồng thời và replay sau hủy. |
| P0 | Exclusion constraint đã có dưới dạng DDL, phụ thuộc `btree_gist` và quyền tạo extension. DDL baseline chỉ phù hợp chạy một lần theo version; test SQLite không chứng minh được exclusion constraint. | Provision extension bằng migration identity, thiết lập schema owner/grant, kiểm thử bằng PostgreSQL thật và dùng đúng constraint để map 409. Giữ booking, idempotency và outbox trong cùng transaction. |
| P0 | Chưa chốt cutoff/timezone khi hủy, xử lý ngày trong quá khứ và chính sách sau khi hết hạn nhận phòng. SQL chỉ áp thứ tự ngày và trạng thái/timestamp. | Chốt D-02/DEC-04 và tiêu chí ngày trước khi viết handler cuối. Kiểm tra phòng active và capacity từ snapshot, tính tổng theo đêm bằng số nguyên VND, hủy lặp không phát sinh event mới. |
| P0 | Hotel gọi Booking để lấy availability, Booking gọi Hotel để lấy snapshot. Cuộc gọi ngược lồng nhau có thể làm nghẽn hệ thống. Nếu lọc availability sau phân trang, kết quả và total sai. | Snapshot chỉ đọc dữ liệu Hotel; batch availability chỉ đọc dữ liệu Booking. Xác minh ngày theo cặp, thứ tự lọc/phân trang, giới hạn batch và timeout. Booking DB vẫn quyết định khi có cạnh tranh. |
| P0 | JWT/service credential chưa chốt. Dùng lại token demo của Prism hoặc bài lab sẽ bỏ qua xác thực; Gateway một mình không đủ để thực thi ownership. | Verify chữ ký, `iss/aud/sub/exp` ở dịch vụ nhận JWT, hash password, giới hạn login, chuẩn hóa email, owner scope cho list/get/patch, không public internal routes, dùng service credential riêng. Không đưa token/hash/API keys vào log hoặc Git. |
| P0 | Outbox publish có thể thành công trước khi ghi `published_at`; crash dẫn tới giao lại. Bản thiết kế chưa có worker/audit và chính sách retry đã chốt. | Giữ `event_id` ổn định, dedupe, ACK sau xử lý bền vững, đặt chính sách reclaim/backoff/DLQ. Test rollback, retry và giao lại; hiển thị correlation ID theo luồng. |
| P1 | `demo` dùng token giả, room UUID ví dụ ngoài seed, ngày check-in và check-out bằng nhau; bước Đà Nẵng cũng gọi hotel ID Hà Nội. Data Design §9 vẫn ghi 3 phòng trong khi SQL hiện có 8; SQL chỉ seed catalog, chưa seed tài khoản/địa điểm theo SRS. | Dùng đăng ký thực, lấy ID từ API, ngày tương lai có thứ tự và đúng thành phố. Đối chiếu catalog thực và bổ sung Places fixture ở pha AI. |
| P1 | Brief đề cập theo dõi moderation cá nhân, nhưng public API hiện chỉ có submit và list review approved. Eligibility/một review mỗi booking chưa rõ; model trạng thái booking chưa có `completed`. | Chốt D-03, quyền xem trạng thái và phạm vi moderation reason trước rollout; nếu cần đường đọc riêng thì cập nhật contract cùng test. Giới hạn dữ liệu review gửi Gemini, kiểm tra schema kết quả, không ghi log nội dung nhạy cảm. |
| P1 | Quota/timeout AI và live Places provider còn mở; chưa có Places data seed trong SQL/fixture, và Swagger UI phụ thuộc CDN. | Dùng fake Gemini và Places seed cho kiểm thử xác định. Tách minh chứng live khi có credential/quota. Giữ cờ nguồn, không tự sinh phòng, giá hay địa điểm. Chuẩn bị collection để demo nếu Swagger CDN không truy cập được. |

## 5. Backlog triển khai và điều kiện nghiệm thu

P0 là đường găng demo core theo kế hoạch hiện có. P1 là hạng mục làm sau core hoặc nâng ưu tiên nếu rubric chính thức yêu cầu. Tên đường dẫn dưới đây là phạm vi dự kiến, theo cấu trúc Plan §4.

| Pha / Ưu tiên | Công việc | Phụ thuộc | Điều kiện nghiệm thu | File/thư mục ảnh hưởng |
|---|---|---|---|---|
| 1 / P0 | A. Chốt rubric và giao kèo core (IMP-03) | PDF cho phần rubric; YAML/SQL hiện có cho contract | Có ma trận theo trang/mục PDF khi nhận; ghi nhận lựa chọn D-01/02/04/05/10/11; semantic lint YAML và validate schema/examples chạy được. | `docs/week13/`, `docs/03-SAD.md`, `docs/04-api-events.md`, `docs/contracts/` |
| 1 / P0 | B. Scaffold, Compose, Gateway và CI (IMP-01/02/03) | Có thể làm song song A | Fresh clone chạy `docker compose up --build`, PostgreSQL/Redis và 5 service có health theo cấu hình, public Gateway định tuyến đúng và internal route không truy cập từ ingress. Cấu hình mẫu không chứa secret thật; CI chạy contract checks. | `compose.yaml`, `.env.example`, `.gitignore`, `gateway/nginx.conf`, `services/*/Dockerfile`, `.github/workflows/ci.yml` |
| 1 / P0 | C. ORM, migration/seed và quyền DB (IMP-05/06) | B, quyết định D-01/D-11 | Migration chạy trên DB trống với extension; chạy migration lần nữa sạch theo version, re-seed không nhân bản; thấy 2 khách sạn/8 phòng và app role không truy cập schema ngoài quyền. | `docs/data-design/`, `services/*/app/models/`, `services/*/migrations/`, `tests/integration/` |
| 2 / P0 | D. Auth/JWT (IMP-04, AT-01) | B/C, D-04 | Register trả 201, email duy nhất không phân biệt hoa thường, password chỉ lưu dạng hash, login lấy token, me trả đúng subject; token thiếu/sai/hết hạn trả 401. | `services/auth-service/`, `tests/contract/`, `tests/integration/` |
| 2 / P0 | E. Catalog và internal REST (IMP-05/07, AT-02) | B/C, D-05/D-10 | Bốn Hotel operation khớp YAML; lọc thành phố/sức chứa/giá/ngày cho kết quả đúng, thứ tự ổn định, total đúng. Hai internal operation xác thực máy, snapshot không gọi ngược, batch kiểm tra lịch và lỗi timeout đúng contract. | `services/hotel-service/`, `services/booking-service/app/clients/`, `services/booking-service/app/api/`, `tests/integration/` |
| 2 / P0 | F. Booking và transaction (IMP-06/08, AT-03/04/09) | C/D/E, D-02 | POST 201 + Location, giá snapshot đúng; list/detail/patch chỉ truy cập booking của chủ. Trùng lịch 409; phòng không hoạt động, sai ngày/capacity cho lỗi contract. Một key/body trả cùng 201/body/Location, key khác body trả 409; hai request chồng lịch chỉ một confirmed. Hủy lặp ổn định, lịch liền kề hợp lệ; rollback không để booking/outbox dở dang. | `services/booking-service/`, `docs/contracts/openapi-public.yaml` nếu cần làm rõ contract, `tests/integration/` |
| 3 / P0 | G. Outbox relay và Redis audit (IMP-10) | B/F, D-06/D-12 | Nhận `booking.created` và `booking.cancelled` đúng schema/correlation ID; Redis gián đoạn rồi phục hồi, replay cùng event không gây tác động lặp. | `services/booking-service/`, `workers/audit-consumer/`, `docs/contracts/events/`, `tests/integration/` |
| 3 / P0 | H. React core và QA/review (IMP-09/15) | Mock theo A trước; tích hợp B/D/E/F/G | UI gọi Gateway cho login/search/book/cancel; Pytest chạy ca auth, owner, PostgreSQL race và rollback; Newman giữ token và ID từ response, kiểm tra status/body/headers và tạo report. Fresh-clone smoke và demo chạy theo runbook. | `frontend/`, `tests/contract/`, `tests/e2e/`, `scripts/`, `docs/08-development-testing.md`, `docs/week13/` |
| Sau core / P1 | I. Review, AI và fallback (IMP-11…14, AT-05…08) | D/E/G, D-03/D-08/D-09; D-07 cho live | Review pending không công khai, moderation idempotent; AI search chỉ dùng dữ liệu Hotel/Booking, thiếu ngày gắn cờ chưa kiểm tra; lỗi Places chuyển seed đúng nguồn; tách bằng chứng fake/live. | `services/review-service/`, `services/ai-service/`, `docs/ai/`, `docs/contracts/`, `tests/` |
| Sau core / P1 | J. Bằng chứng tương thích phiên bản (IMP-16, AT-12) | A/H và quyết định DEC-10 | Có case thay đổi tương thích hoặc v2 theo rubric; test cho thấy client v1 vẫn hoạt động. | `docs/contracts/`, `tests/contract/`, `docs/08-development-testing.md` |

## 6. Demo đề xuất

1. Khởi động stack từ môi trường sạch, hiển thị health và migration/seed. Gọi qua Gateway thật.
2. Đăng ký hai tài khoản, đăng nhập lấy JWT, gọi `GET /api/v1/users/me`. Tìm khách sạn Đà Nẵng, chọn phòng có sức chứa 2 khách và khoảng ngày tương lai. Có thể dùng phòng City View (ID kết thúc `0003`, giá seed 1.100.000 VND/đêm).
3. Tạo booking hai đêm, kiểm tra `201`, `Location`, tổng 2.200.000 VND và trạng thái confirmed. Đọc lại qua list/detail sau đó retry cùng key/body để chỉ ra cùng booking và không tăng số event.
4. Dùng tài khoản thứ hai thử đọc/hủy booking của tài khoản đầu (kỳ vọng 404). Dùng key khác thử đặt lại lịch trùng (kỳ vọng 409). Chạy thêm ca hai request đồng thời với lịch/phòng chưa đặt, kỳ vọng một 201 và một 409.
5. Chủ booking hủy, gọi hủy lặp và tra lại availability. Đối chiếu `booking.created`/`booking.cancelled` trong worker log bằng ID tương quan. Trình bày output test thật và trạng thái các bước.
6. Nếu phạm vi được xác nhận và đã triển khai, nối thêm prompt tiếng Việt → kết quả Hotel/Booking → nearby có cờ nguồn → review pending → moderation và chỉ hiển thị review approved. Ghi rõ cấu hình adapter sử dụng khi demo.

## 7. Gói nộp Implementation Review

Danh mục chuẩn bị theo DoD của Plan §14 và checklist prototype. Mẫu, tên tệp, hình thức nộp và thành phần bắt buộc của học phần sẽ được xác nhận khi có PDF.

- Commit/ref chứa core API, Flask/SQLAlchemy, migration/seed, Gateway/Compose, frontend nếu thuộc phạm vi, scripts và env example.
- Public/internal OpenAPI, ví dụ request/response, schema event, ERD/sơ đồ kiến trúc và quyết định đã chốt có liên kết tới code tương ứng.
- Runbook từ fresh clone, tài khoản/dữ liệu demo có thể tái tạo, bộ Postman/Newman và Pytest, lệnh chạy và ma trận rubric → source → test → evidence.
- Kết quả thực tế có thời điểm, commit và môi trường cho Compose/migration, auth/ownership, booking race/idempotency, Redis và E2E. Đính kèm log hoặc ảnh đã loại thông tin nhạy cảm.
- Báo cáo Implementation Review và kịch bản trình bày gồm phạm vi đã triển khai, hạn chế, vấn đề còn mở và tiến độ xác minh. Chỉ ghi phản hồi hoặc đóng góp khi có tài liệu, commit/PR hoặc bằng chứng phù hợp.
