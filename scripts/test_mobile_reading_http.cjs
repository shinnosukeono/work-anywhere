const {spawn}=require('node:child_process'),readline=require('node:readline'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const child=spawn('python',['-u','scripts/reading_browser_fixture.py'],{stdio:['pipe','pipe','pipe']});let stderr='',browser,diagnosticPage;
 child.stderr.on('data',c=>stderr+=c);const rows=[],pending=[];
 readline.createInterface({input:child.stdout}).on('line',line=>{try{const row=JSON.parse(line);pending.length?pending.shift()(row):rows.push(row)}catch{}});
 const next=()=>rows.length?Promise.resolve(rows.shift()):new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error(stderr.slice(-2000))),15000);pending.push(x=>{clearTimeout(timer);resolve(x)})});
 const command=async(op,extra={})=>{const result=next();child.stdin.write(JSON.stringify({op,...extra})+'\n');return result};
 try{
  const {origin,thread,second}=await next();browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
  const desktop=await browser.newContext({viewport:{width:1280,height:900},extraHTTPHeaders:{'X-WorkAnywhere-User':'alice'}}),mobile=await browser.newContext({viewport:{width:390,height:844},extraHTTPHeaders:{'X-WorkAnywhere-User':'alice'}});
  const a=await desktop.newPage(),b=await mobile.newPage(),writes=[];diagnosticPage=a;for(const p of [a,b])p.on('pageerror',e=>console.error('PAGE ERROR',e.message));a.setDefaultTimeout(12000);b.setDefaultTimeout(12000);
  for(const p of [a,b]){await p.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});p.on('request',r=>{if(r.method()==='POST'&&r.url().includes('/read-progress'))writes.push(JSON.parse(r.postData()))})}
  await a.goto(origin);await a.waitForFunction(()=>accountPreferencesUser==='alice'&&readingPage);
  if(!await a.getByRole('button',{name:/^Synthetic reading/}).isVisible())await a.locator('details.project > summary').click();await a.getByRole('button',{name:/^Synthetic reading/}).click();
  await a.waitForFunction(()=>document.querySelector('#messages').textContent.includes('Synthetic a'));
  await a.waitForFunction(()=>document.querySelector('#readingSyncStatus').textContent.includes('已对齐'));
  await a.waitForFunction(()=>isThreadUnread('11111111-1111-4111-8111-111111111111','alpha')===false);
  let state;for(let n=0;n<40;n++){state=await command('inspect');if(Object.keys(state.marks).length)break;await a.waitForTimeout(100)}
  assert.equal(Object.keys(state.marks).length,1,'Visible native marker must reach actual durable API store');assert.equal(writes[0].expected_user,'alice');assert.equal(writes[0].marker.id,'turn:a');
  await a.evaluate(async id=>{
    cacheThread(id,{messages:[{id:'claude-decoy',role:'assistant',text:'Isolated Claude cached body'}],updatedAt:0},currentMachine,'claude');storeThread(id,currentMachine,'claude');
    const db=await threadDb();const tx=db.transaction('threads','readwrite');tx.objectStore('threads').put({id,schema:2,cacheUser:accountPreferencesUser,cacheMachine:currentMachine,messages:[{text:'Unbound legacy cached body'}],usedAt:999999});await new Promise((resolve,reject)=>{tx.oncomplete=resolve;tx.onerror=reject});
    threadCache.clear();await loadStoredThreads();
  },thread);
  assert.equal(await a.evaluate(id=>cachedThreadEntry(id,currentMachine,'codex').messages[0].text,thread),'Synthetic a');
  assert.equal(await a.evaluate(id=>cachedThreadEntry(id,currentMachine,'claude').messages[0].text,thread),'Isolated Claude cached body');
  assert.equal(await a.evaluate(()=>[...threadCache.values()].some(e=>e.messages.some(m=>m.text==='Unbound legacy cached body'))),false,'Old unscoped IndexedDB rows never rehydrate');
  await a.reload();await a.waitForFunction(()=>document.querySelector('#messages').textContent.includes('Synthetic a'));assert(!await a.locator('#messages').innerText().then(t=>t.includes('Isolated Claude cached body')),'Codex reload never renders the same-UUID Claude cache');
  diagnosticPage=b;await desktop.close();await b.goto(origin);await b.waitForFunction(()=>document.querySelector('#readingSyncStatus').textContent.includes('已对齐'));
  await b.waitForFunction(()=>isThreadUnread('11111111-1111-4111-8111-111111111111','alpha')===false);
  assert.equal(await b.locator('#messages .bubble').count(),0,'Shared baseline clears read indicator without preloading body');
  await command('add',{id:'b',seq:2});await b.reload();await b.waitForFunction(()=>document.querySelector('#readingSyncStatus').textContent.includes('已对齐'));
  await b.waitForFunction(()=>isThreadUnread('11111111-1111-4111-8111-111111111111','alpha')===true);
  await b.getByRole('button',{name:'设置',exact:true}).click();await b.getByLabel('同步阅读状态',{exact:true}).uncheck();await b.locator('#settingsClose').click();
  if(!await b.getByRole('button',{name:/^Synthetic reading/}).isVisible())await b.locator('details.project > summary').click();await b.getByRole('button',{name:/^Synthetic reading/}).click();await b.waitForFunction(()=>document.querySelector('#messages').textContent.includes('Synthetic b'));
  await b.waitForTimeout(1800);state=await command('inspect');assert.equal(Object.values(state.marks)[0].marker.id,'turn:a','Disabled reads never upload');
  await b.getByRole('button',{name:'返回会话列表',exact:true}).click();await b.getByRole('button',{name:'设置',exact:true}).click();await b.getByLabel('同步阅读状态',{exact:true}).check();await b.locator('#settingsClose').click();
  await b.waitForFunction(()=>document.querySelector('#readingSyncStatus').textContent.includes('已对齐'));await b.waitForTimeout(1800);state=await command('inspect');assert.equal(Object.values(state.marks)[0].marker.id,'turn:a','Re-enable from list must not replay disabled-period reads');
  await b.getByRole('button',{name:/^Synthetic reading/}).click();await b.waitForFunction(()=>document.querySelector('#messages').textContent.includes('Synthetic b'));
  for(let n=0;n<40;n++){state=await command('inspect');if(Object.values(state.marks)[0]?.marker.id==='turn:b')break;await b.waitForTimeout(100)}
  assert.equal(Object.values(state.marks)[0].marker.id,'turn:b','Only a new effective view after enable advances shared progress');
  // Browser lifecycle event integration (synthetic persisted events, not a
  // claim that this test forced Chromium to choose its real BFCache).
  await b.evaluate(()=>window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true})));
  await command('add',{id:'c',seq:3});await b.evaluate(()=>window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true})));
  await b.getByRole('button',{name:'返回会话列表',exact:true}).click();await b.getByRole('button',{name:/^Synthetic reading/}).click();await b.waitForFunction(()=>document.querySelector('#messages').textContent.includes('Synthetic c'));
  // A persisted suspension/resume without reload must still accept a later
  // visible native revision; otherwise the previous permanently-closed lane hangs.
  await b.evaluate(()=>window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true})));
  await b.evaluate(()=>window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true})));
  for(let n=0;n<40;n++){state=await command('inspect');if(Object.values(state.marks)[0]?.marker.id==='turn:c')break;await b.waitForTimeout(100)}
  assert.equal(Object.values(state.marks)[0].marker.id,'turn:c','Persisted page lifecycle resumes its existing reading lane');
  const other=await browser.newContext({viewport:{width:1280,height:900},extraHTTPHeaders:{'X-WorkAnywhere-User':'bob'}}),c=await other.newPage();await c.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});await c.goto(origin);await c.waitForFunction(()=>accountPreferencesUser==='bob'&&document.querySelector('#readingSyncStatus').textContent.includes('已对齐'));assert.equal(await c.evaluate(()=>isThreadUnread('11111111-1111-4111-8111-111111111111','alpha')),true,'Another account must not inherit alice baseline');await other.close();
  const splitContext=await browser.newContext({viewport:{width:1600,height:1000},extraHTTPHeaders:{'X-WorkAnywhere-User':'alice'}}),split=await splitContext.newPage();diagnosticPage=split;
  await split.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});await split.goto(origin);await split.waitForFunction(()=>accountPreferencesUser==='alice'&&document.querySelector('#readingSyncStatus').textContent.includes('已对齐'));
  await split.evaluate(async([first,second])=>{const a=findThread(first);await openThread(a.project,a.thread);setSplitOpen(true,false,false);const b=findThread(second);openPaneThread('split',b.project,b.thread);setActivePane('primary');paneZoom='primary';layoutPanes()},[thread,second]);
  const childBaselines=[];split.on('request',request=>{if(request.frame().parentFrame()&&new URL(request.url()).pathname==='/api/codex/read-progress')childBaselines.push(request.url())});
  const child=split.frameLocator('#splitWindow');await child.locator('#messages').getByText('Synthetic x',{exact:true}).waitFor({state:'attached'});
  await split.waitForTimeout(1800);state=await command('inspect');assert.equal(Object.keys(state.marks).length,1,'A loaded hidden iframe must not mark its message read');
  await split.evaluate(()=>{paneZoom=null;layoutPanes()});
  for(let n=0;n<40;n++){state=await command('inspect');if(Object.keys(state.marks).length===2)break;await split.waitForTimeout(100)}
  assert.equal(Object.keys(state.marks).length,2,'A visible child iframe submits through the parent reading lane');
  await split.locator('#settingsButton').click();await split.getByLabel('同步阅读状态',{exact:true}).uncheck();
  assert.equal(await child.locator('#readingSyncToggle').isChecked(),false,'Parent toggle disables every child');
  await split.getByLabel('同步阅读状态',{exact:true}).check();assert.equal(await child.locator('#readingSyncToggle').isChecked(),true);
  await split.locator('#settingsClose').click();assert.deepEqual(childBaselines,[],'Child panes do not create independent alignment lanes');
  await splitContext.close();diagnosticPage=b;
  const timerContext=await browser.newContext({viewport:{width:1280,height:900},extraHTTPHeaders:{'X-WorkAnywhere-User':'alice'}}),timerPage=await timerContext.newPage();diagnosticPage=timerPage;
  await timerPage.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});await timerPage.clock.install();let alignReads=0;
  timerPage.on('request',request=>{if(new URL(request.url()).pathname==='/api/codex/read-progress')alignReads++});
  await timerPage.goto(origin);await timerPage.waitForFunction(()=>readingPage?.ready(accountPreferencesUser));
  await timerPage.clock.pauseAt(new Date(Date.now()+1000));const countBefore=alignReads;console.log('CLOCK BASELINE',await timerPage.evaluate(()=>({now:performance.now(),hidden:document.hidden,ready:readingPage.ready(accountPreferencesUser)})),countBefore);
  await timerPage.clock.fastForward(298000);assert.equal(alignReads,countBefore,'No ten-second reading polling');
  const periodic=timerPage.waitForResponse(r=>new URL(r.url()).pathname==='/api/codex/read-progress');
  await timerPage.clock.fastForward(3000);console.log('CLOCK PERIODIC',alignReads,await timerPage.evaluate(()=>({now:performance.now(),hidden:document.hidden,ready:readingPage.ready(accountPreferencesUser),status:document.querySelector('#readingSyncStatus').textContent})));await(await periodic).finished();assert.equal(alignReads,countBefore+1,'One real HTTP alignment at five minutes');
  await timerPage.locator('#settingsButton').click();await timerPage.getByLabel('同步阅读状态',{exact:true}).uncheck();
  const beforeDisabled=alignReads;await timerPage.clock.fastForward(600000);assert.equal(alignReads,beforeDisabled,'Disabled reading stops periodic HTTP requests');
  await timerContext.close();diagnosticPage=b;
  await mobile.close();await command('reading_offline');await command('add',{id:'d',seq:4});
  const failureContext=await browser.newContext({viewport:{width:390,height:844},extraHTTPHeaders:{'X-WorkAnywhere-User':'alice'}}),failure=await failureContext.newPage();diagnosticPage=failure;
  await failure.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});let faultWrites=0;failure.on('request',r=>{if(r.method()==='POST'&&r.url().includes('/read-progress'))faultWrites++});
  await failure.goto(origin);await failure.waitForFunction(()=>document.querySelector('#readingSyncStatus').textContent.includes('暂未对齐'));
  assert.equal(await failure.evaluate(()=>isThreadUnread('11111111-1111-4111-8111-111111111111','alpha')),true,'Source verification failure preserves unread');assert.equal(faultWrites,0);
  await command('reading_online');await failure.reload();await failure.waitForFunction(()=>readingPage?.ready(accountPreferencesUser));
  assert.equal(await failure.evaluate(()=>isThreadUnread('11111111-1111-4111-8111-111111111111','alpha')),true,'Restoring baseline must not clear a genuinely newer message');
  if(!await failure.getByRole('button',{name:/^Synthetic reading/}).isVisible())await failure.locator('details.project > summary').click();await failure.getByRole('button',{name:/^Synthetic reading/}).click();await failure.waitForFunction(()=>document.querySelector('#messages').textContent.includes('Synthetic d'));
  for(let n=0;n<40;n++){state=await command('inspect');if(Object.values(state.marks).some(r=>r.marker.id==='turn:d'))break;await failure.waitForTimeout(100)}
  assert(Object.values(state.marks).some(r=>r.marker.id==='turn:d'),'Fresh effective read after source recovery is persisted');await failureContext.close();diagnosticPage=null;
  const principalContext=await browser.newContext({viewport:{width:1280,height:900},extraHTTPHeaders:{'X-WorkAnywhere-User':'alice'}}),principal=await principalContext.newPage();diagnosticPage=principal;
  await principal.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});await principal.goto(origin);await principal.waitForFunction(()=>readingPage?.ready('alice'));
  await principalContext.setExtraHTTPHeaders({'X-WorkAnywhere-User':'bob'});
  const mismatch=await principal.evaluate(async id=>{try{await api('/api/codex/threads/'+id+'?provider=codex',{machine:'alpha'});return false}catch(error){return error.stale===true}},thread);
  assert.equal(mismatch,true,'New authenticated account response must not enter the old confirmed page scope');
  await principal.evaluate(()=>syncAccountPreferences());await principal.waitForFunction(()=>accountPreferencesUser==='bob');
  const acceptedIdentity=await principal.evaluate(async id=>(await api('/api/codex/threads/'+id+'?provider=codex',{machine:'alpha'})).history_identity,thread);
  assert.equal(acceptedIdentity.user,'bob');assert.equal(acceptedIdentity.provider,'codex');await principalContext.close();diagnosticPage=null;
  console.log('PASS actual HTTP two contexts: rendered native marker -> durable shared baseline, other device unopened body stays read, newer reply stays unread, disabled no-upload/no-replay, fresh view advances, other account isolated; unified split toggle/no child polling and browser virtual-clock five-minute cadence, source failure preserves unread and recovers, authenticated-account mismatch rejected before preference refresh; no model/native writes');
  await mobile.close();
 }catch(error){if(diagnosticPage)console.error('PAGE STATE',await diagnosticPage.locator('body').innerText(),await diagnosticPage.evaluate(()=>({owner:accountPreferencesUser,reading:Boolean(readingPage),machines,projects})));console.error('FIXTURE',stderr.slice(-2500));throw error}finally{if(browser)await browser.close();child.stdin.write('{"op":"stop"}\n');child.stdin.end();if(child.exitCode===null)await new Promise(resolve=>child.once('exit',resolve));if(child.exitCode!==0)throw Error('Fixture exited '+child.exitCode+': '+stderr.slice(-1800))}
})().catch(e=>{console.error(e);process.exitCode=1});
