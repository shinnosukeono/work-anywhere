"""In-process, authenticated HTTP boundary on an enrolled standalone bridge.

The encrypted-only switch is controlled locally. No additional TCP listener,
peer-selected destination, forwarding headers or loopback authentication bypass.
"""
import io
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
from email.message import Message
from urllib.parse import urlsplit, parse_qs, urlencode

from .e2ee import Channel, MAX_BODY, VERIFY
from .workspace_routes import allowed_route
from .user_preferences import PreferenceMixin, PreferenceStore
from .sidebar_sections import SectionMixin, SectionStore
from .project_archive import ArchiveStore, ArchiveFull
from .thread_pins import PinStore, PinFull

VENDOR = Path(__file__).parent/'deps'
if VENDOR.is_dir() and str(VENDOR) not in sys.path:
    sys.path.append(str(VENDOR))
LIMIT = MAX_BODY + 16384
LOCK = threading.Lock()
ENDPOINTS = {}


class Endpoint:
    def __init__(self, root, config):
        self.name = config['device_name']
        self.root = root
        self.epoch = config['epoch']
        self.channel = Channel(config['key'])
        self.notice_lock = threading.Lock()
        self.notice_session = secrets.token_hex(16)
        self.notice_change = secrets.token_hex(16)
        self.notice_state = None
        self.preferences = PreferenceStore(root/'preferences')
        self.sections = SectionStore(root/'sidebar')
        self.archive = ArchiveStore(root/'archive')
        self.pins = PinStore(root/'pins')
        self.projects = PinStore(root/'project-pins', field='pinned_projects', newest_first=True)

    def notifications(self, enabled=None):
        # A device-local opt-in, independent of the browser's Web Push subscription.
        marker = self.root/'notifications-enabled'
        with self.notice_lock:
            if enabled is not None:
                if enabled:
                    marker.touch(mode=0o600, exist_ok=True)
                else:
                    marker.unlink(missing_ok=True)
                self.notice_state = None
                self.notice_session = secrets.token_hex(16)
            return marker.is_file()

    def notice(self, sample):
        # Only expose an opaque revision. Never return IDs, counts, event kinds or times.
        with self.notice_lock:
            if not (self.root/'notifications-enabled').is_file():
                return {}
            current = sample()
            if self.notice_state is not None and current - self.notice_state:
                self.notice_change = secrets.token_hex(16)
            self.notice_state = current
            return dict(session=self.notice_session, change=self.notice_change)

    def current(self):
        record = json.loads((self.root/'device.json').read_bytes())
        return record['epoch'] == self.epoch


def endpoint(root, name):
    with LOCK:
        path = root/'device.json'
        if (root.is_symlink() or path.is_symlink() or root.stat().st_uid != os.getuid()
                or path.stat().st_uid != os.getuid() or (root.stat().st_mode | path.stat().st_mode) & 0o077):
            raise ValueError()
        record = json.loads(path.read_bytes())
        if not re.fullmatch('[a-f0-9]{32}', record['epoch']) or name not in ('217', '218', '130'):
            raise ValueError()
        if root not in ENDPOINTS or ENDPOINTS[root].epoch != record['epoch']:
            ENDPOINTS[root] = Endpoint(root, dict(record, device_name=name))
        return ENDPOINTS[root]


def headers(outer, length=None):
    outer.send_response(200)
    outer.send_header('Content-Type', 'application/octet-stream')
    outer.send_header('Cache-Control', 'no-store')
    if length is not None:
        outer.send_header('Content-Length', str(length))
    else:
        outer.send_header('X-WA-Stream', '1')
        outer.send_header('Connection', 'close')
        outer.close_connection = True
    outer.end_headers()


def send(outer, body):
    headers(outer, len(body))
    outer.wfile.write(body)


