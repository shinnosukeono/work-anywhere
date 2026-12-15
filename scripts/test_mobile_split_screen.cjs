const fs = require('fs'), assert = require('assert');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const tid = n => '22222222-2222-4222-8222-' + String(n).padStart(12, '0');
const html = fs.readFileSync('apps/mobile/index.html', 'utf8');
const md = fs.readFileSync('apps/mobile/vendor/markdown-it.min.js', 'utf8');

(async () => {
  const browser = await chromium.launch({...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {}), headless: true});
  try {
    const now = Math.floor(Date.now() / 1000);
    const turnsPosted = [];
    let pauseSend;
    const histories = {
      [tid(1)]: [{id: 'p1', role: 'user', text: '主屏问题'}, {id: 'p2', role: 'assistant', text: '主屏回复内容'}],
      [tid(2)]: [{id: 's1', role: 'user', text: '副屏问题'}, {id: 's2', role: 'assistant', text: '副屏对照回复'}],
      [tid(3)]: [{id: 't1', role: 'user', text: '第三会话'}, {id: 't2', role: 'assistant', text: '第三会话内容'}],
    };

    async function openPage(viewport, initFn) {
      const ctx = await browser.newContext({viewport});
      const page = await ctx.newPage();
      const errors = [];
      page.on('pageerror', e => errors.push(e.message));
      await page.addInitScript(() => {
        window.EventSource = class extends EventTarget {
          constructor(url) { super(); this.url = url; this.readyState = 1; }
          close() { this.readyState = 2; }
        };
        localStorage.setItem('workanywhere-provider', 'codex');
      });
      if (initFn) await page.addInitScript(initFn);
      await page.route('**/*', async route => {
        const url = new URL(route.request().url());
        const path = url.pathname;
        if (path === '/') return route.fulfill({contentType: 'text/html', body: html});
        if (path === '/assets/markdown-it.min.js') return route.fulfill({contentType: 'application/javascript', body: md});
        if (path === '/api/health') return route.fulfill({json: {ok: true, user: 'alice'}});
        if (path === '/api/preferences') return route.fulfill({json: {user: 'alice', revision: 1, settings: {theme: 'gemini-light', sendMode: 'fast', runningSend: 'queued', fastDelivery: 'queue'}}});
        if (path === '/api/machines') return route.fulfill({json: {machines: [{id: '217', label: 'dev-217'}]}});
        if (path === '/api/codex/projects') {
          return route.fulfill({json: {
            provider: 'multi',
            device: 'dev-217',
            providers: [
              {id: 'codex', name: 'Codex', ready: true},
              {id: 'claude', name: 'Claude Code', ready: true},
              {id: 'gemini', name: 'Gemini', ready: true},
            ],
            projects: [{
              id: 'p-main', name: 'work-anywhere', provider: 'codex', root: '/w/work-anywhere',
              threads: [
                {id: tid(1), title: 'Primary thread', provider: 'codex', model: 'gpt-5.4', status: {type: 'idle'}, runtime_phase: 'idle', updated_at: now - 10},
                {id: tid(2), title: 'Secondary thread', provider: 'codex', model: 'gpt-5.4', status: {type: 'idle'}, runtime_phase: 'idle', updated_at: now - 60},
                {id: tid(3), title: 'Third thread', provider: 'codex', model: 'gpt-5.4', status: {type: 'idle'}, runtime_phase: 'idle', updated_at: now - 120},
              ],
            }],
            archived_projects: [],
            pinned_threads: [],
          }});
        }
        if (path === '/api/codex/models') return route.fulfill({json: {models: [{id: 'default', name: 'Codex 默认', provider: 'codex'}, {id: 'gpt-5.4', name: 'GPT-5.4', provider: 'codex'}]}});
        const turnMatch = path.match(/^\/api\/codex\/threads\/([0-9a-f-]+)\/turns$/);
        if (turnMatch && route.request().method() === 'POST') {
          const body = route.request().postDataJSON();
          turnsPosted.push({threadId: turnMatch[1], body});
          if (pauseSend) await pauseSend;
          histories[turnMatch[1]] = [...(histories[turnMatch[1]] || []), {id: 'u-' + turnsPosted.length, role: 'user', text: body.text}];
          return route.fulfill({status: 202, json: {job_id: 'aaaa1111bbbb2222cccc3333dddd4444', status: 'queued'}});
        }
        const histMatch = path.match(/^\/api\/codex\/threads\/([0-9a-f-]+)$/);
        if (histMatch) {
          return route.fulfill({json: {messages: histories[histMatch[1]] || [], next_cursor: null, queued_instructions: []}});
        }
        return route.fulfill({json: {}});
      });
      await page.goto('https://996.oridock.com/');
      await page.waitForSelector('details.project');
      return {ctx, page, errors};
    }

    // 1. Desktop (1440x900): sidebar resize, collapse, split toggle, quick pick, send, drag split ratio, swap, promote, Alt+Click, context menu
    {
      const {ctx, page, errors} = await openPage({width: 1440, height: 900});
      const group = page.locator('details.project').first();
      await group.locator('> summary').click();

      // Open Primary thread
      await group.locator('.thread[data-thread-id="' + tid(1) + '"]').click();
      await page.waitForSelector('[data-message-id="p2"]');

      // Drag sidebar resizer wider (+80px) and verify persistence + double-click reset to responsive default
      const sideBefore = (await page.locator('.sidebar').boundingBox()).width;
      assert(sideBefore >= 280 && sideBefore <= 440, 'default responsive sidebar width, got ' + sideBefore);
      const sideResizer = await page.locator('#sidebarResizer').boundingBox();
      await page.mouse.move(sideResizer.x + sideResizer.width / 2, sideResizer.y + 100);
      await page.mouse.down();
      await page.mouse.move(sideResizer.x + 80, sideResizer.y + 100);
      await page.mouse.up();
      const sideAfter = (await page.locator('.sidebar').boundingBox()).width;
      assert(sideAfter > sideBefore + 50, 'sidebar widened on drag: ' + sideAfter + ' vs ' + sideBefore);
      await page.locator('#sidebarResizer').dblclick();
      const sideReset = (await page.locator('.sidebar').boundingBox()).width;
      assert(Math.abs(sideReset - sideBefore) <= 2, 'dblclick resets sidebar to default: ' + sideReset + ' vs ' + sideBefore);

      // Collapse sidebar via button and expand via Ctrl+B
      await page.click('#sidebarToggle');
      assert.equal(await page.locator('.sidebar').isVisible(), false, 'sidebar collapsed');
      await page.keyboard.press('Control+b');
      assert.equal(await page.locator('.sidebar').isVisible(), true, 'Ctrl+B expands sidebar');

      // Open split screen via #splitToggle, pick Secondary thread from quick picks
      await page.click('#splitToggle');
      await page.locator('#splitPane:not(.hidden)').waitFor({state: 'visible'});
      assert.equal(await page.locator('#splitEmpty').isVisible(), true);
      await page.locator('#splitEmptyPicks .split-pick', {hasText: 'Secondary thread'}).click();
      await page.locator('#splitMessages [data-message-id="s2"]').waitFor({state: 'visible'});
      assert.equal(await page.locator('#splitTitle').innerText(), 'Secondary thread');

      // Send a message directly from the split pane composer!
      await page.evaluate(id=>{permissionChoices[id]='ask'},tid(2));
      await page.fill('#splitReply', '分屏直接发消息测试');
      await page.click('#splitSend');
      await page.waitForFunction(() => document.getElementById('splitReply')?.value === '');
      assert.equal(turnsPosted.length, 1);
      assert.equal(turnsPosted[0].threadId, tid(2));
      assert.equal(turnsPosted[0].body.model, 'gpt-5.4');
      assert.equal(turnsPosted[0].body.permission, 'ask');
      assert.equal(turnsPosted[0].body.mode, 'immediate');
      assert.equal(turnsPosted[0].body.text, '分屏直接发消息测试');
      assert((await page.locator('#splitMessages').innerText()).includes('分屏直接发消息测试'));

      if (process.env.SPLIT_SHOT_DIR) {
        fs.mkdirSync(process.env.SPLIT_SHOT_DIR, {recursive: true});
        await page.screenshot({path: process.env.SPLIT_SHOT_DIR + '/split-desktop.png', animations: 'disabled'});
      }

      // Drag split resizer to adjust ratio, verify ratio changes, then dblclick resets ~50/50
      const pBefore = (await page.locator('#primaryPane').boundingBox()).width;
      const spResizer = await page.locator('#splitResizer').boundingBox();
      await page.mouse.move(spResizer.x + spResizer.width / 2, spResizer.y + 120);
      await page.mouse.down();
      await page.mouse.move(spResizer.x + 120, spResizer.y + 120);
      await page.mouse.up();
      const pAfter = (await page.locator('#primaryPane').boundingBox()).width;
      assert(pAfter > pBefore + 80, 'primary pane widened on split drag');
      await page.locator('#splitResizer').dblclick();
      const pReset = (await page.locator('#primaryPane').boundingBox()).width;
      const sReset = (await page.locator('#splitPane').boundingBox()).width;
      assert(Math.abs(pReset - sReset) <= 10, 'dblclick resets split 50/50: ' + pReset + ' vs ' + sReset);

      // Swap primary <-> secondary panes
      await page.click('#splitSwap');
      await page.waitForFunction(() => document.getElementById('threadTitle')?.textContent === 'Secondary thread' && document.getElementById('splitTitle')?.textContent === 'Primary thread');

      // Right-click Third thread -> "在分屏中打开"
      await group.locator('.thread[data-thread-id="' + tid(3) + '"]').scrollIntoViewIfNeeded();
      await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
      await group.locator('.thread[data-thread-id="' + tid(3) + '"]').click({button: 'right'});
      await page.locator('#projectMenuSplit').waitFor({state: 'visible'});
      await page.click('#projectMenuSplit');
      await page.locator('#splitMessages [data-message-id="t2"]').waitFor({state: 'visible'});
      assert.equal(await page.locator('#splitTitle').innerText(), 'Third thread');

      // Promote split pane to primary and close split
      await page.click('#splitPromote');
      await page.waitForFunction(() => document.getElementById('splitPane')?.classList.contains('hidden'));
      assert.equal(await page.locator('#threadTitle').innerText(), 'Third thread');

      // Alt+Click opens directly in split pane
      await group.locator('.thread[data-thread-id="' + tid(1) + '"]').click({modifiers: ['Alt']});
      await page.locator('#splitPane:not(.hidden)').waitFor({state: 'visible'});
      await page.locator('#splitMessages [data-message-id="p2"]').waitFor({state: 'visible'});

      // Native deltas append to the same message in the right pane.
      await page.evaluate(id => {
        for(const delta of ['hello ','again']) splitStream.dispatchEvent(new MessageEvent('stream',
          {data: JSON.stringify({op:'delta',thread_id:id,id:'partial',role:'assistant',delta})}));
      },tid(1));
      assert.match(await page.locator('#splitMessages [data-message-id="partial"]').innerText(),/hello again/);
      let resume;
      pauseSend = new Promise(r => {resume = r});
      await page.fill('#splitReply', 'send from previous thread');
      await page.click('#splitSend');
      await page.waitForFunction(()=>splitSending);
      await page.evaluate(id=>{const f=findThread(id);return openSplitThread(f.project,f.thread)},tid(2));
      await page.fill('#splitReply', 'new draft');
      resume(); pauseSend = null;
      await page.waitForFunction(()=>!splitSending);
      assert.equal(await page.locator('#splitReply').inputValue(),'new draft');
      assert.doesNotMatch(await page.locator('#splitMessages').innerText(),/send from previous thread/);
      await page.fill('#reply','left draft');
      await page.click('#splitSwap');
      await page.waitForFunction(()=>document.querySelector('#splitTitle').textContent==='Third thread');
      assert.equal(await page.locator('#splitReply').inputValue(),'left draft');
      assert.equal(await page.locator('#reply').inputValue(),'new draft');
      assert.deepEqual(errors, [], 'zero pageerrors on desktop');
      await ctx.close();
    }

    // Mobile starts in single-pane mode even if a desktop split is saved. Verify explicit vertical split.
    {
      const {ctx, page, errors} = await openPage({width: 390, height: 844}, () => {
        localStorage.setItem('workanywhere-sidebar-collapsed', '1');
        localStorage.setItem('workanywhere-split-open', '1');
      });
      assert.equal(await page.locator('.sidebar').isVisible(), true, 'mobile sidebar stays visible');
      assert.equal(await page.locator('#sidebarToggle').isVisible(), false, 'sidebarToggle hidden on mobile');
      assert.equal(await page.locator('#splitToggle').isVisible(), false, 'splitToggle hidden on mobile');
      assert.equal(await page.locator('#splitPane').isVisible(), false, 'splitPane hidden on mobile');
      const group = page.locator('details.project').first();
      await group.locator('> summary').click();
      await group.locator('.thread[data-thread-id="' + tid(1) + '"]').click();
      await page.waitForSelector('[data-message-id="p2"]');
      assert.equal(await page.locator('#back').isVisible(), true);
      await page.click('#splitToggle');
      await page.locator('#splitEmptyPicks button').first().click();
      await page.locator('#splitMessages [data-message-id="s2"]').waitFor({state:'visible'});
      const top = await page.locator('#primaryPane').boundingBox(), bottom = await page.locator('#splitPane').boundingBox();
      assert(top.height>200 && bottom.height>200 && bottom.y>=top.y+top.height-1);
      assert(await page.locator('#splitSend').isVisible());
      if(process.env.SPLIT_SHOT_DIR)await page.screenshot({path:process.env.SPLIT_SHOT_DIR+'/mobile.png'});
      await page.click('#splitPick');
      await group.locator('.thread[data-thread-id="'+tid(3)+'"]').click();
      await page.locator('#splitMessages [data-message-id="t2"]').waitFor({state:'visible'});
      assert.equal(await page.locator('#threadTitle').innerText(),'Primary thread');
      await page.click('#splitClose');
      await page.click('#back');
      assert.equal(await page.locator('.sidebar').isVisible(), true);
      assert.deepEqual(errors, [], 'zero pageerrors on mobile');
      await ctx.close();
    }

    console.log('PASS: sidebar collapse/resize + desktop dual-pane split screen + mobile isolation');
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
