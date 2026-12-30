const q=new URLSearchParams(location.search),s=q.get('s')||'base',B=q.get('v')==='B',unit=s==='unit'
let year=s==='year',filter=-1,selected=null
const names=['솔방울뜰','구름숲','새봄결','달고리','별이랑','해뜰두레'].map(x=>x+'마트')
if(s==='long')names[0]='솔방울뜰우리동네식자재할인마트 별송마을중앙공원사거리점'
const ids=Array.from({length:s==='six'?6:3},(_,i)=>i)
const colors=['#007455','#325eb3','#b45613','#8446a6','#a33259','#317078']
const mark=i=>`<i aria-hidden="true" style="--c:${colors[i]};--r:${i===0?'50%':'1px'};--p:${['none','none','polygon(50% 0,100% 100%,0 100%)','polygon(50% 0,100% 50%,50% 100%,0 50%)','polygon(25% 0,75% 0,100% 50%,75% 100%,25% 100%,0 50%)','polygon(0 30%,30% 30%,30% 0,70% 0,70% 30%,100% 30%,100% 70%,70% 70%,70% 100%,30% 100%,30% 70%,0 70%)'][i]}"></i>`
const day=d=>new Date(Date.UTC(2026,11,25-d)).toISOString().slice(0,10).replaceAll('-','.')
const money=n=>n.toLocaleString('ko-KR')+'원'
const price=r=>(unit?'100g당 ':'')+money(r.p)
let data=[]
function add(i,d,p,type='일반가',source=['영수증','가격표','전단지','직접 확인'][data.length%4]){
 data.push({i,d,p:unit?p/10:p,type,source,id:data.length})
}
ids.forEach(i=>{
 const dates=[[85,59,32,0],[75,46,16],[88,57,22,1],[79,42,8],[64,25,4],[90,53,14]][i]
 dates.forEach((d,j)=>add(i,d,[[3380,2980,3180,2980],[3020,3400,3260],[2780,3560,2820,3540],[3520,3160,2780],[2820,3420,3120],[3200,3040,3600]][i][j]))
 ;[345,260,172].forEach((d,j)=>add(i,d-i*3,2800+((i*3+j*4)%9)*100))
})
add(0,0,3080,'일반가','가격표')
if(!unit)['행사가','회원가','카드가','2개 묶음','1+1'].forEach((t,j)=>add(j%3,3+j*7,[2480,2580,2680,5100,3380][j],t,'전단지'))
if(s==='one')data=data.filter(r=>r.id===3)
if(s==='past')data=data.filter(r=>r.d>90)
if(s==='empty')data=[]
if(s==='promo')data=data.filter(r=>r.type!=='일반가')
if(s==='selected')selected=data[2];if(B&&selected)filter=selected.i
const row=(r,copy=false)=>`<div class="row ${!copy&&selected===r?'picked':''}" ${copy?'':'id="r'+r.id+'"'}><div><div class="name">${mark(r.i)}${names[r.i]}</div><small>${day(r.d)} 확인 · ${r.source}</small></div><div class="amount">${unit?'<small>100g당</small>':''}<b>${money(r.p).slice(0,-1)}</b>원<br><em class="${r.type==='일반가'?'':'deal'}">${r.type}${r.type==='일반가'&&r.d===0&&r.p===(unit?308:3080)?' · 그래프 제외':''}</em>${unit?'<small>500g · '+money(r.p*5)+'</small>':''}</div></div>`
function plot(points){
 const max=year?364:90
 return `<div class="plot">${(B?[3600,2800]:[3600,3400,3200,3000,2800]).map(p=>`<div class="grid" style="top:${(3700-p)/10}%"><span>${(unit?p/10:p).toLocaleString()}</span></div>`).join('')}
 ${[max,Math.round(max*2/3),Math.round(max/3),0].map(d=>`<span class="tick" style="left:${100-d/max*100}%">${day(d).slice(5).replace('.','/')}</span>`).join('')}
 ${points.map(r=>`<button class="dot" data-id="${r.id}" aria-pressed="${selected===r}" aria-label="${names[r.i]} ${day(r.d)} ${price(r)} ${r.source}" style="left:${100-r.d/max*100}%;top:${(3700-r.p*(unit?10:1))/10}%">${mark(r.i)}</button>`).join('')}</div>`
}
function render(){
 const all=data.filter(r=>r.d<=(year?364:90)).sort((a,b)=>a.d-b.d||a.p-b.p)
 const list=all.filter(r=>filter<0||r.i===filter)
 const pts=all.filter((r,j)=>r.type==='일반가'&&!all.slice(0,j).some(o=>o.type===r.type&&o.d===r.d&&o.i===r.i))
 const shops=[...new Set(pts.map(r=>r.i))].sort()
 const key=i=>`<button class="shop" data-shop="${i}" aria-pressed="${filter===i}">${mark(i)}${names[i]}</button>`
 const summary=selected?`<div class="summary" role="status">${row(selected,true)}<div class="pair"><button onclick="document.getElementById('r${selected.id}').scrollIntoView({block:'center'})">목록에서 보기 ${icon('down')}</button><button onclick="reset()">선택 해제</button></div></div>`:''
 const graph=!pts.length?`<div class="empty"><h2>${all.length?'일반가 기록이 없어요':data.length?'최근 3개월간 기록이 없어요':'아직 가격 기록이 없어요'}</h2><small>${all.length?'아래에서 행사·조건부 가격을 확인하세요.':data.length?'이전에 확인한 가격이 있어요.':'이 지역에서 가격을 확인하면 여기에 표시해요.'}</small>${!all.length&&data.length?'<button class="solid" onclick="period(true)">1년 이력 보기</button>':''}</div>`:
 `<div class="title"><h2>마트별 일반가</h2><span>${unit?'원 / 100g':'원'} · ${shops.length}곳</span></div>${B?shops.map(i=>`<div class="panel"><div class="pair">${key(i)}<span class="amount">${pts.filter(r=>r.i===i).length}일 확인</span></div>${plot(pts.filter(r=>r.i===i))}${selected?.i===i?summary:''}</div>`).join(''):'<div class="key">'+shops.map(key).join('')+'</div>'+plot(pts.filter(r=>filter<0||filter===r.i))+summary}`
 document.body.className=B?'B':'A'
 document.body.innerHTML=`<header><div class="bar"><button>${icon('back')}${B?'상품 상세':'뒤로'}</button><button>${icon('pin')}별송동 ${icon('down')}</button></div></header>
 <main><div class="product"><div class="tile ${unit?'fresh':''}">${art(unit?'onion':'milk')}</div><div><h1>${unit?'햇양파':'목장 흰우유'}</h1><small>${unit?'해뜰두레 · 국산 · 중량별 판매':'초록별목장 · 국산 · 1,000mL'}</small></div>${!B&&innerWidth>=1024?checkButton:''}</div>
 ${B?'':(innerWidth<1024?checkButton:'')+'<div class="tabs"><span>일반가</span><span>행사·조건부</span><span>다른 상품</span><span>가격 이력</span></div>'}
 <div class="columns"><section><div class="pair"><h2>${B?'가격 이력':'조회 기간'}</h2><div class="seg"><button aria-pressed="${!year}" onclick="period(false)">최근 3개월</button><button aria-pressed="${year}" onclick="period(true)">1년</button></div></div>
 <p class="hint">${day(year?364:90)} ~ 2026.12.25<br>확인한 날의 가격으로, 현재 판매가와 다를 수 있어요.</p>
 ${pts.length?'<p class="hint">'+(pts.length===1?'일반가를 한 번만 확인했어요.':'마트별로 그날 가장 낮은 일반가만 점으로 표시해요.')+' '+(B?'점을 누르면 해당 마트의 기록만 보여요.':'점을 눌러 확인하거나 마트 이름을 눌러 한 곳만 보세요.')+'</p>':''}
 ${graph}<div id="choices"></div></section>
 ${all.length?`<section><div class="title"><h2>${filter<0?'날짜별 기록':names[filter]}</h2>${filter<0?'<span>최근순 · '+list.length+'건</span>':'<button onclick="reset()">전체 보기</button>'}</div>${list.map(r=>row(r)).join('')}</section>`:''}</div></main>${bottom}`
 document.querySelectorAll('[data-shop]').forEach(el=>el.onclick=()=>{filter=filter===+el.dataset.shop?-1:+el.dataset.shop;selected=null;render()})
 document.querySelectorAll('.dot').forEach(el=>el.onclick=()=>{
 const rect=el.getBoundingClientRect()
 const near=[...document.querySelectorAll('.dot')].filter(b=>{const t=b.getBoundingClientRect();return Math.abs(t.left-rect.left)<44&&Math.abs(t.top-rect.top)<44})
 if(near.length===1)return pick(+el.dataset.id)
 const box=document.createElement('div');box.className='summary';box.innerHTML='<strong>가까운 점 중 하나를 선택하세요</strong>'+near.map(b=>'<button onclick="pick('+b.dataset.id+')">'+b.ariaLabel+'</button>').join('')
 document.querySelectorAll('.chooser').forEach(b=>b.remove());box.classList.add('chooser');el.parentElement.after(box);box.scrollIntoView({block:'nearest'});box.querySelector('button').focus()
 })
}
const checkButton='<button class="outline">'+icon('scan')+'가격 체크</button>'
function reset(){filter=-1;selected=null;render()}
function period(v){year=v;reset()}
function pick(id){selected=data.find(r=>r.id===id);if(B)filter=selected.i;render();document.querySelector('.summary').scrollIntoView({block:'center'})}
render()
