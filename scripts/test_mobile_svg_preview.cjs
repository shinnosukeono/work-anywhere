// Real page -> API -> relay -> bridge -> sanitized temporary SVG. No model calls.
const {spawn}=require('node:child_process'),readline=require('node:readline'),assert=require('node:assert/strict'),fs=require('node:fs');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const child=spawn(process.env.PYTHON||'python',['-u','scripts/test_linux_file_access_upgrade.py','--browser-fixture'],{stdio:['pipe','pipe','pipe']});
 let stderr='',browser;child.stderr.on('data',chunk=>stderr+=chunk);const rows=[],pending=[];
 readline.createInterface({input:child.stdout}).on('line',line=>{try{const data=JSON.parse(line);if(pending.length)pending.shift()(data);else rows.push(data)}catch{}});
 const next=()=>rows.length?Promise.resolve(rows.shift()):new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error('fixture timeout: '+stderr.slice(-2000))),20000);pending.push(data=>{clearTimeout(timer);resolve(data)})});
 try{
  const fixture=await next(),origin='http://127.0.0.1:'+fixture.port;
  browser=await chromium.launch({headless:true,...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})});
  for(const width of [1280,390])for(const theme of ['gemini-light','gemini-dark']){
   const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage(),errors=[],external=[],requests=[];
   page.setDefaultTimeout(12000);page.on('pageerror',error=>errors.push(error.message));
   page.on('request',request=>{if(request.url().includes('/vector?'))requests.push(request.url())});
   await context.addCookies([{name:'lab-session',value:fixture.session,domain:'127.0.0.1',path:'/',httpOnly:true,sameSite:'Lax'}]);
   await page.route('**/*',async route=>{if(route.request().url().startsWith(origin+'/'))return route.continue();external.push(route.request().url());await route.abort()});
   try{
    await page.goto(origin);await page.waitForFunction(id=>Boolean(findThread(id)),fixture.thread);
    await page.evaluate(id=>{const target=findThread(id);return openThread(target.project,target.thread)},fixture.thread);
    await page.waitForFunction(()=>{const image=document.querySelector('#messages img[data-local-image-path]');return image?.complete&&image.naturalWidth>0});
    await page.evaluate(theme=>applyTheme(theme,false),theme);
    await page.fill('#reply','Preserve SVG draft');
    for(const label of ['Safe SVG','Untrusted SVG','Table SVG']){
     await page.locator('#messages').getByRole('link',{name:label,exact:true}).click();
     await page.waitForFunction(()=>{const image=document.querySelector('#filePreviewBody img');return image?.complete&&image.naturalWidth>0&&!document.querySelector('#fileImageZoom').hidden});
     assert.equal(await page.locator('#filePreviewBody svg, #filePreviewBody iframe, #filePreviewBody object, #filePreviewBody script').count(),0);
     const initial=await page.locator('#filePreviewBody img').boundingBox();
     await page.getByRole('button',{name:'放大图片',exact:true}).click();
     const enlarged=await page.locator('#filePreviewBody img').boundingBox();assert(enlarged.width>initial.width*1.15,'Zoom must enlarge rendered pixels');
     await page.getByRole('button',{name:'缩小图片',exact:true}).click();
     await page.getByRole('button',{name:'适应窗口',exact:true}).click();
     await page.getByRole('button',{name:'全屏预览',exact:true}).click();
     await page.waitForFunction(()=>document.documentElement.classList.contains('file-preview-full')||document.querySelector('#filePreviewDialog').classList.contains('file-preview-modal-full'));
     if(width===390){const bounds=await page.locator('#filePreviewDialog').boundingBox();assert(bounds.width>=width-2&&bounds.height>=898)}
     assert.equal(await page.locator('#reply').inputValue(),'Preserve SVG draft');
     if(process.env.TEST_SCREENSHOTS){fs.mkdirSync(process.env.TEST_SCREENSHOTS,{recursive:true});await page.screenshot({path:process.env.TEST_SCREENSHOTS+'/svg-'+width+'-'+theme+'-'+label.replaceAll(' ','-')+'.png'})}
     if(label==='Untrusted SVG'){
      const download=page.waitForEvent('download');await page.getByRole('button',{name:'下载原文件',exact:true}).click();const saved=await(await download).path();assert.deepEqual(fs.readFileSync(saved),Buffer.from(fixture.original,'base64'));
     }
     await page.getByRole('button',{name:'关闭文件预览',exact:true}).click();
    }
    await page.reload();await page.waitForFunction(()=>{const img=document.querySelector('#messages img[data-local-image-path]');return img?.complete&&img.naturalWidth>0});
    // Refresh checks persisted history/image access. Text drafts are page-local;
    // their preservation during panel/zoom/fullscreen is asserted above.
    const url=origin+'/api/codex/threads/'+fixture.thread+'/vector?'+new URLSearchParams({machine:'host',path:fixture.malicious});
    const response=await context.request.get(url);assert.equal(response.status(),200);const sanitized=await response.text();
    assert(!sanitized.includes('svg-test.invalid'));assert(!sanitized.includes('<script'));assert(response.headers()['content-security-policy'].includes("sandbox; default-src 'none'"));
    assert(requests.length>=3,'Both inline and file panel must use SVG image transport');const sourceProvider=await page.evaluate(()=>selectedThread.provider);assert(requests.every(url=>new URL(url).searchParams.get('provider')===sourceProvider),'All inline/panel SVG reads bind provider');assert.deepEqual(errors,[]);assert.deepEqual(external,[]);
    console.log('PASS actual SVG HTTP/browser',width,theme,'inline/panel, static isolation, zoom/fit/fullscreen, original-byte download, reload/draft; no external requests/models');
   }catch(error){console.error('SVG DEBUG',await page.locator('#messages').innerText(),await page.locator('#history').innerText(),stderr.slice(-4000));throw error}finally{await context.close()}
  }
 }finally{if(browser)await browser.close();child.stdin.write('{"op":"stop"}\n');child.stdin.end();await new Promise(resolve=>child.on('exit',resolve))}
})().catch(error=>{console.error(error);process.exitCode=1});
