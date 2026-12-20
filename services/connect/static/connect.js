'use strict';
const $ = id => document.getElementById(id);
const names = {codex:'Codex',claude:'Claude Code',gemini:'Antigravity (agy)'};
const tools = agents => agents.map(a=>names[a]).join('  ·  ');
const basePath=new URL(document.currentScript.src).pathname.slice(0,-'/connect.js'.length);
const mode={'/login':'login','/register':'register','/reset-password':'reset'}[location.pathname.slice(basePath.length)];
let pending=null, revision=0, current=null, noticeTimer, connected='', lastList='', loading=false;

function notify(message,ok=false){
  clearTimeout(noticeTimer);
  $('notice').hidden=false;
  $('notice').textContent=message;
  $('notice').className=ok?'ok':'';
  noticeTimer=setTimeout(()=>$('notice').hidden=true,5200);
}
async function api(path,body){
  const response=await fetch(basePath+'/api/'+path,{cache:'no-store',...(body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})});
  if(response.status===401 && !mode){location.replace(basePath+'/login');throw Error('请登录')}
  const result=await response.json();
  if(!response.ok)throw Error(result.error||'请求失败，请稍后重试');
  return result;
}
async function run(button,callback){
  if(button.disabled)return;
  button.disabled=true;
  try{await callback()}catch(error){notify(error.message)}finally{button.disabled=false}
}
function setupAuth(info){
  const login=mode==='login';
  const reset=mode==='reset';
  const email=$('email'),code=$('emailCode'),password=$('password'),send=$('getCode'),submit=$('submit');
  const error=$('formError'),hint=$('codeHint');
  $('title').textContent=login?'登录工作台':reset?'重置密码':'创建账户';
  document.title=$('title').textContent+' · Work Anywhere';
  $('intro').textContent=login?'连接自己的设备，继续上次的会话。':reset?'验证邮箱后设置新密码，其他浏览器将退出登录。':'注册后就能连接自己的电脑或服务器。';
  password.autocomplete=login?'current-password':'new-password';
  $('passLabel').textContent=login?'密码':reset?'新密码':'设置密码';
  const mailEnabled=info.require_email_code!==false;
  const needsCode=reset||(!login&&mailEnabled);
  $('codeField').hidden=!needsCode;
  code.required=needsCode;
  code.disabled=!needsCode;
  if(!mailEnabled&&!login)$('intro').textContent='邮箱仅用作登录名。暂不支持找回密码，请妥善保存密码。';
  submit.textContent=login?'登录':reset?'保存并登录':'创建账户';
  if(!login){
    $('toggle').href=basePath+'/login';
    $('toggle').textContent=reset?'返回登录':'已有账户？登录';
  }
  $('forgot').hidden=reset||!mailEnabled;

  const cooldowns=new Map();
  let timer,sending=false;
  function refreshSend(){
    clearTimeout(timer);
    const until=cooldowns.get(email.value.trim().toLowerCase());
    const left=Math.ceil(((until||0)-Date.now())/1000);
    send.disabled=sending||left>0;
    send.textContent=sending?'发送中…':left>0?left+' 秒重发':until?'重新发送':'发送验证码';
    if(left>0)timer=setTimeout(refreshSend,1000);
  }
  email.oninput=()=>{
    code.value=hint.textContent=error.textContent='';
    refreshSend();
  };
  send.onclick=async()=>{
    if(!email.reportValidity()||send.disabled)return;
    const target=email.value.trim().toLowerCase();
    sending=true;
    hint.textContent=error.textContent='';
    refreshSend();
    try{
      await api('auth/code',{email:target,purpose:mode});
      cooldowns.set(target,Date.now()+60000);
      if(email.value.trim().toLowerCase()===target){
        hint.textContent=reset?'若邮箱已注册，请在 10 分钟内输入验证码。':'验证码已发送，10 分钟内有效。';
        code.value='';
        code.focus();
      }
    }catch(e){error.textContent=e.message}
    finally{sending=false;refreshSend()}
  };
  $('credentials').onsubmit=async e=>{
    e.preventDefault();
    if(submit.disabled||sending)return;
    error.textContent='';
    submit.disabled=true;
    try{
      const credentials={email:email.value,password:password.value};
      if(needsCode)credentials.code=code.value;
      await api('auth/'+mode,credentials);
      password.value=code.value='';
      location.replace(basePath+'/');
    }catch(e){error.textContent=e.message;submit.disabled=false}
  };
}
$('logout').onclick=()=>run($('logout'),async()=>{
  await api('auth/logout',{});
  await clearConnectStorage();
  location.replace(basePath+'/login');
});
let verificationUntil=0, verificationSending=false, verificationTimer;
function refreshVerificationSend(){
  clearTimeout(verificationTimer);
  const left=Math.ceil((verificationUntil-Date.now())/1000),button=$('sendVerification');
  button.disabled=verificationSending||left>0;
  button.textContent=verificationSending?'发送中…':left>0?left+' 秒重发':'发送验证码';
  if(left>0)verificationTimer=setTimeout(refreshVerificationSend,1000);
}
$('sendVerification').onclick=async()=>{
  if($('sendVerification').disabled||!$('verificationPassword').reportValidity())return;
  verificationSending=true;refreshVerificationSend();
  try{
    await api('auth/verification-code',{password:$('verificationPassword').value});
    verificationUntil=Date.now()+60000;
    $('verificationHint').textContent='验证码已发送，10 分钟内有效。';
  }catch(error){$('verificationHint').textContent=error.message}
  finally{verificationSending=false;refreshVerificationSend()}
};
$('verifyEmail').onsubmit=event=>{
  event.preventDefault();
  run($('confirmVerification'),async()=>{
    await api('auth/verify-email',{password:$('verificationPassword').value,code:$('verificationCode').value});
    $('verificationPassword').value=$('verificationCode').value='';
    notify('邮箱已验证，之后可以通过邮件找回密码。',true);
    await refresh();
  });
};
$('add').onclick=()=>run($('add'),async()=>{await api('devices/invite',{});connected='';await refresh()});
$('cancel').onclick=()=>run($('cancel'),async()=>{await api('devices/cancel',{ticket:pending.ticket});await refresh()});
let windowsInstall = (navigator.userAgentData?.platform || navigator.platform || '').startsWith('Win');
function showInstallCommand(windows){
  windowsInstall=windows;
  const useWindows=windows && !!pending?.windows_command;
  $('windowsInstall').hidden=!pending?.windows_command;
  $('windowsInstall').setAttribute('aria-pressed',String(useWindows));
  $('unixInstall').setAttribute('aria-pressed',String(!useWindows));
  $('windowsHint').hidden=!useWindows;
  $('unixHint').hidden=useWindows;
  $('installGuide').textContent=useWindows
    ? '用运行 Agent 的账号，在项目目录打开普通 PowerShell，执行下方命令。请勿以管理员身份运行。'
    : '用运行 Agent 的普通账号，在项目目录打开 Bash 执行下方命令。';
  $('encryptionOption').hidden=useWindows;
  const encrypted=!useWindows&&$('enableEncryption').checked;
  $('encryptionHint').hidden=!encrypted;
  const command=useWindows?pending.windows_command:pending.command+(encrypted?' --e2ee':'');
  if($('command').textContent!==command){
    $('command').textContent=command;
    $('copy').textContent='复制命令';
  }
}
$('enableEncryption').onchange=()=>showInstallCommand(windowsInstall);
$('windowsInstall').onclick=()=>showInstallCommand(true);
$('unixInstall').onclick=()=>showInstallCommand(false);
$('copy').onclick=async()=>{
  try{
    await navigator.clipboard.writeText($('command').textContent);
    $('copy').textContent='已复制';
    setTimeout(()=>$('copy').textContent='复制命令',2200);
  }catch{getSelection().selectAllChildren($('command'));notify('命令已选中，请手动复制',true)}
};
$('approve').onsubmit=e=>{
  e.preventDefault();
  run($('confirm'),async()=>{
    const result=await api('devices/confirm',{ticket:pending.ticket,code:$('pairCode').value});
    connected=result.device;
    $('pairCode').value='';
    notify('已绑定，正在等待设备连接。',true);
    await refresh();
  });
};
function edit(device,rename){
  current={device,rename};
  $('edit').querySelector('h2').textContent=rename?'修改设备名称':'解绑设备';
  $('edit').querySelector('p').textContent=rename?'设置便于你识别的名称。':'确认解绑「'+device.label+'」？网页将无法再访问它，已提交到设备的任务仍可能继续执行。';
  $('label').hidden=!rename;
  $('label').required=rename;
  $('label').value=device.label;
  $('save').textContent=rename?'保存':'确认解绑';
  $('save').classList.toggle('danger',!rename);
  $('edit').showModal();
  if(rename)$('label').select();
}
$('close').onclick=()=>$('edit').close();
$('manage').onsubmit=e=>{
  e.preventDefault();
  run($('save'),async()=>{
    const {device,rename}=current;
    await api('devices/'+(rename?'rename':'revoke'),{device:device.id,label:$('label').value.trim()});
    $('edit').close();
    if(!rename)await connectPairing(device.id,null).catch(()=>{});
    if(!rename && connected===device.id)connected='';
    await refresh();
  });
};
function card(device){
  const node=$('device').content.firstElementChild.cloneNode(true);
  const waiting=connected===device.id&&!device.online;
  node.classList.toggle('online',device.online);
  node.querySelector('h2').textContent=device.label;
  node.querySelector('.name span').textContent=device.online?'在线':waiting?'正在连接':'离线';
  const client=device.version?'v'+device.version:'';
  node.querySelector('p').textContent=[device.encrypted?'端到端加密':'',device.platform,tools(device.agents),client].filter(Boolean).join(' · ');
  const hint=node.querySelector('small');
  hint.hidden=device.online;
  hint.textContent=waiting?'请保持安装终端打开，设备上线后即可使用。':'请检查设备网络，并在设备上启动 Work Anywhere。';
  const link=node.querySelector('a');
  if(device.online)link.href=basePath+'/d/'+device.id;
  else link.setAttribute('aria-disabled','true');
  node.querySelector('.rename').onclick=()=>edit(device,true);
  node.querySelector('.unlink').onclick=()=>edit(device,false);
  return node;
}
async function refresh(){
  if($('logout').disabled)return;
  const request=++revision;
  const data=await api('devices');
  if(request!==revision)return;
  $('emailLabel').textContent=data.email;
  $('emailRecovery').hidden=data.email_verified!==false;
  $('verifyEmail').hidden=!data.require_email_code;
  $('verificationInfo').textContent=data.require_email_code?
    '验证码将发送至 '+data.email+'。验证需要原登录密码，已绑定的设备不受影响。':
    '当前服务暂未开放邮件验证和密码找回，请妥善保存登录密码。';
  const list=data.devices;
  const target=list.find(d=>d.online)||list[0];
  $('openTasks').hidden=!target;
  if(target)$('openTasks').href=basePath+'/d/'+target.id+'#tasks';
  else $('openTasks').removeAttribute('href');
  if(connected && list.some(d=>d.id===connected&&d.online)){
    connected='';
    notify('设备已上线，可以打开工作台。',true);
  }
  $('summary').textContent=list.length?list.filter(d=>d.online).length+' 台在线，共 '+list.length+' 台':'尚未连接设备';
  const before=pending;
  pending=data.pending;
  $('pairing').hidden=!pending;
  $('add').hidden=!!pending;
  $('empty').hidden=!!pending||list.length>0;
  if(pending){
    const claimed=!!pending.device;
    $('installStep').hidden=claimed;
    $('approve').hidden=!claimed;
    $('pairTitle').textContent=claimed?'核对设备，完成绑定':'连接电脑或服务器';
    if(!claimed)showInstallCommand(windowsInstall);
    $('pendingState').textContent=claimed?'等待确认':'等待设备安装';
    const remaining=Math.max(0,pending.expires-data.now);
    $('clock').textContent=String(Math.floor(remaining/60)).padStart(2,'0')+':'+String(remaining%60).padStart(2,'0');
    if(claimed){
      $('identity').textContent=pending.label+'  ·  '+tools(pending.agents);
      if(before?.device!==pending.device){$('pairCode').value='';$('pairCode').focus()}
    }
  }else if(before && !connected && !list.some(d=>d.id===before.device) && before.expires<=data.now){
    notify('绑定请求已过期，请重新添加设备。');
  }
  const signature=JSON.stringify([list,connected]);
  if(signature!==lastList){
    lastList=signature;
    $('devices').replaceChildren(...list.map(card));
  }
  $('home').hidden=$('account').hidden=false;
}
async function poll(){
  if(!document.hidden&&!loading){
    loading=true;
    try{await refresh()}catch(error){$('summary').textContent='暂时无法刷新，正在重试…'}
    finally{loading=false}
  }
  setTimeout(poll,pending||connected||!lastList?1000:5000);
}
async function main(){
  if(mode){
    const info=await api('auth/session');
    setupAuth(info);
    $('auth').hidden=false;
    if(location.search)notify('第三方登录未完成，请确认授权账号有已验证的邮箱。');
    $('demo').hidden=!info.demo||info.require_email_code===false;
    $('oauth').hidden=!info.providers.length;
    for(const provider of info.providers)$(provider).hidden=false;
  }else{
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh().catch(()=>{})});
    poll();
  }
}
main().catch(error=>notify(error.message));
