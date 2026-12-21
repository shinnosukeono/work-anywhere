const fs=require('fs'),assert=require('assert');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'C:/Program Files/WindowsApps/OpenAI.Codex_26.1120.6357.0_x64__2p2nqsd0c76g0/app/resources/cua_node/bin/node_modules/playwright');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined,headless:true});
 try {
 const page=await browser.newPage({viewport:{width:390,height:844},isMobile:true});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
 let source='# Summary\n\n| Name | First | Second | Third | Fourth |\n| --- | --- | --- | --- | --- |\n| **Bold** | A | B | C | D |\n\n- One\n- Two\n\n```js\nconst test = "<b>literal</b>";\n```\n\n<script>window.xss=1</script>\n\n[x](javascript:alert(1)) [safe](https://example.com)';
 const messages=()=>[{id:'u',role:'user',text:'**literal input**'},{id:'a',role:'assistant',text:source}];
 await page.route('**/*',async route=>{
 const path=new URL(route.request().url()).pathname;
 if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
 if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
 if(path==='/api/codex/projects')return route.fulfill({json:{projects:[{id:'p',name:'Test project',threads:[{id:'11111111-1111-1111-1111-111111111111',title:'Markdown test',status:{type:'idle'}}]}]}});
 if(path.includes('/threads/'))return route.fulfill({json:{messages:messages(),next_cursor:null}});
 return route.fulfill({json:{}});
 });
 await page.goto('http://workanywhere.test/');
 await page.locator('.project summary').click();await page.locator('.project').getByRole('button',{name:'Markdown test',exact:true}).click();
 await page.waitForSelector('.markdown table');
 assert.equal(await page.locator('.markdown th').count(),5);assert.equal(await page.locator('.markdown strong').innerText(),'Bold');
 assert.equal(await page.locator('.markdown li').count(),2);assert.equal(await page.locator('.markdown h1').innerText(),'Summary');
 assert.equal(await page.locator('.markdown pre code').innerText(),'const test = "<b>literal</b>";\n');
 assert.equal(await page.locator('.bubble.user .message-body').innerText(),'**literal input**');
 assert.equal(await page.locator('.markdown script').count(),0);assert.equal(await page.locator('.markdown a').count(),1);
 assert.equal(await page.locator('.markdown a').getAttribute('rel'),'noopener noreferrer');
 assert(await page.evaluate(()=>!window.xss&&document.documentElement.scrollWidth===390));
 assert(await page.locator('.table-scroll').evaluate(e=>e.scrollWidth>e.clientWidth));
 await page.evaluate(()=>{window.savedMessage=document.querySelector('[data-message-id="a"]');document.querySelector('.table-scroll').scrollLeft=90});
 await page.evaluate(()=>loadHistory(false,true));
 assert(await page.evaluate(()=>window.savedMessage===document.querySelector('[data-message-id="a"]')&&document.querySelector('.table-scroll').scrollLeft===90));
 source+='\n\nUpdated reply';await page.evaluate(()=>loadHistory(false,true));
 assert(await page.locator('#messages .markdown').innerText().then(t=>t.includes('Updated reply')));
 assert.equal(await page.locator('#messages .copy-message,#messages .message-actions').count(),0);
 const prompt=page.locator('.bubble.user');
 assert(await prompt.evaluate(node=>{
  const text=node.querySelector('.message-body').getBoundingClientRect(),box=node.getBoundingClientRect();
  return Math.abs((text.left-box.left)-(box.right-text.right))<2;
 }),'prompt has equal padding on both sides with no action column');
 assert.equal(await page.locator('#speechToggle').count(),0);assert.equal(await page.locator('.play-message').count(),0);
 await page.setViewportSize({width:320,height:700});assert(await page.evaluate(()=>document.documentElement.scrollWidth===320));
 source+='\n\n完整路径 `/reports/'+'a'.repeat(100)+'`\n\n```js\n'+'x'.repeat(100)+'\n```\n\n\\[\nScore(s)=\\frac{\\text{未探索操作数}\\times\\text{历史发现率}}{\\text{预计返回耗时}} + \\sum\\limits_{i=1}^n x_i\n\\]\n\n行内 \\(E = mc^2\\) 与 $\\alpha_i + \\beta^2$，价格 $5 到 $10，代码 `$x$`。';
 await page.evaluate(()=>loadHistory(false,true));
 assert(await page.locator('#history').evaluate(e=>e.scrollWidth<=e.clientWidth),'long inline code wraps within the chat');
 assert(await page.locator('.markdown pre').last().evaluate(e=>e.scrollWidth>e.clientWidth),'code blocks scroll independently');
 assert.equal(await page.locator('.markdown .math-block math mfrac').count(),1,'block LaTeX fraction renders as MathML');
 assert.equal(await page.locator('.markdown .math-block math munderover').count(),1,'\\sum\\limits renders with munderover');
 assert.equal(await page.locator('.markdown .math-inline math').count(),2,'inline LaTeX renders as MathML');
 assert(await page.locator('#messages .markdown').innerText().then(t=>t.includes('价格 $5 到 $10')),'currency stays literal');
 assert(await page.locator('.markdown code').evaluateAll(nodes=>nodes.some(n=>n.textContent==='$x$')),'inline code math stays literal');
 assert.deepEqual(errors,[]);
 await page.screenshot({path:require('path').join(require('os').tmpdir(),'workanywhere-markdown.png')});
 console.log('PASS: mobile table scroll, Markdown blocks, literal input, XSS escaping, safe links, unchanged DOM preserved, incremental updates');
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
