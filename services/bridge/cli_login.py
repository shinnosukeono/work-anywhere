"""Short-lived sign-ins owned by the installed CLI. No shell, task, or persistent login store."""
import json
import os
import re
import secrets
import selectors
import signal
import subprocess
import threading
import time
from urllib.parse import parse_qs, urlsplit


DEVICE_URL = 'https://auth.openai.com/codex/device'
ACTIVE = ('starting', 'waiting', 'verifying')
CODE = re.compile(r'[A-Za-z0-9._~+/=-]{8,1024}')


def google_link(url):
    """Only allow the headless Antigravity OAuth flow, not arbitrary CLI output."""
    parts = urlsplit(url)
    query = parse_qs(parts.query, keep_blank_values=True, max_num_fields=32)
    return (len(url) <= 4096 and url.isascii() and url.isprintable() and '\\' not in url
            and parts.scheme == 'https' and parts.netloc == 'accounts.google.com'
            and parts.path in ('/o/oauth2/auth', '/o/oauth2/v2/auth') and not parts.fragment
            and query.get('redirect_uri') == ['https://antigravity.google/oauth-callback']
            and query.get('response_type') == ['code'] and query.get('code_challenge_method') == ['S256']
            and all(len(query.get(k, ())) == 1 and query[k][0] for k in ('state', 'code_challenge', 'client_id'))
            and query['client_id'][0].endswith('.apps.googleusercontent.com'))


