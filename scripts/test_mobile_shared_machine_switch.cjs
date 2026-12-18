const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const shared='team-share001',machines=[
 {id:'217',label:'开发机'},{id:'218',label:'训练机'},
 {id:shared,label:'协作端 · 团队共享',shared:true,providers:['gemini']}
];
const providers=['codex','gemini','claude'];
const pid='aaaaaaaa-0000-4000-8000-000000000001';
function catalog(machine,desktop){
 const guest=machine===shared;
 return {provider:'multi',machine,machines,shared:guest,desktop_ui:guest||desktop,device:machine,
  can_create_team_project:guest,
  providers:providers.map(id=>({id,ready:!guest||id==='gemini'})),
  projects:guest?[{id:pid,name:'团队工作区',root:'',provider:'gemini',threads:[]}]:
    providers.map(provider=>({id:machine+provider,provider,name:'项目 '+machine,root:'/work/'+machine,threads:[]}))};
}
(async()=>{
 const browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
 try{
 for(const [width,legacy,desktop,cache] of [
  [1280,false,false],[390,false,false],[390,true,false],[1280,true,true],
  [1440,false,false,'unmarked'],[390,true,false,'saved-multi'],[1280,false,false,'merged-boot'],
  [1280,false,false,'missing-current'],[1280,false,true,'desktop-boot']
 ]){
  const page=await browser.newPage({viewport:{width,height:850},isMobile:width<700});
  page.setDefaultTimeout(7000);
  const errors=[],posts=[],wrongReads=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(({machines,shared,legacy,cache,guest})=>{
   window.EventSource=class extends EventTarget{close(){}};
   if(sessionStorage.getItem('seeded'))return;
   sessionStorage.setItem('seeded','1');
   localStorage.setItem('workanywhere-machine',legacy?shared:'217');
   // A pre-fix reload on a shared desktop with large own catalogs (not cached).
   if(legacy)localStorage.setItem('workanywhere-desktop-ui','1');
   localStorage.setItem('workanywhere-machines',JSON.stringify(machines));
   localStorage.setItem('workanywhere-workspace-provider','multi');
   localStorage.setItem('workanywhere-provider','codex');
   if(!legacy){
    localStorage.setItem('workanywhere-cli-providers-mode','multi');
    localStorage.setItem('workanywhere-cli-providers','["codex","claude"]');
   }
   if(cache==='unmarked'){
    // The guest's cached desktop catalog can predate the shared flag.
    delete guest.shared;
    localStorage.setItem('workanywhere-swr-projects:'+shared,JSON.stringify(guest));
   }
   if(cache&&cache!=='unmarked'){
    localStorage.setItem('workanywhere-desktop-ui','1');
    localStorage.setItem('workanywhere-device-mode','multi');
   }
   if(innerWidth<700||cache){
    const selected=cache==='missing-current'?['218']:cache==='desktop-boot'?['217','218',shared]:['217','218'];
    localStorage.setItem('workanywhere-selected-machines',JSON.stringify(selected));
   }
  },{machines,shared,legacy,cache,guest:catalog(shared,false)});
  const checkRouting=cache==='merged-boot'||cache==='missing-current';
  await page.route('**/*',async route=>{
   const req=route.request(),u=new URL(req.url()),path=u.pathname,machine=u.searchParams.get('machine')||'217';
   if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html')});
   if(path==='/api/codex/projects'){
    const result=catalog(machine,desktop);
    if(checkRouting&&machine!==shared)result.projects[0].threads.push({
     id:'thread-'+machine,title:'Running '+machine,provider:'codex',updated_at:10,status:{type:'active'}
    });
    return route.fulfill({json:result});
   }
   if(path.startsWith('/api/codex/threads/thread-')){
    if(!path.endsWith('thread-'+machine))wrongReads.push([path,machine]);
    return route.fulfill({json:{messages:[],next_cursor:null}});
   }
   if(path==='/api/codex/models')return route.fulfill({json:{models:providers.map(provider=>({id:'default',provider,name:'默认'}))}});
   if(path.startsWith('/api/codex/projects/')&&req.method()==='POST'){
    posts.push([machine,path,req.postDataJSON().text]);
    return route.fulfill({status:202,json:{job_id:'1'.repeat(32),thread_id:'aaaaaaaa-0000-4000-8000-000000000002',status:'waiting'}});
   }
   return route.fulfill({json:{}});
  });
  const pick=async id=>{
   await page.locator('#machineSwitch [data-machine="'+id+'"]').click();
   await page.waitForFunction(()=>!projectBusy&&connectionState==='online');
  };
  const state=()=>page.evaluate(()=>({current:currentMachine,
   machines:[...document.querySelectorAll('#machineSwitch [aria-pressed=true]')].map(b=>b.dataset.machine),
   tools:[...document.querySelectorAll('#providerSwitch [aria-pressed=true]')].map(b=>b.dataset.provider),
   folders:[...document.querySelectorAll('#projects .project-name')].map(b=>b.textContent)}));
  const expected={current:shared,machines:[shared],tools:['gemini'],folders:['团队工作区']};
  await page.goto('http://workanywhere.test/');await page.waitForSelector('#projects .project');
  if(desktop){
   await page.waitForFunction(()=>!projectBusy&&projects.length===7);
   assert.deepEqual((await state()).machines,['217','218',shared],'native desktop still aggregates selected machines');
   assert.deepEqual(errors,[]);await page.close();console.log('PASS native desktop with a share',{cache});continue;
  }
  if(checkRouting){
   await page.waitForFunction(()=>!projectBusy&&!prefetchActive);
   assert.deepEqual(wrongReads,[],'history requests must use the originating CLI device');
   assert.deepEqual((await state()).folders,['项目 217']);
  }
  if(!legacy)await pick(shared);
  assert.deepEqual(await state(),expected,'only the incoming share should be selected');
  await page.waitForFunction(()=>!projectBusy);
  await page.evaluate(()=>loadProjects(true));
  assert.deepEqual(await state(),expected,'polling keeps the guest device isolated');
  await page.reload();await page.waitForSelector('#projects .project');
  await page.waitForFunction(()=>!projectBusy&&connectionState==='online');
  assert.deepEqual(await state(),expected,'reload keeps the guest device isolated');
  await pick('218');
  assert.deepEqual(await state(),{current:'218',machines:['218'],tools:legacy?['codex']:['codex','claude'],folders:['项目 218']});
  await pick(shared);assert.deepEqual(await state(),expected);
  await page.click('#newButton');
  assert.equal(await page.locator('#newTool button').count(),1);
  assert.equal(await page.locator('#newTool [aria-pressed=true]').getAttribute('data-provider'),'gemini');
  await page.fill('#newTask','测试团队会话');await page.click('#newReview');
  if(await page.locator('#confirmDialog[open]').isVisible())await page.click('#confirmSend');
  await page.waitForFunction(()=>!document.querySelector('#newDialog').open);
  assert.deepEqual(posts,[[shared,'/api/codex/projects/'+pid+'/threads','测试团队会话']]);
  assert.deepEqual(errors,[]);
  await page.close();console.log('PASS mixed CLI and shared desktop',width,{legacy,cache});
 }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
