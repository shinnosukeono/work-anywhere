const fs = require('fs'), assert = require('assert');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

// Thread pinning: cloud-synced per account, sorted to the top WITHIN each project group only (no separate pinned section).
const tid = n => '11111111-1111-4111-8111-' + String(n).padStart(12, '0');
const html = fs.readFileSync('apps/mobile/index.html', 'utf8');
const md = fs.readFileSync('apps/mobile/vendor/markdown-it.min.js', 'utf8');

(async () => {
  const browser = await chromium.launch({...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {}), headless: true});
  try {
    const mock = {pinned: [], failNext: false, posts: []};
    const now = Math.floor(Date.now() / 1000);
    const makeProjects = () => ({
      provider: 'multi',
      device: 'dev-217',
      providers: [
        {id: 'codex', name: 'Codex', ready: true},
        {id: 'claude', name: 'Claude Code', ready: true},
        {id: 'gemini', name: 'Gemini', ready: true},
      ],
      projects: [
        {
          id: 'p-alpha', name: 'alpha', provider: 'codex', root: '/w/alpha',
          threads: Array.from({length: 10}, (_, i) => ({
            id: tid(i + 1),
            title: 'Alpha session ' + (i + 1),
            provider: 'codex',
            model: 'gpt-5.4',
            status: {type: i === 9 ? 'active' : 'idle'},
            runtime_phase: i === 9 ? 'running' : 'idle',
            updated_at: now - i * 60,
          })),
        },
        {
          id: 'p-beta', name: 'beta', provider: 'codex', root: '/w/beta',
          threads: [
            {id: tid(21), title: 'Beta newest', provider: 'codex', model: 'gpt-5.4', status: {type: 'idle'}, runtime_phase: 'idle', updated_at: now - 10},
            {id: tid(22), title: 'Beta older', provider: 'codex', model: 'gpt-5.4', status: {type: 'idle'}, runtime_phase: 'idle', updated_at: now - 500},
          ],
        },
      ],
      archived_projects: [],
      pinned_threads: [...mock.pinned],
    });

    async function openPage(viewport, hasTouch = false) {
      const ctx = await browser.newContext({viewport, hasTouch});
      const page = await ctx.newPage();
      const errors = [];
      page.on('pageerror', e => errors.push(e.message));
      await page.addInitScript(() => {
        window.EventSource = class extends EventTarget { close() {} };
        localStorage.setItem('workanywhere-provider', 'codex');
      });
      await page.route('**/*', async route => {
        const url = new URL(route.request().url());
        const path = url.pathname;
        if (path === '/') return route.fulfill({contentType: 'text/html', body: html});
        if (path === '/assets/markdown-it.min.js') return route.fulfill({contentType: 'application/javascript', body: md});
        if (path === '/api/health') return route.fulfill({json: {ok: true, user: 'alice'}});
        if (path === '/api/preferences') return route.fulfill({json: {revision: 1, settings: {theme: 'gemini-light', sendMode: 'fast', runningSend: 'queued', fastDelivery: 'queue'}}});
        if (path === '/api/machines') return route.fulfill({json: {machines: [{id: '217', label: 'dev-217'}]}});
        if (path === '/api/codex/projects') return route.fulfill({json: makeProjects()});
        if (path === '/api/codex/models') return route.fulfill({json: {models: [{id: 'default', name: 'Codex 默认', provider: 'codex'}, {id: 'gpt-5.4', name: 'GPT-5.4', provider: 'codex'}]}});
        if (path === '/api/codex/pin' && route.request().method() === 'POST') {
          const body = route.request().postDataJSON();
          mock.posts.push(body);
          if (mock.failNext) {
            mock.failNext = false;
            return route.fulfill({status: 503, json: {error: '置顶暂时无法保存'}});
          }
          if (body.pinned) {
            if (!mock.pinned.includes(body.thread)) mock.pinned.push(body.thread);
          } else {
            mock.pinned = mock.pinned.filter(k => k !== body.thread);
          }
          return route.fulfill({json: {pinned_threads: [...mock.pinned]}});
        }
        if (path.includes('/api/codex/threads/')) {
          return route.fulfill({json: {messages: [{id: 'm1', role: 'user', text: 'hi'}, {id: 'm2', role: 'assistant', text: 'hello'}], next_cursor: null, queued_instructions: []}});
        }
        return route.fulfill({json: {}});
      });
      await page.goto('https://996.oridock.com/');
      await page.waitForSelector('details.project');
      return {ctx, page, errors};
    }

    // 1. Desktop: hover pin button, right-click menu, chat-header #pinThread, preview > 8 visibility, reload persistence, rollback on error
    {
      const {ctx, page, errors} = await openPage({width: 1280, height: 860});
      const alpha = page.locator('details.project').filter({has: page.locator('.project-name', {hasText: /^alpha$/})});
      const beta = page.locator('details.project').filter({has: page.locator('.project-name', {hasText: /^beta$/})});
      await alpha.locator('> summary .project-name').click();
      await beta.locator('> summary .project-name').click();

      // Initially alpha shows 8 of 10 threads (1..8) sorted by recent, beta shows Beta newest then Beta older.
      let alphaTitles = await alpha.locator('.thread-title').allTextContents();
      assert.deepEqual(alphaTitles, ['Alpha session 1', 'Alpha session 2', 'Alpha session 3', 'Alpha session 4', 'Alpha session 5', 'Alpha session 6', 'Alpha session 7', 'Alpha session 8']);
      assert.deepEqual(await beta.locator('.thread-title').allTextContents(), ['Beta newest', 'Beta older']);

      // Expand alpha to reach session 10 (beyond preview limit 8) and pin it via hover pin button!
      await alpha.locator('.show-more').click();
      const row10 = alpha.locator('.thread-item[data-thread-id="' + tid(10) + '"]');
      await row10.hover();
      await row10.locator('.thread-pin-btn').click();
      await page.waitForFunction(id => document.querySelector('details.project .thread-item')?.dataset.threadId === id, tid(10));

      // A running session can still be pinned within its project.
      assert.equal(await page.locator('#pinnedTasks,#recentTasks').count(), 0);
      alphaTitles = await alpha.locator('.thread-title').allTextContents();
      assert.equal(await page.locator('#runningTasks .thread-title').innerText(),'Alpha session 10');
      assert.equal(alphaTitles[0], 'Alpha session 10', 'Pinned session 10 moves to top of alpha');
      assert.equal(alphaTitles[1], 'Alpha session 1', 'Other sessions remain sorted by recent');
      assert.equal(await alpha.locator('.thread[data-thread-id="' + tid(10) + '"] .thread-pin-badge').count(), 1);
      // Beta is completely unaffected
      assert.deepEqual(await beta.locator('.thread-title').allTextContents(), ['Beta newest', 'Beta older']);

      const rightClick = async target => {
        await target.scrollIntoViewIfNeeded();
        await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
        await target.click({button: 'right'});
      };
      // Pin session 5 via right-click context menu: both 5 and 10 stay at top of alpha, with 5 (newer) ahead of 10 (older)
      await rightClick(alpha.locator('.thread[data-thread-id="' + tid(5) + '"]'));
      await page.locator('#projectMenu:not(.hidden)').waitFor();
      assert.equal(await page.locator('#projectMenuItem').innerText(), '置顶会话');
      await page.locator('#projectMenuItem').click();
      await page.waitForFunction(id => document.querySelector('details.project .thread-item')?.dataset.threadId === id, tid(5));
      alphaTitles = await alpha.locator('.thread-title').allTextContents();
      assert.deepEqual(alphaTitles.slice(0, 3), ['Alpha session 5', 'Alpha session 10', 'Alpha session 1']);

      // Open Beta older and pin it from the chat header #pinThread button!
      await beta.locator('.thread[data-thread-id="' + tid(22) + '"]').click();
      await page.waitForSelector('[data-message-id="m2"]');
      assert.equal(await page.locator('#pinThread').isVisible(), true);
      assert.equal(await page.locator('#pinThread').getAttribute('aria-pressed'), 'false');
      await page.locator('#pinThread').click();
      await page.waitForFunction(() => document.getElementById('pinThread')?.getAttribute('aria-pressed') === 'true');
      assert.deepEqual(await beta.locator('.thread-title').allTextContents(), ['Beta older', 'Beta newest']);

      if (process.env.PIN_SHOT_DIR) {
        fs.mkdirSync(process.env.PIN_SHOT_DIR, {recursive: true});
        await page.screenshot({path: process.env.PIN_SHOT_DIR + '/pin-desktop.png', animations: 'disabled'});
      }

      // Reload page: cloud-synced pinned_threads keeps session 10 visible in alpha's initial 8 preview slots (collapsed expand state reset!)
      await page.reload();
      await page.waitForSelector('details.project');
      const alphaReloaded = page.locator('details.project').filter({has: page.locator('.project-name', {hasText: /^alpha$/})});
      const betaReloaded = page.locator('details.project').filter({has: page.locator('.project-name', {hasText: /^beta$/})});
      await alphaReloaded.locator('> summary .project-name').click();
      await betaReloaded.locator('> summary .project-name').click();
      const reloadedAlpha = await alphaReloaded.locator('.thread-title').allTextContents();
      assert.equal(reloadedAlpha.length, 8, 'Preview stays at 8 items');
      assert.deepEqual(reloadedAlpha.slice(0, 3), ['Alpha session 5', 'Alpha session 10', 'Alpha session 1']);
      assert.deepEqual(await betaReloaded.locator('.thread-title').allTextContents(), ['Beta older', 'Beta newest']);

      // Failure rollback: unpinning Beta older when server returns 503 reverts UI and shows error banner
      mock.failNext = true;
      await rightClick(betaReloaded.locator('.thread[data-thread-id="' + tid(22) + '"]'));
      assert.equal(await page.locator('#projectMenuItem').innerText(), '取消置顶');
      await page.locator('#projectMenuItem').click();
      await page.locator('#archiveFailure:not(.hidden)').waitFor();
      assert.match(await page.locator('#archiveFailure').innerText(), /取消置顶失败/);
      assert.deepEqual(await betaReloaded.locator('.thread-title').allTextContents(), ['Beta older', 'Beta newest']);

      // Clean unpin via #pinThread works
      await betaReloaded.locator('.thread[data-thread-id="' + tid(22) + '"]').click();
      await page.waitForFunction(() => document.getElementById('pinThread')?.getAttribute('aria-pressed') === 'true');
      await page.locator('#pinThread').click();
      await page.waitForFunction(() => document.getElementById('pinThread')?.getAttribute('aria-pressed') === 'false');
      assert.deepEqual(await betaReloaded.locator('.thread-title').allTextContents(), ['Beta newest', 'Beta older']);

      assert.deepEqual(errors, [], 'zero pageerrors on desktop');
      await ctx.close();
    }

    // 2. Mobile (390x844, touch): swipe left on thread row -> tap 置顶, and verify #pinThread inside open chat
    {
      const {ctx, page, errors} = await openPage({width: 390, height: 844}, true);
      const beta = page.locator('details.project').filter({has: page.locator('.project-name', {hasText: /^beta$/})});
      await beta.locator('> summary .project-name').click();
      assert.deepEqual(await beta.locator('.thread-title').allTextContents(), ['Beta newest', 'Beta older']);

      // Simulate touch swipe left on Beta older
      await page.evaluate(id => {
        const el = document.querySelector(`.project .thread-item[data-thread-id="${id}"] .thread`);
        const rect = el.getBoundingClientRect();
        const y = rect.top + rect.height / 2;
        el.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, pointerId: 1, pointerType: 'touch', clientX: rect.right - 20, clientY: y}));
        el.dispatchEvent(new PointerEvent('pointermove', {bubbles: true, pointerId: 1, pointerType: 'touch', clientX: rect.right - 100, clientY: y}));
        el.dispatchEvent(new PointerEvent('pointerup', {bubbles: true, pointerId: 1, pointerType: 'touch', clientX: rect.right - 100, clientY: y}));
      }, tid(22));
      const swipeBtn = beta.locator('.thread-swipe');
      await swipeBtn.waitFor({state: 'visible'});
      assert.equal(await swipeBtn.innerText(), '置顶');
      await swipeBtn.click();
      await page.waitForFunction(id => {
        const items = [...document.querySelectorAll('details.project')].find(d => d.querySelector('.project-name')?.textContent === 'beta')?.querySelectorAll('.thread-item');
        return items?.[0]?.dataset.threadId === id;
      }, tid(22));
      assert.deepEqual(await beta.locator('.thread-title').allTextContents(), ['Beta older', 'Beta newest']);

      if (process.env.PIN_SHOT_DIR) {
        await page.screenshot({path: process.env.PIN_SHOT_DIR + '/pin-mobile-list.png', animations: 'disabled'});
      }

      // Open pinned thread on mobile and verify #pinThread in chat header
      await beta.locator('.thread[data-thread-id="' + tid(22) + '"]').click();
      await page.waitForSelector('[data-message-id="m2"]');
      assert.equal(await page.locator('#pinThread').isVisible(), true);
      assert.equal(await page.locator('#pinThread').getAttribute('aria-pressed'), 'true');
      if (process.env.PIN_SHOT_DIR) {
        await page.screenshot({path: process.env.PIN_SHOT_DIR + '/pin-mobile-chat.png', animations: 'disabled'});
      }

      assert.deepEqual(errors, [], 'zero pageerrors on mobile');
      await ctx.close();
    }

    // Simulate a slow first response arriving after a second thread's pin.
    {
      const {page,ctx,errors}=await openPage({width:1280,height:840});
      let release,started;
      const waiting = new Promise(r=>{release=r}),ready = new Promise(r=>{started=r});
      await page.route('**/api/codex/pin*',async route=>{
        const key=route.request().postDataJSON().thread;
        const list=[...mock.pinned,key];mock.pinned=list;
        if(key===tid(3)){started();await waiting}
        return route.fulfill({json:{pinned_threads:list}});
      });
      await page.evaluate(id=>{void setPinned(id,true)},tid(3));
      await ready;
      await page.evaluate(id=>setPinned(id,true),tid(4));
      release();await page.waitForFunction(()=>!pendingPin.size);
      assert(await page.evaluate(ids=>ids.every(id=>pinnedThreads.has(id)),[tid(3),tid(4)]));
      assert.deepEqual(errors,[]);
      await ctx.close();
    }
    console.log('PASS: thread pinning (cloud sync, per-project top sorting, hover/context-menu/header/mobile-swipe, reload persistence, rollback on failure)');
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e); process.exitCode = 1; });
