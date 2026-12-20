const fs=require('fs'),http=require('http'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const tid='11111111-1111-4111-8111-111111111111';
 const html=fs.readFileSync('apps/mobile/index.html','utf8');
 const md=fs.readFileSync('apps/mobile/vendor/markdown-it.min.js');
 const before='2026-12-19T15:59:58Z',after='2026-12-19T16:00:01Z';
 let messages;
 const reset=()=>messages=[{id:'u1',role:'user',text:'检查后台任务的进度',timestamp:before},
  {id:'a1',role:'assistant',phase:'final_answer',text:'任务已完成，结果已保存。',timestamp:after},
  {id:'legacy',role:'assistant',phase:'final_answer',text:'没有原始时间的旧消息'},
  {id:'report',role:'user',text:'后台检查已完成。',timestamp:after,message_source:{kind:'agent_report',sender:'管理员'}},
  {id:'old-report',role:'user',text:'【来自 管理员 的转发】\nSuper Agent 完成后自动转发 · 第 2 轮（部署检查）\n\n已完成部署。',timestamp:after},
  {id:'human',role:'user',text:'请给我自动汇报，记得加时间戳。',timestamp:after},
  {id:'late-report',role:'user',text:'这条消息稍后收到来源信息。',timestamp:after}];
 reset();
 const server=http.createServer((req,res)=>{
  const url=new URL(req.url,'http://localhost');
  if(url.pathname==='/'){res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'});return res.end(html)}
  if(url.pathname==='/assets/markdown-it.min.js'){res.writeHead(200,{'Content-Type':'application/javascript'});return res.end(md)}
  if(/^\/assets\/[a-zA-Z0-9_-]+\.(png|svg|webp)$/.test(url.pathname)){const file='apps/mobile'+url.pathname;if(fs.existsSync(file)){res.writeHead(200,{'Content-Type':url.pathname.endsWith('.svg')?'image/svg+xml':'image/'+url.pathname.split('.').pop()});return res.end(fs.readFileSync(file))}}
  if(url.pathname==='/api/codex/events'){res.writeHead(200,{'Content-Type':'text/event-stream'});res.write('event: ready\ndata: {}\n\n');return}
  let data={};
  if(url.pathname==='/api/codex/projects')data={provider:'multi',online:true,device:'测试设备',providers:[{id:'codex',ready:true}],projects:[{id:'p1',name:'时间戳测试',provider:'codex',threads:[{id:tid,title:'消息时间',provider:'codex',updated_at:1797696001,history_rev:100,status:{type:'idle'}}]}]};
  if(url.pathname==='/api/codex/models')data={models:[{id:'default',name:'默认',provider:'codex'}]};
  if(url.pathname==='/api/codex/threads/'+tid)data={messages,next_cursor:null};
  res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(data));
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const base='http://127.0.0.1:'+server.address().port;
 let browser;
 try{
  browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined});
  for(const width of [1280,390]){
   reset();const context=await browser.newContext({viewport:{width,height:900},timezoneId:'Asia/Singapore'});
   const page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(7000);
   await page.addInitScript(()=>{localStorage.setItem('workanywhere-provider','codex');localStorage.setItem('workanywhere-capybara','false')});
   const open=async()=>{await page.goto(base);if(!(await page.locator('.thread').count()))await page.locator('.project summary').first().click();await page.locator('.thread').filter({hasText:'消息时间'}).first().click();await page.locator('[data-message-id="a1"]').waitFor()};
   await open();
   const stamp=id=>page.locator('[data-message-id="'+id+'"] > .message-time');
   assert.match(await stamp('u1').innerText(),/12-19 23:59$/);
   assert.match(await stamp('a1').innerText(),/12-20 00:00$/);
   assert.equal(await stamp('a1').getAttribute('datetime'),'2026-12-19T16:00:01.000Z');
   assert((await stamp('a1').getAttribute('aria-label')).includes('00:00:01'));
   assert.equal(await stamp('legacy').count(),0,'unknown historical dates must not use load time');
   for(const id of ['report','old-report']){
    const report=page.locator('[data-message-id="'+id+'"]');
    assert(await report.evaluate(n=>n.classList.contains('assistant')&&!n.classList.contains('user')));
    assert.match(await report.locator('.role').innerText(),/管理员.*Agent 自动汇报/);
    assert.equal(await report.locator('.message-avatar').count(),0);
    assert.equal(await report.getAttribute('data-role'),'user','presentation must not rewrite model input role');
   }
   assert(await page.locator('[data-message-id="human"]').evaluate(n=>n.classList.contains('user')));

   // Live -> snapshot -> done -> canonical history -> reload must keep the same source time.
   await page.evaluate(({tid,after})=>handleStreamEvent({thread_id:tid,op:'delta',id:'live-a',role:'assistant',phase:'commentary',delta:'开始',timestamp:after}),{tid,after});
   await stamp('live-a').waitFor();
   const initial=await stamp('live-a').getAttribute('datetime');
   await page.evaluate(tid=>handleStreamEvent({thread_id:tid,op:'delta',id:'live-a',role:'assistant',delta:'检查'}),tid);
   assert.equal(await stamp('live-a').getAttribute('datetime'),initial);
   await page.evaluate(tid=>handleStreamEvent({thread_id:tid,op:'snapshot',messages:[{id:'live-a',role:'assistant',text:'开始检查'}]}),tid);
   assert.equal(await stamp('live-a').getAttribute('datetime'),initial);
   await page.evaluate(tid=>handleStreamEvent({thread_id:tid,op:'done',id:'live-a',final_id:'a2',role:'assistant',phase:'final_answer',text:'检查完成'}),tid);
   assert.equal(await stamp('a2').getAttribute('datetime'),initial);
   messages.push({id:'a2',role:'assistant',phase:'final_answer',text:'检查完成',timestamp:after});
   await page.evaluate(()=>loadHistory(false,true));
   assert.equal(await page.locator('[data-message-id="a2"]').count(),1);
   assert.equal(await stamp('a2').getAttribute('datetime'),initial);
   // Source metadata can arrive later than the text without replacing the message.
   messages.find(m=>m.id==='late-report').message_source={kind:'agent_report',sender:'后台'};
   await page.evaluate(()=>loadHistory(false,true));
   const late=page.locator('[data-message-id="late-report"]');
   assert(await late.evaluate(n=>n.classList.contains('assistant')&&!n.classList.contains('user')));
   assert.equal(await late.locator('.message-avatar').count(),0);
   assert.match(await late.locator('.role').innerText(),/后台.*自动汇报/);
   // Only metadata changed: the existing DOM must still update.
   messages[1]={...messages[1],timestamp:'2026-12-19T16:03:01Z'};
   await page.evaluate(()=>loadHistory(false,true));
   assert.match(await stamp('a1').innerText(),/12-20 00:03$/);
   await page.reload();await page.locator('[data-message-id="a2"]').waitFor();
   assert.equal(await stamp('a2').getAttribute('datetime'),initial);
   assert(await page.locator('[data-message-id="report"]').evaluate(n=>n.classList.contains('assistant')));
   for(const id of ['report','old-report'])assert.match(await page.locator('[data-message-id="'+id+'"] > .role').innerText(),/管理员.*Agent 自动汇报/);
   const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1);assert.equal(overflow,false);
   if(process.env.TEST_SCREENSHOTS){fs.mkdirSync(process.env.TEST_SCREENSHOTS,{recursive:true});await page.screenshot({path:process.env.TEST_SCREENSHOTS+'/message-times-'+width+'.png'});await page.evaluate(()=>document.documentElement.dataset.theme='gemini-dark');await page.screenshot({path:process.env.TEST_SCREENSHOTS+'/message-times-dark-'+width+'.png'})}
   assert.deepEqual(errors,[]);await context.close();
  }
  console.log('PASS message timestamps: phone/desktop, agent report origin and legacy envelopes, human messages, local timezone and midnight, missing dates, deltas, reconnect, canonical update, reload, no overflow');
 }finally{if(browser)await browser.close();server.closeAllConnections();await new Promise(r=>server.close(r))}
})().catch(e=>{console.error(e);process.exitCode=1});
