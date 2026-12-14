const fs=require('fs'),{chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const id='00000000-0000-4000-8000-000000000001';
const listing={device:'217',provider:'multi',providers:[{id:'codex',name:'Codex',ready:true}],
 projects:[{id:'p',name:'demo',root:'/tmp/demo',provider:'codex',threads:[
  {id,title:'Demo',provider:'codex',model:'default',status:{type:'idle'},updated_at:Math.floor(Date.now()/1000)}
 ]}]};
const errors=[];
(async()=>{const b=await chromium.launch({executablePath:process.env.CHROME_PATH,headless:true});
try{ for(const [width,desktop] of [[320,false],[390,false],[1280,true]]) {
 const page=await b.newPage({viewport:{width,height:840},isMobile:width<700,hasTouch:width<700});page.setDefaultTimeout(5000);
 page.on('pageerror',err=>errors.push(err.message));
 await page.addInitScript(()=>{window.EventSource=class extends EventTarget{close(){}};localStorage.setItem('workanywhere-provider','codex');localStorage.setItem('workanywhere-providers','["codex"]');});
 await page.route('**/*',r=>{
  const p=new URL(r.request().url()).pathname;
  if(p.startsWith('/assets/capybara-'))return r.fulfill({contentType:'image/png',body:fs.readFileSync('apps/mobile'+p)});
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
 const anim=await active();assert(anim.includes('capyStride')&&anim.includes('capyDoze')&&anim.includes('capyOrange'));
 const box=await nap.boundingBox(),input=await page.locator('#reply').boundingBox();assert(box.y+box.height<input.y+await page.locator('#reply').evaluate(el=>parseFloat(getComputedStyle(el).paddingTop)));

 const history=await page.locator('#history').boundingBox();
 const x=history.x+history.width*.28,y=300;
 await page.locator('#reply').click();assert(!(await active()).includes('capyDrop'));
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
 // Seek all body parts together and measure planted feet in screen coordinates.
 const trip=await nap.evaluate(el=>el.parentElement.getAnimations()[0].effect.getTiming().duration);
 const pose=async t=>nap.evaluate((el,t)=>{
   for(const a of el.parentElement.getAnimations({subtree:true})){
     a.pause();a.currentTime=t;
   }
   const box=el.getBoundingClientRect();
   const feet=[...el.querySelectorAll('.capy-limb')].map(foot=>{
     const b=foot.getBBox();
     const toe=new DOMPoint(b.x+b.width*.25,b.y+b.height).matrixTransform(foot.getScreenCTM());
     return {x:toe.x,y:toe.y};
   });
   return {x:box.x,width:box.width,feet};
 },t);
 for(const start of [0,trip]){
   const a=await pose(start+250),b=await pose(start+470),c=await pose(start+750);
   assert(Math.abs(b.x-a.x)>3);
   for(const i of [1,2])assert(Math.abs(a.feet[i].x-b.feet[i].x)<.2);
   const d=await pose(start+960);
   for(const i of [0,3])assert(Math.abs(c.feet[i].x-d.feet[i].x)<.2);
   assert(c.feet[2].y<a.feet[2].y-2);
   assert(a.feet[3].y<c.feet[3].y-1);
 }
 const left=await pose(0),right=await pose(trip),back=await pose(2*trip);
 assert(right.x>left.x+90&&Math.abs(back.x-left.x)<1);
 assert(left.x>=input.x-5&&right.x+right.width<=input.x+input.width+5);
 await page.locator('#reply').focus();
 assert((await active()).includes('capyPerk'));
 await page.emulateMedia({reducedMotion:'reduce'});await tap();assert.equal((await active()).length,0);
 assert(await nap.isVisible());await page.evaluate(()=>modelStatus('测试通知'));assert(!await nap.isVisible());await page.evaluate(()=>{modelStatus('');applyBusinessMode(true)});assert(!await nap.isVisible());
 await page.evaluate(()=>{applyBusinessMode(false);applyTheme('orange')});assert(!await nap.isVisible());
 await tap();assert(!(await active()).includes("capyCatch"));
 await page.close();assert.deepEqual(errors,[]);
}}finally{await b.close()}})().catch(e=>{console.error(e);process.exit(1)});
