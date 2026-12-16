# Thiết kế bộ gợi ý khách sạn HotelGenie

**Quyết định đề xuất.** Thêm `POST /api/v1/ai/recommendations`. Gemini đọc một câu tiếng Việt thành ý định có kiểu. Hotel Service xác định tập phòng đủ điều kiện tại thời điểm tra cứu. AI Service xếp hạng các khách sạn chứa phòng đó bằng dữ liệu OSM cục bộ và sinh lời giải thích bằng mẫu tiếng Việt. Phạm vi v1 là catalog demo Đà Nẵng.

## Hiện trạng tại b883c3f

Nhánh `feat/ai-recommendation` trùng `origin/integration/w15-product`. Theo `W15-INTEGRATION-ACCEPTANCE.md`, 286 ca duy nhất đã đạt ở baseline. Gemini 3.5 Flash Lite live thành công 4/5 yêu cầu, gồm một lần phục hồi sau retry. Một yêu cầu trả 503 sau ba lượt. Đây là số đo của đợt nghiệm thu.

- **Search.** `services/ai-service/app/api/routes.py` nhận một `prompt` khác trắng, tối đa 1.000 ký tự. `gemini_live.py` gửi system prompt riêng với ngày tham chiếu theo Asia/Ho_Chi_Minh, nhiệt độ 0,1, MIME JSON và responseSchema yêu cầu sáu khóa nullable. `search_service.py` bác khóa lạ, chuẩn hóa khóa thiếu thành null, kiểm tra ngày lịch, thứ tự ngày, số khách nguyên dương và khoảng giá VND/đêm. Nếu thiếu city, check_in, check_out hoặc guests, service trả danh sách cần hỏi đúng thứ tự đó trước khi gọi Hotel.
- **Catalog.** `clients/hotel_client.py` gọi GET hotels có city, ngày, khách, giá rồi GET rooms cho từng hotel với cùng ràng buộc phòng. Mỗi danh sách lấy trang đầu, per_page=100, đủ cho 9 khách sạn và 18 phòng mô phỏng hiện tại. Hotel kiểm tra tồn qua Booking cho khoảng [nhận, trả). Search kiểm UUID, tọa độ, kiểu trường phòng và quan hệ phòng–hotel, trả danh sách phòng phẳng. Giá và sức chứa đến từ catalog. Tình trạng tại thời điểm đặt cần được Booking kiểm tra lại.
- **Nearby.** `places_snapshot.py` dùng PLACES_SNAPSHOT_PATH và kế thừa `places_seed.py`, cache theo đường dẫn. Adapter lọc category, bỏ dòng thiếu ID/tên hoặc sai tọa độ, khử trùng provider_id, lọc Haversine rồi sắp theo khoảng cách và ID, cắt 20. Projection có ID, tên, category, tọa độ, địa chỉ nếu có, mô tả khoảng cách, source=osm và is_fallback=false. Header phân biệt osm_snapshot. Projection làm mất kind, tags và metadata OSM. Nguồn seed dự phòng của Nearby có ý nghĩa khác.
- **Giao diện.** `scripts/geo_preview.py` và `scripts/geo_preview.html` phục vụ preview Leaflet. HTML phân trang hotels qua gateway, chọn marker để tải nearby theo radius_m/category, hủy request cũ, tô vòng tròn và dùng header nguồn. Regex lấy kind từ provider_id chỉ giúp gắn nhãn trên preview. Search chưa cấp thứ hạng cho bản đồ.

### Kiểm kê toàn bộ places trong docs/data-design/danang_snapshot.json

Metadata chung gồm snapshot_utc=2026-12-14T21:21:21Z, source (Geofabrik Vietnam), license=ODbL, attribution=© OpenStreetMap contributors và hashes của hai nguồn geo-hotels.geojson, geo-pois.geojson. Mỗi POI trong 1.898 dòng có name, latitude, longitude, osm_type, osm_id, osm_version, osm_timestamp, geometry, kind, tags, category, provider_id. Có 612 dòng có address và 11 dòng có aliases (tham chiếu osm_type/osm_id), không tính alias như địa điểm riêng.

