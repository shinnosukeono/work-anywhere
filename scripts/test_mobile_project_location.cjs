const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.join(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'apps/mobile/index.html'), 'utf8');
const markdown = fs.readFileSync(path.join(root, 'apps/mobile/vendor/markdown-it.min.js'), 'utf8');
const folders = {'':['ideas','univ'], univ:['projects'], 'univ/projects':[], ideas:[]};

async function run(browser, chooses) {
  const page = await browser.newPage({viewport:{width:1250,height:900}});
  page.setDefaultTimeout(6000);
  const errors = [], posts = [];
  let release = null;
  page.on('pageerror',error=>errors.push(error.message));
  await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
  await page.route('**/*',async route=>{
    const url = new URL(route.request().url());
    if (url.pathname === '/') return route.fulfill({contentType:'text/html',body:html});
    if (url.pathname === '/assets/markdown-it.min.js') return route.fulfill({contentType:'application/javascript',body:markdown});
    if (url.pathname === '/api/preferences') return route.fulfill({json:{user:'alice',revision:1,settings:{}}});
    if (url.pathname === '/api/codex/project-directories') {
      const folder = url.searchParams.get('path');
      if (folder === 'univ/projects') await new Promise(resolve=>{release=resolve});
      return route.fulfill({json:{path:folder,directories:folders[folder]}});
    }
    if (url.pathname === '/api/codex/projects' && route.request().method() === 'POST') {
      posts.push(route.request().postDataJSON());
      return route.fulfill({json:{root:'/home/a/new',projects:[{id:'33333333-3333-4333-8333-333333333333',provider:'claude',name:'new',root:'/home/a/new',threads:[]}]}});
    }
    if (url.pathname === '/api/codex/projects') return route.fulfill({json:{machine:'local',machines:[{id:'local',label:'Server'}],device:'Server',provider:'multi',can_manage_projects:true,
      ...(chooses?{can_choose_project_parent:true}:{}),providers:[{id:'claude',ready:true}],
      projects:[{id:'11111111-1111-4111-8111-111111111111',name:'home',root:'/home/a',provider:'claude',threads:[]}]}});
    return route.fulfill({json:{}});
  });
  await page.goto('http://workanywhere.test/');
  await page.locator('details.project').first().waitFor();
  await page.locator('#newButton').click();
  await page.locator('#createProject').click();
  const save = page.locator('#projectSave'), shown = page.locator('#projectPath');
  assert.equal(await save.isDisabled(),true);
  if (chooses) {
    await page.locator('#projectDirectories button',{hasText:/^univ$/}).click();
    await page.locator('#projectDirectories button',{hasText:/^projects$/}).waitFor();
    assert.equal(await save.isDisabled(),true);
    await page.locator('#projectName').fill('demo');
    assert.equal(await shown.textContent(),'~/univ/demo');
    await page.locator('#projectDirectories button',{hasText:/^projects$/}).click();
    assert.equal(await save.isDisabled(),true,'cannot create while the chosen folder is still loading');
    while(!release)await page.waitForTimeout(20);
    release();
    await page.waitForFunction(()=>!document.getElementById('projectSave').disabled);
    assert.equal(await shown.textContent(),'~/univ/projects/demo');
  } else {
    assert.equal(await page.locator('#projectBrowser').isVisible(),false);
    await page.locator('#projectName').fill('demo');
    assert.equal(await shown.textContent(),'~/workspace/demo');
  }
  if (process.env.SCREENSHOT && chooses) await page.screenshot({path:process.env.SCREENSHOT});
  await save.click();
  await page.locator('#projectDialog').waitFor({state:'hidden'});
  assert.deepEqual(posts,[chooses?{action:'create',name:'demo',parent:'univ/projects'}:{action:'create',name:'demo'}]);
  assert.match(await page.locator('#newProject option:checked').textContent(),/new/);
  // The existing-folder dialog still starts at home and needs a folder.
  await page.locator('#addProject').click();
  await page.locator('#projectDirectories button',{hasText:/^ideas$/}).waitFor();
  assert.equal(await save.isDisabled(),true);
  await page.locator('#projectDirectories button',{hasText:/^ideas$/}).click();
  await page.waitForFunction(()=>!document.getElementById('projectSave').disabled);
  assert.equal(await shown.textContent(),'~/ideas');
  assert.deepEqual(errors,[]);
  await page.close();
}

(async()=>{
  const browser = await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH});
  try {
    await run(browser,true);
    await run(browser,false);
    console.log('PASS new projects go to the chosen folder, or to workspace on devices without the choice');
  } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exitCode=1});
