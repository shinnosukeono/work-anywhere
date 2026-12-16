// Two real loopback bridge endpoints + API + disk. No native model or user task.
const {spawn}=require('node:child_process'),readline=require('node:readline'),fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const child=spawn('python',['-u','scripts/section_browser_fixture.py','--matrix'],{stdio:['pipe','pipe','pipe']});let stderr='',browser,debugPage;
 child.stderr.on('data',x=>stderr+=x);const buffered=[],waiting=[];
 readline.createInterface({input:child.stdout}).on('line',s=>{try{const v=JSON.parse(s);if(waiting.length)waiting.shift()(v);else buffered.push(v)}catch{}});
 const next=()=>buffered.length?Promise.resolve(buffered.shift()):new Promise((resolve,reject)=>{const t=setTimeout(()=>reject(Error(stderr.slice(-2500))),20000);waiting.push(v=>{clearTimeout(t);resolve(v)})});
 const command=async op=>{const answer=next();child.stdin.write(JSON.stringify({op})+'\n');return answer};
 try{
  const {origin}=await next();browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH});fs.mkdirSync('artifacts/sidebar-source-matrix',{recursive:true});
  for(const width of [1280,390]){
   const context=await browser.newContext({viewport:{width,height:900},extraHTTPHeaders:{'X-WorkAnywhere-User':'alice'},...(width===390?{hasTouch:true,isMobile:true}:{})});
   await context.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-providers',JSON.stringify(['codex','claude','gemini']));localStorage.setItem('workanywhere-machines',JSON.stringify([{id:'alpha',label:'Device Alpha'},{id:'beta',label:'Device Beta'}]));localStorage.setItem('workanywhere-selected-machines',JSON.stringify(['alpha','beta']))});
   const page=await context.newPage(),errors=[];debugPage=page;page.setDefaultTimeout(12000);page.on('pageerror',e=>errors.push(e.message));await page.goto(origin);
   const group=id=>page.locator('details.project[data-project-id="'+id+':folder:/same/project"]');
   await group('alpha').waitFor();await group('beta').waitFor();await page.getByRole('button',{name:'全部会话 · 24',exact:true}).waitFor();
   // Identical names and paths must remain distinguishable in the pin manager.
   await page.locator('#settingsButton').click();await page.locator('#projectPinsSettings').click();
   const pinRows=page.locator('#projectPinsList .project-pin-row:visible');
   assert.equal(await pinRows.count(),2);
   await page.locator('#projectPinsSearch').fill('Device Beta');
   assert.equal(await pinRows.count(),1);assert.match(await pinRows.innerText(),/Device Beta/);
   await page.locator('#projectPinsSearch').fill('/same/project');assert.equal(await pinRows.count(),2);
   await page.locator('#projectPinsClose').click();await page.locator('#settingsClose').click();
   await page.getByRole('button',{name:'项目列表设置'}).click();await page.getByRole('menuitem',{name:'创建分区'}).click();await page.locator('#sidebarSectionName').fill('Matrix '+width);await page.locator('#sidebarSectionSave').click();await page.locator('#sidebarSectionDialog').waitFor({state:'hidden'});
   const sectionId=(await command('state')).state.sections.find(s=>s.name==='Matrix '+width).id;
   async function move(machine){
    const source=machine==='alpha'?'Device Alpha':'Device Beta';
    assert.equal(await group(machine).locator('.project-device').innerText(),source);
    await group(machine).locator('.project-options').click();
    assert((await page.locator('.project-menu-info').innerText()).includes(source));
    await page.getByRole('menuitem',{name:'移动到分区'}).click();
    await page.locator('#sidebarSectionTarget').selectOption(sectionId);await page.locator('#sidebarSectionSave').click();await page.locator('#sidebarSectionDialog').waitFor({state:'hidden'})}
   await move('alpha');let state=(await command('state')).state;assert.equal(Object.keys(state.projects).length,1);assert.equal(JSON.parse(Object.keys(state.projects)[0])[0],'alpha');
   const section=page.locator('.sidebar-section[data-section-id="'+sectionId+'"]');assert.equal(await section.locator('details.project').count(),1);assert.equal(await group('beta').count(),1);
   await move('beta');state=(await command('state')).state;assert.deepEqual(Object.keys(state.projects).map(k=>JSON.parse(k)[0]).sort(),['alpha','beta']);assert.equal(await section.locator('details.project').count(),2);
   // Equal title/path and native UUID across machines do not merge or alter source routing.
   for(const machine of ['alpha','beta']){
    if(await group(machine).getAttribute('open')===null){await group(machine).locator('summary .project-name').click();await page.waitForFunction(()=>document.getElementById('projects').getAttribute('aria-busy')!=='true')}
    const more=group(machine).getByRole('button',{name:/显示其余/});if(await more.count())await more.click();
    assert.equal(await group(machine).locator('.thread').count(),12);
    await group(machine).locator('.thread[data-thread-id="11111111-1111-4111-8111-000000000001"]').click();
    await page.getByText('Verified source '+machine,{exact:true}).waitFor();
    assert((await page.locator('#threadProject').innerText()).includes(machine==='alpha'?'Device Al':'Device Be'));
    if(width===390)await page.locator('#back').click();
   }
   const requests=(await command('state')).requests.filter(r=>r.path.startsWith('/threads/11111111-1111-4111-8111-000000000001?'));
   assert(requests.some(r=>r.machine==='alpha'));assert(requests.some(r=>r.machine==='beta'));
   // Search and provider filtering affect only visibility, never persisted classification.
   await page.locator('#sessionSearchToggle').click();await page.locator('#sessionSearch').fill('Same title unknown');await page.waitForFunction(()=>document.querySelectorAll('#searchResults .thread').length===6);
   await page.locator('#sessionSearch').press('Escape');await section.waitFor();assert.equal((await command('state')).state.projects[JSON.stringify(['beta','folder:/same/project'])],sectionId);
   await page.locator('#providerSwitch [data-provider="claude"]').click();await page.locator('#providerSwitch [data-provider="gemini"]').click();await page.getByRole('button',{name:'全部会话 · 8',exact:true}).waitFor();assert.equal(Object.keys((await command('state')).state.projects).length,2);
   await page.locator('#providerSwitch [data-provider="claude"]').click();await page.locator('#providerSwitch [data-provider="gemini"]').click();await page.getByRole('button',{name:'全部会话 · 24',exact:true}).waitFor();
   await command('offline');await page.locator('#refresh').click();await page.waitForFunction(()=>document.querySelector('#machineSwitch [data-machine="beta"]')?.textContent.includes('未连接')||document.querySelector('#machineSwitch [data-machine="beta"]')?.dataset.state==='offline');
   assert.equal(Object.keys((await command('state')).state.projects).length,2);
   await command('online');await page.locator('#refresh').click();await page.getByRole('button',{name:'全部会话 · 24',exact:true}).waitFor();
   // Revoked catalog drops private project rows, but retained metadata grants no access.
   await command('revoke');await page.locator('#refresh').click();await page.waitForFunction(()=>!document.querySelector('details.project[data-project-id="beta:folder:/same/project"]'));
   assert.equal(Object.keys((await command('state')).state.projects).length,2);const forbidden=await context.request.get(origin+'/api/codex/threads/11111111-1111-4111-8111-000000000001?machine=beta');assert.equal(forbidden.status(),403);await command('grant');await page.locator('#refresh').click();await group('beta').waitFor();assert.equal(await section.locator('details.project').count(),2);
   await command('reorder');await page.reload();await page.getByRole('button',{name:'全部会话 · 24',exact:true}).waitFor();await group('alpha').waitFor();await group('beta').waitFor();assert.equal(await section.locator('details.project').count(),2);assert.deepEqual(Object.keys((await command('state')).state.projects).map(k=>JSON.parse(k)[0]).sort(),['alpha','beta']);await command('reorder');
   await page.screenshot({path:'artifacts/sidebar-source-matrix/matrix-'+width+'.png'});
   await page.getByRole('button',{name:'分区设置：Matrix '+width,exact:true}).click();await page.getByRole('menuitem',{name:'删除分区'}).click();await page.locator('#sidebarSectionSave').click();await page.locator('#sidebarSectionDialog').waitFor({state:'hidden'});assert.equal(Object.keys((await command('state')).state.projects).length,0);
   assert.deepEqual(errors,[]);await context.close();
  }
  console.log('PASS two-source real HTTP: same title/path/UUID retained separately, three providers × four origins, Section keys/routing, search/filter, offline recovery and revoked catalog metadata retention at1280/390');
 }finally{if(debugPage&&!debugPage.isClosed()){fs.writeFileSync('artifacts/sidebar-source-matrix/last-dom.html',await debugPage.content());console.log(JSON.stringify(await debugPage.locator('details.project').evaluateAll(es=>es.map(e=>({id:e.dataset.projectId,text:e.textContent.slice(0,100)})))))}if(browser)await browser.close();child.stdin.write('{"op":"stop"}\n');child.stdin.end();await new Promise(resolve=>{child.once('exit',resolve);setTimeout(()=>{child.kill();resolve()},5000).unref()})}
})().catch(e=>{console.error(e);process.exitCode=1});
