// A Codex conversation must stay reachable in its folder and the complete list as its state changes.
const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const id=n=>'00000000-0000-4000-8000-'+String(n).padStart(12,'0');
const thread=(n,title)=>({id:id(n),title,provider:'codex',model:'default',status:{type:'idle'},runtime_phase:'idle',updated_at:1000-n});
const machines=['217','218'].map(id=>({id,label:id}));
const providers=[{id:'codex',name:'Codex',ready:true},{id:'claude',name:'Claude Code',ready:true}];
const project=(id,threads,provider='codex')=>({id,name:id,root:'/home/demo/'+id,provider,threads});
function listing(machine){
 const main=thread(1,'Mataria A1'),running=thread(2,'推进 MATARIA-A1 研发');
 main.session_origin='web';
 Object.assign(running,{session_origin:'cli',status:{type:'active'},runtime_phase:'running'});
 const projects=machine==='217'?[project('mat_llm',[main,running,
  {...thread(500,'VS Code'),session_origin:'plugin',can_queue_codex:true,codex_terminal:true},
  {...thread(501,'Unknown editor'),session_origin:'editor'},
  {...thread(502,'Gemini plugin'),provider:'gemini',gemini_origin:'plugin'}]),
  project('older',Array.from({length:90},(_,i)=>thread(i+3,'Sample '+(i+1)))),
  project('other',['cli','plugin','desktop','web'].map((session_origin,i)=>({
    ...thread(201+i,'Other tool '+i),provider:'claude',session_origin})),'claude')]:
  [project('other',[thread(1,'Another device')])];
 return {provider:'multi',device:machine,machine,machines,providers,projects};
}
(async()=>{
 const browser=process.env.TEST_WEBKIT?await webkit.launch():await chromium.launch({executablePath:process.env.CHROME_PATH});
 try{
  for(const width of [320,1280]){
   const page=await browser.newPage({viewport:{width,height:800},hasTouch:width<700,isMobile:width<700});
   const errors=[],turns=[],hiddenReads=[];page.setDefaultTimeout(6000);
   page.on('pageerror',e=>errors.push(e.message));
   await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','codex')});
   await page.route('**/*',route=>{
    const request=route.request(),url=new URL(request.url()),path=url.pathname;
    if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html')});
    if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js')});
    if(path==='/api/codex/projects')return route.fulfill({json:listing(url.searchParams.get('machine')||'217')});
    if(path.endsWith('/turns')&&request.method()==='POST')turns.push(path);
    if(path.startsWith('/api/codex/threads/')&&[202,500,501,502].some(n=>path.includes(id(n))))hiddenReads.push(path);
    if(path.startsWith('/api/codex/threads/'))return route.fulfill({json:{messages:[],next_cursor:null}});
    return route.fulfill({json:{}});
   });
   await page.goto('http://workanywhere.test/');
   await page.waitForFunction(()=>!projectBusy&&projects.length>0);
   for(const n of [202,500,501,502]){
    assert.equal(await page.evaluate(tid=>!!findThread(tid),id(n)),false);
   }
   assert.deepEqual(await page.evaluate(data=>tagMachineProjects('217',data)[0].threads.map(t=>t.id),listing('217')),[id(1),id(2)]);
   await page.evaluate(n=>{completionUnread[n]='1';renderSidebar()},id(1));
   const titles=selector=>page.locator(selector+' .thread-title').allTextContents();
   const toggle=page.locator('.session-list-toggle');
   assert.equal(await toggle.innerText(),'全部会话 · 92');
   assert.equal(await page.locator('#runningTasks,#recentTasks').count(),0);
   const folder=page.locator('details.project').filter({has:page.locator('.project-name',{hasText:'mat_llm'})});
   await folder.locator('summary').click();
   const pair=['Mataria A1','推进 MATARIA-A1 研发'];
   assert.deepEqual(await folder.locator('.thread-title').allTextContents(),pair);
   await toggle.click();
   assert.equal((await titles('#allSessions')).length,92);
   assert.deepEqual((await titles('#allSessions')).slice(0,2),pair);
   assert.equal(await page.locator('#allSessions .thread.running').count(),1);
   assert.equal(await page.locator('#allSessions .thread-desktop').count(),0);
   assert.equal(await page.locator('#allSessions [aria-label*="，CLI"]').count(),0);
   assert(await toggle.evaluate(b=>b.getBoundingClientRect().right<=document.querySelector('.sidebar').getBoundingClientRect().right));
   await page.click('#sessionSearchToggle');
   const search=page.locator('#sessionSearch');
   for(const query of ['MATARIA-A1','Mataria A1','mataria_a1','ＭＡＴＡＲＩＡ－Ａ１','matariaa1']){
    await search.fill(query);
    assert.deepEqual(await titles('#searchResults'),pair,query);
   }
   await search.fill('Sample');
   assert.equal((await titles('#searchResults')).length,90);
   await search.press('Escape');assert.equal((await titles('#allSessions')).length,92);
   await toggle.click();assert(await folder.evaluate(el=>el.open));
   await toggle.click();
   await page.locator('#providerSwitch [data-provider="claude"]').click();
   await page.waitForFunction(()=>!projectBusy&&activeProvider==='claude');
   assert.equal(await page.locator('#allSessions .thread-desktop').count(),0);
   assert.deepEqual(await titles('#allSessions'),['Other tool 0','Other tool 3']);
   await page.locator('#providerSwitch [data-provider="codex"]').click();
   await page.waitForFunction(()=>!projectBusy&&activeProvider==='codex');
   await page.locator('#machineSwitch [data-machine="218"]').click();
   await page.waitForFunction(()=>currentMachine==='218'&&!projectBusy);
   assert.deepEqual(await titles('#allSessions'),['Another device']);
   await page.goto('http://workanywhere.test/?machine=217&thread='+id(1));
   await page.waitForFunction(n=>currentMachine==='217'&&selectedThread?.id===n,id(1));
   assert.equal(await page.locator('#threadTitle').innerText(),'Mataria A1');
   // An old pinned thread may also have been the last open chat. Neither
   // the cached history nor a saved URL should cause a read before refresh.
   await page.evaluate(data=>{
    const project=data.projects[0],thread=project.threads.find(t=>t.session_origin==='plugin');
    localStorage.setItem(machineKey('workanywhere-swr-projects'),JSON.stringify({...data,pinned_threads:[thread.id]}));
    localStorage.setItem(machineKey('workanywhere-swr-thread'),JSON.stringify({
     schema:historyCacheSchema,id:thread.id,thread,project,cacheUser:accountPreferencesUser,
     cacheMachine:currentMachine,messages:[{id:'old',role:'assistant',text:'old plug-in'}]}));
    sessionStorage.setItem(machineKey('working996-thread'),thread.id);
    readWorkspaceCache(currentMachine);
    if(localStorage.getItem(machineKey('workanywhere-swr-thread'))||sessionStorage.getItem(machineKey('working996-thread')))throw new Error('stale plugin cache');
    if(JSON.parse(localStorage.getItem(machineKey('workanywhere-swr-projects'))).pinned_threads.length)throw new Error('stale plugin pin');
   },listing('217'));
   await page.goto('http://workanywhere.test/?machine=217&thread='+id(500));
   await page.waitForFunction(()=>!projectBusy&&projects.length>0);
   assert.equal(await page.evaluate(tid=>selectedThread?.id===tid||!!findThread(tid),id(500)),false);
   assert.notEqual(await page.evaluate(()=>JSON.parse(localStorage.getItem(machineKey('workanywhere-swr-thread')))?.id),id(500));
   assert.deepEqual(hiddenReads,[]);
   assert.deepEqual(turns,[]);assert.deepEqual(errors,[]);
   await page.close();
  }
  console.log('PASS 320/1280 full list, project status, search, machine selection and direct open');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
