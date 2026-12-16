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
 const open=async tool=>{if(width===390&&await page.getByRole('button',{name:'返回会话列表',exact:true}).isVisible())await page.getByRole('button',{name:'返回会话列表',exact:true}).click();const title=(tool==='codex'?'Codex':'Claude')+' draft chat',button=page.getByRole('button',{name:new RegExp('^'+title)});if(!await button.isVisible())await page.locator('details.project > summary').filter({hasText:(tool==='codex'?'Codex':'Claude')+' project'}).click();await button.click();await page.waitForFunction(provider=>selectedThread?.provider===provider,tool)};
 await open('codex');await page.waitForFunction(()=>cachedThreadEntry(selectedThread.id));await open('claude');await page.waitForFunction(()=>cachedThreadEntry(selectedThread.id));
 const result=await page.evaluate(id=>{
   const source={user:'alice',machine:'alpha',provider:'codex',thread:id};
   followInBackground({job_id:'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',status:'queued'},{kind:'reply',threadId:id,provider:'codex',source,text:'Original Codex background only',priorUserIds:[]});
   return {codex:cachedThreadEntry(id,'alpha','codex').messages.some(m=>m.text==='Original Codex background only'),claude:cachedThreadEntry(id,'alpha','claude').messages.some(m=>m.text==='Original Codex background only'),visible:document.querySelector('#messages').textContent.includes('Original Codex background only'),owner:findTrackedJob('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',{user:'alice',machine:'alpha',provider:'codex'}).user};
 },id);assert.deepEqual(result,{codex:true,claude:false,visible:false,owner:'alice'});
 account='bob';await page.evaluate(()=>syncAccountPreferences());await page.waitForFunction(()=>accountPreferencesUser==='bob'&&!projectBusy);await page.evaluate(()=>loadProjects(false));await page.waitForFunction(()=>!projectBusy);await open('codex');await page.waitForFunction(()=>cachedThreadEntry(selectedThread.id));
 const late=await page.evaluate(id=>{followInBackground({job_id:'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',status:'queued'},{kind:'reply',threadId:id,provider:'codex',source:{user:'alice',machine:'alpha',provider:'codex',thread:id},text:'Late Alice echo',priorUserIds:[]});return {body:cachedThreadEntry(id,'alpha','codex').messages.some(m=>m.text==='Late Alice echo'),visible:document.querySelector('#messages').textContent.includes('Late Alice echo'),owner:findTrackedJob('bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',{user:'alice',machine:'alpha',provider:'codex'}).user}},id);assert.deepEqual(late,{body:false,visible:false,owner:'alice'});
 assert.deepEqual(writes,[]);console.log('PASS background echo live browser',width,'original tool cache updated, other tool/account body untouched, late job retains owner, zero sends');

 }catch(error){console.error('DRAFT STATE',width,await page.locator('body').innerText(),await page.evaluate(()=>({provider:selectedThread?.provider,providers:[...selectedProviders],projects:projects.map(p=>({id:p.id,name:p.name,provider:p.provider}))})));throw error}finally{await context.close()}}
 assert.deepEqual(writes,[]);
}finally{await browser?.close();await new Promise(r=>server?server.close(r):r())}})().catch(e=>{console.error(e);process.exitCode=1});
