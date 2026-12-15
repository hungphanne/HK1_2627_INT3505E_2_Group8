# BOOKING-001 — Khóa theo phòng khi tạo booking

Ngày 15/12/2026 · project · HEAD gốc `3aba9e168e4300c3f710efef79f593731606b2fc`. Thay đổi trong working tree, chưa commit.

## Kết quả và giới hạn

| Nguồn | Cùng user | 10 user khác nhau | HTTP 500 trong probe |
|---|---|---|---|
| Sự cố do người yêu cầu cung cấp | Chưa nêu phân nhóm | Chưa nêu phân nhóm | 9/10, còn lại 1×201, log PostgreSQL báo deadlock |
| Trước sửa tại máy này | 3 lượt đều 1×201 + 9×409 | 3 lượt đều 1×201 + 9×409 | 0/60 |
| Sau sửa tại máy này | 3 lượt đều 1×201 + 9×409 | 3 lượt đều 1×201 + 9×409 | 0/60 |

Tất cả 409 trong probe đều là `BOOKING_OVERLAP`. Mỗi lượt dùng Barrier(10), 10 khóa khác nhau, cùng phòng và kỳ ở trong lượt, tài khoản mới và kỳ ở riêng giữa các lượt. Số liệu loại trừ replay và hủy dọn ca. **Chưa tái hiện deadlock gốc ở baseline cục bộ**. Thứ tự chạy thực tế sau barrier phụ thuộc scheduler và thời gian lấy snapshot. Phép đo trực tiếp bên dưới cho thấy thay đổi khóa dù hai mẫu HTTP trùng kết quả. Không suy rộng thành bảo đảm loại bỏ mọi deadlock.

## Luồng ghi và phạm vi diff

- `services/booking-service/app/api/routes.py::create_booking` thêm hằng ROOM_LOCK_NAMESPACE và một lệnh SQL. Khóa ban đầu vẫn là một bigint từ hashtextextended của user, route và key. Replay hoặc lỗi dùng lại key kết thúc trước khóa phòng. Mọi lệnh tạo mới lấy khóa idempotency trước, rồi kiểm tra ngày, gọi room_snapshot, kiểm tra active, capacity và total. Chỉ sau đó lấy khóa phòng ngay trước add/flush, tránh cả gọi mạng và rủi ro autoflush khi đang chờ.
- Khóa phòng dùng cặp int (0x424F4F4B tương ứng BOOK, hashtext của UUID chuẩn hóa bởi `services/shared/validation.py::resource_id`). PostgreSQL tách không gian khóa hai int khỏi khóa một bigint. Không đưa user/key/ngày vào khóa nên mọi khoảng giao nhau của cùng phòng đi qua cùng điểm tuần tự. Hai UUID khác nhau có thể trùng hash 32 bit và phải chờ nhau, vẫn xét đúng phòng tại constraint. Hai kỳ không giao nhau cùng phòng cũng chờ ngắn ở đoạn ghi và đều có thể thành công.
- Trong cùng `db.session.begin()`, flush booking, lưu phản hồi idempotency và `append_event` rồi commit hoặc rollback tự nhả cả hai khóa. Giữ `docs/data-design/001_initial.sql::no_overlapping_confirmed_booking` làm kiểm tra cuối cho khoảng [nhận, trả). Chỉ IntegrityError SQLSTATE 23P01 đúng tên constraint này đi vào nhánh BOOKING_OVERLAP. Không bắt thêm OperationalError. Không đổi API, schema, transaction hay outbox.
- `cancel_booking` gọi `owned_booking(lock=True)` lấy FOR UPDATE trên đơn sở hữu, chuyển sang cancelled và ghi sự kiện cùng transaction. Không lấy khóa idempotency hay phòng theo thứ tự ngược. `availability`, `get_booking`, `list_bookings` chỉ đọc booking. Không cần sửa các hàm này.
- `tests/test_core_api.py::test_booking_contention` kiểm kết quả từng request, replay cùng body/header, số bản ghi theo toàn bộ user tham gia trước hủy và schema event của đơn thắng. Cho phép helper đọc 500 để chẩn đoán, điều kiện cuối bắt buộc đủ 1×201 và 9×409. `test_concurrent_independent_bookings` kiểm hai kỳ kề nhau cùng phòng và hai phòng cùng kỳ bằng hai cặp request song song, yêu cầu bốn HTTP 201. Test xác minh khả năng đặt thành công, không đo throughput.

