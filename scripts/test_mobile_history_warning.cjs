// Isolated UI contract; history HTTP failure behavior is covered separately.
const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const tid='11111111-1111-4111-8111-111111111111';
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH});
 try{
  fs.mkdirSync('artifacts/history-warning-ui',{recursive:true});
  for(const width of [390,1280]){
   const page=await browser.newPage({viewport:{width,height:900}});
   page.setDefaultTimeout(7000);
   const errors=[];let warning=true,olderWarning=false,posts=0;
   page.on('pageerror',e=>errors.push(e.message));
   await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','codex')});
   await page.route('**/*',route=>{
    const req=route.request(),path=new URL(req.url()).pathname;
    if(req.method()==='POST')posts++;
    if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
    if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js')});
    if(path.endsWith('/projects'))return route.fulfill({json:{machine:'217',providers:[{id:'codex',ready:true}],projects:[{id:'p',name:'demo',root:'/demo',provider:'codex',threads:[{id:tid,provider:'codex',title:'History recovery',status:{type:'idle'},updated_at:100}]}]}});
    if(path.endsWith('/models'))return route.fulfill({json:{models:[{id:'default',provider:'codex',name:'Codex'}]}});
    if(path.endsWith('/threads/'+tid)){const older=new URL(req.url()).searchParams.has('cursor');return route.fulfill({json:{messages:[{id:older?'old':'a',role:'assistant',text:older?'Older history remains readable':'Original history remains readable'}],next_cursor:older?null:'older-page',...((older?olderWarning:warning)?{attachment_warning:'附件暂不可用；正文已加载。'}:{})}})};
    return route.fulfill({json:{}});
   });
   await page.goto('http://workanywhere.test');
   await page.waitForFunction(()=>!projectBusy&&projects.length);
   const expand=async()=>{const project=page.locator('#projects details.project').first();if(!await project.evaluate(el=>el.open))await project.locator('> summary .project-name').click()};
   await expand();
   await page.locator('button.thread').filter({hasText:'History recovery'}).first().click();
   await page.locator('#historyAttachmentNotice').waitFor({state:'visible'});
   assert((await page.locator('#messages').innerText()).includes('Original history remains readable'));
   await page.screenshot({path:'artifacts/history-warning-ui/warning-'+width+'.png',animations:'disabled'});
   warning=false;await page.reload();
   await page.getByText('Original history remains readable',{exact:true}).waitFor({state:'visible'});
   assert.equal(await page.locator('#historyAttachmentNotice').count(),0);
   olderWarning=true;
   await page.getByRole('button',{name:'加载更早的消息',exact:true}).click();
   await page.locator('#historyAttachmentNotice').waitFor({state:'visible'});
   await page.evaluate(()=>loadHistory(false,true));
   assert.equal(await page.locator('#historyAttachmentNotice').count(),1,'a healthy latest page cannot clear an older page failure');
   assert((await page.locator('#messages').innerText()).includes('Older history remains readable'));
   if(await page.locator('#back').isVisible())await page.locator('#back').click();
   await expand();
   await page.locator('button.thread').filter({hasText:'History recovery'}).first().click();
   await page.getByText('Original history remains readable',{exact:true}).waitFor({state:'visible'});
   assert.equal(await page.locator('#historyAttachmentNotice').count(),0,'reopening resets the warning scope');
   olderWarning=false;await page.reload();
   await page.getByText('Original history remains readable',{exact:true}).waitFor({state:'visible'});
   assert.equal(await page.locator('#historyAttachmentNotice').count(),0);

   assert.equal(posts,0);assert.deepEqual(errors,[]);await page.close();
  }
  console.log('PASS history warning keeps body visible and clears after recovery at 390/1280; no POST');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
