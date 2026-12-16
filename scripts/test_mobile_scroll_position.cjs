const fs=require('fs'),assert=require('assert');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
// The view stays at the bottom while later layout changes resize the conversation (content-visibility size
// guesses replaced by real heights, a warning above the composer), and loading the oldest page keeps what is
// on screen in place even though the "load older" button disappears.
const T='33333333-3333-3333-3333-333333333333';
const page1=[],older=[];
for(let i=0;i<30;i++)page1.push({id:'a'+i,role:'assistant',phase:'commentary',text:'第 '+i+' 段说明\n'+'内容 '.repeat(20+(i%5)*30)},{id:'c'+i,role:'command',phase:'command',text:'$ step '+i+'\n'+'output\n'.repeat(8)});
page1.push({id:'final',role:'assistant',phase:'final_answer',text:'## 结论\n\n'+'- 一条要点\n'.repeat(12)});
for(let i=0;i<10;i++)older.push({id:'o'+i,role:'assistant',phase:'commentary',text:'更早 '+i+'\n'+'内容 '.repeat(40)});
async function newPage(browser,viewport){
 const page=await browser.newPage(viewport);page.setDefaultTimeout(5000);
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
 await page.route('**/*',route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
  if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
  if(path==='/api/codex/projects')return route.fulfill({json:{projects:[{id:'p',name:'proj',threads:[{id:T,title:'Long',status:{type:'idle'}}]}]}});
  // No models answer: the page shows a warning above the composer after the history is drawn.
  if(path==='/api/codex/threads/'+T)return route.fulfill({json:url.searchParams.get('cursor')?{messages:older,next_cursor:null}:{messages:page1,next_cursor:'older'}});
  return route.fulfill({json:{}});
 });
 await page.goto('http://workanywhere.test/');
 // Safari has no scroll anchoring; switch Chromium's off so the test sees what an iPhone sees.
 await page.addStyleTag({content:'#history{overflow-anchor:none}'});
 await page.waitForFunction(id=>typeof findThread==='function'&&!!findThread(id),T);
 return {page,errors};
}
const distance=page=>page.evaluate(()=>{const v=document.querySelector('#history');return v.scrollHeight-v.scrollTop-v.clientHeight});
// Headless Chromium draws frames only on demand, and ResizeObserver callbacks run with a frame: wait for two
// frames before each reading, as a real screen would have drawn them, or the reading can come first.
const frames=page=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
async function settle(page){let last=-1;for(let i=0;i<40;i++){await page.waitForTimeout(50);await frames(page);const d=await distance(page);if(d===last)return d;last=d}return last}

async function check(page,label){
 await page.evaluate(id=>{const f=findThread(id);return openThread(f.project,f.thread)},T);
 await page.waitForSelector('[data-message-id="final"]');
 assert((await settle(page))<4,label+': a freshly opened long conversation ends at the bottom, got '+await distance(page)+'px above it');
 // The composer area grows after the history is drawn: still at the bottom.
 await page.evaluate(()=>{const r=$('reply');r.value='一\n二\n三\n四';resizeReply()});
 assert((await settle(page))<4,label+': a taller composer keeps the view at the bottom');
 await page.evaluate(()=>{const r=$('reply');r.value='';resizeReply()});
 // Scrolled up: layout changes must not pull the view back down.
 await page.evaluate(()=>{const v=$('history');v.scrollTop=v.scrollHeight/2;v.dispatchEvent(new Event('scroll'))});
 await page.waitForFunction(()=>!stickToBottom);
 await settle(page);
 const onScreen=()=>page.evaluate(()=>{
  const v=$('history'),top=v.getBoundingClientRect().top;
  const node=[...document.querySelectorAll('#messages > [data-message-id]')].find(n=>n.offsetHeight&&n.getBoundingClientRect().top>=top);
  return {id:node.dataset.messageId,top:node.getBoundingClientRect().top};
 });
 const before=await onScreen();
 await page.evaluate(()=>{const r=$('reply');r.value='一\n二\n三';resizeReply()});
 await page.waitForTimeout(200);
 const moved=await page.evaluate(id=>document.querySelector(`[data-message-id="${id}"]`).getBoundingClientRect().top,before.id)-before.top;
 assert(Math.abs(moved)<=2,label+`: a reader who scrolled up was moved by ${moved}px`);
 await page.evaluate(()=>{const r=$('reply');r.value='';resizeReply()});
 // Loading the oldest page hides the "load older" button; what is on screen must not move.
 const anchor=await page.evaluate(()=>{
  const v=document.querySelector('#history'),top=v.getBoundingClientRect().top;
  // A just-loaded image may pin to the bottom in the same frame as the first upward scroll.
  scrollToBottom(false);
  v.scrollTop=0;v.dispatchEvent(new Event('scroll'));
  const node=[...document.querySelectorAll('#messages > [data-message-id]')].find(n=>n.offsetHeight&&n.getBoundingClientRect().top>=top);
  return {id:node.dataset.messageId,top:node.getBoundingClientRect().top};
 });
 await page.waitForSelector('[data-message-id="o9"]',{state:'attached'});
 await page.waitForFunction(()=>$('older').classList.contains('hidden'));
 await page.waitForTimeout(100);
 const after=await page.evaluate(id=>document.querySelector(`[data-message-id="${id}"]`).getBoundingClientRect().top,anchor.id);
 assert(Math.abs(after-anchor.top)<=2,label+`: loading the oldest page moved the view by ${after-anchor.top}px`);
 // When an older image finishes loading, its message grows above the reader.
 await page.locator('[data-message-id="o9"]').evaluate(el=>{el.style.paddingBottom='135px'});
 await frames(page);
 const late=await page.evaluate(id=>document.querySelector(`[data-message-id="${id}"]`).getBoundingClientRect().top,anchor.id);
 assert(Math.abs(late-anchor.top)<=2,label+': late growth above the reader keeps the same message in view');
 const newTop=await page.locator('#history').evaluate(v=>{v.scrollTop+=80;v.dispatchEvent(new Event('scroll'));return v.scrollTop});
 await page.locator('[data-message-id="o9"]').evaluate(el=>{el.style.paddingBottom='220px'});
 await frames(page);
 assert.equal(await page.locator('#history').evaluate(v=>v.scrollTop),newTop,label+': continuing to scroll releases the previous anchor');
}

