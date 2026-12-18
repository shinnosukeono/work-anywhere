const fs=require('fs'),assert=require('assert');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
// Agent selection defaults to single on CLI bridges and multiple on the desktop workspace.
// Changing this preference must not change device selection or silently discard an open draft.
const id=n=>'00000000-0000-4000-8000-'+String(n).padStart(12,'0');
const thread=(n,title,provider,updated)=>({id:id(n),title,provider,model:'default',status:{type:'idle'},runtime_phase:'idle',queued_count:0,updated_at:updated});
const project=(pid,name,provider,threads)=>({id:pid,name,provider,root:'/home/u/'+name,threads});
const machines=[{id:'217',label:'217'},{id:'218',label:'218'}];
const tools=(claude=true)=>[{id:'claude',name:'Claude Code',ready:claude,...(claude?{}:{status:'signed_out'})},{id:'codex',name:'Codex',ready:true},{id:'gemini',name:'Gemini',ready:true}];
const listing=(machine,desktop,claude=true)=>({provider:'multi',...(desktop?{desktop_ui:true}:{}),device:machine,providers:tools(claude),machines,machine,projects:machine==='217'
 ?[project('c217','work-anywhere','claude',[thread(1,'Claude on 217','claude',300)]),project('x217','robot_rl','codex',[thread(2,'Codex on 217','codex',200)])]
 :[project('c218','jev-rivals','claude',[thread(3,'Claude on 218','claude',400)]),project('x218','mat_llm','codex',[thread(4,'Codex on 218','codex',100)])]});
