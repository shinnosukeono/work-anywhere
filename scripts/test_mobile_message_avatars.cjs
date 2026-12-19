const fs = require('node:fs');
const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const tid = '11111111-1111-4111-8111-111111111111';
const site = 'http://workanywhere.test/';
const asset = {id:'a'.repeat(32),kind:'image',mime_type:'image/png',name:'photo.png'};
const photo = 'apps/mobile/assets/redpanda.png';
const cssImage = locator => locator.evaluate(el => getComputedStyle(el).backgroundImage);

async function check(browser, width) {
  const page = await browser.newPage({viewport:{width,height:width===320?640:850},isMobile:width<700});
  page.setDefaultTimeout(7000);
  const errors = [], posts = [];
  let user = 'alice';
  const profiles=new Map();
  page.on('pageerror',error=>errors.push(error.message));
  await page.addInitScript(()=>{
    window.EventSource=class extends EventTarget{close(){}};
    localStorage.setItem('workanywhere-provider','codex');
  });
  await page.route(/^https?:/,route=>{
    const request=route.request(), path=new URL(request.url()).pathname;
    if(request.method()==='POST')posts.push([path,request.postData()]);
    if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html')});
    if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js')});
    if(path.endsWith('/attachments/'+asset.id))return route.fulfill({path:photo});
    if(path==='/api/preferences/avatar'){
      const data=profiles.get(user)||{user,revision:0,choice:null};
      if(request.method()==='POST'){
        const body=request.postDataJSON();
        assert.equal(body.expected_user,user);
        assert.equal(body.revision,data.revision);
        profiles.set(user,{user,revision:data.revision+1,choice:body.choice});
      }
      return route.fulfill({json:profiles.get(user)||data});
    }
    if(path==='/api/preferences')return route.fulfill({json:{user,revision:1,settings:{
      theme:width===768?'gemini-dark':'gemini-light',sendMode:'fast',runningSend:'queued',fastDelivery:'queue'}}});
    if(path==='/api/codex/models')return route.fulfill({json:{models:[{id:'default',name:'Default',provider:'codex'}]}});
    if(path==='/api/codex/projects')return route.fulfill({json:{
      desktop_ui:width>800,provider:'multi',providers:[{id:'codex',ready:true}],
      projects:[{id:'p',provider:'codex',name:'avatars',root:'/work/avatars',threads:[
        {id:tid,title:'Messages',provider:'codex',status:{type:'idle'},updated_at:Date.now()/1000}]}]}});
    if(path.endsWith('/'+tid))return route.fulfill({json:{messages:[
      {id:'u1',role:'user',text:'first'},
      {id:'a1',role:'assistant',text:'answer'},
      {id:'u2',role:'user',text:'x'.repeat(175),attachments:[asset]}],next_cursor:null}});
    return route.fulfill({json:{}});
  });
  const ready=()=>page.waitForFunction(name=>accountPreferencesUser===name&&!preferenceBusy&&avatarSync?.owner===name&&!avatarSync.busy&&projects.length,user);
  const profile=page.locator('#profileAvatar');
  const selected=()=>page.locator('.avatar-swatch[aria-pressed=true]').getAttribute('data-choice');
  await page.goto(site+'#settings');
  await ready();
  assert.equal(await selected(),'coder');
  assert.equal(await page.locator('.avatar-swatch').count(),8);
  assert(await page.isDisabled('#resetAvatar'));
  const tabs=page.locator('.settings-nav [role=tab]:visible');
  assert.equal(await page.locator('.settings-nav [aria-selected=true]').getAttribute('id'),'tab-general');
  assert(await page.locator('#accountSettings').isVisible());
  assert(!await page.locator('#avatarPresets').isVisible());
  assert(!await page.locator('#moreSettings').evaluate(el=>el.open));
  assert(await page.locator('.settings-nav').evaluate(nav=>nav.scrollWidth<=nav.clientWidth));
  await tabs.first().focus();
  await page.keyboard.press(width<=720?'ArrowRight':'ArrowDown');
  assert(await page.locator('#prefs-models').isVisible());
  assert(await page.locator('#tab-models').evaluate(el=>el===document.activeElement));
  await page.keyboard.press('End');
  assert.equal(await tabs.last().getAttribute('aria-selected'),'true');
  await page.keyboard.press('Home');
  assert.equal(await tabs.first().getAttribute('aria-selected'),'true');
  for(const button of await tabs.all()){
    await button.click();
    const target=await button.getAttribute('aria-controls');
    assert.equal(await button.getAttribute('aria-selected'),'true');
    assert.equal(await page.locator('#settingsDialog [role=tabpanel]:visible').count(),1);
    assert(await page.locator('#'+target).isVisible());
    assert(await page.locator('#'+target).evaluate(el=>{
      const top=el.getBoundingClientRect().top-el.parentNode.getBoundingClientRect().top;
      return top>=-1&&top<=36;
    }),target+' scroll position');
  }
  await page.click('#tab-appearance');
  assert(await page.locator('.settings-body').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  await page.click('[data-choice="tabby"]');
  const tabby=await cssImage(profile);
  assert.match(tabby,/data:image\/svg/);
  assert.equal(await cssImage(page.locator('.avatar-preview .my-avatar')),tabby);
  await ready();await page.evaluate(()=>localStorage.removeItem(avatarKey()));
  await page.reload();await ready();
  assert(await page.locator('#prefs-appearance').isVisible());
  assert.equal(await selected(),'tabby');
  await page.keyboard.press('Escape');
  await page.waitForURL(site);
  await page.evaluate(()=>openThread(projects[0],projects[0].threads[0]));
  await page.waitForSelector('#messages .message-avatar');
  assert.equal(await page.locator('#messages .message-avatar').count(),2);
  assert.equal(await page.locator('.assistant .message-avatar').count(),0);
  await page.waitForFunction(()=>document.querySelector('#messages .message-asset img')?.naturalWidth);
  await page.evaluate(()=>{
    const row=bubble('user','New',$('live'),'live-user',null);
    updateBubble(row,'user','New',null);
  });
  assert.equal(await page.locator('#live .message-avatar').count(),1);
  for(const row of await page.locator('#history .bubble.user').all()){
    const badge=row.locator('.message-avatar');
    assert.equal(await cssImage(badge),tabby);
    assert.match(await badge.getAttribute('aria-label'),/^我发送的消息/);
    const box=await row.boundingBox(), face=await badge.boundingBox();
    assert(face.x>=box.x+box.width+5&&face.x+face.width<=width&&Math.abs(face.y-box.y)<3);
    assert(await row.evaluate(el=>el.querySelector('.message-body').scrollWidth<=el.clientWidth));
  }

  await page.fill('#reply','draft');
  await page.click('#live .message-avatar');
  assert(await page.locator('#prefs-appearance').isVisible());
  await page.waitForURL(site+'#settings');
  const upload=page.locator('#avatarPhoto');
  await upload.setInputFiles({name:'invalid.svg',mimeType:'image/svg+xml',buffer:Buffer.from('<svg/>')});
  assert.match(await page.textContent('#avatarStatus'),/8 MB/);
  assert.equal(await cssImage(profile),tabby);
  await upload.setInputFiles(photo);
  await page.waitForFunction(()=>getComputedStyle(document.querySelector('#profileAvatar')).backgroundImage.includes('data:image/jpeg'));
  const chosen=await cssImage(profile);
  assert.deepEqual(await page.evaluate(async()=>{
    const img=new Image();
    img.src=localStorage.getItem('workanywhere-message-avatar:alice');
    await img.decode();
    return [img.naturalWidth,img.naturalHeight];
  }),[160,160]);
  await page.goBack();
  await page.waitForSelector('#settingsDialog',{state:'hidden'});
  assert.equal(await page.inputValue('#reply'),'draft');
  assert.equal(await cssImage(page.locator('#messages .message-avatar').first()),chosen);
  assert.equal(await cssImage(page.locator('#live .message-avatar')),chosen);
  await page.goForward();
  await page.waitForSelector('#settingsDialog[open]');
  user='bob';await page.reload();await ready();
  assert.equal(await selected(),'coder');
  user='alice';await page.reload();await ready();
  assert.equal(await cssImage(profile),chosen);
  await page.click('#resetAvatar');
  assert.equal(await selected(),'coder');
  assert.equal(await page.evaluate(()=>localStorage.getItem('workanywhere-message-avatar:alice')),null);
  await ready();
  assert.equal(profiles.get('alice').choice,'coder');
  assert(!profiles.has('bob'));
  const updates=posts.filter(([path])=>path==='/api/preferences/avatar').map(([,body])=>JSON.parse(body).choice);
  assert.equal(updates[0],'tabby');
  assert.match(updates[1],/^data:image\/jpeg;base64,/);
  assert(updates[1].length<=90000);
  assert.equal(updates.at(-1),'coder');
  assert(!posts.some(([path,body])=>path!=='/api/preferences/avatar'&&/image\/jpeg|redpanda\.png/.test(body||'')));
  assert.deepEqual(errors,[]);
  await page.close();
}

(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH});
  try{
    for(const width of [390,1280,320,768]){await check(browser,width);console.log('PASS message avatars & settings',width)}
  }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
