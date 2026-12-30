const paths={
pin:'M20 10Q20 15 12 22Q4 15 4 10A8 8 0 1 1 20 10 M15 10a3 3 0 1 1-6 0a3 3 0 1 1 6 0',
down:'M6 9l6 6 6-6',right:'M9 6l6 6-6 6',back:'M14 5l-7 7 7 7',
tune:'M3 7h4m6 0h8M3 17h9m6 0h3M13 7a3 3 0 1 1-6 0a3 3 0 1 1 6 0M18 17a3 3 0 1 1-6 0a3 3 0 1 1 6 0',
search:'M17 10a7 7 0 1 1-14 0a7 7 0 1 1 14 0M15 15l6 6',
home:'M3 10l9-8 9 8v11h-6v-7H9v7H3Z',compare:'M3 7h18l-4-4M21 17H3l4 4',scan:'M3 8V4h4m10 0h4v4M3 16v4h4m10 0h4v-4M7 9v6m3-6v6m4-6v6m3-6v6',
tag:'M3 3h9l10 10-9 9L3 12Z M8 8h.3',shop:'M4 12v9h16v-9M5 3h14l3 7q-2 5-7 1-3 4-6 0-5 4-7-1ZM10 21v-6h4v6',paper:'M5 3h14v18l-3-2-4 2-4-2-3 2ZM9 8h6m-6 4h6',check:'M4 12l5 5L20 6',clock:'M21 12a9 9 0 1 1-18 0a9 9 0 1 1 18 0M12 7v5l4 2'}
const icon=(k,s='')=>`<svg aria-hidden="true" class="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[k]}"/></svg>`
const food={
carrot:'<path fill="#319061" d="M22 17Q12 1 22 3L26 11Q31 -3 34 5L30 12Q44 9 36 17L26 20Z"/><path fill="#ff8637" d="M3 36Q13 3 25 15T3 36"/><path stroke="#ca4e22" stroke-width="2" d="M13 17l5 4m-8 3 4 3"/>',
meat:'<path fill="#b93438" d="M4 23L21 7Q37 4 38 21Q37 34 12 36Q3 36 4 23"/><path fill="#ff8276" stroke="#fbdac0" stroke-width="2" d="M5 21Q16 1 30 6Q45 18 26 26Q0 38 5 21Z"/><circle cx="25" cy="15" r="5" fill="#fff3da"/><path d="M10 26L18 16" stroke="white" stroke-width="2"/>',
milk:'<path fill="#fbfeff" stroke="#5e92b6" d="M13 4h15v5l5 7v20H8V16l5-7Z"/><path fill="#4096da" d="M13 3h15v5H13ZM8 19h25v14H8Z"/><path fill="#1269ad" d="M25 16l3-7 5 7v20h-8Z"/><path fill="white" d="M16 21q-8 9 0 10 8-1 0-10"/>',
rice:'<path fill="#e1ab5d" d="M12 3h16l-3 7Q40 35 29 37H10Q0 34 15 10Z"/><path stroke="#8a5120" stroke-width="3" d="M12 10h16"/><ellipse cx="20" cy="25" rx="10" ry="8" fill="#fff7de"/><path stroke="#569541" stroke-width="2" d="M20 30V19m0 6-5-4m5 6 5-5"/>',
egg:'<path fill="#d99550" d="M4 24C3 11 16 -2 23 12S7 39 4 24"/><path fill="#fffdf7" stroke="#deb98a" d="M16 25C16 14 27 4 33 13S41 33 29 36Q16 37 16 25"/><circle cx="27" cy="26" r="7" fill="#ffb11b"/>',
onion:'<path fill="#659943" d="M21 14L11 2Q20 3 21 10Q23 0 30 2L24 14Z"/><path fill="#e68b32" d="M20 8Q45 23 31 34Q20 41 9 34Q-5 23 20 8"/><path fill="#ffca63" d="M20 9Q4 26 17 36Q34 37 20 9"/><path stroke="#fff0bb" stroke-width="3" fill="none" d="M15 16Q8 24 12 29"/>'}
const art=k=>`<svg class="art" aria-hidden="true" viewBox="0 0 40 40">${food[k]}</svg>`
const bottom=`<nav><div>${['홈','가격비교','가격 체크','할인','마트'].map((n,i)=>`<button ${i!==1?'':'aria-current="page"'}>${icon(['home','compare','scan','tag','shop'][i])}${n}</button>`).join('')}</div></nav>`
Object.assign(paths,{cart:'M3 10h18l-2 10H5ZM7 10l4-7m6 7-4-7M9 14v2m6-2v2',trash:'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',plus:'M5 12h14M12 5v14',minus:'M5 12h14'})
Object.assign(food,{
tofu:'<path fill="#cf994d" d="M3 15l21-7 13 7v13l-21 7-13-7Z"/><path fill="#fffdf6" d="M3 15l21-7 13 7-21 8Z"/><path fill="#f2cd8f" d="M3 15l13 8v12L3 28Z"/>',
ramen:'<path fill="#d94a33" d="M4 5h32v30H4z"/><circle cx="20" cy="20" r="12" fill="#fff5cd"/><path stroke="#e5a631" stroke-width="3" fill="none" d="M12 17q4-4 8 0t8 0m-16 6q4-4 8 0t8 0"/>',
oil:'<path fill="#ffc337" d="M16 6h9v7l5 5v18H11V18l5-5Z"/><path fill="#3c915e" d="M15 3h11v6H15zM11 20h19v11H11z"/><circle cx="20" cy="25" r="4" fill="white"/>',
green:'<path stroke-width="6" stroke="#429659" d="M18 23l5-20m-4 19L36 8M17 26L14 7"/><path stroke-width="8" stroke="#a6d573" d="M8 36l13-17"/><path stroke-width="7" stroke="white" d="M7 37l8-10"/>'})