| category | kind thực tế và số dòng |
|---|---|
| food | cafe 946, restaurant 586, bakery 120, fast_food 72, bar 48, pub 37, nightclub 9, food_court 1 |
| entertainment | attraction 26, park 25, museum 10, cinema 5, theatre 1, theme_park 1, gallery 1 |
| transport | bus_station 7, station 2, ferry_terminal 1 |

Tập khóa tag quan sát gồm name và mười khóa addr:city, addr:country, addr:district, addr:floor, addr:housenumber, addr:postcode, addr:province, addr:state, addr:street, addr:subdistrict, cùng sáu khóa phân loại dưới đây. Một bản ghi có thể chứa nhiều tag. kind đã chọn một phân loại chính.

| Tag | Các giá trị phân loại thực sự xuất hiện |
|---|---|
| amenity | bar, bus_station, cafe, cinema, fast_food, ferry_terminal, food_court, marketplace, nightclub, place_of_worship, pub, restaurant, theatre |
| leisure | amusement_arcade, park |
| public_transport / railway | station ở cả hai khóa |
| shop | bakery, coffee, gift |
| tourism | attraction, gallery, hotel, museum, theme_park |

Vì vậy có thể tách quán cà phê, nhà hàng, bar, pub, nightclub, điểm tham quan (kind=attraction), công viên và đầu mối giao thông bằng kind hoặc nhóm kind. Riêng category=food gộp cả nightclub. Snapshot không cung cấp mức ồn, giờ mở cửa, lịch xe, độ an toàn hay thời gian đi bộ. Số 0 chỉ nói về bản ghi khớp trong snapshot.

## Yêu cầu và trình tự xử lý

Ràng buộc đặt phòng quyết định tư cách ứng viên. Sở thích chỉ đổi thứ tự. Mỗi khách sạn xuất hiện một lần, kèm các phòng đã xác minh. Cùng intent chuẩn hóa, catalog khả dụng và phiên bản snapshot phải cho cùng thứ tự, điểm và bằng chứng. Phải truy được nguồn từng con số hiển thị.

```mermaid
sequenceDiagram
    participant U as Frontend qua Gateway
    participant A as AI Service
    participant G as Gemini
    participant H as Hotel Service
    participant B as Booking
    participant S as Snapshot cục bộ
    U->>A: POST prompt
    A->>G: Trích một intent với ngày tham chiếu
    G-->>A: JSON
    alt Thiếu trường đặt phòng
        A-->>U: 200 + trường cần hỏi
    else Đủ điều kiện truy vấn
        A->>H: Lọc khách sạn rồi lấy phòng theo khách sạn
        H->>B: Kiểm tra khả dụng theo ngày
        H-->>A: Catalog và phòng còn trống
        opt Có ứng viên và sở thích đo được
            A->>S: Đọc chỉ mục kind của snapshot
            S-->>A: POI kèm tọa độ và nguồn
        end
        A-->>U: Nhóm phòng, xếp hạng và bằng chứng
    end
```

### Hợp đồng intent

Schema mới riêng cho lời gọi recommendation, các object đóng và bắt buộc đủ khóa. Ví dụ đầu ra Gemini cho “Đà Nẵng, 2 người từ 10 đến 12/1/2027, dưới 1 triệu đồng mỗi đêm, ưu tiên cà phê trong 500 m, muốn yên tĩnh” (khi yêu cầu giá dưới ngưỡng, chuyển thành trần nguyên lớn nhất thỏa điều kiện):

```json
{
  "filters":{"city":"Đà Nẵng","check_in":"2027-01-10","check_out":"2027-01-12","guests":2,"min_price_vnd":null,"max_price_vnd":999999},
  "preferences":[{"target":"cafe","priority":"high"}],
  "radius_m":500,
  "unresolved":[{"text":"yên tĩnh","reason":"unsupported"}]
}
```

