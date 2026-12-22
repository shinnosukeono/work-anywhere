"""One authenticated web listener in the bridge process. No raw bridge listener or proxy headers."""
import hashlib
import hmac
import http.client
from http.cookies import SimpleCookie, CookieError
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import socketserver
import sys
import threading
import time
from urllib.parse import urlsplit, parse_qs, urlencode
import zipfile

import claude_bridge as bridge
from workspace_routes import allowed_route
from personal_access import Access, SESSION_SECONDS, unix_address
from user_preferences import PreferenceMixin, PreferenceStore
from project_archive import ArchiveStore, ArchiveFull
from thread_pins import PinStore, PinFull
from sidebar_sections import SectionMixin, SectionStore

DATA = bridge.STATE_FILE.parent
# Avoid sharing client-side account caches when two SSH forwards reuse a local port.
USER = 'personal-' + hashlib.sha256(bridge.TOKEN.encode()).hexdigest()[:16]
ARCHIVE = zipfile.ZipFile(sys.argv[0])
# Another copy of this user (its own Claude Code account) can appear as one more machine on this copy's page.
# This copy then forwards that machine's /api/codex requests to it with the peer token from its data directory.
PEER_HEADER = 'X-WorkAnywhere-Peer'
LABEL = os.environ.get('WORKANYWHERE_LABEL', '').strip()[:80]
# Pages open in this language until the browser saves another choice.
LANGUAGE = os.environ.get('WORKANYWHERE_LANGUAGE', 'en') if os.environ.get('WORKANYWHERE_LANGUAGE') in ('zh-CN', 'en', 'ja') else 'en'


def configured_peers():
    """WORKANYWHERE_PEERS='[{"id": "lab", "label": "Lab plan", "data": "~/.local/share/workanywhere-lab"}]'."""
    try:
        listed = json.loads(os.environ.get('WORKANYWHERE_PEERS') or '[]')
    except ValueError:
        return []
    return [{'id': p['id'], 'label': str(p.get('label') or p['id'])[:80], 'data': Path(p['data']).expanduser()}
            for p in listed if isinstance(p, dict) and isinstance(p.get('id'), str) and p['id'] != 'local'
            and re.fullmatch('[a-z0-9-]{1,24}', p['id']) and isinstance(p.get('data'), str)]


PEERS = configured_peers()


def issue_peer_token(data):
    """A fresh secret per start, readable only by this user, for another copy acting for its signed-in browser."""
    token = secrets.token_urlsafe(32)
    temporary = data / 'peer-token.tmp'
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as file:
        file.write(token)
    os.replace(temporary, data / 'peer-token')
    return token


