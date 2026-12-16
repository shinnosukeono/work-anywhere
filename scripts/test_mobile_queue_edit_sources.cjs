const assert=require('node:assert/strict'),fs=require('node:fs'),http=require('node:http');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');const id='11111111-1111-4111-8111-111111111111';
(async()=>{let server,browser,account='alice';const writes=[];
try{server=http.createServer((req,res)=>{const url=new URL(req.url,'http://localhost');res.setHeader('Cache-Control','no-store');
 if(url.pathname==='/'){res.setHeader('Content-Type','text/html');return res.end(fs.readFileSync('apps/mobile/index.html'))}
 if(url.pathname==='/assets/markdown-it.min.js'){res.setHeader('Content-Type','application/javascript');return res.end(fs.readFileSync('apps/mobile/vendor/markdown-it.min.js'))}
 res.setHeader('Content-Type','application/json');if(req.method==='POST'&&/turns|inbox|goal/.test(url.pathname))writes.push(url.pathname);
 if(url.pathname==='/api/preferences')return res.end(JSON.stringify({user:account,revision:1,settings:{theme:'gemini-light',sendMode:'confirm',runningSend:'queued',fastDelivery:'queue'}}));
 if(url.pathname==='/api/codex/projects')return res.end(JSON.stringify({provider:'multi',machine:'alpha',machines:[{id:'alpha',label:'Alpha'}],desktop_ui:true,providers:[{id:'codex',ready:true},{id:'claude',ready:true}],projects:['codex','claude'].map(provider=>({id:provider,name:provider==='codex'?'Codex project':'Claude project',root:'C:/synthetic/'+provider,provider,threads:[{id,provider,title:provider==='codex'?'Codex draft chat':'Claude draft chat',status:{type:'idle'}}]}))}));
 if(url.pathname==='/api/codex/models')return res.end(JSON.stringify({models:['codex','claude'].map(provider=>({id:provider+'-default',provider,name:provider}))}));
 if(url.pathname.includes('/threads/'))return res.end(JSON.stringify({messages:[],next_cursor:null}));res.end('{}');});await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
 for(const width of [1280,390]){account='alice';const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage();page.setDefaultTimeout(12000);page.on('pageerror',e=>console.error('PAGE ERROR',e.message));await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
 try{await page.goto('http://127.0.0.1:'+server.address().port);await page.waitForFunction(()=>accountPreferencesUser==='alice');
 const open=async tool=>{if(width===390&&await page.getByRole('button',{name:'返回会话列表',exact:true}).isVisible())await page.getByRole('button',{name:'返回会话列表',exact:true}).click();const title=await page.evaluate(({id,tool})=>findThread(id,currentMachine,tool)?.thread.title,{id,tool}),button=page.getByRole('button',{name:new RegExp('^'+title)});if(!await button.isVisible())await page.locator('details.project > summary').filter({hasText:(tool==='codex'?'Codex':'Claude')+' project'}).click();await button.click();await page.waitForFunction(provider=>selectedThread?.provider===provider,tool)};


 const jid='dddddddddddddddddddddddddddddddd';
 for(const scenario of ['provider','account']){
  account='alice';await page.evaluate(()=>syncAccountPreferences());await page.waitForFunction(()=>accountPreferencesUser==='alice'&&!projectBusy);await page.evaluate(()=>loadProjects(false));await page.waitForFunction(()=>!projectBusy);
  await page.evaluate(id=>{const found=findThread(id,currentMachine,'codex');return openThread(found.project,found.thread)},id);
  let release,arrived,payload;const gate=new Promise(r=>release=r),received=new Promise(r=>arrived=r);
  await page.route('**/api/codex/jobs/*/edit*',async route=>{
   if(route.request().method()==='GET'){assert.equal(new URL(route.request().url()).searchParams.get('provider'),'codex');return route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({job_id:jid,thread_id:id,version:0,text:'Codex original',attachments:[]})})}
   payload=route.request().postDataJSON();arrived();await gate;await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({job_id:jid,thread_id:id,version:1,text:payload.text,attachments:[]})});
  });
  await page.evaluate(({id,jid})=>{selectedThread.can_edit_queued=true;const job=trackedJobs[jid]={user:'alice',provider:'codex',machine:currentMachine,threadId:id,status:'waiting',text:'Codex original'};return openQueueEditor(jid,job)},{id,jid});
  await page.locator('#queueEditText').fill('Codex saved text');await page.locator('#queueEditSave').click();await received;assert.equal(payload.provider,'codex');assert.equal(payload.expected_user,'alice');
  if(scenario==='provider'){
   await page.evaluate(id=>{const found=findThread(id,currentMachine,'claude');return openThread(found.project,found.thread)},id);
  }else{account='bob';await page.evaluate(()=>syncAccountPreferences());await page.waitForFunction(()=>accountPreferencesUser==='bob'&&!projectBusy);await page.evaluate(()=>loadProjects(false));await page.waitForFunction(()=>!projectBusy)}
  await page.evaluate(({id,jid,scenario})=>{const owner=scenario==='account'?'bob':'alice',provider=scenario==='provider'?'claude':'codex';trackedJobs[jid]={user:owner,provider,machine:currentMachine,threadId:id,status:'waiting',text:'Replacement untouched'};pendingQueueSnapshot={threadId:id,epoch:machineEpoch,items:[{id:jid,text:'Replacement queue untouched'}]}},{id,jid,scenario});
  release();await page.waitForFunction(()=>!queueEditState?.saving);
  const actual=await page.evaluate(jid=>({text:trackedJobs[jid].text,queue:pendingQueueSnapshot?.items[0]?.text}),jid);
  assert.equal(actual.text,'Replacement untouched');if(scenario==='provider')assert.equal(actual.queue,'Replacement queue untouched');
  if(await page.locator('#queueEditDialog').evaluate(d=>d.open))await page.locator('#queueEditCancel').click();await page.unroute('**/api/codex/jobs/*/edit*');
 }
 assert.deepEqual(writes,[]);console.log('PASS queue editor source browser',width,'GET/POST provider/owner frozen; delayed source/account replacement job and queue unchanged; no model sends');
 }finally{await context.close()}}
}finally{await browser?.close();await new Promise(r=>server?server.close(r):r())}})().catch(e=>{console.error(e);process.exitCode=1});
