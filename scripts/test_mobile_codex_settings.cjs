// Owner settings live on the native thread. No turn, fork or browser default should be changed.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const tid='11111111-1111-4111-8111-111111111111',other='22222222-2222-4222-8222-222222222222';
const models=[{id:'one',name:'One',reasoning_efforts:['low','high'],default_effort:'low'},
  {id:'two',name:'Two',reasoning_efforts:['high','xhigh'],default_effort:'high',fast_tier:'priority'}];

async function check(browser,width,desktop){
  const page=await browser.newPage({viewport:{width,height:760},isMobile:width<700,hasTouch:width<700});
  page.setDefaultTimeout(6500);
  const errors=[],posts=[];
  const thread={id:tid,title:'共享会话',model:'one',provider:'codex',status:{type:'idle'},updated_at:100,
    local_open:true,can_queue_codex:true,codex_terminal:true,can_check_codex_settings:true,
    cli_resume:{session_id:tid,command:'codex resume '+tid,shared_command:'wa-codex resume '+tid}};
  let settings={revision:'1',model:'one',effort:'low',fast:false,access:'read-only',approval:'untrusted',reviewer:'user'};
  let conflict=false,privateOwner=false;
  page.on('pageerror',err=>errors.push(err.message));
  await page.addInitScript(()=>{
    localStorage.setItem('workanywhere-provider','codex');
    window.EventSource=class extends EventTarget { close(){} };
  });
  try{
    await page.route('**/*',route=>{
      const req=route.request(),url=new URL(req.url()),path=url.pathname;
      if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html')});
      if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js')});
      if(path.endsWith('/projects'))return route.fulfill({json:{provider:'multi',desktop_ui:desktop,machine:'217',machines:[{id:'217',label:'217'}],
        providers:[{id:'codex',ready:true}],projects:[{id:'demo',name:'Demo',root:'/demo',provider:'codex',threads:[thread,
          {...thread,id:other,title:'另一个会话',can_check_codex_settings:false,cli_resume:null}]}]}});
      if(path.endsWith('/models'))return route.fulfill({json:{models:models.map(m=>({...m,provider:'codex'}))}});
      if(req.method()==='POST')posts.push({path,body:req.postDataJSON()});
      if(path==='/api/codex/threads/'+tid+'/settings'){
        if(privateOwner)return route.fulfill({status:409,json:{code:'settings_unavailable',error:'未连接共享终端'}});
        if(req.method()==='GET')return route.fulfill({json:{settings,models}});
        const body=req.postDataJSON();
        if(conflict){
          settings={...settings,revision:'3',effort:'high',fast:false};
          return route.fulfill({status:409,json:{code:'settings_changed',settings,models,error:'终端设置已变化'}});
        }
        if(body.changes.access&&!body.confirmation)return route.fulfill({status:409,json:{code:'confirmation_required',confirmation:'checked',settings,models,error:'确认权限'}});
        settings={...settings,...body.changes,revision:'2'};
        return route.fulfill({json:{settings,models}});
      }
      if(path.includes('/threads/'))return route.fulfill({json:{messages:[],next_cursor:null}});
      return route.fulfill({json:{}});
    });
    await page.goto('http://workanywhere.test/');
    await page.waitForFunction(()=>projects.length&&modelList?.length);
    const open=id=>page.evaluate(id=>{const f=findThread(id);return openThread(f.project,f.thread)},id);
    await open(tid);
    await page.waitForFunction(()=>hasSharedSettings()?.model==='one');
    const defaults=()=>page.evaluate(()=>localStorage.getItem('workanywhere-permissions'));
    const before=await defaults();
    await page.click('#cliResumeButton');
    assert.equal(await page.inputValue('#cliResumeCommand'),thread.cli_resume.shared_command);
    await page.click('#cliResumeShared');
    assert.equal(await page.inputValue('#cliResumeCommand'),thread.cli_resume.command);
    await page.click('#cliResumeClose');
    await page.evaluate(()=>openModelMenu('quota'));
    await page.waitForSelector('#modelMenu:visible');
    assert.equal(await page.isVisible('#modelOptions'),false,'shared session hides modelOptions in quota menu');
    await page.keyboard.press('Escape');
    await page.click('#modelButton');
    await page.waitForSelector('#codexSettings[open]');
    assert(await page.isDisabled('#codexSharedFast'));
    await page.selectOption('#codexSharedModel','two');
    assert.equal(await page.inputValue('#codexSharedEffort'),'high');
    await page.selectOption('#codexSharedEffort','xhigh');
    await page.check('#codexSharedFast');
    await page.selectOption('#codexSharedAccess','workspace-write');
    await page.selectOption('#codexSharedApproval','on-request');
    await page.selectOption('#codexSharedReviewer','auto_review');
    assert(await page.evaluate(()=>{const d=document.querySelector('#codexSettings');return d.scrollWidth<=d.clientWidth&&d.getBoundingClientRect().right<=innerWidth}));
    page.once('dialog',d=>d.dismiss());
    await page.click('#codexSettingsSave');
    const status=word=>page.waitForFunction(word=>document.getElementById('codexSettingsStatus').textContent.includes(word),word);
    await status('已取消');
    assert.equal(posts.length,1);
    assert.equal(settings.access,'read-only');
    page.once('dialog',d=>d.accept());
    await page.click('#codexSettingsSave');await status('已同步');
    assert.deepEqual(posts[2].body,{revision:'1',changes:{model:'two',effort:'xhigh',fast:true,access:'workspace-write',approval:'on-request',reviewer:'auto_review'},confirmation:'checked'});
    assert.equal(await defaults(),before);
    assert.match(await page.innerText('#modelButtonLabel'),/two.*xhigh.*Fast.*工作区可写/);
    conflict=true;
    await page.uncheck('#codexSharedFast');await page.click('#codexSettingsSave');await status('终端设置已变化');
    assert.equal(await page.inputValue('#codexSharedEffort'),'high');
    assert.equal(await page.isChecked('#codexSharedFast'),false);
    assert.equal(posts.length,4);
    settings={...settings,revision:'4',access:'read-only'};
    await page.evaluate(()=>pollShared());
    await page.waitForFunction(()=>hasSharedSettings()?.revision==='4');
    assert.equal(await page.inputValue('#codexSharedAccess'),'read-only');
    await page.click('#codexSettingsClose');
    // /permissions opens shared Codex settings dialog when connected to a shared terminal.
    await page.fill('#reply','/permissions');await page.press('#reply','Enter');
    await page.waitForSelector('#codexSettings[open]');
    privateOwner=true;
    await page.evaluate(()=>pollShared());
    await page.waitForSelector('#codexSettingsConnect:visible');
    await page.click('#codexSettingsConnect');
    assert.equal(await page.inputValue('#cliResumeCommand'),thread.cli_resume.shared_command);
    await page.click('#cliResumeClose');
    await page.click('#modelButton');
    await page.waitForSelector('#modelMenu:visible');
    assert.equal(await page.isVisible('#codexSettings'),false);
    assert.equal(await page.isVisible('#cliResumeConnect'),true);
    await page.keyboard.press('Escape');
    await open(other);
    assert.equal(await page.isVisible('#codexSettings'),false);
    assert.match(await page.innerText('#modelButtonLabel'),/^本地 · /);
    // Clicking #modelButton while initial shared-settings probe is still in-flight for a private window
    // waits for the 409 and opens #modelMenu instead of flashing a disabled #codexSettings dialog.
    privateOwner=true;
    await open(tid);
    await page.click('#modelButton');
    await page.waitForSelector('#modelMenu:visible');
    assert.equal(await page.isVisible('#codexSettings'),false);
    await page.keyboard.press('Escape');
    assert(posts.every(p=>p.path.endsWith('/'+tid+'/settings')));
    assert.deepEqual(errors,[]);
  }finally{await page.close()}
}

(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH});
  try{
    for(const [width,desktop] of [[320,false],[390,true],[1280,false]])await check(browser,width,desktop);
    console.log('PASS shared Codex settings, confirmation, stale reads, terminal update and session switch');
  }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exitCode=1});