- filters tái dùng SearchFilters và validator. Giữ null nếu thiếu. “Ngày mai” tính theo ngày tham chiếu, không tự điền ngày trả. Ngân sách là VND cho một đêm của một phòng.
- target thuộc cafe, restaurant, bar, pub, nightclub, attraction, park, transport, nightlife. Bảy loại đầu khớp kind cùng tên. “Gần giao thông công cộng” dùng ba kind transport trong bảng. “Gần điểm vui chơi về đêm” dùng hợp bar/pub/nightclub. “Gần chỗ chơi” chưa rõ loại, đưa cụm gốc vào unresolved. Chỉ dùng nightlife khi nhắc chung, ưu tiên loại cụ thể nếu cùng cụm. Gộp target trùng lấy mức cao nhất. priority=normal hoặc high khi người dùng nhấn mạnh, tối đa chín target.
- radius_m là số nguyên mét trong [100,5000] hoặc null. Đổi đơn vị tường minh (0,5 km thành 500 m). Server chọn 1000 m khi thiếu. Với bán kính ngoài miền, nhiều bán kính khác nhau hoặc “10 phút đi bộ”, ghi unresolved, dùng bán kính mặc định có thông báo. Không chuyển thời gian thành mét.
- unresolved chứa đoạn trích nguyên văn từ prompt và reason thuộc ambiguous, unsupported. Hiển thị bằng văn bản thuần và cho sửa. Phủ định “không thích bar” hoặc yêu cầu địa lý bắt buộc chưa hỗ trợ phải được báo rõ và không tính điểm mục đó. Cho xem gợi ý một phần cùng cảnh báo. Đầu ra sai kiểu, enum, đoạn trích hoặc thêm ID, giá phòng cụ thể hay chứng cứ ngoài schema là lỗi phản hồi provider (502). Không giao cho Gemini dữ liệu catalog để chọn khách sạn.

## Tính điểm và tạo bằng chứng

1. Chỉ xét hotel có phòng từ truy vấn Hotel đã xác minh. Kiểm active, sức chứa, giá, hotel_id và UUID. Nếu dữ liệu mâu thuẫn với bộ lọc, trả lỗi dependency, không công bố kết quả đã xác minh một phần. Sắp phòng theo (giá/đêm, UUID). Phân trang hết theo pagination.total cho endpoint mới hoặc báo lỗi nếu trang không tiến triển.
2. Nạp một snapshot bất biến cho một yêu cầu. Dùng danh sách nội bộ đầy đủ theo kind, kiểm tọa độ hữu hạn và miền hợp lệ, đếm duy nhất theo provider_id. Alias không tạo dòng. ID trùng nội dung gộp một lần, ID xung đột hay snapshot hỏng trả 503. Dùng catalog làm tâm và dùng membership UUID của hotels trong snapshot để xác định phạm vi demo. Nếu ứng viên nằm ngoài phạm vi này khi cần chấm địa lý, báo chưa hỗ trợ phạm vi (422), tránh hiểu thiếu dữ liệu thành điểm thấp.
3. Với mỗi hotel h, target t và bán kính R, lấy những điểm khớp có d ≤ R. Dùng geo.haversine_meters với góc radian, a = sin²(Δφ/2) + cos φ₁ cos φ₂ sin²(Δλ/2), d = 2 × 6371000 × atan2(√a, √(1−a)) mét. Gọi n là số điểm và m là khoảng cách nhỏ nhất trước làm tròn. Chọn điểm gần nhất theo (d, provider_id).
4. Khi n=0 đặt q=0, nearest=null. Khi n>0, **q = 0,4 × min(n/5,1) + 0,6 × (1−m/R)**. Năm lựa chọn đủ bão hòa thành phần mật độ, hạn chế thiên lệch về khu vực được lập bản đồ dày. Trọng số 0,6 ưu tiên tiếp cận gần. Với w=2 cho high, w=1 cho normal, **S = 100 × Σ(wq)/Σw**. Thang điểm phù hợp 0–100 là quy tắc sản phẩm ban đầu, chưa hiệu chỉnh bằng hành vi người dùng. Không diễn giải dưới dạng xác suất. Việc thêm ứng viên không làm đổi điểm ứng viên khác.
5. Xếp theo S giảm dần trước làm tròn, sau đó giá thấp nhất của phòng đạt yêu cầu tăng dần và UUID hotel chuẩn hóa tăng dần. Tính tổng theo target đã sort để ổn định. Nếu không có mục đo được, score=null và dùng hai khóa phụ. Giá chỉ phá hòa, số phòng không cộng điểm. Độ phức tạp quét thẳng O(H × P × T), với H≤9 trong demo, P=1898, T≤9. Có thể tính d một lần cho mỗi cặp hotel/POI.

