const {chromium,webkit}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const origin=process.argv[2],keys=JSON.parse(fs.readFileSync(0,'utf8'));
assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/);
(async()=>{
  for(const engine of [chromium,webkit]){
    const browser=await engine.launch(engine===chromium?{executablePath:process.env.CHROME_PATH||undefined}:{});
    try{
      const page=await browser.newPage({viewport:{width:390,height:844}});
      page.setDefaultTimeout(12000);
      const problems=[];
      page.on('pageerror',err=>problems.push(err.message));
      page.on('request',req=>{
        const {pathname,search}=new URL(req.url());
        if(pathname.startsWith('/api/codex/')||pathname.includes('/api/sidebar')||
           pathname.includes('/api/preferences')&&!pathname.endsWith('/avatar')||
           search.includes('thread')||search.includes('private-'))problems.push('unsealed path');
        const raw=req.postDataBuffer();
        if(raw&&[...Object.values(keys),'private-','/api/codex','secret-write'].some(v=>raw.includes(v))){
          problems.push('unsealed payload');
        }
      });
      await page.goto(origin+'/');
      await page.waitForURL('**/secure');
      for(const name of ['217','218']){
        await page.getByRole('link',{name:new RegExp(name)}).click();
        await page.waitForSelector('#waPairSecret');
        assert.equal(await page.locator('#waPairTitle').textContent(),'解锁设备 '+name);
        if(name==='218'){
          await page.fill('#waPairSecret',keys['217']);
          await page.click('#waPairForm button');
          await page.waitForSelector('#waPairStatus:not(:empty)');
          assert(!await page.isVisible('#waLock'));
        }
        await page.fill('#waPairSecret',keys[name]);
        await page.check('#waRemember');
        await page.click('#waPairForm button');
        await page.waitForSelector('#waLock');
        await page.waitForFunction(()=>eventStream?.readyState===1);
        const actual=await page.evaluate(async()=>{
          const result=await api('/api/codex/projects');
          const pinned=await api('/api/codex/projects/pin',{method:'POST',body:JSON.stringify({
            project:'secret-write',pinned:true,expected_user:result.device
          })});
          return [result.device,result.projects[0].name,pinned.pinned_projects];
        });
        assert.deepEqual(actual,[name,'private-'+name,['secret-write']]);
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
        assert(!await page.locator('#hostedEncryption').isVisible());
        await page.locator('a[href="/secure"]:visible').click();
        await page.waitForURL('**/secure');
      }
      await page.getByRole('link',{name:/217/}).click();
      await page.waitForSelector('#waLock');
      assert.equal(await page.evaluate(async()=> (await api('/api/codex/projects')).device),'217');
      assert.deepEqual(problems,[]);
      console.log(engine.name(),'217 and 218 paired, isolated, streamed, updated and reopened');
    }finally{await browser.close()}
  }
})().catch(err=>{console.error(err);process.exitCode=1});
