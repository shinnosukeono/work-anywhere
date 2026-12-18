const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const tid='33333333-3333-4333-8333-333333333333';
const frames=page=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))));
async function check(browser,width,desktop){
 const page=await browser.newPage({viewport:{width,height:900}});
 page.setDefaultTimeout(7000);
 const messages=[],errors=[];
 let older=0;
 for(let i=0;i<95;i++){
  messages.push({id:'answer'+i,role:'assistant',phase:i%5===0?'final_answer':'commentary',text:'进度 '+i+'\n'+'说明 '.repeat(20+i%5*30)},
    {id:'tool'+i,role:'command',phase:'command',text:'$ step '+i+'\n'+'output\n'.repeat(8)});
 }
 messages.push({id:'final',role:'assistant',phase:'final_answer',text:'## 结论\n\n'+'- 一条要点\n'.repeat(12)});
 page.on('pageerror',e=>errors.push(e.message));
 await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
 await page.route('**/*',route=>{
  const url=new URL(route.request().url()),path=url.pathname;
  if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html')});
  if(path==='/api/codex/projects')return route.fulfill({json:{provider:'multi',desktop_ui:desktop,machine:'main',
   machines:[{id:'main',label:'Main'}],providers:[{id:'codex',ready:true}],projects:[{id:'p',name:'proj',provider:'codex',
   threads:[{id:tid,provider:'codex',title:'Long',status:{type:'idle'}}]}]}});
  if(path==='/api/codex/threads/'+tid){
   if(url.searchParams.has('cursor')){older++;return route.fulfill({json:{messages:[],next_cursor:null}})}
   return route.fulfill({json:{messages,next_cursor:'older'}});
  }
  return route.fulfill({json:{}});
 });
 try{
  await page.goto('http://workanywhere.test/');
  await page.waitForFunction(id=>typeof findThread==='function'&&!!findThread(id),tid);
  await page.evaluate(id=>{const f=findThread(id);return openThread(f.project,f.thread)},tid);
  await page.waitForSelector('[data-message-id="answer0"]',{state:'attached'});
  await frames(page);
  const sync=async()=>{await page.waitForFunction(()=>!historyBusy);await page.evaluate(()=>loadHistory(false,true));await frames(page)};
  const distance=()=>page.locator('#history').evaluate(v=>v.scrollHeight-v.scrollTop-v.clientHeight);
  const spot=page.locator('[data-message-id="answer44"]');
  const offset=()=>spot.evaluate(n=>n.getBoundingClientRect().top-$('history').getBoundingClientRect().top);
  const checkBottom=async label=>{
    await frames(page);
    assert(await page.evaluate(()=>stickToBottom)&&Math.abs(await distance())<=2,label+' left the latest message '+(await distance())+'px below the viewport');
    assert.equal(older,0,label+' requested older history');
  };
  const draft='one\ntwo\nthree\nfour\nfive\nsix';
  const reply=page.locator('#reply');
  await reply.fill(draft);
  await checkBottom('growing the draft');
  await reply.press('a');
  await checkBottom('typing in a multiline draft');
  await reply.fill('');
  await checkBottom('clearing the draft');
  if(width===1280&&!desktop){
    await page.evaluate(()=>{selectSplitLayout(false);applySplitRatio(35,false)});
    await checkBottom('opening a narrow pane');
    // The projects poll can run even when neither the thread nor the pane has changed.
    await page.waitForFunction(()=>!projectBusy);
    const sameLabel=await page.evaluate(async()=>{
      const label=$('messages').querySelector('.assistant > .role:not([hidden])'),text=label.firstChild;
      await loadProjects(true);
      return text!==null&&label.firstChild===text;
    });
    await checkBottom('background projects refresh in split view');
    assert(sameLabel,'a background poll recreated the unchanged agent label');
    // Several resizes can be applied before the browser dispatches a single scroll event.
    await page.evaluate(()=>{selectSplitLayout(true);selectSplitLayout(false)});
    await checkBottom('changing split direction twice');
    await page.evaluate(()=>{$('history').scrollTop-=250});
    await frames(page);
    const gap=await distance();
    await page.evaluate(()=>{selectSplitLayout(true);selectSplitLayout(false)});
    await frames(page);
    assert(!await page.evaluate(()=>stickToBottom)&&Math.abs(await distance()-gap)<=2,'temporary reflow moved a reader near the end');
    await page.evaluate(()=>{scrollToBottom();setSplitOpen(false)});
    await checkBottom('closing the split');
  }
  // Read an older reply while the bridge fills in a missing tool call near the end.
  await spot.evaluate(n=>{const v=$('history');v.scrollTop+=n.getBoundingClientRect().top-v.getBoundingClientRect().top-8});
  await frames(page);
  const top=await offset();
  assert(Math.abs(top-8)<=2);
  await reply.fill(draft);
  await frames(page);
  await reply.press('b');
  await frames(page);
  assert(!await page.evaluate(()=>stickToBottom)&&Math.abs(await offset()-top)<=2,'typing pulled the reader away from history');
  await reply.fill('');
  await frames(page);
  messages.splice(-2,0,{id:'late',role:'command',phase:'command',text:'$ late'});
  await sync();
  const shift=(await offset())-top;
  assert(Math.abs(shift)<=2,'late command moved the reply by '+shift+' px');
  assert.deepEqual(await page.locator('#messages > [data-message-id]').evaluateAll(rows=>rows.map(n=>n.dataset.messageId)),messages.map(m=>m.id));
  assert.equal(await page.locator('#messages > .command-group').count(),95);
  // Layout growth above the reader must not displace the message, even without native scroll anchoring.
  await page.addStyleTag({content:'#history{overflow-anchor:none}'});
  messages[2].text+='\nExtra context'.repeat(65);
  await sync();
  assert(Math.abs(await offset()-top)<=2,'the first visible reply moved when an earlier message grew');
  await page.evaluate(()=>scrollToBottom(false));
  await frames(page);
  // WebKit can emit a scroll when a shorter layout clamps the viewport to its new bottom.
  await page.locator('[data-message-id="answer1"]').evaluate(n=>{n.style.paddingBottom='2400px'});
  await frames(page);
  await page.locator('[data-message-id="answer1"]').evaluate(n=>{n.style.paddingBottom=''});
  await frames(page);
  assert(await page.evaluate(()=>stickToBottom),'a shorter layout was mistaken for a manual scroll');
  await page.evaluate(()=>handleStreamEvent({thread_id:selectedThread.id,op:'message',id:'continued',role:'assistant',text:'新的回复\n'.repeat(100)}));
  await frames(page);
  assert((await distance())<=2,'lost the latest response');
  // Minor jitter within the bottom zone must not disable auto-follow for the next message.
  await page.locator('#history').evaluate(v=>{v.scrollTop=Math.max(0,v.scrollTop-12);v.dispatchEvent(new Event('scroll'))});
  await frames(page);
  assert(await page.evaluate(()=>stickToBottom),'minor jitter near bottom disabled auto-scroll');
  // Clearing a live status bubble right as the first streaming delta arrives must stay pinned.
  await page.evaluate(()=>{
    const status=bubble('system','正在送达 Codex…',$('live'));
    status.dataset.liveStatus='1';
    scrollToBottom(false);
    handleStreamEvent({thread_id:selectedThread.id,op:'delta',id:'stream-follow',role:'assistant',delta:'流式回复\n'.repeat(60)});
  });
  await page.waitForTimeout(200);
  await frames(page);
  assert((await distance())<=2,'streaming delta after live status lost bottom follow');
  assert.equal(older,0);
  assert.deepEqual(errors,[]);
  console.log('PASS',width,desktop?'desktop':'CLI','reading position, command order, bottom follow');
 }finally{await page.close()}
}
(async()=>{
 const browser=process.env.TEST_WEBKIT?await webkit.launch():await chromium.launch({executablePath:process.env.CHROME_PATH});
 try{for(const width of [1280,390])for(const desktop of [false,true])await check(browser,width,desktop)}
 finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
