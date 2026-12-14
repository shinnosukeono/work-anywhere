const fs = require('node:fs');
const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROME_PATH, headless: true});
  try {
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    const tid = '00000000-0000-4000-8000-000000000001', made = '00000000-0000-4000-8000-000000000002', posts = [], errors = [];
    let fastSupported = true, created = false;
    const defaultSpeedByMachine = {'217': 'standard', '218': 'fast'};
    page.setDefaultTimeout(5000);
    page.on('pageerror', e => errors.push(e.message));
    await page.addInitScript(() => {
      window.EventSource = class extends EventTarget { close() {} };
      localStorage.setItem('workanywhere-provider', 'codex');
      localStorage.setItem('workanywhere-send-mode', 'fast');
    });
    await page.route('**/*', route => {
      const request = route.request(), url = new URL(request.url()), path = url.pathname;
      const machine = url.searchParams.get('machine') || '217';
      if (path === '/') return route.fulfill({contentType: 'text/html', body: fs.readFileSync('apps/mobile/index.html','utf8')});
      if (path === '/assets/markdown-it.min.js') return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
      if (path.endsWith('/models')) {
        const defSpeed = defaultSpeedByMachine[machine] || 'standard';
        return route.fulfill({json:{models:[
          {id:'default',name:'Codex 默认',provider:'codex',...(fastSupported?{default_speed:defSpeed}:{})},
          {id:'model-a',name:'Model A',provider:'codex',...(fastSupported?{fast_tier:'priority',default_speed:defSpeed}:{})},
          {id:'plain',name:'Plain',provider:'codex'}
        ]}});
      }
      if (path.endsWith('/projects')) return route.fulfill({json:{provider:'multi',machine,machines:[{id:'217',label:'217'},{id:'218',label:'218'}],providers:[{id:'codex',ready:true}],projects:[
        {id:'p',name:'Project',root:'/repo',provider:'codex',threads:[{id:tid,provider:'codex',title:'First',model:'model-a',status:{type:'idle'}},
          ...(created?[{id:made,provider:'codex',title:'test standard',model:'model-a',status:{type:'idle'}}]:[])]}
      ]}});
      if (request.method()==='POST') {
        posts.push({path,body:request.postDataJSON()});
        // 新建会话: a name and no text creates the session empty.
        if (path==='/api/codex/projects/p/threads'&&!('text' in posts.at(-1).body)) {created=true;return route.fulfill({status:201,json:{thread_id:made,title:'test standard',status:'idle'}})}
        return route.fulfill({status:409,json:{error:'测试已记录请求'}});
      }
      if(path.includes('/threads/')) return route.fulfill({json:{messages:[],next_cursor:null}});
      return route.fulfill({json:{}});
    });
    const open = async () => {
      await page.goto('http://workanywhere.test');
      await page.waitForFunction(() => projects.length && modelList?.length);
      await page.evaluate(id => {const found=findThread(id);return openThread(found.project,found.thread)}, tid);
    };
    await open();
    const speedBtn = page.locator('#threadSpeedButton');
    // Model menu no longer contains a Codex speed dropdown.
    await page.click('#modelButton');
    assert.equal(await page.locator('#modelMenu .codex-speed, #threadSpeed').count(), 0);
    await page.keyboard.press('Escape');

    // Machine 217 local default is standard: lightning starts off and omits speed.
    assert.equal(await speedBtn.getAttribute('aria-pressed'), 'false');
    assert.equal(await speedBtn.getAttribute('data-speed'), 'standard');
    await page.fill('#reply', 'default standard');
    await page.click('#send');
    await page.waitForFunction(() => !directBusy);
    assert.equal(posts.at(-1).body.speed, undefined);

    // One-click lightning toggles Fast on directly without opening the model menu.
    await speedBtn.click();
    assert.equal(await page.locator('#modelMenu').isVisible(), false);
    assert.equal(await speedBtn.getAttribute('aria-pressed'), 'true');
    assert.equal(await speedBtn.getAttribute('data-speed'), 'fast');
    await page.fill('#reply', 'test fast');
    await page.click('#send');
    await page.waitForFunction(() => !directBusy);
    assert.equal(posts.at(-1).body.speed, 'fast');

    // Choice survives reload.
    await open();
    assert.equal(await speedBtn.getAttribute('aria-pressed'), 'true');
    assert.equal(await speedBtn.getAttribute('data-speed'), 'fast');

    for (const width of [320,390,1280]) for (const theme of ['gemini-light','gemini-dark','classic','orange']) {
      await page.setViewportSize({width,height:844});
      await page.evaluate(theme=>document.documentElement.dataset.theme=theme,theme);
      await page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
      const geometry=await page.evaluate(()=>{
        const b=document.querySelector('#threadSpeedButton').getBoundingClientRect(),m=document.querySelector('#modelButton').getBoundingClientRect();
        return {width:b.width,height:b.height,overlap:m.right>b.left+.5,page:document.documentElement.scrollWidth>innerWidth};
      });
      assert(geometry.width>=44&&geometry.height>=44&&!geometry.overlap&&!geometry.page,JSON.stringify({width,theme,geometry}));
    }
    await page.setViewportSize({width:390,height:844});

    // Machine 218 has local Codex Fast enabled: lightning is automatically selected!
    await page.evaluate(()=>switchMachine('218'));
    await page.waitForFunction(()=>modelList?.some(m=>m.id==='model-a'&&m.default_speed==='fast'));
    await page.evaluate(id=>{const f=findThread(id);return openThread(f.project,f.thread)},tid);
    assert.equal(await speedBtn.getAttribute('aria-pressed'), 'true', 'machine with local Fast starts selected');
    await page.fill('#reply', 'local fast default');
    await page.click('#send');
    await page.waitForFunction(() => !directBusy);
    assert.equal(posts.at(-1).body.speed, 'fast');

    // Clicking lightning off on a local-Fast machine sends explicit standard override.
    await speedBtn.click();
    assert.equal(await speedBtn.getAttribute('aria-pressed'), 'false');
    assert.equal(await speedBtn.getAttribute('data-speed'), 'standard');
    await page.fill('#reply', 'override local fast');
    await page.click('#send');
    await page.waitForFunction(() => !directBusy);
    assert.equal(posts.at(-1).body.speed, 'standard');

    // Switching back to 217 restores 217's own choice (Fast).
    await page.evaluate(()=>switchMachine('217'));
    await page.waitForFunction(()=>modelList?.some(m=>m.id==='model-a'&&m.default_speed==='standard'));
    await page.evaluate(id=>{const f=findThread(id);return openThread(f.project,f.thread)},tid);
    assert.equal(await speedBtn.getAttribute('aria-pressed'), 'true', 'returning restores this machine choice');

    // If 217's local Codex turns Fast on later, previous standard/fast override aligns cleanly.
    await speedBtn.click(); // back to standard on 217
    assert.equal(await speedBtn.getAttribute('aria-pressed'), 'false');
    defaultSpeedByMachine['217'] = 'fast';
    await open();
    assert.equal(await speedBtn.getAttribute('aria-pressed'), 'true', 'unoverridden client reflects updated local Fast config');

    // Switching to a model without Fast hides the lightning button.
    await page.click('#modelButton');
    await page.locator('#modelOptions [data-value="plain"]').click();
    assert.equal(await speedBtn.isVisible(), false);

    // New task dialog reflects local Fast and lets user uncheck to force standard on first turn.
    await page.click('#back');
    await page.click('#newButton');
    await page.selectOption('#newModel','model-a');
    assert.equal(await page.locator('#newSpeed').isChecked(), true);
    await page.uncheck('#newSpeed');
    await page.fill('#newTitle','test standard');
    await page.click('#newReview');
    await page.waitForFunction(id=>selectedThread?.id===id,made);
    assert.deepEqual(posts.at(-1),{path:'/api/codex/projects/p/threads',body:{title:'test standard',model:'model-a'}});
    await page.fill('#reply','test standard');
    await page.click('#send');
    await page.waitForFunction(()=>!directBusy);
    assert.equal(posts.at(-1).path,`/api/codex/threads/${made}/turns`);
    assert.equal(posts.at(-1).body.speed,'standard');

    // Quick chat also uses direct lightning toggle without a menu dropdown.
    await page.click('#back');
    await page.click('#quickChatToggle');
    await page.click('#quickModelButton');
    assert.equal(await page.locator('#quickModelMenu .codex-speed, #quickSpeed').count(), 0);
    await page.locator('#quickModelOptions [data-value="model-a"]').click();
    const quickBtn = page.locator('#quickSpeedButton');
    assert.equal(await quickBtn.getAttribute('aria-pressed'), 'false');
    await quickBtn.click();
    assert.equal(await quickBtn.getAttribute('aria-pressed'), 'true');
    await page.fill('#quickReply','test quick');
    await page.click('#quickSend');
    await page.waitForFunction(()=>!quickChatBusy);
    assert.equal(posts.at(-1).path,'/api/codex/quick-chat');
    assert.equal(posts.at(-1).body.speed,'fast');

    // Resetting local 217 back to standard and turning quick lightning off omits speed.
    defaultSpeedByMachine['217'] = 'standard';
    await open();
    await page.click('#back');
    await page.click('#quickChatToggle');
    await page.click('#quickModelButton');
    await page.locator('#quickModelOptions [data-value="model-a"]').click();
    assert.equal(await quickBtn.getAttribute('aria-pressed'), 'false');
    await page.fill('#quickReply','back to local standard');
    await page.click('#quickSend');
    await page.waitForFunction(()=>!quickChatBusy);
    assert.equal(posts.at(-1).body.speed,undefined);

    // Old bridge without fast_tier hides lightning and omits speed.
    fastSupported=false;
    await open();
    assert.equal(await speedBtn.isVisible(),false);
    await page.fill('#reply','old bridge');
    await page.click('#send');
    await page.waitForFunction(()=>!directBusy);
    assert.equal(posts.at(-1).body.speed,undefined);
    assert.deepEqual(errors,[]);
    console.log('PASS: Codex speed lightning toggle reflects local default, overrides cleanly, and filters by capability');
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