async function checkPaging(browser,options,mobile){
 let release,attempts=[];
 const gate=new Promise(resolve=>release=resolve);
 const first={id:'start',role:'assistant',text:'Short page'};
 const middle={id:'middle',role:'user',text:'Older line\n'.repeat(50)};
 const {page,errors}=await newPage(browser,options);
 try{
  await page.route('**/threads/'+T+'**',async route=>{
   const cursor=new URL(route.request().url()).searchParams.get('cursor');
   if(!cursor)return route.fulfill({json:{messages:[first],next_cursor:'middle'}});
   attempts.push(cursor);
   if(cursor==='middle'){
    await gate;
    return route.fulfill({json:{messages:[middle,first],next_cursor:'oldest'}});
   }
   if(attempts.length===2)return route.fulfill({status:503,json:{error:'temporary'}});
   return route.fulfill({json:{messages:[{id:'oldest',role:'user',text:'Oldest'}],next_cursor:null}});
  });
  await page.evaluate(id=>{const f=findThread(id);return openThread(f.project,f.thread)},T);
  await settle(page);
  const history=page.locator('#history');
  assert(await history.evaluate(v=>v.scrollHeight<=v.clientHeight));
  assert.deepEqual(attempts,[],'a short first page stays put until the user asks');
  await history.evaluate((v,mobile)=>{
   for(let i=0;i<3;i++){
    if(mobile){
     for(const [type,clientY] of [['touchstart',50],['touchmove',100]]){
      const event=new Event(type);
      Object.defineProperty(event,'touches',{value:[{clientY,clientX:50}]});v.dispatchEvent(event);
     }
    }else v.dispatchEvent(new WheelEvent('wheel',{deltaY:-80}));
   }
  },mobile);
  await page.locator('#older:disabled').waitFor();
  await page.waitForFunction(()=>historyBusy===1);
  release();
  await page.locator('[data-message-id="middle"]').waitFor();
  assert.deepEqual(attempts,['middle']);
  assert.equal(await page.locator('[data-message-id="start"]').count(),1,'an overlapping page cannot duplicate messages');
  await frames(page);
  await history.evaluate(v=>{v.scrollTop=80;v.dispatchEvent(new Event('scroll'))});
  await page.getByRole('button',{name:/点击重试/}).waitFor();
  assert.deepEqual(attempts,['middle','oldest'],'a failed read waits for a retry');
  await page.locator('#older').click();
  await page.locator('[data-message-id="oldest"]').waitFor();
  await history.evaluate(v=>{v.scrollTop=0;v.dispatchEvent(new WheelEvent('wheel',{deltaY:-100}))});
  await frames(page);
  assert.deepEqual(attempts,['middle','oldest','oldest']);
  assert(await page.locator('#older').isHidden());
  assert.deepEqual(errors,[]);
 }finally{release();await page.close()}
}

(async()=>{
 const browser=process.env.TEST_WEBKIT?await webkit.launch():await chromium.launch({...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{}),headless:true});
 try{
  for(const [label,viewport] of [['phone',{viewport:{width:390,height:844},isMobile:true}],['desktop',{viewport:{width:1280,height:900}}]]){
   const {page,errors}=await newPage(browser,viewport);
   await check(page,label);
   assert.deepEqual(errors,[]);await page.close();
   await checkPaging(browser,viewport,label==='phone');
  }
  console.log('scroll position: ok');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exit(1)});
