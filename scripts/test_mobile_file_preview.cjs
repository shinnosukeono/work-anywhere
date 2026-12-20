const fs=require('fs'),assert=require('assert');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fixtureFiles={'GOAL.md':'# Synthetic goal\n目标版本：fixture-preview\n','GOAL-PROMPT.md':'# Synthetic prompt\n你是测试夹具\n'};
fixtureFiles['unsafe.md']='# Safe heading\n<script>window.previewPwn=1</script>\n[bad](javascript:alert(1))\n![remote](https://untrusted.invalid/leak.png)\n';
fixtureFiles['code.py']='print("<script>not executable</script>")\n';
function pdfFixture(){
 const nl=String.fromCharCode(10),content='BT /F1 12 Tf 40 90 Td (Synthetic PDF preview) Tj ET';
 const objects=['<< /Type /Catalog /Pages 2 0 R >>','<< /Type /Pages /Kids [3 0 R] /Count 1 >>','<< /Type /Page /Parent 2 0 R /MediaBox [0 0 240 160] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>',['<< /Length '+content.length+' >>','stream',content,'endstream'].join(nl),'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>'];
 let raw='%PDF-1.4'+nl,offsets=[0];for(let i=0;i<objects.length;i++){offsets.push(Buffer.byteLength(raw));raw+=[(i+1)+' 0 obj',objects[i],'endobj',''].join(nl)}const xref=Buffer.byteLength(raw);raw+=['xref','0 6','0000000000 65535 f ',...offsets.slice(1).map(n=>String(n).padStart(10,'0')+' 00000 n '),'trailer','<< /Size 6 /Root 1 0 R >>','startxref',xref,'%%EOF'].join(nl);return Buffer.from(raw);
}
const tid='11111111-1111-1111-1111-111111111111',other='22222222-2222-2222-2222-222222222222';
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH,headless:true});
 try{
  const page=await browser.newPage({viewport:{width:process.env.VISUAL_MOBILE?390:1280,height:process.env.VISUAL_MOBILE?844:900}});page.setDefaultTimeout(5000);const requests=[],errors=[];let hold=null;
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
  let denyDownload=false,delayDownload=null;
  await page.route('**/*',async route=>{
   const url=new URL(route.request().url()),path=url.pathname;
   if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
   if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
   if(path==='/api/codex/projects')return route.fulfill({json:{machine:'win',machines:[{id:'win',label:'Windows'},{id:'other',label:'Other'}],projects:[{id:'p',name:'project',threads:[{id:tid,title:'test',status:{type:'idle'},updated_at:300},{id:other,title:'Other',status:{type:'idle'},updated_at:200}]}]}});
   if(path.endsWith('/pdf'))return route.fulfill({body:pdfFixture(),contentType:'application/pdf',headers:{'Content-Disposition':'inline; filename="sample.pdf"'}});
   if(path.endsWith('/download')){
    if(denyDownload)return route.fulfill({status:403,json:{code:'file_forbidden',error:'此文件不在当前会话项目或已授权的预览目录内'}});
    if(delayDownload)await delayDownload;
    const name=url.searchParams.get('path').split(/[\\/]/).pop();return route.fulfill({body:Buffer.from(fixtureFiles[name]||'office original bytes'),contentType:'application/octet-stream',headers:{'Content-Disposition':'attachment; filename="'+name+'"'}})}
   if(path.endsWith('/file')){
    const target=url.searchParams.get('path');requests.push({target,machine:url.searchParams.get('machine'),path});if(hold){const wait=hold;hold=null;await wait}
    const name=target.split(/[\\/]/).pop();
    const failure={'missing.md':[404,'文件不存在或已移动'],'denied.md':[403,'此文件不允许通过预览读取'],'offline.md':[503,'目标电脑未连接'],'cwd.md':[409,'会话缺少有效的项目工作目录']}[name];
    if(failure)return route.fulfill({status:failure[0],json:{error:failure[1]}});
    const text=fixtureFiles[name];return route.fulfill({json:{name,text,markdown:/\.md$/i.test(name)}});
   }
   if(path==='/api/codex/threads/'+tid){
    const text='[GOAL](E:/projects/upstream-work-anywhere/ignore_docs/GOAL.md) [PROMPT](E:/projects/upstream-work-anywhere/ignore_docs/GOAL-PROMPT.md) '+'[pdf](sample.pdf) [unsafe](unsafe.md) [code](code.py) [office](report.docx) '+['missing','denied','offline','cwd'].map(x=>`[${x}](${x}.md)`).join(' ');
    return route.fulfill({json:{messages:[{id:'a',role:'assistant',text}],next_cursor:null}});
   }
   return route.fulfill({json:{models:[]}});
  });
  await page.goto('http://workanywhere.test/');await page.waitForFunction(()=>projects.length);
  await page.evaluate(tid=>{const f=findThread(tid);return openThread(f.project,f.thread)},tid);
  assert.equal(await page.locator('#messages .wa-file-download').count(),0);
  for(const [label,name] of [['GOAL','GOAL.md'],['PROMPT','GOAL-PROMPT.md']]){
   await page.locator('#messages').getByRole('link',{name:label,exact:true}).click();
   if(!process.env.VISUAL_MOBILE){
    assert.equal(await page.locator('#filePreviewDialog').evaluate(el=>el.matches(':modal')),false,'desktop preview must not block chat with a modal');
    assert.equal(await page.locator('#filePreviewPane').isVisible(),true,'desktop opens the in-page right pane');
   }
   const text=fixtureFiles[name];
   await page.waitForFunction(()=>document.querySelector('#filePreviewBody').textContent!=='正在读取文件…');
   assert.equal(await page.locator('#filePreviewTitle').innerText(),name);
   assert((await page.locator('#filePreviewBody').innerText()).includes(text.split(/\r?\n/).find(x=>x.startsWith('目标版本：')||x.startsWith('你是'))||text.split(/\r?\n/)[1]));
   if(process.env.TEST_SCREENSHOTS&&label==='GOAL'){fs.mkdirSync(process.env.TEST_SCREENSHOTS,{recursive:true});await page.screenshot({path:process.env.TEST_SCREENSHOTS+'/preview-'+(process.env.VISUAL_MOBILE?'mobile':'desktop')+'.png',fullPage:true})}
   assert.equal(requests.at(-1).machine,'win');assert.equal(requests.at(-1).path,`/api/codex/threads/${tid}/file`);
   if(!process.env.VISUAL_MOBILE&&label==='GOAL'){
    const geometry=await page.evaluate(()=>{const shell=document.querySelector('#shell').getBoundingClientRect(),pane=document.querySelector('#filePreviewPane').getBoundingClientRect();return {shellRight:shell.right,paneLeft:pane.left,paneWidth:pane.width,paneRight:pane.right,width:innerWidth}});
    assert(geometry.shellRight<=geometry.paneLeft,'pane has its own width, never covers chat');assert(geometry.paneWidth>=300);assert(Math.abs(geometry.paneRight-geometry.width)<1);
    await page.locator('#reply').fill('draft survives preview');
    await page.click('#filePreviewMode');assert((await page.locator('#filePreviewBody').innerText()).includes('# Synthetic goal'));
    const count=requests.length;await page.click('#filePreviewRefresh');await page.waitForFunction(()=>document.querySelector('#filePreviewBody pre')?.textContent.includes('fixture-preview'));assert.equal(requests.length,count+1);
    await page.click('#filePreviewMode');assert.equal(await page.locator('#filePreviewBody h1').count(),1);
    const width=await page.locator('#filePreviewPane').evaluate(el=>el.getBoundingClientRect().width);
    await page.locator('#filePreviewResizer').focus();await page.keyboard.press('ArrowLeft');assert((await page.locator('#filePreviewPane').evaluate(el=>el.getBoundingClientRect().width))>width);
    const bar=await page.locator('#filePreviewResizer').boundingBox();await page.mouse.move(bar.x+bar.width/2,100);await page.mouse.down();await page.mouse.move(bar.x-40,100);await page.mouse.up();assert((await page.locator('#filePreviewPane').evaluate(el=>el.getBoundingClientRect().width))>width+30);
    await page.click('#filePreviewExpand');assert.equal(await page.locator('#shell').isVisible(),false);await page.click('#filePreviewExpand');assert.equal(await page.locator('#shell').isVisible(),true);
   }
   if(label==='GOAL'){
    assert(await page.isVisible('#filePreviewContent #filePreviewDownload'));
    denyDownload=true;
    await page.click('#filePreviewDownload');
    await page.locator('#filePreviewFeedback').filter({hasText:'预览目录'}).waitFor();
    assert((await page.innerText('#filePreviewBody')).includes('fixture-preview'));
    assert.equal(await page.textContent('#filePreviewDownload'),'重试下载');
    denyDownload=false;
    const download=page.waitForEvent('download');await page.click('#filePreviewDownload');const file=await download;
    assert.equal(file.suggestedFilename(),'GOAL.md');assert.equal(fs.readFileSync(await file.path(),'utf8'),fixtureFiles['GOAL.md']);
   }
   await page.click('#filePreviewClose');
   if(!process.env.VISUAL_MOBILE&&label==='GOAL')assert.equal(await page.locator('#reply').inputValue(),'draft survives preview');
  }
  // A late response must not save a closed file or overwrite the next file's controls.
  let releaseDownload,staleDownloads=0;
  delayDownload=new Promise(resolve=>releaseDownload=resolve);
  const countDownload=()=>staleDownloads++;page.on('download',countDownload);
  await page.locator('#messages').getByRole('link',{name:'GOAL',exact:true}).click();
  const started=page.waitForRequest(req=>new URL(req.url()).pathname.endsWith('/download'));
  await page.click('#filePreviewDownload');await started;
  assert(await page.isDisabled('#filePreviewDownload'));
  await page.click('#filePreviewClose');
  await page.locator('#messages').getByRole('link',{name:'PROMPT',exact:true}).click();
  releaseDownload();delayDownload=null;
  await page.waitForSelector('#filePreviewBody h1');
  assert.equal(await page.textContent('#filePreviewDownload'),'下载原文件');
  assert.equal(await page.textContent('#filePreviewFeedback'),'');
  assert(await page.isEnabled('#filePreviewDownload'));
  await page.click('#filePreviewClose');
  for(const [label,message] of [['missing','文件不存在'],['denied','不允许'],['offline','未连接'],['cwd','有效的项目工作目录']]){
   await page.locator('#messages').getByRole('link',{name:label,exact:true}).click();
   await page.waitForFunction(message=>document.querySelector('#filePreviewBody').textContent.includes(message),message);await page.click('#filePreviewClose');
  }
  await page.locator('#messages').getByRole('link',{name:'pdf',exact:true}).click();await page.locator('#filePreviewBody iframe').waitFor();assert((await page.locator('#filePreviewBody iframe').getAttribute('src')).includes('/pdf?path=sample.pdf'));assert.equal(page.context().pages().length,1,'PDF stays in same tab');await page.click('#filePreviewClose');
  await page.locator('#messages').getByRole('link',{name:'unsafe',exact:true}).click();await page.locator('#filePreviewBody h1').waitFor();
  assert.equal(await page.locator('#filePreviewBody script,#filePreviewBody img,#filePreviewBody a[href]').count(),0);assert.equal(await page.evaluate(()=>window.previewPwn),undefined);
  await page.click('#filePreviewClose');
  await page.locator('#messages').getByRole('link',{name:'code',exact:true}).click();await page.locator('#filePreviewBody pre').waitFor();assert.equal(await page.locator('#filePreviewBody').innerText(),fixtureFiles['code.py']);assert.equal(await page.locator('#filePreviewMode').isVisible(),false);await page.click('#filePreviewClose');
  await page.locator('#messages').getByRole('link',{name:'office',exact:true}).click();await page.getByText('此格式暂不支持可靠的只读预览，请使用“下载原文件”。',{exact:true}).waitFor();await page.click('#filePreviewClose');
  if(!process.env.VISUAL_MOBILE){
   let releaseOld;hold=new Promise(resolve=>releaseOld=resolve);const before=requests.length;
   await page.locator('#messages').getByRole('link',{name:'GOAL',exact:true}).click();
   while(requests.length===before)await page.waitForTimeout(10);
   await page.locator('#messages').getByRole('link',{name:'PROMPT',exact:true}).click();await page.getByText('你是测试夹具',{exact:false}).last().waitFor();
   releaseOld();await page.waitForTimeout(100);assert.equal(await page.locator('#filePreviewTitle').innerText(),'GOAL-PROMPT.md');assert(!(await page.locator('#filePreviewBody').innerText()).includes('fixture-preview'));await page.click('#filePreviewClose');
  }
  let release;hold=new Promise(resolve=>release=resolve);
  const before=requests.length;await page.locator('#messages').getByRole('link',{name:'GOAL',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('#filePreviewBody').textContent==='正在读取文件…');
  for(let i=0;requests.length===before;i++){assert(i<500,'preview request never arrived');await page.waitForTimeout(10)}
  await page.evaluate(other=>{const f=findThread(other);return openThread(f.project,f.thread)},other);
  release();await page.waitForFunction(()=>document.querySelector('#filePreviewBody').textContent.includes('已切换'));
  await page.click('#filePreviewClose');
  const paths=await page.evaluate(()=>['E:/my%20project/%E4%B8%AD%E6%96%87.md','E:\\my project\\中文.md','file:///E:/my%20project/%E4%B8%AD%E6%96%87.md','notes.md#L12'].map(localTextPath));
  assert.deepEqual(paths,['E:/my project/中文.md','E:\\my project\\中文.md','E:/my project/中文.md','notes.md']);
  assert.equal(await page.evaluate(()=>localTextPath('file:///E:/literal%2520.md')),'E:/literal%20.md','file URI is decoded exactly once');
  assert.deepEqual(await page.evaluate(()=>['notes.md#L12-L24','notes.md#L12C3-L24C7','plot.png:12','code.py:12:3'].map(localTextPath)),['notes.md','notes.md','plot.png','code.py']);
  page.off('download',countDownload);assert.equal(staleDownloads,0);
  assert.deepEqual(errors,[]);console.log('PASS file pane/modal boundary, draft, geometry, source/render, refresh, pointer/keyboard resize, fullscreen/restore, exact download, late file response, XSS/code/Office fallback, machine/thread paths and distinct errors (synthetic HTTP)');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
