const {chromium}=require('playwright-core')
;(async()=>{
const browser=await chromium.launch({channel:'chrome'})
try{
const p=await browser.newPage()
p.on('pageerror',e=>{throw e})
for(const v of ['A','B']) for(const s of ['base','one','promo','past','empty','fresh','long',...(v==='B'?['deals','other']:[])]){
for(const width of s==='base'?[390,1280]:[s==='long'?320:390]){
await p.setViewportSize({width,height:width===1280?900:844})
await p.goto(require('url').pathToFileURL(__dirname+'/index.html')+'?v='+v+'&s='+s+'&tab='+({deals:1,other:2}[s]||0))
await p.evaluate(()=>document.fonts.ready)
if(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth||!document.querySelector('h1')||((location.search.includes('s=one')||location.search.includes('s=empty'))&&document.body.innerText.includes('평균'))))throw Error(v+s)
await p.screenshot({path:v+'-'+s+'-'+width+'.png',fullPage:true})
if(v==="B"&&s==="base"&&width===390)for(const idx of [1,2,0]){await p.locator("[data-tab]").nth(idx).click();if(!await p.locator([".primary",".offers",".others"][idx]).isVisible())throw Error("tabs")}
for(const b of await p.locator('.more:visible').all()){await b.click({timeout:3000});if(!await b.evaluate(el=>!el.previousElementSibling.hidden))throw Error('expand')}
}
}
}finally{await browser.close()}
})()
