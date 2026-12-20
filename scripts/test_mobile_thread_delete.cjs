// Run real sidebar, confirmation and split-pane code with only synthetic sessions.
const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const html=fs.readFileSync('apps/mobile/index.html','utf8');
const md=fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8');
const tid=n=>'12345678-1234-4234-8234-'+String(n).padStart(12,'0');
const row=n=>'#projects .thread-item[data-thread-id="'+tid(n)+'"]';
const project='work-anywhere',machines=[{id:'217',label:'Lab 217'},{id:'218',label:'Lab 218'}];
async function test(browser,mobile,lang){
  const context=await browser.newContext({viewport:mobile?{width:390,height:844}:{width:1440,height:900},hasTouch:mobile,isMobile:mobile});
  const page=await context.newPage(),errors=[],posts=[],provider=mobile?'gemini':'codex';
  page.on('pageerror',e=>{errors.push(e.message);console.error(e.message,e.stack)});
  page.setDefaultTimeout(14000);
  await page.addInitScript(({lang,provider})=>{
    window.EventSource=class extends EventTarget{close(){}};
    localStorage.setItem('workanywhere-provider',provider);
    localStorage.setItem('wa-ui-language',lang);
  },{lang,provider});
  const threads=[1,2,3,4,5].map(n=>({id:tid(n),provider,title:['','Current work','Comparison','Daily run','Old device','Research notes'][n],
    can_delete:n!==4,status:{type:n===3?'active':'idle'},runtime_phase:n===3?'running':'idle',updated_at:Math.floor(Date.now()/1000)-n,model:'default'}));
  let pinned=mobile?[]:[tid(5)],failNext=false,hold;
  await page.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url()),path=url.pathname;
    const reply=(json,status=200)=>route.fulfill({status,json});
    if(path==='/')return route.fulfill({contentType:'text/html',body:html});
    if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:md});
    if(path==='/api/health')return reply({ok:true,user:'alice'});
    if(path==='/api/preferences')return reply({user:'alice',revision:1,settings:{theme:'gemini-light',sendMode:'fast',runningSend:'queued',fastDelivery:'queue'}});
    if(path==='/api/machines')return reply({machines});
    if(path==='/api/codex/models')return reply({models:[{id:'default',provider,name:'Default'}]});
    if(path==='/api/codex/projects')return reply({provider:'multi',machine:'217',machines,device:'Lab 217',
      providers:[{id:provider,ready:true,name:provider}],pinned_threads:pinned,
      projects:[{id:'p1',name:project,root:'/w/'+project,provider,threads}]});
    if(path==='/api/codex/pin'){
      const {thread,pinned:pin}=req.postDataJSON();
      pinned=pin?[thread]:pinned.filter(id=>id!==thread);
      return reply({pinned_threads:pinned});
    }
    if(path.endsWith('/delete')){
      const id=path.split('/').at(-2);
      posts.push([url.searchParams.get('machine'),req.method(),id,req.postDataJSON()]);
      if(failNext){failNext=false;return reply({error:'test failure'},503)}
      if(hold)await hold;
      const index=threads.findIndex(t=>t.id===id);
      if(index<0)return reply({error:'Missing'},404);
      threads.splice(index,1);
      return reply({deleted:true,thread_id:id});
    }
    if(path.startsWith('/api/codex/threads/'))return reply({messages:[{id:'msg1',role:'user',text:'Example input'}],queued_instructions:[]});
    return reply({});
  });
  const shot=async name=>{
    if(process.env.DELETE_SHOT_DIR)await page.screenshot({path:process.env.DELETE_SHOT_DIR+'/'+name+'.png',animations:'disabled'});
  };
  const open=async()=>{
    await page.waitForSelector('details.project');
    const group=page.locator('details.project').first();
    if(!await group.evaluate(el=>el.open))await group.locator('summary .project-name').click();
    await page.locator(row(1)).waitFor();
    await page.waitForFunction(()=>accountPreferencesUser==='alice');
  };
  async function menu(n){
    await page.locator(row(n)+' .thread').click({button:'right'});
    await page.click('#threadMenuDelete');
    await page.waitForSelector('#deleteConfirmDialog[open]');
    assert.equal(await page.evaluate(()=>document.activeElement.id),'deleteCancel');
  }
  await page.goto('https://work.test/');
  await open();
  assert.equal(await page.locator(row(4)+' .thread-delete-btn').count(),0);
  if(mobile){
    const cdp=await context.newCDPSession(page),item=page.locator(row(2));
    await item.scrollIntoViewIfNeeded();await page.waitForTimeout(250);
    const box=await item.boundingBox(),x=box.x+box.width-15,y=box.y+box.height/2;
    for(let i=0;i<=11;i++)await cdp.send('Input.dispatchTouchEvent',{type:i?'touchMove':'touchStart',touchPoints:[{x:x-i*16,y}]});
    await cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
    await page.waitForTimeout(600);
    assert.equal(await item.locator('.thread-swipe-delete').innerText(),'削除');
    assert(await item.evaluate(el=>{
      const title=el.querySelector('.thread-title').getBoundingClientRect();
      return title.width>60&&title.left>=el.getBoundingClientRect().left&&title.right<=el.querySelector('.thread-swipe').getBoundingClientRect().left+1;
    }));
    await shot('swipe');
    await item.locator('.thread-swipe-delete').tap();
    await page.waitForSelector('#deleteConfirmDialog[open]');
    assert.match(await page.innerText('#deleteConfirmDescription'),/Comparison/);
    assert.match(await page.innerText('#deleteConfirmDescription'),/履歴/);
    assert.equal(posts.length,0);
    await shot('mobile');
    await page.tap('#deleteConfirm');
    await item.waitFor({state:'detached'});
    assert.deepEqual(posts,[['217','POST',tid(2),{}]]);
  }else{
    await page.click(row(1)+' .thread');
    await page.waitForSelector('#messages [data-message-id]');
    await page.fill('#reply','Preserve this draft');
    await menu(1);
    assert(await page.isDisabled('#deleteConfirm'));
    await page.keyboard.press('Escape');
    await menu(3);
    assert(await page.isDisabled('#deleteConfirm'));
    await page.click('#deleteCancel');
    await page.hover(row(5));
    await shot('hover');
    await page.click(row(5)+' .thread-delete-btn');
    assert.match(await page.innerText('#deleteContext'),/Lab 217.*work-anywhere/);
    assert.match(await page.innerText('#deleteConfirmDescription'),/Research notes/);
    await page.click('#deleteCancel');
    assert.equal(posts.length,0);
    await menu(5);
    await shot('desktop');
    failNext=true;await page.click('#deleteConfirm');
    await page.getByText('test failure',{exact:true}).waitFor();
    assert(await page.isVisible(row(5)));
    await page.click('#deleteConfirm');
    await page.locator(row(5)).waitFor({state:'detached'});
    await page.waitForFunction(()=>!pendingPin.size);
    assert.deepEqual(pinned,[]);
    assert.equal(await page.inputValue('#reply'),'Preserve this draft');
    await page.locator(row(2)+' .thread').click({modifiers:['Alt']});
    const right=page.frameLocator('#splitWindow');
    await right.locator('#messages [data-message-id]').waitFor();
    await right.locator('#reply').fill('Unsent');
    await menu(2);assert(await page.isDisabled('#deleteConfirm'));await page.click('#deleteCancel');
    await right.locator('#reply').fill('');
    await menu(2);
    let release;hold=new Promise(resolve=>{release=resolve});
    await page.click('#deleteConfirm');
    await page.waitForFunction(()=>document.getElementById('deleteConfirm').disabled);
    await page.evaluate(()=>document.getElementById('deleteConfirm').click());
    release();hold=null;
    await page.locator(row(2)).waitFor({state:'detached'});
    await page.locator('#splitWindow').waitFor({state:'detached'});
    assert.equal(await page.inputValue('#reply'),'Preserve this draft');
    assert.equal(await page.textContent('#threadTitle'),'Current work');
    await page.fill('#reply','');
    await menu(1);
    await page.click('#deleteConfirm');
    await page.locator(row(1)).waitFor({state:'detached'});
    await page.waitForSelector('#empty');
    assert.equal(await page.locator('#messages [data-message-id]').count(),0);
    assert.deepEqual(posts,[5,5,2,1].map(n=>['217','POST',tid(n),{}]));
    assert.equal(await page.evaluate(()=>localStorage.getItem(machineKey('workanywhere-swr-thread'))),null);
    assert.equal(await page.evaluate(()=>paneSession.getItem(machineKey('working996-thread'))),null);
  }
  await page.reload();
  const group=page.locator('details.project').first();
  await group.waitFor();
  if(!await group.evaluate(el=>el.open))await group.locator('summary .project-name').click();
  await page.locator(row(3)).first().waitFor();
  assert.equal(await page.locator(row(2)).count(),0);
  assert.deepEqual(errors,[]);
  await context.close();
}
(async()=>{
  const browser=await chromium.launch(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{});
  try{await test(browser,false,'en');await test(browser,true,'ja');console.log('PASS: delete one session, protected drafts, busy, retry, split, mobile swipe, reload')}
  finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
