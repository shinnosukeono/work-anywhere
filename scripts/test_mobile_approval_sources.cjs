const assert=require('node:assert/strict'),fs=require('node:fs'),http=require('node:http');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');const id='11111111-1111-4111-8111-111111111111';
(async()=>{let server,browser,account='alice';const writes=[];
try{server=http.createServer((req,res)=>{const url=new URL(req.url,'http://localhost');res.setHeader('Cache-Control','no-store');
 if(url.pathname==='/'){res.setHeader('Content-Type','text/html');return res.end(fs.readFileSync('apps/mobile/index.html'))}
 if(url.pathname==='/assets/markdown-it.min.js'){res.setHeader('Content-Type','application/javascript');return res.end(fs.readFileSync('apps/mobile/vendor/markdown-it.min.js'))}
 res.setHeader('Content-Type','application/json');if(req.method==='POST'&&/turns|inbox|goal/.test(url.pathname))writes.push(url.pathname);
 if(url.pathname==='/api/preferences')return res.end(JSON.stringify({user:account,revision:1,settings:{theme:'gemini-light',sendMode:'confirm',runningSend:'queued',fastDelivery:'queue'}}));
 if(url.pathname==='/api/codex/projects')return res.end(JSON.stringify({provider:'multi',machine:'alpha',machines:[{id:'alpha',label:'Alpha'}],desktop_ui:true,providers:[{id:'codex',ready:true},{id:'claude',ready:true}],projects:['codex','claude'].map(provider=>({id:provider,name:provider==='codex'?'Codex project':'Claude project',root:'C:/synthetic/'+provider,provider,threads:[{id,provider,title:provider==='codex'?'Codex draft chat':'Claude draft chat',status:{type:'idle'},approvals_pending:1}]}))}));
 if(url.pathname==='/api/codex/models')return res.end(JSON.stringify({models:['codex','claude'].map(provider=>({id:provider+'-default',provider,name:provider}))}));
 if(url.pathname.includes('/threads/'))return res.end(JSON.stringify({messages:[{id:'approval:synthetic',role:'approval',text:'Synthetic only',approval:{id:'synthetic-request',title:'synthetic permission',decisions:['deny']}}],next_cursor:null}));res.end('{}');});await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
 for(const width of [1280,390]){account='alice';const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage();page.setDefaultTimeout(12000);page.on('pageerror',e=>console.error('PAGE ERROR',e.message));await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
 try{await page.goto('http://127.0.0.1:'+server.address().port);await page.waitForFunction(()=>accountPreferencesUser==='alice');
 const open=async tool=>{if(width===390&&await page.getByRole('button',{name:'返回会话列表',exact:true}).isVisible())await page.getByRole('button',{name:'返回会话列表',exact:true}).click();const title=await page.evaluate(({id,tool})=>findThread(id,currentMachine,tool)?.thread.title,{id,tool}),button=page.getByRole('button',{name:new RegExp('^'+title)});if(!await button.isVisible())await page.locator('details.project > summary').filter({hasText:(tool==='codex'?'Codex':'Claude')+' project'}).click();await button.click();await page.waitForFunction(provider=>selectedThread?.provider===provider,tool)};


 await open('codex');await page.locator('.approval-card button').waitFor();await page.evaluate(()=>window.oldApproval=document.querySelector('.approval-card'));
 let release,arrived,payload,count=0;const gate=new Promise(r=>release=r),received=new Promise(r=>arrived=r);
 await page.route('**/api/codex/threads/*/approvals/*',async route=>{count++;payload=route.request().postDataJSON();arrived();await gate;await route.fulfill({status:409,contentType:'application/json',body:JSON.stringify({error:'Synthetic old request ended'})})});
 await page.locator('.approval-card button[data-decision="deny"]').click();await received;assert.equal(payload.provider,'codex');assert.equal(payload.expected_user,'alice');
 await open('claude');await page.locator('.approval-card button').waitFor();const settled=page.waitForResponse(r=>r.url().includes('/approvals/')&&r.status()===409);release();await page.waitForFunction(()=>window.oldApproval.querySelector('.approval-feedback').textContent==='正在提交…');
 // Wait for the controlled HTTP response to settle without substituting another tool's history.
 await settled;await page.evaluate(()=>Promise.resolve());
 const remaining=await page.evaluate(id=>({card:!!document.querySelector('.approval-card'),cached:cachedThreadEntry(id,currentMachine,'claude').messages.some(m=>m.id==='approval:synthetic')}),id);assert.deepEqual(remaining,{card:true,cached:true});
 await page.evaluate(()=>{const button=window.oldApproval.querySelector('button');button.disabled=false;button.click()});assert.equal(count,1,'Detached old-source card cannot submit in replacement tool');
 account='bob';await page.evaluate(()=>syncAccountPreferences());await page.waitForFunction(()=>accountPreferencesUser==='bob');await page.evaluate(()=>{const button=window.oldApproval.querySelector('button');button.disabled=false;button.click()});assert.equal(count,1,'Old-account card cannot submit');
 assert.deepEqual(writes,[]);console.log('PASS approval source browser',width,'original owner/provider frozen, late 409 leaves replacement cache/card, detached tool/account card blocked, zero real approvals');
 }finally{await context.close()}}
}finally{await browser?.close();await new Promise(r=>server?server.close(r):r())}})().catch(e=>{console.error(e);process.exitCode=1});
