const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('apps/mobile/index.html','utf8'),a=html.indexOf('  async function pollOtherMachines('),b=html.indexOf('  setInterval(()=>void pollOtherMachines()',a);let release;
const counts={api:0,apply:0,store:0,render:0};
const ctx=vm.createContext({paneHost:false,machinePollBusy:false,document:{hidden:false},accountPreferencesUser:'alice',machines:[{id:'host'},{id:'other'}],machineNotes:new Map(),multiMachine:()=>true,machineShown:id=>id==='host',api:()=>{counts.api++;return new Promise(r=>release=r)},activityStateFor:()=>({unread:{}}),applyActivity:()=>counts.apply++,storeActivity:()=>counts.store++,isRunning:()=>true,renderMachineSwitch:()=>counts.render++});
vm.runInContext(html.slice(a,b),ctx);
(async()=>{
 let work=ctx.pollOtherMachines();ctx.accountPreferencesUser='bob';release({viewer_user:'alice',projects:[{threads:[{}]}]});await work;
 assert.equal(counts.apply,0,'Late Alice activity must not enter Bob state');assert.equal(counts.store,0);assert.equal(ctx.machineNotes.size,0);assert.equal(counts.render,0);
 ctx.accountPreferencesUser='';const before=counts.api;await ctx.pollOtherMachines();assert.equal(counts.api,before,'Unconfirmed owner must not start secondary reads');
 ctx.accountPreferencesUser='alice';work=ctx.pollOtherMachines();release({viewer_user:'bob',projects:[{threads:[{}]}]});await work;assert.equal(counts.apply,0);assert.equal(ctx.machineNotes.size,0);
 work=ctx.pollOtherMachines();release({viewer_user:'alice',projects:[{threads:[{}]}]});await work;assert.equal(counts.apply,1);assert.equal(counts.store,1);assert.equal(ctx.machineNotes.get('other').running,1);
 const applied=counts.apply;ctx.machineNotes.clear();work=ctx.pollOtherMachines();ctx.machines=[{id:'host'}];release({viewer_user:'alice',projects:[{threads:[{}]}]});await work;assert.equal(counts.apply,applied);assert.equal(ctx.machineNotes.size,0,'Removed device cannot reappear from a stale response');
 ctx.machines=[{id:'host'},{id:'other'}];let reject;ctx.api=()=>new Promise((resolve,no)=>reject=no);work=ctx.pollOtherMachines();ctx.accountPreferencesUser='bob';reject(new Error('synthetic outage'));await work;assert.equal(ctx.machineNotes.size,0,'Late previous-owner failure cannot mark the new account offline');assert.equal(ctx.machinePollBusy,false);
 console.log('PASS secondary machine polling: frozen account, explicit viewer mismatch rejected, unknown owner skipped, valid activity persisted');
})().catch(e=>{console.error(e);process.exitCode=1});
