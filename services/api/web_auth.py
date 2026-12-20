"""Cookie endpoints used by the trusted loopback Nginx proxy."""

import json
import sqlite3

from login_page import LANGUAGE_RUNTIME, login_html
from web_sessions import BROWSER_COOKIE, cookie_token, session_cookie

LOGOUT_HTML = '''<button type="button" id="signOut" style="min-height:44px;padding:10px 20px">退出登录</button>
<p id="logoutError" role="alert"></p><script>
''' + LANGUAGE_RUNTIME + '''
const uiText = initLanguage({
  '的工作区': ['workspace','のワークスペース'],
  '账号已开通，等待绑定你的电脑。': ['Your account is ready. Link your computer to continue.','アカウントを作成しました。PC の登録をお待ちください。'],
  '绑定后，这里会显示你自己的项目和会话。': ['Your projects and sessions will appear here after pairing.','登録が完了するとプロジェクトとセッションが表示されます。'],
  '查看站内消息': ['Open inbox','受信箱を開く'],
  '退出登录': ['Sign out','ログアウト'],
  '退出失败，请检查网络后重试。': ['Could not sign out. Check your connection.','ログアウトできません。接続をご確認ください。']
});
const workspaceTitle = document.querySelector('h2');
if(workspaceTitle?.textContent.endsWith(' 的工作区')){
  const owner = workspaceTitle.textContent.slice(0,-' 的工作区'.length);
  workspaceTitle.textContent = owner + ' ' + uiText('的工作区');
}
document.getElementById('signOut').onclick=async function(){
  this.disabled=true;
  try{
    const response=await fetch('/api/auth/logout',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
    if(!response.ok)throw new Error();
    try{const accountSettings=!!localStorage.getItem('workanywhere-preferences-user');for(const storage of [localStorage,sessionStorage])for(const key of Object.keys(storage))if(/^(workanywhere-|working996-)/.test(key)&&(accountSettings||key!=='workanywhere-theme'))storage.removeItem(key)}catch{}
    location.replace('/login');
  }catch{document.getElementById('logoutError').textContent=uiText('退出失败，请检查网络后重试。');this.disabled=false}
};</script>'''


class WebAuthMixin:
    def session_user(self):
        user = self.session_store.user(cookie_token(self.headers.get("Cookie")))
        return user if user and self.lookup_workspace(user) is not None else None

    def auth_get(self, path):
        if path not in ("/login", "/api/auth/verify", "/api/auth/session"):
            return False
        try:
            if path == "/login":
                # A Home Screen icon may point at /login. Resume an existing
                # cookie session, but never promote cached Basic credentials.
                if self.session_user():
                    self._write_body(303, "text/plain", b"", extra_headers=[
                        ("Location", "/"), ("Set-Cookie", BROWSER_COOKIE)])
                else:
                    self._write_body(200, "text/html; charset=utf-8", login_html().encode("utf-8"),
                                     extra_headers=[("X-Frame-Options", "DENY"),
                                                    ("Referrer-Policy", "no-referrer"),
                                                    ("Set-Cookie", BROWSER_COOKIE)])
            elif path == "/api/auth/verify":
                user = self.session_user()
                headers = [("X-WorkAnywhere-User", user.encode("utf-8").decode("latin-1"))] if user else []
                self._write_body(204 if user else 401, "text/plain", b"", extra_headers=headers)
            else:
                user = self.session_user()
                entry = self.lookup_workspace(user) if user else None
                name = (entry or {}).get("login_name", user)
                self.send_json(200, {"remembered": bool(user), "username": name})
        except (OSError, sqlite3.Error):
            self.send_json(503, {"error": "登录服务暂时不可用，请稍后重试"})
        return True

    def auth_post(self, path):
        if path not in ("/api/auth/login", "/api/auth/logout"):
            return False
        if self.headers.get("Origin") != self.allowed_origin:
            self.send_json(403, {"error": "Invalid origin"})
            return True
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            self.send_json(415, {"error": "JSON required"})
            return True
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 1024:
                raise ValueError()
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError()
            if path == "/api/auth/login" and type(payload.get("remember")) is not bool:
                raise ValueError()
        except (ValueError, TypeError):
            self.send_json(400, {"error": "Invalid request"})
            return True
        try:
            old_token = cookie_token(self.headers.get("Cookie"))
            if path == "/api/auth/login":
                # Only the dedicated auth_basic location may mint a session.
                workspace = self.workspace(for_login=True)
                if self.headers.get("X-WorkAnywhere-Login") != "1" or not workspace:
                    self.send_json(403, {"error": "账号或密码不正确"})
                    return True
                token = self.session_store.create(workspace[0], payload["remember"])
                self.session_store.revoke(old_token)
                cookie = session_cookie(token, payload["remember"])
            else:
                self.session_store.revoke(old_token)
                cookie = session_cookie("")
            self._write_body(200, "application/json; charset=utf-8", b'{"ok":true}',
                             extra_headers=[("Set-Cookie", BROWSER_COOKIE), ("Set-Cookie", cookie)])
        except (OSError, sqlite3.Error):
            self.send_json(503, {"error": "登录服务暂时不可用，请稍后重试"})
        return True
