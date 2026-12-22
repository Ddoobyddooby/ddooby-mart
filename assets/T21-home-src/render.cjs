const {chromium}=require('./.tools/node_modules/playwright-core')
const url=require('url').pathToFileURL(__dirname+'/index.html').href
;(async()=>{
const browser=await chromium.launch({channel:'chrome'})
try{
const page=await browser.newPage()
for(const width of [320,390,1280]){
for(const name of width===1280?['desktop']:['A','B','empty','unsupported','region','region-other']){
await page.setViewportSize({width,height:width===1280?900:844})
await page.goto(url+'?'+name)
await page.evaluate(()=>document.fonts.ready)
console.log(width,name,await page.evaluate(()=>{
let btn=[...document.querySelectorAll('button')],els=[...document.querySelectorAll('body *:not(script)')].filter(x=>x.clientWidth)
return [document.body.scrollWidth,els.filter(x=>x.scrollWidth>x.clientWidth+1||x.scrollHeight>x.clientHeight+1).map(x=>x.className),btn.filter(x=>x.offsetWidth<44||x.offsetHeight<44).length,document.querySelector('.history')?.getBoundingClientRect().bottom,document.body.scrollHeight]
}))
if(width!==320)await page.screenshot({path:name+'.png'})
if(['A','B'].includes(name)){
console.log('last recent gap',await page.evaluate(()=>{window.scrollTo(0,document.body.scrollHeight);return document.querySelector('nav').getBoundingClientRect().top-document.querySelector('.history').getBoundingClientRect().bottom}))
await page.evaluate(()=>window.scrollTo(0,0))
}
if(width===390&&['A','B'].includes(name)) {
await page.addStyleTag({content:'nav{position:static}main{padding-bottom:20px}'})
await page.screenshot({path:name+'-full.png',fullPage:true})
}
}}
await page.goto(url+'?A')
for(const sel of ['.bar button','.choice:nth-of-type(2)','.primary','.unsupported button','.choice','.primary']){
await page.locator(sel).first().click({timeout:2500})
console.log(page.url().split('?').pop())
}
await page.setViewportSize({width:874,height:936})
await page.goto('about:blank')
await page.setContent(`<!doctype html><base href="${url}"><style>body{background:#e6eee9;display:flex;gap:30px;margin:24px 32px;font:700 20px 'Apple SD Gothic Neo',sans-serif;color:#123c31}img{display:block;margin-top:14px;box-shadow:0 3px 12px #133c3015}</style><div>A　가격 비교 중심<img src="data:image/png;base64,${require('fs').readFileSync('A.png','base64')}"></div><div>B　구매 조건과 출처 중심<img src="data:image/png;base64,${require('fs').readFileSync('B.png','base64')}"></div>`)
await page.screenshot({path:'compare.png'})
}finally{await browser.close()}
})()
