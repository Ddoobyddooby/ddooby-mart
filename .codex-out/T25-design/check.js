const q=new URLSearchParams(location.search), B=q.get('v')==='B', s=q.get('s')||'start'
const fresh=s.startsWith('onion'), long=s.startsWith('long'), start=s==='start'
const n=s==='none'?0:s==='one'?1:s==='two'?2:3
const num=x=>x.toLocaleString('ko-KR',{maximumFractionDigits:2}), won=x=>num(x)+'원'
const shops=['솔방울뜰마트','구름숲장터','새봄결마트'], prices=(fresh?[180,210,240]:[2980,3180,3380]).slice(0,n)
let amount=({low:2880,tie:2980,high:3480,equal:3180,above:3280,two:3030,zero:0,blank:''})[s]??(fresh?3000:3080)
let quantity='1.5', unit='kg'
const product=`<div class="product"><div class="tile ${fresh?'fresh':''}">${art(fresh?'onion':'milk')}</div><div><h1>${fresh?'햇양파':long?'아침마다 천천히 저온으로 살균한 무항생제 목초 사육 목장 흰우유 가족용':'목장 흰우유'}</h1><p>${fresh?'해뜰두레 · 국산 · 중량별 판매':'초록별목장 · 국산 · 1,000mL'}</p></div></div>`
const hero=`<svg class="hero" viewBox="0 0 260 170" aria-hidden="true">
<ellipse cx="130" cy="88" rx="112" ry="76" fill="#e2f5eb"/>
<g transform="translate(16 60) rotate(-14 40 40) scale(2.1)">${food.milk}</g>
<g transform="translate(164 70) rotate(16 40 40) scale(2)">${food.carrot}</g>
<rect x="81" y="21" width="98" height="136" rx="18" fill="#123f35"/>
<rect x="86" y="26" width="88" height="125" rx="14" fill="white"/>
<path d="M120 32h20M119 144h22" stroke="#123f35" stroke-width="4" stroke-linecap="round"/>
<path d="M97 68V56h12m42 0h12v12m0 35v12h-12m-42 0H97v-12" fill="none" stroke="#008662" stroke-width="3"/>
${[0,5,8,14,18,25,28,34,39,44,49].map((x,i)=>'<rect x="'+(104+x)+'" y="68" width="'+[3,1,4,2][i%4]+'" height="35" fill="#17382f"/>').join('')}
<path d="M92 85h76" stroke="#ff8058" stroke-width="3"/><path d="M197 26l3 10 10 3-10 3-3 10-3-10-10-3 10-3Z" fill="#ffb341"/></svg>`
const begin=B?`<section class="methods"><h1>가격 체크</h1><p>가격을 비교할 상품을 찾아 주세요.</p>
${[['scan','바코드 스캔','상품의 바코드를 찍어 주세요.'],['search','상품 이름으로 찾기','바코드가 없을 때 이용하세요.']].map(([i,t,d],j)=>`<button data-go="${j?'search':'input'}"><span>${icon(i)}</span><div>${t}<p>${d}</p></div>${icon('right')}</button>`).join('')}</section>`:
`<section class="intro"><h1>가격 체크</h1>${hero}<h2>매장에서 본 가격이 궁금할 때</h2><p>상품을 찍고 가격을 입력하면<br>동네 마트의 일반가와 비교할 수 있어요.</p><button class="solid" data-go="input">${icon('scan')}바코드 스캔</button><button class="outline" data-go="search">${icon('search')}상품 이름으로 찾기</button></section>`
function form(result,error){
return `<form><label for="amount">가격표 금액</label><div class="entry"><div class="field ${error?'bad':''}"><input aria-label="가격표 금액" inputmode="numeric" id="amount" placeholder="금액 입력" value="${amount===''?'':num(+amount)}">원</div>
${B&&!fresh?submit(result):''}</div><div role="alert">${error}</div>
${fresh?`<label for="qty">양파 무게</label><div class="entry"><div class="field"><input id="qty" inputmode="decimal" value="${quantity}"></div><select aria-label="단위"><option ${unit==='kg'?'selected':''}>kg</option><option>g</option></select></div><p>100g당 가격으로 비교해요.</p>`:''}
${!B||fresh?submit(result):''}<p class="privacy">입력한 가격은 저장하지 않아요.</p></form>`
}
const submit=r=>`<button class="solid" type="submit">${r?'다시 비교':'가격 비교하기'}</button>`
const row=(t,v)=>`<div class="pair metric"><span>${t}</span><strong>${v}</strong></div>`
function results(){
const x=fresh?Math.round(amount*10000/(quantity*(unit==='kg'?1000:1)))/100:+amount
const avg=prices.reduce((a,b)=>a+b,0)/n, d=x-prices[0], rate=Math.abs(x-avg)*100/avg
const delta=d===0?'같아요':won(Math.abs(d))+(d>0?' 비싸요':' 싸요')
const judgment=n===0?'비교할 일반가가 없어요':n===1?'한 곳만 확인됐어요':d<0?'최저가보다 싸요':d===0?'최저가와 같아요':x<avg?'평균보다 싸요':x===avg?'평균과 같아요':x>prices[n-1]?'최고가보다 비싸요':'평균보다 비싸요'
const scope=n?'확인된 마트 '+n+'곳 기준':'확인된 마트 0곳'
const basis=fresh?' · 100g당':''
const stats=`<section class="stats"><div class="scope">${scope+basis}</div><h2>${judgment}</h2>
${n===2?'<p class="notice">마트 2곳뿐이라 참고만 해 주세요.</p>':''}
${n?row((n===1?shops[0]:'최저가')+' '+won(prices[0]),delta):'<p>최근 7일 안에 확인된 일반가가 없어요.</p>'}
${n>=2?row('평균 '+won(avg),x===avg?'0% · 같아요':(rate<.05?'0.1% 미만':Number(rate.toFixed(1))+'%')+(x<avg?' 싸요':' 비싸요')):''}</section>`
const rows=prices.map((price,i)=>({price,html:`<div class="pair store"><div>${shops[i]}<p>2026.12.${24-i} 확인</p></div><div><b>${num(price)}</b>원${fresh?'<p>1kg · '+won(price*10)+'</p>':''}</div></div>`}))
if(B&&n)rows.push({price:x,html:`<div class="pair store mine">입력한 가격<div><b>${num(x)}</b>원</div></div>`})
const list=n?`<section><div class="pair title"><h2>마트별 일반가</h2><p>${fresh?'100g당 · ':''}가격 낮은 순</p></div>${rows.sort((a,b)=>a.price-b.price).map(r=>r.html).join('')}<p class="note">최근 7일 안에 확인한 일반가예요.</p></section>`:''
const deals=`<section class="deals"><h2>참고 행사</h2><p>행사·조건부 가격은 비교에서 제외했어요.</p>
${[['누리잎마트','누구나','조건 없음',fresh?1650:2780,'12.23–12.25'],['달고리상회','회원 전용','달고리 회원증 제시',fresh?1590:2680,'12.22–12.26']].map(([name,tag,cost,value,date])=>`<article><div class="pair">${name}<span>${fresh?'1kg · ':''}${won(value)}</span></div><div><em>${tag}</em>행사 기간 ${date}</div><p>조건 · ${cost}</p></article>`).join('')}</section>`
const edit=B?form(true,''):`<div class="pair edit"><div><p>입력한 가격${fresh?' · '+quantity+unit:''}</p><b>${num(+amount)}</b>원${fresh?'<p>100g당 '+won(x)+'</p>':''}</div><button data-go="edit">가격 수정${icon('right')}</button></div>`
return `<div class="grid"><div>${product+edit+stats}<div class="links"><button data-go="start">다른 상품 확인하기</button><button>상품 상세${icon('right')}</button></div></div><div>${list+deals}</div></div>`
}
function show(mode,error=''){
const home=mode==='start',result=mode==='result'
document.body.className=(B?'B':'A')+' '+mode
document.body.innerHTML=`<header><div class="bar">${home?'':`<button data-go="${result?'edit':'start'}">${icon('back')}${result?'가격 입력':'가격 체크'}</button>`}<button>${icon('pin')}별솔동 누리마을${icon('down')}</button>${home?'<button class="tune">'+icon('tune')+'</button>':''}</div></header><main>${home?begin:result?results():mode==='search'?'<h1>상품 이름으로 찾기</h1><button data-go="input">'+product+icon('right')+'</button>':product+form(false,error)}</main>${bottom}`
scrollTo(0,0)
}
document.onclick=e=>{const t=e.target.closest('[data-go]');if(t){if(t.dataset.go==='start'){location.search='?v='+(B?'B':'A');return}if(t.dataset.go==='input')amount='';show(t.dataset.go)}}
document.oninput=()=>{
if(document.body.matches('.B.result')){
document.querySelector('.grid>div+div').hidden=true
document.querySelector('.stats').hidden=true
document.querySelector('.links').hidden=true
}
}
document.onsubmit=e=>{
e.preventDefault()
const a=document.querySelector('#amount').value.replaceAll(',','').trim()
if(!/^\d+$/.test(a)||+a<1||+a>99999999){document.querySelector('[role=alert]').textContent=a?'1원부터 99,999,999원까지 입력해 주세요.':'가격표 금액을 입력해 주세요.';document.querySelector('.field').classList.add('bad');return}
if(fresh){quantity=document.querySelector('#qty').value;unit=document.querySelector('select').value;if(!(Number(quantity)>0)){document.querySelector('[role=alert]').textContent='무게를 입력해 주세요.';return}}
amount=+a;show('result')
}
show(start?'start':/input|zero|blank/.test(s)?'edit':'result',s==='zero'?'1원부터 99,999,999원까지 입력해 주세요.':s==='blank'?'가격표 금액을 입력해 주세요.':'')