class Private(PreferenceMixin, SectionMixin):
    """Adapt the existing handler to an already authenticated, bounded inner request."""
    _wa_private = True

    def __init__(self, outer, device, reply, method, target, body):
        self.outer, self.device, self.reply = outer, device, reply
        self.command, self.path = method, target
        self.preference_store, self.section_store = device.preferences, device.sections
        self.rfile, self.wfile = io.BytesIO(body), self
        self.headers = Message()
        self.headers['Content-Type'] = 'application/json'
        self.headers['Content-Length'] = str(len(body))
        self.status, self.mime, self.stream = 0, '', False
        self.output = io.BytesIO()

    def workspace(self):
        return self.device.name, {}

    def authorized(self):
        return True

    def send_response(self, code):
        self.status = code

    def send_header(self, key, value):
        if key.lower() == 'content-type':
            self.mime = value.split(';')[0]

    def end_headers(self):
        if self.mime == 'text/event-stream':
            if self.status != 200 or urlsplit(self.path).path != '/events':
                raise ValueError()
            self.stream = True
            headers(self.outer)
            self.outer.wfile.write(self.reply.record(b'open'))

    def flush(self):
        if self.stream:
            self.outer.wfile.flush()

    def write(self, data):
        if not self.stream:
            if self.output.tell() + len(data) > MAX_BODY:
                raise ValueError()
            return self.output.write(data)
        if not self.device.current():
            raise ConnectionAbortedError()
        if data.startswith(b': keepalive'):
            data = b'event: ping\ndata: {}\n\n'
        for line in data.splitlines(keepends=True):
            if len(line) > MAX_BODY:
                raise ConnectionAbortedError()
            self.outer.wfile.write(self.reply.record(b'line', line))
        return len(data)

    def send_json(self, code, value):
        if code == 200 and self.command == 'GET' and urlsplit(self.path).path == '/projects':
            name = self.device.name
            value = dict(value, machine='local', machines=[dict(id='local', label=name)],
                         archived_projects=self.device.archive.get(name), pinned_threads=self.device.pins.get(name),
                         pinned_projects=self.device.projects.get(name))
        return super().send_json(code, value)

    def dispatch(self):
        url = urlsplit(self.path)
        post = self.command == 'POST'
        if self.path in ('/api/codex/private-notices', '/api/codex/private-notices?machine=local'):
            if not callable(getattr(self.outer, 'notification_events', None)):
                return self.send_json(409, {'error': '请先更新设备端'})
            enabled = None
            if post:
                try:
                    if not 1 <= int(self.headers['Content-Length']) <= 1024:
                        raise ValueError
                    value = json.loads(self.rfile.read())
                    if not isinstance(value, dict) or set(value) != {'enabled'} or type(value['enabled']) is not bool:
                        raise ValueError
                    enabled = value['enabled']
                except ValueError:
                    return self.send_json(400, {'error': '无效的通知设置'})
            return self.send_json(200, {'enabled': self.device.notifications(enabled)})
        if self.preferences_request(url.path, post=post) or self.sections_request(url.path, post=post):
            return
        pins = {'/api/codex/archive': (self.device.archive, 'project', 'archived', 'archived_projects'),
                '/api/codex/projects/pin': (self.device.projects, 'project', 'pinned', 'pinned_projects'),
                '/api/codex/pin': (self.device.pins, 'thread', 'pinned', 'pinned_threads')}
        if post and url.path in pins:
            store, field, flag, result = pins[url.path]
            try:
                payload = json.loads(self.rfile.read(2049))
                key = payload[field]
                if (not isinstance(key, str) or not key.strip() or len(key) > 512
                        or not isinstance(payload[flag], bool) or payload.get('expected_user') not in (None, self.device.name)):
                    raise ValueError()
                return self.send_json(200, {result: store.set(self.device.name, key, payload[flag])})
            except (TypeError, ValueError, KeyError, ArchiveFull, PinFull):
                return self.send_json(400, {'error':'无法保存当前设置'})
        path = url.path.removeprefix('/api/codex')
        query = parse_qs(url.query, keep_blank_values=True)
        if (path == url.path or query.pop('machine', ['local']) != ['local']
                or not allowed_route(self.command, path)):
            return self.send_json(404, {'error':'此操作未开放'})
        self.path = path + ('?' + urlencode(query, doseq=True) if query else '')
        # The outer request has already acquired the bridge update writer guard.
        if post:
            return getattr(super(), '_do_POST', super().do_POST)()
        return super().do_GET()


def intercept(outer, root, name, *, active):
    """Called only after validating the original SSH bridge token."""
    if active and outer.command == 'GET' and outer.path == '/e2ee/notice':
        try:
            marker = endpoint(root, name).notice(outer.notification_events)
        except (OSError, ValueError, KeyError, AttributeError):
            marker = {}
        outer.send_json(200, marker)
        return True
    if outer.path not in ('/e2ee', '/e2ee/challenge'):
        if not active:
            return False
        outer.send_json(423, {'error':'请打开加密工作台', 'code':'e2ee_required'})
        return True
    inner = None
    try:
        device = endpoint(root, name)
        if outer.command == 'GET' and outer.path == '/e2ee':
            outer.send_json(200, dict(version=1, extension=2, device=name, active=active))
            return True
        sizes = outer.headers.get_all('Content-Length', [])
        if (outer.command != 'POST' or outer.headers.get_content_type() != 'application/octet-stream'
                or outer.headers.get('Transfer-Encoding') or outer.headers.get('Content-Encoding')
                or len(sizes) != 1 or not re.fullmatch('[0-9]{1,9}', sizes[0]) or int(sizes[0]) > LIMIT):
            raise ValueError()
        size = int(sizes[0])
        if outer.path == '/e2ee/challenge':
            if size:
                raise ValueError()
            send(outer, device.channel.challenge())
            return True
        raw = outer.rfile.read(size)
        if len(raw) != size:
            raise ValueError()
        reply, method, target, body = device.channel.open(raw)
        if (method not in ('GET','POST') or (method == 'GET' and body)
                or not re.fullmatch(r'/api/[!-~]+', target) or '#' in target or not device.current()):
            raise ValueError()
        if target == VERIFY and method == 'GET':
            if not active:
                (root/('verified-'+device.epoch)).touch(mode=0o600)
            proof = json.dumps(dict(verified=True, active=active, device=name)).encode()
            send(outer, reply.response(200, 'application/json', proof))
            return True
        if not active:
            raise ValueError()
        inner = type('SealedRequest', (Private, type(outer)), {})(outer, device, reply, method, target, body)
        inner.dispatch()
        if inner.stream:
            if device.current():
                outer.wfile.write(reply.record(b'line'))
        elif inner.status and inner.mime and device.current():
            send(outer, reply.response(inner.status, inner.mime, inner.output.getvalue()))
        else:
            raise ValueError()
    except (ValueError, OSError, KeyError, TypeError, RecursionError):
        if inner is None or not inner.stream:
            outer.send_json(400, {'error':'加密请求未通过验证'})
        outer.close_connection = True
    return True
