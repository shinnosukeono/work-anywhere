const {chromium,webkit}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const origin=process.argv[2],keys=JSON.parse(fs.readFileSync(0,'utf8'));
assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/);
(async()=>{
  for(const engine of [chromium,webkit]){
    const browser=await engine.launch(engine===chromium?{executablePath:process.env.CHROME_PATH||undefined}:{});
    try{
      const context=await browser.newContext({viewport:{width:390,height:844}});
      const page=await context.newPage();
      page.setDefaultTimeout(12000);
      const problems=[],posted=[];
      page.on('request',req=>{if(req.method()==='POST')posted.push(req.postDataBuffer()||Buffer.alloc(0))});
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
      for(const name of ['217','218','130']){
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
        if(name==='217'){
          await page.click('#taskCenterButton');
          await page.click('#allDevicesTab');
          await page.waitForFunction(()=>document.querySelectorAll('#taskItems .tc-state a').length===2&&document.querySelectorAll('.tc-row').length===1);
          assert.equal(await page.locator('.tc-row').count(),1);
          await page.click('#activityClose');
          await page.click('#settingsButton');
          await page.click('#tab-devices');
          const notices=page.locator('#secureNotice');
          await page.waitForSelector('#secureNotice:enabled');
          assert(!await notices.isChecked());
          await notices.check();
          await page.waitForSelector('#secureNotice:checked:enabled');
          assert.equal(await page.evaluate(async()=> (await api('/api/codex/private-notices')).enabled),true);
          await notices.uncheck();
          await page.waitForSelector('#secureNotice:not(:checked):enabled');
          await page.click('#settingsClose');
          await page.waitForFunction(()=>location.hash!=='#settings');
        }
        await page.locator('a[href="/secure"]:visible').click();
        await page.waitForURL('**/secure');
      }
      await page.getByRole('link',{name:/217/}).click();
      await page.waitForSelector('#waLock');
      assert.equal(await page.evaluate(async()=> (await api('/api/codex/projects')).device),'217');
      await page.click('#taskCenterButton');
      await page.click('#allDevicesTab');
      await page.waitForFunction(()=>document.querySelectorAll('.tc-row').length===3);
      const rows=page.locator('.tc-row');
      assert.deepEqual(await rows.locator('.tc-context').allTextContents().then(a=>a.map(x=>x.slice(0,3))),['130','218','217']);
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      if(process.env.WA_SHOTS)await page.screenshot({path:process.env.WA_SHOTS+'/'+engine.name()+'-tasks.png'});
      await page.fill('#allDevicesSearch','private-130');
      await page.waitForFunction(()=>document.querySelectorAll('.tc-row').length===1);
      await rows.locator('button.tc-open').click();
      await page.waitForFunction(()=>typeof selectedThread!=='undefined'&&selectedThread?.id==='11111111-2222-4333-8444-555555555555');
      assert.equal(await page.evaluate(async()=> (await api('/api/codex/projects')).device),'130');
      assert(!page.url().includes('thread='));
      await page.waitForSelector('#messages .bubble');
      assert.equal(await page.title(),'private-130');
      assert(await page.evaluate(async()=>{
        try{await api('/api/inbox/sealed',{method:'POST',body:JSON.stringify({text:'private-plaintext'})});return false}
        catch{return true}
      }));
      await page.setViewportSize({width:1280,height:850});
      await page.click('#inboxButton');
      assert(!await page.isVisible('#superAgentPanel'));
      await page.click('#inboxClose');
      await page.click('#settingsButton');
      await page.click('#tab-general');
      assert.equal(await page.innerText('#forwardSettingsTitle'),'加密转发');
      await page.click('#forwardSettings');
      await page.waitForSelector('#messages .forward-select');
      await page.setViewportSize({width:390,height:844});
      await page.locator('#messages .forward-select').first().check();
      await page.click('#forwardSelectionNext');
      await page.selectOption('#sealedTo','guest');
      assert.match(await page.innerText('#sealedPreview'),/private-message-130/);
      assert.equal(await page.locator('#sealedSend').isDisabled(),false);
      if(process.env.WA_SHOTS)await page.screenshot({path:process.env.WA_SHOTS+'/'+engine.name()+'-send.png'});
      // Lose the first acknowledgement after the inbox accepted the encrypted copy.
      const attempts=[];
      page.on('request',req=>{
        if(req.method()==='POST'&&req.url()===origin+'/api/inbox/sealed')attempts.push(req.postData());
      });
      await page.click('#sealedSend');
      await page.waitForSelector('#sealedError:not(:empty)');
      await page.click('#sealedSend');
      await page.waitForSelector('#sealedSend',{state:'hidden'});
      await page.waitForFunction(()=>document.querySelector('#sealedTitle').textContent==='已加密发送');
      assert.equal(attempts.length,2);
      assert.equal(attempts[0],attempts[1]);
      await page.waitForSelector('#sealedCode:visible');
      const secret=await page.inputValue('#sealedCode');
      assert.match(secret,/^WA1-[A-Za-z0-9_-]{43}$/);
      assert(!posted.some(raw=>raw.includes(secret.slice(4))));
      assert(!Object.values(keys).includes(secret));
      assert(!posted.some(raw=>raw.includes(secret)));
      assert.equal(await page.innerText('#sealedTitle'),'已加密发送');
      await page.click('#sealedClose');
      await page.waitForFunction(()=>!document.querySelector('#sealedCode').value);
      const guest=await browser.newPage({extraHTTPHeaders:{'X-WorkAnywhere-User':'guest'},viewport:{width:390,height:844}});
      guest.setDefaultTimeout(12000);
      guest.on('pageerror',err=>problems.push(err.message));
      guest.on('request',req=>{if(req.url().includes(secret)||req.postDataBuffer()?.includes(secret))problems.push('reading code exposed')});
      await guest.goto(origin+'/inbox');
      await guest.locator('.inbox-item').first().click();
      await guest.fill('#sealedCode','WA1-'+keys['218']);
      await guest.click('#sealedSend');
      await guest.waitForSelector('#sealedError:not(:empty)');
      assert.equal(await guest.isVisible('#sealedPreview'),false);
      await guest.fill('#sealedCode',secret);
      await guest.click('#sealedSend');
      await guest.waitForSelector('#sealedPreview:visible');
      assert.match(await guest.innerText('#sealedPreview'),/private-message-130/);
      assert.equal(await guest.isVisible('#inboxDispatch'),false);
      await guest.click('#sealedClose');
      await guest.waitForFunction(()=>!document.querySelector('#sealedPreview').textContent);
      await guest.close();
      const saved=await page.evaluate(async()=>{
        const scope=['130','local','claude',selectedThread.id],id='a'.repeat(32);
        await draftAssetStore.put(scope,id,'file',new File(['secret-draft'],'private-name.txt',{type:'text/plain'}));
        const raw=await draftAssetStore.transaction('readonly',(tx,done)=>{
          const data={},key=draftAssetStore.key(scope,id);
          for(const s of ['metadata','bodies']){
            const r=tx.objectStore(s).get(key);
            r.onsuccess=()=>{data[s]=r.result;if(data.metadata&&data.bodies)done(data)};
          }
        });
        const entries=await draftAssetStore.list(scope);
        const result=await draftAssetStore.read(scope,id);
        const text=await result.file.text();
        const volatile=!Object.values(localStorage).concat(Object.values(sessionStorage)).some(
          v=>v.includes('private-message-130')||v.includes('private-130'));
        return [raw.metadata.sealed,raw.metadata.name instanceof Uint8Array,
          raw.bodies instanceof Uint8Array&&!new TextDecoder().decode(raw.bodies).includes(text),
          entries[0].name,text,volatile,(await threadDb())===null];
      });
      assert.deepEqual(saved,[1,true,true,'private-name.txt','secret-draft',true,true]);
      const duplicate=await page.context().newPage();
      duplicate.setDefaultTimeout(10000);
      await duplicate.goto(page.url());
      await duplicate.waitForSelector('#waLock');
      await duplicate.waitForFunction(()=>eventStream?.readyState===1);
      duplicate.once('dialog',d=>d.accept());
      await duplicate.click('#waLock');
      await Promise.all([duplicate.waitForSelector('#waPairSecret'),page.waitForSelector('#waPairSecret')]);
      assert(!await page.isVisible('#messages .bubble'));
      assert.equal(await page.title(),'Work Anywhere');
      assert.equal(await duplicate.title(),'Work Anywhere');
      await duplicate.close();
      await page.fill('#waPairSecret',keys['130']);
      await page.click('#waPairForm button');
      await page.waitForSelector('#waLock');
      assert.equal(await page.evaluate(async()=>{
        const scope=['130','local','claude','11111111-2222-4333-8444-555555555555'];
        return (await draftAssetStore.read(scope,'a'.repeat(32))).file.text();
      }),'secret-draft');
      assert.deepEqual(problems,[]);
      console.log(engine.name(),'217, 218 and 130 paired, isolated, streamed, merged and reopened');
    }finally{await browser.close()}
  }
})().catch(err=>{console.error(err);process.exitCode=1});
