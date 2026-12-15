export class ApiError extends Error {constructor(status,body){super(body?.detail||body?.title||`HTTP ${status}`);this.status=status;this.code=body?.code;this.requestId=body?.request_id;}}
export async function api(path,{method='GET',body,token,headers={},signal}={}){const r=await fetch('/api/v1'+path,{method,headers:{Accept:'application/json',...(body!==undefined?{'Content-Type':'application/json'}:{}),...(token?{Authorization:`Bearer ${token}`} : {}),...headers},body:body===undefined?undefined:JSON.stringify(body),signal});let data;try{data=await r.json()}catch{data=null}if(!r.ok)throw new ApiError(r.status,data);if(data===null)throw new Error('Phản hồi API không hợp lệ');return data;}
export const query=(obj)=>{const p=new URLSearchParams();Object.entries(obj||{}).forEach(([k,v])=>{if(v!==null&&v!==undefined&&v!=='')p.set(k,String(v))});return '?'+p.toString()};
export async function list(path,params={},options={}){let page=1,rows=[];do{const r=await api(path+query({...params,page,per_page:100}),options);rows.push(...r.data);if(page>=r.pagination.total_pages)return rows;page++}while(page<=100);throw new Error('Danh sách vượt giới hạn tải; hãy thu hẹp tìm kiếm.');}
export const money=n=>new Intl.NumberFormat('vi-VN',{style:'currency',currency:'VND'}).format(n);
export const day=n=>{const d=new Date();d.setDate(d.getDate()+n);return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`};
export const defaultFilters=()=>({city:'Đà Nẵng',check_in:day(3),check_out:day(5),guests:2,max_price_vnd:''});
export const validDates=f=>f.check_in&&f.check_out&&f.check_in>=day(0)&&f.check_out>f.check_in&&Number.isInteger(Number(f.guests))&&Number(f.guests)>=1;
export const labels={cafe:'Cà phê',restaurant:'Nhà hàng',bar:'Bar',pub:'Pub',nightclub:'Hộp đêm',nightlife:'Vui chơi về đêm',attraction:'Tham quan',park:'Công viên',transport:'Giao thông',food:'Ăn uống',entertainment:'Giải trí',city:'Thành phố',check_in:'Ngày nhận phòng',check_out:'Ngày trả phòng',guests:'Số khách'};

export function hotelDate(now = new Date()) {
  const parts = new Intl.DateTimeFormat('en', {
    timeZone: 'Asia/Ho_Chi_Minh', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(now);
  const fields = Object.fromEntries(parts.map(({type, value}) => [type, value]));
  return [fields.year, fields.month, fields.day].join('-');
}

export function bookingCategory(booking, today = hotelDate()) {
  if (booking.status === 'cancelled') return 'cancelled';
  if (booking.check_out <= today) return 'past';
  return booking.check_in > today ? 'upcoming' : 'active';
}

export function canReviewBooking(booking, reviews, today) {
  return booking.status === 'confirmed' && bookingCategory(booking, today) === 'past'
    && reviews !== null && !reviews.some(review => review.booking_id === booking.id);
}
