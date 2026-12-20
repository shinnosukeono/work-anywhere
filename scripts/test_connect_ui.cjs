// Run against an isolated loopback demo started by scripts/test_connect.py.
const {chromium,webkit}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const cp=require('node:child_process');
const [origin,dir,python,signup,mode]=process.argv.slice(2);
const encrypted=mode==='encrypted';
const passwordOnly=signup==='password';
assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+(?:\/connect)?$/);
const mounted=origin.endsWith('/connect');
const wait=ms=>new Promise(ok=>setTimeout(ok,ms));
(async()=>{
  const browser=process.env.WA_CONNECT_WEBKIT==='1'?await webkit.launch():
    await chromium.launch({executablePath:process.env.CHROME_PATH||undefined});
  const page=await browser.newPage({viewport:{width:1240,height:860}});
  if(passwordOnly)await page.addInitScript(()=>{
    Object.defineProperty(navigator,'userAgentData',{value:{platform:'Windows'}});
  });
  const errors=[];
  const envelopes=[];
  let expectedFailure=false;
  if(encrypted)page.on('request',r=>{
    const path=new URL(r.url()).pathname;
    if(!path.includes('/d/')||!path.includes('/api/'))return;
    if(!/\/api\/e2ee(\/challenge)?$/.test(path)||r.method()!=='POST'||r.url().includes('?')){
      errors.push('unsealed workspace request');
    }
    if(path.endsWith('/e2ee'))envelopes.push(r.postDataBuffer());
  });
  if(mounted)page.on('request',r=>{
    const url=new URL(r.url());
    if(url.protocol!=='blob:'&&url.origin===new URL(origin).origin&&!url.pathname.startsWith('/connect/'))errors.push('outside mount: '+url.pathname);
  });
  page.setDefaultTimeout(12000);
  page.on('pageerror',error=>errors.push(error.message));
  page.on('response',r=>{if(r.status()>=400&&!(expectedFailure&&r.status()===502))errors.push(r.status()+' '+new URL(r.url()).pathname)});
  // A network-mounted home can exceed the Linux Unix-socket path limit.
  const home=fs.mkdtempSync(path.join(dir,'computer-'+'a'.repeat(70)));
  const env={HOME:home,PATH:home+'/bin:/usr/bin:/bin',LANG:'C.UTF-8'};
  const program=home+'/.local/bin/workanywhere-connect';
  const shot=async name=>{
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    await page.screenshot({path:path.join(dir,name+'.png'),fullPage:true});
  };
  let proc;
  try{
    const email=path.basename(home).slice(-10).toLowerCase()+'@example.test';
    await page.goto(origin+'/');
    if(mounted)await page.evaluate(()=>{
      localStorage.setItem('workanywhere-preserved','old');
      localStorage.setItem('wa:00112233445566778899aabb:draft','remove');
    });
    await page.getByRole('link',{name:'创建账户'}).click();
    await page.waitForURL(origin+'/register');
    await page.getByRole('heading',{name:'创建账户'}).waitFor();
    await page.reload();
    await page.getByRole('heading',{name:'创建账户'}).waitFor();
    assert.equal(await page.getAttribute('#password','autocomplete'),'new-password');
    assert.equal(await page.isVisible('#codeField'),!passwordOnly);
    assert.equal(await page.isVisible('#forgot'),!passwordOnly);
    await shot('signup');
    await page.setViewportSize({width:390,height:844});
    await shot('signup-mobile');
    await page.click('#toggle');
    await page.waitForURL(origin+'/login');
    if(passwordOnly){
      await page.locator('#credentials').waitFor();
      assert.equal(await page.isVisible('#forgot'),false);
    }else{
      await page.click('#forgot');
      await page.getByRole('heading',{name:'重置密码'}).waitFor();
    }
    await page.goto(origin+'/register');
    await page.fill('#email',email);
    if(passwordOnly){
      assert.equal(await page.isVisible('#emailCode'),false);
      assert.equal(await page.isVisible('#getCode'),false);
    }else{
      await page.click('#getCode');
      await page.waitForSelector('#codeHint:not(:empty)');
      assert(await page.isDisabled('#getCode'));
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      const row=fs.readFileSync(path.join(dir,'test-mail.txt'),'utf8').split('\n').find(s=>s.startsWith(email+' '));
      await page.fill('#emailCode',row.split(' ')[2]);
    }
    await page.fill('#password','demo_test_password_123');
    await page.click('#submit');
    await page.waitForSelector('#empty');
    assert.equal(await page.textContent('#emailLabel'),email);
    await page.goto(origin+'/register');
    await page.waitForURL(origin+'/');
    await page.click('#logout');
    await page.waitForURL(origin+'/login');
    if(mounted){
      assert.equal(await page.evaluate(()=>localStorage.getItem('workanywhere-preserved')),'old');
      assert.equal(await page.evaluate(()=>localStorage.getItem('wa:00112233445566778899aabb:draft')),null);
    }
    await page.fill('#email',email);
    await page.fill('#password','demo_test_password_123');
    await page.click('#submit');
    await page.setViewportSize({width:1240,height:860});
    await page.click('#add');
    await page.waitForSelector('#copy');
    await shot('install');
    if(passwordOnly)assert.equal(await page.getAttribute('#windowsInstall','aria-pressed'),'true');
    await page.click('#windowsInstall');
    await page.setViewportSize({width:320,height:720});
    await shot('install-windows');
    const powershell=await page.textContent('#command');
    assert(powershell.includes("'"+origin+"/install.ps1'"));
    assert.match(powershell,/ -Pair '[\w-]{43}' -Autostart$/);
    await page.waitForTimeout(1150);
    assert.equal(await page.textContent('#command'),powershell);
    assert(await page.locator('#windowsHint').isVisible());
    assert(await page.locator('#command').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{value:{writeText:async t=>window.lastCopy=t}}));
    await page.click('#copy');
    assert.equal(await page.evaluate(()=>window.lastCopy),powershell);
    await page.click('#unixInstall');
    await page.setViewportSize({width:1240,height:860});
    if(encrypted){
      await page.check('#enableEncryption');
      await page.waitForSelector('#encryptionHint');
    }
    const command=await page.textContent('#command');
    assert(powershell.includes(command.split('--pair=')[1].split(' ')[0]));
    assert((await page.locator('#installStep').textContent()).includes('macOS'));
    assert(command.startsWith('curl -fsS '+origin+'/install.sh | bash -s -- --server '+origin+' --pair='));
    assert.match(command,encrypted?/ --pair=[\w-]{43} --autostart --e2ee$/:/ --pair=[\w-]{43} --autostart$/);
    fs.mkdirSync(home+'/bin');
    if(encrypted)env.PATH=path.dirname(python)+':'+env.PATH;
    else fs.symlinkSync(python,home+'/bin/python3');
    fs.writeFileSync(home+'/bin/claude','#!/bin/sh\nexit 1\n',{mode:0o700});
    fs.mkdirSync(home+'/.claude/projects/example',{recursive:true});
    const sid='9f60bc8c-a427-4dc8-9644-8ca3442ea150';
    const history=home+'/.claude/projects/example/'+sid+'.jsonl';
    fs.writeFileSync(history,JSON.stringify({type:'user',uuid:'test-message',sessionId:sid,entrypoint:'cli',cwd:home,
        timestamp:'2026-10-21T08:00:00Z',message:{role:'user',content:'请继续分析模型训练日志'}})+'\n');
    const sample=Buffer.from('# 下载校验\r\n原始文本\r\n');
    fs.writeFileSync(home+'/示例 报告.md',sample);
    if(encrypted){
      fs.writeFileSync(home+'/private-image.png',Buffer.from(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=','base64'));
    }
    fs.appendFileSync(history,JSON.stringify({type:'assistant',uuid:'reply-file',parentUuid:'test-message',sessionId:sid,entrypoint:'cli',cwd:home,
        timestamp:'2026-10-21T08:00:01Z',message:{role:'assistant',content:[{type:'text',text:'[报告](示例%20报告.md)'}]}})+'\n');
    fs.utimesSync(history,new Date(Date.now()-60000),new Date(Date.now()-60000));
    let terminal='';
    proc=cp.spawn('bash',['-c',command],{cwd:home,env});
    for(const stream of [proc.stdout,proc.stderr])stream.on('data',data=>terminal+=data.toString());
    for(let i=0;i<150&&!/绑定码 +\d{6}/.test(terminal)&&proc.exitCode===null;i++)await wait(100);
    const match=terminal.match(/绑定码 +(\d{6})/);
    if(!match)throw Error('no pairing code '+terminal.slice(-500));
    await page.setViewportSize({width:390,height:844});
    await page.waitForSelector('#pairCode');
    await shot('confirm');
    await page.fill('#pairCode',match[1]);
    await page.click('#confirm');
    await page.waitForSelector('.online a',{timeout:27000});
    await shot('online');
    let secret;
    if(encrypted){
      secret=JSON.parse(fs.readFileSync(home+'/.local/share/workanywhere-connect/device.json')).e2ee;
      assert(!terminal.includes(secret),'the installer must not log pairing secrets');
      assert((await page.locator('.online p').textContent()).includes('端到端加密'));
    }
    await page.click('#openTasks');
    if(encrypted){
      await page.locator('#waPairSecret').waitFor();
      await shot('pair-key');
      assert.equal(envelopes.length,0);
      expectedFailure=true;
      await page.fill('#waPairSecret','A'.repeat(43));
      await page.click('#waPairForm button');
      await page.locator('#waPairStatus:not(:empty)').waitFor();
      expectedFailure=false;
      assert.equal(await page.isVisible('#waLock'),false);
      await page.fill('#waPairSecret',secret);
      await page.check('#waRemember');
      await page.click('#waPairForm button');
      await page.waitForSelector('#waLock');
      assert.equal(await page.evaluate(async()=> (await connectPairing(connectWorkspace.id)).extractable),false);
    }
    await page.waitForFunction(()=>document.getElementById('taskStatus').textContent==='1 / 1 台已同步');
    assert.equal(await page.locator('#activityDialog').evaluate(d=>d.open),true);
    assert.equal(await page.isVisible('#allDevicesTab'),encrypted);
    if(encrypted){
      await page.click('#allDevicesTab');
      await page.waitForSelector('#taskItems .tc-row');
      assert.match(await page.innerText('#taskItems'),/请继续分析模型训练日志/);
    }
    assert.equal(new URL(page.url()).pathname.startsWith(new URL(origin+'/d/').pathname),true);
    await page.goto(origin+'/');
    await page.waitForSelector('.online a');
    const sidebar=encrypted?null:page.waitForResponse(r=>r.url().endsWith('/api/sidebar')&&r.status()===200);
    await page.click('.online a');
    if(sidebar)await (await sidebar).finished();
    if(encrypted){
      await page.waitForSelector('#waLock');
      await page.waitForFunction(()=>eventStream?.readyState===1);
    }
    const project=page.locator('details.project').first();
    await project.waitFor();
    if(!await project.evaluate(el=>el.open))await project.locator('summary .project-name').first().click();
    await page.getByText('请继续分析模型训练日志').first().click();
    await page.locator('#threadTitle').filter({hasText:'请继续分析模型训练日志'}).waitFor();
    await page.waitForTimeout(600);
    await shot('history');
    await page.locator('#messages').getByRole('link',{name:'报告',exact:true}).click();
    await page.locator('#filePreviewBody h1').filter({hasText:'下载校验'}).waitFor();
    const downloading=page.waitForEvent('download');
    await page.click('#filePreviewDownload');
    const saved=await downloading;
    assert.equal(saved.suggestedFilename(),'示例 报告.md');
    assert.deepEqual(fs.readFileSync(await saved.path()),sample);
    await page.click('#filePreviewClose');
    if(encrypted){
      assert(envelopes.length>6);
      for(const frame of envelopes){
        assert(frame&&frame.length>=80);
        for(const needle of [secret,sid,'/api/','请继续分析模型训练日志','示例','下载校验']){
          assert.equal(frame.includes(needle),false,'plaintext found on relay path');
        }
      }
      const image=await page.evaluate(async sid=>{
        const img=new Image();
        const ready=new Promise(resolve=>{
          img.onload=()=>resolve(img.src.startsWith('blob:')&&img.naturalWidth===1);
          img.onerror=()=>resolve(false);
        });
        await waTransport.image(img,location.pathname+'/api/codex/threads/'+sid+'/image?path=private-image.png');
        return ready;
      },sid);
      assert(image,'image should load from a local decrypted blob');
      const rejected=await page.evaluate(async()=>{
        const original=window.fetch;
        const {signal}=new AbortController();
        // The workspace combines the request signal with the lock signal.
        // Follow only this probe through composition, never background SSE.
        const combine=AbortSignal.any,probe=new WeakSet([signal]);
        if(combine)AbortSignal.any=function(signals){
          const merged=combine.call(this,signals);
          if(signals.some(s=>probe.has(s)))probe.add(merged);
          return merged;
        };
        let changed=false;
        window.fetch=async(url,options)=>{
          const response=await original(url,options);
          if(!probe.has(options?.signal)||!url.endsWith('/e2ee'))return response;
          const data=new Uint8Array(await response.arrayBuffer());
          data[data.length-1]^=1;
          changed=true;
          return new Response(data,{headers:response.headers});
        };
        try{await waTransport.request(location.pathname+'/api/codex/projects',{signal});return false}
        catch{return changed}
        finally{window.fetch=original;if(combine)AbortSignal.any=combine}
      });
      assert(rejected,'browser must reject a modified encrypted reply');
      const allowed=await page.evaluate(async()=>{
        try{await waTransport.request('/connect/api/unknown',{method:'POST',body:'private'});return false}
        catch{return true}
      });
      assert(allowed);
    }
    const sender=page.locator('#messages .bubble.user .message-avatar').first();
    await sender.waitFor();
    const before=await sender.evaluate(el=>getComputedStyle(el).backgroundImage);
    await sender.click();
    await page.click('#avatarPresets [data-choice="orbit"]');
    await page.waitForFunction(()=>avatarSync?.revision>0&&!avatarSync.busy&&!avatarSync.pending);
    assert.equal(await page.locator('#avatarStatus').textContent(),'');
    assert.equal((await (await page.request.get(origin+'/api/preferences/avatar')).json()).choice,'orbit');
    assert(!await page.isVisible('[aria-controls="prefs-devices"]'),'hide unavailable hosted controls');
    await shot('profile');
    await page.click('#settingsClose');
    await page.waitForFunction(()=>!location.hash);
    assert.notEqual(await sender.evaluate(el=>getComputedStyle(el).backgroundImage),before);
    if(encrypted){
      await page.click('#back');
      page.once('dialog',dialog=>dialog.accept());
      await page.click('#waLock');
      await page.waitForSelector('#waPairSecret');
      assert.equal(await page.evaluate(()=>connectPairing(location.pathname.split('/').pop())),undefined);
    }
    await page.goto(origin+'/');
    await page.click('.rename');
    await page.fill('#label','研发机');
    await page.click('#save');
    await page.getByText('研发机',{exact:true}).waitFor();
    await page.click('.unlink');
    await page.click('#save');
    await page.waitForSelector('#empty');
    await page.click('#logout');
    await page.waitForURL('**/login');
    assert.deepEqual(errors,[]);
    console.log('browser signup, piped install, pairing, existing session, rename, revoke, logout OK');
  }catch(error){
    console.error('browser errors',errors,'location',new URL(page.url()).pathname);
    await page.screenshot({path:path.join(dir,'error.png')});
    throw error;
  }finally{
    if(proc&&proc.exitCode===null)proc.kill();
    if(fs.existsSync(program))cp.spawnSync(program,['uninstall'],{cwd:home,env,timeout:8000});
    await browser.close();
  }
})().catch(error=>{console.error(error);process.exitCode=1});
