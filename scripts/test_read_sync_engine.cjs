'use strict';
// Exercise the exact page engine with a deterministic foreground clock.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const html=fs.readFileSync(path.join(__dirname,'../apps/mobile/index.html'),'utf8');
const source=html.split('// BEGIN READING SYNC ENGINE')[1].split('// END READING SYNC ENGINE')[0];
const context=vm.createContext({AbortController,Map,Set,performance,setTimeout,clearTimeout});
vm.runInContext(source,context);
const scope={machine:'alpha',provider:'codex',thread:'11111111-1111-4111-8111-111111111111'};
const mark=seq=>({stream:'a'.repeat(64),digest:'b'.repeat(64),seq,id:'turn:'+seq});
const row=(revision,seq)=>({revision,marker:mark(seq)});
const settle=async()=>{for(let i=0;i<12;i++)await Promise.resolve()};
function deferred(){let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b});return {promise,resolve,reject}}
function fixture(extra={}){
  let clock=0,serial=0;const timers=new Map(),reads=[],writes=[],applied=[],statuses=[];
  const options={now:()=>clock,setTimeout:(fn,delay)=>{const id=++serial;timers.set(id,{at:clock+delay,fn});return id},clearTimeout:id=>timers.delete(id),
    read:async(owner,signal)=>{reads.push({owner,signal});return []},
    write:async(owner,source,marker,signal)=>{writes.push({owner,source,marker,signal});return row(1,marker.seq)},
    apply:(source,value)=>applied.push({source,value}),status:value=>statuses.push(value),...extra};
  const engine=context.createReadingSync(options);
  async function tick(delta){const end=clock+delta;for(let count=0;count<1000;count++){
    const next=[...timers].filter(([,t])=>t.at<=end).sort((a,b)=>a[1].at-b[1].at)[0];
    if(!next){clock=end;await settle();return}
    clock=next[1].at;timers.delete(next[0]);next[1].fn();await settle();
  }throw Error('Timer loop')}
  return {engine,tick,timers,reads,writes,applied,statuses};
}
const tests=[];const test=(name,fn)=>tests.push([name,fn]);
test('default page baseline and five-minute cadence, no ten-second polling',async()=>{
  const f=fixture();assert.equal(f.engine.enabled,true);f.engine.bind('alice');await f.tick(0);assert.equal(f.reads.length,1);
  await f.tick(299999);assert.equal(f.reads.length,1);await f.tick(1);assert.equal(f.reads.length,2);assert.equal(f.timers.size,1);
  f.engine.close();assert.equal(f.timers.size,0);
});
test('off discards pending reads, on baseline never uploads disabled-period reads',async()=>{
  const f=fixture();f.engine.bind('alice');await f.tick(0);assert.equal(f.engine.viewed(scope,mark(1)),true);
  f.engine.enable(false);assert.equal(f.timers.size,0);assert.equal(f.engine.viewed(scope,mark(2)),false);await f.tick(600000);assert.equal(f.reads.length,1);assert.equal(f.writes.length,0);
  f.engine.enable(true);f.engine.enable(true);assert.equal(f.engine.viewed(scope,mark(2)),false);await f.tick(0);assert.equal(f.reads.length,2);await f.tick(2000);assert.equal(f.writes.length,0);
  assert.equal(f.engine.viewed(scope,mark(3)),true);await f.tick(1500);assert.equal(f.writes.length,1);assert.equal(f.writes[0].marker.seq,3);
});
test('hidden and offline suspend; an overdue resume performs one catch-up',async()=>{
  const f=fixture();f.engine.bind('alice');await f.tick(0);await f.tick(200000);
  f.engine.environment({visible:false,online:true});await f.tick(900000);assert.equal(f.reads.length,1);assert.equal(f.timers.size,0);
  f.engine.environment({visible:true,online:false});await f.tick(900000);assert.equal(f.reads.length,1);
  f.engine.environment({visible:true,online:true});await f.tick(0);assert.equal(f.reads.length,2);await f.tick(299999);assert.equal(f.reads.length,2);
});
test('resume before due preserves the original five-minute deadline',async()=>{
  const f=fixture();f.engine.bind('alice');await f.tick(0);await f.tick(100000);f.engine.environment({visible:false,online:true});await f.tick(100000);
  f.engine.environment({visible:true,online:true});await f.tick(99999);assert.equal(f.reads.length,1);await f.tick(1);assert.equal(f.reads.length,2);
});
test('slow baseline never overlaps even across mode switches',async()=>{
  const hold=deferred();let count=0;const f=fixture({read:async()=>{count++;return count===1?hold.promise:[]}});
  f.engine.bind('alice');await f.tick(0);await f.tick(900000);assert.equal(count,1);
  f.engine.enable(false);f.engine.enable(true);await f.tick(0);assert.equal(count,1);
  hold.resolve([{scope,row:row(1,1)}]);await settle();await f.tick(0);assert.equal(count,2);assert.equal(f.applied.length,0);assert.equal(f.engine.ready,true);
});
test('account switch ignores late baseline and never inherits cached progress',async()=>{
  const hold=deferred();let count=0;const f=fixture({read:async()=>++count===1?hold.promise:[]});
  f.engine.bind('alice');await f.tick(0);f.engine.bind('bob');hold.resolve([{scope,row:row(10,10)}]);await settle();await f.tick(0);
  assert.equal(f.applied.length,0);assert.equal(count,2);f.engine.viewed(scope,mark(2));await f.tick(1500);assert.equal(f.writes[0].owner,'bob');
});
test('throttle merges same scope monotonically and isolates provider/machine',async()=>{
  const f=fixture();f.engine.bind('alice');await f.tick(0);f.engine.viewed(scope,mark(3));assert.equal(f.engine.viewed(scope,mark(2)),false);
  f.engine.viewed({...scope,provider:'claude'},mark(1));f.engine.viewed({...scope,machine:'beta'},mark(1));await f.tick(1499);assert.equal(f.writes.length,0);await f.tick(1);
  assert.equal(f.writes.length,3);assert.equal(f.writes[0].marker.seq,3);
});
test('late periodic GET cannot replace a newer successful POST revision',async()=>{
  const hold=deferred();let count=0;const f=fixture({read:async()=>++count===1?[]:hold.promise,write:async()=>row(5,5)});
  f.engine.bind('alice');await f.tick(0);await f.tick(300000);f.engine.viewed(scope,mark(5));await f.tick(1500);assert.equal(f.applied.length,1);
  hold.resolve([{scope,row:row(4,4)}]);await settle();assert.equal(f.applied.length,1);assert.equal(f.applied[0].value.revision,5);
});
test('failed write does not replay old reads; failed baseline cannot authorize uploads',async()=>{
  let calls=0,attempts=0;const f=fixture({read:async()=>{if(++calls===1)throw Error('offline');return []},write:async()=>{attempts++;throw Error('disk')}});
  f.engine.bind('alice');await f.tick(0);assert.equal(f.engine.ready,false);assert.equal(f.engine.viewed(scope,mark(1)),false);
  await f.tick(29999);assert.equal(calls,1);await f.tick(1);assert.equal(calls,2);f.engine.viewed(scope,mark(2));await f.tick(1500);assert.equal(f.statuses.at(-1),'unavailable');
  await f.tick(600000);assert.equal(attempts,1);assert.equal(f.timers.size,1);
});
test('late write after off/exit cannot update the page; fresh page resets toggle',async()=>{
  const hold=deferred();const f=fixture({write:()=>hold.promise});f.engine.bind('alice');await f.tick(0);f.engine.viewed(scope,mark(1));await f.tick(1500);
  f.engine.enable(false);hold.resolve(row(1,1));await settle();assert.equal(f.applied.length,0);f.engine.close();await f.tick(900000);assert.equal(f.timers.size,0);
  const next=fixture();assert.equal(next.engine.enabled,true);assert.equal(next.engine.ready,false);
});
(async()=>{for(const [name,fn] of tests){await fn();console.log('PASS',name)}console.log(`${tests.length} reading lifecycle tests passed`)})().catch(error=>{console.error(error);process.exitCode=1});
