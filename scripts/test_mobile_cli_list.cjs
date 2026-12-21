const fs=require('fs'),assert=require('assert');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
// The tool bar scopes projects, session status and activity counts to the picked tool.
// Switching tools preserves the other tools' unread results.
(async()=>{
 const browser=await chromium.launch({...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{}),headless:true});
 try{
 const page=await browser.newPage({viewport:{width:1280,height:900}});page.setDefaultTimeout(5000);
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','claude')});
 const id=n=>'00000000-0000-4000-8000-'+String(n).padStart(12,'0');
 const thread=(n,title,provider,updated,extra={})=>({id:id(n),title,provider,model:'default',status:{type:'idle'},runtime_phase:'idle',queued_count:0,updated_at:updated,...extra});
 const project=(projectId,name,provider,root,threads)=>({id:projectId,name,provider,root,threads});
 // Ten projects: mat_llm (Claude + Codex), work-anywhere, two different MiniTrading folders
 // (one shared by Codex and Claude), notes (Claude + Gemini), blog and old.
 const listing={provider:'multi',device:'217',providers:[{id:'claude',name:'Claude Code',ready:true},{id:'codex',name:'Codex',ready:true},{id:'gemini',name:'Gemini',ready:true}],projects:[
  project('claude-mat','mat_llm','claude','/home/u/mat_llm',[thread(1,'Claude idle','claude',300),thread(2,'Claude running','claude',500,{status:{type:'active'},runtime_phase:'running',queued_count:1}),thread(24,'Claude done','claude',450,{desktop_unread:true})]),
  project('codex-mat','mat_llm','codex','/home/u/mat_llm',[thread(3,'Codex mat','codex',350),thread(25,'Codex running','codex',600,{status:{type:'active'},runtime_phase:'running'}),thread(26,'Codex done','codex',550,{desktop_unread:true})]),
  project('gemini-wa','work-anywhere','gemini','/home/u/work-anywhere',[thread(4,'Gemini done','gemini',400,{desktop_unread:true}),thread(5,'Gemini older','gemini',90)]),
  project('codex-trading','MiniTrading','codex','/home/u/trading/MiniTrading',[thread(6,'Trading codex','codex',70)]),
  project('claude-trading','MiniTrading','claude','/home/u/trading/MiniTrading',[thread(7,'Trading claude','claude',60)]),
  project('codex-others','MiniTrading','codex','/home/u/others/MiniTrading',[thread(8,'Others trading','codex',50)]),
  project('claude-notes','notes','claude','/home/u/notes',[11,12,13,14,15,16].map(n=>thread(n,'Note '+n,'claude',n+20))),
  project('gemini-notes','notes','gemini','/home/u/notes',[17,18,19,20].map(n=>thread(n,'Note '+n,'gemini',n+20))),
  project('gemini-blog','blog','gemini','/home/u/blog',[thread(21,'Blog draft','gemini',30)]),
  project('codex-old','old','codex','/home/u/old',[thread(22,'Old fix','codex',20)])]};
 let offline=false,listHits=0;
 await page.route('**/*',async route=>{
  const path=new URL(route.request().url()).pathname;
  if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
  if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
  if(path==='/api/codex/projects'){listHits++;return offline?route.fulfill({status:503,json:{error:'此工作区尚未绑定电脑'}}):route.fulfill({json:listing})}
  if(path==='/api/codex/models')return route.fulfill({json:{models:[{id:'default',name:'默认',provider:'claude'}]}});
  if(path.startsWith('/api/codex/threads/'))return route.fulfill({json:{messages:[],next_cursor:null}});
  return route.fulfill({json:{}});
 });
 const topNames=()=>page.locator('#projects > details.project > summary .project-name').allTextContents();
 const group=name=>page.locator('details.project').filter({has:page.locator('.project-name',{hasText:new RegExp('^'+name+'$')})});
 const titlesIn=name=>group(name).locator('.thread-title').allTextContents();
 const openGroup=name=>group(name).locator('summary').click();
 const pickTool=provider=>page.locator('#providerSwitch [data-provider="'+provider+'"]').click();

 await page.goto('http://workanywhere.test/');await page.waitForSelector('.project summary');

 // The tool bar stays; nothing else from the old layout: no refresh button or footer. 最近 (recent sessions) is in the header.
 assert(await page.locator('#providerSwitch').isVisible(),'the tool bar is shown');
 assert.equal(await page.locator('#providerSwitch [aria-pressed="true"]').getAttribute('data-provider'),'claude','the last tool picked');
 for(const selector of ['#refresh','.side-foot'])assert.equal(await page.locator(selector).isVisible(),false,selector+' is hidden');
 assert.equal(await page.locator('#runningSummary').isVisible(),true,'最近 in the header');
 assert.equal(await page.locator('#empty strong').textContent(),'继续你的工作');
 assert.equal(await page.locator('#threadProject').textContent(),'从左侧打开一条会话');
 assert.equal(await page.title(),'Work Anywhere');

 // Running and unread sessions stay in their project and match the picked tool.
 await openGroup('mat_llm');
 assert.equal(await page.locator('#recentTasks').count(),0);
 assert.deepEqual(await page.locator('#runningTasks .thread.running .thread-title').allTextContents(),['Claude running']);
 assert.equal(await group('mat_llm').locator('.thread.running').count(),1);
 assert.equal(await page.locator('#runningTasks .thread.running .thread-provider').getAttribute('data-provider'),'claude');
 assert.deepEqual(await page.locator('#projects .thread:has(.done-dot):not(.running) .thread-title').allTextContents(),['Claude done']);
 assert.equal(await page.locator('#projects .thread:has(.done-dot):not(.running) .thread-provider').getAttribute('data-provider'),'claude');
 assert.equal(await page.locator('#notificationCount').textContent(),'1');
 assert.equal(await page.locator('#runningLabel').textContent(),'运行 1');

 // Below them, only Claude's folders: one group per folder, most recent first.
 assert.deepEqual(await topNames(),['mat_llm','MiniTrading','notes']);
 assert.equal(await page.locator('#projects .project-fold').count(),0,'nothing is folded away while nothing is archived');
 assert.deepEqual(await titlesIn('mat_llm'),['Claude running','Claude done','Claude idle'],'all Claude sessions stay in their folder');
 assert.equal(await group('mat_llm').locator('.thread-project-name').count(),0,'cards inside a group do not repeat the project name');
 await openGroup('notes');
 assert.deepEqual(await titlesIn('notes'),['Note 16','Note 15','Note 14','Note 13','Note 12','Note 11'],'not Gemini\'s notes');

 // The open state survives a list update that adds a session to the folder.
 listing.projects[0].threads.push(thread(23,'Claude new','claude',320));
 await page.evaluate(()=>loadProjects(false));
 await page.waitForFunction(()=>projects[0].threads.length===4);
 assert.equal(await group('mat_llm').evaluate(e=>e.open),true);
 assert.deepEqual(await titlesIn('mat_llm'),['Claude running','Claude done','Claude new','Claude idle']);
 assert.deepEqual(await page.locator('#projects .thread:has(.done-dot):not(.running) .thread-title').allTextContents(),['Claude done'],'refresh keeps the tool scope');

 // Search covers the picked tool.
 await page.click('#sessionSearchToggle');await page.fill('#sessionSearch','trading');
 assert.deepEqual(await page.locator('#searchResults .thread-title').allTextContents(),['Trading claude']);
 await page.fill('#sessionSearch','codex mat');
 assert.deepEqual(await page.locator('#searchResults .thread-title').allTextContents(),[]);
 await page.locator('#sessionSearch').press('Escape');

 // A new task starts in the open session's folder.
 await group('MiniTrading').locator('summary').click();
 await group('MiniTrading').locator('.thread').filter({hasText:'Trading claude'}).click();
 await page.waitForFunction(()=>selectedThread?.title==='Trading claude');
 assert.equal(await page.title(),'MiniTrading','use only the project name in the browser tab');
 await page.click('#newButton');
 assert.equal(await page.inputValue('#newProject'),'claude-trading','the open session\'s folder, not Claude\'s most recent project');
 await page.click('#newCancel');

 // The phone back button only navigates; unread counts stay in the notification entry.
 await page.setViewportSize({width:390,height:844});
 assert.equal(await page.locator('#back').innerText(),'');
 await page.click('#back');
 assert.equal(await page.title(),'Work Anywhere','leaving the conversation clears the old project');
 await page.locator('#projects .thread:has(.done-dot):not(.running)').click();
 await page.waitForFunction(()=>selectedThread?.title==='Claude done');
 assert.equal(await page.title(),'mat_llm','switching projects on the same agent updates the tab');
 assert.equal(await page.locator('#back').innerText(),'','opening a session keeps the back button unchanged');
 assert.equal(await page.evaluate(id=>Boolean(completionUnread[id]),id(4)),true,'reading Claude preserves Gemini unread');
 await page.click('#back');
 await page.setViewportSize({width:1280,height:900});

 // Picking another tool lists its folders instead; same-named folders show their parent.
 await pickTool('codex');
 assert.deepEqual(await page.locator('#runningTasks .thread.running .thread-title').allTextContents(),['Codex running']);
 assert.deepEqual(await page.locator('#projects .thread:has(.done-dot):not(.running) .thread-title').allTextContents(),['Codex done']);
 assert.equal(await page.locator('#notificationCount').textContent(),'1');
 await page.evaluate(()=>renderActivityPopup());
 assert((await page.locator('#activityItems .thread-provider').evaluateAll(nodes=>nodes.map(n=>n.dataset.provider))).every(provider=>provider==='codex'),'recent popup is scoped too');
 assert.deepEqual(await topNames(),['mat_llm','trading/MiniTrading','others/MiniTrading','old']);
 await openGroup('trading/MiniTrading');
 assert.deepEqual(await titlesIn('trading/MiniTrading'),['Trading codex']);
 await pickTool('gemini');
 await openGroup('work-anywhere');
 assert.deepEqual(await page.locator('#runningTasks .thread.running .thread-title').allTextContents(),[]);
 assert.deepEqual(await page.locator('#projects .thread:has(.done-dot):not(.running) .thread-title').allTextContents(),['Gemini done']);
 assert.equal(await page.locator('#runningLabel').textContent(),'');
 assert.equal(await page.locator('#notificationCount').textContent(),'1');
 assert.equal(await page.locator('#back').textContent(),'');
 assert.deepEqual(await topNames(),['work-anywhere','notes','blog']);
 assert.equal(await page.evaluate(()=>localStorage.getItem('workanywhere-provider')),'gemini','the picked tool is remembered');

 // An offline device shows a status line and a button that immediately retries the list.
 offline=true;await page.evaluate(()=>loadProjects(false));
 const device=page.locator('#machineSwitch button');
 assert.equal(await device.getAttribute('data-state'),'pending');
 assert.equal(await page.locator('#connection').isVisible(),false);
 offline=false;await page.evaluate(()=>loadProjects(false));
 assert.equal(await device.getAttribute('data-state'),'online');
 offline=true;
 for(const expected of ['pending','pending','offline']){
  await page.evaluate(()=>loadProjects(false));
  assert.equal(await device.getAttribute('data-state'),expected);
 }
 assert.equal(await page.locator('#connection').isVisible(),true,'offline status is shown alongside the retry button');
 assert.equal(await device.getAttribute('aria-label'),'217 · 离线，点按重试');
 offline=false;const before=listHits;
 await device.click();
 await page.waitForFunction(()=>document.querySelector('#machineSwitch button')?.getAttribute('aria-label')==='217 · 已连接',null,{timeout:1500});
 assert(listHits>before);

 assert.deepEqual(errors,[]);
 console.log('PASS: tool-scoped projects, session status, recent popup and counts; unread preserved across tools; open state, search, task folder, offline retry');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
