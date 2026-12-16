const fs=require('fs'),assert=require('assert');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
// Old desktop entries are unavailable. Their independent CLI children remain usable.
(async()=>{
 const browser=process.env.TEST_WEBKIT?await webkit.launch():await chromium.launch({...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{}),headless:true});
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
   {id:running,gemini_origin:'desktop',title:'Desktop run that is still going on in the app',provider:'gemini',status:{type:'active'},desktop_only:true,native_import_available:true,external_active:true,updated_at:now-20},
   {id:newer,session_origin:'cli',cli_resume:{session_id:'native-gemini-id',command:terminalCommand},title:'接续：Creating MATARIA-GYM Environment Ideas',provider:'gemini',status:{type:'idle'},continued_from:desk,updated_at:now-2*3600},
   {id:desk,gemini_origin:'desktop',title:'Creating MATARIA-GYM Environment Ideas',provider:'gemini',status:{type:'idle'},desktop_only:true,native_import_available:true,updated_at:now-3*day},
   {id:older,session_origin:'cli',title:'接续：Creating MATARIA-GYM Environment Ideas',provider:'gemini',status:{type:'idle'},continued_from:desk,updated_at:now-4*day},
   {id:fresh,title:'Fresh desktop chat',provider:'gemini',status:{type:'idle'},desktop_only:true,native_import_available:true,updated_at:now-9*day},
   {id:cli,gemini_origin:'cli',title:'目标为 AGI',provider:'gemini',status:{type:'idle'},updated_at:now-10*day}]}]};
 await page.route('**/*',async route=>{
  const request=route.request(),path=new URL(request.url()).pathname;
  if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
  if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
  if(path==='/api/codex/projects')return route.fulfill({json:listing});
  if(path==='/api/codex/models')return route.fulfill({json:{models:[{id:'default',name:'Gemini 默认',provider:'gemini'}]}});
  if(request.method()==='POST'){posts.push({path,body:JSON.parse(request.postData())});return route.fulfill({status:202,json:{job_id:'b'.repeat(32),thread_id:newer,status:'waiting'}})}
  if(path.startsWith('/api/codex/threads/'))return route.fulfill({json:{messages:[{id:'m-'+path.split('/')[4],role:'assistant',text:'MatTools 准确率 61%'}],next_cursor:null}});
  if(path.startsWith('/api/codex/jobs/'))return route.fulfill({json:{status:'waiting'}});
  return route.fulfill({json:{}});
 });
 await page.goto('http://workanywhere.test/');
 await page.waitForFunction(()=>!projectBusy&&projects.length);
 const ids=()=>page.evaluate(()=>projects.flatMap(p=>p.threads.map(t=>t.id)));
 for(const width of [1280,390,320]){
  await page.setViewportSize({width,height:844});
  assert.deepEqual(await ids(),[newer,older,cli]);
  assert.equal(await page.locator('.thread-desktop').count(),0);
  assert.equal(await page.locator('[aria-label*="，CLI"]').count(),0);
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 }
 Object.assign(listing.projects[0].threads.find(t=>t.id===desk),{gemini_original:true,desktop_only:false,external_active:false});
 await page.evaluate(()=>loadProjects(true));
 assert.deepEqual(await ids(),[newer,older,cli]);
 await page.evaluate(id=>{const hit=findThread(id);return openThread(hit.project,hit.thread)},newer);
 await page.waitForSelector('[data-message-id="m-'+newer+'"]');
 assert.equal(await page.isVisible('#handoffNote'),false);
 await page.click('#cliResumeButton');
 assert.equal(await page.inputValue('#cliResumeCommand'),terminalCommand);
 await page.keyboard.press('Escape');
 await page.fill('#reply','继续');await page.click('#send');
 await page.waitForFunction(()=>!document.querySelector('#reply').value);
 assert.equal(posts.length,1);
 assert.equal(posts[0].path,'/api/codex/threads/'+newer+'/turns');
 for(const key of ['native_import','continue_from','gemini_original'])assert(!(key in posts[0].body));
 assert.deepEqual(errors,[]);
 assert.deepEqual(dialogs,[]);
 console.log('PASS Gemini CLI-only catalog, independent copy, terminal command and send');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exit(1)});
