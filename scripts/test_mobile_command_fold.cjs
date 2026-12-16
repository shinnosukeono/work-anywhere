const fs=require('fs'),assert=require('assert');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
// Consecutive tool calls fold into one summary row; see docs/superpowers/specs/2026-12-05-command-fold-design.md.
const T1='11111111-1111-1111-1111-111111111111',T2='22222222-2222-2222-2222-222222222222',T3='33333333-3333-3333-3333-333333333333';
const history={
 [T1]:[
  {id:'u1',role:'user',text:'检查一下'},
  {id:'a1',role:'assistant',phase:'commentary',text:'我先看一下'},
  {id:'c1',role:'command',phase:'command',text:'$ git status\nOn branch main'},
  {id:'c2',role:'command',phase:'command',text:'$ ls\nREADME.md\napp.py'},
  {id:'c3',role:'command',phase:'command',text:'$ npm test\n12 passing'},
  {id:'a2',role:'assistant',phase:'commentary',text:'再看文件'},
  {id:'c4',role:'command',phase:'command',text:'▶ Read · app.py'},
  {id:'c5',role:'command',phase:'command',text:'▶ Edit · app.py'},
  {id:'c6',role:'command',phase:'command',text:'▶ Edit · app.py'},
  {id:'a3',role:'assistant',phase:'final_answer',text:'完成了'}],
 [T2]:[{id:'b1',role:'assistant',phase:'final_answer',text:'另一条会话'}],
};
let t1Status='idle';// checkRunning flips it so the periodic list refresh agrees with the test
// T3: a long conversation with an older page, for the scroll checks.
const page3=[],older3=[];
for(let i=0;i<30;i++)page3.push({id:'t3a'+i,role:'assistant',phase:'commentary',text:'第 '+i+' 段说明\n'+'内容 '.repeat(20)},{id:'t3c'+i,role:'command',phase:'command',text:'$ step '+i+'\n'+'output\n'.repeat(8)});
for(let i=0;i<10;i++)older3.push({id:'t3o'+i,role:'assistant',phase:'commentary',text:'更早 '+i},{id:'t3oc'+i,role:'command',phase:'command',text:'$ old '+i+'\n'+'output\n'.repeat(8)});
function listing(mode){
 const threads=[T1,T2,T3].map((id,i)=>({id,title:['Fold','Other','Long'][i],status:{type:id===T1?t1Status:'idle'},updated_at:300-i,
  ...(mode==='multi'?{provider:'claude',model:'default',runtime_phase:'idle',queued_count:0}:{})}));
 return mode==='multi'
  ?{provider:'multi',device:'217',providers:[{id:'claude',name:'Claude Code',ready:true}],projects:[{id:'claude-p',name:'proj',provider:'claude',root:'/home/u/proj',threads}]}
  :{projects:[{id:'p',name:'proj',threads}]};
}
async function newPage(browser,mode,viewport){
 const page=await browser.newPage(viewport);page.setDefaultTimeout(5000);
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','claude')});
 await page.route('**/*',async route=>{
  const url=new URL(route.request().url()),path=url.pathname,id=path.split('/')[4];
  if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
  if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
  if(path==='/api/codex/projects')return route.fulfill({json:listing(mode)});
  if(path==='/api/codex/threads/'+T3)return route.fulfill({json:url.searchParams.get('cursor')?{messages:older3,next_cursor:null}:{messages:page3,next_cursor:'older'}});
  if(path.startsWith('/api/codex/threads/')&&history[id])return route.fulfill({json:{messages:history[id],next_cursor:null}});
  return route.fulfill({json:{}});
 });
 await page.goto('http://workanywhere.test/');
 await page.waitForFunction(id=>typeof findThread==='function'&&!!findThread(id),T1);
 return {page,errors};
}
const open=async(page,id)=>{
 await page.evaluate(id=>{const found=findThread(id);return openThread(found.project,found.thread)},id);
 const count=(id===T3?page3:history[id]).length;
 await page.waitForFunction(count=>document.querySelectorAll('#messages [data-message-id]').length>=count,count);
};
const heads=page=>page.locator('#messages > .command-group .command-group-text').allTextContents();
const fold=(page,id)=>page.locator(`[data-message-id="${id}"]`).getAttribute('data-fold');

