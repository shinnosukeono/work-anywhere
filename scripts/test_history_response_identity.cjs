const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const html=fs.readFileSync('apps/mobile/index.html','utf8'),api=html.slice(html.indexOf('  async function api('),html.indexOf('  async function copyReply('));
const tid='11111111-1111-4111-8111-111111111111',path='/api/codex/threads/'+tid+'?provider=codex';
function fixture(identity,changeOwner=false){let ctx;ctx=vm.createContext({AbortController,Set,Promise,URL,URLSearchParams,setTimeout,clearTimeout,authRedirecting:false,machineEpoch:1,currentMachine:'alpha',accountPreferencesUser:'alice',activeReadRequests:new Set(),machineRequests:new Set(),normalizeSourceMachine:m=>m||'alpha',machineUrl:p=>p,fetch:async()=>({status:200,ok:true,json:async()=>{if(changeOwner)ctx.accountPreferencesUser='bob';return {messages:[],history_identity:identity}}})});
if(html.includes('// BEGIN HISTORY RESPONSE IDENTITY'))vm.runInContext(html.split('// BEGIN HISTORY RESPONSE IDENTITY')[1].split('// END HISTORY RESPONSE IDENTITY')[0],ctx);vm.runInContext(api,ctx);return ctx}
(async()=>{const valid={user:'alice',machine:'alpha',provider:'codex',thread:tid};assert.deepEqual((await fixture(valid).api(path,{machine:'alpha'})).messages,[]);
for(const field of ['user','machine','provider','thread']){const bad={...valid,[field]:'wrong'};await assert.rejects(()=>fixture(bad).api(path,{machine:'alpha'}),undefined,'Mismatched '+field+' must be dropped')}
await assert.rejects(()=>fixture(valid,true).api(path,{machine:'alpha'}),undefined,'Explicit-machine read must also reject an account switch');
console.log('PASS history response binds authenticated account, canonical machine, provider, thread and drops an in-flight account change')})().catch(e=>{console.error(e);process.exitCode=1});
