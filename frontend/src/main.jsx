import React,{useState,useEffect,useRef,createContext,useContext} from 'react';import {createRoot} from 'react-dom/client';import {BrowserRouter,Routes,Route,Link,useNavigate,useLocation,useParams} from 'react-router-dom';import {Sparkles,MapPin,ArrowRight,ArrowLeft,Search,CalendarDays,Users,Coffee,Utensils,Compass,Trees,Hotel,Menu,X,Check,LogOut,Map as MapIcon,ShieldCheck,AlertCircle,LoaderCircle,ChevronRight} from 'lucide-react';import {bookingCategory, canReviewBooking, hotelDate, api,list,query,money,day,defaultFilters,validDates,labels} from './api';import HotelMap from './Map';import './style.css';
const Auth=createContext(null);const useAuth=()=>useContext(Auth);const empty=[];const formatDate=x=>x?x.split('-').reverse().join('/'):'—';const samplePrompt=()=>`Tìm khách sạn ở Đà Nẵng cho 2 người từ ${formatDate(day(3))} đến ${formatDate(day(5))}, ưu tiên cà phê trong 500 m.`;
function Notice({error}){return error?<div className="notice" role="alert"><AlertCircle size={19}/><div>{error.message||error}{error.requestId&&<small>Mã yêu cầu: {error.requestId}</small>}</div></div>:null}function Loading(){return <div className="loading" role="status"><LoaderCircle className="spin"/> Đang tải dữ liệu…</div>}function Empty({children}){return <div className="empty"><Compass size={30}/><p>{children}</p></div>}
function Brand(){return <Link className="brand" to="/"><span className="brand-icon"><Hotel size={23}/><Sparkles size={14}/></span><span>Hotel<span>Genie</span><small>STAY CURIOUS</small></span></Link>}
function Shell(){const [token,setToken]=useState(null),[user,setUser]=useState(null),[mobile,setMobile]=useState(false);const location=useLocation();useEffect(()=>{setMobile(false);window.scrollTo(0,0)},[location.pathname]);const auth={token,user,login:async(email,password)=>{const t=await api('/auth/token',{method:'POST',body:{email,password}});const u=await api('/users/me',{token:t.access_token});setToken(t.access_token);setUser(u)},logout:()=>{setToken(null);setUser(null)}};return <Auth.Provider value={auth}><header className="nav"><div className="nav-inner"><Brand/><button className="mobile-toggle icon-btn" onClick={()=>setMobile(!mobile)} aria-label="Menu">{mobile?<X/>:<Menu/>}</button><nav className={mobile?'open':''}><Link to="/discover">Khám phá</Link><Link to="/bookings">Đặt phòng của tôi</Link>{user?<><span className="user-name">{user.full_name}</span><button className="btn outline" onClick={auth.logout}><LogOut size={16}/> Thoát</button></>:<Link className="btn primary" to="/login">Đăng nhập <ArrowRight size={16}/></Link>}</nav></div></header><main><Routes><Route path="/" element={<Home/>}/><Route path="/discover" element={<Discover/>}/><Route path="/hotels/:id" element={<Detail/>}/><Route path="/login" element={<Login/>}/><Route path="/bookings" element={<Bookings/>}/><Route path="*" element={<Empty>Không tìm thấy trang. <Link to="/">Về trang chủ</Link></Empty>}/></Routes></main><footer><div><Brand/><p>Khám phá Đà Nẵng theo cách của bạn.</p></div><div><strong>HotelGenie · Dự án SOA</strong><p>Giá và tồn phòng mô phỏng. Dữ liệu địa lý © OpenStreetMap contributors.</p><p>Không phải dịch vụ đặt phòng thương mại.</p></div></footer></Auth.Provider>}
function Home(){const nav=useNavigate(),[prompt,setPrompt]=useState(''),[mode,setMode]=useState('ai'),[filters,setFilters]=useState(defaultFilters);return <><section className="hero"><div className="hero-art" aria-hidden="true"><svg viewBox="0 0 620 460" preserveAspectRatio="xMidYMid slice"><defs><linearGradient id="sky" x2="0" y2="1"><stop stopColor="#efd7ae"/><stop offset="1" stopColor="#f9efdb"/></linearGradient></defs><rect width="620" height="460" fill="url(#sky)"/><circle cx="432" cy="112" r="57" fill="#d7a66a"/><path d="M0 250 L117 125 200 212 300 100 480 250Z" fill="#668c83"/><path d="M0 270 Q130 180 270 270 T620 218 V460 H0Z" fill="#9cbbb0"/><path d="M0 310 Q190 250 350 316 T620 285 V460 H0Z" fill="#477d77"/><path d="M0 382 Q180 300 350 370 T620 346 V460 H0Z" fill="#235d56"/><path d="M0 417 Q180 350 380 426 T620 385 V460 H0Z" fill="#e6c59b"/><g stroke="#fff" strokeWidth="2" fill="none" opacity=".6"><path d="M25 336 Q120 308 235 335"/><path d="M333 354 Q440 384 550 342"/><path d="M75 389 Q160 363 240 384"/></g><g fill="#164e46"><rect x="78" y="202" width="67" height="93" rx="2"/><path d="M65 204 L111 169 158 204Z"/><rect x="152" y="231" width="45" height="67"/><path d="M143 233 L175 206 206 233Z"/></g><g fill="#f0d6ae"><rect x="91" y="223" width="12" height="16"/><rect x="119" y="223" width="12" height="16"/><rect x="105" y="258" width="15" height="37"/><rect x="166" y="247" width="14" height="18"/></g></svg><span className="art-tag"><MapPin size={16}/> ĐÀ NẴNG, VIỆT NAM</span><small>Minh họa điểm đến</small></div><div className="hero-copy"><div className="eyebrow"><span/> YOUR STAY, YOUR STORY</div><h1>Ở nơi phù hợp<br/>với <em>chính bạn.</em></h1><p>Khám phá nơi lưu trú theo sở thích, không chỉ theo giá. HotelGenie kết hợp AI và dữ liệu bản đồ để chuyến đi mang dấu ấn riêng.</p><div className="hero-meta"><ShieldCheck size={18}/> Đề xuất có dữ liệu kiểm chứng</div></div></section><section className="search-dock"><div className="tabs"><button className={mode==='ai'?'active':''} onClick={()=>setMode('ai')}><Sparkles size={17}/> Tìm bằng AI</button><button className={mode==='manual'?'active':''} onClick={()=>setMode('manual')}><Search size={17}/> Tìm thông thường</button></div>{mode==='ai'?<form onSubmit={e=>{e.preventDefault();nav('/discover',{state:{prompt,mode:'ai'}})}}><label htmlFor="home-prompt">Bạn muốn một chuyến đi như thế nào?</label><div className="prompt-row"><textarea id="home-prompt" required maxLength={1000} value={prompt} onChange={e=>setPrompt(e.target.value)} placeholder={samplePrompt()}/><button className="btn primary"><Sparkles size={18}/> Khám phá <ArrowRight size={17}/></button></div><button type="button" className="text-btn" onClick={()=>setPrompt(samplePrompt())}>Thử câu mẫu ↗</button></form>:<ManualForm filters={filters} setFilters={setFilters} onSubmit={()=>nav('/discover',{state:{filters,mode:'manual'}})}/>}</section><section className="section"><div className="section-title"><div><div className="eyebrow">TRAVEL YOUR WAY</div><h2>Đi theo sở thích.</h2><p>Tìm một nơi ở gần những điều bạn yêu thích.</p></div><Link to="/discover" className="text-btn">Khám phá tất cả <ArrowRight size={16}/></Link></div><div className="interest-grid">{[{name:'Cà phê',desc:'Những buổi sáng chậm rãi',icon:Coffee,word:'cà phê',tone:'coffee'},{name:'Ẩm thực',desc:'Hương vị của địa phương',icon:Utensils,word:'nhà hàng',tone:'food'},{name:'Tham quan',desc:'Một góc nhìn mới mỗi ngày',icon:Compass,word:'điểm tham quan',tone:'culture'},{name:'Thiên nhiên',desc:'Không gian xanh để thư giãn',icon:Trees,word:'công viên',tone:'park'}].map(({name,desc,icon:Icon,word,tone})=><button key={word} className={'interest '+tone} onClick={()=>nav('/discover',{state:{mode:'ai',prompt:samplePrompt().replace('cà phê',word)}})}><span className="interest-icon"><Icon size={32}/></span><strong>{name}</strong><small>{desc}</small><ArrowRight size={18}/></button>)}</div></section><section className="section how"><div className="eyebrow">SMARTER DISCOVERY</div><h2>Từ ý tưởng đến nơi lưu trú.</h2><div className="steps">{[['01','Kể về chuyến đi','AI hiểu ngày, ngân sách và sở thích.'],['02','Khám phá đề xuất','Dữ liệu phòng và địa điểm giúp xếp hạng.'],['03','Chọn nơi của bạn','Xem bản đồ và đặt phòng trong một luồng.']].map(([n,t,d])=><div key={n}><span>{n}</span><h3>{t}</h3><p>{d}</p></div>)}</div></section></>}
function ManualForm({filters,setFilters,onSubmit,busy}){const [error,setError]=useState('');const change=(k,v)=>setFilters(f=>({...f,[k]:v}));return <form onSubmit={e=>{e.preventDefault();if(!validDates(filters)){setError('Vui lòng chọn ngày nhận phòng hợp lệ và ngày trả phòng sau ngày nhận.');return}setError('');onSubmit()}}><div className="manual-grid"><label>Điểm đến<input required value={filters.city??''} onChange={e=>change('city',e.target.value)}/></label><label>Nhận phòng<input required type="date" min={day(0)} value={filters.check_in??''} onChange={e=>change('check_in',e.target.value)}/></label><label>Trả phòng<input required type="date" min={filters.check_in||day(1)} value={filters.check_out??''} onChange={e=>change('check_out',e.target.value)}/></label><label>Khách<input type="number" required min="1" value={filters.guests} onChange={e=>change('guests',Number(e.target.value))}/></label><label>Ngân sách/đêm<input type="number" min="0" placeholder="Không giới hạn" value={filters.max_price_vnd??''} onChange={e=>change('max_price_vnd',e.target.value)}/></label><button className="btn primary" disabled={busy}><Search size={17}/> Tìm phòng</button></div><Notice error={error}/></form>}
function Discover(){const loc=useLocation(),nav=useNavigate(),initial=loc.state||{};const [mode,setMode]=useState(initial.mode||'ai'),[prompt,setPrompt]=useState(initial.prompt||samplePrompt()),[filters,setFilters]=useState(initial.filters||defaultFilters),[result,setResult]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(null),[selected,setSelected]=useState(null),[mapOpen,setMapOpen]=useState(true);const seq=useRef(0);const active=useRef(null);async function run(kind=mode,p=prompt,f=filters){const id=++seq.current;active.current?.abort();const controller=new AbortController();active.current=controller;setBusy(true);setError(null);setResult(null);setSelected(null);try{let r;if(kind==='ai'){r=await api('/ai/recommendations',{method:'POST',body:{prompt:p},signal:controller.signal})}else{if(!validDates(f))throw new Error('Ngày lưu trú không hợp lệ.');const hotels=await list('/hotels',f,{signal:controller.signal});const rows=await Promise.all(hotels.map(async h=>({hotel:h,rooms:await list(`/hotels/${h.id}/rooms`,Object.fromEntries(Object.entries(f).filter(([k])=>k!=='city')),{signal:controller.signal}),score:null,evidence:[]})));r={filters:f,recommendations:rows.filter(x=>x.rooms.length),availability_verified:true,preferences:[],unresolved:[]}}if(id!==seq.current)return;setResult(r);setSelected(r.recommendations[0]?.hotel.id||null);if(kind==='ai'&&!r.needs_clarification)setFilters({...r.filters,max_price_vnd:r.filters.max_price_vnd??''})}catch(e){if(id===seq.current&&!controller.signal.aborted)setError(e)}finally{if(id===seq.current)setBusy(false)}}useEffect(()=>{if(initial.mode)run(initial.mode,initial.prompt,initial.filters);return()=>{seq.current++;active.current?.abort()}},[loc.key]);const rows=result?.recommendations||empty;return <div className="section discover"><div className="eyebrow"><Link to="/">TRANG CHỦ</Link> <ChevronRight size={13}/> KHÁM PHÁ</div><h1>Khám phá nơi ở của bạn.</h1><p className="muted">Tìm phòng theo điều kiện thực tế và sở thích du lịch.</p><div className="panel search-panel"><div className="tabs"><button className={mode==='ai'?'active':''} onClick={()=>setMode('ai')}><Sparkles size={17}/> AI Recommendation</button><button className={mode==='manual'?'active':''} onClick={()=>setMode('manual')}><Search size={17}/> Tìm thông thường</button></div>{mode==='ai'?<form className="prompt-row" onSubmit={e=>{e.preventDefault();run('ai')}}><textarea aria-label="Yêu cầu tìm khách sạn" required maxLength={1000} value={prompt} onChange={e=>setPrompt(e.target.value)}/><button className="btn primary" disabled={busy}><Sparkles size={18}/> Tìm đề xuất</button></form>:<ManualForm filters={filters} setFilters={setFilters} onSubmit={()=>run('manual')} busy={busy}/>}</div><Notice error={error}/>{error&&mode==='ai'&&<button className="btn outline" onClick={()=>setMode('manual')}>Chuyển sang tìm thông thường</button>}{busy&&<Loading/>}{result?.needs_clarification&&<div className="panel"><h3>Cần thêm thông tin</h3><p>Vui lòng bổ sung: {result.clarification_fields.map(k=>labels[k]||k).join(', ')}.</p><p>Hãy sửa câu tìm kiếm phía trên.</p></div>}{result?.unresolved?.length>0&&<div className="notice">Chưa xử lý được: {result.unresolved.map(x=>`${x.text} (${x.reason==='unsupported'?'chưa hỗ trợ':'chưa rõ'})`).join(', ')}</div>}{result&&!result.needs_clarification&&<><div className="results-head"><div><h2>{rows.length} khách sạn phù hợp</h2><p className="muted">{result.filters.city} · {formatDate(result.filters.check_in)} – {formatDate(result.filters.check_out)} · {result.filters.guests} khách</p><div className="chips">{result.preferences?.map(p=><span className="chip" key={p.target}>{labels[p.target]}{p.priority==='high'?' · Ưu tiên cao':''}</span>)}{result.radius_m&&<span className="chip">{result.radius_m} m</span>}</div></div><button className="btn outline" onClick={()=>setMapOpen(!mapOpen)}><MapIcon size={17}/>{mapOpen?'Ẩn':'Hiện'} bản đồ</button></div>{!rows.length?<Empty>Không tìm thấy phòng phù hợp. Thử thay đổi ngày hoặc ngân sách.</Empty>:<div className={'result-grid '+(!mapOpen?'no-map':'')}><div className="result-list">{rows.map((r,i)=><article key={r.hotel.id} className={'hotel-card '+(selected===r.hotel.id?'selected':'')}><div className="hotel-top"><div className="hotel-symbol"><Hotel size={28}/><small>{String(i+1).padStart(2,'0')}</small></div><div className="hotel-name"><h3>{r.hotel.name}</h3><span className="muted"><MapPin size={14}/> {r.hotel.city||result.filters.city}</span></div>{r.score!==null&&<div className="score"><strong>{r.score.toFixed(1)}</strong><small>/100 phù hợp</small></div>}</div>{r.evidence?.length>0&&<div className="chips">{r.evidence.map(e=><span className="chip" key={e.target}>{e.count} {labels[e.target]?.toLowerCase()}{e.nearest?` · ${e.nearest.distance_m} m`:''}</span>)}</div>}{r.explanation&&<p className="explanation">{r.explanation}</p>}<div className="hotel-bottom"><div><small className="muted">Từ · giá mô phỏng</small><strong>{money(Math.min(...r.rooms.map(x=>x.price_per_night_vnd)))}<small>/đêm</small></strong><small className="muted">{r.rooms.length} phòng phù hợp</small></div><button className="icon-btn" title="Xem trên bản đồ" aria-label="Xem trên bản đồ" onClick={()=>{setSelected(r.hotel.id);setMapOpen(true)}}><MapPin size={20}/></button><Link className="btn primary" to={'/hotels/'+r.hotel.id+query(result.filters)}>Xem phòng <ArrowRight size={15}/></Link></div></article>)}</div>{mapOpen&&<aside className="map-panel"><div className="map-head"><MapPin size={19}/> Bản đồ khám phá <small>Đà Nẵng</small></div><HotelMap items={rows} selected={selected} onSelect={setSelected} radius={result.radius_m||0} places={empty}/><div className="map-legend"><span><i/> Khách sạn</span><span><i/> POI chứng cứ</span></div>{result.snapshot&&<small className="map-source">Snapshot {result.snapshot.snapshot_utc.slice(0,10)} · {result.snapshot.attribution}. Khoảng cách đường chim bay.</small>}</aside>}</div>}</>}{!result&&!busy&&!error&&<Empty>Nhập yêu cầu tìm kiếm để khám phá các khách sạn.</Empty>}</div>}
function Detail(){const {id}=useParams(),loc=useLocation(),nav=useNavigate(),auth=useAuth();const fromBookings=new URLSearchParams(loc.search).get("from")==="bookings";const [filters,setFilters]=useState(()=>{const f=defaultFilters();new URLSearchParams(loc.search).forEach((v,k)=>{if(k in f||k==='min_price_vnd')f[k]=k==='guests'?Number(v):v});return f});const [hotel,setHotel]=useState(null),[rooms,setRooms]=useState([]),[busy,setBusy]=useState(true),[error,setError]=useState(null),[near,setNear]=useState(null),[nearError,setNearError]=useState(null),[category,setCategory]=useState(''),[radius,setRadius]=useState(500),[chosen,setChosen]=useState(null),[bookingBusy,setBookingBusy]=useState(false),[bookingError,setBookingError]=useState(null),[receipt,setReceipt]=useState(null);const bookingKey=useRef(null);const applied=useRef(filters);const nearSeq=useRef(0),roomSeq=useRef(0);async function loadRooms(f=filters){const seq=++roomSeq.current;setBusy(true);setError(null);setRooms([]);setChosen(null);setReceipt(null);try{if(!validDates(f))throw new Error('Ngày lưu trú không hợp lệ');const [h,r]=await Promise.all([api('/hotels/'+id),list('/hotels/'+id+'/rooms',Object.fromEntries(Object.entries(f).filter(([k])=>k!=='city')))]);if(seq!==roomSeq.current)return;setHotel(h);setRooms(r);applied.current={...f}}catch(e){if(seq===roomSeq.current)setError(e)}finally{if(seq===roomSeq.current)setBusy(false)}}useEffect(()=>{loadRooms();return()=>{roomSeq.current++}},[id]);useEffect(()=>{const seq=++nearSeq.current;setNear(null);setNearError(null);api(`/hotels/${id}/nearby-places`+query({category,radius_m:radius})).then(r=>{if(seq===nearSeq.current)setNear(r)}).catch(e=>{if(seq===nearSeq.current)setNearError(e)});return()=>{nearSeq.current++}},[id,category,radius]);async function book(){if(!auth.token){nav('/login',{state:{returnTo:loc.pathname+loc.search}});return}if(!chosen||bookingBusy)return;setBookingBusy(true);setBookingError(null);try{const f=applied.current;const r=await api('/bookings',{method:'POST',token:auth.token,headers:{'Idempotency-Key':bookingKey.current},body:{room_id:chosen.id,check_in:f.check_in,check_out:f.check_out,guests:Number(f.guests)}});setReceipt(r);setChosen(null);setRooms(old=>old.filter(x=>x.id!==chosen.id))}catch(e){setBookingError(e)}finally{setBookingBusy(false)}}return <div className="section detail"><Link className="text-btn" to={fromBookings?"/bookings":"/discover"}><ArrowLeft size={17}/> {fromBookings?"Quay lại đặt phòng của tôi":"Quay lại khám phá"}</Link><Notice error={error}/>{hotel&&<><div className="detail-banner"><div><div className="eyebrow">YOUR NEXT STAY</div><h1>{hotel.name}</h1><p><MapPin size={17}/> {hotel.address}, {hotel.city}</p>{hotel.description&&<p>{hotel.description}</p>}</div><Hotel size={100} strokeWidth={1}/></div><div className="detail-grid"><div><div className="panel"><h2>Chọn phòng của bạn</h2><ManualForm filters={filters} setFilters={setFilters} onSubmit={()=>loadRooms()} busy={busy||bookingBusy}/><p className="muted">Giá và tồn phòng mô phỏng · Không thanh toán thật.</p><Notice error={bookingError}/>{busy?<Loading/>:rooms.length?rooms.map(room=><div className="room" key={room.id}><div className="room-icon"><Hotel size={24}/></div><div><h3>{room.name}</h3><p><Users size={15}/> Tối đa {room.capacity} khách</p></div><div className="room-price"><strong>{money(room.price_per_night_vnd)}</strong><small>/đêm</small></div><button className="btn outline" disabled={bookingBusy} onClick={()=>{setChosen(room);setReceipt(null);setBookingError(null);bookingKey.current=crypto.randomUUID()}}>Chọn</button></div>):<Empty>Không có phòng phù hợp.</Empty>}{chosen&&<div className="booking-confirm"><h3>Xác nhận đặt phòng</h3><p>{chosen.name} · {formatDate(applied.current.check_in)} – {formatDate(applied.current.check_out)} · {applied.current.guests} khách</p><strong>{money(chosen.price_per_night_vnd*Math.round((Date.parse(applied.current.check_out)-Date.parse(applied.current.check_in))/86400000))} <small>(ước tính)</small></strong><div className="actions"><button className="btn primary" onClick={book} disabled={bookingBusy}>{bookingBusy?'Đang đặt…':auth.token?'Xác nhận đặt phòng':'Đăng nhập để đặt'}</button><button className="btn outline" disabled={bookingBusy} onClick={()=>setChosen(null)}>Đóng</button></div></div>}{receipt&&<div className="success"><Check size={20}/> Đã đặt phòng thành công · {money(receipt.total_price_vnd)} <Link to="/bookings">Xem đơn đặt phòng</Link></div>}</div><div className="panel nearby"><h2>Khám phá xung quanh</h2><div className="controls"><label>Nhóm địa điểm<select value={category} onChange={e=>setCategory(e.target.value)}><option value="">Tất cả</option><option value="food">Ăn uống</option><option value="transport">Giao thông</option><option value="entertainment">Giải trí</option></select></label><label>Bán kính<select value={radius} onChange={e=>setRadius(Number(e.target.value))}>{[100,500,1000,2000,5000].map(n=><option key={n} value={n}>{n} m</option>)}</select></label></div><Notice error={nearError}/>{!near&&!nearError&&<Loading/>}{near&&<><p className="muted">Nguồn API: {near.source}{near.is_fallback?' · Dữ liệu dự phòng':''} · Tối đa 20 địa điểm</p>{near.data.length?near.data.map(p=><div className="poi" key={p.provider_id}><MapPin size={18}/><div><strong>{p.name}</strong><small>{labels[p.category]||p.category}{p.address?' · '+p.address:''}</small>{p.explanation&&<p>{p.explanation}</p>}</div></div>):<Empty>Không có địa điểm trong phạm vi này.</Empty>}</>}</div><Reviews key={JSON.stringify([id, auth.token])} id={id}/></div><aside className="map-panel"><div className="map-head"><MapPin size={18}/> Vị trí & địa điểm</div><HotelMap items={[{hotel}]} selected={id} places={near?.data||empty} radius={radius}/><div className="map-legend"><span><i/> Khách sạn</span><span><i/> Địa điểm</span></div></aside></div></>}{busy&&!hotel&&<Loading/>}</div>}
const bookingTabs = {
  all: 'Tất cả', upcoming: 'Sắp tới', active: 'Đang lưu trú', past: 'Đã trả phòng', cancelled: 'Đã hủy',
};
const reviewStatuses = {
  pending: 'Đang chờ kiểm duyệt', approved: 'Đã duyệt',
  flagged: 'Cần xem xét', rejected: 'Bị từ chối',
};

