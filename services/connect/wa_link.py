"""Outbound Connect client. No network listener or customer SSH credentials."""
import http.client
import json
import os
from pathlib import Path
import random
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

from websockets.sync.client import connect
from websockets.exceptions import InvalidStatus, WebSocketException
from personal_access import unix_address
import e2ee
from wire import CHALLENGE, SEALED, CLIENT_VERSION, MAX_FRAME, MAX_BODY, EVENTS, allowed, pack, unpack

UNIT = 'workanywhere-connect.service'
UNIT_FILE = Path.home() / '.config/systemd/user' / UNIT
MARKER = '# Work Anywhere Connect user service\n'


def endpoint(server):
    if not server or not re.fullmatch(r'https?://[a-z0-9][a-z0-9.-]*(?::[0-9]+)?(?:/connect)?', server):
        raise ValueError('请使用网站生成的安装命令')
    parsed = urlsplit(server)
    if parsed.scheme != 'https' and parsed.hostname not in ('127.0.0.1', 'localhost'):
        raise ValueError('远程中转必须使用 HTTPS')
    return parsed


def call(server, path, data=None, key=None):
    url = endpoint(server)
    connection = http.client.HTTPSConnection if url.scheme == 'https' else http.client.HTTPConnection
    client = connection(url.hostname, url.port, timeout=12)
    headers = {'Content-Type': 'application/json'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    try:
        client.request('POST' if data else 'GET', url.path+path, json.dumps(data) if data else None, headers)
        response = client.getresponse()
        if response.status != 200:
            raise ValueError('绑定请求已失效或服务不可用，请返回网站重新添加设备')
        return json.loads(response.read(4096))
    except http.client.HTTPException:
        raise ValueError('中转服务连接中断')
    finally:
        client.close()


def read_credentials(path):
    if (not path.is_file() or path.is_symlink()
            or (sys.platform != 'win32' and path.stat().st_mode & 0o077)):
        raise ValueError('缺少私有设备凭据，请在网站添加设备')
    data = path.read_bytes()
    if sys.platform == 'win32':
        import windows_launch
        data = windows_launch.protect(data, decrypt=True)
    return json.loads(data)


def save_credentials(path, credentials, write):
    data = json.dumps(credentials).encode()
    if sys.platform == 'win32':
        import windows_launch
        data = windows_launch.protect(data)
    write(path, data)


def enable_encryption(credentials):
    e2ee.dependencies()
    # An older client expecting "key" must also fail closed on downgrade.
    if 'key' in credentials:
        credentials['relay_key'] = credentials.pop('key')
    credentials['e2ee'] = secrets.token_urlsafe(32)


def pairing(directory, write, rotate, acquire):
    if not sys.stdout.isatty():
        raise ValueError('请直接在本机交互式终端查看配对密钥，不能重定向输出。')
    path = directory / 'device.json'
    credentials = read_credentials(path)
    if 'e2ee' not in credentials or rotate:
        with (directory / 'service.lock').open('a') as lock:
            try:
                acquire(lock, blocking=False)
            except OSError:
                raise ValueError('启用或更换密钥前请先运行 stop，确认没有任务正在执行。') from None
            enable_encryption(credentials)
            save_credentials(path, credentials, write)
        print('已配置端到端加密，请运行 start 重新连接。原有配对密钥已失效。')
    secret = credentials['e2ee']
    e2ee.decode_key(secret)
    print('仅在自己信任的浏览器中配对。请勿分享、截图或将密钥发给管理员。')
    try:
        import qrcode
    except ImportError:
        pass
    else:
        qr = qrcode.QRCode(border=4)
        qr.add_data(secret)
        qr.print_ascii(invert=True)
    print('配对密钥  ' + secret)


def preflight(args, directory, running):
    # Validate the new interpreter before replacing a working encrypted launcher.
    path = directory / 'device.json'
    if args.e2ee and running:
        raise ValueError('启用加密前请先等待任务结束并运行 stop。')
    if args.e2ee or (path.exists() and 'relay_key' in read_credentials(path)):
        e2ee.dependencies()


def configure(args, directory, settings, binaries, write, acquire):
    credentials = directory / 'device.json'
    if args.e2ee and not args.pair:
        with (directory / 'service.lock').open('a') as lock:
            acquire(lock, blocking=False)
            record = read_credentials(credentials)
            if 'e2ee' not in record:
                enable_encryption(record)
                save_credentials(credentials, record, write)
                print('已启用端到端加密。运行 ~/.local/bin/workanywhere-connect e2ee 查看配对密钥。')
    if args.pair:
        endpoint(args.server)
        if credentials.exists():
            cmd = r'& "$env:LOCALAPPDATA\WorkAnywhereConnect\wa.cmd"' if sys.platform == 'win32' else '~/.local/bin/workanywhere-connect'
            raise ValueError(f'本机已有设备凭据，请先在原账号解绑并运行 {cmd} uninstall')
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}', args.pair):
            raise ValueError('绑定请求无效，请重新复制网站上的命令')
        info = call(args.server, '/link/claim', dict(ticket=args.pair, label=socket.gethostname()[:60],
                                                     agents=list(binaries)))
        if not re.fullmatch('[0-9]{6}', info.get('code', '')) or not re.fullmatch('[A-Za-z0-9_-]{43}', info.get('key','')):
            raise ValueError('中转响应异常')
        print(f"\n请在自己的 {args.server} 账号页面输入设备绑定码   {info['code']}\n"
              '授权后，该账号可以读取会话并操作本机文件。切勿将绑定码告诉他人。按 Ctrl+C 取消。', flush=True)
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            time.sleep(1.5)
            if call(args.server, '/link/approval', key=info['key']).get('approved') is True:
                record = dict(server=args.server, key=info['key'])
                if args.e2ee:
                    enable_encryption(record)
                    print('已启用端到端加密。安装后在本机终端运行 ~/.local/bin/workanywhere-connect e2ee 查看配对密钥。')
                save_credentials(credentials, record, write)
                print('设备绑定成功，正在连接工作台。', flush=True)
                break
        else:
            raise ValueError('等待超时，请在网页重新添加设备')
    settings['server'] = read_credentials(credentials)['server']
    endpoint(settings['server'])