## Evidence thực thi

Core chạy trên `hotelgenie-phase2-b001-7f43` cổng 18167, consumer chạy trên `hotelgenie-phase2-consumer-b001-7f43` cổng 18168, PostgreSQL/Redis của consumer bind loopback 18169/18170. Dùng env sinh riêng, không bật relay trong core. Đã stop đúng hai project sau kiểm tra, giữ volume. `docker compose ls` cuối phiên ghi nhận `hotelgenie-w15-perf running(8)`. Không thao tác DB development hoặc Performance.

Baseline `.venv/b001-before.log` kết thúc `6 passed, 17 deselected in 12.28s`. Trích trực tiếp từ `.venv/b001-core.log` và `.venv/b001-consumer.log` sau sửa (log cục bộ, không đưa vào Git).

```text
Concurrent PostgreSQL requests: statuses=[201, 409], bookings=1, keys=1
Concurrent PostgreSQL requests: statuses=[201, 201], bookings=1, keys=1
users=1 round=1 statuses=[409, 201, 409, 409, 409, 409, 409, 409, 409, 409]
bookings|keys|events=1|1|1
users=10 round=1 statuses=[409, 409, 409, 201, 409, 409, 409, 409, 409, 409]
bookings|keys|events=1|1|1
users=1 round=2 statuses=[409, 409, 409, 409, 409, 409, 409, 409, 409, 201]
bookings|keys|events=1|1|1
users=10 round=2 statuses=[409, 409, 201, 409, 409, 409, 409, 409, 409, 409]
bookings|keys|events=1|1|1
users=1 round=3 statuses=[409, 409, 409, 409, 409, 409, 201, 409, 409, 409]
bookings|keys|events=1|1|1
users=10 round=3 statuses=[409, 409, 409, 201, 409, 409, 409, 409, 409, 409]
bookings|keys|events=1|1|1
Injected outbox insert failure: bookings=0, keys=0, outbox=0 after rollback
23 passed in 58.37s
14 passed in 14.33s
```

**37 test qua, không skip**. Trong core, `test_postgresql_concurrent_booking` kiểm hai request cùng khóa chỉ tạo một đơn. `test_transaction_rolls_back_if_outbox_fails` cố ý làm INSERT outbox lỗi, nhận 500 đúng dự kiến, kiểm 0 booking, 0 key, 0 event, rồi thử lại thành công. HTTP 500 này nằm ngoài probe tranh phòng. PostgreSQL project core có 0 dòng “deadlock detected” trong toàn phiên.

### Đối chiếu khóa ngay trước INSERT

Dùng trigger quan sát tạm trong DB core cô lập khi chạy riêng `-k concurrent_independent_bookings` trên hai phiên bản. Trigger chỉ ghi log và trả NEW. Trước sửa 1 test qua 1,24 giây, sau sửa 1 test qua 1,23 giây. Trích log PostgreSQL UTC ngày 15/12/2026.

```text
08:47:48.358 [84]  B001 room_lock=f
08:47:48.382 [208] B001 room_lock=f
08:47:48.407 [210] B001 room_lock=f
08:47:48.408 [209] B001 room_lock=f
08:48:14.779 [455] B001 room_lock=t
08:48:14.792 [463] B001 room_lock=t
08:48:14.812 [455] B001 room_lock=t
08:48:14.835 [463] B001 room_lock=t
```

Trước sửa 0/4 có khóa, sau sửa 4/4 có khóa đúng phòng trong backend đang INSERT. Đã gỡ trigger và hàm trước khi chạy toàn bộ core. SQL đối chiếu dùng riêng cho lần đo này.

```powershell
@'
CREATE FUNCTION booking.b001_probe() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE LOG 'B001 room_lock=%', EXISTS (SELECT FROM pg_locks WHERE pid=pg_backend_pid() AND locktype='advisory' AND classid=1112493899 AND objid=hashtext(NEW.room_id::text)::oid AND objsubid=2 AND granted AND mode='ExclusiveLock');
 RETURN NEW;
END $$;
CREATE TRIGGER b001_probe BEFORE INSERT ON booking.bookings FOR EACH ROW EXECUTE FUNCTION booking.b001_probe();
'@ | docker @dc exec -T postgres psql -X -v ON_ERROR_STOP=1 -U postgres -d hotelgenie
# Chạy ca riêng, đọc log, rồi gỡ hai đối tượng đo trước regression.
python -B -m pytest -p no:cacheprovider -q -s --tb=short tests/test_core_api.py -k concurrent_independent_bookings
docker @dc logs postgres | Select-String 'B001 room_lock='
docker @dc exec -T postgres psql -X -v ON_ERROR_STOP=1 -U postgres -d hotelgenie -c 'DROP TRIGGER b001_probe ON booking.bookings; DROP FUNCTION booking.b001_probe();'
```