**Ví dụ đối chiếu.** Giả sử Hotel vừa xác nhận cả Sunshine Hotel và Hanami Hotel DaNang có phòng phù hợp. Đây là tiền đề kiểm thử, snapshot không xác nhận tồn. Với cafe và R=500 m, Sunshine có 10 quán, My Home Coffee gần nhất ở 186,399 m. Điểm là 100 × (0,4 + 0,6 × (1−186,399/500)) = 77,63. Hanami có 75 quán, Me45 Coffee ở 31,420 m, đạt 96,23 và đứng trước Sunshine. Có thể tái lập bằng cách lọc places.kind=cafe, tính d từ latitude/longitude của từng hotel trong cùng tệp. Với một sở thích, tăng trọng số của riêng nó không đổi điểm.

**Lời giải thích mẫu.** “Trong snapshot OSM có 10 quán cà phê trong bán kính 500 m quanh Sunshine Hotel. Gần nhất là My Home Coffee, cách khoảng 186 m theo đường chim bay.” Render từ count, radius_m và nearest, làm tròn mét khi hiển thị. Nếu n=0, ghi “Snapshot không ghi nhận địa điểm khớp trong bán kính đã chọn”. Tên, ID, tọa độ và giá phòng lấy nguyên từ Hotel, POI và phiên bản lấy từ snapshot. Không gọi explainer Nearby.

## API công khai đề xuất

AISearchRequest, SearchFilters, AISearchResponse và NearbyPlace trong docs/contracts/openapi-public.yaml dùng additionalProperties=false. Client chỉ đọc vài khóa có thể bỏ qua dữ liệu mới nhưng validator theo schema cũ sẽ từ chối dù khóa mới được khai báo optional trong bản mới. tests/test_ai_search.py còn so chính xác tập khóa phòng. Thêm cờ request cũng vướng body_fields("prompt"); đổi thứ tự rooms ngầm ảnh hưởng caller. Endpoint riêng tốn thêm route, operation và fixture nhưng cho phép giữ nguyên payload và lỗi của searches, Nearby và các script nghiệm thu hiện hữu.

POST recommendations dùng lại AISearchRequest, cùng Content-Type và chính sách truy cập với searches. Ví dụ body:

```json
{"prompt":"Đà Nẵng, 2 người từ 10 đến 12/1/2027, ưu tiên gần cà phê trong 500 m"}
```

Ví dụ 200 dưới đây là fixture giả định Hotel chỉ trả đúng một phòng. ID, tọa độ, giá và bằng chứng địa lý lấy từ dữ liệu demo. Tất cả khóa trong ví dụ là bắt buộc, object đóng.

```json
{
  "filters":{"city":"Đà Nẵng","check_in":"2027-01-10","check_out":"2027-01-12","guests":2,"min_price_vnd":null,"max_price_vnd":null},
  "preferences":[{"target":"cafe","priority":"high"}],
  "radius_m":500,"unresolved":[],
  "needs_clarification":false,"clarification_fields":[],"availability_verified":true,
  "snapshot":{"origin":"osm_snapshot","snapshot_utc":"2026-12-14T21:21:21Z","attribution":"© OpenStreetMap contributors"},
  "recommendations":[{
    "hotel":{"id":"dc0fce16-dadf-50ae-9b82-16e04fccfd17","name":"Sunshine Hotel","latitude":16.054399,"longitude":108.234015},
    "rooms":[{"id":"7e2d3baf-3ece-5b1f-9299-fa87c3ff562f","hotel_id":"dc0fce16-dadf-50ae-9b82-16e04fccfd17","name":"Standard","capacity":2,"price_per_night_vnd":850000,"active":true}],
    "score":77.63,
    "evidence":[{"target":"cafe","count":10,"nearest":{"provider_id":"osm-snapshot-cafe-node-7090699270","name":"My Home Coffee","distance_m":186}}],
    "explanation":"Snapshot ghi nhận 10 quán cà phê trong 500 m. My Home Coffee gần nhất, cách khoảng 186 m theo đường chim bay."
  }]
}
```

