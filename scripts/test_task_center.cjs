// Playwright fixture for the hosted workspace and mounted Connect, with identical IDs on different devices.
const fs=require('node:fs'),assert=require('node:assert/strict'),cp=require('node:child_process');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const id=n=>'00000000-0000-4000-9000-'+String(n).padStart(12,'0');
const now=Math.floor(Date.now()/1000);
const thread=(n,title,props={})=>({id:id(n),title,model:'default',status:{type:'idle'},updated_at:now-100,...props});
const running={status:{type:'active'},runtime_phase:'running'};
const approval={approvals_pending:1,approval_at:now-540,task:{approval_title:'允许覆盖上一版评测报告吗？'}};
const providers=['claude','codex'].map(id=>({id,ready:true}));
const machines=[{id:'217',label:'217'},{id:'218',label:'Mac mini'},{id:'130',label:'130'}];
const devices=machines.map((m,i)=>({...m,id:String(i+1).repeat(24),online:i!==2,seen:now-600}));
const data=[
  [{id:'p1',name:'mat_llm',provider:'codex',threads:[
    thread(1,'更新材料模型评测报告',{...running,...approval,queued_count:1}),
    thread(2,'收集训练数据',{...running,task:{started_at:now-1520},goal:{status:'active',objective:'收集 1000 条合格数据'}}),
    thread(3,'生成论文摘要',{task:{started_at:now-950,ended_at:now-80,outcome:'completed',reply:'已整理 12 篇论文，摘要和原文链接已保存到本周报告。'}}),
    thread(4,'昨天的记录',{updated_at:now-99999}),
    thread(5,'已归档的闲置会话',{archived:true})
  ]}],
  [{id:'p2',name:'work-anywhere',provider:'claude',threads:[
    thread(1,'检查手机端的文件下载',{runtime_phase:'waiting',queued_count:1,status:{type:'active'},task:{queued_at:now-70}}),
    thread(6,'导出训练日志',{task:{ended_at:now-90,outcome:'failed'}}),
    thread(7,'预览周报',{updated_at:now-500}),
  ]},{id:'p3',name:'MATARIA-Gym',provider:'codex',threads:[
    thread(8,'复查评测样本',{goal:{status:'blocked',objective:'确认数据范围后继续复查',updated_at:now-60}})
  ]}]
];
async function test(browser,connected){
  const page=await browser.newPage({viewport:{width:390,height:844},isMobile:true});
  page.setDefaultTimeout(6000);
  const errors=[],posts=[],history=[];
  let resolved=false,revoked=false,slow=false,release;
  const gate=new Promise(resolve=>release=resolve);
  const base=connected?'/connect':'';
  const html=connected?cp.execFileSync(process.env.PYTHON||'python3',['-c',
    'import sys;sys.path.insert(0,"scripts");import build_connect;print(build_connect.workbench())'],
    {encoding:'utf-8',maxBuffer:8*1024*1024}).replaceAll('__WA_BASE__',base):fs.readFileSync('apps/mobile/index.html','utf8');
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
  await page.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url()),path=url.pathname;
    if(connected&&!path.startsWith(base+'/'))errors.push('escaped mount: '+path);
    if(req.method()!=='GET')posts.push(path);
    const dest=path.match(/\/d\/([a-f0-9]{24})/);
    const idx=connected?devices.findIndex(d=>d.id===dest?.[1]):machines.findIndex(m=>m.id===(url.searchParams.get('machine')||'217'));
    if(req.isNavigationRequest())return route.fulfill({contentType:'text/html',body:html.replaceAll('__WA_DEVICE_ID__',dest?.[1]||'')});
    if(path.endsWith('/api/devices'))return route.fulfill({json:{devices:revoked?[devices[0]]:devices}});
    if(path.endsWith('/api/codex/projects')){
      if(idx>1){
        if(connected)errors.push('offline device request');
        return route.fulfill({status:503,json:{online:false}});
      }
      if(slow&&idx===1&&url.searchParams.has('tasks'))await gate;
      const projects=structuredClone(data[idx]);
      if(resolved&&idx===0)projects[0].threads[0].approvals_pending=0;
      return route.fulfill({json:{projects,providers,provider:'multi',device:machines[idx].label,
        machines:connected?[{id:'local',label:machines[idx].label}]:machines,machine:connected?'local':machines[idx].id}});
    }
    if(/\/threads\/[\da-f-]{36}$/.test(path)){
      history.push([idx,path.split('/').pop()]);
      return route.fulfill({json:{messages:[{role:'assistant',id:'last',text:'<img src=x onerror=alert(1)> 最新回复'}]}});
    }
    if(path.endsWith('markdown-it.min.js'))return route.fulfill({contentType:'text/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
    if(path.endsWith('.js'))return route.fulfill({contentType:'text/javascript',body:''});
    return route.fulfill({json:{}});
  });
  try{
    await page.goto('http://workanywhere.test'+(connected?base+'/d/'+devices[0].id+'#tasks':'/'));
    if(!connected){await page.waitForFunction(()=>machines.length===3);await page.click('#taskCenterButton')}
    const ready=()=>page.waitForFunction(()=>document.getElementById('taskStatus').textContent.startsWith('2 / 3 台已同步')&&!document.getElementById('taskRefresh').disabled);
    await ready();
    assert.equal(await page.locator('#taskCount').innerText(),'2');
    const group=kind=>page.locator('.tc-group[data-kind="'+kind+'"] .tc-open');
    assert.deepEqual(await group('attention').locator('.tc-label').allTextContents(),['待审批','已阻塞']);
    assert.deepEqual((await group('running').locator('.tc-label').allTextContents()).sort(),['排队中','运行中'].sort());
    assert.equal(await group('ended').count(),2);
    assert.equal(await group('recent').count(),1);
    assert.equal(await page.locator('.tc-row').count(),7);
    const content=await page.innerText('#taskItems');
    assert.match(content,/收集 1000 条合格数据/);assert.match(content,/已运行 25 分钟/);
    assert.match(content,/已整理 12 篇论文/);assert.doesNotMatch(content,/%|昨天的记录|已归档的闲置/);
    assert.match(content,/130 · 离线/);
    assert.equal(history.length,0);
    if(!connected){
      fs.mkdirSync('artifacts',{recursive:true});
      for(const [width,height,theme] of [[390,844,'gemini-light'],[320,640,'gemini-dark'],[1280,840,'gemini-light']]){
        await page.setViewportSize({width,height});
        await page.evaluate(t=>document.documentElement.dataset.theme=t,theme);
        assert(await page.evaluate(()=>['activityDialog','taskItems'].every(id=>{
          const el=document.getElementById(id),b=el.getBoundingClientRect();
          return el.scrollWidth<=el.clientWidth+1&&b.x>=0&&b.right<=innerWidth+1&&b.bottom<=innerHeight+1;
        })));
        await page.waitForTimeout(350);
        await page.screenshot({path:'artifacts/task-center-'+width+'.png'});
      }
    }
    await page.selectOption('#taskFilter',connected?devices[1].id:'218');
    assert.equal(await page.locator('.tc-row').count(),4);
    await page.click('.tc-preview');await page.waitForSelector('.tc-excerpt');
    assert.match(await page.innerText('.tc-excerpt'),/最新回复/);
    assert.equal(await page.locator('.tc-excerpt img').count(),0);
    assert.deepEqual(history,[[1,id(7)]]);
    await page.selectOption('#taskFilter','');
    resolved=true;await page.click('#taskRefresh');await ready();
    assert.equal(await group('attention').count(),1);
    assert.doesNotMatch(await page.innerText('#taskItems'),/允许覆盖/);
    if(connected){
      revoked=true;await page.click('#taskRefresh');
      await page.waitForFunction(()=>document.getElementById('taskStatus').textContent==='1 / 1 台已同步');
      assert.doesNotMatch(await page.innerText('#taskItems'),/Mac mini|最新回复/);
      revoked=false;await page.click('#taskRefresh');await ready();
    }
    assert.deepEqual(posts.filter(path=>/turns|approvals|jobs|goal/.test(path)),[]);
    await group('running').filter({hasText:'检查手机端'}).click();
    await page.waitForFunction(()=>document.getElementById('threadTitle').innerText.includes('检查手机端'));
    if(connected)assert.equal(new URL(page.url()).pathname,base+'/d/'+devices[1].id);
    await page.waitForFunction(()=>document.getElementById('messages').innerText.includes('最新回复'));
    assert(history.some(([idx,tid])=>idx===1&&tid===id(1)));
    assert.equal(await page.evaluate(()=>selectedThread.id),id(1));
    await page.click('#runningSummary');await page.click('#taskTab');await ready();
    await page.click('#recentTab');assert(await page.isVisible('#activityItems'));
    slow=true;await page.click('#taskTab');
    await page.waitForSelector('#taskItems .tc-open');
    assert.match(await page.innerText('#taskStatus'),/1 \/ 3 台已同步/);
    assert.match(await page.innerText('#taskItems'),/正在连接/);
    await page.click('#recentTab');release();
    assert(await page.isVisible('#activityItems'));
    await page.keyboard.press('Escape');
    assert.deepEqual(errors,[]);
  }catch(e){
    console.error({connected,errors,history,dialog:(await page.textContent('#activityDialog')).slice(0,580)});
    throw e;
  }finally{await page.close()}
}
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||undefined});
  try{await test(browser,false);await test(browser,true);console.log('PASS: hosted and mounted Connect task centers')}
  finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
