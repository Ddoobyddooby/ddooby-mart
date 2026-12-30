const {chromium}=require('playwright-core'),fs=require('fs'),assert=require('assert')
;(async()=>{
const browser=await chromium.launch({channel:'chrome'})
try{
let index='<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>T27 가격 이력</title><link rel="stylesheet" href="style.css"><main><h1 style="margin:30px 0">가격 이력 시안</h1><div class="columns" style="grid-template-columns:repeat(auto-fit,minmax(min(100%,350px),1fr))">'
const p=await browser.newPage()
p.on('pageerror',e=>{throw e})
for(const v of ['A','B']){
index+='<section><h2>'+v+' · '+(v==='A'?'상품 상세 탭':'별도 화면')+'</h2>'
for(const [s,label] of Object.entries({base:'기본',year:'1년',six:'마트 6곳',one:'한 건',empty:'이력 없음',past:'이전 기록만',promo:'행사·조건부만',unit:'단위가격',long:'긴 이름',selected:'점 선택'}))for(const width of s==='base'?[390,1280]:[s==='long'?320:390]){
const url='history.html?v='+v+'&s='+s,file=v+'-'+s+'-'+width+'.png'
await p.setViewportSize({width,height:width===1280?900:844})
await p.goto(require('url').pathToFileURL(__dirname+'/'+url.split('?')[0])+'?'+url.split('?')[1])
await p.evaluate(()=>document.fonts.ready)
assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth&&[...document.querySelectorAll(".grid span")].every(el=>el.offsetHeight<20)&&[...document.querySelectorAll('.dot')].every(b=>b.offsetWidth>=44&&b.offsetHeight>=44)),file)
assert.equal(await p.locator('.dot').count(),({base:11,year:20,one:1,empty:0,past:0,promo:0,six:20})[s]??11)
await p.setViewportSize({width,height:await p.evaluate(()=>document.documentElement.scrollHeight)})
await p.screenshot({path:file,fullPage:true})
index+='<div class="pair"><a href="'+url+'">'+label+' · '+width+'</a><a href="'+file+'">PNG</a></div>'
if(s==='base'&&width===390)index+='<a href="'+url+'"><img style="width:100%;height:835px;object-fit:cover;object-position:top;border:1px solid #ddd" src="'+file+'"></a>'
if(s==='past'){await p.locator('.solid').click();assert.equal(await p.locator('.dot').count(),9)}
if(s==='base'||s==='year'){
await p.locator('.dot').first().click()
if(await p.locator('.chooser').count())await p.locator('.chooser button').first().click()
assert.equal(await p.locator('.picked').count(),1)
assert.equal(await p.locator('.picked').innerText(),await p.locator('.summary .row').innerText())
await p.getByText('선택 해제').click()
await p.locator('.seg button').last().click();assert.equal(await p.locator('.dot').count(),20)
}
}
index+='</section>'
}
fs.writeFileSync('index.html',index+'</div></main></html>')
}finally{await browser.close()}
})()
