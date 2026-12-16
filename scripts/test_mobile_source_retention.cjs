const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{const browser=await chromium.launch({executablePath:process.env.CHROME_PATH,headless:true});try{
 for(const width of [1280,390]){
  const page=await browser.newPage({viewport:{width,height:900}});page.setDefaultTimeout(8000);
  const errors=[],posts=[];let held=false;const heldRoutes=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
  const projects=['codex','claude','gemini'].map((provider,i)=>({id:provider,provider,name:provider,root:'/synthetic/'+provider,
   threads:['cli','desktop','plugin','unknown'].map((origin,j)=>({id:'11111111-1111-4111-8111-'+String(i*4+j+1).padStart(12,'0'),provider,title:'Source '+provider+' '+origin,session_origin:origin,gemini_origin:origin,desktop_only:provider==='gemini'&&origin==='desktop',gemini_original:provider==='gemini'&&origin==='desktop',updated_at:100-i*4-j,status:{type:'idle'},resumable:origin==='cli'}))}));
  await page.route('**/*',async route=>{const req=route.request(),path=new URL(req.url()).pathname;
   if(req.method()==='POST')posts.push(path);
   if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
   if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js')});
   if(path==='/api/preferences')return route.fulfill({json:{user:'alice',initialized:true,revision:1,settings:{theme:'gemini-light',sendMode:'fast',runningSend:'queued',fastDelivery:'queue'}}});
   if(path.endsWith('/projects')){if(held)await new Promise(resolve=>heldRoutes.push(resolve));return route.fulfill({json:{provider:'multi',desktop_ui:true,device:'test',providers:['codex','claude','gemini'].map(id=>({id,ready:true})),projects}})}
   return route.fulfill({json:{}});
  });
  const search=async()=>{await page.locator('#sessionSearchToggle').click();await page.locator('#sessionSearch').fill('Source ');await page.locator('#searchResults .thread').nth(11).waitFor();assert.equal(await page.locator('#searchResults .thread').count(),12)};
  await page.goto('http://workanywhere.test/');await page.locator('details.project').first().waitFor();await search();
  assert.equal(posts.length,0,'catalog discovery never dispatches');
  held=true;await page.reload();await page.locator('details.project').first().waitFor();await search();
  assert.equal(posts.length,0,'cached desktop/plugin sources do not execute on reload');
  assert.deepEqual(errors,[]);held=false;heldRoutes.splice(0).forEach(resolve=>resolve());await page.close();
 }
 console.log('PASS authorized CLI/desktop/plugin/unknown across all three providers at1280/390; cold cache retained before network; no mutations or models');
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
