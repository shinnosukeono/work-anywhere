const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const tid=n=>'11111111-1111-4111-8111-'+String(n).padStart(12,'0');
(async()=>{const browser=await chromium.launch({executablePath:process.env.CHROME_PATH,headless:true});try{
 fs.mkdirSync('artifacts/project-pin-ui',{recursive:true});
 for(const width of [1280,390]){
  const context=await browser.newContext({viewport:{width,height:900},...(width===390?{hasTouch:true,isMobile:true}:{})});const page=await context.newPage();page.setDefaultTimeout(8000);
  const errors=[],mutations=[];let pins=[],threads=[],fail=false;
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','codex')});
  await page.route('**/*',async route=>{const req=route.request(),path=new URL(req.url()).pathname;
   if(path==='/api/preferences')return route.fulfill({json:{user:'alice',revision:1,initialized:true,settings:{theme:'gemini-light',sendMode:'fast',runningSend:'queued',fastDelivery:'queue'}}});
    if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
   if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js')});
   if(path==='/api/codex/projects/pin'&&req.method()==='POST'){
    const data=req.postDataJSON();mutations.push(data);if(fail)return route.fulfill({status:503,json:{error:'synthetic save failure'}});
    pins=pins.filter(k=>k!==data.project);if(data.pinned)pins.unshift(data.project);return route.fulfill({json:{pinned_projects:pins}});
   }
   if(path==='/api/codex/pin'&&req.method()==='POST'){const data=req.postDataJSON();threads=threads.filter(k=>k!==data.thread);if(data.pinned)threads.push(data.thread);return route.fulfill({json:{pinned_threads:threads}})}
   if(path.endsWith('/projects'))return route.fulfill({json:{provider:'multi',desktop_ui:true,machine:'217',providers:[{id:'codex',ready:true}],pinned_projects:pins,pinned_threads:threads,projects:[{id:'p1',name:'Project One',threads:[]},{id:'p2',name:'Project Two',threads:[]},{id:'p3',name:'Chats',provider:'codex',threads:Array.from({length:8},(_,i)=>({id:tid(i+1),provider:'codex',title:'Chat '+(i+1),updated_at:100+i,status:{type:'idle'}}))}]}});
   if(path.endsWith('/models'))return route.fulfill({json:{models:[{id:'default',provider:'codex',name:'Codex'}]}});
   if(req.method()==='POST')throw new Error('Unexpected mutation '+path);
   return route.fulfill({json:{}});
  });
  await page.goto('http://workanywhere.test');await page.locator('.project[data-project-id$="folder:p2"]').waitFor();
  const order=()=>page.locator('#projects details.project').evaluateAll(es=>es.map(e=>e.dataset.projectId.split('folder:').pop()));
  const pin=async(name)=>{if(width===1280)await page.getByRole('button',{name}).hover();await page.getByRole('button',{name}).click()};
  // Desktop hover first, touch exposes the same independent action.
  if(width===1280)await page.locator('.project[data-project-id$="folder:p2"]>summary').hover();
  await pin('置顶项目：Project Two');await page.getByRole('button',{name:'取消项目置顶：Project Two'}).waitFor();
  assert.equal((await order())[0],'p2');assert.equal(await page.locator('.project[data-project-id$="folder:p2"]').getAttribute('open'),null);assert.deepEqual(threads,[]);
  if(width===1280)await page.locator('.project[data-project-id$="folder:p1"]>summary').hover();await pin('置顶项目：Project One');
  assert.deepEqual((await order()).slice(0,2),['p1','p2']);assert.equal(await page.locator('.project[data-project-id$="folder:p1"]').count(),1);
  await page.reload();await page.getByRole('button',{name:'取消项目置顶：Project One'}).waitFor();assert.deepEqual((await order()).slice(0,2),['p1','p2']);
  await pin('取消项目置顶：Project One');assert.equal((await order())[0],'p2');
  fail=true;if(width===1280)await page.locator('.project[data-project-id$="folder:p1"]>summary').hover();await pin('置顶项目：Project One');
  await page.getByText('项目置顶状态尚未保存，请刷新核对后重试',{exact:true}).waitFor();assert.equal((await order())[0],'p2');
  assert.deepEqual(threads,[]);assert.equal(mutations.length,4);
  await page.screenshot({path:'artifacts/project-pin-ui/pins-'+width+'.png',animations:'disabled'});assert.deepEqual(errors,[]);await context.close();
 }
 console.log('PASS project pin hover/touch, newest-first, unique tree, no summary toggle, reload, failure rollback and independence from thread pins at1280/390; synthetic HTTP');
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
