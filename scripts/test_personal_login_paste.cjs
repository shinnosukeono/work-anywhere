// The personal sign-in page takes a pasted link, for Home Screen web apps that have no address bar.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const page_html = fs.readFileSync('services/personal/login.html', 'utf8');
const base = 'https://wa.example.test';
const good = 'A'.repeat(43), used = 'B'.repeat(43);

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROME_PATH || undefined, headless: true});
  try {
    const page = await browser.newPage();
    await page.addInitScript(() => localStorage.setItem('wa-ui-language', 'en'));
    const posted = [];
    await page.route('**/*', async route => {
      const request = route.request(), {pathname} = new URL(request.url());
      if (pathname === '/login' && request.method() === 'POST') {
        const code = JSON.parse(request.postData());
        posted.push(code);
        return route.fulfill({status: code === good ? 200 : 401, json: code === good ? {ok: true} : {error: 'used'}});
      }
      if (pathname === '/login') return route.fulfill({contentType: 'text/html', body: page_html});
      return route.fulfill({contentType: 'text/html', body: '<title>app</title>'});
    });
    const paste = async value => { await page.fill('#pasted', value); await page.click('#paste button'); };

    await page.goto(base + '/login');
    assert.equal(await page.textContent('#paste label'), 'Or paste a sign-in link');
    assert.equal(await page.textContent('#paste button'), 'Sign in');

    await paste('hello');
    assert.equal(await page.textContent('#state'), 'That is not a sign-in link');
    assert.deepEqual(posted, []);

    await paste(base + '/login#' + used);
    await page.waitForFunction(() => document.querySelector('#state').textContent === 'This link was used or has expired');
    assert.equal(await page.isVisible('#pasted'), true);
    assert.deepEqual(posted, [used]);

    await paste(base + '/login#' + good);
    await page.waitForURL(base + '/');
    assert.deepEqual(posted, [used, good]);

    await page.goto(base + '/login');
    await paste(good);
    await page.waitForURL(base + '/');
    assert.deepEqual(posted, [used, good, good]);
    console.log('PASS pasted sign-in links: full link, bare code, rejected text and used link');
  } finally { await browser.close() }
})().catch(error => { console.error(error); process.exitCode = 1 });
