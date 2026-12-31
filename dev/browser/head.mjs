import fs from 'fs';
export const sleep=ms=>new Promise(r=>setTimeout(r,ms));
let t; for(let i=0;i<40;i++){try{t=(await (await fetch('http://127.0.0.1:9333/json')).json()).find(x=>x.type==='page');if(t)break;}catch{} await sleep(500);}
const ws=new WebSocket(t.webSocketDebuggerUrl); await new Promise(r=>ws.onopen=r); let id=0; const wait=new Map();
ws.onmessage=m=>{const d=JSON.parse(m.data); if(d.id){wait.get(d.id)(d);} else if(d.method==='Runtime.exceptionThrown') console.log('EXCEPTION',d.params.exceptionDetails.exception?.description?.slice(0,400)); else if(d.method==='Runtime.consoleAPICalled'&&['error','warning'].includes(d.params.type)) console.log('CONSOLE',d.params.type,JSON.stringify(d.params.args.map(a=>a.value)).slice(0,300));};
export const cmd=(method,params={})=>new Promise(r=>{wait.set(++id,r);ws.send(JSON.stringify({id,method,params}));});
export const js=async e=>{const r=await cmd('Runtime.evaluate',{expression:e,awaitPromise:true,returnByValue:true,userGesture:true}); return r.result.exceptionDetails?'ERR '+r.result.exceptionDetails.exception?.description:r.result.result.value;};
export const shot=async n=>{const r=await cmd('Page.captureScreenshot',{format:'png'});fs.writeFileSync(n+'.png',Buffer.from(r.result.data,'base64'));};
await cmd('Runtime.enable');await cmd('Page.enable');await cmd('Emulation.setDeviceMetricsOverride',{width:1200,height:700,deviceScaleFactor:1,mobile:false});
await cmd('Page.navigate',{url:'http://127.0.0.1:8791/'});await sleep(1500);
export const status=()=>js(`document.getElementById('status').textContent`);
export const idle=async(max=480)=>{for(let i=0;i<max;i++){await sleep(250); if(!(await status()).match(/^(Converting|Looking|Waiting|Loading)/))break;}};
export const find=(q,k)=>js(`(async()=>{document.querySelector('[data-kind=${k}]').click();for(let i=0;i<60&&!document.querySelector('#list button');i++)await new Promise(r=>setTimeout(r,250));const s=document.getElementById('search');s.value=${JSON.stringify(q)};s.dispatchEvent(new Event('input'));return document.getElementById('count').textContent+' | '+[...document.querySelectorAll('#list button')].slice(0,4).map(b=>b.innerText.replace(/\\n/g,' / ')).join(' | ')})()`);
export const click=i=>js(`document.querySelectorAll('#list button')[${i}].click()`);
export const seek=t=>js(`{const x=document.getElementById('time');x.value=${t};x.dispatchEvent(new Event('input'))}`);
export const info=()=>js(`document.querySelector('h1').textContent+' | '+document.getElementById('clock').textContent+' | sub: '+document.getElementById('subtitle').textContent+' | '+document.getElementById('play').textContent+' | status: '+document.getElementById('status').textContent`);
