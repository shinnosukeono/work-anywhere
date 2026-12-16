'use strict';
// Isolated browser/UI transport fixture, not a native-model acceptance.
const fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l9sAAAAASUVORK5CYII=','base64');
const tid={codex:'11111111-1111-4111-8111-111111111111',claude:'22222222-2222-4222-8222-222222222222'};
const html=fs.readFileSync(path.join(__dirname,'../apps/mobile/index.html'),'utf8');
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
function deferred(){let resolve;const promise=new Promise(done=>resolve=done);return {promise,resolve}}
(async()=>{
 const browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
 try{for(const width of [1280,390]){
  const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage(),errors=[];
  page.setDefaultTimeout(12000);page.on('pageerror',error=>errors.push(error.message));
  const control={user:'alice',failMetadata:false,dropSend:false,hold:null,
   caps:{alpha:{codex:{image_paste:true,file_attachments:true},claude:{image_paste:false,file_attachments:true}},
         beta:{codex:{image_paste:true,file_attachments:true},claude:{image_paste:true,file_attachments:true}}}};
  const posts=[],metadata=[];
  await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
  const listing=machine=>({viewer_user:control.user,machine,machines:[{id:'alpha',label:'Alpha'},{id:'beta',label:'Beta'}],
   provider:'multi',desktop_ui:true,online:true,image_paste:false,file_attachments:false,
   providers:['codex','claude'].map(provider=>({id:provider,name:provider,ready:true,...control.caps[machine][provider]})),
   projects:['codex','claude'].map(provider=>({id:machine+'-'+provider,name:machine+' '+provider,root:'/synthetic/'+machine+'/'+provider,provider,
    threads:[{id:tid[provider],title:machine+' '+provider+' chat',provider,model:'default',status:{type:'idle'},runtime_phase:'idle',updated_at:100}]}))});
  await page.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url()),machine=url.searchParams.get('machine')||'alpha';
   if(url.pathname==='/')return route.fulfill({contentType:'text/html',body:html});
   if(url.pathname==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js')});
   if(url.pathname==='/api/preferences')return route.fulfill({json:{user:control.user,revision:1,settings:{theme:'gemini-light',sendMode:'fast',runningSend:'queued',fastDelivery:'queue'}}});
   if(url.pathname==='/api/codex/projects'){
    const data=listing(machine);
    if(url.searchParams.has('attachment_capabilities')){
     metadata.push(machine);
     if(control.failMetadata)return route.fulfill({status:503,json:{error:'Synthetic metadata read failure'}});
     if(control.hold){const hold=control.hold;control.hold=null;hold.arrived.resolve();await hold.release.promise}
    }
    return route.fulfill({json:data});
   }
   if(url.pathname==='/api/codex/models')return route.fulfill({json:{models:['codex','claude'].map(provider=>({id:'default',name:provider+' test',provider}))}});
   if(req.method()==='POST'&&url.pathname.endsWith('/turns')){
    const body=req.postDataJSON();posts.push({machine,body});
    if(control.dropSend){control.dropSend=false;return route.abort('timedout')}
    if(body.expected_user!==control.user)return route.fulfill({status:409,json:{error:'账号已变化','submitted':false}});
    return route.fulfill({status:202,json:{job_id:String(posts.length).padStart(32,'0'),thread_id:url.pathname.split('/')[4],status:'waiting'}});
   }
   if(url.pathname.startsWith('/api/codex/threads/'))return route.fulfill({json:{messages:[{id:'old-'+machine,role:'assistant',text:'Synthetic old reply'}],next_cursor:null,queued_instructions:[]}});
   if(url.pathname.startsWith('/api/codex/jobs/'))return route.fulfill({json:{status:'waiting'}});
   return route.fulfill({json:{}});
  });
  const open=async(machine,provider)=>{await page.evaluate(async({machine,provider,id})=>{const found=findThread(id,machine,provider);if(!found)throw Error('Missing synthetic target');await openThread(found.project,found.thread)},{machine,provider,id:tid[provider]});await page.waitForFunction(({machine,provider})=>currentMachine===machine&&selectedThread?.provider===provider,{machine,provider})};
  const upload=async files=>{await page.click('#attachmentAdd');assert.equal(await page.locator('#attachmentFile').count(),0);await page.click('#attachmentPhoto');await page.locator('#attachmentPhotoInput').setInputFiles(files);await page.waitForFunction(()=>!pendingUploadReads.size&&composerAttachments().every(item=>item.data))};
  const send=async()=>{await page.click('#send');await page.waitForFunction(()=>!directBusy)};
  const fresh=()=>page.evaluate(()=>attachmentCapabilities.clear());
  const unchanged=async(before,pattern)=>{assert.equal(posts.length,before);const text=await page.locator('#composeError').innerText();assert.match(text,/^未发送/);assert.match(text,pattern);assert(!text.includes('发送状态未确认'));assert.equal(await page.inputValue('#reply'),'Retained draft');assert(await page.locator('#imageAttachments .image-attachment').count())};
  try{
   await page.goto('http://attachment-preflight.test/');
   await page.waitForFunction(()=>accountPreferencesUser==='alice'&&workspaceConfigured&&!projectBusy);
   await page.evaluate(()=>loadProjects());
   await page.waitForFunction(()=>projects.some(p=>p._machine==='beta'));
   await open('alpha','codex');await page.fill('#reply','Mixed upload');
   await upload([{name:'image disguised as file.bin',mimeType:'application/octet-stream',buffer:png},{name:'notes.bin',mimeType:'application/octet-stream',buffer:Buffer.from([0,255,128])}]);
   assert.equal(await page.locator('#attachmentPhotoInput').getAttribute('accept'),null);
   assert.equal(await page.evaluate(()=>composerImages().length),1);assert.equal(await page.evaluate(()=>composerFiles().length),1);
   assert.equal(await page.evaluate(()=>composerImages()[0].type),'image/png');
   await send();assert.equal(posts.length,1);assert.equal(posts[0].machine,'alpha');assert.equal(posts[0].body.expected_user,'alice');
   assert.equal(posts[0].body.images.length,1);assert.equal(posts[0].body.files.length,1);assert.equal(posts[0].body.files[0].data.split(',')[1],'AP+A');
   await open('alpha','claude');await page.fill('#reply','Retained draft');await upload([{name:'image.png',mimeType:'image/png',buffer:png}]);
   let before=posts.length;await send();await unchanged(before,/不支持图片/);
   control.caps.alpha.claude.image_paste=true;await delay(100);assert.equal(posts.length,before,'Capability recovery cannot auto-send');
   await send();assert.equal(posts.length,before+1);assert.equal(posts.at(-1).machine,'alpha');
   await open('beta','codex');await page.fill('#reply','Retained draft');await upload([{name:'image.png',mimeType:'image/png',buffer:png}]);
   delete control.caps.beta.codex.image_paste;await fresh();before=posts.length;await send();await unchanged(before,/尚未确认/);
   control.caps.beta.codex.image_paste=true;control.failMetadata=true;await send();await unchanged(before,/无法确认/);
   control.failMetadata=false;await send();assert.equal(posts.length,before+1);assert.equal(posts.at(-1).machine,'beta');
   await page.fill('#reply','Retained draft');await upload([{name:'image.png',mimeType:'image/png',buffer:png}]);control.dropSend=true;before=posts.length;
   await send();assert.equal(posts.length,before+1);assert.match(await page.locator('#composeError').innerText(),/^发送状态未确认/);assert.equal(await page.inputValue('#reply'),'Retained draft');
   await delay(100);assert.equal(posts.length,before+1,'An uncertain POST must not be automatically replayed');
   await open('alpha','codex');await page.fill('#reply','Retained draft');await upload([{name:'image.png',mimeType:'image/png',buffer:png}]);await fresh();
   const hold={arrived:deferred(),release:deferred()};control.hold=hold;before=posts.length;
   await page.click('#send');await hold.arrived.promise;await open('beta','claude');await page.fill('#reply','Different target draft');hold.release.resolve();await page.waitForFunction(()=>!directBusy);
   assert.equal(posts.length,before,'Late alpha metadata cannot submit to either the old or new target');assert.equal(await page.inputValue('#reply'),'Different target draft');
   assert.deepEqual(errors,[]);
   console.log('PASS',width,'mixed sniffed upload, target-scoped capability recovery, unknown/offline no-send, uncertain POST, late-source response');
  }finally{await context.close()}
 }}finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
