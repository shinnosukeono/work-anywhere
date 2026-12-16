const assert=require('node:assert/strict'),fs=require('node:fs'),http=require('node:http');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');const id='11111111-1111-4111-8111-111111111111';
(async()=>{let server,browser,account='alice';const writes=[];
try{server=http.createServer((req,res)=>{const url=new URL(req.url,'http://localhost');res.setHeader('Cache-Control','no-store');
 if(url.pathname==='/'){res.setHeader('Content-Type','text/html');return res.end(fs.readFileSync('apps/mobile/index.html'))}
 if(url.pathname==='/assets/markdown-it.min.js'){res.setHeader('Content-Type','application/javascript');return res.end(fs.readFileSync('apps/mobile/vendor/markdown-it.min.js'))}
 res.setHeader('Content-Type','application/json');if(req.method==='POST'&&/turns|inbox|goal/.test(url.pathname))writes.push(url.pathname);
 if(url.pathname==='/api/preferences')return res.end(JSON.stringify({user:account,revision:1,settings:{theme:'gemini-light',sendMode:'confirm',runningSend:'queued',fastDelivery:'queue'}}));
 if(url.pathname==='/api/codex/projects')return res.end(JSON.stringify({viewer_user:account,provider:'multi',machine:url.searchParams.get('machine')||'alpha',machines:[{id:'alpha',label:'Alpha'},{id:'beta',label:'Beta'}],desktop_ui:true,providers:[{id:'codex',ready:true},{id:'claude',ready:true}],projects:['codex','claude'].map(provider=>({id:provider,name:provider==='codex'?'Codex project':'Claude project',root:'C:/synthetic/'+provider,provider,threads:[{id,provider,title:provider==='codex'?'Codex draft chat':'Claude draft chat',status:{type:'idle'}}]}))}));
 if(url.pathname==='/api/codex/models')return res.end(JSON.stringify({models:['codex','claude'].map(provider=>({id:provider+'-default',provider,name:provider}))}));
 if(url.pathname.includes('/threads/'))return res.end(JSON.stringify({messages:[],next_cursor:null}));res.end('{}');});await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
 for(const width of [1280,390]){account='alice';const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage();page.setDefaultTimeout(12000);page.on('pageerror',e=>console.error('PAGE ERROR',e.message));await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
 try{await page.goto('http://127.0.0.1:'+server.address().port);await page.waitForFunction(()=>accountPreferencesUser==='alice');
 const open=async tool=>{if(width===390&&await page.getByRole('button',{name:'返回会话列表',exact:true}).isVisible())await page.getByRole('button',{name:'返回会话列表',exact:true}).click();const title=await page.evaluate(({id,tool})=>findThread(id,currentMachine,tool)?.thread.title,{id,tool}),button=page.getByRole('button',{name:new RegExp('^'+title)});if(!await button.isVisible())await page.locator('details.project > summary').filter({hasText:(tool==='codex'?'Codex':'Claude')+' project'}).click();await button.click();await page.waitForFunction(provider=>selectedThread?.provider===provider,tool)};



 await page.waitForFunction(()=>!projectBusy);await page.evaluate(()=>{selectedMachines=new Set(['alpha']);machinesSelectionInitialized=true;machineNotes.delete('beta');window.betaStores=0;window.originalStoreActivity=storeActivity;storeActivity=(state,machine)=>{if(machine==='beta'&&accountPreferencesUser==='bob')window.betaStores++;return window.originalStoreActivity(state,machine)}});
 let release,arrived;const gate=new Promise(r=>release=r),received=new Promise(r=>arrived=r);
 await page.route('**/api/codex/projects*',async route=>{if(new URL(route.request().url()).searchParams.get('machine')!=='beta')return route.continue();arrived();await gate;await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({viewer_user:'alice',projects:[{id:'old',provider:'codex',threads:[{id,provider:'codex',status:{type:'active'},runtime_phase:'running'}]}]})})});
 await page.evaluate(()=>{window.pendingSecondaryRead=pollOtherMachines()});await received;account='bob';await page.evaluate(()=>syncAccountPreferences());await page.waitForFunction(()=>accountPreferencesUser==='bob');release();await page.evaluate(()=>window.pendingSecondaryRead);
 const stale=await page.evaluate(()=>({stores:window.betaStores,note:machineNotes.get('beta')}));assert.equal(stale.stores,0);assert.equal(stale.note,undefined);
 await page.unroute('**/api/codex/projects*');await page.waitForFunction(()=>!projectBusy);await page.evaluate(()=>{selectedMachines=new Set(['alpha']);return pollOtherMachines()});
 const fresh=await page.evaluate(()=>({stores:window.betaStores,note:machineNotes.get('beta')}));assert.equal(fresh.stores,1);assert.equal(fresh.note.running,0);
 assert.deepEqual(writes,[]);console.log('PASS secondary account browser',width,'late Alice result does not write Bob activity/notes; fresh Bob secondary polling persists, zero sends');
 }finally{await context.close()}}
}finally{await browser?.close();await new Promise(r=>server?server.close(r):r())}})().catch(e=>{console.error(e);process.exitCode=1});