function ReviewEntry({review, children}) {
  return <div className="review">
    <strong>{review.rating}/5</strong>
    <p>{review.content}</p>
    <small>{review.created_at?.slice(0, 10)}{children}</small>
  </div>;
}

function Reviews({id}) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    const request = new AbortController();
    list('/hotels/' + id + '/reviews', {}, {signal: request.signal})
      .then(rows => { if (!request.signal.aborted) setRows(rows); })
      .catch(error => { if (!request.signal.aborted) setError(error); });
    return () => request.abort();
  }, [id]);
  return <section className="panel">
    <h2>Đánh giá của khách</h2>
    <p className="muted">Chỉ những đánh giá đã được duyệt mới hiển thị công khai.</p>
    <Notice error={error}/>
    {rows === null && !error ? <Loading/> : rows?.length
      ? rows.map(review => <ReviewEntry key={review.id} review={review}/>)
      : !error && <p className="muted">Chưa có đánh giá hiển thị.</p>}
  </section>;
}

function BookingReviewForm({bookingId, hotelId, token, onSubmitted, onClose, onConflict}) {
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const submission = useRef(null);
  useEffect(() => () => submission.current?.abort(), []);
  async function submit(event) {
    event.preventDefault();
    if (submission.current) return;
    const form = new FormData(event.currentTarget);
    const request = new AbortController();
    submission.current = request;
    setBusy(true);
    setError(null);
    try {
      const review = await api('/reviews', {
        method: 'POST', token, signal: request.signal,
        body: {booking_id: bookingId, hotel_id: hotelId,
          rating: Number(form.get('rating')), content: form.get('content')},
      });
      if (!request.signal.aborted) onSubmitted(review);
    } catch (error) {
      if (!request.signal.aborted) {
        setError(error);
        if (error.code === 'BOOKING_ALREADY_REVIEWED') onConflict();
      }
    } finally {
      submission.current = null;
      if (!request.signal.aborted) setBusy(false);
    }
  }
  return <form className="booking-confirm" onSubmit={submit}>
    <Notice error={error}/>
    <label>Điểm đánh giá<select name="rating">
      {[5, 4, 3, 2, 1].map(value => <option key={value}>{value}</option>)}
    </select></label>
    <label>Nội dung<textarea name="content" required maxLength={3000}/></label>
    <div className="actions">
      <button className="btn primary" disabled={busy}>Gửi đánh giá</button>
      <button type="button" className="btn outline" onClick={onClose} disabled={busy}>Đóng</button>
    </div>
  </form>;
}
function Login(){const auth=useAuth(),nav=useNavigate(),loc=useLocation(),[register,setRegister]=useState(false),[email,setEmail]=useState(''),[password,setPassword]=useState(''),[name,setName]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState(null);return <div className="auth-page"><div className="auth-copy"><div className="eyebrow">WELCOME TO HOTELGENIE</div><h1>Hành trình<br/><em>của riêng bạn.</em></h1><p>Lưu lại những chuyến đi và quản lý đặt phòng ở một nơi.</p><Compass size={100} strokeWidth={.6}/></div><div className="panel auth-form"><h2>{register?'Tạo tài khoản':'Chào mừng trở lại'}</h2><p className="muted">{register?'Bắt đầu khám phá cùng HotelGenie.':'Đăng nhập để tiếp tục chuyến đi.'}</p><Notice error={error}/><form onSubmit={async e=>{e.preventDefault();setBusy(true);setError(null);try{if(register)await api('/auth/register',{method:'POST',body:{email,password,full_name:name}});await auth.login(email,password);const target=loc.state?.returnTo;nav(typeof target==='string'&&target.startsWith('/')&&!target.startsWith('//')?target:'/bookings',{replace:true})}catch(e){setError(e)}finally{setBusy(false)}}}>{register&&<label>Họ và tên<input required maxLength={120} autoComplete="name" value={name} onChange={e=>setName(e.target.value)}/></label>}<label>Email<input type="email" required autoComplete="email" value={email} onChange={e=>setEmail(e.target.value)}/></label><label>Mật khẩu<input type="password" required minLength={register?8:undefined} autoComplete={register?'new-password':'current-password'} value={password} onChange={e=>setPassword(e.target.value)}/></label><button className="btn primary" disabled={busy}>{busy?'Đang xử lý…':register?'Đăng ký':'Đăng nhập'} <ArrowRight size={17}/></button></form><button className="text-btn" onClick={()=>{setRegister(!register);setError(null)}}>{register?'Đã có tài khoản? Đăng nhập':'Chưa có tài khoản? Đăng ký'}</button><small className="muted">Phiên đăng nhập chỉ lưu trong bộ nhớ, sẽ mất khi tải lại trang.</small></div></div>}
function Bookings(){
  const auth = useAuth();
  return <BookingList key={auth.token} auth={auth}/>;
}

