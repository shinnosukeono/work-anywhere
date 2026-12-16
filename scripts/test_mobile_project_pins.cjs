const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const tid=n=>'11111111-1111-4111-8111-'+String(n).padStart(12,'0');
(async()=>{const browser=await chromium.launch({executablePath:process.env.CHROME_PATH,headless:true});try{
 fs.mkdirSync('artifacts/project-pin-ui',{recursive:true});
 for(const width of [1280,390]){
  const context=await browser.newContext({viewport:{width,height:900},...(width===390?{hasTouch:true,isMobile:true}:{})});const page=await context.newPage();page.setDefaultTimeout(8000);
  const errors=[],mutations=[];let pins=[],threads=[],fail=false,release;
  const firstSave=new Promise(resolve=>release=resolve);
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','codex')});
  await page.route('**/*',async route=>{const req=route.request(),path=new URL(req.url()).pathname;
   if(path==='/api/preferences')return route.fulfill({json:{user:'alice',revision:1,initialized:true,settings:{theme:'gemini-light',sendMode:'fast',runningSend:'queued',fastDelivery:'queue'}}});
    if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
   if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js')});
   if(path==='/api/codex/projects/pin'&&req.method()==='POST'){
    const data=req.postDataJSON();mutations.push(data);if(mutations.length===1)await firstSave;if(fail)return route.fulfill({status:503,json:{error:'synthetic save failure'}});
    pins=pins.filter(k=>k!==data.project);if(data.pinned)pins.unshift(data.project);return route.fulfill({json:{pinned_projects:pins}});
   }
   if(path==='/api/codex/pin'&&req.method()==='POST'){const data=req.postDataJSON();threads=threads.filter(k=>k!==data.thread);if(data.pinned)threads.push(data.thread);return route.fulfill({json:{pinned_threads:threads}})}
   if(path.endsWith('/projects'))return route.fulfill({json:{provider:'multi',desktop_ui:true,machine:'217',providers:[{id:'codex',ready:true}],pinned_projects:pins,pinned_threads:threads,projects:[{id:'p1',name:'Project One',threads:[]},{id:'p2',name:'Project Two',threads:[]},{id:'p3',name:'Chats-with-an-extra-long-project-name-for-narrow-screens',provider:'codex',threads:Array.from({length:8},(_,i)=>({id:tid(i+1),provider:'codex',title:'Chat '+(i+1),updated_at:100+i,status:{type:'idle'}}))}]}});
   if(path.endsWith('/models'))return route.fulfill({json:{models:[{id:'default',provider:'codex',name:'Codex'}]}});
   if(req.method()==='POST')throw new Error('Unexpected mutation '+path);
   return route.fulfill({json:{}});
  });
  await page.goto('http://workanywhere.test');await page.locator('.project[data-project-id$="folder:p2"]').waitFor();
  const order=()=>page.locator('#projects details.project').evaluateAll(es=>es.map(e=>e.dataset.projectId.split('folder:').pop()));
  const dialog=page.locator('#projectPinsDialog'),search=dialog.getByRole('searchbox');
  const openPins=async()=>{
   await page.locator('#settingsButton').click();
   await page.getByRole('button',{name:'项目置顶',exact:true}).click();
   await dialog.waitFor();
  };
  const action=name=>dialog.getByRole('button',{name,exact:true});
  const save=async(name,next)=>{
   await action(name).click();
   await action(next).and(dialog.locator('[aria-disabled=false]')).waitFor();
  };
  const checkTree=async()=>{
   if(width===1280)await page.locator('.project[data-project-id$="folder:p2"]>summary').hover();
   assert.equal(await page.locator('#projects .project-pin-btn').count(),0);
   for(const row of await page.locator('details.project > summary').all()){
    const box=await row.boundingBox();
    assert.equal(box.height,width===390?44:32,JSON.stringify(box));
    assert.equal(await row.locator('button').count(),1);
    const dots=await row.locator('.project-options').boundingBox();
    assert.equal(dots.height,box.height);assert.equal(dots.width,box.height);
    assert(await row.evaluate(el=>el.scrollWidth<=el.clientWidth),'row must fit the sidebar');
   }
  };
  await checkTree();await openPins();
  await search.fill('not-a-project');await dialog.getByText('没有匹配的项目').waitFor();
  await search.fill('two');assert.equal(await dialog.locator('.project-pin-btn:visible').count(),1);
  await action('置顶项目：Project Two').click();
  const pending=action('取消项目置顶：Project Two');
  await pending.and(dialog.locator('[aria-disabled=true]')).waitFor();
  assert.equal(await pending.getAttribute('aria-pressed'),'true');
  assert.equal((await order())[0],'p2');assert.equal(await page.locator('.project[data-project-id$="folder:p2"]').getAttribute('open'),null);assert.deepEqual(threads,[]);
  await page.waitForFunction(()=>document.activeElement?.classList.contains('project-pin-btn'));
  release();await pending.and(dialog.locator('[aria-disabled=false]')).waitFor();
  assert.equal(await search.inputValue(),'two');await search.fill('');
  await save('置顶项目：Project One','取消项目置顶：Project One');
  assert.deepEqual((await order()).slice(0,2),['p1','p2']);assert.equal(await page.locator('.project[data-project-id$="folder:p1"]').count(),1);
  assert.equal(await dialog.locator('#projectPinsCount').innerText(),'已置顶 2');
  await page.locator('#projectPinsClose').click();await page.locator('#settingsClose').click();await checkTree();
  await page.reload();await page.locator('.project[data-project-id$="folder:p2"]').waitFor();
  await openPins();await action('取消项目置顶：Project One').waitFor();assert.deepEqual((await order()).slice(0,2),['p1','p2']);
  await save('取消项目置顶：Project One','置顶项目：Project One');assert.equal((await order())[0],'p2');
  fail=true;await action('置顶项目：Project One').click();
  await dialog.getByText('项目置顶状态尚未保存，请刷新核对后重试',{exact:true}).waitFor();assert.equal((await order())[0],'p2');
  assert.deepEqual(threads,[]);assert.equal(mutations.length,4);
  await page.keyboard.press('Escape');await dialog.waitFor({state:'hidden'});
  assert.equal(await page.locator('#settingsDialog').isVisible(),true);
  await page.locator('#settingsClose').click();
  fail=false;
  const one=page.locator('.project[data-project-id$="folder:p1"]');
  await one.locator('.project-options').click();await page.getByRole('menuitem',{name:'置顶项目'}).click();
  await page.waitForFunction(()=>!pendingProjectPin.size);
  assert.deepEqual((await order()).slice(0,2),['p1','p2']);
  assert.equal(await one.getAttribute('open'),null);
  await one.locator('.project-options').click();
  await page.evaluate(()=>renderSidebar());
  assert.equal(await one.locator('.project-options').getAttribute('aria-expanded'),'true','a background redraw preserves the menu');
  await page.getByRole('menuitem',{name:'取消项目置顶'}).click();
  await page.waitForFunction(()=>!pendingProjectPin.size);assert.equal((await order())[0],'p2');
  await page.getByRole('button',{name:'项目列表设置'}).click();
  await page.getByRole('menuitem',{name:'管理置顶项目'}).click();
  await dialog.waitFor();assert.equal(await dialog.locator('#projectPinsCount').innerText(),'已置顶 1');
  await page.locator('#projectPinsClose').click();
  // A long project name must not inherit the narrower list menu's position.
  const dots=page.locator('.project[data-project-id$="folder:p3"] .project-options');
  await dots.click();
  const menu=page.locator('#projectMenu');
  await menu.evaluate(el=>Promise.all(el.getAnimations().map(a=>a.finished)));
  const panel=await menu.boundingBox(),anchor=await dots.boundingBox();
  assert(panel.x>=8&&panel.x+panel.width<=width-8);
  assert(Math.abs(panel.x+panel.width-anchor.x-anchor.width)<1,'popup stays aligned to its button');
  assert.equal(await menu.locator('strong').innerText(),'Chats-with-an-extra-long-project-name-for-narrow-screens');
  await page.evaluate(()=>renderSidebar());
  await page.keyboard.press('Escape');
  assert(await dots.evaluate(el=>el===document.activeElement),'focus returns to the redrawn menu button');
  await dots.click();
  await page.evaluate(()=>{projects=projects.filter(p=>p.id!=='p3');renderSidebar()});
  assert.equal(await menu.isVisible(),false,'a removed project must not retain a live menu');
  await page.screenshot({path:'artifacts/project-pin-ui/pins-'+width+'.png',animations:'disabled'});assert.deepEqual(errors,[]);await context.close();
 }
 console.log('PASS settings and menu project pin, filter, pending, compact row, newest-first, unique tree, no summary toggle, reload, failure rollback and independence from thread pins at1280/390; synthetic HTTP');
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1});
