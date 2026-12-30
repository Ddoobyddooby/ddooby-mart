const {chromium}=require('playwright-core')
;(async()=>{
const browser=await chromium.launch({channel:'chrome'})
try{
const p=await browser.newPage()
p.on('pageerror',e=>{throw e})
for(const v of ['A','B'])for(const s of 'start input base low tie high above equal two one none onion-input onion zero blank long long-input'.split(' '))for(const width of s==='base'?[390,1280]:[s.startsWith('long')?320:390]){
await p.setViewportSize({width,height:width===1280?900:844})
await p.goto(require('url').pathToFileURL(__dirname+'/index.html')+'?v='+v+'&s='+s)
await p.evaluate(()=>document.fonts.ready)
if(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth||!document.querySelector('h1')||(/s=(one|none)/.test(location.search)&&/평균|%|최저|최고/.test(document.body.innerText))))throw Error(v+s)
await p.setViewportSize({width,height:await p.evaluate(()=>document.documentElement.scrollHeight)})
if(await p.evaluate(()=>document.querySelector('main').lastElementChild.getBoundingClientRect().bottom>document.querySelector('nav').getBoundingClientRect().top||[...document.querySelectorAll('.solid')].some(b=>getComputedStyle(b).color===getComputedStyle(b).backgroundColor)))throw Error('overlap '+v+s)
await p.screenshot({path:v+'-'+s+'-'+width+'.png',fullPage:true})
if(s==='base'){
if(!Number(await p.getByText('3.1% 싸요').count()))throw Error('rate')
if(v==='A')await p.getByText('가격 수정').click()
await p.locator('input').fill('3180');await p.locator('form button').click()
await p.getByText('평균과 같아요').waitFor({timeout:1500})
}
}
}finally{await browser.close()}
})()
