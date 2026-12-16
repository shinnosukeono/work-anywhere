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

 const reopenCodex=()=>page.evaluate(id=>{const found=findThread(id,currentMachine,'codex');return openThread(found.project,found.thread)},id);
 await open('codex');await page.waitForFunction(()=>cachedThreadEntry(selectedThread.id));
 let release,arrived,payload;const gate=new Promise(r=>release=r),received=new Promise(r=>arrived=r);
 await page.route('**/api/codex/threads/*/rename*',async route=>{payload=route.request().postDataJSON();arrived();await gate;await route.fulfill({status:200,contentType:'application/json',body:'{}'})});
 await page.getByRole('button',{name:'重命名会话',exact:true}).click();await page.locator('#renameInput').fill('Renamed original Codex');await page.locator('#renameSave').click();await received;
 assert.equal(payload.provider,'codex');assert.equal(payload.expected_user,'alice');
 await page.keyboard.press('Escape');await open('claude');release();await page.waitForFunction(()=>!renameBusy);
 assert.equal(await page.evaluate(()=>selectedThread.title),'Claude draft chat');assert.equal(await page.locator('#threadTitle').textContent(),'Claude draft chat');
 await page.unroute('**/api/codex/threads/*/rename*');await reopenCodex();
 let releaseAccount,arrivedAccount;const gateAccount=new Promise(r=>releaseAccount=r),receivedAccount=new Promise(r=>arrivedAccount=r);
 await page.route('**/api/codex/threads/*/rename*',async route=>{arrivedAccount();await gateAccount;await route.fulfill({status:200,contentType:'application/json',body:'{}'})});
 await page.getByRole('button',{name:'重命名会话',exact:true}).click();await page.locator('#renameInput').fill('Alice late title');await page.locator('#renameSave').click();await receivedAccount;
 await page.keyboard.press('Escape');account='bob';await page.evaluate(()=>syncAccountPreferences());await page.waitForFunction(()=>accountPreferencesUser==='bob'&&!projectBusy);await page.evaluate(()=>loadProjects(false));await page.waitForFunction(()=>!projectBusy);await reopenCodex();
 releaseAccount();await page.waitForFunction(()=>!renameBusy);assert.equal(await page.evaluate(()=>selectedThread.title),'Codex draft chat');
 await page.unroute('**/api/codex/threads/*/rename*');let forbidden=0;await page.route('**/api/codex/threads/*/rename*',async route=>{forbidden++;await route.fulfill({status:200,contentType:'application/json',body:'{}'})});
 await page.getByRole('button',{name:'重命名会话',exact:true}).click();account='alice';await page.evaluate(()=>syncAccountPreferences());await page.waitForFunction(()=>accountPreferencesUser==='alice');await page.locator('#renameInput').fill('Stale Bob dialog');await page.locator('#renameSave').click();assert.equal(forbidden,0);assert.match(await page.locator('#renameError').textContent(),/账号已变化/);
 assert.deepEqual(writes,[]);console.log('PASS rename source browser',width,'explicit provider/account, late other tool/account untouched, stale-owner submit blocked, zero model sends');
 }finally{await context.close()}}
}finally{await browser?.close();await new Promise(r=>server?server.close(r):r())}})().catch(e=>{console.error(e);process.exitCode=1});
