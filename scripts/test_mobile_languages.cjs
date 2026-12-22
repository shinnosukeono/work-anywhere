// Use real page templates and isolate every request from the network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const read = path => fs.readFileSync(path, 'utf8');
const workspace = read('apps/mobile/index.html');
const login = require('node:child_process').execFileSync('python3',
  ['-B','-c','from login_page import login_html; print(login_html())'],{cwd:'services/api'});
const connect = 'services/connect/static/';
const tid = '22222222-2222-4222-8222-000000000001';
const second = tid.slice(0,-1)+'2';
const base = 'https://workspace.test';
const labels = {
  'zh-CN': ['设置', '发送', '分屏', '创建账户', '登录你的工作区'],
  en: ['Settings', 'Send', 'Split', 'Create account', 'Sign in to your workspace'],
  ja: ['設定', '送信', '分割', 'アカウントを作成', 'ワークスペースにログイン']
};

async function check(browser, lang, width) {
  const mobile = width < 720, errors = [];
  const page = await browser.newPage({viewport:{width,height:820}, isMobile:mobile, hasTouch:mobile});
  page.setDefaultTimeout(12000);
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    localStorage.setItem('workanywhere-provider','codex');
    window.EventSource = class extends EventTarget { close(){} };
  });
  await page.route('**/*', async route => {
    const {pathname} = new URL(route.request().url());
    const html = body => route.fulfill({contentType:'text/html',body});
    if (pathname === '/') return html(workspace);
    if (pathname === '/login') return html(login);
    if (pathname === '/personal') return html(read('services/personal/login.html'));
    if (pathname === '/register') return html(read(connect+'index.html'));
    if (pathname === '/connect.css' || pathname === '/connect.js') return route.fulfill({path:connect+pathname.slice(1)});
    if (pathname === '/storage.js') return route.fulfill({path:'apps/mobile/vendor/wa-storage.js'});
    if (pathname.startsWith('/assets/') && fs.existsSync('apps/mobile'+pathname)) return route.fulfill({path:'apps/mobile'+pathname});
    const replies = {
      '/api/health': {ok:true,user:'alice'},
      '/api/auth/session': {providers:[],require_email_code:true},
      '/api/preferences': {user:'alice',revision:1,settings:{theme:'gemini-light',sendMode:'fast',runningSend:'queued',fastDelivery:'queue'}},
      '/api/machines': {machines:[{id:'217',label:'dev'}]},
      '/api/codex/models': {models:[{id:'gpt',name:'GPT',provider:'codex'}]},
      '/api/codex/projects': {
        provider:'multi',providers:[{id:'codex',name:'Codex',ready:true}],
        projects:[{id:'p',name:'新建会话',root:'/demo',provider:'codex',threads:[
          {id:tid,title:'设置',provider:'codex',model:'gpt',runtime_phase:'idle',updated_at:Date.now()/1000},
          {id:second,title:'Second session',provider:'codex',model:'gpt',runtime_phase:'idle',updated_at:Date.now()/1000-60}
        ]}]
      },
      ['/api/codex/threads/'+second]: {messages:[{id:'s1',role:'assistant',text:'送信'}],next_cursor:null,queued_instructions:[]},
      ['/api/codex/threads/'+tid]: {messages:[{id:'p1',role:'user',text:'发送'},{id:'p2',role:'assistant',text:'设置'}],next_cursor:null,queued_instructions:[]}
    };
    return route.fulfill({json:replies[pathname] || {}});
  });
  async function language(expected) {
    await page.waitForSelector('html[lang="'+expected+'"]');
    assert.equal(await page.inputValue('#uiLanguage'),expected);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  }
  const [settings, send, split, signup, heading] = labels[lang];
  await page.goto(base+'/login');
  await language('zh-CN');
  await page.selectOption('#uiLanguage',lang);
  await language(lang);
  assert.equal(await page.textContent('h1'),heading);
  await page.goto(base+'/register');
  await page.waitForSelector('#credentials');
  await language(lang);
  assert.equal(await page.textContent('#submit'),signup);
  await page.goto(base+'/personal');
  await language(lang);
  await page.goto(base+'/');
  await page.waitForSelector('details.project');
  await page.click('#settingsButton');
  await language(lang);
  assert.equal(await page.textContent('#settingsTitle'),settings);
  assert(await page.locator('.settings-nav').evaluate(n => n.scrollWidth <= n.clientWidth + 1));
  await page.click('#settingsClose');
  const group = page.locator('#projects details.project').first();
  if (!await group.evaluate(el => el.open)) await group.locator('summary .project-name').click();
  await group.locator('.thread').first().click();
  await page.waitForSelector('[data-message-id="p2"]');
  // The fixture deliberately reuses translated labels as user and assistant content.
  assert.equal(await page.textContent('#threadTitle'),'设置');
  assert.match(await page.innerText('[data-message-id="p1"]'),/发送/);
  assert.match(await page.innerText('[data-message-id="p2"]'),/设置/);
  assert.match(await page.textContent('#send'),new RegExp(send));
  if (!mobile) {
    assert.match(await page.textContent('#splitToggle'),new RegExp(split));
    await page.click('#splitToggle');
    await page.waitForSelector('#splitMenu');
    assert.match(await page.innerText('#splitMenu'),lang === 'en' ? /Split right/ : /右に分割/);
    await page.click('#splitMenu [data-layout="columns"]');
    await page.locator('#splitEmptyPicks .split-pick',{hasText:'Second session'}).click();
    const pane = page.frameLocator('#splitWindow');
    await pane.locator('[data-message-id="s1"]').waitFor();
    assert.equal(await pane.locator('html').getAttribute('lang'),lang);
    const draft = pane.locator('#reply');
    await draft.fill('draft');
    await page.click('#settingsButton');
    page.once('dialog',d => d.dismiss());
    await page.selectOption('#uiLanguage','zh-CN');
    await language(lang);
    assert.equal(await draft.inputValue(),'draft');
    await page.click('#settingsClose');
    await draft.fill('');
    await page.click('#settingsButton');
    await page.selectOption('#uiLanguage','zh-CN');
    await language('zh-CN');
    await page.waitForSelector('#settingsTitle');
    assert.equal(await page.textContent('#settingsTitle'),labels['zh-CN'][0]);
    await page.evaluate(() => localStorage.setItem('wa-ui-language','unsupported'));
    await page.goto(base+'/login');
    await language('zh-CN');
  }
  assert.deepEqual(errors,[]);
  await page.close();
}

(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROME_PATH || undefined,headless:true});
  try {
    for (const [lang,width] of [['en',1366],['ja',375],['en',320],['ja',1240]]) await check(browser,lang,width);
    console.log('PASS language selection, persistence, fallback, draft protection and unchanged conversation content');
  } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode=1 });
