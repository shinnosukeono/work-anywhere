const fs=require('fs'),assert=require('assert');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
// Settings 「内网设备」 (CLI workspaces only): the devices each machine relays, each with its address, its machine and
// whether it is online; adding one sends the name and address to the chosen machine and shows its answer, removing one
// asks first. A relayed device joins the machine switch through the cloud's machine list ("217/130").
(async()=>{
 const browser=await chromium.launch({...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{}),headless:true});
 try{
 const errors=[],posts=[],dialogs=[];
 const providers=[{id:'claude',name:'Claude Code',ready:true},{id:'codex',name:'Codex',ready:true}];
 const machines=[{id:'217',label:'217'},{id:'218',label:'218'},{id:'217/130',label:'130'}];
 const cli={provider:'multi',device:'217',providers,machines,machine:'217',projects:[{id:'p',name:'mat_llm',provider:'claude',root:'/home/u/mat_llm',threads:[]}]};
 const windows={provider:'codex',device:'Windows',projects:[{id:'p1',name:'work',threads:[]}]};
 let listing=cli,projectReads=0,addReply=null,hold=null;
 const relays={'217':[{id:'130',label:'130',online:true,address:'jianguo@10.96.184.130'}],'218':[]};
 const openPage=async(width=1280)=>{
  const page=await browser.newPage({viewport:{width,height:900}});page.setDefaultTimeout(5000);
  page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>{dialogs.push(d.message());void d.accept()});
  await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','claude')});
  await page.route('**/*',async route=>{
   const request=route.request(),url=new URL(request.url()),path=url.pathname,machine=url.searchParams.get('machine')||'217';
   if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
   if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
   if(path==='/api/codex/projects'){projectReads++;return route.fulfill({json:{...listing,machine:listing.machines?machine:undefined}})}
   if(path==='/api/codex/relays'&&request.method()==='GET')return route.fulfill({json:{relays:relays[machine]||[]}});
   if(request.method()==='POST'&&path.startsWith('/api/codex/relays')){
    const body=JSON.parse(request.postData()||'null');posts.push({path,machine,body});
    if(hold){const wait=hold;hold=null;await wait}
    if(path.endsWith('/remove')){relays[machine]=relays[machine].filter(r=>r.id!==path.split('/')[4]);return route.fulfill({json:{relays:relays[machine]}})}
    if(addReply)return route.fulfill(addReply);
    const relay={id:body.label,label:body.label,online:true,address:body.address};relays[machine].push(relay);
    return route.fulfill({json:{relay,relays:relays[machine]}});
   }
   return route.fulfill({json:{}});
  });
  await page.goto('http://workanywhere.test/');await page.waitForFunction(()=>projects.length>0);
  return page;
 };
 const frames=page=>page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
 const rows=page=>page.locator('#relayList li').evaluateAll(items=>items.map(li=>li.innerText.replace(/\s+/g,' ').trim()));

 let page=await openPage();
 assert.deepEqual(await page.locator('#machineSwitch button').allInnerTexts(),['217','218','130'],'a relayed device sits in the machine switch');
 await page.click('#settingsButton');await page.click('#tab-devices');await page.click('#relayTitle');
 await page.waitForFunction(()=>document.querySelectorAll('#relayList li').length>0);
 assert.equal(await page.locator('#relaySettings').isVisible(),true);
 assert.deepEqual(await rows(page),['130 jianguo@10.96.184.130 · 经 217 删除']);
 assert.equal(await page.locator('#relayList li .machine-dot').getAttribute('data-state'),'online');
 assert.deepEqual(await page.locator('#relayVia option').evaluateAll(o=>o.map(x=>[x.value,x.textContent])),[['217','经 217 中转'],['218','经 218 中转']],'only real machines relay');

 // A refusal is shown as the machine said it, and the form keeps what was typed.
 addReply={status:400,json:{error:'免密登录被拒绝：请先把本机的公钥加入 u@h 的 ~/.ssh/authorized_keys'}};
 await page.fill('#relayLabel','131');await page.fill('#relayAddress','u@h');await page.click('#relayAdd');
 await page.waitForFunction(()=>document.querySelector('#relayStatus').textContent.includes('免密登录被拒绝'));
 assert.equal(await page.locator('#relayStatus').getAttribute('data-kind'),'error');
 assert.equal(await page.locator('#relayAddress').inputValue(),'u@h');
 addReply=null;

 // While the machine connects, the button waits; then the list and the machine list are read again.
 let release;hold=new Promise(resolve=>{release=resolve});
 await page.selectOption('#relayVia','218');await page.click('#relayAdd');
 await page.waitForFunction(()=>document.querySelector('#relayAdd').disabled);
 assert.match(await page.locator('#relayStatus').textContent(),/正在连接 u@h/);
 const reads=projectReads;release();
 await page.waitForFunction(()=>document.querySelector('#relayStatus').textContent.startsWith('已添加'));
 assert.deepEqual(posts.at(-1),{path:'/api/codex/relays',machine:'218',body:{label:'131',address:'u@h'}});
 assert.equal(await page.locator('#relayAdd').isDisabled(),false);
 assert.equal(await page.locator('#relayLabel').inputValue(),'','cleared after adding');
 await page.waitForFunction(n=>document.querySelectorAll('#relayList li').length===2,null);
 assert.deepEqual(await rows(page),['130 jianguo@10.96.184.130 · 经 217 删除','131 u@h · 经 218 删除']);
 for(let i=0;i<50&&projectReads===reads;i++)await new Promise(r=>setTimeout(r,20));
 assert(projectReads>reads,'the machine list is read again');

 // Removing asks first.
 await page.locator('#relayList li').filter({hasText:'131'}).locator('button').click();
 await page.waitForFunction(()=>document.querySelectorAll('#relayList li').length===1);
 assert.deepEqual(dialogs,['删除内网设备「131」？']);
 assert.deepEqual(posts.at(-1),{path:'/api/codex/relays/131/remove',machine:'218',body:{}});

 // Phone width: nothing spills out of the dialog.
 await page.setViewportSize({width:390,height:844});await frames(page);
 assert.equal(await page.locator('#settingsDialog').evaluate(d=>d.scrollWidth<=d.clientWidth),true);
 await page.screenshot({path:'/tmp/wa-relay-settings-390.png'});
 await page.close();

 // The Windows desktop workspace has no such section.
 listing=windows;page=await openPage();
 await page.click('#settingsButton');if(await page.locator('#tab-devices').isVisible())await page.click('#tab-devices');await frames(page);
 assert.equal(await page.locator('#relaySettings').isVisible(),false);
 await page.close();

 assert.deepEqual(errors,[]);
 console.log('PASS: 内网设备 list with address, machine and state; add shows refusals, waits, then reloads; remove asks first; machine switch shows the device; none on the desktop workspace');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
