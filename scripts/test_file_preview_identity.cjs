const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('apps/mobile/index.html','utf8'),id='11111111-1111-4111-8111-111111111111',context={thread:id,machine:'alpha',viewerMachine:'alpha',user:'alice',epoch:1,provider:'codex'};
const ctx=vm.createContext({filePreviewContext:context,accountPreferencesUser:'alice',machineEpoch:1,selectedThread:{id,provider:'codex'},normalizeSourceMachine:m=>m||'alpha',threadMachineOf:()=> 'alpha'});
const a=html.indexOf('  function filePreviewCurrent('),b=html.indexOf('  function filePreviewLayout(',a);vm.runInContext(html.slice(a,b),ctx);
assert.equal(ctx.filePreviewCurrent(context),true);ctx.selectedThread={id,provider:'claude'};assert.equal(ctx.filePreviewCurrent(context),false,'Same UUID different tool cannot accept late preview bytes');ctx.selectedThread={id,provider:'codex'};ctx.accountPreferencesUser='bob';assert.equal(ctx.filePreviewCurrent(context),false);ctx.accountPreferencesUser='alice';ctx.machineEpoch++;assert.equal(ctx.filePreviewCurrent(context),false);
console.log('PASS preview response scope binds account/machine/epoch/provider/thread');
