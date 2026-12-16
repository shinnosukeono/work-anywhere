const assert=require('node:assert/strict'),fs=require('node:fs'),http=require('node:http');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');const id='11111111-1111-4111-8111-111111111111';
(async()=>{let server,browser,account='alice';const writes=[];
try{server=http.createServer((req,res)=>{const url=new URL(req.url,'http://localhost');res.setHeader('Cache-Control','no-store');
 if(url.pathname==='/'){res.setHeader('Content-Type','text/html');return res.end(fs.readFileSync('apps/mobile/index.html'))}
 if(url.pathname==='/assets/markdown-it.min.js'){res.setHeader('Content-Type','application/javascript');return res.end(fs.readFileSync('apps/mobile/vendor/markdown-it.min.js'))}
 res.setHeader('Content-Type','application/json');if(req.method==='POST'&&/turns|inbox|goal/.test(url.pathname))writes.push(url.pathname);
 if(url.pathname==='/api/preferences')return res.end(JSON.stringify({user:account,revision:1,settings:{theme:'gemini-light',sendMode:'confirm',runningSend:'queued',fastDelivery:'queue'}}));
 if(url.pathname==='/api/codex/projects')return res.end(JSON.stringify({provider:'multi',machine:'alpha',machines:[{id:'alpha',label:'Alpha'}],desktop_ui:true,providers:[{id:'codex',ready:true},{id:'claude',ready:true}],projects:['codex','claude'].map(provider=>({id:provider,name:provider==='codex'?'Codex project':'Claude project',root:'C:/synthetic/'+provider,provider,threads:[{id:provider==='claude'?'22222222-2222-4222-8222-222222222222':id,provider,title:provider==='codex'?'Codex draft chat':'Claude draft chat',status:{type:'idle'}}]}))}));
 if(url.pathname==='/api/codex/models')return res.end(JSON.stringify({models:['codex','claude'].map(provider=>({id:provider+'-default',provider,name:provider}))}));
 if(url.pathname.includes('/threads/'))return res.end(JSON.stringify({messages:[],next_cursor:null}));res.end('{}');});await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
 for(const width of [1280,390]){account='alice';const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage();page.setDefaultTimeout(12000);page.on('pageerror',e=>console.error('PAGE ERROR',e.message));await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
 try{await page.goto('http://127.0.0.1:'+server.address().port);await page.waitForFunction(()=>accountPreferencesUser==='alice');
 const open=async tool=>{if(width===390&&await page.getByRole('button',{name:'返回会话列表',exact:true}).isVisible())await page.getByRole('button',{name:'返回会话列表',exact:true}).click();const title=await page.evaluate(({id,tool})=>findThread(tool==='claude'?'22222222-2222-4222-8222-222222222222':id,currentMachine,tool)?.thread.title,{id,tool}),button=page.getByRole('button',{name:new RegExp('^'+title)});if(!await button.isVisible())await page.locator('details.project > summary').filter({hasText:(tool==='codex'?'Codex':'Claude')+' project'}).click();await button.click();await page.waitForFunction(provider=>selectedThread?.provider===provider,tool)};


 const jid='aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
 await page.route('**/api/codex/jobs/*',route=>route.fulfill({json:{id:jid,thread_id:id,status:'cancelled',events:[],next:0}}));
 await open('claude');
 const result=await page.evaluate(async({id,jid})=>{
  const source={user:'alice',machine:currentMachine,sourceMachine:normalizeSourceMachine(currentMachine),provider:'codex',threadId:id,status:'waiting'};
  trackJob(jid,source);
  for(const provider of ['codex','claude'])cacheThread(id,{messages:[{id:'local:'+jid,role:'user',text:provider+' pending'},{id:'unrelated',role:'assistant',text:'Keep original'}]},currentMachine,provider);
  const node=document.createElement('div');node.dataset.messageId='local:'+jid;node.textContent='Keep current Claude message';$('messages').append(node);
  await pollTrackedJobs();
  return {nodeRetained:node.isConnected,codex:cachedThreadEntry(id,currentMachine,'codex')?.messages.map(x=>x.id),claude:cachedThreadEntry(id,currentMachine,'claude')?.messages.map(x=>x.id),tracked:!!findTrackedJob(jid,source),selected:selectedThread.provider};
 },{id,jid});
 assert.deepEqual(result,{nodeRetained:true,codex:['unrelated'],claude:['local:'+jid,'unrelated'],tracked:false,selected:'claude'});
 assert.deepEqual(writes,[]);console.log('PASS cancelled job browser',width,'background cancellation preserves other view and provider cache, cleans original source, zero sends');
 }finally{await context.close()}}
}finally{await browser?.close();await new Promise(r=>server?server.close(r):r())}})().catch(e=>{console.error(e);process.exitCode=1});
