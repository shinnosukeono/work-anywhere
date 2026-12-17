const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const google='https://accounts.google.com/o/oauth2/auth?response_type=code&state=sample&client_id=demo.apps.googleusercontent.com&redirect_uri=https%3A%2F%2Fantigravity.google%2Foauth-callback&code_challenge=demo&code_challenge_method=S256';
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH,headless:true});
 try{
  const page=await browser.newPage({viewport:{width:390,height:844}}),errors=[],actions=[];
  page.setDefaultTimeout(6000);page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
  const machines=[{id:'217',label:'实验室服务器'},{id:'218',label:'训练服务器'},{id:'team',label:'共享机器',shared:true}];
  let mode='normal',approved=false,submitted=false,oldBridge=false,releaseStart,seq=0;
  const accounts=machine=>({providers:{
   codex:approved&&machine==='217'?{state:'ready',identity:'me@example.test',plan:'ChatGPT Plus'}:{state:'signed_out'},
   claude:{state:'signed_out'},gemini:submitted?{state:'ready',identity:'a@example.test'}:{state:'signed_out'}
  }});
  await page.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url()),path=url.pathname,machine=url.searchParams.get('machine')||'217';
   if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
   if(path.includes('markdown-it'))return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
   if(path.endsWith('/projects'))return route.fulfill({json:{provider:'multi',machine,machines,
    providers:['codex','claude','gemini'].map(id=>({id,ready:true})),projects:[]}});
   if(path.endsWith('/usage'))return route.fulfill({json:{accounts:accounts(machine),usageByProvider:{},
     loginProviders:oldBridge?undefined:['codex','gemini']}});
   if(path.endsWith('/account-login')){
    assert.equal(req.method(),'POST');assert(url.searchParams.has('machine'));assert.equal(url.searchParams.size,1);
    const {action,id,provider,code}=req.postDataJSON();
    actions.push([machine,action,provider,id]);
    let result={provider,id};
    if(action==='start'){
     result.id=(++seq).toString(16).padStart(48,'0');result.state='starting';
     if(mode==='delay')await new Promise(resolve=>releaseStart=resolve);
    }else if(action==='cancel')result.state='cancelled';
    else if(action==='submit'){
     assert.equal(provider,'gemini');assert.equal(code,'4/test-once');submitted=true;result.state='success';
    }else{
     assert.equal(action,'status');
     if(mode==='expired')result.state='expired';
     else if(mode==='unsafe')Object.assign(result,{state:'waiting',url:'https://accounts.google.com.evil.test/'});
     else if(provider==='codex'&&approved)result.state='success';
     else Object.assign(result,{state:'waiting'},provider==='codex'?{url:'https://auth.openai.com/codex/device',userCode:'ABCD-EFGH1'}:{url:google});
    }
    return route.fulfill({json:result});
   }
   return route.fulfill({json:{}});
  });
  await page.goto('http://workanywhere.test/');await page.waitForFunction(()=>machines.length===3);
  const sign=provider=>page.locator('#accountRows [data-provider="'+provider+'"] button');
  const shot=async(name,width=390)=>{
   await page.setViewportSize({width,height:width===320?600:844});
   const fit=await page.locator('#accountsDialog').evaluate(d=>d.scrollWidth<=d.clientWidth&&document.documentElement.scrollWidth<=innerWidth);
   assert(fit,'overflow '+name);fs.mkdirSync('artifacts/login',{recursive:true});
   await page.screenshot({path:'artifacts/login/'+name+'.png',animations:'disabled'});
  };
  await page.click('#settingsButton');await page.click('#accountSettings');await sign('codex').waitFor();
  await shot('tools');assert.equal(await sign('claude').count(),0);
  await sign('codex').click();await page.waitForSelector('#cliDeviceCode:visible');
  assert.equal(await page.textContent('#cliDeviceCode'),'ABCD-EFGH1');
  assert.equal(await page.getAttribute('#cliLink','href'),'https://auth.openai.com/codex/device');
  assert.equal(await page.getAttribute('#cliLink','rel'),'noopener noreferrer');
  await shot('codex');await shot('narrow',320);
  approved=true;await page.waitForFunction(()=>document.querySelector('#accountRows').textContent.includes('me@example.test'));
  assert.equal(await page.textContent('#cliDeviceCode'),'');assert.equal(await page.getAttribute('#cliLink','href'),null);
  const count=actions.length;await sign('codex').click();await page.waitForSelector('#cliStart:visible');
  assert.equal(actions.length,count,'must confirm re-login');await page.click('#cliCancel');
  await page.selectOption('#accountMachine','218');await sign('gemini').click();await page.waitForSelector('#cliCode:visible');
  await page.evaluate(()=>document.documentElement.dataset.theme='gemini-dark');
  await shot('google');await shot('desktop',1280);
  await page.fill('#cliCode','https://bad.test/');await page.click('#cliSubmit');
  assert(!actions.some(a=>a[1]==='submit'));
  await page.fill('#cliCode','4/test-once');await page.click('#cliSubmit');
  await page.waitForFunction(()=>document.querySelector('#accountRows').textContent.includes('a@example.test'));
  assert.equal(await page.inputValue('#cliCode'),'');assert.equal(await page.evaluate(()=>currentMachine||machines[0].id),'217');
  assert.equal(actions.filter(a=>a[1]==='submit'&&a[0]==='218').length,1);
  await page.selectOption('#accountMachine','team');await page.waitForSelector('[data-state=signed_out]');
  assert.equal(await page.locator('#accountRows button').count(),0);
  mode='delay';await page.selectOption('#accountMachine','218');await sign('codex').click();
  for(let i=0;!releaseStart&&i<100;i++)await page.waitForTimeout(10);
  await page.selectOption('#accountMachine','217');releaseStart();
  await page.waitForFunction(()=>document.querySelector('#accountRows').textContent.includes('me@example.test'));
  for(let i=0;!actions.some(a=>a[1]==='cancel')&&i<100;i++)await page.waitForTimeout(10);
  assert(actions.some(a=>a[1]==='cancel'&&a[0]==='218'));
  mode='unsafe';await page.selectOption('#accountMachine','218');await sign('codex').click();
  await page.waitForSelector('#cliStart:visible');assert.equal(await page.getAttribute('#cliLink','href'),null);
  mode='expired';await page.click('#cliStart');await page.waitForFunction(()=>document.querySelector('#cliHelp').textContent.includes('过期'));
  await page.click('#cliCancel');oldBridge=true;await page.click('#accountsRefresh');
  await page.waitForFunction(()=>document.querySelector('#accountRows [data-state=signed_out]')&&!document.querySelector('#accountRows button'));
  await page.keyboard.press('Escape');await page.keyboard.press('Escape');
  oldBridge=false;mode='normal';approved=false;
  await page.evaluate(async()=>{
   $('reply').value='unsent draft';$('composerWrap').classList.remove('hidden');
   await loadUsage(true);showUsage('codex');
  });
  await page.locator('#loginNoticeButton').evaluate(button=>{if(button.parentElement.classList.contains('hidden'))throw Error('missing login notice');button.click()});
  await page.waitForSelector('#cliDeviceCode:visible');await page.keyboard.press('Escape');
  await page.waitForFunction(()=>!document.querySelector('#cliDeviceCode').textContent);
  assert.equal(await page.inputValue('#reply'),'unsent draft');
  const storage=await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]));
  assert(!/4\/test-once|ABCD-EFGH1|code_challenge|me@example/.test(storage));
  assert.deepEqual(errors,[]);console.log('PASS: CLI login, readback, device binding, drafts, cancellation, expiry, old/shared devices and untrusted links');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
