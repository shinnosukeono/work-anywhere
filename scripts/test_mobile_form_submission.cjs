const assert=require('node:assert/strict'),fs=require('node:fs'),http=require('node:http');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');const id='11111111-1111-4111-8111-111111111111';
(async()=>{let server,browser,account='alice';const writes=[];
try{server=http.createServer((req,res)=>{const url=new URL(req.url,'http://localhost');res.setHeader('Cache-Control','no-store');
 if(url.pathname==='/'){res.setHeader('Content-Type','text/html');return res.end(fs.readFileSync('apps/mobile/index.html'))}
 if(url.pathname==='/assets/markdown-it.min.js'){res.setHeader('Content-Type','application/javascript');return res.end(fs.readFileSync('apps/mobile/vendor/markdown-it.min.js'))}
 res.setHeader('Content-Type','application/json');if(req.method==='POST'&&url.pathname.endsWith('/turns')){let raw='';req.on('data',c=>raw+=c);req.on('end',()=>{writes.push(JSON.parse(raw));res.statusCode=202;res.end(JSON.stringify({job_id:'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'}))});return} if(url.pathname.includes('/jobs/'))return res.end(JSON.stringify({status:'completed',thread_id:id}));
 if(url.pathname==='/api/preferences')return res.end(JSON.stringify({user:account,revision:1,settings:{theme:'gemini-light',sendMode:'confirm',runningSend:'queued',fastDelivery:'queue'}}));
 if(url.pathname==='/api/codex/projects')return res.end(JSON.stringify({provider:'multi',machine:'alpha',machines:[{id:'alpha',label:'Alpha'}],desktop_ui:true,providers:[{id:'codex',ready:true},{id:'claude',ready:true}],projects:['codex','claude'].map(provider=>({id:provider,name:provider==='codex'?'Codex project':'Claude project',root:'C:/synthetic/'+provider,provider,threads:[{id,provider,title:provider==='codex'?'Codex draft chat':'Claude draft chat',status:{type:'idle'}}]}))}));
 if(url.pathname==='/api/codex/models')return res.end(JSON.stringify({models:['codex','claude'].map(provider=>({id:provider+'-default',provider,name:provider}))}));
 if(url.pathname.includes('/threads/'))return res.end(JSON.stringify({messages:[{id:'same-question',role:'assistant',text:'Choose one',questions:[{title:'Synthetic choice',options:['Yes','No']}]}],next_cursor:null}));res.end('{}');});await new Promise(r=>server.listen(0,'127.0.0.1',r));
 browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
 for(const width of [1280,390]){const before=writes.length;account='alice';const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage();page.setDefaultTimeout(12000);page.on('pageerror',e=>console.error('PAGE ERROR',e.message));await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
 try{await page.goto('http://127.0.0.1:'+server.address().port);await page.waitForFunction(()=>accountPreferencesUser==='alice');
 const open=async tool=>{if(width===390&&await page.getByRole('button',{name:'返回会话列表',exact:true}).isVisible())await page.getByRole('button',{name:'返回会话列表',exact:true}).click();const title=(tool==='codex'?'Codex':'Claude')+' draft chat',button=page.getByRole('button',{name:new RegExp('^'+title)});if(!await button.isVisible())await page.locator('details.project > summary').filter({hasText:(tool==='codex'?'Codex':'Claude')+' project'}).click();await button.click();await page.waitForFunction(provider=>selectedThread?.provider===provider,tool)};
 await open('codex');
 const form=()=>page.locator('#messages .question-form');await form().waitFor();
 const aliceKey=await page.evaluate(()=>formAnswerKey(selectedThread.id,'same-question','alpha','codex'));
 await page.evaluate(()=>{window.oldQuestionForm=document.querySelector('#messages .question-form')});
 await open('claude');await form().waitFor();
 await page.evaluate(()=>{const old=window.oldQuestionForm;old.querySelector('textarea').value='stale answer';old.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}))});assert.equal(writes.length,before,'Stale Codex form cannot submit into Claude');
 await page.evaluate(key=>{completeFormReceipt({threadId:selectedThread.id,formId:'same-question',formAnswerKey:key,user:'alice',provider:'codex',machine:'alpha'},'completed');renderQuestions()},aliceKey);await form().waitFor();
 await open('codex');assert.equal(await form().count(),0,'Only answered Codex form is hidden');
 await open('claude');await form().waitFor();
 account='bob';await page.evaluate(()=>syncAccountPreferences());await page.waitForFunction(()=>accountPreferencesUser==='bob');await page.waitForFunction(()=>!projectBusy);await page.evaluate(()=>loadProjects(false));await page.waitForFunction(()=>!projectBusy);await open('codex');await form().waitFor();
 await page.evaluate(key=>{completeFormReceipt({threadId:selectedThread.id,formId:'same-question',formAnswerKey:key,user:'alice',provider:'codex',machine:'alpha'},'completed');renderQuestions()},aliceKey);await form().waitFor();
 const bobKey=await page.evaluate(()=>formAnswerKey(selectedThread.id,'same-question','alpha','codex'));
 assert.notEqual(aliceKey,bobKey);assert.equal(writes.length,before);
 await form().locator('textarea').fill('Synthetic Bob answer');await form().getByRole('button',{name:'提交选择'}).click();await page.waitForFunction(()=>Object.keys(trackedJobs).length>0||Object.keys(answeredQuestions).some(k=>k.includes('bob')));assert.equal(writes.length,before+1);assert.equal(writes.at(-1).provider,'codex');assert.equal(writes.at(-1).expected_user,'bob');assert.equal(writes.at(-1).confirmed,true);
 console.log('PASS form actual UI',width,'same question/UUID across tools/accounts, stale DOM submission blocked, late receipt isolated; one synthetic fixture POST, no real sends');
 }catch(error){console.error('DRAFT STATE',width,await page.locator('body').innerText(),await page.evaluate(()=>({provider:selectedThread?.provider,providers:[...selectedProviders],projects:projects.map(p=>({id:p.id,name:p.name,provider:p.provider}))})));throw error}finally{await context.close()}}
 assert.equal(writes.length,2);
}finally{await browser?.close();await new Promise(r=>server?server.close(r):r())}})().catch(e=>{console.error(e);process.exitCode=1});