(async()=>{
 const browser=await chromium.launch({...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{}),headless:true});
 try{
 const errors=[];let desktop=false,claudeReady=true,requests=[];
 const openPage=async(storage={})=>{
  const page=await browser.newPage({viewport:{width:1280,height:900}});page.setDefaultTimeout(5000);
  page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>void d.dismiss());
  await page.addInitScript(storage=>{
   window.EventSource=class extends EventTarget{close(){}};
   if(!sessionStorage.getItem('test-seeded')){sessionStorage.setItem('test-seeded','1');for(const [key,value] of Object.entries(storage))localStorage.setItem(key,value)}
  },storage);
  await page.route('**/*',async route=>{
   const url=new URL(route.request().url()),path=url.pathname,machine=url.searchParams.get('machine')||'217';
   if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
   if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
   requests.push({path,machine});
   if(path==='/api/codex/projects')return route.fulfill({json:listing(machine,desktop,machine!=='217'||claudeReady)});
   if(path==='/api/codex/models')return route.fulfill({json:{models:[{id:'default',name:'默认',provider:'claude'},{id:'default',name:'默认',provider:'codex'}]}});
   if(path.startsWith('/api/codex/threads/'))return route.fulfill({json:{messages:[],next_cursor:null}});
   return route.fulfill({json:{}});
  });
  await page.goto('http://workanywhere.test/');await page.waitForSelector('#projects .project summary');
  return page;
 };
 const changeMode=async(page,mode)=>{
  await page.click('#settingsButton');
  await page.locator('#prefs-general input[name=providerMode][value='+mode+']').check();
  await page.click('#settingsClose');
  await page.waitForFunction(()=>location.hash!=='#settings');
 };
 const tool=(page,name)=>page.locator('#providerSwitch [data-provider="'+name+'"]');
 const pressedTools=page=>page.locator('#providerSwitch button[aria-pressed="true"]').evaluateAll(list=>list.map(b=>b.dataset.provider));
 const pressedMachines=page=>page.locator('#machineSwitch button[aria-pressed="true"]').evaluateAll(list=>list.map(b=>b.dataset.machine));
 const names=page=>page.locator('#projects details.project > summary .project-name').allTextContents();
 // Every session the list holds, by title (groups need not be open), and the machines the page holds sessions of.
 const listed=page=>page.evaluate(()=>visibleThreadEntries().map(({thread})=>thread.title).sort());
 const held=page=>page.evaluate(()=>[...new Set(projects.map(p=>p.id.slice(1)))]);
 const settle=page=>page.waitForFunction(()=>!projectBusy);
 const titles=page=>page.locator('#providerSwitch button,#machineSwitch button').evaluateAll(list=>list.map(b=>b.title));

 // A browser that last showed the admin's live multi-select page remembers a list of tools and of machines. The CLI
 // workspace reads neither: one tool (the remembered one) and the machine it was on.
 let page=await openPage({'workanywhere-provider':'claude','workanywhere-providers':'["gemini","codex"]','workanywhere-machines':JSON.stringify(machines),
  'workanywhere-machine':'217','workanywhere-selected-machines':'["217","218"]','workanywhere-workspace-provider':'multi'});
 assert.deepEqual(await page.evaluate(()=>[cliMode(),cliBridge()]),[true,true],'the CLI workspace');
 assert.deepEqual(await pressedTools(page),['claude'],'one tool: the remembered one, not the desktop page\'s list');
 assert.deepEqual(await pressedMachines(page),['217'],'one machine: the one it was on');
 assert.deepEqual(await names(page),['work-anywhere'],'that tool\'s projects on that machine');
 assert.deepEqual(await listed(page),['Claude on 217']);
 assert.deepEqual(await held(page),['217'],'only the machine on screen is read into the list');
 assert.ok((await titles(page)).every(t=>!t.includes('可多选')),'no 可多选 on the CLI\'s buttons');

 // In a CLI project group the agent avatar precedes a single title, without a project or machine line.
 await page.locator('#projects .project summary').first().click();
 const row=page.locator(`#projects .project .thread[data-thread-id="${id(1)}"]`);
 assert.deepEqual(await row.evaluate(b=>({context:!!b.querySelector('.thread-project'),device:!!b.querySelector('.thread-device'),icon:b.firstElementChild.matches('.thread-provider[data-provider=claude]'),title:b.querySelector('.thread-title').textContent})),
  {context:false,device:false,icon:true,title:'Claude on 217'},'the avatar sits beside the CLI title');

 // A second tool switches: only it is pressed and listed, and it is remembered (the desktop page's list is left alone).
 await page.locator('#providerSwitch button[data-provider="codex"]').click();
 assert.deepEqual(await pressedTools(page),['codex'],'pressing codex switches to it');
 assert.deepEqual(await names(page),['robot_rl']);
 assert.deepEqual(await listed(page),['Codex on 217']);
 assert.deepEqual(await page.evaluate(()=>[localStorage.getItem('workanywhere-provider'),localStorage.getItem('workanywhere-providers')]),['codex','["gemini","codex"]']);
 // Pressing the tool on screen again keeps it (a single selection cannot be emptied).
 await page.locator('#providerSwitch button[data-provider="codex"]').click();
 assert.deepEqual(await pressedTools(page),['codex']);
 await page.locator('#providerSwitch button[data-provider="gemini"]').click();
 assert.deepEqual(await pressedTools(page),['gemini'],'a third tool switches again');
 await page.locator('#providerSwitch button[data-provider="codex"]').click();
 assert.deepEqual(await pressedTools(page),['codex']);

 // A second machine switches too: its sessions replace the first machine's; nothing of 217 stays in the list.
 requests=[];
 await page.locator('#machineSwitch button[data-machine="218"]').click();
 await page.waitForFunction(()=>currentMachine==='218'&&!projectBusy);await settle(page);
 assert.deepEqual(await pressedMachines(page),['218'],'pressing 218 switches to it');
 assert.deepEqual(await pressedTools(page),['codex'],'the tool stays');
 assert.deepEqual(await names(page),['mat_llm']);
 assert.deepEqual(await listed(page),['Codex on 218']);
 assert.deepEqual(await held(page),['218'],'217\'s sessions are not merged in');
 assert.ok(requests.some(r=>r.path==='/api/codex/projects'&&r.machine==='218'),'218 is read');
 assert.equal(await page.evaluate(()=>localStorage.getItem('workanywhere-selected-machines')),'["217","218"]','the desktop page\'s machine list is left alone');
 await page.locator('#machineSwitch button[data-machine="218"]').click();
 assert.deepEqual(await pressedMachines(page),['218'],'pressing the machine on screen keeps it');
 await page.locator('#machineSwitch button[data-machine="217"]').click();
 await page.waitForFunction(()=>currentMachine==='217'&&!projectBusy);
 assert.deepEqual(await pressedMachines(page),['217']);
 assert.deepEqual(await listed(page),['Codex on 217']);
 assert.deepEqual(await held(page),['217']);

 // The remembered tool is the new-session dialog's default.
 await page.click('#newButton');
 assert.equal(await page.locator('#newDialog h2').innerText(),'新建会话 · 217');
 assert.deepEqual(await page.locator('#newTool button[aria-pressed="true"]').evaluateAll(list=>list.map(b=>b.dataset.provider)),['codex']);
 assert.equal(await page.locator('#newProject').inputValue(),'x217','project options are project ids, as before');
 await page.click('#newCancel');

 // Fallback: the tool on screen signs out; the page uses another for now and comes back once it is ready.
 await page.locator('#providerSwitch button[data-provider="claude"]').click();
 assert.deepEqual(await pressedTools(page),['claude']);
 claudeReady=false;await page.evaluate(()=>loadProjects(false));
 assert.deepEqual(await pressedTools(page),['codex'],'Claude signed out: Codex for now');
 assert.equal(await page.locator('#providerSwitch button[data-provider="claude"]').isDisabled(),true);
 assert.deepEqual(await listed(page),['Codex on 217']);
 assert.equal(await page.evaluate(()=>localStorage.getItem('workanywhere-provider')),'claude','the remembered tool stays Claude');
 claudeReady=true;await page.evaluate(()=>loadProjects(false));
 assert.deepEqual(await pressedTools(page),['claude'],'back to Claude once it is ready');
 assert.deepEqual(await listed(page),['Claude on 217']);
 await page.close();

 // A first visit (nothing remembered) is the CLI workspace from the first answer on: one machine listed, one tool.
 page=await openPage();await settle(page);
 assert.deepEqual(await pressedTools(page),['claude']);
 assert.deepEqual(await pressedMachines(page),['217']);
 assert.deepEqual(await held(page),['217'],'only the first machine\'s sessions are listed (218 is read only for its button)');
 await page.locator('#providerSwitch button[data-provider="codex"]').click();
 assert.deepEqual(await pressedTools(page),['codex']);
 await page.close();

 // Opting in never imports the desktop selection or changes machine selection.
 page=await openPage({'workanywhere-providers':'["gemini"]'});
 await settle(page);
 assert.equal(await page.locator('input[name=providerMode]:checked').inputValue(),'single');
 await changeMode(page,'multi');
 assert.deepEqual(await pressedTools(page),['claude']);
 await tool(page,'codex').click();
 assert.deepEqual(await listed(page),['Claude on 217','Codex on 217']);
 assert.deepEqual(await pressedMachines(page),['217']);
 assert.equal(await page.evaluate(()=>localStorage.getItem('workanywhere-providers')),'["gemini"]');
 await page.reload();await page.waitForSelector('#projects .project summary');await settle(page);
 assert.deepEqual(await pressedTools(page),['codex','claude'],'selection survives reload');
 assert.equal(await page.locator('input[name=providerMode]:checked').inputValue(),'multi');
 claudeReady=false;await page.evaluate(()=>loadProjects(true));
 assert.deepEqual(await names(page),['robot_rl'],'signed-out tools temporarily drop out of the list');
 claudeReady=true;await page.evaluate(()=>loadProjects(true));
 assert.deepEqual(await listed(page),['Claude on 217','Codex on 217'],'the restored tool rejoins on a background poll');
 await page.click('#machineSwitch [data-machine="218"]');
 await page.waitForFunction(()=>currentMachine==='218'&&!projectBusy);
 assert.deepEqual(await pressedMachines(page),['218']);
 assert.deepEqual(await listed(page),['Claude on 218','Codex on 218']);
 await page.locator('#projects summary').filter({hasText:'mat_llm'}).click();
 await page.locator('#projects .thread').filter({hasText:'Codex on 218'}).click();
 await page.fill('#reply','还没发送');
 await changeMode(page,'single');
 assert.deepEqual(await pressedTools(page),['codex'],'keep the open thread, even if its tool was selected second');
 assert.equal(await page.inputValue('#reply'),'还没发送');
 await changeMode(page,'multi');
 assert.deepEqual(await pressedTools(page),['codex','claude']);
 await tool(page,'codex').click();
 assert.deepEqual(await listed(page),['Claude on 218']);
 assert.equal(await page.evaluate(()=>selectedThread),null);
 await tool(page,'claude').click();
 assert.deepEqual(await pressedTools(page),['claude'],'keep at least one tool selected');
 await tool(page,'codex').click();
 await page.locator('#projects .thread').filter({hasText:'Codex on 218'}).click();
 assert.equal(await page.inputValue('#reply'),'还没发送','closing an excluded thread saves its draft');
 await page.close();

 // The admin's desktop workspace (desktop_ui) keeps his multi-select: a second tool or machine is added to the list.
 desktop=true;
 page=await openPage({'workanywhere-providers':'["claude"]','workanywhere-machines':JSON.stringify(machines),'workanywhere-machine':'217','workanywhere-selected-machines':'["217"]'});
 await settle(page);
 assert.deepEqual(await page.evaluate(()=>[cliMode(),cliBridge()]),[true,false],'the desktop workspace');
 assert.deepEqual(await pressedTools(page),['claude']);
 assert.deepEqual(await pressedMachines(page),['217']);
 await page.locator('#providerSwitch button[data-provider="codex"]').click();
 assert.deepEqual((await pressedTools(page)).sort(),['claude','codex'],'desktop: a second tool is added');
 assert.deepEqual(await listed(page),['Claude on 217','Codex on 217']);
 await page.locator('#machineSwitch button[data-machine="218"]').click();
 await page.waitForFunction(()=>projects.some(p=>p._machine==='218')&&!projectBusy);
 assert.deepEqual((await pressedMachines(page)).sort(),['217','218'],'desktop: a second machine is added');
 assert.deepEqual(await listed(page),['Claude on 217','Claude on 218','Codex on 217','Codex on 218']);
 assert.ok((await titles(page)).some(t=>t.includes('可多选')),'his buttons say 可多选');
 assert.equal(await page.evaluate(n=>{const {project,thread}=findThread(n);return threadButton(project,thread).querySelector('.thread-device')?.textContent},id(3)),'218','his rows name the machine');
 await changeMode(page,'single');
 await tool(page,'claude').click();
 assert.deepEqual(await pressedTools(page),['claude']);
 assert.deepEqual(await pressedMachines(page),['217','218'],'agent mode is independent of machine mode');
 await changeMode(page,'multi');
 assert.deepEqual(await pressedTools(page),['codex','claude']);
 await page.close();

 assert.deepEqual(errors,[]);
 console.log('PASS: CLI and desktop defaults, Agent mode, drafts, fallback, reload and independent device selection');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
