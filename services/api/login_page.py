"""Self-contained login page, shipped through the existing API publish gate."""
import os
import re

LANGUAGE_RUNTIME = r'''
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
'''

LOGIN_HTML = r'''<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#f0f4f9">
<title>登录 · Work Anywhere</title>
<style>
:root{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"PingFang SC","Microsoft YaHei",sans-serif;color-scheme:light;--bg:#f0f4f9;--card:#fff;--ink:#1f1f1f;--muted:#5e6368;--line:#c4c7c5;--field:#f8fafd;--accent:#0b57d0;--on-accent:#fff;--error:#b3261e}
:root[data-theme="gemini-dark"]{color-scheme:dark;--bg:#1e1f20;--card:#28292a;--ink:#e3e3e3;--muted:#c4c7c5;--line:#5f6368;--field:#1e1f20;--accent:#a8c7fa;--on-accent:#062e6f;--error:#ffb4ab}
:root[data-theme="classic"]{--bg:#f7f8f5;--ink:#1c211e;--muted:#5c645f;--line:#d3dad5;--field:#fafbfa;--accent:#1e7150}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);min-height:100svh;display:grid;place-items:center;padding:32px 20px;padding-bottom:max(32px,env(safe-area-inset-bottom))}
main{width:min(100%,400px);background:var(--card);padding:32px;border-radius:24px}
.brand{display:flex;align-items:center;gap:10px;font-size:16px;font-weight:600;margin-bottom:32px}.brand svg{width:32px;height:32px;color:var(--accent);flex-shrink:0}
h1{font-size:26px;line-height:1.3;font-weight:600;margin:0 0 8px;letter-spacing:-.5px}p{font-size:14px;line-height:1.6;color:var(--muted);margin:0 0 28px}
.field{display:block;margin:0 0 18px;font-size:14px;font-weight:500}.field input{display:block;width:100%;margin-top:8px;height:48px;border:1px solid var(--line);border-radius:12px;padding:0 14px;background:var(--field);color:var(--ink);font:inherit;font-size:16px}
input:focus-visible,button:focus-visible,a:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
.remember{display:flex;align-items:center;gap:10px;min-height:44px;font-size:14px;cursor:pointer;margin:0 0 12px}.remember input{width:20px;height:20px;margin:0;accent-color:var(--accent)}
button{width:100%;min-height:48px;border:0;border-radius:999px;background:var(--accent);color:var(--on-accent);font:inherit;font-weight:600;cursor:pointer;touch-action:manipulation}button:disabled{opacity:.6;cursor:wait}
#error{color:var(--error);margin:0 0 16px;font-size:14px;line-height:1.6}#error:empty{display:none}.hint{margin:20px 0 0;font-size:12px}.hint a{color:var(--accent)}
.personal{margin-top:20px;padding-top:16px;border-top:1px solid var(--line);font-size:14px;text-align:center;color:var(--muted)}
.personal a{display:inline-flex;align-items:center;justify-content:center;min-height:44px;color:var(--accent);font-weight:600;text-decoration:none}
.personal a:first-child{display:flex;border:1px solid var(--line);border-radius:999px;font-size:16px;margin-bottom:4px}
.personal a:hover{background:var(--field)}
@media(max-width:360px){body{padding:20px 16px}main{padding:28px 22px}}
#uiLanguage{min-height:40px;margin-left:auto;border:1px solid var(--line,#d1d6de);border-radius:12px;padding:0 6px;background:var(--card,white);color:inherit;font:500 14px/1.4 system-ui;cursor:pointer}
.brand{flex-wrap:wrap}@media(max-width:379px){.brand{font-size:14px;gap:5px}.brand svg{width:24px}main{padding:24px 16px}body{padding-inline:14px}.brand #uiLanguage{padding-inline:3px}}main{min-width:0}h1{overflow-wrap:anywhere}
</style>
<script>(function(){let t='gemini-light';try{t=localStorage.getItem('workanywhere-theme')||t}catch{}if(t==='auto')t=matchMedia('(prefers-color-scheme: dark)').matches?'gemini-dark':'gemini-light';document.documentElement.dataset.theme=t;document.querySelector('meta[name="theme-color"]').content=t==='gemini-dark'?'#1e1f20':t==='classic'?'#f7f8f5':'#f0f4f9'})()</script>
</head><body><main>
<div class="brand"><svg viewBox="0 0 100 100" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M89.63 44.55A40 40 0 1 1 55.45 10.37" stroke-width="8"/><path d="M34 35 47 50 34 65" stroke-width="10"/><circle cx="78.28" cy="21.72" r="7" fill="currentColor" stroke="none"/><path d="M56 64h12" stroke-width="9"/></svg>Work Anywhere<select id="uiLanguage" aria-label="界面语言"><option value="zh-CN" lang="zh-CN">简体中文</option><option value="en" lang="en">English</option><option value="ja" lang="ja">日本語</option></select></div>
<h1>登录你的工作区</h1><p>继续电脑上的会话和任务。</p>
<form id="loginForm">
<label class="field" for="username">邮箱或账号<input id="username" name="username" autocomplete="username" autocapitalize="none" autocorrect="off" spellcheck="false" maxlength="200" required></label>
<label class="field" for="password">密码<input id="password" name="password" type="password" autocomplete="current-password" maxlength="1000" required></label>
<label class="remember"><input id="remember" name="remember" type="checkbox" checked>在这台设备上保持登录 30 天</label>
<p id="error" role="alert" aria-live="polite"></p>
<button id="submit" type="submit">登录</button>
</form><p class="hint">公用设备请取消勾选。登录后可在设置中退出。</p>
<!-- personal-accounts -->
<noscript><p>请开启 JavaScript 后登录。</p></noscript>
</main><script>
''' + LANGUAGE_RUNTIME + r'''const uiText = initLanguage({
  "登录 · Work Anywhere": ["Sign in · Work Anywhere","ログイン · Work Anywhere"],
  "登录你的工作区": ["Sign in to your workspace","ワークスペースにログイン"],
  "继续电脑上的会话和任务。": ["Resume sessions and tasks on your computer.","PC のセッションとタスクを再開できます。"],
  "邮箱或账号": ["Email or username","メールアドレスまたはユーザー名"],
  "密码": ["Password","パスワード"],
  "在这台设备上保持登录 30 天": ["Stay signed in for 30 days on this device","このデバイスで 30 日間ログイン状態を保持する"],
  "登录": ["Sign in","ログイン"],
  "公用设备请取消勾选。登录后可在设置中退出。": ["Uncheck on shared devices. Sign out in Settings.","共用端末ではチェックを外してください。設定からログアウトできます。"],
  "请开启 JavaScript 后登录。": ["Enable JavaScript to sign in.","JavaScript を有効にしてください。"],
  "个人账户": ["Personal account","個人アカウント"],
  "创建账户": ["Create account","アカウントを作成"],
  "已有个人账户？": ["Already registered?","登録済みの方"],
  "个人账户登录": ["Personal sign-in","個人アカウントでログイン"],
  "无法连接，请检查网络后重试。": ["Could not connect. Check your network and try again.","接続できません。ネットワークを確認してください。"],
  "连接超时，请检查网络后重试。": ["Connection timed out. Check your network and try again.","接続がタイムアウトしました。ネットワークを確認してください。"],
  "暂时无法登录，请稍后再试。": ["Sign-in unavailable. Try again later.","現在ログインできません。後でもう一度お試しください。"],
  "尝试次数较多，请稍后再试。": ["Too many attempts. Try again later.","試行回数が多すぎます。しばらくしてからお試しください。"],
  "账号或密码不正确，请重新输入。": ["Incorrect username or password. Try again.","ユーザー名またはパスワードが違います。もう一度入力してください。"],
  "请输入有效的账号。": ["Enter a valid username.","正しいユーザー名を入力してください。"],
  "正在登录…": ["Signing in…","ログイン中…"],
  "界面语言": ["Language","表示言語"],
  "无法保存语言设置，请允许浏览器使用本地存储。": ["Allow local storage to save your language preference.","言語を保存するにはブラウザのローカルストレージを許可してください。"],
  "有未保存的输入，切换语言会重新加载页面。要放弃输入并继续吗？": ["Changing language reloads the page. Discard unsaved input and continue?","言語を変更するとページが再読み込みされます。入力内容を破棄して続けますか？"]
});
uiText.beforeChange = () => !Array.from(document.querySelectorAll('input:not([type=checkbox]):not([type=radio]),textarea')).some(el => el.value !== el.defaultValue) || confirm(uiText('有未保存的输入，切换语言会重新加载页面。要放弃输入并继续吗？'));

const form=document.getElementById('loginForm'),button=document.getElementById('submit'),error=document.getElementById('error');
form.addEventListener('submit',async event=>{
  event.preventDefault();if(button.disabled)return;
  error.textContent='';button.disabled=true;button.textContent=uiText('正在登录…');form.setAttribute('aria-busy','true');
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),15000);
  try{
    const typed=document.getElementById('username').value.trim(),password=document.getElementById('password').value;
    const username=typed.includes('@')?typed.toLowerCase():typed;
    if(!username||username.includes(':'))throw new Error(uiText('请输入有效的账号。'));
    const credentials=btoa(String.fromCharCode(...new TextEncoder().encode(username+':'+password)));
    const remember=document.getElementById('remember').checked;
    const options={method:'POST',credentials:'same-origin',cache:'no-store',signal:controller.signal};
    let response=await fetch('/api/auth/login',{...options,headers:{'Content-Type':'application/json',Authorization:'Basic '+credentials},body:JSON.stringify({remember})});
    if(response.status===403&&username.includes('@')){
      response=await fetch('/api/auth/sprout-password',{...options,headers:{'Content-Type':'application/json'},body:JSON.stringify({remember,email:username,password})});
    }
    if(!response.ok)throw new Error([400,403].includes(response.status)?uiText('账号或密码不正确，请重新输入。'):response.status===429?uiText('尝试次数较多，请稍后再试。'):uiText('暂时无法登录，请稍后再试。'));
    document.getElementById('password').value='';
    try{for(const storage of [localStorage,sessionStorage])for(const key of Object.keys(storage))if(/^(workanywhere-|working996-)/.test(key)&&key!=='workanywhere-theme')storage.removeItem(key)}catch{}
    location.replace('/');
  }catch(e){error.textContent=e.name==='AbortError'?uiText('连接超时，请检查网络后重试。'):e instanceof TypeError?uiText('无法连接，请检查网络后重试。'):e.message}
  finally{clearTimeout(timer);button.disabled=false;button.textContent=uiText('登录');form.removeAttribute('aria-busy')}
});
</script></body></html>'''


def login_html():
    """Personal accounts can use the /connect mount or a configured HTTPS site."""
    origin = os.environ.get("WORKANYWHERE_CONNECT_ORIGIN", "").strip()
    if origin == '/connect':
        signup = '/register'
    else:
        match = re.fullmatch(r"https://[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
                             r"(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*(?::([1-9][0-9]{0,4}))?", origin)
        if not match or (match[1] and (int(match[1]) in (80, 443) or int(match[1]) > 65535)):
            return LOGIN_HTML
        signup = origin + '/register'
    links = ('<nav class="personal" aria-label="个人账户">'
             f'<a href="{signup}">创建账户</a>'
             f'已有个人账户？ <a href="{origin}/login">个人账户登录</a></nav>')
    return LOGIN_HTML.replace("<!-- personal-accounts -->", links)
