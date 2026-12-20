'use strict';
// Preserve the reviewed online boot/read-cancellation fix when merging main.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'../apps/mobile/index.html'),'utf8');
const boot=html.split('<script id="connectionBootRecovery">')[1].split('</script>')[0];
const api=html.slice(html.indexOf('  async function api('),html.indexOf('  async function copyReply('));
const tests=[];const test=(name,fn)=>tests.push([name,fn]);
const settle=async()=>{for(let i=0;i<12;i++)await Promise.resolve()};
function events(){return {listeners:new Map(),addEventListener(type,fn){if(!this.listeners.has(type))this.listeners.set(type,new Set());this.listeners.get(type).add(fn)},removeEventListener(type,fn){this.listeners.get(type)?.delete(fn)},emit(type){for(const fn of this.listeners.get(type)||[])fn({type})}}}
function node(){return {children:[],style:{},setAttribute(){},appendChild(n){this.children.push(n);n.parent=this},append(...rows){for(const n of rows)this.appendChild(n)},get firstChild(){return this.children[0]},remove(){if(this.parent)this.parent.children=this.parent.children.filter(n=>n!==this)}}}
function bootFixture({url='https://example.test/',recent=false}={}){
  let clock=1000000,allow=false,confirmations=0;const window=events(),body=node(),document=Object.assign(events(),{body,documentElement:body,hidden:false,createElement:node});
  const location={href:url,loads:[],replace(next){this.loads.push(next);this.href=next}},navigator={onLine:true},storage=new Map(),timers=new Map();
  if(recent)storage.set('wa-boot-retry-at',String(clock));
  const context=vm.createContext({window,document,location,navigator,URL,Date:{now:()=>clock},
    sessionStorage:{getItem:key=>storage.get(key),setItem:(key,value)=>storage.set(key,value)},
    history:{state:null,replaceState(state,title,url){location.href=url}},confirm:()=>{confirmations++;return allow},
    setInterval:fn=>{timers.set(1,fn);return 1},clearInterval:id=>timers.delete(id)});
  vm.runInContext(boot,context);
  return {window,document,location,navigator,body,timers,advance(ms){clock+=ms;for(const fn of [...timers.values()])fn()},allow(value){allow=value},get confirmations(){return confirmations}};
}
test('an unstarted boot retries once, retaining the original URL parameters',()=>{
  const f=bootFixture({url:'https://example.test/?machine=alpha'});f.advance(11999);assert.equal(f.location.loads.length,0);f.advance(1);
  assert.equal(f.location.loads.length,1);assert.equal(new URL(f.location.loads[0]).searchParams.get('machine'),'alpha');f.advance(60000);assert.equal(f.location.loads.length,1);
});
test('retry marker or recent attempt prevents an automatic reload loop',()=>{
  for(const options of [{url:'https://example.test/?_wa_boot=123'},{recent:true}]){
    const f=bootFixture(options);f.advance(12000);assert.equal(f.location.loads.length,0);assert.match(f.body.children[0].firstChild.textContent,/点击重新加载/);
  }
});
test('unsaved input disables automatic recovery and requires manual confirmation',()=>{
  const f=bootFixture();f.document.emit('input');f.advance(12000);assert.equal(f.location.loads.length,0);
  const button=f.body.children[0].children[1];button.onclick();assert.equal(f.confirmations,1);assert.equal(f.location.loads.length,0);
  f.allow(true);button.onclick();assert.equal(f.location.loads.length,1);
});
test('hidden/offline boot is retained until a visible online recovery',()=>{
  const f=bootFixture();f.document.hidden=true;f.advance(12000);assert.equal(f.location.loads.length,0);
  f.document.hidden=false;f.navigator.onLine=false;f.document.emit('visibilitychange');assert.equal(f.location.loads.length,0);assert.match(f.body.children[0].firstChild.textContent,/网络已断开/);
  f.navigator.onLine=true;f.window.emit('online');assert.equal(f.location.loads.length,1);
});
test('a started but incomplete boot needs manual recovery; ready cleans up',()=>{
  const f=bootFixture({url:'https://example.test/?machine=alpha&_wa_boot=123'});f.window.waBootRecovery.started();f.advance(12000);
  assert.equal(f.location.loads.length,0);assert.equal(f.body.children.length,1);f.window.waBootRecovery.ready();
  assert.equal(f.timers.size,0);assert.equal(f.body.children.length,0);assert.equal(new URL(f.location.href).searchParams.has('_wa_boot'),false);
  assert.equal(new URL(f.location.href).searchParams.get('machine'),'alpha');
  assert.equal([...f.window.listeners.values(),...f.document.listeners.values()].reduce((n,set)=>n+set.size,0),0);
});
function apiFixture(fetch){
  let serial=0;const timers=new Map(),context=vm.createContext({AbortController,Promise,Set,Error,uiText:text=>text,
    authRedirecting:false,machineEpoch:0,currentMachine:'alpha',activeReadRequests:new Set(),machineRequests:new Set(),
    machineUrl:(p,m)=>p+'?machine='+m,supportedThread:()=>true,requireLogin:()=>{context.authRedirecting=true},fetch,
    setTimeout:(fn,delay)=>{const id=++serial;timers.set(id,fn);return id},clearTimeout:id=>timers.delete(id)});
  vm.runInContext(api,context);return {context,timers,expire(){for(const fn of [...timers.values()])fn()}};
}
test('hung fetch settles after abort even when transport ignores its signal',async()=>{
  const f=apiFixture(()=>new Promise(()=>{}));const result=f.context.api('/api/test').then(value=>({value}),error=>({error}));f.expire();await settle();
  const outcome=await result;assert.match(outcome.error.message,/请求超时/);assert.equal(f.context.activeReadRequests.size,0);assert.equal(f.context.machineRequests.size,0);assert.equal(f.timers.size,0);
});
test('hung response body also settles; suspended reads retain the stale distinction',async()=>{
  const f=apiFixture(async()=>({status:200,ok:true,json:()=>new Promise(()=>{})}));const result=f.context.api('/api/test').then(value=>({value}),error=>({error}));await settle();
  for(const controller of f.context.activeReadRequests){controller.suspended=true;controller.abort()}
  const outcome=await result;assert.equal(outcome.error.stale,true);assert.equal(f.context.activeReadRequests.size,0);assert.equal(f.timers.size,0);
});
test('POST keeps submission semantics with no read timeout or automatic replay',async()=>{
  let complete,calls=0;const f=apiFixture(()=>{calls++;return new Promise(resolve=>{complete=resolve})});
  const result=f.context.api('/api/send',{method:'POST'});assert.equal(f.timers.size,0);assert.equal(f.context.activeReadRequests.size,0);
  complete({status:202,ok:true,json:async()=>({accepted:true})});assert.equal((await result).accepted,true);assert.equal(calls,1);
});
(async()=>{for(const [name,fn] of tests){await fn();console.log('PASS',name)}console.log(`${tests.length} boot recovery/read cancellation tests passed`)})().catch(error=>{console.error(error);process.exitCode=1});