function BookingList({auth}){
  const [selectedTab, setSelectedTab] = useState('all');
  const [reviews, setReviews] = useState(null);
  const [reviewError, setReviewError] = useState(null);
  const [reviewFor, setReviewFor] = useState(null);
  const [refresh, setRefresh] = useState(0);
  const [rows, setRows] = useState(null);
  const [detailsByRoom, setDetailsByRoom] = useState({});
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);
  const [confirm, setConfirm] = useState(null);

  useEffect(() => {
    let active = true;
    setRows(null);
    setDetailsByRoom({});
    setError(null);
    if (auth.token) list('/bookings', {}, {token: auth.token}).then(bookings => {
      if (!active) return;
      setRows(bookings);
      for (const roomId of new Set(bookings.map(booking => booking.room_id))) {
        loadRoomDetails(roomId).then(details => {
          if (active) setDetailsByRoom(previous => ({...previous, [roomId]: details}));
        });
      }
    }).catch(error => {
      if (active) setError(error);
    });
    return () => { active = false; };
  }, [auth.token]);

  useEffect(() => {
    if (!auth.token) return;
    const request = new AbortController();
    const deadline = Date.now() + 60000;
    let timer;
    async function loadReviews() {
      try {
        const history = await list('/reviews/me', {}, {token: auth.token, signal: request.signal});
        if (request.signal.aborted) return;
        setReviews(history);
        setReviewError(null);
        if (history.some(review => review.moderation_status === 'pending') && Date.now() < deadline) {
          timer = setTimeout(loadReviews, 2000);
        }
      } catch (error) {
        if (!request.signal.aborted) setReviewError(error);
      }
    }
    loadReviews();
    return () => {
      clearTimeout(timer);
      request.abort();
    };
  }, [auth.token, refresh]);

  async function loadRoomDetails(roomId){
    let roomName = 'Phòng ' + roomId;
    try {
      const room = await api('/rooms/' + roomId);
      roomName = room.name || roomName;
      if (room.hotel_id) {
        const hotel = await api('/hotels/' + room.hotel_id);
        return {roomName, hotelId: room.hotel_id, hotelName: hotel.name || 'Khách sạn'};
      }
    } catch {
      // Keep the room label even if the hotel lookup fails.
    }
    return {roomName};
  }

  async function cancelBooking(id){
    setBusy(id);
    setError(null);
    try {
      const updated = await api('/bookings/' + id, {
        method: 'PATCH', token: auth.token, body: {status: 'cancelled'},
      });
      setRows(previous => previous.map(booking => booking.id === updated.id ? updated : booking));
      setConfirm(null);
    } catch (error) {
      setError(error);
    } finally {
      setBusy(null);
    }
  }

  const today = hotelDate();
  const bookings = (rows ?? []).map(booking => ({booking, group: bookingCategory(booking, today)}));
  const counts = {all: bookings.length, upcoming: 0, active: 0, past: 0, cancelled: 0};
  for (const {group} of bookings) counts[group]++;
  const visibleBookings = selectedTab === 'all' ? bookings : bookings.filter(({group}) => group === selectedTab);

  return <div className="section">
    <div className="eyebrow">YOUR JOURNEYS</div>
    <h1>Đặt phòng của tôi.</h1>
    <p className="muted">Theo dõi và quản lý những chuyến đi của bạn.</p>
    {!auth.token ? <Empty>Vui lòng <Link to="/login" state={{returnTo: '/bookings'}}>đăng nhập</Link> để xem đơn đặt phòng.</Empty> : <>
      <Notice error={error}/>
      {rows === null ? !error && <Loading/> : <>
        <div className="tabs booking-tabs" role="group" aria-label="Trạng thái đặt phòng">
          {Object.entries(bookingTabs).map(([tab, label]) => <button key={tab} type="button"
            className={selectedTab === tab ? 'active' : ''}
            aria-pressed={selectedTab === tab}
            onClick={() => setSelectedTab(tab)}>
            {label} <span className="chip">{counts[tab]}</span>
          </button>)}
        </div>
        <div>
          {visibleBookings.map(({booking, group}) => {
            const details = detailsByRoom[booking.room_id];
            const guests = Number(booking.guests);
            const filters = {from: 'bookings'};
            if (Number.isInteger(guests) && guests >= 1) filters.guests = guests;
            if (validDates({...booking, guests: filters.guests ?? 1})) {
              filters.check_in = booking.check_in;
              filters.check_out = booking.check_out;
            }
            const hotelUrl = details?.hotelId ? '/hotels/' + encodeURIComponent(details.hotelId) + query(filters) : null;
            const confirmed = booking.status === 'confirmed';

            return <article className="panel booking-card" key={booking.id}>
              <div className="booking-top">
                <div>
                  <h3>{hotelUrl ? <><Link to={hotelUrl}>{details.hotelName}</Link> · {details.roomName}</> : details?.roomName || 'Đơn đặt phòng'}</h3>
                  <small className="muted">{booking.id}</small>
                </div>
                <span className={'chip ' + (confirmed ? 'confirmed' : '')}>{confirmed ? 'Đã xác nhận' : 'Đã hủy'}</span>
              </div>
              <div className="booking-info">
                <span><CalendarDays size={19}/>{formatDate(booking.check_in)} – {formatDate(booking.check_out)}</span>
                <span><Users size={19}/>{booking.guests} khách</span>
                <strong>{money(booking.total_price_vnd)}</strong>
              </div>
              <div className="actions">
                {hotelUrl
                  ? <Link className="btn primary" to={hotelUrl}>Xem khách sạn <ArrowRight size={16}/></Link>
                  : <><button className="btn outline" disabled>Xem khách sạn</button><span className="muted">{details ? 'Không có thông tin khách sạn.' : 'Đang tải thông tin khách sạn…'}</span></>}
                {hotelUrl && canReviewBooking(booking, reviews, today) &&
                  <button className="btn outline" onClick={() => setReviewFor(booking.id)}>Viết đánh giá</button>}
                {group === 'upcoming' && (confirm === booking.id ? <>
                  <span>Bạn muốn hủy đơn này?</span>
                  <button className="btn danger" disabled={busy === booking.id} onClick={() => cancelBooking(booking.id)}>Xác nhận hủy</button>
                  <button className="btn outline" onClick={() => setConfirm(null)} disabled={busy === booking.id}>Giữ đơn</button>
                </> : <button className="btn outline" onClick={() => setConfirm(booking.id)}>Hủy đặt phòng</button>)}
              </div>
              {hotelUrl && reviewFor === booking.id && canReviewBooking(booking, reviews, today) &&
                <BookingReviewForm key={booking.id} bookingId={booking.id} hotelId={details.hotelId} token={auth.token}
                  onClose={() => setReviewFor(null)}
                  onConflict={() => setRefresh(value => value + 1)}
                  onSubmitted={review => {
                    setReviews(previous => [review, ...previous.filter(row => row.id !== review.id)]);
                    setReviewFor(null);
                    setRefresh(value => value + 1);
                  }}/>}
            </article>;
          })}
          {!visibleBookings.length && (selectedTab === 'all'
            ? <Empty>Chưa có đặt phòng. <Link to="/discover">Khám phá khách sạn</Link></Empty>
            : <Empty>Không có đặt phòng trong mục này.</Empty>)}
        </div>
      </>}
      <section className="panel" aria-label="Lịch sử đánh giá">
        <h2>Lịch sử đánh giá</h2>
        <Notice error={reviewError}/>
        <button className="btn outline" onClick={() => setRefresh(value => value + 1)}>Cập nhật đánh giá</button>
        <div aria-live="polite">
          {reviews === null && !reviewError ? <Loading/> : reviews?.length
            ? reviews.map(review => <ReviewEntry key={review.id} review={review}>
              {' · '}{reviewStatuses[review.moderation_status]}{' · '}
              <Link to={'/hotels/' + review.hotel_id + '?from=bookings'}>Xem khách sạn</Link>
            </ReviewEntry>)
            : !reviewError && <p className="muted">Bạn chưa có đánh giá.</p>}
        </div>
      </section>
    </>}
  </div>;
}
createRoot(document.getElementById('root')).render(<BrowserRouter><Shell/></BrowserRouter>);
