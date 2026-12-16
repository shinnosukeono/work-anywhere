const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('apps/mobile/index.html','utf8').replace(/\r\n/g,'\n');
const id='11111111-1111-4111-8111-111111111111',formNotices={},formNoticeSeen={};
const ctx=vm.createContext({JSON,Map,Set,accountPreferencesUser:'alice',currentMachine:'alpha',formNotices,formNoticeSeen,selectedThread:{id,provider:'codex'},selectedProject:{provider:'codex'},projects:[],normalizeSourceMachine:m=>m||'alpha',sourceMachineId:(p,t)=>t._machine||p._machine||'alpha',threadMachineOf:()=> 'alpha',machineKey:(k,m)=>k+':'+(m||'alpha'),readActivity:()=>({}),localStorage:{setItem(){}},queueMicrotask(){},renderSidebar(){},renderActivity(){},cliBridge:()=>false,historyCacheIdentity:(thread,machine,provider)=>({user:ctx.accountPreferencesUser,machine:machine||'alpha',provider:provider||ctx.selectedThread.provider,thread})});
vm.runInContext(html.split('// BEGIN FORM ANSWER IDENTITY')[1].split('// END FORM ANSWER IDENTITY')[0],ctx);
if(html.includes('// BEGIN FORM NOTICE IDENTITY'))vm.runInContext(html.split('// BEGIN FORM NOTICE IDENTITY')[1].split('// END FORM NOTICE IDENTITY')[0],ctx);
for(const name of ['hasPendingForm','awaitingApproval','lastFormBoundary','syncFormNotice']){
 const start=html.indexOf('  function '+name+'('),next=html.indexOf('\n  function ',start+5),marker=html.indexOf('\n  // BEGIN HISTORY CACHE IDENTITY',start);let end=next<0?marker:marker>start?Math.min(next,marker):next;
 vm.runInContext(html.slice(start,end),ctx);
}
const entry={cacheUser:'alice',cacheSourceMachine:'alpha',cacheProvider:'codex',messages:[{id:'question',role:'assistant',questions:[{title:'Choose'}]}]};
ctx.syncFormNotice(id,entry);
assert.equal(ctx.hasPendingForm(id,'alpha','codex'),true);
assert.equal(ctx.hasPendingForm(id,'alpha','claude'),false,'Codex form must not flag Claude same UUID');
ctx.accountPreferencesUser='bob';assert.equal(ctx.hasPendingForm(id,'alpha','codex'),false,'Alice form must not flag Bob');ctx.syncFormNotice(id,entry);assert.equal(ctx.hasPendingForm(id,'alpha','codex'),false,'Late Alice history cannot refill Bob notices');
ctx.accountPreferencesUser='alice';assert.equal(ctx.hasPendingForm(id,'alpha','codex'),true);
ctx.projects=[{provider:'claude',threads:[{id,approvals_pending:1}]}];
assert.equal(ctx.awaitingApproval(id,'alpha','codex'),false,'Other tool approval cannot flag Codex');assert.equal(ctx.awaitingApproval(id,'alpha','claude'),true);assert.equal(ctx.awaitingApproval(id,'beta','claude'),false);
console.log('PASS notices bind verified account/machine/provider/thread; late foreign history and other-source approvals cannot cross');

const seenKey=ctx.formNoticeKey(id,'alpha','codex');formNoticeSeen[seenKey]=formNotices[seenKey];assert.equal(ctx.hasPendingForm(id,'alpha','codex'),false);
ctx.syncFormNotice(id,{...entry,cacheProvider:'claude'});assert.equal(ctx.hasPendingForm(id,'alpha','claude'),true,'Reading Codex form does not mark Claude form seen');
ctx.syncFormNotice(id,{...entry,messages:[]});assert.equal(ctx.hasPendingForm(id,'alpha','codex'),false);assert.equal(ctx.hasPendingForm(id,'alpha','claude'),true,'Codex completion does not clear Claude form');
formNotices['legacy-unknown']='question';ctx.syncFormNotice(id,{messages:[]});assert.equal(formNotices['legacy-unknown'],'question','Unbound legacy notice is preserved');
console.log('PASS viewed/completed forms do not clear other providers and unbound records remain untouched');
