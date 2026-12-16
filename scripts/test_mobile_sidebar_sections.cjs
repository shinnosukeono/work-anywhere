// Actual isolated HTTP/API/disk with two browser contexts; no models or real tasks.
const {spawn}=require('node:child_process'),readline=require('node:readline'),fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const child=spawn('python',['-u','scripts/section_browser_fixture.py'],{stdio:['pipe','pipe','pipe']});
 let stderr='',browser;child.stderr.on('data',x=>stderr+=x);const queued=[],waiting=[];
 readline.createInterface({input:child.stdout}).on('line',s=>{try{const v=JSON.parse(s);if(waiting.length)waiting.shift()(v);else queued.push(v)}catch{}});
 const next=()=>queued.length?Promise.resolve(queued.shift()):new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error(stderr.slice(-2500))),15000);waiting.push(v=>{clearTimeout(timer);resolve(v)})});
 const command=async op=>{const result=next();child.stdin.write(JSON.stringify({op})+'\n');return result};
 try{
  const {origin}=await next();browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH});fs.mkdirSync('artifacts/sidebar-sections',{recursive:true});
  for(const width of [1280,390]){
   const context=await browser.newContext({viewport:{width,height:900},extraHTTPHeaders:{'X-WorkAnywhere-User':'alice'},...(width===390?{hasTouch:true,isMobile:true}:{})});
   await context.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','codex')});
   const page=await context.newPage(),errors=[];page.setDefaultTimeout(10000);page.on('pageerror',e=>errors.push(e.message));
   await page.goto(origin);await page.locator('details.project').first().waitFor();
   for(const row of await page.locator('details.project > summary').all()){const name=await row.locator('.project-name').boundingBox();assert(name.width>=80,'project name must retain readable width')}

   const dialog=page.locator('#sidebarSectionDialog');
   async function create(name){await page.getByRole('button',{name:'创建分区',exact:true}).click();await page.locator('#sidebarSectionName').fill(name);await page.locator('#sidebarSectionSave').click();await dialog.waitFor({state:'hidden'})}
   async function move(name,id){const row=page.locator('details.project').filter({has:page.locator('summary .project-name',{hasText:name})});if(width===1280)await row.locator('summary').hover();await page.getByRole('button',{name:'项目分区：'+name,exact:true}).click();await page.locator('#sidebarSectionTarget').selectOption(id);await page.locator('#sidebarSectionSave').click();await dialog.waitFor({state:'hidden'})}
   const label='Research '+width;await create(label);let state=(await command('state')).state;const id=state.sections.find(s=>s.name===label).id;
   await move('One',id);await move('Two',id);const section=page.locator('.sidebar-section[data-section-id="'+id+'"]');assert.equal(await section.locator('details.project').count(),2);
   const one=section.locator('details.project').filter({hasText:'One'});if(await one.getAttribute('open')===null)await one.locator('summary').click();await page.waitForFunction(()=>document.querySelector('.sidebar-section details.project')?.open&&document.getElementById('projects').getAttribute('aria-busy')!=='true');
   await page.getByRole('button',{name:'收起分区：'+label,exact:true}).click();await page.getByRole('button',{name:'展开分区：'+label,exact:true}).waitFor();assert.equal(await section.locator('details.project').count(),0);
   await page.reload();await page.getByRole('button',{name:'展开分区：'+label,exact:true}).waitFor();await page.getByRole('button',{name:'展开分区：'+label,exact:true}).click();await section.locator('details.project').first().waitFor();
   assert.equal(await section.locator('details.project[open]').count(),1,'project open state survives independent section folding/reload');
   await page.locator('#settingsButton').click();await page.locator('#projectPinsSettings').click();
   await page.getByRole('button',{name:'置顶项目：One',exact:true}).click();await page.getByRole('button',{name:'取消项目置顶：One',exact:true}).waitFor();
   assert.equal(await section.locator('details.project').count(),1);assert.equal(await page.locator('#projects details.project').filter({hasText:'One'}).count(),1);
   state=(await command('state')).state;assert.equal(state.projects[Object.keys(state.projects).find(k=>JSON.parse(k)[1]==='folder:p1')],id);
   await page.getByRole('button',{name:'取消项目置顶：One',exact:true}).click();await section.locator('details.project').filter({hasText:'One'}).waitFor();
   await page.locator('#projectPinsClose').click();await page.locator('#settingsClose').click();
   await page.getByRole('button',{name:'重命名分区：'+label,exact:true}).click();await page.locator('#sidebarSectionName').fill(label+' renamed');await page.locator('#sidebarSectionSave').click();await dialog.waitFor({state:'hidden'});
   // A second device reads durable membership; another login never receives it.
   const device=await browser.newContext({viewport:{width:1280,height:900},extraHTTPHeaders:{'X-WorkAnywhere-User':'alice'}});await device.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','codex')});const second=await device.newPage();await second.goto(origin);await second.getByRole('button',{name:'收起分区：'+label+' renamed',exact:true}).waitFor();
   await create('Remote '+width);await second.getByRole('button',{name:'创建分区',exact:true}).click();await second.locator('#sidebarSectionName').fill('Stale '+width);await second.locator('#sidebarSectionSave').click();await second.getByText('侧栏已在其他页面更新，请核对后重试',{exact:true}).waitFor();assert.equal(await second.locator('#sidebarSectionName').inputValue(),'Stale '+width);await second.locator('#sidebarSectionCancel').click();await device.close();
   const bob=await browser.newContext({extraHTTPHeaders:{'X-WorkAnywhere-User':'bob'}}),bp=await bob.newPage();await bp.goto(origin);await bp.getByRole('button',{name:'创建分区',exact:true}).waitFor();assert.equal(await bp.locator('.sidebar-section').count(),0);await bob.close();
   await command('fail');await page.getByRole('button',{name:'创建分区',exact:true}).click();await page.locator('#sidebarSectionName').fill('Keep draft '+width);await page.locator('#sidebarSectionSave').click();await page.getByText('侧栏分类暂时无法读取或保存，原记录保留',{exact:true}).waitFor();assert.equal(await page.locator('#sidebarSectionName').inputValue(),'Keep draft '+width);await page.locator('#sidebarSectionCancel').click();await command('repair');
   await page.screenshot({path:'artifacts/sidebar-sections/sections-active-'+width+'.png'});
   await page.getByRole('button',{name:'删除分区：'+label+' renamed',exact:true}).click();await page.locator('#sidebarSectionCancel').click();assert.equal(await section.count(),1);
   await page.getByRole('button',{name:'删除分区：'+label+' renamed',exact:true}).click();await page.locator('#sidebarSectionSave').click();await dialog.waitFor({state:'hidden'});assert.equal(await section.count(),0);assert.equal(await page.locator('#projects details.project').count(),2);
   const malicious='<img src=x onerror=window.sectionInjected=1>';await create(malicious);assert.equal(await page.locator('.sidebar-section img').count(),0);assert.equal(await page.evaluate(()=>window.sectionInjected),undefined);
   // Remove only synthetic empty metadata created by this test, using the public endpoint.
   const snap=(await command('state')).state;let revision=snap.revision;
   for(const s of snap.sections){const response=await context.request.post(origin+'/api/sidebar',{headers:{Origin:origin},data:{expected_user:'alice',revision,operation:{action:'delete',section:s.id}}});assert.equal(response.status(),200);revision=(await response.json()).revision}
   await page.reload();await page.locator('details.project').first().waitFor();await page.screenshot({path:'artifacts/sidebar-sections/sections-'+width+'.png'});assert.deepEqual(errors,[]);await context.close();
  }
  console.log('PASS real API/disk Section create/rename/move/delete, independent collapse/project open, pin unique tree, reload/two devices/account isolation, stale revision rejection and failed-save draft at1280/390');
 }finally{if(browser)await browser.close();child.stdin.write('{"op":"stop"}\n');child.stdin.end();await new Promise(resolve=>{child.once('exit',resolve);setTimeout(()=>{child.kill();resolve()},5000).unref()})}
})().catch(e=>{console.error(e);process.exitCode=1});
