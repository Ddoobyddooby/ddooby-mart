const params=new URLSearchParams(location.search),v=params.get('v')||'A',a=v==='A',s=params.get('s')||'base',long=s==='long',off=s==='offline'
const names=['목장 흰우유','달걀','부침 두부','햇양파','얼큰라면','콩식용유','즉석밥','대파'],sizes=['1,000mL','30구','300g','1.5kg','5봉','900mL','3개 묶음 상품','1단'],arts=['milk','egg','tofu','onion','ramen','oil','rice','green']
const shops=['솔방울뜰마트','초록바구니마트','하늘식자재','별송마트'],prices=[[2980,7480,1690,3490,4180,5480,3980,2480],[2890,6990,1850,3990,4480,5290,4150,2780],[3150,7900,1580,3290,4050,null,null,2290],[3050,7290]],dates=['12.26','12.25','12.24','12.27']
if(long){names[0]='매일 아침 신선하게 담은 저온살균 목장 흰우유';shops[0]='솔방울뜰마트 별솔마을 중앙광장 지하상가점'}
if(s==='tie')prices[1][5]-=730
if(['one','none'].includes(s))prices[1][5]=null
if(s==='none')prices[0][5]=null
let q=[2,1,2,1,1,1,1,1],selected=long?0:['detail','missing'].includes(s)?(s==='detail'?1:2):-1,compare=selected>=0||['one','none','tie','compare'].includes(s),undo=null,entry=/^(home|product|check)/.test(s),added=s.endsWith('Added')
if(s==='empty'||s.endsWith('0'))q.fill(0)
if(long)compare=true
if(s==='deleted'){q[7]=0;undo=[7,1]}
if(/^(product|check)$/.test(s))q[0]=0; if(added)q[0]=1
const won=x=>x.toLocaleString('ko-KR')+'원',tile=i=>'<span class="tile t'+i+'">'+art(arts[i])+'</span>',btn=(id,label,cls='',aria='')=>`<button id="${id}" class="${cls}" ${aria?'aria-label="'+aria+'"':''}>${label}</button>`
const note='<p class="note">'+icon('clock')+' 12월 28일 기준 · 실제 매장 가격과 다를 수 있어요.<br>같은 상품의 진행 중인 일반 행사가를 먼저 쓰고, 없으면 일반가를 써요. 확인한 지 7일이 넘은 가격과 회원·카드·1+1·묶음·마감 할인은 제외해요.</p>'
function render(){
const ids=q.flatMap((x,i)=>x?[i]:[]),n=ids.length,count=s.endsWith('50')&&entry?50:n,total=q.reduce((x,y)=>x+y,0)
const home=entry&&s.startsWith('home'),check=entry&&s.startsWith('check')
const region=btn('region',icon('pin')+'별솔동'+icon('down')),cart=btn('cart',icon('cart')+'<b>'+count+'</b>','cart','장바구니 '+count+'종')
let top='<header><div>'+(home?'':btn('back',icon('back')+(check?'가격 입력':'뒤로'))+'<span class="grow"></span>')+region+(home?'<span class="grow"></span>':'')+cart+(home?btn('settings',icon('tune'),'cart','설정'):'')+'</div></header>'
const nav='<nav><div>'+['홈','가격비교','가격 체크','할인','마트'].map((t,i)=>btn('nav'+i,icon(['home','compare','scan','tag','shop'][i])+t,entry&&i===(home?0:check?2:1)?'active':'')).join('')+'</div></nav>'
const data=shops.map((name,j)=>{
const ok=ids.filter(i=>prices[j][i]),sum=ok.reduce((x,i)=>x+prices[j][i]*q[i],0)
return {name,j,sum,k:ok.length}
}),full=data.filter(d=>d.k===n).sort((x,y)=>x.sum-y.sum),part=data.filter(d=>d.k<n).sort((x,y)=>y.k-x.k),m=full.length,best=full[0]?.sum,tied=full[1]?.sum===best&&m>1
const title=m>1?n+'종 모두 비교 · '+m+'곳':m?'전체 가격 확인 · 1곳':'전체 가격을 확인한 마트가 없어요'
function value(j,i){
let x=prices[j][i]
return x?'<small>'+(j===1&&i===0?'<b class="green">행사 </b>':'')+won(x)+' × '+q[i]+'개</small>'+(j===1&&i===1?'<small class="warn">회원가 6,490원 · 제외</small>':''):'<small class="warn">가격 없음'+(j===2&&i===6?'<br>10일 전 3,690원 · 참고':'')+'</small>'
}
function store({name,j,sum,k}){
let all=k===n,win=all&&m>1&&sum===best,open=selected===j
return `<button class="store ${win?'win':''}" id="store${j}" ${a?'aria-expanded="'+open+'"':''}><span class="row"><span class="grow"><b>${name}</b> ${win?'<span class="tag">'+(tied?'공동 최저':'최저')+'</span>':''}</span><span class="flex">${all?'<strong>'+won(sum)+'</strong>':''}${icon(a?'down':'right')}</span></span>
${all?'':'<small>'+n+'종 중 '+k+'종'+(k?' 합계 '+won(sum):'')+' · '+(n-k)+'종 가격 없음</small>'}
<small>${all&&sum>best?'<b class="green" style="font-size:13px">+'+won(sum-best)+'</b> · ':''}${k?'가장 오래된 확인일 '+dates[j]:''}${j===1&&q[1]?' · 회원가 제외':''}</small></button>`+(a&&open?'<div class="detail">'+ids.map(i=>'<div class="line"><div class="grow"><b>'+names[i]+' '+sizes[i]+'</b>'+value(j,i)+'</div>'+(prices[j][i]?'<b>'+won(q[i]*prices[j][i])+'</b>':'')+'</div>').join('')+'</div>':'')
}
const stores='<section class="stores"><h2 class="rule">'+title+'</h2>'+(m===1?'<p>한 곳만 확인돼 가격 순위를 매길 수 없어요.</p>':m===2?'<p>확인된 두 곳만 비교했어요.</p>':'')+full.map(store).join('')+(part.length?'<h3 class="partial">일부 가격 없음 · 비교 제외</h3>'+part.map(store).join(''):'')+note+'</section>'
let picked=!a&&selected>=0,d=data[selected]
let list='<section class="list '+(picked?'picked':'')+'"><div class="row rule"><h2>'+(picked?d.name:'담은 상품')+'</h2>'+(picked?btn('switch','마트 변경','outline'):off?'':btn('more',icon('plus')+'상품 추가'))+'</div>'+(picked?'<p>'+(d.k===n?'전체 합계 '+won(d.sum):d.k+'종만 확인 · '+(n-d.k)+'종 가격 없음'+(d.k?' · 부분 합계 '+won(d.sum):''))+(d.k?' · 가장 오래된 확인일 '+dates[selected]:'')+'</p>':'')+'<div class="items">'+ids.map(i=>`<div class="line item">${tile(i)}<div class="grow"><b>${names[i]}</b><small>${sizes[i]}</small>${picked?value(selected,i)+(prices[selected][i]?'<span class="green">'+won(prices[selected][i]*q[i])+'</span>':''):''}</div><div class="flex controls"><div class="step">${btn('minus'+i,icon('minus'),'',names[i]+' 수량 줄이기')}<b>${q[i]}</b>${btn('plus'+i,icon('plus'),'',names[i]+' 수량 늘리기')}</div>${btn('del'+i,icon('trash'),'delete',names[i]+' 삭제')}</div></div>`).join('')+'</div>'+(picked?note:'')+'</section>'
let summary='<div class="summary"><div><b class="green">'+title+'</b>'+(m?'<h3>'+full[0].name+(tied?' 외 '+(full.filter(x=>x.sum===best).length-1)+'곳 공동 최저':'')+'</h3><strong>'+won(best)+'</strong>':'')+(m>1&&!tied?'<p>다음 마트보다 '+won(full[1].sum-best)+' 저렴해요.</p>':'')+'<small>실제 매장 가격과 다를 수 있어요.</small></div>'+btn('go','마트별 합계 보기'+icon('right'),'cta wide')+'</div>'
let content='<div class="row"><h1>장바구니</h1><b class="green">'+n+'종 · 총 '+total+'개</b></div><p>가입 없이 이 기기에만 저장돼요.<br>브라우저 데이터를 지우면 사라져요.</p>'
if(undo)content+='<div role="status" class="row toast">'+names[undo[0]]+' 삭제됨'+btn('undo','되돌리기')+'</div>'
content+=!n?'<div class="empty">'+icon('cart')+'<h2>아직 담은 상품이 없어요</h2><p>상품을 담고 한 마트에서 살 때의 합계를 비교해 보세요.</p>'+btn('more','상품 찾기','cta wide')+'</div>':off?'<div class="summary"><div><b>오프라인</b><p>목록은 볼 수 있어요. 연결되면 합계를 다시 계산해요.</p></div></div>'+list:a?'<div class="A">'+stores+list+'</div>':'<div class="B"><div class="tabs">'+btn('edit','담은 상품',compare?'':'on')+btn('compare','마트별 합계',compare?'on':'')+'</div>'+(compare?picked?list:stores:summary+list)+'</div>'
if(entry){
let action=btn('add',icon(q[0]?'check':'cart')+(q[0]?'담김 · '+q[0]+'개':'담기'),a?'cta':'outline')
content=home?'<button class="outline wide">'+icon('search')+'상품 검색</button><h2 class="rule">우리 동네 가격</h2>':'<div class="flex">'+tile(0).replace('tile','tile big')+'<div class="grow"><h2>목장 흰우유</h2><p>국산 · 1,000mL</p></div>'+(!a?action:'')+'</div>'+(added?'<div class="row toast" role="status">1개 담았어요'+btn('view','장바구니 보기')+'</div>':'')+'<div class="actions">'+btn('other',check?'가격 수정':icon('scan')+'가격 체크','outline')+(a?action:'')+'</div>'+(check?'<p>입력한 가격</p><strong>3,080원</strong><div class="summary"><b>확인된 마트 4곳 기준</b><h2>최저가보다 190원 비싸요</h2><p>평균 3,018원 · 최저 2,890원</p></div>':'<div class="flex prices"><div class="green">최저 일반가<br><strong>2,890원</strong></div><div>평균 일반가<br><strong>3,018원</strong></div></div><div class="tabs"><button class="on">일반가</button><button>행사·조건부</button><button>다른 상품</button><button>가격 이력</button></div>')+'<h2 class="rule">마트별 일반가</h2>'
content+= [1,0,3,2].map(j=>'<div class="line">'+(home?tile(0):'')+'<div class="grow"><b>'+(home?'목장 흰우유':shops[j])+'</b><small>'+(home?shops[j]+' · ':'')+'1,000mL'+(j===1?' · 행사':'')+'</small></div><strong>'+won(prices[j][0])+'</strong></div>').join('')+note
}
app.innerHTML=top+'<main class="'+(entry?'entry':'')+'">'+content+'</main>'+nav
ids.forEach(i=>{if(!document.getElementById('minus'+i))return;document.getElementById('minus'+i).disabled=q[i]<=1;document.getElementById('plus'+i).disabled=q[i]>=99})
}
app.onclick=e=>{
const id=e.target.closest('button')?.id;if(!id)return
let i=Number(id.slice(-1)),focus=id
if(id==='more'){entry=true;added=false;undo=null}
else if(['view','cart'].includes(id)||id==='add'&&q[0]){entry=false;selected=-1;compare=false}
else if(id==='add'){q[0]=1;added=true}
else if(id==='undo'){q[undo[0]]=undo[1];undo=null}
else if(id.startsWith('store')){selected=selected===i?-1:i;if(!a)focus='switch'}
else if(['go','compare','switch','edit'].includes(id)){compare=id!=='edit';selected=-1;focus=compare?'compare':'edit'}
else if(id.startsWith('del')){undo=[i,q[i]];q[i]=0;focus='undo'}
else if(/^(plus|minus)/.test(id))q[i]+=id.startsWith('plus')?1:-1
else return
render();const target=document.getElementById(focus);if(target&&!target.disabled)target.focus();else if(target)document.getElementById((id.startsWith('plus')?'minus':'plus')+i).focus();else scrollTo(0,0)
}
render()
