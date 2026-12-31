import {sleep,js,shot,idle,find,click,seek,info} from './head.mjs';
await js(`document.querySelector('[data-kind=scene]').click()`);for(let i=0;i<60;i++){await sleep(300);if(await js(`document.querySelectorAll('#list button').length`))break;}
await find('00000011','scene');await click(0);await sleep(300);await idle();let k=0;for(const t of [3,12,20,30,45,60]){await seek(t);await sleep(1300);await shot('q'+(k++));}
process.exit(0);