def systemctl(*args):
    try:
        return subprocess.run(['systemctl', '--user', *args], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def service(enable, program):
    if sys.platform == 'win32':
        if enable:
            import windows_launch
            try:
                windows_launch.update_login(program, True)
            except (ValueError, OSError):
                print('未能启用 Windows 登录自启，本次将在后台运行。')
        return False
    if sys.platform == 'darwin':
        import mac_launch
        return mac_launch.start(enable, program)
    exists = UNIT_FILE.is_file() and not UNIT_FILE.is_symlink() and UNIT_FILE.read_text().startswith(MARKER)
    if not enable and not exists:
        return False
    if not (os.getenv('XDG_RUNTIME_DIR') and shutil.which('systemctl') and systemctl('show', '--property=Version')):
        print('未检测到 systemd 用户服务，将在后台运行。重启机器后请执行 ~/.local/bin/workanywhere-connect start')
        return False
    if not exists and (UNIT_FILE.exists() or UNIT_FILE.is_symlink()):
        print('保留已有同名服务，未启用自动启动。')
        return False
    if not exists:
        UNIT_FILE.parent.mkdir(parents=True, exist_ok=True)
        paths = [p for p in os.get_exec_path() if p.startswith('/') and not re.search(r'["%\\\r\n:]', p)]
        with UNIT_FILE.open('x') as file:
            file.write(MARKER + '[Unit]\nDescription=Work Anywhere Connect\n[Service]\n'
                       + 'Environment="PATH=' + ':'.join(paths) + '"\n'
                       + 'ExecStart="%h/.local/bin/' + program.name + '" _serve\n'
                       + 'Restart=on-failure\nRestartSec=8\nUMask=0077\n'
                       + '[Install]\nWantedBy=default.target\n')
        systemctl('daemon-reload')
    if systemctl('enable', '--now', UNIT):
        print('已启用 systemd 用户服务，用户服务启动时会自动重连。')
        return True
    print('未能启用用户服务，改为后台运行。')
    return False


def uninstall(directory):
    if sys.platform == 'win32':
        import windows_launch
        windows_launch.update_login(directory/'connect.pyz', False)
    elif sys.platform == 'darwin':
        import mac_launch
        mac_launch.remove()
    elif UNIT_FILE.is_file() and not UNIT_FILE.is_symlink() and UNIT_FILE.read_text().startswith(MARKER):
        systemctl('disable', UNIT)
        UNIT_FILE.unlink()
        systemctl('daemon-reload')
    (directory / 'device.json').unlink(missing_ok=True)
    print('已清除本机设备凭据。请在网站上移除设备，撤销服务器端授权。')


class Local(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__('localhost', timeout=35)
        self.path = path

    def connect(self):
        if callable(self.path):
            self.sock = self.path()
            self.sock.settimeout(self.timeout)
            return
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        with unix_address(self.path) as address:
            self.sock.connect(address)


class Link:
    def __init__(self, directory, settings, agents):
        self.path = directory / 'api.sock'
        credentials = read_credentials(directory / 'device.json')
        if credentials['server'] != settings['server']:
            raise ValueError('中转地址与绑定记录不一致')
        endpoint(credentials['server'])
        self.url = credentials['server'].replace('http', 'ws', 1) + '/link/socket'
        self.secret = credentials.get('e2ee')
        if 'e2ee' in credentials or 'relay_key' in credentials:
            e2ee.decode_key(self.secret)
            e2ee.dependencies()
            key = credentials['relay_key']
        else:
            key = credentials['key']
        self.headers = {'Authorization': 'Bearer ' + key, 'X-Agents': ','.join(agents)}
        if self.secret:
            self.headers['X-WA-E2EE'] = '1'
        self.headers['X-WA-Platform'] = {'win32': 'Windows', 'darwin': 'macOS'}.get(sys.platform, 'Linux')
        self.headers['X-WA-Version'] = CLIENT_VERSION
        self.status = '正在连接'
        self.stopped = threading.Event()
        self.ws = None
        self.lock = threading.Lock()
        self.requests = {}

    def close(self):
        self.stopped.set()
        if self.ws:
            self.ws.close()

    def handle(self, ws, meta, body, cancel, channel):
        identity = meta['id']
        local = Local(self.path)
        try:
            method, target = meta['method'], meta['target']
            reply = None
            if self.secret:
                if method != 'POST':
                    raise ValueError()
                if target == CHALLENGE and not body:
                    ws.send(pack(identity, 'response', channel.challenge(), status=200, mime='application/octet-stream'))
                    return
                if target != SEALED:
                    raise ValueError()
                reply, method, target, body = channel.open(body)
                if method == 'GET' and target == e2ee.VERIFY and not body:
                    proof = reply.response(200, 'application/json', b'{"verified":true}')
                    ws.send(pack(identity, 'response', proof, status=200, mime='application/octet-stream'))
                    return
            if len(body) > MAX_BODY or not allowed(method, target) or (method == 'GET' and body):
                raise ValueError()
            local.request(method, target, body if method == 'POST' else None, self.local_headers)
            with local.getresponse() as response:
                mime = response.headers.get_content_type()
                if urlsplit(target).path == EVENTS and mime == 'text/event-stream' and response.status == 200:
                    ws.send(pack(identity, 'stream', reply.record(b'open') if reply else b''))
                    while not cancel.is_set():
                        line = response.readline(MAX_BODY+1)
                        if not line or len(line) > MAX_BODY:
                            break
                        if line.startswith(b': keepalive'):
                            line = b'event: ping\ndata: {}\n\n'
                        if not cancel.is_set():
                            ws.send(pack(identity, 'chunk', reply.record(b'line', line) if reply else line))
                    if not cancel.is_set():
                        if reply:
                            ws.send(pack(identity, 'chunk', reply.record(b'line')))
                        ws.send(pack(identity, 'end'))
                else:
                    payload = response.read(MAX_BODY+1)
                    if len(payload) > MAX_BODY:
                        raise ValueError()
                    status = response.status
                    if reply:
                        payload = reply.response(status, mime, payload)
                        status, mime = 200, 'application/octet-stream'
                    ws.send(pack(identity, 'response', payload, status=status, mime=mime))
        except (OSError, ValueError, http.client.HTTPException, KeyError, TypeError, WebSocketException):
            try:
                ws.send(pack(identity, 'error'))
            except (OSError, WebSocketException):
                pass
        finally:
            local.close()
            with self.lock:
                self.requests.pop(identity, None)

    def receive(self, ws):
        channel = e2ee.Channel(self.secret) if self.secret else None
        for message in ws:
            meta, body = unpack(message)
            identity = meta['id']
            with self.lock:
                if meta.get('kind') == 'cancel':
                    if identity in self.requests:
                        self.requests[identity].set()
                    continue
                if meta.get('kind') != 'request' or identity in self.requests or len(self.requests) >= 48:
                    raise ValueError()
                self.requests[identity] = cancel = threading.Event()
            threading.Thread(target=self.handle, args=(ws, meta, body, cancel, channel), daemon=True).start()

    def run(self, access):
        session = secrets.token_urlsafe(32)
        with access.lock:
            access.sessions[session] = float('inf')
        self.local_headers = {'Cookie': access.cookie+'='+session, 'Origin': access.origin,
                              'Host': urlsplit(access.origin).netloc, 'Content-Type': 'application/json'}
        delay = 1
        while not self.stopped.is_set():
            try:
                with connect(self.url, additional_headers=self.headers, proxy=None, compression=None,
                             ping_interval=20, ping_timeout=25, open_timeout=8, close_timeout=2,
                             max_size=MAX_FRAME, max_queue=8) as ws:
                    self.ws = ws
                    self.status = '在线'
                    delay = 1
                    self.receive(ws)
            except InvalidStatus as error:
                if error.response.status_code in (401, 403):
                    self.status = '授权已撤销，请卸载后重新绑定'
                    return
                print('Relay handshake HTTP', error.response.status_code, flush=True)
            except (OSError, ValueError, WebSocketException, EOFError) as error:
                # Never put request URLs, headers, frame contents or device credentials in the log.
                print('Relay connection interrupted:', type(error).__name__, flush=True)
            finally:
                with self.lock:
                    for cancel in self.requests.values():
                        cancel.set()
            if self.ws and self.ws.close_code == 4003:
                self.status = '授权已撤销，请卸载后重新绑定'
                return
            self.ws = None
            self.status = '离线，正在自动重连'
            self.stopped.wait(delay + random.random())
            delay = min(delay*2, 30)
