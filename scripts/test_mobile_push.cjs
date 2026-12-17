const fs=require('fs'),assert=require('assert');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
// 手机通知 (Settings, CLI workspaces): turning it on asks for permission, registers /sw.js, subscribes with the cloud's
// key and hands the subscription to the cloud; turning it off undoes both. An iPhone outside the Home Screen is told
// how to get there. A tapped notification opens its session, from a fresh page (?thread=) or an open one (a message).
(async()=>{
 const browser=await chromium.launch({...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{}),headless:true});
 try{
 const errors=[],posts=[];
 const one='11111111-1111-1111-1111-111111111111',two='22222222-2222-2222-2222-222222222222';
 const thread=(id,title)=>({id,title,provider:'claude',model:'default',status:{type:'idle'},runtime_phase:'idle',queued_count:0,updated_at:300});
 const cli={provider:'multi',device:'217',providers:[{id:'claude',name:'Claude Code',ready:true}],projects:[{id:'p',name:'work-anywhere',provider:'claude',root:'/w',threads:[thread(one,'第一条'),thread(two,'第二条')]}]};
 const windows={provider:'codex',device:'Windows',projects:[{id:'p1',name:'work',threads:[{...thread(one,'桌面会话'),provider:'codex'}]}]};
 const key='BEl62iUYgUivxIkv69yViEuiBIa-Ib9-SkvMeAtA3LFgDzkrxZJjSgSnfckjBJuBkr3qBUYIHBQFLXYp5Nksh8U';
 let listing=cli;
 const fakePush=`(()=>{
  let subscription=null;const handlers=[];
  const pushManager={getSubscription:async()=>subscription,subscribe:async options=>{window.__subscribeKey=options.applicationServerKey.length;window.__visibleOnly=options.userVisibleOnly;
   subscription={endpoint:'https://fcm.googleapis.com/fcm/send/abc',toJSON(){return {endpoint:this.endpoint,keys:{p256dh:'BPk',auth:'xyz'}}},unsubscribe:async()=>{subscription=null;return true}};return subscription}};
  const registration={pushManager};let registered=false;
  window.PushManager=function(){};
  window.Notification={permission:'default',requestPermission:async()=>{window.Notification.permission='granted';return 'granted'}};
  Object.defineProperty(navigator,'serviceWorker',{configurable:true,value:{register:async(url,options)=>{window.__registered=[url,options.scope];registered=true;return registration},
   ready:Promise.resolve(registration),getRegistration:async()=>registered?registration:undefined,addEventListener:(type,handler)=>{if(type==='message')handlers.push(handler)}}});
  window.__workerMessage=data=>handlers.forEach(handler=>handler({data}));
 })()`;
 const openPage=async({push=true,userAgent,url='/'}={})=>{
  const context=await browser.newContext({viewport:{width:390,height:844},...(userAgent?{userAgent}:{})});
  const page=await context.newPage();page.setDefaultTimeout(5000);page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','claude')});
  if(push)await page.addInitScript(fakePush);
  await page.route('**/*',async route=>{
   const request=route.request(),path=new URL(request.url()).pathname;
   if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
   if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
   if(path==='/api/codex/projects')return route.fulfill({json:listing});
   if(path==='/api/push/key')return route.fulfill({json:{publicKey:key}});
   if(request.method()==='POST'){posts.push({path,body:JSON.parse(request.postData()||'null')});return route.fulfill({json:{ok:true}})}
   if(path.startsWith('/api/codex/threads/'))return route.fulfill({json:{messages:[{id:'a1',role:'assistant',text:'回复'}],next_cursor:null}});
   return route.fulfill({json:{}});
  });
  await page.goto('http://workanywhere.test'+url);await page.waitForFunction(()=>projects.length>0);
  return page;
 };
 const settings=async page=>{if(await page.locator('#back').isVisible())await page.click('#back');await page.click('#settingsButton');await page.click('#tab-devices');await page.waitForFunction(()=>document.querySelector('#pushStatus').textContent!=='');};
 const state=page=>page.evaluate(()=>({status:document.querySelector('#pushStatus').textContent,button:document.querySelector('#pushToggle').hidden?null:document.querySelector('#pushToggle').textContent}));

 let page=await openPage();
 await settings(page);
 assert.deepEqual(await state(page),{status:'未开启',button:'开启通知'});
 await page.click('#pushToggle');
 await page.waitForFunction(()=>document.querySelector('#pushToggle').textContent==='关闭通知');
 assert.deepEqual(await state(page),{status:'已开启：等你批准、任务结束时通知这台设备',button:'关闭通知'});
 assert.deepEqual(await page.evaluate(()=>[window.__registered,window.__subscribeKey,window.__visibleOnly]),[['/sw.js','/'],65,true],'registers the worker and subscribes with the 65-byte key');
 assert.deepEqual(posts.at(-1),{path:'/api/push/subscribe',body:{subscription:{endpoint:'https://fcm.googleapis.com/fcm/send/abc',keys:{p256dh:'BPk',auth:'xyz'}}}});
 await page.screenshot({path:'/tmp/wa-push-settings-390.png'});
 await page.click('#pushToggle');
 await page.waitForFunction(()=>document.querySelector('#pushToggle').textContent==='开启通知');
 assert.deepEqual(posts.at(-1),{path:'/api/push/unsubscribe',body:{endpoint:'https://fcm.googleapis.com/fcm/send/abc'}});
 await page.click('#settingsClose');
 // A message from the worker (an open page) opens the tapped session.
 await page.evaluate(id=>window.__workerMessage({type:'open-thread',thread:id,machine:''}),two);
 await page.waitForFunction(id=>selectedThread?.id===id,two);
 await page.context().close();

 // A fresh page from a tapped notification opens the session and drops the query.
 page=await openPage({url:'/?thread='+one+'&machine='});
 await page.waitForFunction(id=>selectedThread?.id===id,one);
 assert.equal(new URL(page.url()).search,'','the address is clean again');
 await page.context().close();

 // An iPhone in Safari (no push outside the Home Screen) is told what to do.
 page=await openPage({push:false,userAgent:'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1'});
 await settings(page);
 assert.deepEqual(await state(page),{status:'iPhone 需要先在 Safari 里点「分享 → 添加到主屏幕」，再从主屏幕打开 Work Anywhere 开启通知',button:null});
 await page.context().close();

 // The manifest is linked with credentials, so a signed-in page can be added to the Home Screen.
 page=await openPage({push:false});
 assert.equal(await page.locator('link[rel="manifest"]').getAttribute('crossorigin'),'use-credentials');
 await page.context().close();

 // The desktop workspace has no such setting.
 listing=windows;page=await openPage();
 await page.click('#settingsButton');if(await page.locator('#tab-devices').isVisible())await page.click('#tab-devices');
 assert.equal(await page.locator('#pushSettings').isVisible(),false);
 await page.context().close();

 assert.deepEqual(errors,[]);
 console.log('PASS: 手机通知 on/off (permission, worker, subscription to the cloud), iPhone Home Screen hint, open from a notification (message and ?thread=), manifest, none on the desktop workspace');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
