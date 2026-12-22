'use strict';
// BEGIN shared language runtime
// Bind static labels before any user data is rendered. Dynamic views call
// uiText only on UI strings, never on a rendered message or a project name.
function initLanguage(labels) {
  const key = 'wa-ui-language';
  let language;
  try { language = localStorage.getItem(key) } catch {}
  // Without a saved choice: the language this install's server sets on <html>, else Simplified Chinese.
  if (!['zh-CN', 'en', 'ja'].includes(language)) language = document.documentElement.dataset.defaultLanguage;
  if (!['zh-CN', 'en', 'ja'].includes(language)) language = 'zh-CN';
  const index = ['en', 'ja'].indexOf(language);
  document.documentElement.lang = language;
  function translate(text) {
    if (index < 0 || typeof text !== 'string') return text;
    const source = text.trim();
    const pair = Object.hasOwn(labels, source) && labels[source];
    if (!pair) return text;
    const label = pair[index];
    const offset = text.indexOf(source);
    const before = text.slice(0, offset), after = text.slice(offset + source.length);
    return (before && label.startsWith(' ') ? before.trimEnd() : before) + label +
      (after && label.endsWith(' ') ? after.trimStart() : after);
  }
  function apply(root) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      if (node.nodeType === Node.TEXT_NODE) {
        if (node.parentElement?.matches('style,script,code,pre,textarea,[translate=no]')) continue;
        const text = translate(node.data);
        if (node.data !== text) node.data = text;
      } else {
        for (const attr of ['aria-label','aria-description','placeholder','title','label','alt']) {
          if (node.hasAttribute(attr)) node.setAttribute(attr, translate(node.getAttribute(attr)));
        }
        if (node.tagName === 'TEMPLATE') apply(node.content);
      }
    }
  }
  if (index >= 0) apply(document);
  document.documentElement.classList.remove('wa-translating');
  const select = document.getElementById('uiLanguage');
  if (select) {
    select.value = language;
    select.onchange = () => {
      const next = select.value;
      if (next === language) return;
      if (translate.beforeChange && !translate.beforeChange()) {
        select.value = language;
        return;
      }
      try { localStorage.setItem(key, next) }
      catch {
        select.value = language;
        alert(translate('无法保存语言设置，请允许浏览器使用本地存储。'));
        return;
      }
      location.reload();
    };
  }
  translate.format = (source, values) => translate(source).replace(/[{](\w+)[}]/g,
    (token, name) => Object.hasOwn(values, name) ? String(values[name]) : token);
  translate.applyLabels = apply;
  return translate;
}
// END shared language runtime
const uiText = initLanguage({
  "退出": ["Sign out","ログアウト"],
  "登录工作台": ["Sign in","ログイン"],
  "连接自己的设备，继续上次的会话。": ["Connect your device to pick up where you left off.","デバイスに接続して前回の続きから再開できます。"],
  "邮箱": ["Email","メールアドレス"],
  "邮箱验证码": ["Email verification code","メール認証コード"],
  "10 位验证码": ["10-digit code","10 桁のコード"],
  "发送验证码": ["Send code","コードを送信"],
  "密码": ["Password","パスワード"],
  "至少 10 个字符": ["At least 10 characters","10 文字以上"],
  "登录": ["Sign in","ログイン"],
  "账户": ["Account","アカウント"],
  "创建账户": ["Create account","アカウントを作成"],
  "忘记密码": ["Forgot password?","パスワードを忘れた方"],
  "或使用以下账户继续": ["Or continue with","他のアカウントで続ける"],
  "本机测试模式 · 验证码写入服务端 test-mail.txt": ["Local demo · Codes are written to test-mail.txt on the server","ローカルテスト · コードはサーバーの test-mail.txt に保存されます"],
  "工作流程示意": ["Example workflow","利用イメージ"],
  "离开电脑，": ["Away from your desk?","席を離れても、"],
  "也能接着做。": ["Keep working.","作業の続きができます。"],
  "代码和 Agent 留在你的设备上。": ["Your code and agents stay on your device.","コードとエージェントは手元のデバイスに残ります。"],
  "用浏览器查看进度，发出下一条指令。": ["Check progress and send instructions from your browser.","ブラウザから進捗を確認し、次の指示を出せます。"],
  "我的开发机": ["My dev machine","開発用 PC"],
  "在线": ["Online","オンライン"],
  "测试通过": ["Tests passed","テスト成功"],
  "等待回复": ["Awaiting reply","返信待ち"],
  "继续检查下一组用例": ["Check the next set of tests","次のテストを確認して"],
  "我的设备": ["My devices","デバイス一覧"],
  "正在读取设备…": ["Loading devices…","デバイスを取得中…"],
  "＋ 添加设备": ["＋ Add device","＋ デバイスを追加"],
  "验证邮箱，开启密码找回": ["Verify email to enable password recovery","メールを認証してパスワード再設定を有効化"],
  "原登录密码": ["Current password","現在のパスワード"],
  "验证邮箱": ["Verify email","メールを認証"],
  "连接电脑或服务器": ["Connect a computer or server","PC やサーバーに接続"],
  "取消绑定": ["Cancel pairing","ペアリングをキャンセル"],
  "Agent 所在系统": ["Agent platform","エージェントの OS"],
  "启用端到端加密": ["Enable end-to-end encryption","エンドツーエンド暗号化を有効にする"],
  "浏览器需用本机生成的密钥解锁。缺少依赖时，将通过 Python venv 和 pip 安装 cryptography 与 qrcode。": ["Unlock this browser with the key generated on your device. Missing cryptography and qrcode packages are installed with Python venv and pip.","デバイスで生成した鍵でブラウザのロックを解除します。必要に応じて Python venv と pip で cryptography と qrcode をインストールします。"],
  "用运行 Agent 的普通账号，在项目目录打开 Bash 执行下方命令。": ["Open Bash in the project folder as the regular user who runs the agent. Run the command below.","エージェントを実行する一般ユーザーで、プロジェクト内の Bash から以下を実行します。"],
  "复制命令": ["Copy command","コマンドをコピー"],
  "需要 Python 3.10+ 和已登录的 Claude Code 或 Codex。Linux 和 WSL 还支持 agy。macOS 为试用版。去掉 --autostart 可跳过登录自启。": ["Requires Python 3.10+ and a signed-in Claude Code or Codex CLI. Linux and WSL also support agy. macOS is in beta. Remove --autostart to skip launch at sign-in.","Python 3.10 以上とログイン済みの Claude Code または Codex が必要です。Linux と WSL は agy にも対応し、macOS は試用版です。自動起動を無効にするには --autostart を削除します。"],
  "Windows 试用版 · x64 / ARM64。首次自动下载约 11 MB 的 Python 环境。请先在本机登录 Claude Code、Codex 或 Antigravity CLI。去掉 -Autostart 可跳过登录自启。如果 Agent 在 WSL 中运行，请切换到 WSL 命令。": ["Windows beta · x64 / ARM64. First run downloads about 11 MB of Python files. Sign in locally to Claude Code, Codex or Antigravity CLI first. Remove -Autostart to skip launch at sign-in. For agents running in WSL, use the WSL command.","Windows 試用版 · x64 / ARM64。初回に約 11 MB の Python 環境を取得します。先に Claude Code、Codex、Antigravity CLI のいずれかにログインしてください。自動起動しない場合は -Autostart を削除します。WSL 上で実行する場合は WSL 用のコマンドを使います。"],
  "设备绑定码": ["Pairing code","ペアリングコード"],
  "终端显示的 6 位数字": ["6 digits shown in the terminal","ターミナルに表示された 6 桁の数字"],
  "确认绑定": ["Confirm pairing","ペアリングを確定"],
  "仅绑定自己的设备。此账号将能查看该系统用户的会话、操作文件和运行命令。": ["Pair only your own devices. This account will have access to the system user’s sessions, files and command execution.","自分のデバイスだけを登録してください。このアカウントから OS ユーザーのセッションの閲覧、ファイル操作、コマンド実行が可能になります。"],
  "连接第一台设备": ["Connect your first device","最初のデバイスを接続"],
  "复制安装命令，在设备上运行，再输入终端显示的绑定码。": ["Copy and run the install command on the device, then enter the pairing code shown in the terminal.","インストールコマンドをコピーしてデバイスで実行し、表示されたコードを入力します。"],
  "连接后，可以在手机或电脑浏览器中查看已有的 Agent 会话。": ["Once connected, view existing agent sessions in a mobile or desktop browser.","接続すると、スマホや PC のブラウザで既存のセッションを閲覧できます。"],
  "任务中心": ["Tasks","タスク"],
  "查看所有设备的任务 →": ["View tasks on all devices →","全デバイスのタスクを表示 →"],
  "改名": ["Rename","名前を変更"],
  "解绑": ["Unpair","解除"],
  "打开工作台": ["Open workspace","ワークスペースを開く"],
  "设备名称": ["Device name","デバイス名"],
  "取消": ["Cancel","キャンセル"],
  "保存": ["Save","保存"],
  "第三方登录未完成，请确认授权账号有已验证的邮箱。": ["Third-party sign-in failed. Check that the linked account has a verified email address.","外部アカウントでのログインが完了しませんでした。メール認証をご確認ください。"],
  "暂时无法刷新，正在重试…": ["Refresh failed. Retrying…","更新できません。再試行中…"],
  "绑定请求已过期，请重新添加设备。": ["Pairing request expired. Add the device again.","期限切れです。デバイスを再度追加してください。"],
  "等待设备安装": ["Waiting for installation","インストール待ち"],
  "等待确认": ["Awaiting confirmation","確認待ち"],
  "核对设备，完成绑定": ["Review device and finish pairing","デバイスを確認して登録"],
  "尚未连接设备": ["No devices yet","未接続"],
  "台": [" devices"," 台"],
  "台在线，共": [" online out of "," 台がオンライン、合計 "],
  "设备已上线，可以打开工作台。": ["Device online. You can open the workspace.","オンラインになりました。ワークスペースを開けます。"],
  "当前服务暂未开放邮件验证和密码找回，请妥善保存登录密码。": ["Email verification and password recovery are unavailable. Keep your password safe.","現在、メール認証とパスワード再設定は利用できません。パスワードを大切に保管してください。"],
  "。验证需要原登录密码，已绑定的设备不受影响。": [". Enter your current password to verify. Paired devices are unaffected.","です。認証には現在のパスワードが必要です。登録済みのデバイスには影響しません。"],
  "验证码将发送至": ["We’ll send a code to","コードの送信先は"],
  "请检查设备网络，并在设备上启动 Work Anywhere。": ["Check the network and start Work Anywhere on the device.","ネットワークを確認し、デバイスで Work Anywhere を起動してください。"],
  "请保持安装终端打开，设备上线后即可使用。": ["Keep the install terminal open until the device comes online.","オンラインになるまでインストール用ターミナルを開いたままにしてください。"],
  "端到端加密": ["End-to-end encrypted","エンドツーエンド暗号化"],
  "离线": ["Offline","オフライン"],
  "正在连接": ["Connecting to ","接続中 "],
  "确认解绑": ["Unpair","解除する"],
  "」？网页将无法再访问它，已提交到设备的任务仍可能继续执行。": ["”? You’ll lose web access to this device. Tasks already submitted may continue running.","」の登録を解除しますか？ウェブからアクセスできなくなります。送信済みのタスクは続行される場合があります。"],
  "确认解绑「": ["Unpair “","「"],
  "设置便于你识别的名称。": ["Choose a name you’ll recognize.","わかりやすい名前を入力してください。"],
  "解绑设备": ["Unpair device","ペアリングを解除"],
  "修改设备名称": ["Rename device","デバイス名を変更"],
  "已绑定，正在等待设备连接。": ["Paired. Waiting for connection.","登録しました。接続待ちです。"],
  "命令已选中，请手动复制": ["Command selected. Copy it manually.","選択しました。手動でコピーしてください"],
  "已复制": ["Copied","コピーしました"],
  "用运行 Agent 的账号，在项目目录打开普通 PowerShell，执行下方命令。请勿以管理员身份运行。": ["Open a regular PowerShell window in the project folder as the user who runs the agent. Run the command below without administrator privileges.","エージェントの実行ユーザーでプロジェクト内に通常の PowerShell を開き、以下を実行します。管理者権限は使わないでください。"],
  "邮箱已验证，之后可以通过邮件找回密码。": ["Email verified. You can now reset your password by email.","認証しました。メールでパスワードを再設定できます。"],
  "验证码已发送，10 分钟内有效。": ["Code sent. Valid for 10 minutes.","コードを送信しました。10 分間有効です。"],
  "秒重发": ["s to resend","秒後に再送"],
  "发送中…": ["Sending…","送信中…"],
  "若邮箱已注册，请在 10 分钟内输入验证码。": ["If registered, enter the emailed code within 10 minutes.","登録済みの場合、メールのコードを 10 分以内に入力してください。"],
  "重新发送": ["Resend","再送"],
  "已有账户？登录": ["Have an account? Sign in","登録済みの方はログイン"],
  "返回登录": ["Back to sign-in","ログインに戻る"],
  "保存并登录": ["Save and sign in","保存してログイン"],
  "邮箱仅用作登录名。暂不支持找回密码，请妥善保存密码。": ["Email is used only to sign in. Password recovery is unavailable. Keep your password safe.","メールアドレスはログイン専用です。パスワードは再設定できないため、大切に保管してください。"],
  "设置密码": ["Set password","パスワードを設定"],
  "新密码": ["New password","新しいパスワード"],
  "注册后就能连接自己的电脑或服务器。": ["Create an account to connect your computer or server.","アカウントを作成すると PC やサーバーに接続できます。"],
  "验证邮箱后设置新密码，其他浏览器将退出登录。": ["Verify your email and set a new password. Other browsers will be signed out.","メールを認証して新しいパスワードを設定します。他のブラウザからはログアウトします。"],
  "重置密码": ["Reset password","パスワードを再設定"],
  "请求失败，请稍后重试": ["Request failed. Try again later.","リクエストに失敗しました。後でもう一度お試しください"],
  "请登录": ["Sign in first","ログインしてください"],
  "不支持此操作": ["Unsupported action","未対応の操作です"],
  "不支持这种请求编码": ["Unsupported encoding","未対応のエンコードです"],
  "原密码不正确": ["Incorrect current password","現在のパスワードが違います"],
  "头像大小无效": ["Invalid avatar size","画像サイズが無効です"],
  "安装命令已使用或过期，请在网站重新生成": ["Generate a new install command. This one was used or expired.","使用済みか期限切れです。新しいコマンドを発行してください"],
  "密码需为 10 到 256 个字符": ["Use 10 to 256 characters for your password.","パスワードは 10～256 文字で入力してください"],
  "暂未开放邮件验证和密码找回": ["Email verification and password reset are unavailable.","メール認証とパスワード再設定は現在利用できません"],
  "此邮箱已注册，请直接登录": ["Email already registered. Sign in instead.","登録済みのメールアドレスです。ログインしてください"],
  "没有可重置的账号": ["No account to reset","再設定できるアカウントがありません"],
  "登录已失效，请重试": ["Sign-in expired. Retry.","ログインの期限切れです。再試行してください"],
  "登录状态已更改，请重新登录": ["Session changed. Sign in again.","ログイン状態が変わりました。再度ログインしてください"],
  "站点地址不匹配": ["Site address mismatch","サイトのアドレスが一致しません"],
  "绑定码不正确，请核对设备终端显示的数字": ["Invalid pairing code. Check the digits in your terminal.","ペアリングコードが違います。ターミナルの数字を確認してください"],
  "绑定请求已失效，请重新添加设备": ["Pairing expired. Add the device again.","期限切れです。デバイスを追加し直してください"],
  "设备不存在或已解绑": ["Device missing or unpaired","デバイスがないか登録解除済みです"],
  "设备名称需为 1 到 60 个可显示字符": ["Use 1 to 60 visible characters for the device name.","デバイス名は表示可能な 1～60 文字にしてください"],
  "设备授权已失效": ["Device authorization expired","デバイスの認証期限が切れました"],
  "设备离线，请检查客户端连接": ["Device offline. Check the client connection.","オフラインです。接続を確認してください"],
  "设备繁忙，请稍后重试": ["Device busy. Try again later.","デバイスが使用中です。後でお試しください"],
  "设备返回异常": ["Unexpected device response","デバイスから予期しない応答がありました"],
  "该账号仅支持使用原密码登录": ["Sign in with your original password.","元のパスワードでログインしてください"],
  "请先登录": ["Sign in first","先にログインしてください"],
  "请填写原登录密码": ["Enter your current password.","現在のパスワードを入力してください"],
  "请填写有效的邮箱地址": ["Enter a valid email address.","有効なメールアドレスを入力してください"],
  "请求来源不匹配": ["Request origin mismatch","リクエスト元が一致しません"],
  "请求格式错误": ["Invalid request","リクエストが無効です"],
  "请求过于频繁": ["Too many requests","リクエストが多すぎます"],
  "请求过于频繁，请稍后再试": ["Too many requests. Try again later.","リクエストが多すぎます。後でお試しください"],
  "账号已更改": ["Account changed","アカウントが変わりました"],
  "账号状态已更改，请刷新重试": ["Account changed. Refresh and retry.","アカウントが変更されました。更新してください"],
  "邮箱已验证": ["Email already verified","メールは認証済みです"],
  "邮箱或密码不正确": ["Incorrect email or password","メールアドレスまたはパスワードが違います"],
  "验证码无效或已过期，请重新获取": ["Invalid or expired code. Request another one.","コードが無効か期限切れです。再取得してください"],
  "验证码邮件暂时无法发送，请稍后再试": ["Cannot send the code. Try again later.","コードを送信できません。後でお試しください"],
  "验证请求无效": ["Invalid verification request","認証リクエストが無効です"],
  "界面语言": ["Language","表示言語"],
  "无法保存语言设置，请允许浏览器使用本地存储。": ["Allow local storage to save your language preference.","言語を保存するにはブラウザのローカルストレージを許可してください。"],
  "有未保存的输入，切换语言会重新加载页面。要放弃输入并继续吗？": ["Changing language reloads the page. Discard unsaved input and continue?","言語を変更するとページが再読み込みされます。入力内容を破棄して続けますか？"]
});
uiText.beforeChange = () => !Array.from(document.querySelectorAll('input:not([type=checkbox]):not([type=radio]),textarea')).some(el => el.value !== el.defaultValue) || confirm(uiText('有未保存的输入，切换语言会重新加载页面。要放弃输入并继续吗？'));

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
  if(response.status===401 && !mode){location.replace(basePath+'/login');throw Error(uiText('请登录'))}
  const result=await response.json();
  if(!response.ok)throw Error(uiText(result.error)||uiText('请求失败，请稍后重试'));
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
  $('title').textContent=login?uiText('登录工作台'):reset?uiText('重置密码'):uiText('创建账户');
  document.title=$('title').textContent+' · Work Anywhere';
  $('intro').textContent=login?uiText('连接自己的设备，继续上次的会话。'):reset?uiText('验证邮箱后设置新密码，其他浏览器将退出登录。'):uiText('注册后就能连接自己的电脑或服务器。');
  password.autocomplete=login?'current-password':'new-password';
  $('passLabel').textContent=login?uiText('密码'):reset?uiText('新密码'):uiText('设置密码');
  const mailEnabled=info.require_email_code!==false;
  const needsCode=reset||(!login&&mailEnabled);
  $('codeField').hidden=!needsCode;
  code.required=needsCode;
  code.disabled=!needsCode;
  if(!mailEnabled&&!login)$('intro').textContent=uiText('邮箱仅用作登录名。暂不支持找回密码，请妥善保存密码。');
  submit.textContent=login?uiText('登录'):reset?uiText('保存并登录'):uiText('创建账户');
  if(!login){
    $('toggle').href=basePath+'/login';
    $('toggle').textContent=reset?uiText('返回登录'):uiText('已有账户？登录');
  }
  $('forgot').hidden=reset||!mailEnabled;

  const cooldowns=new Map();
  let timer,sending=false;
  function refreshSend(){
    clearTimeout(timer);
    const until=cooldowns.get(email.value.trim().toLowerCase());
    const left=Math.ceil(((until||0)-Date.now())/1000);
    send.disabled=sending||left>0;
    send.textContent=sending?uiText('发送中…'):left>0?left+uiText(' 秒重发'):until?uiText('重新发送'):uiText('发送验证码');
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
        hint.textContent=reset?uiText('若邮箱已注册，请在 10 分钟内输入验证码。'):uiText('验证码已发送，10 分钟内有效。');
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
  button.textContent=verificationSending?uiText('发送中…'):left>0?left+uiText(' 秒重发'):uiText('发送验证码');
  if(left>0)verificationTimer=setTimeout(refreshVerificationSend,1000);
}
$('sendVerification').onclick=async()=>{
  if($('sendVerification').disabled||!$('verificationPassword').reportValidity())return;
  verificationSending=true;refreshVerificationSend();
  try{
    await api('auth/verification-code',{password:$('verificationPassword').value});
    verificationUntil=Date.now()+60000;
    $('verificationHint').textContent=uiText('验证码已发送，10 分钟内有效。');
  }catch(error){$('verificationHint').textContent=error.message}
  finally{verificationSending=false;refreshVerificationSend()}
};
$('verifyEmail').onsubmit=event=>{
  event.preventDefault();
  run($('confirmVerification'),async()=>{
    await api('auth/verify-email',{password:$('verificationPassword').value,code:$('verificationCode').value});
    $('verificationPassword').value=$('verificationCode').value='';
    notify(uiText('邮箱已验证，之后可以通过邮件找回密码。'),true);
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
    ? uiText('用运行 Agent 的账号，在项目目录打开普通 PowerShell，执行下方命令。请勿以管理员身份运行。')
    : uiText('用运行 Agent 的普通账号，在项目目录打开 Bash 执行下方命令。');
  $('encryptionOption').hidden=useWindows;
  const encrypted=!useWindows&&$('enableEncryption').checked;
  $('encryptionHint').hidden=!encrypted;
  const command=useWindows?pending.windows_command:pending.command+(encrypted?' --e2ee':'');
  if($('command').textContent!==command){
    $('command').textContent=command;
    $('copy').textContent=uiText('复制命令');
  }
}
$('enableEncryption').onchange=()=>showInstallCommand(windowsInstall);
$('windowsInstall').onclick=()=>showInstallCommand(true);
$('unixInstall').onclick=()=>showInstallCommand(false);
$('copy').onclick=async()=>{
  try{
    await navigator.clipboard.writeText($('command').textContent);
    $('copy').textContent=uiText('已复制');
    setTimeout(()=>$('copy').textContent=uiText('复制命令'),2200);
  }catch{getSelection().selectAllChildren($('command'));notify(uiText('命令已选中，请手动复制'),true)}
};
$('approve').onsubmit=e=>{
  e.preventDefault();
  run($('confirm'),async()=>{
    const result=await api('devices/confirm',{ticket:pending.ticket,code:$('pairCode').value});
    connected=result.device;
    $('pairCode').value='';
    notify(uiText('已绑定，正在等待设备连接。'),true);
    await refresh();
  });
};
function edit(device,rename){
  current={device,rename};
  $('edit').querySelector('h2').textContent=rename?uiText('修改设备名称'):uiText('解绑设备');
  $('edit').querySelector('p').textContent=rename?uiText('设置便于你识别的名称。'):uiText('确认解绑「')+device.label+uiText('」？网页将无法再访问它，已提交到设备的任务仍可能继续执行。');
  $('label').hidden=!rename;
  $('label').required=rename;
  $('label').value=device.label;
  $('save').textContent=rename?uiText('保存'):uiText('确认解绑');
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
  node.querySelector('.name span').textContent=device.online?uiText('在线'):waiting?uiText('正在连接'):uiText('离线');
  const client=device.version?'v'+device.version:'';
  node.querySelector('p').textContent=[device.encrypted?uiText('端到端加密'):'',device.platform,tools(device.agents),client].filter(Boolean).join(' · ');
  const hint=node.querySelector('small');
  hint.hidden=device.online;
  hint.textContent=waiting?uiText('请保持安装终端打开，设备上线后即可使用。'):uiText('请检查设备网络，并在设备上启动 Work Anywhere。');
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
    uiText('验证码将发送至 ')+data.email+uiText('。验证需要原登录密码，已绑定的设备不受影响。'):
    uiText('当前服务暂未开放邮件验证和密码找回，请妥善保存登录密码。');
  const list=data.devices;
  const target=list.find(d=>d.online)||list[0];
  $('openTasks').hidden=!target;
  if(target)$('openTasks').href=basePath+'/d/'+target.id+'#tasks';
  else $('openTasks').removeAttribute('href');
  if(connected && list.some(d=>d.id===connected&&d.online)){
    connected='';
    notify(uiText('设备已上线，可以打开工作台。'),true);
  }
  $('summary').textContent=list.length?list.filter(d=>d.online).length+uiText(' 台在线，共 ')+list.length+uiText(' 台'):uiText('尚未连接设备');
  const before=pending;
  pending=data.pending;
  $('pairing').hidden=!pending;
  $('add').hidden=!!pending;
  $('empty').hidden=!!pending||list.length>0;
  if(pending){
    const claimed=!!pending.device;
    $('installStep').hidden=claimed;
    $('approve').hidden=!claimed;
    $('pairTitle').textContent=claimed?uiText('核对设备，完成绑定'):uiText('连接电脑或服务器');
    if(!claimed)showInstallCommand(windowsInstall);
    $('pendingState').textContent=claimed?uiText('等待确认'):uiText('等待设备安装');
    const remaining=Math.max(0,pending.expires-data.now);
    $('clock').textContent=String(Math.floor(remaining/60)).padStart(2,'0')+':'+String(remaining%60).padStart(2,'0');
    if(claimed){
      $('identity').textContent=pending.label+'  ·  '+tools(pending.agents);
      if(before?.device!==pending.device){$('pairCode').value='';$('pairCode').focus()}
    }
  }else if(before && !connected && !list.some(d=>d.id===before.device) && before.expires<=data.now){
    notify(uiText('绑定请求已过期，请重新添加设备。'));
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
    try{await refresh()}catch(error){$('summary').textContent=uiText('暂时无法刷新，正在重试…')}
    finally{loading=false}
  }
  setTimeout(poll,pending||connected||!lastList?1000:5000);
}
async function main(){
  if(mode){
    const info=await api('auth/session');
    setupAuth(info);
    $('auth').hidden=false;
    if(location.search)notify(uiText('第三方登录未完成，请确认授权账号有已验证的邮箱。'));
    $('demo').hidden=!info.demo||info.require_email_code===false;
    $('oauth').hidden=!info.providers.length;
    for(const provider of info.providers)$(provider).hidden=false;
  }else{
    document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh().catch(()=>{})});
    poll();
  }
}
main().catch(error=>notify(error.message));
