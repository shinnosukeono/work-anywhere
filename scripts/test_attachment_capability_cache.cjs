'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'../apps/mobile/index.html'),'utf8');
const code=html.split('// BEGIN ATTACHMENT CAPABILITIES')[1].split('// END ATTACHMENT CAPABILITIES')[0];
const context=vm.createContext({Map,JSON,Error,performance});vm.runInContext(code,context);
const scope={user:'alice',machine:'alpha',provider:'codex'};
const data=(extra={})=>({viewer_user:'alice',machine:'alpha',provider:'multi',online:true,
  providers:[{id:'codex',ready:true,image_paste:true,file_attachments:true}],...extra});
const needs={images:true,files:false};
function fixture(){let clock=0,current=true,answer=data(),reads=0;const cache=context.createAttachmentCapabilityCache({now:()=>clock,current:()=>current,read:async()=>{reads++;return typeof answer==='function'?answer():answer}});
  return {cache,set(value){answer=value},advance(ms){clock+=ms},change(){current=false},get reads(){return reads}}}
const tests=[];const test=(name,fn)=>tests.push([name,fn]);
test('fresh supported cache is scoped, expires and re-reads after thirty seconds',async()=>{
  const f=fixture();f.cache.observe(scope,data());await f.cache.resolve(scope,needs);assert.equal(f.reads,0);
  f.advance(30000);await f.cache.resolve(scope,needs);assert.equal(f.reads,1);
});
test('other machine/provider/account cannot lend positive capabilities',async()=>{
  const f=fixture();f.cache.observe(scope,data());
  for(const other of [{...scope,machine:'beta'},{...scope,provider:'claude'},{...scope,user:'bob'}]){
    f.set(data());await assert.rejects(f.cache.resolve(other,needs),error=>error.notSent===true);assert.equal(f.reads>0,true);
  }
});
test('provider-level false overrides a merged machine true, and recovers on manual retry',async()=>{
  const f=fixture();f.set(data({image_paste:true,providers:[{id:'codex',ready:true,image_paste:false,file_attachments:true}]}));
  await assert.rejects(f.cache.resolve(scope,needs),error=>error.notSent&&error.capabilityState==='unsupported');
  f.set(data());await f.cache.resolve(scope,needs);assert.equal(f.reads,2);
});
test('missing multi-provider flag is unknown; a single-provider flag remains authoritative',async()=>{
  const f=fixture();f.set(data({image_paste:true,providers:[{id:'codex',ready:true}]}));
  await assert.rejects(f.cache.resolve(scope,needs),error=>error.notSent&&error.capabilityState==='unknown');
  f.set(data({provider:'codex',image_paste:true,providers:[]}));await f.cache.resolve(scope,needs);
});
test('offline and pending capability lookup stay local failures, not uncertain submissions',async()=>{
  const f=fixture();f.set(data({online:false}));await assert.rejects(f.cache.resolve(scope,needs),error=>error.notSent&&error.capabilityState==='offline');
  f.set(()=>{throw Error('503 history unavailable')});await assert.rejects(f.cache.resolve(scope,needs),error=>error.notSent&&error.capabilityState==='offline');
});
test('a late answer after source switch cannot authorize a submission',async()=>{
  const f=fixture();let finish;f.set(()=>new Promise(resolve=>{finish=resolve}));
  const pending=f.cache.resolve(scope,needs);f.change();finish(data());
  await assert.rejects(pending,error=>error.notSent&&error.capabilityState==='changed');
});
test('images and files are distinct capabilities and both are required for a mixed send',async()=>{
  const f=fixture();f.set(data({providers:[{id:'codex',ready:true,image_paste:true,file_attachments:false}]}));
  await f.cache.resolve(scope,needs);
  await assert.rejects(f.cache.resolve(scope,{images:true,files:true}),error=>error.notSent&&error.capabilityState==='unsupported');
});
test('an unconfirmed authenticated identity cannot authorize a send',async()=>{
  const f=fixture();await assert.rejects(f.cache.resolve({...scope,user:''},needs),error=>error.notSent&&error.capabilityState==='identity');assert.equal(f.reads,0);
});
(async()=>{for(const [name,fn] of tests){await fn();console.log('PASS',name)}console.log(`${tests.length} capability cache tests passed`)})().catch(error=>{console.error(error);process.exitCode=1});
