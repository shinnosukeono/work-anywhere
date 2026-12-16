const fs=require('node:fs'),assert=require('node:assert/strict');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');

const agents={codex:'Codex',claude:'Claude Code',gemini:'Gemini'};
const titles=['修复分屏时的会话切换','优化移动端的对话列表和消息加载','整理项目文档'];
const listing={provider:'multi',desktop_ui:true,device:'217',
 providers:Object.entries(agents).map(([id,name])=>({id,name,ready:true})),
 projects:Object.keys(agents).map((provider,i)=>({
  id:'project-'+i,provider,name:['work-anywhere','jev-mobile','notes'][i],root:'/work/'+i,
  threads:[true,false].map((running,j)=>({
   id:'00000000-0000-4000-8000-0000000000'+i+j,provider,title:running?titles[i]:['上滑加载历史记录','调整会话标题','检查测试结果'][i],
   status:{type:running?'active':'idle'},runtime_phase:running?'running':'idle',
   updated_at:Math.floor(Date.now()/1000)-60*(1+i+5*j),queued_count:running&&i===1?2:0
  }))
 }))
};

(async()=>{
 const browser=process.env.TEST_WEBKIT?await webkit.launch():await chromium.launch(process.env.CHROME_PATH?{executablePath:process.env.CHROME_PATH}:{});
 try{
  const page=await browser.newPage({viewport:{width:1280,height:900},reducedMotion:'reduce'});
  page.setDefaultTimeout(5000);
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  await page.addInitScript(ids=>{
   window.EventSource=class extends EventTarget{close(){}};
   localStorage.setItem('workanywhere-providers',JSON.stringify(ids));
  },Object.keys(agents));
  await page.route('**/*',route=>{
   const path=new URL(route.request().url()).pathname;
   if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html')});
   if(path==='/assets/markdown-it.min.js')return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js')});
   if(path==='/api/codex/projects')return route.fulfill({json:listing});
   if(path.startsWith('/api/codex/threads/'))return route.fulfill({json:{messages:[],next_cursor:null}});
   return route.fulfill({json:{}});
  });
  await page.goto('http://workanywhere.test/');
  await page.waitForSelector('#projects details.project');
  await page.locator('#projects details.project').evaluateAll(groups=>groups.forEach(group=>group.open=true));
  // A missing thread provider falls back to its project. A different known thread provider wins.
  const sources=await page.evaluate(()=>{
   const {project,thread}=findThread('00000000-0000-4000-8000-000000000000');
   return [undefined,'gemini','unknown-tool'].map(provider=>
    threadButton(project,{...thread,provider}).querySelector('.thread-provider').dataset.provider);
  });
  assert.deepEqual(sources,['codex','gemini','unknown']);
  const rows=page.locator('#projects .thread:visible');
  const check=async()=>{
   const layout=await rows.evaluateAll(nodes=>nodes.map(button=>{
    const badge=button.querySelector('.thread-provider'),use=badge.querySelector('use');
    const time=button.querySelector('.thread-time');
    const frame=button.getBoundingClientRect(),icon=badge.getBoundingClientRect(),text=button.querySelector('.thread-title').getBoundingClientRect();
    return {id:button.dataset.threadId,count:button.querySelectorAll('.thread-provider').length,first:button.firstElementChild===badge,
     logo:use.getAttribute('href'),title:badge.title,ink:use.getBBox().width,size:icon.width,
     fits:button.scrollWidth<=button.clientWidth+1&&icon.right<text.left&&text.width>0,
     timeFits:!!time&&(button.closest('.project')
      ?!button.querySelector('.thread-project')&&time.getBoundingClientRect().left>=text.right-1
      :time.getBoundingClientRect().bottom<=text.top+1),
     centered:Math.abs(icon.top+icon.height/2-frame.top-frame.height/2)<1};
   }));
   assert.deepEqual([...new Set(layout.map(row=>row.title))].sort(),Object.values(agents).sort());
   for(const row of layout){
    const provider=listing.projects[Number(row.id.at(-2))].provider;
    assert.equal(row.count,1);assert(row.first);assert.equal(row.title,agents[provider]);
    assert.equal(row.logo,'#thread-logo-'+provider);
    assert(row.ink>0&&row.size>=20&&row.fits&&row.centered&&row.timeFits,JSON.stringify(row));
   }
  };
  for(const [width,theme] of [[1280,'gemini-light'],[320,'gemini-dark'],[390,'classic'],[430,'orange']]){
   await page.setViewportSize({width,height:900});
   await page.evaluate(theme=>applyTheme(theme,false),theme);
   await check();
   if(process.env.TEST_SCREENSHOTS)await page.locator('#projects').screenshot({path:process.env.TEST_SCREENSHOTS+'/avatars-'+width+'.png'});
  }
  await page.locator('#sessionSearchToggle').click();
  await page.locator('#sessionSearch').fill('项目');
  await page.locator('#searchResults .thread-provider[data-provider="gemini"]').waitFor();
  await page.locator('#searchResults .thread-provider').click();
  await page.waitForFunction(()=>selectedThread?.provider==='gemini');
  assert.deepEqual(errors,[]);
  console.log('PASS agent avatars, long titles, queue, themes, search and opening via the logo');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
