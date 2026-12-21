const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const html = fs.readFileSync('apps/mobile/index.html', 'utf8');
const devices = Array.from({length:9}, (_, i) => ({
  id: 'device-' + (i + 1),
  label: 'Device ' + (i + 1) + ' with a long workstation name',
}));

async function run(browser, mobile) {
  const context = await browser.newContext({
    viewport: mobile ? {width:390,height:844} : {width:1000,height:800},
    isMobile: mobile,
    hasTouch: mobile,
  });
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(8000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => {
      window.EventSource = class extends EventTarget { close() {} };
      localStorage.setItem('workanywhere-sidebar-width', '220');
    });
    await page.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.pathname === '/') return route.fulfill({contentType:'text/html',body:html});
      if (url.pathname === '/api/preferences') return route.fulfill({json:{user:'tester',revision:1,settings:{theme:'gemini-light',sendMode:'fast',runningSend:'queued',fastDelivery:'queue'}}});
      if (url.pathname === '/api/codex/projects') return route.fulfill({json:{
        provider:'multi',desktop_ui:true,machine:'device-1',machines:devices,
        providers:[{id:'codex',ready:true}],projects:[],
      }});
      return route.fulfill({json:{}});
    });
    await page.goto('http://workanywhere.test/');
    const bar = page.locator('#machineSwitch');
    const pills = bar.locator('.machine-pill');
    await pills.nth(devices.length - 1).waitFor();
    await page.waitForFunction(() => document.getElementById('machineSwitch').scrollWidth > document.getElementById('machineSwitch').clientWidth);
    const selection = () => pills.evaluateAll(nodes => nodes.filter(n=>n.getAttribute('aria-pressed')==='true').map(n=>n.dataset.machine));
    const frame = () => page.evaluate(() => {
      const bounds = selector => {
        const {x,y,width,height}=document.querySelector(selector).getBoundingClientRect();
        return {x,y,width,height};
      };
      return {sidebar:bounds('.sidebar'),share:bounds('#teamShareQuick'),refresh:bounds('#refresh')};
    });
    const position = () => bar.evaluate(el => ({x:el.scrollLeft,max:el.scrollWidth-el.clientWidth}));
    const originalSelection = await selection();
    const originalFrame = await frame();
    const box = await bar.boundingBox();
    const touch = mobile ? await context.newCDPSession(page) : null;
    async function gesture(direction) {
      const startX = direction > 0 ? box.x + box.width - 15 : box.x + 15;
      const endX = direction > 0 ? box.x + 15 : box.x + box.width - 15;
      const y = Math.round(box.y + box.height / 2);
      if (!touch) {
        await page.mouse.move(startX,y);
        await page.mouse.down();
        await page.mouse.move(endX,y,{steps:12});
        await page.mouse.up();
        return;
      }
      const send = (type,x) => touch.send('Input.dispatchTouchEvent',{
        type,touchPoints:x===undefined?[]:[{x:Math.round(x),y}],
      });
      await send('touchStart',startX);
      for(let step=1;step<=12;step++)await send('touchMove',startX+(endX-startX)*step/12);
      await send('touchEnd');
    }
    await gesture(1);
    await page.waitForFunction(() => document.getElementById('machineSwitch').scrollLeft > 0);
    for(let i=0;i<14;i++){
      const {x,max}=await position();
      if(x>=max-2)break;
      await gesture(1);
    }
    await page.waitForFunction(() => {
      const el=document.getElementById('machineSwitch');
      return el.scrollLeft>=el.scrollWidth-el.clientWidth-2;
    });
    assert.deepEqual(await selection(),originalSelection,'dragging or swiping cannot select devices');
    assert.deepEqual(await frame(),originalFrame,'sidebar and right-side controls stay fixed');
    const last = pills.last();
    const lastBox = await last.boundingBox();
    assert(lastBox.x >= box.x - 1 && lastBox.x + lastBox.width <= box.x + box.width + 1,'last device is fully reachable');
    const previous = await last.getAttribute('aria-pressed');
    if (mobile) await last.tap(); else await last.click();
    await page.waitForFunction(previous => document.querySelector('#machineSwitch .machine-pill:last-child').getAttribute('aria-pressed')!==previous,previous);
    if(!mobile){
      await last.focus();
      await last.press('Space');
      await page.waitForFunction(previous => document.querySelector('#machineSwitch .machine-pill:last-child').getAttribute('aria-pressed')===previous,previous);
    }
    const beforeReverse = await position();
    await gesture(-1);
    await page.waitForFunction(before => document.getElementById('machineSwitch').scrollLeft < before,beforeReverse.x);
    assert.deepEqual(await frame(),originalFrame);
    assert.deepEqual(errors,[]);
    console.log('PASS',mobile?'mobile touch simulation':'desktop mouse and keyboard');
  } finally {
    await context.close();
  }
}
(async () => {
  const browser = await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH});
  try { await run(browser,false); await run(browser,true); }
  finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode=1; });
