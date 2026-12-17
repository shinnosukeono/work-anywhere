const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const tid='11111111-1111-4111-8111-111111111111',jid='a'.repeat(32);
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH,headless:true});
 try{
  fs.mkdirSync('artifacts/queue-recovery-ui',{recursive:true});
  for(const width of [390,1280]){
   const page=await browser.newPage({viewport:{width,height:900}});page.setDefaultTimeout(8000);
   const errors=[],posts=[];let conflict=true,restored=false,loseResponse=false;
   page.on('pageerror',e=>errors.push(e.message));
   await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','codex')});
   await page.route('**/*',async route=>{
    const req=route.request(),path=new URL(req.url()).pathname;
    if(req.method()==='POST')posts.push({path,body:req.postDataJSON()});
    if(path==='/api/preferences')return route.fulfill({json:{user:'alice',revision:1,initialized:true,settings:{theme:'gemini-light',sendMode:'fast',runningSend:'queued',fastDelivery:'queue'}}});
    if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
    if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js')});
    if(path.endsWith('/projects'))return route.fulfill({json:{machine:'217',providers:[{id:'codex',ready:true}],projects:[{id:'p',name:'demo',provider:'codex',threads:[{id:tid,provider:'codex',title:'Recovery test',status:{type:'idle'},updated_at:100}]}]}});
    if(path.endsWith('/models'))return route.fulfill({json:{models:[{id:'default',provider:'codex',name:'Codex'}]}});
    if(path.endsWith('/threads/'+tid))return route.fulfill({json:{messages:[{id:'answer',role:'assistant',text:'History stays visible'}],queued_instructions:[],next_cursor:null}});
    if(path.endsWith('/recovery'))return route.fulfill({json:{user:'alice',items:[...(!restored?[{id:jid,thread_id:tid,provider:'codex',version:'v1',text:'<unsafe>original body</unsafe>',attachments:[{name:'synthetic.txt'}],can_restore:true}]:[]),{id:'b'.repeat(32),version:'b',text:'already run',attachments:[],can_restore:false,reason:'已执行或执行状态不确定，保留记录，不自动重发'}]}});
    if(path.endsWith('/recovery/'+jid)){
     assert.equal(req.method(),'POST');assert.deepEqual(req.postDataJSON(),{confirmed:true,version:'v1',expected_user:'alice'});
     if(conflict)return route.fulfill({status:409,json:{error:'记录已变化，请重新核对'}});
     restored=true;if(loseResponse)return route.abort('failed');
     return route.fulfill({json:{id:jid,status:'waiting'}});
    }
    return route.fulfill({json:{}});
   });
   const openReview=async()=>{
    if(!await page.getByRole('button',{name:'设置',exact:true}).isVisible())await page.getByRole('button',{name:/返回会话列表/}).click();
    await page.getByRole('button',{name:'设置',exact:true}).click();
    await page.click('#moreSettings summary');
    await page.getByRole('button',{name:'核对保留队列',exact:true}).click();
   };
   await page.goto('http://workanywhere.test');await page.click('.session-list-toggle');await page.locator('button.thread').filter({hasText:'Recovery test'}).first().click();
   await page.getByText('History stays visible',{exact:true}).waitFor();await page.locator('#reply').fill('keep draft');
   await openReview();
   const dialog=page.getByRole('dialog',{name:'核对保留的排队消息'});
   await dialog.getByText('synthetic.txt',{exact:true}).waitFor();
   assert((await dialog.innerText()).includes('<unsafe>original body</unsafe>'));assert.equal(await dialog.locator('unsafe').count(),0);
   const restore=dialog.getByRole('button',{name:'确认恢复排队',exact:true});assert.equal(await restore.count(),1);assert(await restore.isDisabled());
   assert.equal(posts.length,0,'opening and reviewing never dispatches');
   await dialog.getByRole('checkbox').check();await restore.click();await dialog.getByText('记录已变化，请重新核对',{exact:true}).waitFor();
   assert(await restore.isDisabled());assert.equal(posts.length,1);
   conflict=false;await dialog.getByRole('button',{name:'刷新核对',exact:true}).click();await dialog.getByRole('checkbox').waitFor();
   await dialog.getByRole('checkbox').check();await restore.click();await dialog.getByRole('checkbox').waitFor({state:'detached'});
   assert.equal(posts.length,2);assert.equal(posts.filter(p=>p.path.endsWith('/turns')).length,0);
   await page.screenshot({path:'artifacts/queue-recovery-ui/recovered-'+width+'.png',animations:'disabled'});
   await dialog.getByRole('button',{name:'关闭',exact:true}).click();if(!await page.locator('button.thread').first().isVisible())await page.getByRole('button',{name:/返回会话列表/}).click();await page.locator('button.thread').filter({hasText:'Recovery test'}).first().click();assert.equal(await page.locator('#reply').inputValue(),'keep draft');
   await page.reload();await page.getByText('History stays visible',{exact:true}).waitFor();
   await openReview();await dialog.getByText('already run',{exact:true}).waitFor();
   assert.equal(await dialog.getByRole('button',{name:'确认恢复排队',exact:true}).count(),0);assert.equal(posts.length,2);
   // A lost response is never retried automatically; an explicit review reads the authoritative list.
   restored=false;loseResponse=true;await dialog.getByRole('button',{name:'刷新核对',exact:true}).click();await dialog.getByRole('checkbox').waitFor();
   await dialog.getByRole('checkbox').check();await dialog.getByRole('button',{name:'确认恢复排队',exact:true}).click();
   await dialog.getByText('恢复结果尚未确认，请刷新列表核对；不要重新发送消息。',{exact:true}).waitFor();
   assert.equal(posts.length,3);await dialog.getByRole('button',{name:'刷新核对',exact:true}).click();
   await dialog.getByRole('checkbox').waitFor({state:'detached'});assert.equal(posts.length,3);
   await dialog.getByRole('button',{name:'关闭',exact:true}).click();assert.deepEqual(errors,[]);await page.close();
  }
  console.log('PASS recovery review/explicit checkbox/version conflict/single restore/reload/lost response/XSS/draft preservation at390/1280; synthetic HTTP, no model');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
