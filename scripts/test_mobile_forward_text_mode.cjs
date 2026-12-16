// Real isolated inbox/API/SQLite; delivery hook is mocked, never contacts an agent/model.
const {startForwarding}=require('./forward_selection_helper.cjs');
const {spawn}=require('node:child_process'),readline=require('node:readline'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const child=spawn('python',['-u','scripts/test_forward_http.py','--browser-fixture','--packages'],{stdio:['pipe','pipe','pipe']});
 let stderr='',browser;child.stderr.on('data',chunk=>stderr+=chunk);const rows=[],waiting=[];
 readline.createInterface({input:child.stdout}).on('line',line=>{try{const data=JSON.parse(line);if(waiting.length)waiting.shift()(data);else rows.push(data)}catch{}});
 const next=()=>rows.length?Promise.resolve(rows.shift()):new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error(stderr.slice(-3000))),15000);waiting.push(data=>{clearTimeout(timer);resolve(data)})});
 const command=async op=>{const result=next();child.stdin.write(JSON.stringify({op})+'\n');return result};
 try{
  const fixture=await next(),origin='http://127.0.0.1:'+fixture.port;
  browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
  for(const width of [1280,390]){
   await command('reset');const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage(),errors=[],sends=[],prepares=[];
   page.setDefaultTimeout(10000);page.on('pageerror',error=>errors.push(error.message));
   page.on('request',request=>{const path=new URL(request.url()).pathname;if(path==='/api/inbox/send')sends.push(request.postDataJSON());if(path==='/api/inbox/prepare')prepares.push(request.url())});
   await context.addCookies([{name:'lab-session',value:fixture.session,domain:'127.0.0.1',path:'/'}]);
   await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','codex')});
   try{
    await page.goto(origin);await page.waitForFunction(id=>Boolean(findThread(id)),fixture.thread);
    await page.evaluate(id=>{const target=findThread(id);return openThread(target.project,target.thread)},fixture.thread);
    await page.locator('[data-message-id="source-answer"]').waitFor();await page.fill('#reply','Preserve ordinary draft');
    await startForwarding(page);
    await page.locator('[data-message-id="source-image"] .forward-select').check();await page.locator('[data-message-id="source-answer"] .forward-select').check();
    await page.click('#forwardSelectionNext');await page.waitForFunction(()=>!document.getElementById('forwardSend').disabled);
    assert.match(await page.locator('#forwardPrepareStatus').innerText(),/仅转发.*文字.*不携带图片或文件/);
    assert(!await page.locator('#forwardPrepare').isVisible());assert.equal(await page.locator('#forwardPackage .forward-package-asset').count(),0);
    const selected=await page.inputValue('#forwardPreview');assert(selected.includes('[消息 1 · 用户]')&&selected.includes('[消息 2 · 助手]'));assert(selected.includes('报告'));
    await page.click('#forwardCancel');assert.equal((await command('peek')).hooks,0);assert.equal(sends.length,0);
    await page.click('#forwardSelectionNext');await page.waitForFunction(()=>!document.getElementById('forwardSend').disabled);
    await page.fill('#forwardNote','Synthetic text-only '+width);
    await page.route('**/api/inbox/send',async route=>{const response=await route.fetch();assert.equal(response.status(),200);await route.abort('failed')});
    await page.click('#forwardSend');await page.waitForFunction(()=>!document.getElementById('forwardDialog').open);
    assert.equal(sends.length,1,'Lost response is reconciled, never creates a second send');assert.equal(sends[0].text,selected);
    for(const key of ['draft_id','omit_ids','images','files','attachments'])assert.equal(sends[0][key],undefined);
    assert.equal(prepares.length,0,'Text-only forwarding never exports or copies source attachments');
    const state=await command('peek');assert.equal(state.hooks,1);assert.deepEqual(state.hook_packages,[null]);
    const received=state.messages.find(msg=>msg.note==='Synthetic text-only '+width);assert(received);assert.equal(received.text,selected);assert.equal(received.forward_package,undefined);
    assert.equal(await page.inputValue('#reply'),'Preserve ordinary draft');assert.equal(await page.evaluate(()=>window.forwardExecuted),undefined);
    assert.deepEqual(errors,[]);console.log('PASS text-only forwarding',width,'ordered multi-select, explicit no-attachment notice, cancel/draft, real API receipt after lost response, no prepare/assets/models');
   }finally{await context.close()}
  }
 }finally{if(browser)await browser.close();child.stdin.write('{"op":"stop"}\n');child.stdin.end();await new Promise(resolve=>child.once('exit',resolve))}
})().catch(error=>{console.error(error);process.exitCode=1});
