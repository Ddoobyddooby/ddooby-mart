const {chromium}=require('playwright-core'),fs=require('fs'),assert=require('assert')
;(async()=>{
const browser=await chromium.launch({channel:'chrome'})
try{
const p=await browser.newPage()
p.on('pageerror',e=>{throw e})
let html=`<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>장바구니 두 안 비교</title><link rel="stylesheet" href="style.css"><style>body{max-width:1110px;padding:28px;background:none}article{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}iframe{width:100%;max-width:390px;height:800px;border:1px solid var(--b);border-radius:14px;background:white}a{padding:0 8px}section{min-width:0}h2{margin:14px 0}section div{border-bottom:1px solid var(--b)}@media(max-width:740px){article{display:block}body{padding:14px}}</style><body><h1>장바구니와 마트별 합계</h1><p>수량과 마트를 바꿔 보세요. 화면 이름을 누르면 원본이 열립니다.</p><article>`
for(const v of ['A','B']){
html+='<section><h2>'+(v==='A'?'A · 합계 먼저, 내역 펼치기':'B · 목록 먼저, 마트 선택')+'</h2><iframe title="'+v+'" src="cart.html?v='+v+'"></iframe>'
for(const [s,label] of Object.entries({base:'기본',...(v==='B'?{compare:'마트 선택'}:{}),detail:'초록바구니마트',missing:'하늘식자재',tie:'공동 최저',one:'한 곳',none:'전체 확인 불가',empty:'빈 목록',long:'긴 이름',deleted:'삭제 직후',offline:'오프라인',product:'상세 담기',productAdded:'상세 담은 직후',product8:'상세 이미 담김',check:'결과 담기',checkAdded:'결과 담은 직후',check8:'결과 이미 담김',home0:'홈 0종',home8:'홈 8종',home50:'홈 50종',product0:'상세 0종',product50:'상세 50종'})){
const url='cart.html?v='+v+'&s='+s
html+='<div><a href="'+url+'">'+label+'</a>'
for(const width of s==='long'?[320]:['base','detail','compare'].includes(s)?[390,1280]:[390]){
const file=v+'-'+s+'-'+width+'.png'
await p.setViewportSize({width,height:width===1280?900:844})
await p.goto('file://'+process.cwd()+'/'+url)
await p.evaluate(()=>document.fonts.ready)
const errors=await p.evaluate(()=>[...document.querySelectorAll('button')].filter(b=>b.offsetWidth<44||b.offsetHeight<44||b.scrollWidth>b.clientWidth+6).map(b=>b.id))
if(errors.length)console.log(file,errors)
assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),file)
assert(!errors.length,file);if(s==='base')assert((await p.innerText('main')).includes('36,430원'))
let h=await p.evaluate(()=>document.documentElement.scrollHeight)
await p.setViewportSize({width,height:h})
await p.screenshot({path:file,fullPage:true})
html+='<a href="'+file+'">'+width+' PNG</a>'
}}
html=html.replace(/(PNG<\/a>)(?=<div>|$)/g,'$1</div>')+'</section>'
await p.goto('file://'+process.cwd()+'/cart.html?v='+v)
for(const [key,expected] of [['plus0','11개'],['minus0','10개'],['del0','7종'],['undo','8종']]){
await p.focus('#'+key);await p.keyboard.press('Enter');assert((await p.innerText('main')).includes(expected))}
if(v==='B')await p.click('#go')
await p.click('#store2');assert((await p.innerText('main')).includes('10일 전 3,690원'))
}
fs.writeFileSync('index.html',html+'</article>')
console.log('done')
}finally{await browser.close()}
})()
