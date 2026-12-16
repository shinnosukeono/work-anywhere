const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const html=fs.readFileSync('apps/mobile/index.html','utf8');
const start=html.indexOf('  async function pollTrackedJobs(){'),end=html.indexOf('  function renderQuestions(){',start);
assert(start>0&&end>start);
async function scenario(selected,owner='alice'){
 const id='a'.repeat(32),info={user:'alice',machine:'alpha',sourceMachine:'alpha',provider:'codex',threadId:'original',status:'waiting'};
 const nodes=['local:'+id,id+':echo','unrelated'].map(messageId=>({dataset:{messageId},removed:false,remove(){this.removed=true}}));
 const caches=new Map(),key=(thread,machine,provider)=>[thread,machine,provider].join('|');
 for(const provider of ['codex','claude'])caches.set(key('original','alpha',provider),{messages:[{id:'local:'+id},{id:'unrelated'}]});
 const box={trackedJobs:{storage:info},accountPreferencesUser:owner,currentMachine:'alpha',machineEpoch:1,selectedThread:selected,selectedProject:{machine:'alpha'},pendingNewJobId:null,pendingNewThreadId:null,pendingNewSource:null,pendingQueueSnapshot:null,
 trackedJobEntries:()=>[['a'.repeat(32),info,'storage']],trackedJobScope:x=>x,normalizeSourceMachine:x=>x,
 api:async()=>({status:'cancelled'}),saveTrackedJobs(){},reflectDispatch(){},pendingJobMatches:()=>false,queueSync(){},retrySync(){},completeFormReceipt(){},usesComposerQueue:()=>false,
 $:()=>({children:nodes}),cachedThreadEntry:(thread,machine='alpha',provider=selected?.provider)=>caches.get(key(thread,machine,provider)),
 cacheThread:(thread,entry,machine,provider)=>caches.set(key(thread,machine,provider),entry),
 sentEchoSource:(thread,source)=>source.user===owner?({user:source.user,machine:source.sourceMachine,provider:source.provider,thread}):null,
 sentEchoVisible:scope=>scope.user===owner&&selected?.id===scope.thread&&selected.provider===scope.provider,
 syncFormNotice(){},renderQuestions(){},cliMode:()=>true,bubble(){}};
 vm.createContext(box);vm.runInContext(html.slice(start,end)+';globalThis.run=pollTrackedJobs;',box);await box.run();
 return {nodes:nodes.map(n=>n.removed),codex:caches.get(key('original','alpha','codex')).messages.map(m=>m.id),claude:caches.get(key('original','alpha','claude')).messages.map(m=>m.id),tracked:!!box.trackedJobs.storage};
}
(async()=>{
 for(const selected of [{id:'other',provider:'claude'},{id:'other',provider:'codex'},{id:'original',provider:'claude'},null]){
  const result=await scenario(selected);assert.deepEqual(result.nodes,[false,false,false],'background cancellation must not remove another view');
  assert.deepEqual(result.codex,['unrelated'],'clean only original source cache');assert.equal(result.claude.length,2,'preserve same-ID other provider cache');assert.equal(result.tracked,false);
 }
 const own=await scenario({id:'original',provider:'codex'});assert.deepEqual(own.nodes,[true,true,false]);assert.deepEqual(own.codex,['unrelated']);
 const foreign=await scenario({id:'original',provider:'codex'},'bob');assert.equal(foreign.tracked,true);assert.deepEqual(foreign.nodes,[false,false,false]);assert.equal(foreign.codex.length,2);
 console.log('PASS cancelled job source: only matching view DOM, explicit original cache, same-ID other provider and other owner retained');
})().catch(e=>{console.error(e);process.exitCode=1});
