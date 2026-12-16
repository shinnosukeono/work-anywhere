const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('apps/mobile/index.html','utf8'),id='11111111-1111-4111-8111-111111111111';
const writes=[],ctx=vm.createContext({JSON,Set,accountPreferencesUser:'alice',currentMachine:'alpha',answeredQuestions:{},postingForms:new Set(),normalizeSourceMachine:m=>m||'alpha',localStorage:{setItem:(k,v)=>writes.push([k,v])},historyCacheIdentity:(thread,machine,provider)=>({user:ctx.accountPreferencesUser,machine:machine||'alpha',provider:provider||'codex',thread})});
if(html.includes('// BEGIN FORM ANSWER IDENTITY'))vm.runInContext(html.split('// BEGIN FORM ANSWER IDENTITY')[1].split('// END FORM ANSWER IDENTITY')[0],ctx);else ctx.formAnswerKey=()=> 'question';
const key=ctx.formAnswerKey(id,'question','alpha','codex');ctx.answeredQuestions[key]=true;ctx.accountPreferencesUser='bob';
assert.equal(Boolean(ctx.answeredQuestions[ctx.formAnswerKey(id,'question','alpha','codex')]),false,'Bob same question ID must not inherit Alice answer');
ctx.accountPreferencesUser='alice';assert.notEqual(key,ctx.formAnswerKey(id,'question','alpha','claude'));assert.notEqual(key,ctx.formAnswerKey(id,'question','beta','codex'));assert.notEqual(key,ctx.formAnswerKey('other','question','alpha','codex'));
const info={threadId:id,formId:'question',user:'alice',provider:'codex',machine:'alpha',formAnswerKey:key};ctx.postingForms.add(key);ctx.accountPreferencesUser='bob';ctx.completeFormReceipt(info,'completed');assert.equal(ctx.postingForms.has(key),false);assert.equal(ctx.answeredQuestions[key],true);assert.equal(Boolean(ctx.answeredQuestions[ctx.formAnswerKey(id,'question','alpha','codex')]),false,'Late Alice receipt never marks Bob answered');
const forged={...info,provider:'claude'};assert.equal(ctx.formReceiptKey(forged),null);assert.equal(ctx.formReceiptKey({...info,formAnswerKey:undefined}),null,'Legacy unknown receipt not inferred');
const second=ctx.formAnswerKey(id,'second','alpha','codex');ctx.completeFormReceipt({...info,user:'bob',formId:'second',formAnswerKey:second},'failed');assert.equal(Boolean(ctx.answeredQuestions[second]),false,'Failed submission keeps form available');
console.log('PASS answers/posting receipts isolate account/machine/provider/thread/question, preserve legacy ambiguity and failed forms');

(async()=>{
 vm.runInContext(html.split('// BEGIN TRACKED JOB IDENTITY')[1].split('// END TRACKED JOB IDENTITY')[0],ctx);
 const start=html.indexOf('  function reflectDispatch('),end=html.indexOf('  function renderQuestions(',start);let calls=0,finish;
 Object.assign(ctx,{machineEpoch:1,selectedThread:{id,provider:'codex'},trackedJobs:{pending:{...info}},pendingNewJobId:null,pendingNewThreadId:null,pendingNewSource:null,saveTrackedJobs(){},queueSync(){},api:()=>{calls++;return new Promise(r=>finish=r)},renderQuestions(){throw Error('Must not render old source into Bob')},cliMode:()=>true});
 ctx.accountPreferencesUser='bob';vm.runInContext(html.slice(start,end),ctx);await ctx.pollTrackedJobs();assert.equal(calls,0,'Never poll Alice jobs authenticated as Bob');assert.ok(ctx.trackedJobs.pending,'Foreign job stays preserved');
 ctx.accountPreferencesUser='alice';const work=ctx.pollTrackedJobs();ctx.accountPreferencesUser='bob';finish({status:'completed',thread_id:id});await work;
 assert.equal(calls,1);assert.equal(ctx.answeredQuestions[key],true);assert.equal(Boolean(ctx.answeredQuestions[ctx.formAnswerKey(id,'question','alpha','codex')]),false);assert.equal(Object.keys(ctx.trackedJobs).length,0);
 console.log('PASS tracked form jobs preserve foreign-owner records and late authenticated receipts never update current-account UI');
})().catch(error=>{console.error(error);process.exitCode=1});
