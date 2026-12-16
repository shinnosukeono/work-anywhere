const fs=require('fs'),assert=require('assert');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');

(async()=>{
  const browser=await chromium.launch({...(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{}),headless:true});
  let releaseProjects,releaseJobs;
  try{
    const page=await browser.newPage({viewport:{width:390,height:844},isMobile:true});
    page.setDefaultTimeout(5000);
    const errors=[];page.on('pageerror',error=>errors.push(error.message));
    await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}}});
    const thread='11111111-1111-1111-1111-111111111111';
    const projects={projects:[{id:'p',name:'Test project',threads:[{id:thread,title:'Sync test',status:{type:'active'}}]}]};
    const projectsGate=new Promise(resolve=>{releaseProjects=resolve});
    const jobsGate=new Promise(resolve=>{releaseJobs=resolve});
    let stall=false,reply='initial',projectRequests=0,jobRequests=0,failHistory=false;
    await page.route('**/*',async route=>{
      const path=new URL(route.request().url()).pathname;
      if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html','utf8')});
      if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js','utf8')});
      if(path==='/api/codex/projects'){projectRequests++;if(stall)await projectsGate;return route.fulfill({json:projects})}
      if(path.includes('/jobs/')){jobRequests++;if(stall)await jobsGate;return route.fulfill({json:{thread_id:thread,status:'running'}})}
      if(path.includes('/threads/')){
        if(failHistory){failHistory=false;return route.fulfill({status:503,json:{error:'temporary failure'}})}
        return route.fulfill({json:{messages:[{id:'reply',role:'assistant',text:reply}],next_cursor:null}});
      }
      return route.fulfill({json:{}});
    });
    await page.goto('http://workanywhere.test/');
    await page.locator('.project > summary').first().click();
    await page.locator('#projects .project .thread').filter({hasText:'Sync test'}).click();
    await page.waitForFunction(()=>document.querySelector('[data-message-id="reply"]')?._rawText==='initial');

    stall=true;reply='first update';
    const beforeProjects=projectRequests;
    await page.evaluate(thread=>{
      trackedJobs.test={threadId:thread};
      queueSync({projects:true,history:true,jobs:true});
    },thread);
    await page.waitForFunction(()=>document.querySelector('[data-message-id="reply"]')?._rawText==='first update');
    await page.waitForFunction(()=>projectBusy&&jobBusy);
    reply='second update';
    await page.evaluate(()=>queueSync({projects:true,history:true,jobs:true}));
    await page.waitForFunction(()=>document.querySelector('[data-message-id="reply"]')?._rawText==='second update');
    assert.equal(projectRequests,beforeProjects+1,'overlapping project request');
    assert.equal(jobRequests,1,'overlapping job request');
    releaseProjects();releaseJobs();stall=false;
    await page.waitForFunction(()=>!projectBusy&&!jobBusy&&!historyBusy);

    // A failed read retries without requiring another server event.
    reply='recovered';failHistory=true;
    await page.evaluate(()=>queueSync({history:true}));
    await page.waitForFunction(()=>document.querySelector('[data-message-id="reply"]')?._rawText==='recovered',{},{timeout:7000});

    // Exercise the real API helper with a stalled fetch, without a 15-second wait.
    assert(await page.evaluate(async()=>{
      const originalFetch=window.fetch,originalTimer=window.setTimeout;
      let aborted=false,timeoutArmed=false;
      try{
        window.setTimeout=(callback,delay,...args)=>originalTimer(callback,delay===15000?10:delay,...args);
        window.fetch=(_path,options)=>new Promise((_resolve,reject)=>{
          timeoutArmed=!!options.signal;
          options.signal.addEventListener('abort',()=>{aborted=true;reject(new DOMException('Aborted','AbortError'))},{once:true});
        });
        try{await api('/stalled');return false}catch(error){if(!error.message.includes('超时')||!aborted)return false}
        window.fetch=async(_path,options)=>{timeoutArmed=!!options.signal;return{ok:true,json:async()=>({accepted:true})}};
        const result=await api('/submit',{method:'POST'});
        return result.accepted&&!timeoutArmed;
      }finally{window.fetch=originalFetch;window.setTimeout=originalTimer}
    }));
    assert.deepEqual(errors,[]);
    console.log('PASS: independent history refresh during stalled lists/jobs, request coalescing, read recovery, bounded GET, unchanged POST semantics');
  }finally{
    releaseProjects?.();releaseJobs?.();await browser.close();
  }
})().catch(error=>{console.error(error);process.exitCode=1});