class Web(PreferenceMixin, SectionMixin, bridge.Handler):
    timeout = 30
    preference_store = PreferenceStore(DATA / 'preferences')
    archive_store = ArchiveStore(DATA / 'archive')
    pin_store = PinStore(DATA / 'pins')
    project_pin_store = PinStore(DATA / 'pinned-projects', field='pinned_projects', newest_first=True)
    section_store = SectionStore(DATA / 'sidebar-sections')
    peer_token = ''
    machine = 'local'

    def workspace(self):
        return USER, {}

    def send_header(self, name, value):
        if name.lower() == 'content-security-policy':
            self._content_policy_sent = True
        super().send_header(name, value)

    def end_headers(self):
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Content-Type-Options', 'nosniff')
        if not getattr(self, '_content_policy_sent', False):
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                         "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; frame-src 'self' blob:; "
                         "base-uri 'none'; form-action 'self'; frame-ancestors 'self'")
        if hasattr(self, 'new_session'):
            cookie = f'{self.access.cookie}={self.new_session}; Path=/; HttpOnly; SameSite=Strict'
            cookie += f'; Max-Age={SESSION_SECONDS if self.new_session else 0}'
            self.send_header('Set-Cookie', cookie + ('; Secure' if self.access.settings['origin'] else ''))
        super().end_headers()
        self._content_policy_sent = False

    def static(self, name):
        body = ARCHIVE.read(name)
        if name.endswith('.html'):
            body = body.replace(b'<html lang="zh-CN">', f'<html lang="zh-CN" data-default-language="{LANGUAGE}">'.encode(), 1)
        mime = mimetypes.guess_type(name)[0] or 'application/octet-stream'
        self.send_response(200)
        self.send_header('Content-Type', mime + ('; charset=utf-8' if mime.startswith('text/') else ''))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        peer = self.headers.get(PEER_HEADER)
        if peer is not None:
            # Another copy of this user, on this host, forwarding a session request of its signed-in browser.
            # The bridge checks again after dispatch shortens the path, so dispatch limits peers to session routes.
            self.session = ''
            return (self.client_address[0] == '127.0.0.1' and bool(self.peer_token)
                    and hmac.compare_digest(peer, self.peer_token))
        # The browser never sees a bridge token. Neither cloud nor bridge headers authorize requests here.
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get('Cookie', ''))
        except CookieError:
            return False
        cookie = cookies.get(self.access.cookie)
        self.session = cookie.value if cookie else ''
        with self.access.lock:
            return self.access.sessions.get(self.session, 0) > time.monotonic()

    def send_json(self, code, value):
        if code == 200 and urlsplit(self.path).path == '/projects' and self.command == 'GET':
            machines = [{'id': 'local', 'label': LABEL or bridge.CONFIG['device_name']}]
            machines += [{'id': peer['id'], 'label': peer['label']} for peer in PEERS]
            value.update(machine=self.machine, machines=machines,
                         archived_projects=self.archive_store.get(USER), pinned_threads=self.pin_store.get(USER),
                         pinned_projects=self.project_pin_store.get(USER))
        super().send_json(code, value)

    def preference(self, path, size):
        try:
            data = json.loads(self.rfile.read(size))
            if path == '/api/codex/projects/pin':
                if not isinstance(data, dict):
                    raise ValueError()
                if data.get('expected_user') not in (None, USER):
                    return self.send_json(409, {'error': '登录账号已变化，请刷新后重试'})
                store, field, flag, result = self.project_pin_store, 'project', 'pinned', 'pinned_projects'
            elif path.endswith('/pin'):
                store, field, flag, result = self.pin_store, 'thread', 'pinned', 'pinned_threads'
            else:
                store, field, flag, result = self.archive_store, 'project', 'archived', 'archived_projects'
            key = data[field]
            if not isinstance(key, str) or not key.strip() or len(key) > 512 or not isinstance(data[flag], bool):
                raise ValueError()
            return self.send_json(200, {result: store.set(USER, key, data[flag])})
        except (ValueError, KeyError, TypeError):
            return self.send_json(400, {'error': '无效的设置'})
        except (PinFull, ArchiveFull):
            return self.send_json(409, {'error': '已达到数量上限'})

    def dispatch(self, post):
        access = self.access
        url = urlsplit(self.path)
        path = url.path
        if (self.headers.get_all('Host') != [urlsplit(access.origin).netloc] or url.netloc or url.scheme
                or (post and self.headers.get_all('Origin') != [access.origin])
                or self.headers.get('Origin', access.origin) != access.origin):
            return self.send_json(403, {'error': '访问地址不匹配，请使用终端中的登录链接。'})
        if post:
            size = self.headers.get('Content-Length', '')
            if (self.headers.get_content_type() != 'application/json' or not re.fullmatch(r'[0-9]{1,9}', size)
                    or self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length')) != 1):
                return self.send_json(400, {'error': '请求格式无效'})
            size = int(size)
            if size > bridge.MAX_REQUEST_BYTES:
                return self.send_json(413, {'error': '请求过大'})
            if path == '/login':
                body = self.rfile.read(size) if size == 45 else b''
                code = re.fullmatch(rb'"([A-Za-z0-9_-]{43})"', body)
                session = access.redeem(code[1].decode('ascii')) if code else None
                if not session:
                    return self.send_json(401, {'error': '链接已使用或已过期'})
                self.new_session = session
                return self.send_json(200, {'ok': True})
        elif path == '/login':
            return self.static('login.html')
        if not self.authorized():
            if not post and path == '/':
                return self.static('login.html')
            return self.send_json(401, {'error': '请先登录'})
        if self.headers.get(PEER_HEADER) is not None and not path.startswith('/api/codex/'):
            return self.send_json(401, {'error': '请先登录'})
        if not post:
            if path == '/':
                return self.static('index.html')
            if path == '/manifest.webmanifest':
                return self.send_json(200, {'name': 'Work Anywhere', 'start_url': '/', 'display': 'standalone'})
            if path.startswith('/assets/') and path[1:] in ARCHIVE.namelist():
                return self.static(path[1:])
            if path == '/api/auth/session':
                return self.send_json(200, {'username': USER, 'remembered': True})
        elif path == '/api/auth/logout':
            with access.lock:
                access.sessions.pop(self.session, None)
                access.save()
            self.new_session = ''
            return self.send_json(200, {'ok': True})
        elif path in ('/api/codex/pin', '/api/codex/projects/pin', '/api/codex/archive') and size <= 2048:
            return self.preference(path, size)
        if self.preferences_request(path, post=post) or self.sections_request(path, post=post):
            return
        target = path.removeprefix('/api/codex')
        if target == path or not allowed_route(self.command, target):
            return self.send_json(404, {'error': '个人版未启用这个功能'})
        params = parse_qs(url.query, keep_blank_values=True)
        machine = params.pop('machine', ['local'])
        if machine != ['local']:
            peer = next((p for p in PEERS if [p['id']] == machine), None)
            if not peer:
                return self.send_json(404, {'error': '这台机器未连接'})
            self.path = target + ('?' + urlencode(params, doseq=True) if params else '')
            return self.forward(peer, path, params, size if post else None)
        self.path = target + ('?' + urlencode(params, doseq=True) if params else '')
        return super().do_POST() if post else super().do_GET()

    def forward(self, peer, path, params, size):
        """Send one request for a peer machine to that copy and relay its answer, streams included."""
        try:
            settings = json.loads((peer['data'] / 'settings.json').read_text())
            token = (peer['data'] / 'peer-token').read_text().strip()
            origin = settings.get('origin') or f"http://127.0.0.1:{settings['port']}"
            headers = {'Host': urlsplit(origin).netloc, 'Origin': origin, PEER_HEADER: token}
            for name in ('Accept', 'Last-Event-ID', 'Range'):
                if self.headers.get(name):
                    headers[name] = self.headers[name]
            body = None
            if size is not None:
                body = self.rfile.read(size)
                headers['Content-Type'] = self.headers.get('Content-Type')
            connection = http.client.HTTPConnection('127.0.0.1', int(settings['port']), timeout=60)
            connection.request('GET' if size is None else 'POST',
                               path + ('?' + urlencode(params, doseq=True) if params else ''), body, headers)
            response = connection.getresponse()
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            return self.send_json(502, {'error': '这台机器未连接'})
        try:
            kind = response.getheader('Content-Type', '')
            if response.status == 200 and urlsplit(self.path).path == '/projects' and kind.startswith('application/json'):
                try:
                    value = json.loads(response.read())
                except ValueError:
                    return self.send_json(502, {'error': '这台机器未连接'})
                self.machine = peer['id']  # the list is answered as that machine, with this copy's machines and pins
                return self.send_json(200, value)
            self.send_response(response.status)
            for name in ('Content-Type', 'Content-Length', 'Cache-Control', 'Content-Disposition', 'Content-Range',
                         'Accept-Ranges', 'X-Accel-Buffering', 'Content-Security-Policy'):
                if response.getheader(name):
                    self.send_header(name, response.getheader(name))
            self.end_headers()
            self.close_connection = True
            try:
                while chunk := response.read1(65536):
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (OSError, http.client.HTTPException):
                pass
        finally:
            connection.close()

    def do_GET(self):
        return self.dispatch(False)

    def do_POST(self):
        try:
            with bridge.UPDATES.writer():
                return self._personal_post()
        except bridge.release_control.UpdateError as error:
            return self.send_json(503, {'error': str(error)})

    def _personal_post(self):
        with self.access.lock:
            if self.access.stopping:
                return self.send_json(503, {'error': '正在停止服务'})
            self.access.writers += 1
        try:
            self.dispatch(True)
        finally:
            with self.access.lock:
                self.access.writers -= 1


def control_action(op, access, link):
    with bridge.LOCK:
        if op == b'stop':
            with access.lock:
                if bridge.UPDATES.gate() in ('hold','exit'):
                    result = {'error': '正在完成版本切换，请稍后再停止服务。'}
                elif access.writers or any(j['status'] in ('running', 'waiting') for j in bridge.STATE['jobs'].values()):
                    result = {'error': '还有执行中或排队中的任务，请在网页确认已完成或停止后再试。'}
                else:
                    if bridge.UPDATES.instance:
                        from release_updates import write_json
                        write_json(bridge.UPDATES.directory/'stop.json', {'instance':bridge.UPDATES.instance})
                    access.stopping = True
                    result = {'ok': True}
        else:
            projects = [p for p in bridge.catalog().values() if p['provider'] in bridge.ENABLED]
            result = dict(access.settings, origin=access.origin, projects=len({p['root'] for p in projects}),
                          threads=sum(t['provider'] in bridge.ENABLED for t in bridge.STATE['threads'].values()))
            if link:
                result['connection'] = link.status
            elif op == b'login':
                result['url'] = access.issue()
    return result


class Control(socketserver.StreamRequestHandler):
    """Only the installing Unix user can request a new login link or stop the process."""
    timeout = 3

    def handle(self):
        op = self.rfile.readline(32).strip()
        result = control_action(op, self.server.access, self.server.link)
        self.wfile.write(json.dumps(result).encode() + b'\n')


def update_sessions(access, link):
    # Connect browser sessions belong to the server. For personal installs only,
    # transfer existing browser sessions during a controlled version switch.
    if link or not bridge.UPDATES.instance:
        return
    from release_updates import read_json, write_json
    directory = bridge.UPDATES.directory
    previous = os.environ.get('WORKANYWHERE_UPDATE_RESTORE_INSTANCE', '')
    if re.fullmatch('[a-f0-9]{32}', previous):
        record = read_json(directory/('sessions-'+previous+'.json'), {})
        if record.get('origin') == access.origin and 0 <= time.time()-record.get('at',0) < 120:
            access.sessions = {key:time.monotonic()+expiry-time.time() for key,expiry in record.get('sessions',{}).items()
                               if re.fullmatch('[A-Za-z0-9_-]{43}',key) and time.time()<expiry<=time.time()+SESSION_SECONDS}
    def checkpoint():
        with access.lock:
            record = {'origin':access.origin,'at':time.time(),
                      'sessions':{key:time.time()+expiry-time.monotonic() for key,expiry in access.sessions.items()
                                  if expiry>time.monotonic()}}
        write_json(directory/('sessions-'+bridge.UPDATES.instance+'.json'),record)
    bridge.UPDATES.before_hold = checkpoint


def serve(settings, socket_path, link=None):
    bridge.native_sessions.CONFIGURED_PROJECT_ROOTS = [settings['project']]
    Web.access = access = Access(settings, None if link else socket_path.parent / 'web-sessions.json')
    Web.peer_token = '' if link else issue_peer_token(socket_path.parent)
    update_sessions(access, link)
    Web.allowed_sidebar_origin = access.origin
    # Connected clients have no TCP listener. Only the private per-user socket is reachable.
    if link:
        link.path.unlink(missing_ok=True)
        with unix_address(link.path) as address:
            http = socketserver.ThreadingUnixStreamServer(address, Web)
        http.daemon_threads = True
    else:
        http = bridge.BridgeHTTPServer(('127.0.0.1', settings['port']), Web)
    with http:
        bridge.start_workers()
        socket_path.unlink(missing_ok=True)
        with unix_address(socket_path) as address, socketserver.UnixStreamServer(address, Control) as control:
            control.access = access
            control.link = link
            threading.Thread(target=http.serve_forever, daemon=True).start()
            if link:
                threading.Thread(target=link.run, args=(access,), daemon=True).start()
            try:
                while not access.stopping:
                    control.handle_request()
            finally:
                socket_path.unlink(missing_ok=True)
                if link:
                    link.close()
                    link.path.unlink(missing_ok=True)
                http.shutdown()

def serve_windows(settings, link, write):
    """One connected socket pair per request, no persistent listener on the PC."""
    import socket
    import windows_launch
    bridge.native_sessions.CONFIGURED_PROJECT_ROOTS = [settings['project']]
    Web.access = access = Access(settings)
    update_sessions(access, link)
    Web.allowed_sidebar_origin = access.origin

    def connection():
        client, peer = socket.socketpair()

        def dispatch():
            with peer:
                Web(peer, ('127.0.0.1', 0), None)

        threading.Thread(target=dispatch, daemon=True).start()
        return client

    link.path = connection
    bridge.start_workers()
    threading.Thread(target=link.run, args=(access,), daemon=True).start()
    try:
        windows_launch.serve_control(DATA, access, lambda op: control_action(op, access, link), write)
    finally:
        ARCHIVE.close()
        link.close()