class Attempt:
    def __init__(self, manager, provider, owner):
        self.manager, self.provider, self.owner = manager, provider, owner
        self.id = secrets.token_hex(24)
        self.state, self.link, self.device_code = 'starting', None, None
        self.stop = threading.Event()
        self.started = time.monotonic()
        self.deadline = self.started + manager.timeout
        self.worker = threading.Thread(target=self.run, daemon=True)
        self.process = None

    def view(self):
        data = {'provider': self.provider, 'id': self.id, 'state': self.state}
        if self.stop.is_set() and self.state in ACTIVE:
            data['state'] = 'cancelling'
        elif self.state == 'waiting':
            data['url'] = self.link
            if self.device_code:
                data['userCode'] = self.device_code
        return data

    def waiting(self, link, device_code=None):
        with self.manager.lock:
            if self.state != 'starting':
                raise ValueError()
            self.state, self.link, self.device_code = 'waiting', link, device_code

    def lines(self):
        # Pipes are unbuffered. Check the deadline even if a CLI hangs or floods stdout.
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            buffer = b''
            while not self.stop.is_set():
                now = time.monotonic()
                if now >= self.deadline:
                    raise TimeoutError()
                if self.state == 'starting' and now >= self.started + 30:
                    raise ValueError()
                if not selector.select(0.2):
                    continue
                block = os.read(self.process.stdout.fileno(), 8192)
                if not block:
                    return
                buffer += block
                if len(buffer) > 65536:
                    raise ValueError()
                while b'\n' in buffer:
                    line, buffer = buffer.split(b'\n', 1)
                    yield line.decode('utf-8', 'replace').strip()

    def codex(self):
        def send(message):
            self.process.stdin.write((json.dumps(message) + '\n').encode())
        send({'id': 1, 'method': 'initialize', 'params': {
            'clientInfo': {'name': 'workanywhere-accounts', 'version': '1'}}})
        login_id = None
        for line in self.lines():
            msg = json.loads(line)
            if 'error' in msg:
                raise ValueError()
            if msg.get('id') == 1:
                send({'method': 'initialized'})
                send({'id': 2, 'method': 'account/login/start', 'params': {'type': 'chatgptDeviceCode'}})
            elif msg.get('id') == 2:
                data = msg['result']
                if (data['type'] != 'chatgptDeviceCode' or data['verificationUrl'] != DEVICE_URL
                        or not re.fullmatch('[A-Z0-9]{4}-[A-Z0-9]{4,5}', data['userCode'])
                        or not isinstance(data['loginId'], str) or not data['loginId']):
                    raise ValueError()
                login_id = data['loginId']
                self.waiting(DEVICE_URL, data['userCode'])
            elif msg.get('method') == 'account/login/completed' and login_id:
                params = msg['params']
                if params.get('loginId') != login_id:
                    continue
                if params.get('success') is not True:
                    raise ValueError()
                send({'id': 3, 'method': 'account/read', 'params': {'refreshToken': False}})
                with self.manager.lock:
                    self.state = 'verifying'
            elif msg.get('id') == 3 and self.state == 'verifying':
                return msg['result']['account']['type'] == 'chatgpt'
        if login_id and self.process.poll() is None:
            send({'id': 4, 'method': 'account/login/cancel', 'params': {'loginId': login_id}})
        return False

    def gemini(self, binary):
        for line in self.lines():
            if self.state == 'starting' and line.startswith('https://'):
                if not google_link(line):
                    raise ValueError()
                self.waiting(line)
        if self.stop.is_set() or self.state != 'verifying' or self.process.wait(timeout=2) != 0:
            return False
        return subprocess.run([binary, '--log-file', os.devnull, 'login', '--status'],
                              cwd=os.path.expanduser('~'), stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8).returncode == 0

    def run(self):
        outcome = 'failed'
        try:
            binary = str(self.manager.binaries[self.provider]())
            args = (['app-server', '--stdio'] if self.provider == 'codex'
                    else ['--log-file', os.devnull, 'login', '--no-browser'])
            self.process = subprocess.Popen([binary, *args], cwd=os.path.expanduser('~'),
                env={**os.environ, 'NO_COLOR': '1', 'BROWSER': '/bin/false'},
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                start_new_session=True, bufsize=0)
            ok = self.codex() if self.provider == 'codex' else self.gemini(binary)
            if ok:
                self.manager.on_login(self.provider)
                outcome = 'success'
        except TimeoutError:
            outcome = 'expired'
        except Exception:
            # Never expose raw process output, OAuth errors or exception strings.
            pass
        finally:
            if self.process:
                self.process.stdin.close()
                self.process.stdout.close()
                if self.process.poll() is None:
                    try:
                        os.killpg(self.process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    self.process.wait()
            with self.manager.lock:
                self.link = self.device_code = self.process = None
                self.state = 'cancelled' if self.stop.is_set() else outcome


class LoginManager:
    """One isolated process per tool. Only the initiating owner and attempt can poll or submit."""
    def __init__(self, binaries, on_login, timeout=600):
        self.binaries, self.on_login, self.timeout = binaries, on_login, timeout
        self.lock = threading.Lock()
        self.attempts = {}

    def request(self, payload, owner='local'):
        invalid = (400, {'error': '登录请求无效'})
        if not isinstance(payload, dict):
            return invalid
        provider, action = payload.get('provider'), payload.get('action')
        if not isinstance(provider, str) or provider not in self.binaries:
            return 404, {'error': '当前设备不支持此工具的网页登录'}
        with self.lock:
            attempt = self.attempts.get(provider)
            if action == 'start':
                if set(payload) != {'action', 'provider'}:
                    return invalid
                if attempt and attempt.state in ACTIVE:
                    return 409, {'error': '这台机器上已有登录请求，请完成或取消后重试'}
                attempt = self.attempts[provider] = Attempt(self, provider, owner)
                attempt.worker.start()
                return 200, attempt.view()
            if not attempt or attempt.owner != owner or attempt.id != payload.get('id'):
                return 404, {'error': '登录请求已失效，请重新登录'}
            fields = {'action', 'provider', 'id'}
            if action == 'submit' and provider == 'gemini' and set(payload) == fields | {'code'}:
                code = payload['code']
                if not isinstance(code, str) or not CODE.fullmatch(code):
                    return 400, {'error': '请粘贴 Google 显示的一次性授权码'}
                if attempt.state != 'waiting' or attempt.stop.is_set() or time.monotonic() >= attempt.deadline:
                    return 409, {'error': '授权码已提交或请求已过期'}
                attempt.state = 'verifying'
                attempt.link = None
                try:
                    attempt.process.stdin.write((code + '\n').encode('ascii'))
                except (ValueError, OSError):
                    attempt.stop.set()
                    return 409, {'error': '登录进程已退出，请重试'}
            elif action in ('status', 'cancel') and set(payload) == fields:
                if action == 'cancel' and attempt.state in ACTIVE:
                    attempt.stop.set()
            else:
                return invalid
            if action != 'cancel':
                return 200, attempt.view()
        # Allow an immediate retry without holding the lock needed by the worker's cleanup.
        attempt.worker.join(timeout=1)
        with self.lock:
            return 200, attempt.view()

    def handle(self, handler):
        try:
            length = int(handler.headers.get('Content-Length', '0'))
            if handler.headers.get_content_type() != 'application/json' or not 0 < length <= 2048:
                raise ValueError()
            data = json.loads(handler.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError()
            owner = data.pop('_owner', 'local')
            if not isinstance(owner, str):
                raise ValueError()
        except (TypeError, ValueError, RecursionError):
            return handler.send_json(400, {'error': '登录请求无效'})
        return handler.send_json(*self.request(data, owner))
