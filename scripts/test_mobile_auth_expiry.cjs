const fs=require('fs'),assert=require('assert');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'C:/Program Files/WindowsApps/OpenAI.Codex_26.1120.6357.0_x64__2p2nqsd0c76g0/app/resources/cua_node/bin/node_modules/playwright');
// When the login expires while the page is open, any 401 sends the page to /login: our Nginx answers with JSON and
// X-WorkAnywhere-Login-Page, the cloud admin's Nginx with its own HTML page, the API itself with JSON alone.
// Other errors, even HTML ones like a 502, stay on the page.
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined,headless:true});
 try{
 const nginxHtml=code=>'<html>\r\n<head><title>'+code+'</title></head>\r\n<body>\r\n<center><h1>'+code+'</h1></center>\r\n<hr><center>nginx/1.24.0 (Ubuntu)</center>\r\n</body>\r\n</html>\r\n';
 const answers={
  ours:{status:401,contentType:'application/json',headers:{'X-WorkAnywhere-Login-Page':'/login'},body:'{"error":"Session expired"}'},
  admin:{status:401,contentType:'text/html',body:nginxHtml('401 Authorization Required')},
  api:{status:401,contentType:'application/json',body:'{"error":"Authentication required"}'},
  gateway:{status:502,contentType:'text/html',body:nginxHtml('502 Bad Gateway')},
 };
 const run=async name=>{
  const context=await browser.newContext({viewport:{width:390,height:844}}),page=await context.newPage();let expired=false,logins=0;
  await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
  await page.route('**/*',async route=>{
   const path=new URL(route.request().url()).pathname;
   if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
   if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
   if(path==='/login'){logins++;return route.fulfill({contentType:'text/html',body:'<!doctype html><title>login</title>'})}
   if(expired&&path.startsWith('/api/'))return route.fulfill(answers[name]);
   if(path==='/api/codex/projects')return route.fulfill({json:{projects:[{id:'p',name:'Project',threads:[]}]}});
   return route.fulfill({json:{}});
  });
  await page.goto('http://workanywhere.test/');await page.waitForSelector('#settingsButton');
  expired=true;
  await page.evaluate(()=>{void api('/api/codex/projects').catch(()=>{})}).catch(e=>{if(!e.message.includes('Execution context was destroyed'))throw e});
  await page.waitForTimeout(500);
  const result={path:new URL(page.url()).pathname,logins};await context.close();return result;
 };
 assert.deepEqual(await run('ours'),{path:'/login',logins:1},'our Nginx: JSON 401 with the login-page header');
 assert.deepEqual(await run('admin'),{path:'/login',logins:1},"the admin's Nginx: an HTML 401 without the header");
 assert.deepEqual(await run('api'),{path:'/login',logins:1},'the API itself: JSON 401 when no user reached it');
 assert.deepEqual(await run('gateway'),{path:'/',logins:0},'a 502 is an error, not a logout');
 console.log('PASS: any 401 returns to /login (our Nginx, the admin\'s Nginx, the API); a 502 stays on the page');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
