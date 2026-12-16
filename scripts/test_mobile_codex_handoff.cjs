// Native Codex handoff is explicit. Opening a branch must never submit a turn.
const fs=require('node:fs'), assert=require('node:assert/strict');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const source='11111111-1111-4111-8111-111111111111', branch='22222222-2222-4222-8222-222222222222';
(async()=>{
 const browser=process.env.TEST_WEBKIT?await webkit.launch():await chromium.launch({executablePath:process.env.CHROME_PATH});
 try{
  for(const [width,desktop] of [[320,false],[390,false],[1280,false],[390,true]]){
   const page=await browser.newPage({viewport:{width,height:844},isMobile:width<700,hasTouch:width<700});
   page.setDefaultTimeout(6000);
   const errors=[], posts=[];
   let created=false,blocked=true,modelReads=0,acceptLocal=false;
   page.on('pageerror',error=>errors.push(error.message));
   await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','codex')});
   const original={id:source,provider:'codex',title:'原会话',can_rename:true,local_open:true,can_fork_codex:true,model:'a',updated_at:100,status:{type:'idle'}};
   const nativeId='33333333-3333-7333-8333-333333333333';
   original.cli_resume={session_id:nativeId,command:'cd -- /demo && codex resume '+nativeId};
   original.codex_name_pending=true;
   await page.route('**/*',route=>{
    const req=route.request(),url=new URL(req.url()),path=url.pathname;
    if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
    if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js')});
    if(path.endsWith('/models')){
     modelReads++;
     return route.fulfill({json:{models:[
      {id:'default',provider:'claude',name:'Claude 默认'},
      {id:'default',provider:'codex',name:'跟随 CLI · Alpha',cli_model:'a'},
      {id:'a',provider:'codex',name:'Alpha'},
      {id:'b',provider:'codex',name:'Beta',reasoning_efforts:['low','high','xhigh'],default_effort:'high',fast_tier:'priority'}
     ]}});
    }
    if(path.endsWith('/projects'))return route.fulfill({json:{provider:'multi',desktop_ui:desktop,machine:'217',machines:[{id:'217',label:'217'}],
     providers:[{id:'codex',ready:true}],projects:[{id:'project',name:'demo',root:'/demo',provider:'codex',threads:[
      original,...(created?[{id:branch,provider:'codex',title:'新分支',model:'a',continued_from:source,status:{type:'idle'},updated_at:120}]:[])]}]}});
    if(req.method()==='POST'){
     const body=req.postDataJSON();posts.push({path,body});
     if(path==='/api/codex/threads/'+source+'/fork'&&!blocked){
      created=true;return route.fulfill({json:{thread_id:branch,title:body.title}});
     }
     if(acceptLocal&&body.codex_local&&path.endsWith('/turns')){
      return route.fulfill({status:202,json:{thread_id:source,job_id:'a'.repeat(32),status:'waiting'}});
     }
     return route.fulfill({status:409,json:{error:'测试拒绝'}});
    }
    if(path.includes('/jobs/'))return route.fulfill({json:{id:'a'.repeat(32),status:'running',thread_id:source}});
    if(path.includes('/threads/'))return route.fulfill({json:{messages:[{id:'one',role:'assistant',text:'已完成的历史'}],next_cursor:null}});
    return route.fulfill({json:{}});
   });
   await page.goto('http://workanywhere.test');
   await page.waitForFunction(()=>projects.length&&modelList?.length);
   const open=()=>page.evaluate(id=>{const f=findThread(id);return openThread(f.project,f.thread)},source);
   await open();
   if(desktop){
    // A native owner can have the desktop layout. Keep confirmation and require the advertised queue.
    assert.equal(await page.evaluate(()=>cliBridge()),false);
    assert.notEqual(await page.innerText('#modelButtonLabel'),'本地 · Alpha');
    original.can_queue_codex=true;
    original.session_origin='cli';
    await page.evaluate(()=>loadProjects(true));
    assert.equal(await page.evaluate(()=>localCodex()),false,'an old bridge cannot route a message into VS Code');
    assert(await page.isDisabled('#send'));
    assert.equal(posts.length,0);
    original.codex_terminal=true;
    await page.evaluate(()=>loadProjects(true));
    await page.waitForFunction(()=>document.querySelector('#modelButtonLabel').textContent==='本地 · Alpha');
    assert.equal(await page.isVisible('#handoffNote'),false,'no idle notice in the desktop layout');
    await page.fill('#reply','原窗口继续');
    await page.click('#send');
    await page.waitForSelector('#confirmDialog[open]');
    assert.equal(posts.length,0);
    assert.equal(await page.isVisible('#deliveryModes'),false);
    acceptLocal=true;
    await page.click('#confirmSend');
    await page.waitForSelector('#confirmDialog[open]',{state:'hidden'});
    assert.equal(posts.length,1);
    assert.equal(posts[0].path,'/api/codex/threads/'+source+'/turns');
    assert.deepEqual(posts[0].body,{text:'原窗口继续',confirmed:true,mode:'queue',codex_local:true});
    assert.equal(await page.evaluate(()=>selectedThread.id),source);
    assert.deepEqual(errors,[]);await page.close();continue;
   }
   assert.match(await page.innerText('#threadProject'),/名称待同步/);
   await page.click('#cliResumeButton');
   assert.equal(await page.inputValue('#cliResumeCommand'),original.cli_resume.command);
   assert.equal(posts.length,0);
   await page.click('#cliResumeClose');
   delete original.codex_name_pending;
   original.archived=true;original.title='原会话 · 已归档';
   await page.evaluate(()=>loadProjects(true));
   assert.doesNotMatch(await page.innerText('#threadProject'),/名称待同步/);
   await page.click('#renameThread');
   assert.equal(await page.inputValue('#renameInput'),'原会话');
   await page.click('#renameCancel');
   original.archived=false;original.title='原会话';
   await page.evaluate(()=>loadProjects(true));
   assert.equal(await page.innerText('#send'),'在网页接续');
   assert((await page.innerText('#handoffText')).includes('各自独立'));
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
   await page.fill('#reply','保留草稿');
   await page.click('#send');await page.click('#forkCancel');assert.equal(posts.length,0);
   await page.click('#send');await page.click('#forkConfirm');
   await page.waitForFunction(()=>!forkBusy);
   assert.equal(await page.inputValue('#reply'),'保留草稿');
   assert.equal(await page.evaluate(()=>selectedThread.id),source);
   blocked=false;
   await page.click('#modelButton');await page.click('#modelOptions [data-value="b"]');
   await page.click('#send');await page.fill('#forkTitleInput','新分支');await page.click('#forkConfirm');
   await page.waitForFunction(id=>selectedThread?.id===id&&!forkBusy,branch);
   assert.equal(await page.isVisible('#cliResumeButton'),false,'never offer the parent command on a new branch');
   assert.equal(await page.inputValue('#reply'),'保留草稿');
   assert.equal(await page.inputValue('#modelSelect'),'b');
   assert.equal(posts.length,2);assert(posts.every(p=>p.path.endsWith('/fork')));
   assert.deepEqual(posts.at(-1).body,{title:'新分支'});
   assert.equal(await page.innerText('#send'),'发送');
   const old=modelReads;
   await page.evaluate(()=>modelsReadAt=0);await page.click('#modelButton');
   await page.waitForFunction(()=>!modelRequest);assert(modelReads>old);
   assert.equal(await page.inputValue('#effortSelect'),'high');
   await page.locator('#effortButtons button').last().click();
   await page.keyboard.press('Escape');
   await page.click('#send');await page.waitForFunction(()=>!directBusy);
   assert.equal(posts.at(-1).path,'/api/codex/threads/'+branch+'/turns');
   assert.equal(posts.at(-1).body.thinking,'xhigh');assert.equal(posts.at(-1).body.model,'b');
   await open();
   assert.equal(await page.inputValue('#reply'),'保留草稿');
   assert(await page.isVisible('#openContinuation'));
   original.external_active=true;
   await page.evaluate(()=>loadProjects(true));
   assert(await page.isDisabled('#send'));assert(await page.isVisible('#terminalNote'));
   original.external_active=false;original.local_open=false;original.can_fork_codex=false;
   await page.evaluate(()=>loadProjects(true));
   assert.equal(await page.innerText('#send'),'发送');
   await page.click('#send');await page.waitForFunction(()=>!directBusy);
   assert.equal(posts.at(-1).path,'/api/codex/threads/'+source+'/turns');
   // A capable owner takes the normal Send action. Fork is an explicit, separate choice.
   Object.assign(original,{local_open:true,can_queue_codex:true,codex_terminal:true,can_fork_codex:true});
   await page.evaluate(()=>loadProjects(true));
   assert.equal(await page.innerText('#send'),'发送');
   assert.equal(await page.textContent('#handoffText'),'');
   assert.equal(await page.isVisible('#openContinuation'),true,'keep the existing branch shortcut');
   created=false;
   await page.evaluate(()=>loadProjects(true));
   assert.equal(await page.isVisible('#handoffNote'),false,'no idle notice or empty space above the composer');
   assert.equal(await page.innerText('#modelButtonLabel'),'本地 · Alpha');
   assert.equal(await page.isVisible('#threadSpeedButton'),false);
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
   await page.click('#forkThread');
   assert.match(await page.innerText('#forkConfirmDescription'),/新分支/);
   await page.click('#forkCancel');
   await page.fill('#reply','原窗口继续');
   const before=posts.length;
   await page.click('#send');await page.waitForFunction(()=>!directBusy);
   assert.equal(posts.length,before+1);
   assert.equal(posts.at(-1).path,'/api/codex/threads/'+source+'/turns');
   assert.deepEqual(posts.at(-1).body,{text:'原窗口继续',confirmed:true,mode:'queue',codex_local:true});
   assert.equal(await page.inputValue('#reply'),'原窗口继续','refusal keeps the original draft');
   Object.assign(original,{external_active:true,status:{type:'active'},can_fork_codex:false});
   await page.evaluate(()=>{localStorage.setItem('workanywhere-running-send','steer');return loadProjects(true)});
   assert.equal(await page.innerText('#send'),'排队发送');
   assert.equal(await page.isVisible('#terminalNote'),false);
   assert.equal(await page.isVisible('#stop'),false);
   assert.equal(await page.isVisible('#forkThread'),false);
   acceptLocal=true;
   await page.click('#send');await page.waitForFunction(()=>!directBusy);
   assert.equal(posts.length,before+2);
   assert.deepEqual(posts.at(-1).body,{text:'原窗口继续',confirmed:true,mode:'queue',codex_local:true});
   assert.equal(await page.inputValue('#reply'),'');
   assert.equal(await page.evaluate(()=>selectedThread.id),source);
   await page.click('#modelButton');
   await page.click('#modelOptions [data-value="b"]');
   assert.equal(await page.innerText('#modelButtonLabel'),'预选 · Beta');
   // Forking while idle on a locally-open Codex thread preserves the preselected model.
   Object.assign(original,{external_active:false,status:{type:'idle'},can_fork_codex:true});
   await page.evaluate(()=>loadProjects(true));
   await page.click('#forkThread');
   await page.fill('#forkTitleInput','带预选分叉');
   await page.click('#forkConfirm');
   await page.waitForFunction(id=>selectedThread?.id===id&&!forkBusy,branch);
   assert.equal(await page.inputValue('#modelSelect'),'b');
   await open();
   created=false;
   Object.assign(original,{external_active:true,status:{type:'active'},can_fork_codex:false});
   await page.evaluate(()=>loadProjects(true));
   await page.fill('#reply','等待原窗口释放');
   const countBefore=posts.length;
   await page.click('#send');
   await page.waitForSelector('#confirmDialog[open]');
   assert.match(await page.innerText('#confirmTarget'),/原窗口的模型/);
   await page.click('#confirmBack');
   assert.equal(posts.length,countBefore);
   assert.equal(await page.inputValue('#reply'),'等待原窗口释放');
   original.codex_local_state='queued';
   await page.evaluate(()=>queueSync({projects:true}));
   await page.waitForFunction(()=>selectedThread?.codex_local_state==='queued');
   assert.equal(await page.isVisible('#handoffNote'),true);
   assert.equal(await page.innerText('#handoffText'),'已排队，等待本地处理');
   Object.assign(original,{external_active:false,status:{type:'idle'},can_queue_codex:false,local_open:false});
   delete original.codex_local_state;
   await page.evaluate(()=>queueSync({projects:true}));
   await page.waitForFunction(()=>!selectedThread?.local_open&&!selectedThread?.codex_local_state);
   assert.equal(await page.isVisible('#handoffNote'),false);
   assert.notEqual(await page.innerText('#modelButtonLabel'),'本地 · Alpha');
   assert.equal(await page.inputValue('#modelSelect'),'b');
   assert.equal(await page.innerText('#modelButtonLabel'),'Beta');
   await page.click('#send');
   await page.waitForFunction(()=>!directBusy);
   assert.equal(posts.at(-1).path,'/api/codex/threads/'+source+'/turns');
   assert.equal(posts.at(-1).body.model,'b');
   assert.equal(posts.at(-1).body.codex_local,undefined);
   assert.deepEqual(errors,[]);await page.close();
  }
  console.log('PASS 320/390/1280 Codex local queue in both layouts, native resume, name sync, explicit fork, drafts and release');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
