const query=new URLSearchParams(location.search), variant=query.get('v')||'A', state=query.get('s')||'base'
const B=variant==='B', fresh=state==='fresh', single=state==='one', pastOnly=state==='past', empty=state==='empty', promo=state==='promo'
document.body.className=variant
const won=n=>'<b>'+n.toLocaleString('ko-KR')+'</b>원'
const title=(s,t='')=>`<div class="title"><h2>${s}</h2><span>${t}</span></div>`
const shops=['솔방울뜰마트','구름숲장터','새봄결마트','달고리상회']
const source=(i,type='영수증',date=23-i)=>`<div class="source">${icon('paper')}출처 · ${type}　2026.12.${date} 확인</div>`
const product=fresh?'햇양파':state==='long'?'아침마다 천천히 저온으로 살균한 무항생제 목초 사육 목장 흰우유 가족용':'목장 흰우유'
const info=fresh?'해뜰두레 · 국산 · 중량별 판매':'초록별목장 · 국산 · 1,000mL'
const prefix=fresh?'100g당 ':''
const stats=empty||pastOnly||promo?`<div class="empty">${icon(empty?'search':pastOnly?'clock':'tag')}<h2>${empty?'아직 확인한 가격이 없어요':pastOnly?'최근 7일간 확인한 가격이 없어요':'지금은 행사 가격만 있어요'}</h2><small>${empty?'다른 지역이나 상품을 선택해 보세요.':pastOnly?'지난 가격은 매장 판매가와 다를 수 있어요.':'최근에 확인한 일반가는 없어요.'}</small></div>`:
`<div class="stats"><div>${prefix}${single?'일반가 · 마트 1곳':'최저 일반가'}<strong>${won(fresh?1800:2980)}</strong></div>${single?'':'<div>'+prefix+'평균 일반가<strong>'+won(fresh?1900:3180)+'</strong></div>'}</div>`
const intro=`<div class="intro"><div class="product"><div class="tile ${fresh?'fresh':''}">${art(fresh?'onion':'milk')}</div><div><h1>${product}</h1><small>${info}</small></div></div>${stats}${empty||pastOnly?'':'<p class="hint">2026.12.23 기준 · 최근 7일 안에 확인한 가격이에요.<br>매장 판매가와 다를 수 있어요.</p>'}</div>`
const regular=empty||pastOnly||promo?'':`<section class="regular">${title('마트별 일반가','마트 '+(single?1:3)+'곳 · '+(fresh?'단위가격':'가격')+' 낮은 순')}${(fresh?[9000,9500,6000]:[2980,3180,3380]).slice(0,single?1:3).map((n,i)=>`<article class="entry"><div class="pair"><div><div class="name">${shops[i]} ${!i&&!single?'<em>최저</em>':''}</div>${fresh?'':'<small>1,000mL</small>'}</div><div class="price">${fresh?[500,500,300][i]+'g ':''}${won(n)}<small>${fresh?'100g당 '+[1800,1900,2000][i].toLocaleString('ko-KR'):'100mL당 '+n/10}원</small></div></div>${source(i,i===1?'가격표':'영수증')}</article>`).join('')}</section>`
const deals=[
['누구나','',2780,0,'12.21–12.25'],
['회원','구름숲 회원 전용',2680,1,'12.22–12.26'],
['카드','별이음카드로 결제',2580,2,'12.23–12.27'],
['묶음','2팩 함께 구매 시 총액',5200,0,'12.22–12.24'],
['2+1','2팩 구매 시 1팩 증정 · 총 3팩',6360,1,'12.21–12.28'],
['마감','오늘 20시 이후',2380,2,'12.23 20:00–22:00']]
function group(label,items,cls=''){
return `<section class="deal ${cls}">${title(label,items.length+'건')}${items.map(([tag,rule,n,i,period])=>`<article class="entry"><div class="pair"><div><div class="name">${shops[i]}</div><div class="line"><em>${tag}</em>${rule}</div></div><div class="price">${won(n)}<small>${period}</small></div></div>${source(i,'전단지',23)}</article>`).join('')}</section>`}
const offers=empty||pastOnly||fresh?'':'<div class="offers">'+group('행사가',deals.slice(0,1))+(promo?'':group('조건부 가격',deals.slice(1),'cond'))+'</div>'
const alternatives=[
[['목장 흰우유','2,000mL',5400,270],['목장 흰우유','1,500mL',4200,280],['목장 흰우유','900mL',2610,290],['목장 흰우유','500mL',1600,320]],
[['새벽울 흰우유','1,000mL',2650,265,'브랜드'],['풀빛샘 흰우유','900mL',2520,280,'브랜드·원산지'],['하늘뜰 흰우유','1,000mL',2930,293,'브랜드'],['별꽃밭 흰우유','1,000mL',3010,301,'브랜드']]]
const others=empty||pastOnly||promo||fresh?'':'<div class="others">'+alternatives.map((items,j)=>`<section>${title(j?'비슷한 상품':'용량이 다른 상품','단위가격 낮은 순')}${items.map(([name,size,total,unit,diff],i)=>`<article class="entry alt" ${i>2?'hidden':''}><div class="pair"><div><div class="name">${name}</div><small>${size} · ${total.toLocaleString('ko-KR')}원</small></div><div class="price"><small>100mL당</small>${won(unit)}</div></div>${diff?'<small class="diff">'+diff+'가 달라요</small>':''}<small>일반가 · 영수증 · 12.${23-i} 확인</small></article>`).join('')}<button class="more" aria-expanded="false">더 보기 ${icon('down')}</button></section>`).join('')+'</div>'
const past=empty||promo||fresh||single?'':`<section class="past">${title('지난 가격 · 재확인 필요')}<article class="entry"><div class="pair"><div class="name">${shops[3]}</div><div class="price">${won(2850)}</div></div>${source(3,'영수증',12)}</article></section>`
const panels=[regular+past,offers,others],labels=['일반가','행사·조건부','다른 상품']
const tabs=B&&others?`<div class="tabs">${labels.map((l,i)=>`<button data-tab="${i}">${l}</button>`).join('')}</div>`:''
document.body.innerHTML=`<header><div class="bar"><button onclick="history.back()">${icon('back')}검색 결과</button><button>${icon('pin')}별솔동${icon('down')}</button></div></header><main>${intro}${tabs}${B?'<div class="primary">'+panels[0]+'</div>'+offers+others:regular+offers+others+past}</main>${bottom}`
let selected=Number(query.get('tab')||0)
function select(i){
selected=i
document.querySelectorAll('[data-tab]').forEach((b,j)=>{
b.classList.toggle('active',i===j)
b.setAttribute('aria-pressed',i===j)
document.querySelector(['.primary','.offers','.others'][j]).hidden=innerWidth<850&&i!==j
b.onclick=()=>select(j)
})}
select(selected)
onresize=()=>select(selected)
document.querySelectorAll('.more').forEach(b=>b.onclick=()=>{
const row=b.previousElementSibling
row.hidden=!row.hidden
b.setAttribute('aria-expanded',!row.hidden)
b.innerHTML=row.hidden?'더 보기 '+icon('down'):'접기'
})
