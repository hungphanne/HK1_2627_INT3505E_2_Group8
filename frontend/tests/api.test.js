import test from 'node:test';import assert from 'node:assert/strict';import {bookingCategory,canReviewBooking,hotelDate,api,query,list,ApiError,defaultFilters,validDates} from '../src/api.js';
test('filters omit null and empty while preserving zero',()=>{const p=new URLSearchParams(query({city:'Đà Nẵng',min_price_vnd:0,max_price_vnd:null,blank:''}));assert.equal(p.get('city'),'Đà Nẵng');assert.equal(p.get('min_price_vnd'),'0');assert.equal(p.has('max_price_vnd'),false);assert.equal(p.has('blank'),false)});
test('default stay dates and invalid ranges',()=>{const f=defaultFilters();assert.ok(validDates(f));assert.equal(validDates({...f,check_out:f.check_in}),false);assert.equal(validDates({...f,guests:0}),false)});
test('booking request contains bearer and idempotency key',async()=>{const orig=globalThis.fetch;try{globalThis.fetch=async(url,o)=>{assert.equal(url,'/api/v1/bookings');assert.equal(o.method,'POST');assert.equal(o.headers.Authorization,'Bearer test-token');assert.equal(o.headers['Idempotency-Key'],'key-1');assert.deepEqual(JSON.parse(o.body),{room_id:'r',guests:2});return new Response('{"id":"b"}',{status:201})};assert.equal((await api('/bookings',{method:'POST',body:{room_id:'r',guests:2},token:'test-token',headers:{'Idempotency-Key':'key-1'}})).id,'b')}finally{globalThis.fetch=orig}});
test('problem details preserve error status and request id',async()=>{const orig=globalThis.fetch;try{globalThis.fetch=async()=>new Response('{"detail":"Conflict","code":"BOOKING_CONFLICT","request_id":"abc"}',{status:409});await assert.rejects(api('/bookings'),e=>e instanceof ApiError&&e.status===409&&e.requestId==='abc')}finally{globalThis.fetch=orig}});
test('pagination loads all pages',async()=>{const orig=globalThis.fetch;try{globalThis.fetch=async(url)=>{const p=Number(new URL('http://local'+url).searchParams.get('page'));return new Response(JSON.stringify({data:[p],pagination:{total_pages:3}}))};assert.deepEqual(await list('/hotels'),[1,2,3])}finally{globalThis.fetch=orig}});

test('booking category uses the hotel timezone and checkout boundary', () => {
  const today = hotelDate(new Date('2026-12-14T17:00:00Z'));
  const booking = {id: 'b', status: 'confirmed', check_in: '2026-12-14', check_out: '2026-12-15'};
  assert.equal(today, '2026-12-15');
  assert.equal(bookingCategory(booking, today), 'past');
  assert.equal(bookingCategory({...booking, check_out: '2026-12-16'}, today), 'active');
  assert.equal(bookingCategory({...booking, check_in: '2026-12-16', check_out: '2026-12-17'}, today), 'upcoming');
  assert.equal(bookingCategory({...booking, status: 'cancelled'}, today), 'cancelled');
  assert.equal(canReviewBooking(booking, [], today), true);
  assert.equal(canReviewBooking(booking, [{booking_id: 'b', moderation_status: 'rejected'}], today), false);
  assert.equal(canReviewBooking(booking, null, today), false);
  assert.equal(canReviewBooking({...booking, status: 'cancelled'}, [], today), false);
});
