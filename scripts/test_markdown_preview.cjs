const fs = require('node:fs');
const assert = require('node:assert/strict');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const tid = '11111111-1111-4111-a111-111111111111';
const asset = {id:'a'.repeat(32), name:'README', mime_type:'text/markdown; charset=utf-8', kind:'file', size:800};
const draft = [
  '# 版本发布清单',
  '',
  '本次涉及 **两个客户端**，发布前完成以下检查。',
  '',
  '- [x] 验证设备绑定',
  '- [ ] 检查移动端布局',
  '',
  '| 模块 | 状态 | 负责人 |',
  '| --- | --- | --- |',
  '| 桌面端 | 已完成 | Chen |',
  '| 移动端 | 进行中 | Lin |',
  '',
  '> 发布前请保留上个版本的备份。',
  '',
  '```sh',
  'npm run test',
  '```',
  ''
].join('\n');
const fenced = '````markdown\n'+draft+'````';
const unsafe = '# Test\n\n<script>window.failed=1</script>\n\n![<img src=x>](https://untrusted.invalid/pixel) [local](file:///secret) [remote](https://untrusted.invalid/)';
const plain = '这是普通问题';
const index = fs.readFileSync('apps/mobile/index.html');

async function verify(browser,width){
  const page=await browser.newPage({viewport:{width,height:950},isMobile:width<700,hasTouch:width<700});
  page.setDefaultTimeout(8000);
  const errors=[],unexpected=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{ window.EventSource=class extends EventTarget { close(){} }; });
  const messages=[
    {id:'q',role:'user',text:plain},
    {id:'paste',role:'user',text:'## 计划\n\n- **预览**\n- 保留原文'},
    {id:'a',role:'assistant',text:fenced}
  ];
  await page.route('**/*',route=>{
    const url=new URL(route.request().url()),path=url.pathname;
    if(url.hostname!=='workanywhere.test'){unexpected.push(url.hostname);return route.abort()}
    if(path==='/')return route.fulfill({contentType:'text/html',body:index});
    if(path==='/api/codex/projects')return route.fulfill({json:{provider:'multi',machine:'main',machines:[{id:'main',label:'Mac mini'}],
      providers:[{id:'codex',name:'Codex',ready:true}],projects:[{id:'p',name:'work-anywhere',provider:'codex',
        threads:[{id:tid,title:'发布前检查',status:{type:'idle'},provider:'codex'}]}]}});
    if(path==='/api/codex/models')return route.fulfill({json:{models:[{id:'default',provider:'codex',name:'Codex 默认'}]}});
    if(path==='/api/codex/threads/'+tid)return route.fulfill({json:{messages,next_cursor:null}});
    if(path.endsWith('/file'))return route.fulfill({json:{name:'notes.MD',text:draft+'\n'+unsafe}});
    if(path.endsWith('/attachments/'+asset.id))return route.fulfill({headers:{'Content-Disposition':'attachment; filename=README'},body:draft});
    return route.fulfill({json:{}});
  });
  try{
    await page.goto('http://workanywhere.test/');
    await page.waitForFunction(()=>projects.length);
    await page.evaluate(id=>{const f=findThread(id);return openThread(f.project,f.thread)},tid);
    if(width===320)await page.evaluate(()=>applyTheme('gemini-dark',false));
    const doc=page.locator('#messages .md-document').first();
    await doc.locator('h1').waitFor();
    assert.equal(await doc.locator('h1').innerText(),'版本发布清单');
    assert.equal(await doc.locator('strong').innerText(),'两个客户端');
    assert.equal(await doc.locator('blockquote').count(),1);
    assert.equal(await doc.locator('tbody tr').count(),2);
    assert.equal(await doc.locator('pre code').innerText(),'npm run test\n');
    assert.deepEqual(await doc.locator('.md-task input').evaluateAll(nodes=>nodes.map(n=>[n.disabled,n.checked])),[[true,true],[true,false]]);
    assert(await page.locator('#history').evaluate(el=>el.scrollWidth<=el.clientWidth));
    if(process.env.TEST_SCREENSHOTS){
      const dir=process.env.TEST_SCREENSHOTS;
      fs.mkdirSync(dir,{recursive:true});
      await doc.screenshot({path:dir+'/preview-'+width+'.png',animations:'disabled'});
    }
    await doc.getByRole('button',{name:'查看源码'}).click();
    assert.equal(await doc.locator('pre code').innerText(),draft);
    await page.evaluate(()=>loadHistory(false,true));
    assert.equal(await doc.locator('h1').count(),0);
    assert.equal(await page.locator('[data-message-id=a]').evaluate(el=>el._rawText),fenced);
    await doc.getByRole('button',{name:'查看预览'}).press('Enter');
    assert.equal(await doc.locator('h1').count(),1);
    const paste=page.locator('[data-message-id=paste]');
    assert.equal(await page.locator('[data-message-id=q] .md-toggle').count(),0);
    assert.equal(await paste.locator('.message-body').textContent(),messages[1].text);
    await paste.getByRole('button',{name:'预览 Markdown'}).click();
    assert.equal(await paste.locator('h2').innerText(),'计划');
    // The preview labels and disabled task checkboxes are display-only.
    await page.evaluate(()=>beginForwardSelection());
    await paste.locator('.forward-select').check();
    await page.locator('[data-message-id=a] .forward-select').check();
    assert.deepEqual(await page.evaluate(()=>Array.from(forwardSelection.messages.values(),msg=>msg.text)),[messages[1].text,fenced]);
    await page.evaluate(()=>clearForwardSelection());
    await paste.getByRole('button',{name:'查看原文'}).click();
    assert.equal(await paste.locator('.message-body').textContent(),messages[1].text);

    const pasted=await page.evaluate(text=>{
      const item=document.createElement('div'),body=document.createElement('div');
      item.append(body);renderUserText(body,text);
      const toggle=item.querySelector('button');toggle.click();
      const result=body.querySelector('h1')?.textContent;
      toggle.click();
      return [result,body.textContent===text];
    },fenced);
    assert.deepEqual(pasted,['版本发布清单',true]);
    const stream=await page.evaluate(text=>{
      const body=document.createElement('div');
      renderMarkdownBody(body,'开始\n\n'+text+'\n\n更新',true);
      const panel=body.querySelector('.md-document');
      renderMarkdownBody(body,'开始\n\n'+text+'\n\n更新结束\n\n下一步',true);
      return [panel?.querySelector('h1')?.textContent,panel===body.querySelector('.md-document'),body.querySelectorAll('.md-document').length];
    },fenced);
    assert.deepEqual(stream,['版本发布清单',true,1]);
    const reply='~~~MD\n'+unsafe+'\n~~~\n\n[笔记](notes.MD)';
    const event={id:'live-1',role:'assistant',thread_id:tid,phase:'final_answer'};
    await page.evaluate(e=>handleStreamEvent(e),{...event,op:'snapshot',messages:[{...event,text:'~~~MD\n# Te'}]});
    await page.evaluate(e=>handleStreamEvent(e),{...event,op:'done',text:reply,final_id:'new-id'});
    const last=page.locator('[data-message-id="new-id"]');
    await last.locator('.md-document h1').waitFor();
    assert.equal(await last.locator('.md-document :is(script,img,a[href])').count(),0);
    assert.equal(await last.locator('.md-document').count(),1);
    await last.getByRole('link',{name:'笔记'}).click();
    const file=page.locator('#filePreviewBody');
    await file.locator('h1').first().waitFor();
    assert.equal(await file.locator('.table-scroll').count(),1);
    assert.equal(await file.locator('script,img,a[href]').count(),0);
    await page.locator('#filePreviewMode').click();
    assert.equal(await file.locator('pre').textContent(),draft+'\n'+unsafe);
    await page.locator('#filePreviewMode').click();
    assert.equal(await file.locator('h1').first().innerText(),'版本发布清单');
    await page.locator('#filePreviewClose').click();
    await page.evaluate(asset=>setBubbleAttachments(document.querySelector('[data-message-id=a]'),[asset]),asset);
    await page.getByRole('button',{name:'预览 README'}).click();
    await file.locator('h1').waitFor();
    assert.equal(await file.locator('h1').innerText(),'版本发布清单');
    assert.equal(await page.evaluate(()=>window.failed),undefined);
    assert.deepEqual(unexpected,[]);assert.deepEqual(errors,[]);
  }finally{await page.close()}
}
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH,headless:true});
  try{for(const width of [1280,390,320])await verify(browser,width)}
  finally{await browser.close()}
  console.log('PASS Markdown documents, prompts, original forwarded text, stream completion, file extension and attachment MIME preview, inert resources');
})().catch(error=>{console.error(error);process.exitCode=1});