radius_m trong response luôn là bán kính hiệu lực. rooms dùng Room hiện hành, ít nhất một phần tử mỗi nhóm. evidence có một mục cho mỗi target, count nguyên ≥0, distance_m nguyên làm tròn, score làm tròn hai chữ số. Nếu không chấm địa lý, snapshot=null, evidence=[] và giải thích thứ tự giá. Thiếu trường đặt phòng trả 200, needs_clarification=true, availability_verified=false, recommendations=[], snapshot=null. Tra cứu thành công hết phòng trả 200, availability_verified=true, recommendations=[], snapshot=null. Lỗi body 400/422 và Problem Details provider 429/502/503/504 theo Search. Lỗi Hotel/Booking hoặc snapshot cần thiết không đọc được trả 503, tuyệt đối không thay thế bằng danh sách rỗng thành công.

**Ngân sách.** Tách phần gửi request và phân loại lỗi trong LiveGeminiAdapter để hai phương thức dùng chung cơ chế. Mỗi prompt có một lần trích intent logic. Tối đa ba attempt, timeout từng attempt mặc định 5,5 s cắt theo thời gian còn lại, retry budget mặc định 9 s và trần cấu hình 10 s. Dùng đúng bộ phân loại tạm thời hiện tại, backoff 0,5 × 2^(attempt−1) s cộng jitter 0–0,25 s và chỉ ngủ nếu còn đủ ít nhất 1 s cho lượt sau. Dùng deadline live 13 s chung đến hết truy vấn Hotel và kiểm tra khi xếp hạng. Giữ request_id và log attempt đã khử dữ liệu nhạy cảm. Fake adapter riêng cho test/offline. Không tự chuyển live sang fake.

## Leaflet và frontend dự kiến

Frontend gửi prompt một lần, render danh sách theo thứ tự response, marker từ hotel.latitude/longitude và liên kết card–marker bằng UUID. Hiển thị điểm, phòng, giá theo đêm, thuộc tính chưa hiểu, thời điểm snapshot và attribution. Khi chọn card, vẽ vòng radius_m và dùng evidence cho số đếm, tên, khoảng cách. Có thể giữ lớp Nearby hiện hữu để khám phá các POI có tọa độ, đối chiếu bằng provider_id khi marker có mặt. Nếu nearest vắng trong 20 điểm Nearby, vẫn hiển thị bằng chứng dưới dạng chữ. Không suy tọa độ từ khoảng cách. Đổi bán kính trên preview chỉ đổi lớp khám phá; muốn đổi thứ hạng thì gửi yêu cầu mới. Render chuỗi qua textContent. Khi nhận clarification, hỏi lại trường thiếu và gửi prompt đủ ngữ cảnh. Phân biệt hết phòng với lỗi tạm thời.

## Kế hoạch kiểm thử và điều kiện nghiệm thu

