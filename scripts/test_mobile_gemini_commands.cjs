// Native command selection and compatibility guards; no actual model calls.
const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH});
 try{
  for(const [width,language] of [[390,'zh-CN'],[1360,'en'],[390,'ja']]){
   const context=await browser.newContext({viewport:{width,height:844}}),page=await context.newPage();
   const errors=[],sent=[];let available=true,reads=0;
   page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(8000);
   await page.addInitScript(lang=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','gemini');localStorage.setItem('wa-ui-language',lang)},language);
   const tid='11111111-1111-4111-8111-111111111111';
   const thread={id:tid,title:'Gemini fixture',provider:'gemini',model:'default',status:{type:'idle'},updated_at:100};
   const project={id:'p',name:'fixture',root:'/work',provider:'gemini',threads:[thread]};
   const commands=[{name:'compact',title:'压缩上下文',description:'压缩原会话；可附带压缩后继续执行的任务，会使用额度'},
    {name:'context',title:'查看上下文',disabled:true,reason:'当前 Antigravity CLI 仅在终端交互模式支持 /context，请在设备终端查看'},
    {name:'usage',title:'查看额度',description:'读取当前设备账号的 Gemini 额度'}];
   await page.route('**/*',async route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
    if(path.includes('markdown-it'))return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
    if(path.endsWith('/projects'))return route.fulfill({json:{provider:'multi',online:true,providers:[{id:'gemini',ready:true}],projects:[project]}});
    if(path.endsWith('/models'))return route.fulfill({json:{models:[{id:'default',name:'Gemini default',provider:'gemini'}]}});
    if(path.endsWith('/turns')){sent.push(JSON.parse(route.request().postData()));return route.fulfill({json:{job_id:'a'.repeat(32),thread_id:tid,status:'waiting'}})}
    if(path.includes('/threads/')){
     if(url.searchParams.get('commands')==='1'){reads++;return route.fulfill({json:available?{native_commands:{state:'ready',provider:'gemini',commands}}:{native_commands:{state:'unsupported',commands:[]}}})}
     return route.fulfill({json:{messages:[],next_cursor:null,queued_instructions:[]}});
    }
    if(path.includes('/jobs/'))return route.fulfill({json:{id:'a'.repeat(32),thread_id:tid,status:'completed'}});
    return route.fulfill({json:{}});
   });
   await page.goto('http://workanywhere.test');await page.waitForFunction(()=>projects.length>0);
   await page.evaluate(()=>openThread(projects[0],projects[0].threads[0]));
   await page.fill('#reply','/');await page.waitForSelector('.slash-item');
   assert.equal(await page.locator('.slash-item').count(),3);assert(reads>0);
   assert.doesNotMatch(await page.locator('#slashMenu').innerText(),/\/goal|\/plugins/);
   const title=await page.locator('.slash-item strong').first().textContent();
   assert.equal(title,{'zh-CN':'压缩上下文',en:'Compact context',ja:'コンテキストを圧縮'}[language]);
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   await page.locator('.slash-item').first().click();assert.equal(await page.inputValue('#reply'),'/compact ');assert.equal(sent.length,0);
   await page.fill('#reply','/compact');await page.click('#send');await page.waitForFunction(()=>!document.querySelector('#reply').value);
   assert.equal(sent[0].text,'/compact');assert.equal(sent.length,1);
   await page.fill('#reply','/context');await page.click('#send');assert.equal(sent.length,1);assert.equal(await page.inputValue('#reply'),'/context');assert(await page.locator('#composeError').isVisible());
   await page.fill('#reply','/us');await page.keyboard.press('Tab');assert.equal(await page.inputValue('#reply'),'/usage ');
   await page.click('#send');await page.waitForFunction(()=>!document.querySelector('#reply').value);assert.equal(sent[1].text.trim(),'/usage');
   await page.fill('#reply','/compcat');await page.click('#send');assert.equal(sent.length,2);assert.equal(await page.inputValue('#reply'),'/compcat');assert(await page.locator('#composeError').isVisible());
   commands[0].disabled=true;commands[0].reason='请在已有对话的 Gemini CLI 会话中执行 /compact';
   await page.evaluate(()=>nativeCommandCatalogs.clear());await page.fill('#reply','/comp');
   await page.waitForFunction(()=>document.querySelector('.slash-item')?.getAttribute('aria-disabled')==='true');
   commands[0].disabled=false;delete commands[0].reason;thread.cli_resume={session_id:'22222222-2222-4222-8222-222222222222'};
   await page.evaluate(()=>queueSync({projects:true}));
   await page.waitForFunction(()=>selectedThread?.cli_resume?.session_id==='22222222-2222-4222-8222-222222222222');
   await page.fill('#reply','/compact');
   await page.waitForFunction(()=>document.querySelector('.slash-item')?.getAttribute('aria-disabled')==='false');
   await page.evaluate(()=>{window.previousEnterSends=enterSends;enterSends=()=>false});
   await page.fill('#reply','/con');await page.keyboard.press('Enter');assert.equal(await page.inputValue('#reply'),'/con\n');assert.equal(sent.length,2);
   await page.evaluate(()=>{enterSends=window.previousEnterSends;nativeCommandCatalogs.clear()});available=false;
   await page.fill('#reply','/');await page.waitForSelector('.slash-notice');await page.fill('#reply','/compact');await page.click('#send');assert.equal(sent.length,2);assert.equal(await page.inputValue('#reply'),'/compact');
   assert.deepEqual(errors,[]);await context.close();
  }
  console.log('PASS Gemini compact/usage dispatch, interactive-only context guard, native capability refresh, old bridge, draft retention, phone keyboard and three languages');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
