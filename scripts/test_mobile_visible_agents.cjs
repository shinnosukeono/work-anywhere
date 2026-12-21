const fs=require('fs'),assert=require('assert');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');

const id=n=>'00000000-0000-4000-8000-'+String(n).padStart(12,'0');
const thread=(n,title,provider,updated)=>({id:id(n),title,provider,model:'default',status:{type:'idle'},runtime_phase:'idle',queued_count:0,updated_at:updated});
const project=(pid,name,provider,threads)=>({id:pid,name,provider,root:'/home/u/'+name,threads});
const tools=[
  {id:'codex',name:'Codex',ready:true},
  {id:'gemini',name:'Gemini',ready:true},
  {id:'claude',name:'Claude Code',ready:true},
];
const listing=desktop=>({
  provider:'multi',
  ...(desktop?{desktop_ui:true}:{}),
  device:'217',
  providers:tools,
  machines:[{id:'217',label:'217'}],
  machine:'217',
  projects:[
    project('p-claude','claude-proj','claude',[thread(1,'Claude Chat','claude',300)]),
    project('p-codex','codex-proj','codex',[thread(2,'Codex Chat','codex',200)]),
    project('p-gemini','gemini-proj','gemini',[thread(3,'Gemini Chat','gemini',100)]),
  ],
});

async function runSuite(browser,desktop,viewport){
  const errors=[];
  const page=await browser.newPage({viewport});
  page.setDefaultTimeout(5000);
  page.on('pageerror',e=>errors.push(e.message));
  page.on('dialog',d=>void d.dismiss());
  await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
  await page.route('**/*',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
    if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
    if(path==='/api/codex/projects')return route.fulfill({json:listing(desktop)});
    if(path==='/api/codex/models')return route.fulfill({json:{models:[{id:'default',name:'默认',provider:'claude'},{id:'default',name:'默认',provider:'codex'},{id:'default',name:'默认',provider:'gemini'}]}});
    if(path.startsWith('/api/codex/threads/'))return route.fulfill({json:{messages:[{id:'m1',role:'assistant',text:'hello'}],next_cursor:null}});
    return route.fulfill({json:{}});
  });

  const shownButtons=()=>page.locator('#providerSwitch button').evaluateAll(list=>list.map(b=>b.dataset.provider));
  const listedTitles=()=>page.evaluate(()=>visibleThreadEntries().map(({thread})=>thread.title).sort());
  const toggleAgent=async(agent,checked)=>{
    await page.click('#settingsButton');
    const box=page.locator(`#visibleAgentsOptions input[name="visibleAgent"][value="${agent}"]`);
    if(checked)await box.check();else await box.uncheck();
    await page.click('#settingsClose');
    await page.waitForFunction(()=>location.hash!=='#settings');
  };

  try{
    await page.goto('http://workanywhere.test/');
    await page.waitForSelector('#providerSwitch button[data-provider="claude"]');
    assert.deepEqual(await shownButtons(),['codex','gemini','claude'],'all 3 agents shown by default');

    // Open a Claude thread first, then hide Claude Code.
    if(!desktop)await page.locator('#providerSwitch button[data-provider="claude"]').click();
    await page.locator('#projects .project summary',{hasText:'claude-proj'}).click();
    await page.locator(`#projects .project .thread[data-thread-id="${id(1)}"]`).click();
    await page.waitForFunction(tid=>selectedThread?.id===tid,id(1));
    if(viewport.width<768)await page.click('#back');

    await toggleAgent('claude',false);
    assert.deepEqual(await shownButtons(),['codex','gemini'],'Claude Code hidden from sidebar switch');
    assert.equal(await page.evaluate(()=>selectedThread),null,'hiding active agent closes its open thread');
    assert.ok(!(await listedTitles()).includes('Claude Chat'),'Claude threads removed from visible entries');

    // New-session dialog also excludes hidden agents.
    await page.click('#newButton');
    const newTools=await page.locator('#newTool button').evaluateAll(list=>list.map(b=>b.dataset.provider));
    assert.deepEqual(newTools,['codex','gemini'],'new-session dialog excludes hidden agent');
    await page.click('#newCancel');

    // Hide Gemini too: only Codex stays, and its checkbox becomes disabled so at least one remains.
    await toggleAgent('gemini',false);
    assert.deepEqual(await shownButtons(),['codex'],'only Codex remains in sidebar switch');
    assert.deepEqual(await listedTitles(),['Codex Chat'],'only Codex threads remain');
    await page.click('#settingsButton');
    assert.equal(await page.locator('#visibleAgentsOptions input[value="codex"]').isDisabled(),true,'last enabled agent cannot be unchecked');
    assert.equal(await page.locator('#visibleAgentsOptions').isVisible(),true,'settings control stays visible with 1 agent enabled');
    await page.click('#settingsClose');
    await page.waitForFunction(()=>location.hash!=='#settings');

    // Reloading preserves the hidden agents.
    await page.reload();
    await page.waitForSelector('#providerSwitch button[data-provider="codex"]');
    assert.deepEqual(await shownButtons(),['codex'],'hidden agents persist across reload');
    assert.deepEqual(await listedTitles(),['Codex Chat'],'filtered sidebar persists across reload');

    // Re-enabling Claude Code restores it immediately (and selects it in multi-select mode).
    await toggleAgent('claude',true);
    assert.deepEqual(await shownButtons(),['codex','claude'],'re-enabled Claude Code returns to sidebar switch');
    if(desktop){
      assert.deepEqual(await listedTitles(),['Claude Chat','Codex Chat'],'multi-select mode shows re-enabled agent immediately');
    }
    assert.deepEqual(errors,[]);
  }finally{await page.close()}
}

(async()=>{
  const browser=await chromium.launch({...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{}),headless:true});
  try{
    await runSuite(browser,false,{width:1280,height:900});
    await runSuite(browser,true,{width:1280,height:900});
    await runSuite(browser,false,{width:390,height:844});
    console.log('PASS: visible agents toggle in CLI desktop, desktop multi-select, and mobile');
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
