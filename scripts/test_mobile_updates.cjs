const fs=require('fs'),http=require('http'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const html=fs.readFileSync(process.env.UPDATE_TEST_HTML||'apps/mobile/index.html','utf8').replaceAll('__WA_BASE__','').replaceAll('__WA_DEVICE_ID__','test-device');
 let checks=0,slow=false;const changes=[];
 const settings={a:true,b:false};
 const server=http.createServer((req,res)=>{
  const url=new URL(req.url,'http://localhost');url.pathname=url.pathname.replace('/d/test-device','');
  if(url.pathname==='/'){res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'});return res.end(html)}
  if(url.pathname==='/storage.js'){res.writeHead(200,{'Content-Type':'application/javascript'});return res.end(fs.readFileSync('services/connect/static/storage.js'))}
  if(url.pathname==='/assets/markdown-it.min.js'){res.writeHead(200,{'Content-Type':'application/javascript'});return res.end(fs.readFileSync('apps/mobile/vendor/markdown-it.min.js'))}
  if(/^\/assets\/[\w.-]+$/.test(url.pathname)&&fs.existsSync('apps/mobile'+url.pathname)){res.writeHead(200);return res.end(fs.readFileSync('apps/mobile'+url.pathname))}
  if(url.pathname==='/api/codex/events'){res.writeHead(200,{'Content-Type':'text/event-stream'});res.write('event: ready\ndata: {}\n\n');return}
  if(url.pathname==='/api/codex/updates'){
   const machine=url.searchParams.get('machine')||'a';checks++;
   const reply=()=>{const data={supported:true,current_version:machine==='a'?'2026.12.20.1':'2026.12.20.2',latest_version:'2026.12.20.3',automatic:settings[machine],state:'available',notes:'修复消息显示\n<script>window.unsafeRelease=true</script>',last_check:1797735000};res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(data))};
   if(req.method==='POST'){let body='';req.on('data',x=>body+=x);req.on('end',()=>{const value=JSON.parse(body);changes.push({machine,...value});if('automatic'in value)settings[machine]=value.automatic;reply()});return}
   if(slow&&machine==='a')return setTimeout(reply,600);
   return reply();
  }
  let data={};
  if(url.pathname==='/api/codex/projects')data={online:true,provider:'multi',providers:[{id:'codex',ready:true}],machine:'a',machines:[{id:'a',label:'工作电脑'},{id:'b',label:'后台服务器'}],projects:[]};
  if(url.pathname==='/api/codex/models')data={models:[{id:'default',name:'默认',provider:'codex'}]};
  res.writeHead(200,{'Content-Type':'application/json'});res.end(JSON.stringify(data));
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 let browser;
 try{
  browser=await chromium.launch({executablePath:process.env.CHROME_PATH});
  for(const width of [1280,390]){
   slow=false;settings.a=true;settings.b=false;changes.length=0;
   const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage();
   const errors=[];page.on('pageerror',error=>errors.push(error.message));
   await page.goto('http://127.0.0.1:'+server.address().port);
   await page.click('#settingsButton');await page.click('#tab-updates');
   await page.waitForFunction(()=>document.getElementById('updateCurrent').textContent==='2026.12.20.1');
   assert(await page.locator('#updateAutomatic').isChecked());
   assert.equal(await page.evaluate(()=>window.unsafeRelease),undefined);
   await page.selectOption('#updateMachine','b');
   await page.waitForFunction(()=>document.getElementById('updateCurrent').textContent==='2026.12.20.2');
   assert.equal(await page.locator('#updateAutomatic').isChecked(),false);
   await page.check('#updateAutomatic');
   await page.waitForFunction(()=>!document.getElementById('updateAutomatic').disabled);
   assert.deepEqual(changes.at(-1),{machine:'b',automatic:true});
   await page.click('#updateCheck');await page.waitForFunction(()=>!document.getElementById('updateCheck').disabled);
   assert.deepEqual(changes.at(-1),{machine:'b',action:'check'});
   await page.click('#updateInstall');await page.waitForFunction(()=>!document.getElementById('updateInstall').disabled);
   assert.deepEqual(changes.at(-1),{machine:'b',action:'install'});
   slow=true;await page.selectOption('#updateMachine','a');await page.selectOption('#updateMachine','b');
   await page.waitForTimeout(900);
   assert.equal(await page.locator('#updateCurrent').textContent(),'2026.12.20.2');
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);
   if(process.env.TEST_SCREENSHOTS){fs.mkdirSync(process.env.TEST_SCREENSHOTS,{recursive:true});await page.screenshot({path:process.env.TEST_SCREENSHOTS+'/version-updates-'+width+'.png'})}
   await page.click('#settingsClose');await page.waitForFunction(()=>!document.getElementById('settingsDialog').open);
   const before=checks;await page.waitForTimeout(3300);assert.equal(checks,before,'closing settings stops polling');
   assert.deepEqual(errors,[]);await context.close();
  }
  console.log('PASS version settings: desktop/phone, selected-device writes, late-response isolation, automatic switch, check/install actions, plain-text notes, polling cleanup');
 }finally{if(browser)await browser.close();server.closeAllConnections();await new Promise(r=>server.close(r))}
})().catch(error=>{console.error(error);process.exitCode=1});