## Lệnh regression (PowerShell tại thư mục gốc)

Dùng Python có dependencies `tests/phase2-requirements.txt`, ở máy chạy có sẵn hai thư mục package bên dưới. Đây là tên và cổng thực tế đã dùng. **Khi chạy lại hãy đổi hậu tố 7f43 thành mã mới ở cả tên project và env**, kiểm tra cổng trống. Các project cũ vẫn giữ dữ liệu, script tạo env từ chối ghi đè. Chạy từng khối trong shell riêng. Không cần trigger để chạy regression.

### Core

```powershell
$env:HOTELGENIE_TEST_PROJECT='hotelgenie-phase2-b001-7f43'
$env:HOTELGENIE_TEST_ENV='.env.phase2-b001-7f43'
$env:HOTELGENIE_TEST_GATEWAY='http://127.0.0.1:18167'
$env:PYTHONPATH='.venv/phase2-packages;.venv/relay-packages'
$dc=@('compose','--env-file',$env:HOTELGENIE_TEST_ENV,'-p',$env:HOTELGENIE_TEST_PROJECT)

python scripts/init_local_env.py --output $env:HOTELGENIE_TEST_ENV --gateway-port 18167
docker @dc up --build -d --wait --wait-timeout 150
python -B -m pytest -p no:cacheprovider -q -s --tb=short tests/test_core_api.py *> .venv/b001-core.log
Get-Content .venv/b001-core.log -Tail 12
docker @dc logs postgres | Select-String 'deadlock detected'
docker @dc stop -t 2
```

Trong lần audit lỗi, sau khi dựng stack với handler gốc và test mới, đã chạy riêng baseline trước khi thay handler. Sau đó build lại booking-service, restart gateway để cập nhật địa chỉ upstream và chạy core như trên. Các lệnh tương ứng giữa bước up và pytest toàn bộ là

```powershell
python -B -m pytest -p no:cacheprovider -q -s --tb=short tests/test_core_api.py -k booking_contention *> .venv/b001-before.log
# Sau khi áp dụng diff handler
docker @dc up --build -d --no-deps --wait booking-service
docker @dc restart gateway
```

### Booking Consumer

```powershell
$env:HOTELGENIE_TEST_PROJECT='hotelgenie-phase2-consumer-b001-7f43'
$env:HOTELGENIE_TEST_ENV='.env.phase2-consumer-b001-7f43'
$env:HOTELGENIE_TEST_GATEWAY='http://127.0.0.1:18168'
$env:PYTHONPATH='.venv/phase2-packages;.venv/relay-packages'
$dc=@('compose','--env-file',$env:HOTELGENIE_TEST_ENV,'-p',$env:HOTELGENIE_TEST_PROJECT)
$env:COMPOSE_FILE='compose.yaml;tests/compose.outbox-relay.yaml'
$env:HOTELGENIE_TEST_PG_PORT='18169'
$env:HOTELGENIE_TEST_REDIS_PORT='18170'

python scripts/init_local_env.py --output $env:HOTELGENIE_TEST_ENV --gateway-port 18168
docker @dc up --build -d --wait --wait-timeout 150
docker @dc --profile relay --profile consumer build booking-relay booking-consumer
python -B -m pytest -p no:cacheprovider -q --tb=short tests/test_booking_consumer.py *> .venv/b001-consumer.log
Get-Content .venv/b001-consumer.log -Tail 10
docker @dc --profile relay --profile consumer stop -t 2
```

## Diff đầy đủ của mã và test

