import {sleep,js,shot,idle,find,click} from './head.mjs';
const until=async(e,m=600)=>{for(let i=0;i<m&&(await js(e))!==true;i++)await sleep(100);};
await find('zephyr','model');await click(await js(`[...document.querySelectorAll('#list button')].findIndex(b=>b.innerText.startsWith('Zephyr'))`));await idle();await sleep(1800);await shot('c8');
await js(`document.querySelector('[data-kind=voice]').click()`);await sleep(500);await until(`!document.getElementById('count').textContent.startsWith('Reading')`);await find('sullivan english','voice');await click(0);await sleep(300);await idle();await sleep(1500);await shot('c9');process.exit(0);
