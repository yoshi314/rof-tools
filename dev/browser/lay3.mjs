import {sleep,js,shot,idle,find,click,seek,cmd,info} from './head.mjs';
const until=async(e,m=600)=>{for(let i=0;i<m&&(await js(e))!==true;i++)await sleep(100);};
const wait=async()=>{await sleep(300);await idle();await sleep(1500);};
const size=async(w,h)=>{await cmd('Emulation.setDeviceMetricsOverride',{width:w,height:h,deviceScaleFactor:1,mobile:false});await sleep(1000);};
const over=async n=>console.log(n,await js(`(()=>{const r=i=>{const e=document.getElementById(i);return e.hidden?null:e.getBoundingClientRect()};const p=r('stage'),v=r('view'),y=r('player'),m=document.querySelector('main').getBoundingClientRect();return 'picture '+Math.round(p.width)+'x'+Math.round(p.height)+' bottom '+p.bottom+' buttons '+(v&&v.top)+' player '+(y&&y.top+'-'+y.bottom)+' page '+m.bottom+' overlap '+!!((v&&v.top<p.bottom)||(y&&y.top<p.bottom))+' canvas '+document.querySelector('#stage canvas').clientHeight})()`));
const pick=async(q,name)=>{await find(q,'model');await click(await js(`[...document.querySelectorAll('#list button')].findIndex(b=>b.innerText.startsWith(${JSON.stringify(name)}))`));await wait();};

const h=async n=>{const r=await js(`(()=>{const p=document.getElementById('stage').getBoundingClientRect(),y=document.getElementById('player');return Math.round(p.width)+'x'+p.height.toFixed(1)+' player '+getComputedStyle(y).visibility+' '+y.offsetHeight})()`);console.log(n,r);};
const anim=async i=>{await js(`document.querySelectorAll('#animations button')[${i}].click()`);await wait();};
for(const [w,g] of [[1200,700],[900,600],[1600,900]]){await size(w,g);await pick('bazooka dwellest','Bazooka');await h(w+' still');if(w==1200)await shot('l0');await anim(2);await h(w+' moving');if(w==1200)await shot('l1');await anim(0);await h(w+' stopped');}
await size(1200,700);await pick('zephyr','Zephyr');await h('zephyr still');await anim(2);await h('zephyr moving');await pick('1191.45','1191');await h('gun');
await js(`document.querySelector('[data-kind=sound]').click()`);await sleep(600);await find('','sound');await click(0);await sleep(1200);await h('sound');
await js(`document.querySelector('[data-kind=voice]').click()`);await sleep(500);await until(`!document.getElementById('count').textContent.startsWith('Reading')`);await find('sullivan english','voice');await click(0);await wait();await h('voice');process.exit(0);
