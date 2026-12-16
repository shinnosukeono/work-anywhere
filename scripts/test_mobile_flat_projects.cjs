// Legacy classification survives on disk while the UI presents flat Projects.
// Actual isolated API/storage; no native bridge, model calls or real queues.
const {spawn}=require('node:child_process'),readline=require('node:readline'),fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const child=spawn('python',['-u','scripts/section_browser_fixture.py'],{stdio:['pipe','pipe','pipe']});
 let stderr='',browser;child.stderr.on('data',chunk=>stderr+=chunk);const rows=[],waiting=[];
 readline.createInterface({input:child.stdout}).on('line',line=>{try{const value=JSON.parse(line);if(waiting.length)waiting.shift()(value);else rows.push(value)}catch{}});
 const next=()=>rows.length?Promise.resolve(rows.shift()):new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error(stderr.slice(-2500))),15000);waiting.push(value=>{clearTimeout(timer);resolve(value)})});
 const command=async op=>{const result=next();child.stdin.write(JSON.stringify({op})+'\n');return result};
 try{
  const {origin}=await next();browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
  for(const width of [1280,390]){
   const options={viewport:{width,height:900},extraHTTPHeaders:{'X-WorkAnywhere-User':'alice'},...(width===390?{hasTouch:true,isMobile:true}:{})};
   const context=await browser.newContext(options),page=await context.newPage(),errors=[],tasks=[];
   page.setDefaultTimeout(10000);page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(r.method()==='POST'&&/\/(turns|quick-chat|goal)(?:\?|$)/.test(r.url()))tasks.push(r.url())});
   await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','codex')});
   const sidebar=async()=>{const response=await context.request.get(origin+'/api/sidebar');assert.equal(response.status(),200);return response.json()};
   const update=async operation=>{const state=await sidebar();const response=await context.request.post(origin+'/api/sidebar',{headers:{Origin:origin},data:{expected_user:'alice',revision:state.revision,operation}});assert.equal(response.status(),200,await response.text());return response.json()};
   const project=id=>page.locator('details.project[data-project-id="folder:'+id+'"]');
   try{
    await page.goto(origin);await project('p1').waitFor();await page.waitForFunction(()=>accountPreferencesUser==='alice'&&sidebarState);
    // Reading mode is page-owned: toggling it never writes preferences and
    // reloading restores the checked default through the actual Settings UI.
    const readingPreferenceWrites=[];
    const capture=r=>{if(r.method()==='POST'&&r.url().includes('/api/preferences'))readingPreferenceWrites.push(r.postData())};
    page.on('request',capture);
    await page.getByRole('button',{name:'设置',exact:true}).click();
    const reading=page.getByLabel('同步阅读状态',{exact:true});assert.equal(await reading.isChecked(),true);
    await reading.uncheck();assert.equal(await reading.isChecked(),false);
    await page.locator('#readingSyncStatus').filter({hasText:'仅本页面本地阅读'}).waitFor();
    await page.locator('#settingsClose').click();await page.reload();await project('p1').waitFor();
    await page.getByRole('button',{name:'设置',exact:true}).click();assert.equal(await reading.isChecked(),true);
    await page.locator('#settingsClose').click();page.off('request',capture);
    assert.deepEqual(readingPreferenceWrites,[],'Page reading toggle must not persist a preference');
    // Only synthetic pins from the preceding viewport run are reset.
    while(await page.locator('.project-pin-btn[aria-pressed="true"]').count()){
     const button=page.locator('.project-pin-btn[aria-pressed="true"]').first();
     if(width===1280)await button.locator('..').hover();await button.click();await page.waitForFunction(()=>pendingProjectPin.size===0);
    }
    const keys=await page.evaluate(()=>folderProjects(visibleProjects()).map(p=>sectionProjectKey(p)));
    const made=await update({action:'create',name:'Legacy hidden '+width}),section=made.sections.at(-1);
    for(const key of keys)await update({action:'move',project:key,section:section.id});
    await update({action:'collapse',section:section.id,collapsed:true});
    const firstKey=await page.evaluate(()=>sectionProjectKey(folderProjects(visibleProjects()).find(p=>p.id==='folder:p1')));
    await update({action:'project_open',project:firstKey,open:true});
    const legacy=await sidebar();await page.reload();await project('p1').waitFor();
    assert.equal(await page.locator('.sidebar-section,#sidebarSectionDialog,.project-section-btn,.project-section-label').count(),0);
    assert.equal(await page.getByRole('button',{name:'创建分区',exact:true}).count(),0);
    assert.equal(await page.locator('details.project').count(),2,'A collapsed legacy Section must not hide projects');
    assert.notEqual(await project('p1').getAttribute('open'),null,'Saved project expansion survives flattening');
    assert.deepEqual((await sidebar()).sections,legacy.sections);assert.deepEqual((await sidebar()).projects,legacy.projects);
    for(const theme of ['gemini-light','gemini-dark','classic','orange']){
     await page.evaluate(theme=>applyTheme(theme,false),theme);
     for(const row of await page.locator('details.project > summary').all()){
      await row.waitFor({state:'visible'});const before=await row.locator('.project-name').evaluate(el=>el.getBoundingClientRect().toJSON());if(width===1280)await row.hover();
      const {after,bounds}=await row.evaluate(el=>({after:el.querySelector('.project-name').getBoundingClientRect().toJSON(),bounds:el.getBoundingClientRect().toJSON()}));
      if(!before||!after||!bounds){console.error('HOVER GEOMETRY',width,theme,{before,after,bounds},await row.evaluate(el=>({html:el.outerHTML,parent:el.parentElement.outerHTML.slice(0,1800),rect:el.getBoundingClientRect().toJSON(),display:getComputedStyle(el).display,visibility:getComputedStyle(el).visibility})));await page.screenshot({path:'artifacts/b001-resume-after-svg/project-hover-null.png'})}
      assert(Math.abs(before.x-after.x)<1&&Math.abs(before.width-after.width)<1,'Hover must not shift project text: '+JSON.stringify({width,theme,before,after}));
      assert(bounds.height<=(width===1280?42:60)&&bounds.height>=(width===1280?36:44),'Compact single row / touch height');
      assert.equal(await row.locator('.project-time').count(),0);
     }
     const first=await project('p1').locator('.project-pin-btn').boundingBox();
     const second=await project('p2').locator('.project-pin-btn').boundingBox();
     assert(Math.abs(first.x+first.width/2-second.x-second.width/2)<1,'Project pins share the right column');
     await project('p1').locator('.thread-item').hover();
     const chat=await project('p1').locator('.thread-pin-btn').boundingBox();
     assert(Math.abs(first.x+first.width/2-chat.x-chat.width/2)<2,'Project and chat pins share their center line');
    }
    if(width===1280)await project('p1').locator('.thread-item').hover();
    const chatPin=project('p1').locator('.thread-pin-btn');
    if(await chatPin.getAttribute('aria-pressed')!=='true'){await chatPin.click();await page.waitForFunction(()=>pendingPin.size===0)}
    const oldOpen=await project('p2').getAttribute('open');if(width===1280)await project('p2').locator('summary').hover();
    await project('p2').locator('.project-pin-btn').click();await page.waitForFunction(()=>document.querySelector('details.project')?.dataset.projectId==='folder:p2');
    assert.equal(await project('p2').getAttribute('open'),oldOpen,'Pin does not toggle expansion');
    const device=await browser.newContext(options),other=await device.newPage();await other.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','codex')});
    try{await other.goto(origin);await other.waitForFunction(()=>document.querySelector('details.project')?.dataset.projectId==='folder:p2')}finally{await device.close()}
    if(width===1280)await project('p1').locator('summary').hover();await project('p1').locator('.project-pin-btn').click();
    await page.waitForFunction(()=>document.querySelector('details.project')?.dataset.projectId==='folder:p1');
    await command('long_names');await page.getByRole('button',{name:'刷新会话',exact:true}).click();await project('p1').locator('.project-name').filter({hasText:'中文'}).waitFor();
    // A catalog response may replace rows between two awaited boundingBox calls.
    // Read both rectangles from the same live DOM snapshot, retaining all visibility checks.
    const geometry=await page.evaluate(()=>Array.from(document.querySelectorAll('details.project > summary')).map(row=>({
     box:row.getBoundingClientRect().toJSON(),pin:row.querySelector('.project-pin-btn')?.getBoundingClientRect().toJSON(),
     visible:getComputedStyle(row).visibility!=='hidden'&&getComputedStyle(row).display!=='none'
    })));
    assert.equal(geometry.length,2);if(geometry.some(g=>!g.visible||g.box.width<=0||!g.pin||g.pin.width<=0)){console.error('LIVE GEOMETRY',JSON.stringify(geometry));await page.screenshot({path:'artifacts/b001-resume-after-svg/reading-layout-failure.png'})}
    for(const {box,pin,visible} of geometry){
     assert(visible&&box.width>0&&box.height>0&&pin&&pin.width>0&&pin.height>0,'Project summary and pin remain visible after catalog refresh');
     assert(pin.x>=box.x&&pin.x+pin.width<=box.x+box.width+1);
    }
    await page.mouse.move(width-1,899);
    await project('p1').locator('.thread-title').filter({hasText:'中文长会话标题需要能够辨认其具体内容'}).waitFor({state:'attached'});
    if(await project('p1').getAttribute('open')===null)await project('p1').locator('summary').click();
    await project('p1').locator('.thread-title').first().waitFor({state:'visible'});
    await project('p1').locator('.task-label').filter({hasText:'99'}).waitFor({state:'visible'});
    await project('p1').locator('.thread-item').first().scrollIntoViewIfNeeded();
    const titleGeometry=await project('p1').locator('.thread-title').first().evaluate(el=>({title:el.getBoundingClientRect().toJSON(),row:el.closest('.thread').getBoundingClientRect().toJSON(),context:el.parentElement.querySelector('.thread-project')?.getBoundingClientRect().toJSON(),meta:el.parentElement.querySelector('.thread-meta')?.getBoundingClientRect().toJSON()}));
    console.log('TITLE GEOMETRY',width,JSON.stringify(titleGeometry));
    assert(titleGeometry.title.width>=120,'Long chat title remains readable beside old date and queue state: '+JSON.stringify(titleGeometry));
    if(titleGeometry.context&&titleGeometry.meta)assert(titleGeometry.context.right<=titleGeometry.meta.left,'Context date must not overlap status/pin');
    fs.mkdirSync('artifacts/flat-projects',{recursive:true});await page.screenshot({path:'artifacts/flat-projects/flat-'+width+'.png'});
    assert.equal(await project('p1').locator('.thread-pin-btn').getAttribute('aria-pressed'),'true','Project pins do not change chat pins');
    if(width===1280)await project('p1').locator('summary').hover();await project('p1').locator('.project-pin-btn').click();
    await page.waitForFunction(()=>document.querySelector('details.project')?.dataset.projectId==='folder:p2');
    assert.equal(await project('p1').locator('.thread-pin-btn').getAttribute('aria-pressed'),'true');
    const final=await sidebar();assert.deepEqual(final.sections,legacy.sections);assert.deepEqual(final.projects,legacy.projects);assert.deepEqual(tasks,[]);assert.deepEqual(errors,[]);
    console.log('PASS flat Projects',width,'legacy data/open-state preserved, no Section UI, pin columns/hover/themes, newest-first/two-context, long names and zero tasks');
   }finally{await context.close()}
  }
 }finally{if(browser)await browser.close();child.stdin.write('{"op":"stop"}\n');child.stdin.end();await new Promise(resolve=>child.once('exit',resolve))}
})().catch(error=>{console.error(error);process.exitCode=1});
