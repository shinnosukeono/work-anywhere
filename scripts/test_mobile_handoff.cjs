const fs=require('fs'),assert=require('assert');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'C:/Program Files/WindowsApps/OpenAI.Codex_26.1120.6357.0_x64__2p2nqsd0c76g0/app/resources/cua_node/bin/node_modules/playwright');
// Old bridges may still send a desktop-only record without an origin.
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
 try{
 const page=await browser.newPage({viewport:{width:1280,height:900}});const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','gemini')});
 const project='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',desk='82917d00-4fd3-48a1-9135-4f0144f6c079',cli='4a8ef8bc-0000-0000-0000-000000000000';
 const listing={provider:'multi',providers:[{id:'claude',name:'Claude Code',ready:true},{id:'gemini',name:'Gemini',ready:true}],projects:[
  {id:project,name:'mat_llm',provider:'gemini',threads:[
   {id:desk,title:'Creating MATARIA-GYM Environment Ideas',provider:'gemini',status:{type:'idle'},desktop_only:true,updated_at:200},
   {id:cli,title:'目标为 AGI',provider:'gemini',status:{type:'idle'},updated_at:100}]}]};
 const posts=[];
 await page.route('**/*',async route=>{
 const request=route.request(),path=new URL(request.url()).pathname;
 if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
 if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
 if(path==='/api/codex/projects')return route.fulfill({json:listing});
 if(path==='/api/codex/models')return route.fulfill({json:{models:[{id:'default',name:'Gemini 默认',provider:'gemini'}]}});
 if(request.method()==='POST'){posts.push({path,body:JSON.parse(request.postData())});return route.fulfill({status:202,json:{job_id:'b'.repeat(32),thread_id:'new-thread',status:'waiting'}})}
 if(path.includes('/threads/'))return route.fulfill({json:{messages:[{id:'m',role:'assistant',text:'MatTools 准确率 61%'}],next_cursor:null}});
 return route.fulfill({json:{status:'waiting'}});
 });
 const visible=selector=>page.locator(selector).isVisible();

 await page.goto('http://workanywhere.test/');await page.locator('.project summary').click();
 assert.equal(await page.evaluate(id=>!!findThread(id),desk),false);
 assert.equal(await page.locator('#importFullContinuation').count(),0);
 await page.locator('.project').getByRole('button',{name:'目标为 AGI',exact:true}).click();
 await page.waitForSelector('[data-message-id="m"]');
 assert.equal(await visible('#handoffNote'),false,'a CLI conversation is replied to in place');
 assert.equal(await page.locator('#send').innerText(),'发送');
 await page.fill('#reply','再采一批新数据');await page.click('#send');
 await page.waitForFunction(()=>!document.querySelector('#reply').value);
 assert.equal(posts.length,1);
 assert.equal(posts[0].path,'/api/codex/threads/'+cli+'/turns');
 assert.equal(posts[0].body.text,'再采一批新数据');
 assert(!('continue_from' in posts[0].body));
 assert(!('gemini_original' in posts[0].body));
 assert.deepEqual(errors,[]);
 console.log('PASS old desktop rows hidden and Gemini replies use CLI session ID');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exit(1)});
