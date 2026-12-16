const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('apps/mobile/index.html','utf8');
const code=html.includes('// BEGIN HISTORY CACHE IDENTITY')?html.split('// BEGIN HISTORY CACHE IDENTITY')[1].split('// END HISTORY CACHE IDENTITY')[0]:html.slice(html.indexOf('  function cachedThreadEntry('),html.indexOf('  // refresh replaces'));
const ctx=vm.createContext({Map,Set,JSON,accountPreferencesUser:'alice',currentMachine:'alpha',selectedThread:null,selectedProject:null,projects:[],threadCache:new Map(),maxCachedThreads:20,
 normalizeSourceMachine:id=>id||'alpha',sourceMachineId:(p,t)=>t._machine||p._machine||'alpha',findThread:()=>({thread:{provider:'codex'}}),persistLastThread(){},syncFormNotice(){}});
vm.runInContext(code,ctx);const id='11111111-1111-4111-8111-111111111111';
ctx.cacheThread(id,{messages:[{text:'Codex alpha'}]},'alpha','codex');ctx.cacheThread(id,{messages:[{text:'Claude alpha'}]},'alpha','claude');ctx.cacheThread(id,{messages:[{text:'Codex beta'}]},'beta','codex');
assert.equal(ctx.cachedThreadEntry(id,'alpha','codex')?.messages[0].text,'Codex alpha');assert.equal(ctx.cachedThreadEntry(id,'alpha','claude')?.messages[0].text,'Claude alpha');assert.equal(ctx.cachedThreadEntry(id,'beta','codex')?.messages[0].text,'Codex beta');
ctx.accountPreferencesUser='bob';assert.equal(ctx.cachedThreadEntry(id,'alpha','codex'),undefined);ctx.cacheThread(id,{messages:[{text:'Bob'}]},'alpha','codex');ctx.accountPreferencesUser='alice';assert.equal(ctx.cachedThreadEntry(id,'alpha','codex').messages[0].text,'Codex alpha');
ctx.selectedThread={id,provider:'claude',_machine:'alpha'};assert.equal(ctx.cachedThreadEntry(id,'alpha').messages[0].text,'Claude alpha');
ctx.selectedThread=null;ctx.projects=[{_machine:'alpha',provider:'codex',threads:[{id,provider:'codex'}]},{_machine:'alpha',provider:'claude',threads:[{id,provider:'claude'}]}];assert.equal(ctx.cachedThreadEntry(id,'alpha'),undefined,'Ambiguous source cannot infer provider from UUID');
console.log('PASS memory history cache isolates account/machine/provider/thread and refuses ambiguous UUID inference');
