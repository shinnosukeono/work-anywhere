const fs=require('fs'),{chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const id='00000000-0000-4000-8000-000000000001';
const listing={device:'217',provider:'multi',providers:[{id:'codex',name:'Codex',ready:true}],
 projects:[{id:'p',name:'demo',root:'/tmp/demo',provider:'codex',threads:[
  {id,title:'Demo',provider:'codex',model:'default',status:{type:'idle'},updated_at:Math.floor(Date.now()/1000)}
 ]}]};
const errors=[];
(async()=>{const b=process.env.TEST_WEBKIT?await webkit.launch():await chromium.launch({executablePath:process.env.CHROME_PATH,headless:true});
try{ for(const [width,desktop] of [[320,false],[390,false],[1280,true]]) {
 const page=await b.newPage({viewport:{width,height:840},isMobile:width<700,hasTouch:width<700});page.setDefaultTimeout(5000);
 page.on('pageerror',err=>errors.push(err.message));
 await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','codex');localStorage.setItem('workanywhere-providers','["codex"]');});
 await page.route('**/*',r=>{
  const p=new URL(r.request().url()).pathname;
  if(p.startsWith('/assets/capybara-'))return r.fulfill({status:404,body:'not found'});
  if(p==='/')return r.fulfill({contentType:'text/html',body:fs.readFileSync('apps/mobile/index.html')});
  if(p==='/assets/markdown-it.min.js')return r.fulfill({contentType:'application/javascript',body:fs.readFileSync('apps/mobile/vendor/markdown-it.min.js')});
  if(p==='/api/codex/projects')return r.fulfill({json:{...listing,desktop_ui:desktop}});
  if(p==='/api/codex/models')return r.fulfill({json:{models:[{id:'default',name:'默认',provider:'codex'}]}});
  if(p.startsWith('/api/codex/threads/'))return r.fulfill({json:{messages:[{id:'demo',role:'assistant',text:'今天的工作已完成。'}],next_cursor:null}});
  return r.fulfill({json:{}})
 });
 const assert=require('node:assert/strict');
 await page.goto('http://workanywhere.test/?machine=217&thread='+id);
 await page.waitForFunction(()=>selectedThread&&document.querySelector('#reply')?.offsetWidth);
 await page.evaluate(()=>{applyTheme('classic');applyBusinessMode(false)});
 const nap=page.locator('#composerWrap .capy-nap');
 await nap.waitFor({state:'visible'});
 await page.waitForTimeout(480);
 const active=()=>page.evaluate(()=>[...document.getAnimations()].map(a=>a.animationName).filter(n=>n?.startsWith('capy')));
 // The restricted web release includes the page but cannot publish the PNG directory.
 for(const [selector,pseudo,asset] of [['.capy-corner','::before','corner'],['#composerWrap .capy-nap',null,'lie']]){
  const image=await page.locator(selector).evaluate(async(el,pseudo)=>{
   const url=getComputedStyle(el,pseudo).backgroundImage.slice(5,-2);
   const img=new Image();img.src=url;await img.decode();return img.src;
  },pseudo);
  assert.equal(image,'data:image/png;base64,'+fs.readFileSync('apps/mobile/assets/capybara-'+asset+'.png').toString('base64'));
 }
 const anim=await active();assert(anim.includes('capyDoze')&&anim.includes('capyOrange'));
 const box=await nap.boundingBox(),input=await page.locator('#reply').boundingBox();assert(box.y+box.height<input.y+await page.locator('#reply').evaluate(el=>parseFloat(getComputedStyle(el).paddingTop)));

 const history=await page.locator('#history').boundingBox();
 const x=history.x+history.width*.28,y=300;
 await page.locator('#reply').click();assert(!(await active()).includes('capyDrop'));
 await page.locator('#messages .message-body').first().evaluate(el=>{
  const selection=window.getSelection();selection.selectAllChildren(el);
  document.getElementById('history').dispatchEvent(new MouseEvent('click',{bubbles:true,detail:1,clientX:100,clientY:300}));
  selection.removeAllRanges();
 });
 assert(!(await active()).includes('capyCatch'),'selecting chat text must not start a catch');
 const tap=()=>desktop?page.mouse.click(x,y):page.touchscreen.tap(x,y);
 await tap();
 await tap();
 assert.equal((await active()).filter(n=>n==='capyDrop').length,1);
 assert((await active()).includes('capyCatch'));
 await page.evaluate(()=>document.getAnimations().filter(a=>['capyCatch','capyDrop','capySpark'].includes(a.animationName)).forEach(a=>{a.pause();a.currentTime=897}));
 const corner=await page.locator('.capy-corner').boundingBox();
 assert(Math.abs(corner.x+corner.width/2-x)<2);
 await page.evaluate(()=>document.getAnimations().filter(a=>['capyCatch','capyDrop','capySpark'].includes(a.animationName)).forEach(a=>a.finish()));
 await page.waitForFunction(()=>!document.querySelector('.catching'));
 await page.locator('#reply').focus();
 assert.equal(await nap.evaluate(el=>el.getAnimations({subtree:true}).length),0);
 assert.equal(await nap.evaluate(el=>getComputedStyle(el).opacity),'0.32');
 const after=await nap.boundingBox();
 assert(Math.abs(after.x-box.x)<1&&Math.abs(after.y-box.y)<1);
 // Some CLI queues report only a count, others render a queue card above the input.
 await page.evaluate(()=>{selectedThread.queued_count=1;renderQueuedInstructions()});
 assert(!await nap.isVisible());
 await page.evaluate(()=>{selectedThread.queued_count=0;renderQueuedInstructions()});
 assert(await nap.isVisible());
 await page.evaluate(()=>document.querySelector('#queuedInstructions').classList.remove('hidden'));
 assert(!await nap.isVisible());
 await page.evaluate(()=>document.querySelector('#queuedInstructions').classList.add('hidden'));
 assert(await nap.isVisible());
 await page.emulateMedia({reducedMotion:'reduce'});await tap();assert.equal((await active()).length,0);
 assert(await nap.isVisible());await page.evaluate(()=>modelStatus('测试通知'));assert(!await nap.isVisible());await page.evaluate(()=>{modelStatus('');applyBusinessMode(true)});assert(!await nap.isVisible());
 await page.evaluate(()=>{applyBusinessMode(false);applyTheme('orange')});assert(!await nap.isVisible());
 await tap();assert(!(await active()).includes("capyCatch"));
 await page.close();assert.deepEqual(errors,[]);
}}finally{await b.close()}})().catch(e=>{console.error(e);process.exit(1)});
