const fs=require('fs'),assert=require('assert')
const modules='../../node_modules/.pnpm/'
const sharp=require(modules+fs.readdirSync(modules).find(n=>n.startsWith('sharp@'))+'/node_modules/sharp')
;(async()=>{
let s='<svg width="920" height="800" xmlns="http://www.w3.org/2000/svg"><rect width="920" height="800" fill="#fff"/>'
const label=(x,y,t,size=18,c='#142f27',w=600)=>s+='<text x="'+x+'" y="'+y+'" text-anchor="middle" font-family="Apple SD Gothic Neo, sans-serif" font-size="'+size+'" fill="'+c+'" font-weight="'+w+'">'+t+'</text>'
const layers=[]
label(460,53,'동네 장보기   /   앱 아이콘',29)
for(const [i,v] of ['A','B'].entries()){
 const src=fs.readFileSync(v+'.svg','utf8')
 for(const n of [512,192,180,48,32]){
  const file=v+'-'+(n===180?'apple-':'')+n+'.png'
  await sharp(Buffer.from(src),{density:288}).resize(n).removeAlpha().png().toFile(file)
  const {data,info}=await sharp(file).raw().toBuffer({resolveWithObject:true})
  assert(info.width===n&&info.height===n&&info.channels===3)
  if(n===512){
   let max=0
   for(let k=0;k<512*512;k++)if(!data.subarray(k*3,k*3+3).equals(data.subarray(0,3)))max=Math.max(max,Math.hypot(k%512-255.5,(k>>9)-255.5))
   console.log(v,max)
   assert(max+1<204.8)
   fs.copyFileSync(file,v+'-maskable-512.png')
  }
 }
 const x=240+i*440
 label(x,109,i?'B    동네 할인 핀':'A    과일 장바구니',23)
 for(const j of [0,1]){
  const y=132+j*226,c=j?'#fff':'#142f27'
  s+='<rect x="'+(x-210)+'" y="'+y+'" width="420" height="210" rx="26" fill="'+(j?'#203530':'#edf2ef')+'"/>'
  for(const a of [0,1]){
   const cx=x+(a?96:-96)
   label(cx,y+33,a?'둥근 사각형':'원형',15,j?'#b1cdc2':'#526860')
   label(cx,y+184,'동네 장보기',17,c)
   const mask=Buffer.from('<svg width="104" height="104" xmlns="http://www.w3.org/2000/svg"><rect width="104" height="104" rx="'+(a?24:52)+'"/></svg>')
   layers.push({left:cx-52,top:y+49,input:await sharp(v+(a?'-apple-180':'-maskable-512')+'.png').resize(104).composite([{input:mask,blend:'dest-in'}]).png().toBuffer()})
  }
 }
 for(const [k,n] of [48,32].entries()){
  const cx=x+(k?96:-96)
  label(cx,625,n+' px',16)
  for(const j of [0,1]){
   if(j)s+='<rect x="'+(cx-72)+'" y="704" width="144" height="72" rx="16" fill="#203530"/>'
   layers.push({left:cx-n/2,top:666+74*j-n/2,input:v+'-'+n+'.png'})
  }
 }
}
await sharp(Buffer.from(s+'</svg>')).composite(layers).png().toFile('comparison.png')
})()
