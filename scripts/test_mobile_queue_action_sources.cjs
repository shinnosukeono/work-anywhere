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
 if(url.pathname.includes('/jobs/'))return res.end(JSON.stringify({id:'eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee',thread_id:id,status:'waiting',input_text:url.searchParams.get('provider')==='claude'?'Claude untouched':'Codex original',events:[],next:0}));
 if(url.pathname.includes('/threads/'))return res.end(JSON.stringify({messages:[],next_cursor:null,queued_instructions:url.searchParams.get('provider')==='claude'?[{id:'eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee',preview:'Claude queue untouched',attachments:[],version:0}]:[]}));res.end('{}');});await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
 for(const width of [1280,390]){account='alice';const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage();page.setDefaultTimeout(12000);page.on('pageerror',e=>console.error('PAGE ERROR',e.message));await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
 try{await page.goto('http://127.0.0.1:'+server.address().port);await page.waitForFunction(()=>accountPreferencesUser==='alice');
 const open=async tool=>{if(width===390&&await page.getByRole('button',{name:'返回会话列表',exact:true}).isVisible())await page.getByRole('button',{name:'返回会话列表',exact:true}).click();const title=await page.evaluate(({id,tool})=>findThread(id,currentMachine,tool)?.thread.title,{id,tool}),button=page.getByRole('button',{name:new RegExp('^'+title)});if(!await button.isVisible())await page.locator('details.project > summary').filter({hasText:(tool==='codex'?'Codex':'Claude')+' project'}).click();await button.click();await page.waitForFunction(provider=>selectedThread?.provider===provider,tool)};


 const jid='eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee';
 for(const action of ['cancel','run']){
  await page.evaluate(id=>{const found=findThread(id,currentMachine,'codex');return openThread(found.project,found.thread)},id);
  let release,arrived,payload;const gate=new Promise(r=>release=r),received=new Promise(r=>arrived=r);
  await page.route('**/api/codex/jobs/*/'+action+'*',async route=>{payload=route.request().postDataJSON();arrived();await gate;await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({job_id:jid,status:action==='cancel'?'cancelled':'queued'})})});
  await page.evaluate(({id,jid,action})=>{window.originalQueueAction=storeTrackedJob(jid,{user:'alice',provider:'codex',machine:currentMachine,threadId:id,status:'waiting',text:'Codex original'});void actOnQueuedJob(jid,action)},{id,jid,action});
  await received;assert.equal(payload.provider,'codex');assert.equal(payload.expected_user,'alice');
  await page.evaluate(id=>{const found=findThread(id,currentMachine,'claude');return openThread(found.project,found.thread)},id);
  await page.evaluate(({id,jid})=>{trackedJobs[jid]={user:'alice',provider:'claude',machine:currentMachine,threadId:id,status:'waiting',text:'Claude untouched'};pendingQueueSnapshot={threadId:id,epoch:machineEpoch,items:[{id:jid,text:'Claude queue untouched'}]}},{id,jid});
  release();await page.waitForFunction(()=>!window.originalQueueAction.actionPending);
  const actual=await page.evaluate(jid=>({status:trackedJobs[jid].status,text:trackedJobs[jid].text,queue:pendingQueueSnapshot.items[0]?.text,provider:selectedThread.provider}),jid);
  assert.deepEqual(actual,{status:'waiting',text:'Claude untouched',queue:'Claude queue untouched',provider:'claude'});
  await page.unroute('**/api/codex/jobs/*/'+action+'*');
 }
 assert.deepEqual(writes,[]);console.log('PASS queue actions source browser',width,'run/cancel carry owner/provider, delayed same-ID other tool status and queue untouched, no models');
 }finally{await context.close()}}
}finally{await browser?.close();await new Promise(r=>server?server.close(r):r())}})().catch(e=>{console.error(e);process.exitCode=1});