```diff
diff --git a/services/booking-service/app/api/routes.py b/services/booking-service/app/api/routes.py
index 199a710..e1dfb7d 100644
--- a/services/booking-service/app/api/routes.py
+++ b/services/booking-service/app/api/routes.py
@@ -15,6 +15,7 @@ from shared.validation import (
 )
 
 BOOKING_PATH = "/api/v1/bookings"
+ROOM_LOCK_NAMESPACE = 0x424F4F4B  # "BOOK" in PostgreSQL's two-int advisory lock space.
 SCHEMA_DIR = Path(__file__).resolve().parents[2] / "event_schemas"
 if not SCHEMA_DIR.is_dir():
     SCHEMA_DIR = Path(__file__).resolve().parents[4] / "docs" / "contracts" / "events"
@@ -101,6 +102,8 @@ def create_booking():
 
             booking = booking_type(user_id=g.user_id, room_id=room_id, check_in=start, check_out=end,
                                    guests=guests, price_per_night_vnd=price, total_price_vnd=total)
+            # Lock order: idempotency, then room. Serialize competing GiST inserts until commit/rollback.
+            session.execute(select(func.pg_advisory_xact_lock(ROOM_LOCK_NAMESPACE, func.hashtext(str(room_id)))))
             session.add(booking)
             session.flush()
             result = booking_json(booking)
diff --git a/tests/test_core_api.py b/tests/test_core_api.py
index 59e789b..f6a2aa9 100644
--- a/tests/test_core_api.py
+++ b/tests/test_core_api.py
@@ -436,6 +436,62 @@ def test_postgresql_concurrent_booking(catalog, account, same_key):
     http("PATCH", f"{BOOKINGS}/{created['id']}", body=PATCH, token=token)
 
 
+@pytest.mark.parametrize("users", [1, 10])
+@pytest.mark.parametrize("round_no", range(1, 4))
+def test_booking_contention(catalog, users, round_no):
+    _, room = catalog
+    body = stay(room, offset=100 + 10 * users + 3 * round_no)
+    accounts = []
+    for _ in range(users):
+        data = new_account()
+        _, user, _ = http("POST", REGISTER, 201, data)
+        accounts.append((UUID(user["id"]), login(data)))
+    keys = [str(uuid4()) for _ in range(10)]
+    gate = Barrier(10)
+
+    def book(i):
+        gate.wait(timeout=5)
+        return http("POST", BOOKINGS, (201, 409, 500), body, accounts[i % users][1], keys[i])
+
+    with ThreadPoolExecutor(max_workers=10) as pool:
+        results = list(pool.map(book, range(10)))
+    statuses = [status for status, _, _ in results]
+    print(f"users={users} round={round_no} statuses={statuses}")
+    assert statuses.count(201) == 1
+    winner = statuses.index(201)
+    created = results[winner][1]
+    token = accounts[winner % users][1]
+    _, replay, headers = http("POST", BOOKINGS, 201, body, token, keys[winner])
+    assert replay == created and headers.get("Idempotent-Replayed") == "true"
+    ids = ",".join(f"'{uid}'" for uid, _ in accounts)
+    counts = sql(f"""
+        SELECT (SELECT count(*) FROM booking.bookings WHERE user_id IN ({ids})),
+               (SELECT count(*) FROM booking.idempotency_keys WHERE user_id IN ({ids})),
+               (SELECT count(*) FROM booking.outbox WHERE payload->>'user_id' IN ({ids}));
+    """)
+    print(f"bookings|keys|events={counts}")
+    assert counts == "1|1|1"
+    check_events(created["id"], ["booking.created"])
+    http("PATCH", f"{BOOKINGS}/{created['id']}", body=PATCH, token=token)
+    assert statuses.count(409) == 9
+    assert all(result["code"] == "BOOKING_OVERLAP" for status, result, _ in results if status == 409)
+
+
+def test_concurrent_independent_bookings(catalog, account):
+    hotel, room = catalog
+    _, token = account
+    _, rooms, _ = http("GET", f"{HOTELS}/{hotel['id']}/rooms?guests=2")
+    other = next(item for item in rooms["data"] if item["id"] != room["id"])
+
+    def book(target, offset):
+        return http("POST", BOOKINGS, 201, stay(target, offset), token, str(uuid4()))[1]
+
+    adjacent = pair(lambda: book(room, 60), lambda: book(room, 62))
+    separate = pair(lambda: book(room, 70), lambda: book(other, 70))
+    for created in (*adjacent, *separate):
+        http("PATCH", f"{BOOKINGS}/{created['id']}", body=PATCH, token=token)
+
+
 def test_transaction_rolls_back_if_outbox_fails(catalog, account):
     _, room = catalog
     user, token = account
```
