const fs=require('fs'),assert=require('assert');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
// Gemini conversations from the Antigravity desktop app: the list tags them "桌面版"; one already
// continued on the web opens that continuation instead of starting another; one the app is running
// right now cannot be continued until it ends, so two agents never work in the same folder at once.
(async()=>{
 const browser=await chromium.launch({...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{}),headless:true});
 try{
 const page=await browser.newPage({viewport:{width:1280,height:900}});page.setDefaultTimeout(5000);
 const errors=[],dialogs=[],posts=[];
 page.on('pageerror',e=>errors.push(e.message));
 page.on('dialog',d=>{dialogs.push(d.message());void d.dismiss()});
 await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','gemini');Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>{window.copiedTerminalCommand=text}}})});
 const project='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',desk='82917d00-4fd3-48a1-9135-4f0144f6c079',running='93a28e11-5fe4-49b2-a246-5f1255b7d18a',fresh='a4b39f22-60f5-4ac3-b357-6a2366c8e29b';
 const older='c0000000-0000-0000-0000-000000000001',newer='c0000000-0000-0000-0000-000000000002',cli='4a8ef8bc-0000-0000-0000-000000000000';
 const now=Date.now()/1000,day=86400;
 const terminalCommand="cd -- '/home/u/my project' && /home/u/.gemini/bin/agy --conversation native-gemini-id";
 const listing={provider:'multi',device:'217',providers:[{id:'claude',name:'Claude Code',ready:true},{id:'gemini',name:'Gemini',ready:true}],projects:[
  {id:project,name:'mat_llm',provider:'gemini',root:'/home/u/mat_llm',threads:[
   {id:running,gemini_origin:'plugin',title:'Desktop run that is still going on in the app',provider:'gemini',status:{type:'active'},desktop_only:true,native_import_available:true,external_active:true,updated_at:now-20},
   {id:newer,cli_resume:{session_id:'native-gemini-id',command:terminalCommand},title:'接续：Creating MATARIA-GYM Environment Ideas',provider:'gemini',status:{type:'idle'},continued_from:desk,updated_at:now-2*3600},
   {id:desk,gemini_origin:'desktop',title:'Creating MATARIA-GYM Environment Ideas',provider:'gemini',status:{type:'idle'},desktop_only:true,native_import_available:true,updated_at:now-3*day},
   {id:older,title:'接续：Creating MATARIA-GYM Environment Ideas',provider:'gemini',status:{type:'idle'},continued_from:desk,updated_at:now-4*day},
   {id:fresh,title:'Fresh desktop chat',provider:'gemini',status:{type:'idle'},desktop_only:true,native_import_available:true,updated_at:now-9*day},
   {id:cli,gemini_origin:'cli',title:'目标为 AGI',provider:'gemini',status:{type:'idle'},updated_at:now-10*day}]}]};
 await page.route('**/*',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
  if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
  if(path==='/api/codex/projects')return route.fulfill({json:listing});
  if(path==='/api/codex/models')return route.fulfill({json:{models:[{id:'default',name:'Gemini 默认',provider:'gemini'}]}});
  if(request.method()==='POST'){posts.push({path,body:JSON.parse(request.postData())});return route.fulfill({status:202,json:{job_id:'b'.repeat(32),thread_id:JSON.parse(request.postData()).native_import?'full-thread':JSON.parse(request.postData()).continue_from===desk?newer:'new-thread',status:'waiting'}})}
  if(path.startsWith('/api/codex/threads/'))return route.fulfill({json:{messages:[{id:'m-'+path.split('/')[4],role:'assistant',text:'MatTools 准确率 61%'}],next_cursor:null}});
  if(path.startsWith('/api/codex/jobs/'))return route.fulfill({json:{status:'waiting'}});
  return route.fulfill({json:{}});
 });
 const shots='/tmp/wa-b2-page-shots';fs.mkdirSync(shots,{recursive:true});
 const frames=()=>page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
 const open=async id=>{await page.evaluate(id=>{const found=findThread(id);return openThread(found.project,found.thread)},id);await page.waitForSelector('[data-message-id="m-'+id+'"]')};
 // A session may also appear in the homepage's recent section.
 const row=id=>page.locator('#projects .thread[data-thread-id="'+id+'"]').first();
 const visible=selector=>page.locator(selector).isVisible();
 // Every row is tagged only if it is a desktop-app conversation. The tag sits inside the row after the title,
 // or on the project line above it in rows that name their project (the running list), leaving the title its width.
 const checkTags=async width=>{
  for(const thread of listing.projects[0].threads){
   const tag=row(thread.id).locator('.thread-desktop');
   const origin=({plugin:'插件',desktop:'桌面版',cli:'CLI'})[thread.gemini_origin]||(thread.desktop_only?'编辑器':'');
   assert.equal(await tag.count(),origin?1:0,thread.title+' at '+width+'px');
   if(!origin)continue;
   assert.equal(await tag.innerText(),origin);
   const box=await row(thread.id).boundingBox(),tagBox=await tag.boundingBox(),title=await row(thread.id).locator('.thread-title').boundingBox();
   assert(tagBox.x>=box.x&&tagBox.x+tagBox.width<=box.x+box.width,'the tag stays inside the row at '+width+'px');
   assert(title.x+title.width<=tagBox.x||tagBox.y+tagBox.height<=title.y,'the title does not run under the tag at '+width+'px');
   assert(tagBox.y>=box.y&&tagBox.y+tagBox.height<=box.y+box.height);
   assert(title.width>=100,'the title keeps room to be read at '+width+'px: '+title.width);
  }
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'no sideways scrolling at '+width+'px');
 };

 await page.goto('http://workanywhere.test/');await page.locator('.project summary').click();await frames();
 await checkTags(1280);
 assert.equal(await row(desk).getAttribute('aria-label'),'Creating MATARIA-GYM Environment Ideas，桌面版','screen readers hear the tag too');
 assert.equal(await row(running).getAttribute('aria-label'),'Desktop run that is still going on in the app，插件，运行中');
 await page.locator('.sidebar').screenshot({path:shots+'/list-desktop.png'});

 // Already continued on the web: the note offers the newest continuation instead of yet another one.
 await open(desk);
 assert.equal(await visible('#handoffNote'),true);
 assert.equal(await visible('#openContinuation'),true,'a conversation continued before offers its continuation');
 assert.equal(await page.locator('#openContinuation').innerText(),'打开接续的会话');
 assert.equal(await page.locator('#send').innerText(),'继续会话','sending reuses the existing continuation');
 await frames();await page.locator('.composer-wrap').screenshot({path:shots+'/continued-desktop.png'});
 await page.click('#openContinuation');await page.waitForSelector('[data-message-id="m-'+newer+'"]');
 assert.equal(await page.evaluate(()=>selectedThread.id),newer,'the newest continuation opens');
 assert.equal(await page.locator('#threadTitle').innerText(),'接续：Creating MATARIA-GYM Environment Ideas');
 assert.equal(await visible('#handoffNote'),false,'the continuation is a web session, replied to in place');
 assert.equal(await page.locator('#send').innerText(),'发送');
 assert.equal(posts.length,0,'opening the continuation sends nothing');

 // Sending from the original desktop record reuses the same continuation and opens its history.
 await open(desk);
 await page.fill('#reply','换个方向再试');await page.click('#send');
 await page.waitForFunction(id=>selectedThread?.id===id,newer);
 assert.equal(await page.locator('#threadTitle').innerText(),'接续：Creating MATARIA-GYM Environment Ideas');
 assert.equal(posts.length,1);
 assert.equal(posts[0].path,'/api/codex/projects/'+project+'/threads');
 assert.equal(posts[0].body.continue_from,desk);

 // The native CLI id is different from the web id. Copy the exact command on phone and desktop.
 for(const width of [390,1280]){
  await page.setViewportSize({width,height:900});
  assert.equal(await page.locator('#cliResumeButton').isVisible(),true);
  const hit=await page.locator('#cliResumeButton').evaluate(e=>({width:e.offsetWidth,height:e.offsetHeight}));assert(hit.width>=44&&hit.height>=44,JSON.stringify({width,hit}));
  await page.click('#cliResumeButton');
  assert.match(await page.locator('#cliResumeMachine').innerText(),/217/);
  assert.equal(await page.locator('#cliResumeCommand').inputValue(),terminalCommand);
  await page.click('#cliResumeCopy');
  assert.equal(await page.evaluate(()=>window.copiedTerminalCommand),terminalCommand);
  assert.equal(await page.locator('#cliResumeCopy').innerText(),'已复制');
  await page.locator('#cliResumeDialog').screenshot({path:shots+'/cli-resume-'+width+'.png',animations:'disabled'});
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.click('#cliResumeClose');
 }

 // Never continued: no link, the button reads as before.
 await open(fresh);
 assert.equal(await page.locator('#cliResumeButton').isVisible(),false,'desktop-only records have no CLI resume command');
 assert.equal(await visible('#handoffNote'),true);
 assert.equal(await visible('#openContinuation'),false);
 assert.equal(await page.locator('#send').innerText(),'在网页继续');

 // Running in the desktop app right now: "在网页继续" is off and the note says why; Enter sends nothing either.
 await open(running);
 assert.equal(await visible('#handoffNote'),true);
 assert.match(await page.locator('#handoffNote').innerText(),/编辑器正在运行，等它结束后再在网页继续/);
 assert.equal(await page.locator('#send').innerText(),'在网页继续');
 await page.fill('#reply','接着跑下一批');
 assert.equal(await page.locator('#send').isDisabled(),true,'no web session starts while the app is working in the folder');
 assert.equal(await page.locator('#send').getAttribute('title'),'编辑器正在运行，等它结束后再在网页继续');
 await page.press('#reply','Enter');await page.waitForTimeout(100);
 assert.equal(posts.length,1,'nothing was sent');
 assert.equal(await page.inputValue('#reply'),'接着跑下一批','what was typed stays');
 await frames();await page.locator('.composer-wrap').screenshot({path:shots+'/running-desktop.png'});

 // Once the app finishes, the next refresh turns the button back on.
 listing.projects[0].threads[0]={...listing.projects[0].threads[0],status:{type:'idle'},external_active:false};
 await page.evaluate(()=>loadProjects(true));
 await page.waitForFunction(()=>!document.querySelector('#send').disabled);
 assert.doesNotMatch(await page.locator('#handoffNote').innerText(),/编辑器正在运行/);
 listing.projects[0].threads[0]={...listing.projects[0].threads[0],status:{type:'active'},external_active:true};
 await page.evaluate(()=>loadProjects(true));
 await page.waitForFunction(()=>document.querySelector('#send').disabled);

 // A phone: the tag fits beside the title, and the note and the disabled button fit the screen.
 await page.setViewportSize({width:390,height:844});await frames();
 await frames();await page.screenshot({path:shots+'/running-phone.png'});
 assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'no sideways scrolling in the conversation on a phone');
 const note=await page.locator('#handoffNote').boundingBox(),send=await page.locator('#send').boundingBox();
 assert(note.x>=0&&note.x+note.width<=390&&send.x+send.width<=390,'the note and the button fit a phone screen');
 await open(desk);await frames();await page.screenshot({path:shots+'/continued-phone.png'});
 const link=await page.locator('#openContinuation').boundingBox();
 assert(link.x>=0&&link.x+link.width<=390&&link.height>=32,'the link is a tappable button on a phone: '+JSON.stringify(link));
 await page.click('#back');await page.waitForSelector('.sidebar',{state:'visible'});await frames();
 await checkTags(390);
 await page.screenshot({path:shots+'/list-phone.png'});

 await open(desk);
 assert.equal(await visible('#importFullContinuation'),true,'legacy continuation offers complete native import');
 await page.click('#importFullContinuation');
 assert.equal(posts.length,1,'import needs the next instruction');
 await page.fill('#reply','从原始完整历史继续');
 await page.click('#importFullContinuation');
 await page.waitForFunction(()=>document.querySelector('#threadTitle').textContent==='正在接续会话…');
 assert.equal(posts.length,2);
 assert.equal(posts[1].body.native_import,true);
 assert.equal(posts[1].body.continue_from,desk);
 assert.equal(posts[1].body.text,'从原始完整历史继续');
 listing.projects[0].threads.find(t=>t.id===newer).native_import=true;
 await page.evaluate(()=>loadProjects(true));await open(desk);
 assert.equal(await visible('#importFullContinuation'),false,'complete imports are reused, not offered again');
 assert.match(await page.locator('#handoffText').innerText(),/完整历史已导入/);

 // A bridge that can load the original must never post to the create/fork endpoint.
 const original=listing.projects[0].threads.find(t=>t.id===desk);
 Object.assign(original,{gemini_original:true,cli_resume:{command:terminalCommand,session_id:desk},updated_at:now+1});
 await page.waitForFunction(async id=>{
   if(projectBusy)return false;
   await loadProjects(true);
   return findThread(id)?.thread.gemini_original===true;
 },desk);
 await open(desk);
 assert.match(await page.locator('#handoffText').innerText(),/直接续写/);
 assert.equal(await visible('#importFullContinuation'),false);
 assert.equal(await visible('#cliResumeButton'),true);
 const posted=page.waitForRequest(r=>r.method()==='POST'&&r.url().includes('/threads/'+desk+'/turns'));
 await page.fill('#reply','同一条历史');await page.click('#send');
 await posted;
 assert.equal(posts.length,3);
 assert.equal(posts[2].path,'/api/codex/threads/'+desk+'/turns');
 assert.equal(posts[2].body.gemini_original,true);
 assert(!posts[2].body.continue_from);
 assert.deepEqual(dialogs,[]);
 assert.deepEqual(errors,[]);
 console.log('PASS: Gemini handoffs reuse their session, copy the native CLI command, and wait while the desktop app runs them');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exit(1)});
