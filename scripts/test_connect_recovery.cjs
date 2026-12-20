// Actual Connect server and local test mailbox; no real email or model calls.
const {chromium}=require('playwright');
const fs=require('node:fs'),assert=require('node:assert/strict');
const [origin,mail]=process.argv.slice(2);
assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+\/connect$/);
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined});
 try{
  const page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.goto(origin+'/login');
  await page.fill('#email','existing@example.test');
  await page.fill('#password','original test password');
  await page.click('#submit');
  await page.locator('#emailRecovery summary').click();
  await page.fill('#verificationPassword','original test password');
  await page.click('#sendVerification');
  await page.waitForFunction(()=>document.querySelector('#verificationHint').textContent.includes('已发送'));
  assert(await page.locator('#sendVerification').isDisabled());
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  const code=()=>fs.readFileSync(mail,'utf8').trim().split('\n').at(-1).split(' ').at(-1);
  await page.fill('#verificationCode',code());
  await page.click('#confirmVerification');
  await page.locator('#emailRecovery').waitFor({state:'hidden'});
  await page.click('#logout');
  await page.waitForURL(origin+'/login');
  await page.click('#forgot');
  await page.fill('#email','existing@example.test');
  await page.click('#getCode');
  await page.waitForFunction(()=>document.querySelector('#codeHint').textContent.includes('请在 10 分钟内输入验证码'));
  await page.fill('#emailCode',code());
  await page.fill('#password','replacement test password');
  await page.click('#submit');
  await page.waitForURL(origin+'/');
  assert(await page.locator('#emailRecovery').isHidden());
  await page.click('#logout');
  await page.waitForURL(origin+'/login');
  await page.fill('#email','existing@example.test');
  await page.fill('#password','replacement test password');
  await page.click('#submit');
  await page.waitForURL(origin+'/');
  assert.deepEqual(errors,[]);
  console.log('PASS existing account verification, mobile layout, mailbox recovery and new password login');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