| Tầng | Dữ liệu hoặc thao tác | Kết quả phải quan sát |
|---|---|---|
| Unit intent | Prompt ví dụ, “gần pub”, “yên tĩnh”, “10 phút đi bộ”, thiếu ngày trả | Sáu bộ lọc đúng, pub không khớp bar, hai cụm không đo được vào unresolved, thiếu ngày trả chỉ hỏi check_out nếu các trường khác đủ |
| Unit địa lý | Fixture ở tâm, đúng biên, ngoài biên, ID trùng, alias và không có kết quả | d=0 ở tâm, tính cả biên, bỏ điểm ngoài, không đếm hai lần, count=0 và nearest=null khi rỗng |
| Unit điểm | Một target high có q=1 và một normal q=0; hoán vị hotel/POI; hòa điểm và giá | 66,67 điểm, cùng thứ tự sau hoán vị, UUID phân định; danh sách sở thích rỗng cho score=null |
| Unit snapshot thật | Hai khách sạn trong ví dụ, cafe 500 m | Hanami 75/96,23 trước Sunshine 10/77,63; phát hiện lỗi dùng giới hạn 20 |
| Integration offline | Fake intent, Hotel/Booking fixture có phòng bị giữ trùng ngày, phòng quá giá, khách sạn hết phòng và khách sạn có hai phòng đạt | Chỉ nhóm phòng còn trống đúng khách/giá, trả khách sạn đạt đúng một lần; thiếu trường không có request Hotel; lỗi giữa trang trả 503 |
| Integration lỗi | Hỏng snapshot với target cafe, Hotel timeout, JSON Gemini có hotel_id, Gemini lỗi tạm thời rồi hồi phục | Lần lượt 503, 503, 502, 200. Số lần parse logic bằng một cho cả chín hotel; không có lần gọi AI giải thích |
| Contract | Validate request, success, clarification, rỗng và Problem Details theo schema mới và chạy validator cũ với ví dụ Search/Nearby | Fixture hợp lệ qua, khóa lạ bị bác; các ví dụ cũ và tập khóa Room cũ vẫn qua |
| Regression | Chạy lại ma trận từng nhóm trong W15-INTEGRATION-ACCEPTANCE.md cùng các ca mới; preview chọn khách sạn, đổi radius, hủy request cũ | 286 ca baseline duy nhất đạt cộng các ca mới; không nhân số ca chạy lặp; vòng tròn và marker đúng khách sạn |
| Live nghiệm thu sau triển khai | Qua gateway dùng prompt có ngày thử cố định, 2 khách, cafe 500 m; đối chiếu từng room với catalog cùng bộ lọc trên dữ liệu ổn định, tính lại từ snapshot | Ít nhất một 200 có bằng chứng khớp mới xác nhận đường thành công; mỗi lỗi provider có mã và log đúng, ≤3 attempt và trong deadline. Nếu mọi lượt đều lỗi, ghi nhận chưa xác minh thành công live. Không đặt SLA từ tỷ lệ 4/5 |
| UI | Chọn Sunshine trong fixture, rồi thử lỗi 503 và fixture hết phòng | Marker đúng tọa độ, hiển thị 10 quán và 186 m, thông báo lỗi khác trạng thái không có phòng |

Đủ điều kiện triển khai khi hợp đồng cũ qua hồi quy, mọi phòng truy được về kết quả xác minh, điểm và bằng chứng tái lập được, kết quả offline và live ghi riêng với phiên bản snapshot, model, mã HTTP và số attempt. Phạm vi chỉ là ảnh chụp địa lý một vùng, tọa độ đại diện có thể lệch lối vào thực, mật độ OSM không đều, dữ liệu POI và tồn phòng có tuổi khác nhau. Thiếu đường đi, chất lượng dịch vụ và đánh giá cá nhân nên lời giải thích chỉ mô tả tiêu chí đã đo.

## Danh sách tệp cho giai đoạn triển khai

- Trong services/ai-service/app, bổ sung services/recommendation_service.py (intent, nhóm ứng viên, điểm và mẫu), prompts/recommendation-system-prompt.txt; mở rộng ports.py, adapters/gemini_live.py và adapters/gemini_fake.py cho parse intent; dùng geo.py cho khoảng cách.
- Mở rộng adapters/places_snapshot.py với phép đọc bằng chứng đầy đủ và cache phiên bản; mở rộng clients/hotel_client.py cho phân trang; tái sử dụng validator trong services/search_service.py. Đăng ký endpoint và xử lý lỗi tại api/routes.py.
- Cập nhật docs/contracts/openapi-public.yaml, docs/contracts/examples và docs/contracts/validate_contracts.py cho operation mới. Mở rộng regex trong gateway/nginx.conf (hiện chỉ chuyển ai/searches và nearby-places tới AI). Proxy scripts/geo_preview.py hiện chỉ có do_GET, cần thêm do_POST giới hạn đúng đường dẫn recommendation để preview gửi prompt cùng origin. Cập nhật scripts/geo_preview.html để đọc danh sách.
- Thêm tests/test_ai_recommendations.py và ca gateway/Booking trong tests/test_search_nearby_api.py. Giữ các ca Search/Nearby hiện hữu làm đối chứng. Không cần migration hoặc dịch vụ dữ liệu mới.