async function checkSummaries(page,label){
 await open(page,T1);
 assert.deepEqual(await page.locator('#messages .bubble.assistant > .role').evaluateAll(labels=>labels.map(e=>e.hidden)),[false,true,false],label+': progress shares a label across commands and the final reply has its own');
 assert.equal(await page.locator('#messages .copy-message,#messages .message-actions').count(),0);
 assert.deepEqual(await heads(page),['运行了 3 条命令','读了 1 个文件 · 改了 1 个文件'],label+': one summary per run');
 for(const id of ['c1','c2','c3','c4','c5','c6']){
  assert.equal(await fold(page,id),'hidden',label+': '+id+' starts folded');
  assert.equal(await page.locator(`[data-message-id="${id}"]`).isVisible(),false,label+': '+id+' is hidden');
 }
 for(const id of ['u1','a1','a2','a3'])assert.equal(await page.locator(`[data-message-id="${id}"]`).isVisible(),true,label+': '+id+' stays visible');
 assert.equal(await page.locator('#messages > .command-group').first().getAttribute('aria-expanded'),'false');
 // The summary row sits directly before the first command of its run.
 assert.equal(await page.evaluate(()=>document.querySelector('[data-message-id="c1"]').previousElementSibling.classList.contains('command-group')),true);
 const summaries=await page.evaluate(()=>[
  commandSummary([{_rawText:'▶ Bash'},{_rawText:'$ ls'},{_rawText:'▶ Agent · review'},{_rawText:'▶ Write'},{_rawText:'▶ Write'}]),
  commandSummary([{_rawText:'▶ view_file · a.py'},{_rawText:'▶ Read · a.py'},{_rawText:'▶ Read · b.py'}])]);
 assert.deepEqual(summaries,['运行了 2 条命令 · 改了 2 个文件 · 其他 1 项','读了 2 个文件'],label+': categories and de-duplication');
}
async function checkExpand(page){
 await open(page,T1);
 const head=page.locator('#messages > .command-group').first(),c1=page.locator('[data-message-id="c1"]'),c3=page.locator('[data-message-id="c3"]');
 await head.click();
 assert.equal(await head.getAttribute('aria-expanded'),'true');
 for(const id of ['c1','c2','c3'])assert.equal(await fold(page,id),'line',id+' shows as one line');
 for(const id of ['c4','c5','c6'])assert.equal(await fold(page,id),'hidden','the other run stays folded');
 assert((await c1.boundingBox()).height<40,'a line item is one line tall');
 assert.equal(await c1.getAttribute('aria-expanded'),'false');
 await c3.click();
 assert.equal(await fold(page,'c3'),'open');
 assert.equal(await c3.getAttribute('aria-expanded'),'true');
 assert((await c3.boundingBox()).height>40,'an open item shows the whole output');
 // A click that ends a text selection inside the output keeps it open, so the output can be copied.
 await page.evaluate(()=>{
  const body=document.querySelector('[data-message-id="c3"] .message-body'),range=document.createRange();
  range.selectNodeContents(body);getSelection().removeAllRanges();getSelection().addRange(range);
  body.dispatchEvent(new MouseEvent('click',{bubbles:true}));
 });
 assert.equal(await fold(page,'c3'),'open','selecting text does not close the item');
 await page.evaluate(()=>getSelection().removeAllRanges());
 await c3.click();
 assert.equal(await fold(page,'c3'),'line');
 // Keyboard: Enter and Space toggle a line item.
 await c1.focus();await page.keyboard.press('Enter');
 assert.equal(await fold(page,'c1'),'open');
 await page.keyboard.press(' ');
 assert.equal(await fold(page,'c1'),'line');
 // State survives a full re-render of the history (the nodes are replaced).
 await c3.click();
 await page.evaluate(()=>{document.querySelector('[data-message-id="c3"]')._oldNode=true;return loadHistory(false)});
 await page.waitForFunction(()=>!document.querySelector('[data-message-id="c3"]')._oldNode);
 assert.equal(await fold(page,'c3'),'open','an open item stays open after re-rendering');
 assert.equal(await fold(page,'c1'),'line','an expanded run stays expanded after re-rendering');
 // Switching conversations folds everything again.
 await open(page,T2);await open(page,T1);
 for(const id of ['c1','c3'])assert.equal(await fold(page,id),'hidden','switching conversations folds again');
 // The summary row toggles back.
 await head.click();await head.click();
 assert.equal(await fold(page,'c1'),'hidden');
 assert.equal(await head.getAttribute('aria-expanded'),'false');
}
async function checkRunning(page){
 await open(page,T1);
 const last=()=>page.locator('#messages > .command-group').last();
 const lastText=()=>last().locator('.command-group-text').textContent();
 t1Status='active';
 await page.evaluate(()=>{selectedThread.status={type:'active'};renderActivity()});
 assert.deepEqual(await heads(page),['运行了 3 条命令','读了 1 个文件 · 改了 1 个文件'],'runs followed by a reply are finished');
 const stream=data=>page.evaluate(data=>handleStreamEvent({thread_id:selectedThread.id,role:'command',phase:'command',...data}),data);
 await stream({op:'delta',id:'job:tool:1',delta:'▶ Bash'});
 await page.waitForFunction(()=>document.querySelectorAll('#messages > .command-group').length===3);
 assert.equal(await lastText(),'正在运行 · ▶ Bash');
 assert.equal(await last().evaluate(node=>node.classList.contains('running')),true);
 await stream({op:'done',id:'job:tool:1',final_id:'job:tool:1',text:'$ pytest -q'});
 await page.waitForFunction(()=>document.querySelector('#messages > .command-group:last-of-type .command-group-text')?.textContent==='正在运行 · $ pytest -q');
 await stream({op:'done',id:'job:tool:1',final_id:'job:tool:1',text:'$ pytest -q\n3 passed'});
 assert.equal(await lastText(),'正在运行 · $ pytest -q','the label uses the first line only');
 t1Status='idle';
 await page.evaluate(()=>{selectedThread.status={type:'idle'};renderActivity()});
 await page.waitForFunction(()=>!document.querySelector('#messages > .command-group.running'));
 assert.equal(await lastText(),'运行了 1 条命令');
}
async function checkScroll(page){
 // Safari has no scroll anchoring; switch Chromium's off so the test sees what an iPhone sees.
 await page.addStyleTag({content:'#history{overflow-anchor:none}'});
 const viewport=page.locator('#history');
 const distance=()=>viewport.evaluate(v=>v.scrollHeight-v.scrollTop-v.clientHeight);
 await open(page,T3);
 await page.waitForTimeout(100);
 assert((await distance())<4,'a freshly opened conversation sits at the bottom');
 // A new run arriving at the bottom keeps the view at the bottom.
 await page.evaluate(()=>handleStreamEvent({op:'done',thread_id:selectedThread.id,id:'t3new',final_id:'t3new',role:'command',phase:'command',text:'$ tail\n'+'x\n'.repeat(30)}));
 await page.waitForTimeout(50);
 assert((await distance())<4,'stays at the bottom after a new command');
 // Scrolled up: loading older messages (which brings new summary rows above) must not move what is on screen.
 await viewport.evaluate(v=>{v.scrollTop=0;v.dispatchEvent(new Event('scroll'))});
 await page.waitForFunction(()=>!stickToBottom);
 const anchor=await page.evaluate(()=>{
  const v=document.querySelector('#history'),top=v.getBoundingClientRect().top;
  const node=[...document.querySelectorAll('#messages > [data-message-id]')].find(n=>n.offsetHeight&&n.getBoundingClientRect().bottom>top+40);
  return {id:node.dataset.messageId,top:node.getBoundingClientRect().top};
 });
 await page.click('#older');
 await page.waitForSelector('[data-message-id="t3oc9"]',{state:'attached'});
 await page.waitForTimeout(100);
 const after=await page.evaluate(id=>document.querySelector(`[data-message-id="${id}"]`).getBoundingClientRect().top,anchor.id);
 assert(Math.abs(after-anchor.top)<=2,`loading older messages moved the view by ${after-anchor.top}px`);
 assert.equal((await heads(page)).length>=2,true);
}

(async()=>{
 const browser=await chromium.launch({...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{}),headless:true});
 try{
  const phone={viewport:{width:390,height:844},isMobile:true},desktop={viewport:{width:1280,height:900}};
  {
   const {page,errors}=await newPage(browser,'multi',phone);
   await checkSummaries(page,'multi phone');
   assert((await page.locator('#messages > .command-group').first().boundingBox()).height>=44,'phone summary rows are at least 44px tall');
   await checkExpand(page);
   await checkRunning(page);
   await checkScroll(page);
   assert.deepEqual(errors,[]);await page.close();
  }
  {
   const {page,errors}=await newPage(browser,'codex',desktop);
   await checkSummaries(page,'codex desktop');
   assert.deepEqual(errors,[]);await page.close();
  }
  console.log('command fold: ok');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exit(1)});
