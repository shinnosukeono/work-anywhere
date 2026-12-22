// Voice input through the browser's speech recognition, with a stand-in recognizer and no network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const workspace = fs.readFileSync('apps/mobile/index.html', 'utf8');
const tid = '22222222-2222-4222-8222-000000000001';
const base = 'https://workspace.test';

async function open(browser, recognizer, width) {
  const mobile = width < 720, errors = [], posted = [];
  const page = await browser.newPage({viewport: {width, height: 820}, isMobile: mobile, hasTouch: mobile});
  page.setDefaultTimeout(12000);
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(withRecognizer => {
    localStorage.setItem('workanywhere-provider', 'codex');
    localStorage.setItem('wa-ui-language', 'en');
    window.EventSource = class extends EventTarget { close() {} };
    delete window.webkitSpeechRecognition;
    window.SpeechRecognition = undefined;
    if (!withRecognizer) return;
    // Records each recognizer; the test plays results and errors through it.
    window.recognizers = [];
    window.SpeechRecognition = class {
      constructor() { window.recognizers.push(this); this.started = false; }
      start() { this.started = true; }
      stop() { this.started = false; this.onend?.(); }
    };
    window.hear = (...texts) => {
      const r = window.recognizers.at(-1);
      r.onresult({resultIndex: 0, results: texts.map(text => [{transcript: text}])});
    };
  }, recognizer);
  await page.route('**/*', async route => {
    const request = route.request(), {pathname} = new URL(request.url());
    if (request.method() === 'POST') posted.push(pathname);
    if (pathname === '/') return route.fulfill({contentType: 'text/html', body: workspace});
    if (pathname.startsWith('/assets/') && fs.existsSync('apps/mobile' + pathname)) return route.fulfill({path: 'apps/mobile' + pathname});
    const replies = {
      '/api/health': {ok: true, user: 'alice'},
      '/api/preferences': {user: 'alice', revision: 1, settings: {theme: 'gemini-light', sendMode: 'fast', runningSend: 'queued', fastDelivery: 'queue'}},
      '/api/machines': {machines: [{id: '217', label: 'dev'}]},
      '/api/codex/models': {models: [{id: 'gpt', name: 'GPT', provider: 'codex'}]},
      '/api/codex/projects': {provider: 'multi', providers: [{id: 'codex', name: 'Codex', ready: true}],
        projects: [{id: 'p', name: 'Demo', root: '/demo', provider: 'codex', threads: [
          {id: tid, title: 'Demo session', provider: 'codex', model: 'gpt', runtime_phase: 'idle', updated_at: Date.now() / 1000}]}]},
      ['/api/codex/threads/' + tid]: {messages: [{id: 'p1', role: 'user', text: 'hello'}], next_cursor: null, queued_instructions: []}
    };
    return route.fulfill({json: replies[pathname] || {}});
  });
  await page.goto(base + '/');
  await page.waitForSelector('details.project');
  const group = page.locator('#projects details.project').first();
  if (!await group.evaluate(el => el.open)) await group.locator('summary .project-name').click();
  await group.locator('.thread').first().click();
  await page.waitForSelector('[data-message-id="p1"]');
  return {page, errors, posted};
}

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROME_PATH || undefined, headless: true});
  try {
    for (const width of [1366, 390]) {
      const without = await open(browser, false, width);
      assert.equal(await without.page.isVisible('#voiceInput'), false, 'no button without speech recognition');
      await without.page.close();

      const {page, errors, posted} = await open(browser, true, width);
      assert.equal(await page.isVisible('#voiceInput'), true);
      assert.equal(await page.getAttribute('#voiceInput', 'aria-label'), 'Voice input');
      await page.fill('#reply', 'Draft');
      await page.click('#voiceInput');
      assert.equal(await page.getAttribute('#voiceInput', 'aria-pressed'), 'true');
      assert.equal(await page.textContent('#jobStatus'), 'Listening… Tap the microphone again to stop.');
      // iOS Safari sends every result again with each event; the box keeps one copy.
      await page.evaluate(() => window.hear('run the'));
      await page.evaluate(() => window.hear('run the', ' tests'));
      assert.equal(await page.inputValue('#reply'), 'Draft run the tests');
      await page.click('#voiceInput');
      assert.equal(await page.getAttribute('#voiceInput', 'aria-pressed'), 'false');
      assert.equal(await page.getAttribute('#voiceInput', 'aria-label'), 'Voice input');
      assert.notEqual(await page.textContent('#jobStatus'), 'Listening… Tap the microphone again to stop.');

      await page.click('#voiceInput');
      await page.evaluate(() => { const r = window.recognizers.at(-1); r.onerror({error: 'not-allowed'}); r.onend(); });
      assert.equal(await page.textContent('#composeError'), 'Microphone or speech recognition is not allowed');
      assert.equal(await page.isVisible('#composeError'), true, 'the error shows on phones too');
      assert.equal(await page.inputValue('#reply'), 'Draft run the tests');
      assert.deepEqual(posted.filter(path => path.includes('/turns')), [], 'nothing is sent');
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log('PASS voice input: shown only with speech recognition, fills the box once, stops, reports errors, never sends');
  } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode = 1 });
