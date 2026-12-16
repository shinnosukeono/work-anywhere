const assert=require('node:assert/strict'),fs=require('node:fs'),http=require('node:http');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');const id='11111111-1111-4111-8111-111111111111';
const forkId='22222222-2222-4222-8222-222222222222';
(async()=>{let server,browser,account='alice',forked=false;const writes=[];
try{server=http.createServer((req,res)=>{const url=new URL(req.url,'http://localhost');res.setHeader('Cache-Control','no-store');
 if(url.pathname==='/'){res.setHeader('Content-Type','text/html');return res.end(fs.readFileSync('apps/mobile/index.html'))}
 if(url.pathname==='/assets/markdown-it.min.js'){res.setHeader('Content-Type','application/javascript');return res.end(fs.readFileSync('apps/mobile/vendor/markdown-it.min.js'))}
 res.setHeader('Content-Type','application/json');if(req.method==='POST'&&/turns|inbox|goal/.test(url.pathname))writes.push(url.pathname);
 if(url.pathname==='/api/preferences')return res.end(JSON.stringify({user:account,revision:1,settings:{theme:'gemini-light',sendMode:'confirm',runningSend:'queued',fastDelivery:'queue'}}));
 if(url.pathname==='/api/codex/projects')return res.end(JSON.stringify({provider:'multi',machine:'alpha',machines:[{id:'alpha',label:'Alpha'}],desktop_ui:true,providers:[{id:'codex',ready:true},{id:'claude',ready:true}],projects:['codex','claude'].map(provider=>({id:provider,name:provider==='codex'?'Codex project':'Claude project',root:'C:/synthetic/'+provider,provider,threads:[{id,provider,title:provider==='codex'?'Codex draft chat':'Claude draft chat',status:{type:'idle'}},...(forked&&provider==='codex'?[{id:forkId,provider:'codex',title:'Forked Codex',status:{type:'idle'}}]:[])]}))}));
 if(url.pathname==='/api/codex/models')return res.end(JSON.stringify({models:['codex','claude'].map(provider=>({id:provider+'-default',provider,name:provider}))}));
 if(url.pathname.includes('/threads/'))return res.end(JSON.stringify({messages:[],next_cursor:null}));res.end('{}');});await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
 for(const width of [1280,390]){account='alice';forked=false;const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage();page.setDefaultTimeout(12000);page.on('pageerror',e=>console.error('PAGE ERROR',e.message));await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
 try{await page.goto('http://127.0.0.1:'+server.address().port);await page.waitForFunction(()=>accountPreferencesUser==='alice');
 const open=async tool=>{if(width===390&&await page.getByRole('button',{name:'返回会话列表',exact:true}).isVisible())await page.getByRole('button',{name:'返回会话列表',exact:true}).click();const title=await page.evaluate(({id,tool})=>findThread(id,currentMachine,tool)?.thread.title,{id,tool}),button=page.getByRole('button',{name:new RegExp('^'+title)});if(!await button.isVisible())await page.locator('details.project > summary').filter({hasText:(tool==='codex'?'Codex':'Claude')+' project'}).click();await button.click();await page.waitForFunction(provider=>selectedThread?.provider===provider,tool)};


 await open('codex');let release,arrived,payload,count=0;const gate=new Promise(r=>release=r),received=new Promise(r=>arrived=r);
 await page.route('**/api/codex/threads/*/fork*',async route=>{count++;payload=route.request().postDataJSON();arrived();await gate;forked=true;await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({thread_id:forkId,title:'Forked Codex'})})});
 await page.locator('#forkThread').click();await page.locator('#forkTitleInput').fill('Forked Codex');await page.locator('#forkConfirm').click();await received;assert.equal(payload.provider,'codex');assert.equal(payload.expected_user,'alice');
 await open('claude');release();await page.waitForFunction(()=>!forkBusy);assert.equal(await page.evaluate(()=>selectedThread.provider),'claude');assert.equal(await page.evaluate(()=>selectedThread.id),id);
 await page.unroute('**/api/codex/threads/*/fork*');await open('codex');
 // The unchanged-source path still discovers and opens the independent new thread.
 await page.route('**/api/codex/threads/*/fork*',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({thread_id:forkId,title:'Forked Codex'})}));
 await page.locator('#forkThread').click();await page.locator('#forkTitleInput').fill('Forked Codex');await page.locator('#forkConfirm').click();await page.waitForFunction(id=>selectedThread?.id===id,forkId);assert.equal(await page.evaluate(()=>selectedThread.provider),'codex');
 await page.unroute('**/api/codex/threads/*/fork*');let forbidden=0;await page.route('**/api/codex/threads/*/fork*',route=>{forbidden++;return route.fulfill({status:200,contentType:'application/json',body:'{}'})});
 await page.locator('#forkThread').click();account='bob';await page.evaluate(()=>syncAccountPreferences());await page.waitForFunction(()=>accountPreferencesUser==='bob');await page.locator('#forkConfirm').click();assert.equal(forbidden,0);assert.deepEqual(writes,[]);
 console.log('PASS fork source browser',width,'owner/provider request, delayed other tool untouched, normal fork opens same provider, stale owner blocked, zero real sends');
 }finally{await context.close()}}
}finally{await browser?.close();await new Promise(r=>server?server.close(r):r())}})().catch(e=>{console.error(e);process.exitCode=1});
