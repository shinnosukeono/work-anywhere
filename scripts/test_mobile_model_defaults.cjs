const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('fs'),assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined});
 const settings={theme:'classic',sendMode:'fast',runningSend:'queued',fastDelivery:'queue'};
 const tools=['codex','gemini','claude'],errors=[];
 const models=tools.flatMap(provider=>['default',provider+'-a',provider+'-b'].map(id=>({id,name:id,provider})));
 Object.assign(models.find(m=>m.provider==='codex'&&m.id==='default'),{cli_model:'codex-b',name:'跟随 CLI · codex-b'});
 const id='11111111-1111-1111-1111-111111111111';
 try{
  for(const tool of tools){
   const posts=[],page=await browser.newPage({viewport:{width:tool==='gemini'?1280:390,height:844}});
   page.setDefaultTimeout(6000);page.on('pageerror',e=>errors.push(e.message));
   await page.addInitScript(tool=>{
    window.EventSource=class extends EventTarget{close(){}};
    localStorage.setItem('workanywhere-provider',tool);
    localStorage.setItem('workanywhere-providers',JSON.stringify([tool]));
   },tool);
   await page.route('**/*',r=>{
    const path=new URL(r.request().url()).pathname;
    if(path==='/')return r.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html')});
    if(path==='/assets/markdown-it.min.js')return r.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js')});
    if(path==='/api/preferences'){
     if(r.request().method()==='POST')Object.assign(settings,r.request().postDataJSON().settings);
     return r.fulfill({json:{user:'demo',revision:1,settings}});
    }
    if(path.endsWith('/models'))return r.fulfill({json:{models}});
    if(path==='/api/codex/projects')return r.fulfill({json:{provider:'multi',providers:tools.map(id=>({id,ready:true})),
     projects:[{id:'p',provider:tool,name:'Project',root:'/p',threads:[{id,model:tool+'-a',title:'First',provider:tool,status:{type:'idle'},updated_at:1}]}]}});
    if(path.endsWith('/turns')){posts.push(r.request().postDataJSON());return r.fulfill({json:{job_id:'1'.repeat(32),status:'waiting'}})}
    if(path.includes('/threads/'))return r.fulfill({json:{messages:[],next_cursor:null}});
    return r.fulfill({json:{}});
   });
   await page.goto('http://workanywhere.test/');
   await page.waitForFunction(()=>!!accountPreferencesUser&&modelList?.length);
   if(tool==='codex'){
    assert.equal(await page.evaluate(()=>quickSelectedModel()),'codex-b');
    await page.click('#newButton');
    assert.deepEqual(await page.locator('#newModel option').evaluateAll(os=>os.map(o=>o.value)),['codex-a','codex-b']);
    assert.equal(await page.inputValue('#newModel'),'codex-b');
    await page.click('#newCancel');
   }
   await page.click('#settingsButton');
   const picker=page.locator('#modelDefaults select[data-tool="'+tool+'"]');
   assert.deepEqual(await picker.locator('option').evaluateAll(opts=>opts.map(o=>o.value)),['',tool+'-a',tool+'-b']);
   await picker.selectOption(tool+'-b');
   await page.waitForFunction(()=>!preferenceBusy&&!Object.keys(pendingPreferences).length);
   await page.click('#settingsClose');
   assert.equal(await page.evaluate(()=>quickSelectedModel()),tool+'-b');
   await page.click('#newButton');
   assert.equal(await page.inputValue('#newModel'),tool+'-b');
   const manual=tool==='codex'?'codex-a':'';
   await page.selectOption('#newModel',manual);
   await page.evaluate(()=>fillNewModels());
   assert.equal(await page.inputValue('#newModel'),manual);
   await page.reload();
   await page.waitForFunction(()=>!!accountPreferencesUser&&modelList?.length);
   await page.evaluate(id=>{const f=findThread(id);return openThread(f.project,f.thread)},id);
   await page.waitForFunction(tool=>document.querySelector('#modelSelect').value===tool+'-b',tool);
   const key=await page.evaluate(tool=>modelDefaultKey(tool,currentMachine),tool);
   assert.equal(settings[key],tool+'-b');
   assert.equal(await page.evaluate(tool=>webModel(tool,'unrelated'),tool),'');
   // Simulate another browser updating the account while this thread stays open.
   settings[key]=tool+'-a';await page.evaluate(()=>syncAccountPreferences());
   assert.equal(await page.inputValue('#modelSelect'),tool+'-a');
   settings[key]=tool+'-b';await page.evaluate(()=>syncAccountPreferences());
   assert.equal(await page.inputValue('#modelSelect'),tool+'-b');
   await page.evaluate(tool=>{
    setQuickModel(tool+'-a');
    if(quickSelectedModel()!==tool+'-a')throw new Error('quick selection lost');
    const onceKey=turnKey(tool,currentMachine,null);
    recordAcceptedSubmission({},{onceKey,model:tool+'-a',preserveDraft:true});
   },tool);
   assert.equal(await page.evaluate(()=>quickSelectedModel()),tool+'-b');
   await page.selectOption('#modelSelect',tool+'-a',{force:true});
   await page.evaluate(()=>refreshModelPicker());
   assert.equal(await page.inputValue('#modelSelect'),tool+'-a');
   await page.evaluate(tool=>{
    const onceKey=turnKey(tool,currentMachine,selectedThread.id);
    recordAcceptedSubmission({},{onceKey,model:tool+'-a',preserveDraft:true});
   },tool);
   assert.equal(await page.inputValue('#modelSelect'),tool+'-b');
   if(tool==='codex'){
    assert.deepEqual(await page.evaluate(()=>quickScopedModels().map(m=>m.id)),['codex-a','codex-b']);
    assert.deepEqual(await page.evaluate(()=>{
     const select=document.createElement('select');
     const selected=['default','retired','codex-a'].map(id=>{fillModels(select,id);return select.value});
     return [selected,Array.from(select.options,o=>o.value)];
    }),[['codex-b','codex-b','codex-a'],['codex-a','codex-b']]);
    const local=await page.evaluate(()=>{
     selectedThread.can_queue_codex=true;refreshModelPicker();
     const body=JSON.parse(submitBody('queue',{kind:'reply',text:'demo',localCodex:true,threadId:selectedThread.id}));
     selectedThread.can_queue_codex=false;refreshModelPicker();return body;
    });
    assert.equal(local.codex_local,true);assert(!('model' in local));
   }
   const posted=page.waitForRequest(r=>r.url().endsWith('/turns')||r.url().includes('/turns?'));
   await page.fill('#reply','test');await page.click('#send');await posted;
   assert.equal(posts[0]?.model,tool+'-b');
   assert.deepEqual(errors,[]);await page.close();
   console.log('PASS',tool);
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
