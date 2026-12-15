const fs = require('node:fs'), assert = require('node:assert/strict');
const {chromium, webkit} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

(async () => {
  const browser = process.env.TEST_WEBKIT ? await webkit.launch() :
    await chromium.launch({executablePath: process.env.CHROME_PATH});
  try {
    for (const width of [390, 320, 1280]) {
      const page = await browser.newPage({viewport: {width, height: 800}, isMobile: width < 600, hasTouch: width < 600});
      const tid = '11111111-1111-4111-8111-111111111111', id = 'a'.repeat(32);
      const posts = [], errors = [];
      let reject = true, done = false;
      const thread = {id:tid, title:'Work Anywhere 产品优化', provider:'codex', model:'alpha',
        status:{type:'idle'}, can_compact_codex:true, can_rename:true, updated_at:100};
      page.on('pageerror', err => errors.push(err.message));
      page.setDefaultTimeout(5500);
      await page.addInitScript(() => {
        window.EventSource = class extends EventTarget { close() {} };
        localStorage.setItem('workanywhere-provider', 'codex');
      });
      await page.route('**/*', route => {
        const req = route.request(), path = new URL(req.url()).pathname;
        if (path === '/') return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
        if (path.includes('markdown-it')) return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
        if (path.endsWith('/projects')) return route.fulfill({json:{provider:'multi',online:true,providers:[{id:'codex',ready:true}],
          projects:[{id:'p',name:'Work Anywhere',root:'/work',provider:'codex',threads:[thread]}]}});
        if (path.endsWith('/models')) return route.fulfill({json:{models:[{id:'alpha',name:'Alpha',provider:'codex',fast_tier:'priority'}]}});
        if (path.endsWith('/collaboration-mode')) return route.fulfill({json:{mode:'default',can_change:true}});
        if (path.endsWith('/turns')) {
          posts.push([path,req.postDataJSON()]);
          if (reject) return route.fulfill({status:409,json:{error:'原窗口仍在使用这条会话'}});
          return route.fulfill({status:202,json:{thread_id:tid,job_id:id,status:'waiting',dispatch:'compacting'}});
        }
        if (path.includes('/jobs/')) return route.fulfill({json:{thread_id:tid,id,status:done?'completed':'running'}});
        if (path.includes('/threads/')) return route.fulfill({json:{messages:[
          {id:'1',role:'user',text:'优化会话列表'}, {id:'2',role:'assistant',text:'会话已按最新消息排序。'},
          ...(done?[{id:'3',role:'system',text:'已压缩上下文'}]:[])],next_cursor:null,queued_instructions:[]}});
        return route.fulfill({json:{}});
      });
      await page.goto('http://workanywhere.test/');
      await page.waitForFunction(()=>projects.length && modelList?.length);
      await page.evaluate(tid=>{const found=findThread(tid);return openThread(found.project,found.thread)},tid);
      const input=page.locator('#reply'), menu=page.locator('#slashMenu');
      const shot=async name=>{if(process.env.SHOT_DIR)await page.screenshot({animations:'disabled',path:process.env.SHOT_DIR+'/'+name+'-'+width+'.png'})};
      if(width===320)await page.evaluate(()=>document.documentElement.dataset.theme='gemini-dark');
      await input.fill('/');
      assert.deepEqual(await menu.locator('.slash-cmd').allTextContents(),
        ['/compact','/model','/fast','/plan','/status','/permissions','/rename','/new','/goal','/plugins','/feishu']);
      assert(await menu.evaluate(m=>m.scrollWidth<=m.clientWidth+1 && m.getBoundingClientRect().top>=0));
      await shot('menu');
      await input.press('ArrowDown');await input.press('Enter');
      await page.waitForSelector('#modelMenu:not(.hidden)');await page.keyboard.press('Escape');
      await input.fill('/fast');await page.click('#send');
      await page.waitForFunction(()=>document.querySelector('#threadSpeedButton')?.getAttribute('aria-pressed')==='true');
      await input.fill('/permissions');await input.press('Enter');
      await page.waitForSelector('#permissionOptions [aria-checked="true"]');await page.keyboard.press('Escape');
      await input.fill('/status');await page.click('#send');
      await page.waitForSelector('#modelMenu:not(.hidden)');await page.keyboard.press('Escape');
      await input.fill('/rename 项目维护');await input.press('Enter');
      assert.equal(await page.inputValue('#renameInput'),'项目维护');await page.click('#renameCancel');
      await input.fill('/plan');await input.press('Enter');await page.waitForSelector('#attachmentPlan');
      await page.keyboard.press('Escape');
      await input.fill('/new');await page.click('#send');await page.waitForSelector('#newDialog[open]');
      await page.keyboard.press('Escape');
      await input.fill('/compact 保留目标');await page.click('#send');
      assert.match(await page.innerText('#composeError'),/不接受/);
      await page.evaluate(()=>{selectedThread.local_open=true;selectedThread.can_fork_codex=true});
      await input.fill('/compact');await page.click('#send');
      assert.match(await page.innerText('#composeError'),/原窗口/);
      assert.equal(await page.locator('#forkConfirmDialog').isVisible(),false);
      await page.evaluate(()=>{selectedThread.local_open=false;selectedThread.can_fork_codex=false;selectedThread.queued_count=2});
      await input.fill('/compact');await input.press('Enter');
      assert.match(await page.innerText('#composeError'),/排队消息/);
      await page.evaluate(()=>{selectedThread.queued_count=0;attachedMentions=[{name:'x'}]});
      await input.fill('/compact');await page.click('#send');
      assert.match(await page.innerText('#composeError'),/附件/);
      await page.evaluate(()=>{attachedMentions=[]});
      await input.fill('/com');await page.click('#send');assert.equal(posts.length,0);
      await menu.locator('.slash-item').click();await shot('confirm');
      await page.click('#compactCancel');assert.equal(await input.inputValue(),'/com');
      assert.equal(posts.length,0);
      await input.fill('/compact');await input.press('Enter');await page.click('#compactConfirm');
      await page.waitForSelector('#compactDialog:not([open])',{state:'attached'});
      assert.equal(await input.inputValue(),'/compact');assert.match(await page.innerText('#composeError'),/原窗口/);
      if(width===390)await page.evaluate(()=>{applyTheme('classic');applyBusinessMode(false)});
      reject=false;await page.click('#send');await page.click('#compactConfirm');
      await page.waitForSelector('#compactStatus:not(.hidden)');
      assert.equal(await input.inputValue(),'');
      assert(await page.locator('#queuedInstructions').isHidden());
      if(width===390)assert(await page.locator('#composerWrap .capy-nap').isHidden());
      assert.deepEqual(posts,Array(2).fill(['/api/codex/threads/'+tid+'/turns',{mode:'compact',confirmed:true,text:''}]));
      await input.fill('继续补充');done=true;
      await page.evaluate(async()=>{await pollTrackedJobs();await loadHistory(false)});
      await page.waitForSelector('#compactStatus.hidden',{state:'attached'});
      assert.equal(await input.inputValue(),'继续补充');
      assert.match(await page.innerText('#messages'),/已压缩上下文/);
      assert.doesNotMatch(await page.innerText('#messages'),/\/compact/);
      assert.deepEqual(errors,[]);
      await page.close();
      console.log('PASS Codex shortcuts, dispatch, busy/owner guards, draft and completion at '+width);
    }
  } finally { await browser.close() }
})().catch(e=>{console.error(e);process.exitCode=1});
