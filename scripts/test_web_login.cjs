// Called by test_web_login.py against real Nginx + API, using synthetic accounts.
const assert=require('assert'),fs=require('fs'),os=require('os'),path=require('path');
const browserType=require(process.env.PLAYWRIGHT_MODULE||'playwright')[process.env.LOGIN_TEST_BROWSER||'chromium'];
const browserOptions={headless:true,...(process.env.LOGIN_TEST_BROWSER!=='webkit'&&process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{})};
const origin=process.env.LOGIN_TEST_ORIGIN,password=process.env.LOGIN_TEST_PASSWORD;
(async()=>{
 const profile=fs.mkdtempSync(path.join(os.tmpdir(),'workanywhere-login-browser-'));
 const launch=()=>browserType.launchPersistentContext(profile,{...browserOptions,ignoreHTTPSErrors:true,viewport:{width:390,height:844}});
 let context;
 try{
 context=await launch();let page=await context.newPage();page.setDefaultTimeout(8000);
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(origin+'/');await page.waitForURL('**/login');
 await page.screenshot({animations:'disabled',path:'/tmp/workanywhere-login-mobile.png'});
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
 assert.equal(await page.locator('#remember').isChecked(),true);
 assert.equal(await page.locator('#password').getAttribute('autocomplete'),'current-password');
 await page.fill('#username','alice');await page.fill('#password','wrong');await page.click('#submit');
 await page.waitForFunction(()=>document.querySelector('#error').textContent.includes('不正确'));
 assert.equal(await page.locator('#submit').isEnabled(),true);
 await page.fill('#password',password);await page.click('#submit');await page.waitForURL(origin+'/');
 await page.waitForSelector('#settingsButton');
 const cookies=await context.cookies();const session=cookies.find(c=>c.name==='__Host-workanywhere-session');
 assert.ok(session&&session.secure&&session.httpOnly&&session.sameSite==='Lax');
 assert.ok(session.expires>Date.now()/1000+29*86400);
 assert.equal(await page.evaluate(()=>document.cookie.includes('workanywhere-session')),false);
 // Close the whole browser; the persisted cookie must restore the workbench.
 await context.close();context=await launch();page=await context.newPage();page.setDefaultTimeout(8000);
 await page.goto(origin+'/');await page.waitForSelector('#settingsButton');assert.equal(page.url(),origin+'/');
 // A shortcut saved while signing in may launch /login instead of /.
 await page.goto(origin+'/login');await page.waitForURL(origin+'/');await page.waitForSelector('#settingsButton');
 await page.evaluate(()=>{localStorage.setItem('workanywhere-swr-test','private account cache');localStorage.setItem('workanywhere-theme','gemini-dark');localStorage.setItem('workanywhere-business-mode','1')});
 await page.click('#settingsButton');await page.waitForSelector('#signOut',{state:'visible'});
 await page.waitForFunction(()=>accountPreferencesUser==='alice');
 await page.screenshot({animations:'disabled',path:'/tmp/workanywhere-login-settings.png'});
 await page.click('#signOut');await page.waitForURL('**/login');
 assert.equal((await context.cookies()).some(c=>c.name==='__Host-workanywhere-session'),false);
 assert.equal(await page.evaluate(()=>localStorage.getItem('workanywhere-swr-test')),null);
 // Theme now belongs to the signed-in account; device presentation is retained.
 assert.equal(await page.evaluate(()=>localStorage.getItem('workanywhere-theme')),null);
 assert.equal(await page.evaluate(()=>localStorage.getItem('workanywhere-business-mode')),'1');
 // Even with old Basic credentials in browser memory, logout stays effective.
 await page.setExtraHTTPHeaders({Authorization:'Basic '+Buffer.from('alice:'+password).toString('base64')});
 await page.goto(origin+'/');await page.waitForURL('**/login');await page.setExtraHTTPHeaders({});
 // Server-side revoked tokens cannot be replayed by another context/device.
 const replay=await browserType.launch(browserOptions);
 try{const c=await replay.newContext({ignoreHTTPSErrors:true});await c.addCookies([session]);const p=await c.newPage();await p.goto(origin+'/');await p.waitForURL('**/login')}finally{await replay.close()}
 // Accounts awaiting a computer binding can also sign out.
 await page.selectOption('#uiLanguage','ja');
 await page.waitForSelector('html[lang=ja]');
 await page.fill('#username','bob');await page.fill('#password',password);await page.click('#submit');await page.waitForURL(origin+'/');
 await page.waitForSelector('html[lang=ja]');
 assert.equal(await page.innerText('#signOut'),'ログアウト');
 await page.click('#signOut');await page.waitForURL('**/login');
 await page.waitForSelector('html[lang=ja]');
 // Private/session-only choice creates no persistent login cookie.
 await page.fill('#username','alice');await page.fill('#password',password);await page.uncheck('#remember');
 await page.click('#submit');await page.waitForURL(origin+'/');
 assert.equal((await context.cookies()).find(c=>c.name==='__Host-workanywhere-session').expires,-1);
 // Expiry while the page is open returns to login when a protected API responds 401.
 await page.waitForFunction(()=>typeof api==='function' && accountPreferencesUser==='alice');
 assert.equal(await page.getAttribute('html','lang'),'ja');
 await context.clearCookies({name:'__Host-workanywhere-session'});
 await page.evaluate(()=>{void api('/api/auth/session').catch(()=>{})}).catch(e=>{if(!e.message.includes('Execution context was destroyed'))throw e});
 await page.waitForURL('**/login');
 await page.setViewportSize({width:1280,height:800});await page.screenshot({animations:'disabled',path:'/tmp/workanywhere-login-desktop.png'});
 await page.setViewportSize({width:320,height:568});
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
 assert.deepEqual(errors,[]);
 console.log(browserType.name()+': mobile form/errors, browser restart, logout, revoked-cookie replay, session-only login, expiry redirect passed');
 }finally{if(context)await context.close();fs.rmSync(profile,{recursive:true,force:true})}
})().catch(e=>{console.error(e);process.exit(1)});
