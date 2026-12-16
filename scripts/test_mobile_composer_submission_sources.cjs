const assert=require('node:assert/strict'),fs=require('node:fs'),http=require('node:http');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');const id='11111111-1111-4111-8111-111111111111';
(async()=>{let server,browser,account='alice';const writes=[];let held;
try{server=http.createServer((req,res)=>{const url=new URL(req.url,'http://localhost');res.setHeader('Cache-Control','no-store');
 if(url.pathname==='/'){res.setHeader('Content-Type','text/html');return res.end(fs.readFileSync('apps/mobile/index.html'))}
 if(url.pathname==='/assets/markdown-it.min.js'){res.setHeader('Content-Type','application/javascript');return res.end(fs.readFileSync('apps/mobile/vendor/markdown-it.min.js'))}
 res.setHeader('Content-Type','application/json');if(req.method==='POST'&&url.pathname.endsWith('/turns')){let body='';req.on('data',c=>body+=c);req.on('end',()=>{writes.push(JSON.parse(body));held=res});return}
 if(url.pathname==='/api/preferences')return res.end(JSON.stringify({user:account,revision:1,settings:{theme:'gemini-light',sendMode:'confirm',runningSend:'queued',fastDelivery:'queue'}}));
 if(url.pathname==='/api/codex/projects')return res.end(JSON.stringify({provider:'multi',machine:'alpha',machines:[{id:'alpha',label:'Alpha'}],desktop_ui:true,providers:[{id:'codex',ready:true},{id:'claude',ready:true}],projects:['codex','claude'].map(provider=>({id:provider,name:provider==='codex'?'Codex project':'Claude project',root:'C:/synthetic/'+provider,provider,threads:[{id,provider,title:provider==='codex'?'Codex draft chat':'Claude draft chat',status:{type:'idle'}}]}))}));
 if(url.pathname==='/api/codex/models')return res.end(JSON.stringify({models:['codex','claude'].map(provider=>({id:provider+'-default',provider,name:provider}))}));
 if(url.pathname.includes('/threads/'))return res.end(JSON.stringify({messages:[],next_cursor:null}));res.end('{}');});await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
 for(const width of [1280,390]){account='alice';const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage();page.setDefaultTimeout(12000);page.on('pageerror',e=>console.error('PAGE ERROR',e.message));await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
 try{await page.goto('http://127.0.0.1:'+server.address().port);await page.waitForFunction(()=>accountPreferencesUser==='alice');
 const open=async tool=>{if(width===390&&await page.getByRole('button',{name:'返回会话列表',exact:true}).isVisible())await page.getByRole('button',{name:'返回会话列表',exact:true}).click();const title=(tool==='codex'?'Codex':'Claude')+' draft chat',button=page.getByRole('button',{name:new RegExp('^'+title)});if(!await button.isVisible())await page.locator('details.project > summary').filter({hasText:(tool==='codex'?'Codex':'Claude')+' project'}).click();await button.click();await page.waitForFunction(provider=>selectedThread?.provider===provider,tool)};
 for(const kind of ['provider','account','same']){
 account='alice';await page.evaluate(()=>syncAccountPreferences());await page.waitForFunction(()=>!projectBusy);await page.evaluate(()=>loadProjects(false));await page.waitForFunction(()=>!projectBusy);await open('codex');
 const before=writes.length;await page.locator('#reply').fill('Same text must survive');
 await page.evaluate(()=>{window.submissionDone=false;window.submissionError=null;window.pendingSubmission=submitTurn({kind:'reply',threadId:selectedThread.id,text:document.querySelector('#reply').value,provider:selectedThread.provider},'queue').then(()=>window.submissionDone=true,error=>{window.submissionError=error.message;window.submissionDone=true})});
 for(let i=0;i<100&&writes.length===before;i++)await page.waitForTimeout(30);assert.equal(writes.length,before+1);assert.equal(writes.at(-1).provider,'codex');assert.equal(writes.at(-1).expected_user,'alice');
 if(kind==='provider')await open('claude');else if(kind==='account'){account='bob';await page.evaluate(()=>syncAccountPreferences());await page.waitForFunction(()=>accountPreferencesUser==='bob'&&!projectBusy);await page.evaluate(()=>loadProjects(false));await page.waitForFunction(()=>!projectBusy);await open('codex')}
 await page.locator('#reply').fill('Same text must survive');held.statusCode=202;held.end(JSON.stringify({job_id:'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',thread_id:id,status:'waiting'}));held=null;
 await page.waitForFunction(()=>window.submissionDone);assert.equal(await page.evaluate(()=>window.submissionError),null);assert.equal(await page.locator('#reply').inputValue(),'Same text must survive','Late acceptance must not clear another '+kind+' editor');
 assert.equal(await page.evaluate(()=>findTrackedJob('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',{user:'alice',machine:'alpha',provider:'codex'}).user),'alice');assert.equal(await page.evaluate(()=>findTrackedJob('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',{user:'alice',machine:'alpha',provider:'codex'}).provider),'codex');
 console.log('PASS delayed composer acceptance',width,kind,'frozen provider/owner and other-source same-text draft retained');
 }

 }catch(error){console.error('DRAFT STATE',width,await page.locator('body').innerText(),await page.evaluate(()=>({provider:selectedThread?.provider,providers:[...selectedProviders],projects:projects.map(p=>({id:p.id,name:p.name,provider:p.provider}))})));throw error}finally{await context.close()}}
 assert.equal(writes.length,6);
}finally{if(held){held.statusCode=503;held.end(JSON.stringify({error:"fixture cleanup"}));held=null}await browser?.close();await new Promise(r=>server?server.close(r):r())}})().catch(e=>{console.error(e);process.exitCode=1});
