"""Account-owned read cursors. Callers must verify markers at the native source.

This store never accepts body text or a client's clock. Its compare-and-swap is
per conversation so a slow verified request cannot overwrite a newer read.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import sqlite3
from urllib.parse import parse_qs, urlencode, urlsplit

MAX_THREADS = 5000
MAX_FILE_BYTES = 8 * 1024 * 1024
HEX = re.compile(r'[0-9a-f]{64}')
THREAD = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')


class ProgressConflict(Exception):
    def __init__(self, current):
        self.current = current


def progress_key(machine, provider, thread):
    if (not isinstance(machine, str) or not 0 < len(machine) <= 128
            or machine != machine.strip() or not machine.isprintable()
            or provider not in ('codex', 'claude', 'gemini')
            or not isinstance(thread, str) or not THREAD.fullmatch(thread)):
        raise ValueError('Invalid reading identity')
    return json.dumps([machine, provider, thread], ensure_ascii=False, separators=(',', ':'))


def valid_marker(value):
    return (isinstance(value, dict) and set(value) == {'stream', 'seq', 'id', 'digest'}
            and isinstance(value['stream'], str) and HEX.fullmatch(value['stream']) is not None
            and type(value['seq']) is int and 0 <= value['seq'] < 2**53
            and isinstance(value['id'], str) and 0 < len(value['id']) <= 512
            and value['id'].isprintable()
            and isinstance(value['digest'], str) and HEX.fullmatch(value['digest']) is not None)


def valid_key(key):
    try:
        parts = json.loads(key)
        return isinstance(parts, list) and len(parts) == 3 and progress_key(*parts) == key
    except (ValueError, TypeError):
        return False


class ProgressStore:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.lock = threading.Lock()

    def path(self, user):
        return self.directory / (hashlib.sha256(user.encode()).hexdigest() + '.json')

    def get(self, user):
        try:
            with self.path(user).open('rb') as source:
                raw = source.read(MAX_FILE_BYTES + 1)
        except FileNotFoundError:
            return {}
        try:
            if len(raw) > MAX_FILE_BYTES:
                raise ValueError('Reading metadata too large')
            value = json.loads(raw)
            if (not isinstance(value, dict) or set(value) != {'version', 'marks'} or value['version'] != 1
                    or not isinstance(value['marks'], dict) or len(value['marks']) > MAX_THREADS):
                raise ValueError('Invalid reading state')
            for key, row in value['marks'].items():
                if (not valid_key(key) or not isinstance(row, dict) or set(row) != {'revision', 'marker'}
                        or type(row['revision']) is not int or not 0 < row['revision'] < 2**53
                        or not valid_marker(row['marker'])):
                    raise ValueError('Invalid reading cursor')
            return value['marks']
        except (ValueError, TypeError, KeyError, UnicodeError) as error:
            raise OSError('Saved read progress unavailable') from error

    def put(self, user, key, marker, *, expected):
        """Store an independently source-verified marker, never an unverified HTTP payload."""
        if (not valid_key(key) or not valid_marker(marker)
                or type(expected) is not int or not 0 <= expected < 2**53):
            raise ValueError('Invalid reading cursor')
        with self.lock:
            marks = self.get(user)
            previous = marks.get(key)
            revision = previous['revision'] if previous else 0
            if expected != revision:
                raise ProgressConflict(previous)
            if previous:
                older = previous['marker']
                if (marker == older or marker['stream'] == older['stream']
                        and marker['seq'] < older['seq']):
                    return previous
            if previous is None and len(marks) >= MAX_THREADS:
                raise ValueError('Read progress limit reached')
            result = {'revision': revision + 1, 'marker': dict(marker)}
            marks[key] = result
            raw = json.dumps({'version': 1, 'marks': marks}, ensure_ascii=False).encode('utf-8')
            if len(raw) > MAX_FILE_BYTES:
                raise ValueError('Read progress limit reached')
            self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, temporary = tempfile.mkstemp(dir=self.directory, suffix='.tmp')
            try:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, self.path(user))
            except BaseException:
                Path(temporary).unlink(missing_ok=True)
                raise
            return result


class ReadProgressMixin:
    def reading_catalog(self, machine, user):
        code, catalog = self.bridge_request('/projects')
        if code != 200 or not isinstance(catalog, dict) or not isinstance(catalog.get('projects'), list):
            return code if code >= 400 else 503, {'error': '设备目录暂不可核对，阅读状态未对齐'}
        if machine.get('shared_share'):
            code, catalog = self._prepare_guest_projects(user, machine, code, catalog, provision=False)
        else:
            catalog = self._filter_host_projects(user, machine['id'], catalog)
        if code != 200 or any(not isinstance(p, dict) or not isinstance(p.get('threads', []), list)
                              or any(not isinstance(t, dict) for t in p.get('threads', []))
                              for p in catalog.get('projects', [])):
            return 503, {'error': '设备目录内容暂不可核对，阅读状态未对齐'}
        return code, catalog

    def read_progress_request(self, path, *, post=False):
        match = re.fullmatch(r'/api/codex/threads/([0-9a-f-]{36})/read-progress', path)
        if (post and not match) or (not post and path != '/api/codex/read-progress' and not match):
            return False
        user = self.workspace()[0]  # allow_request already authenticated the proxy identity.
        try:
            payload = None
            if post:
                if self.headers.get('Origin') not in (None, self.allowed_origin):
                    self.send_json(403, {'error': 'Invalid origin'})
                    return True
                if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                    self.send_json(415, {'error': 'JSON required'})
                    return True
                size = int(self.headers.get('Content-Length', '0'))
                if not 1 <= size <= 2048:
                    raise ValueError('Invalid request size')
                payload = json.loads(self.rfile.read(size))
                if (not isinstance(payload, dict) or set(payload) != {'expected_user', 'marker'}
                        or not valid_marker(payload['marker'])):
                    raise ValueError('Invalid reading marker')
                if payload['expected_user'] != user:
                    self.send_json(409, {'error': '登录账号已变化，阅读状态未保存'})
                    return True
            machine, _, error = self.machine_target()
            if error:
                self.send_json(*error)
                return True
            code, catalog = self.reading_catalog(machine, user)
            if code != 200:
                self.send_json(code, catalog)
                return True
            visible = {(t.get('provider') or p.get('provider') or 'codex', t.get('id'))
                       for p in catalog['projects'] for t in p.get('threads', [])}
            marks = self.read_progress_store.get(user)
            if not post and not match:
                rows = []
                for key, row in marks.items():
                    source, provider, tid = json.loads(key)
                    if source == machine['id'] and (provider, tid) in visible:
                        rows.append({'provider': provider, 'thread': tid, **row})
                self.send_json(200, {'user': user, 'machine': machine['id'], 'marks': rows})
                return True
            providers = parse_qs(urlsplit(self.path).query).get('provider', [])
            if len(providers) != 1 or providers[0] not in ('codex', 'claude', 'gemini'):
                raise ValueError('Explicit reading provider required')
            provider, tid = providers[0], match[1]
            if (provider, tid) not in visible:
                self.send_json(403, {'error': '当前无权核对这条会话的阅读状态'})
                return True
            denied = self._check_shared_thread(machine, tid)
            if denied:
                self.send_json(*denied)
                return True
            key = progress_key(machine['id'], provider, tid)
            previous = marks.get(key)
            if not post:
                # Resolve a cold source head only after current project/thread
                # authorization. This observes metadata, never marks it read.
                code, checked = self.bridge_request('/threads/' + tid + '/read-progress?' + urlencode({'provider': provider}))
                if code != 200:
                    self.send_json(503 if code == 404 else code, checked)
                    return True
                head = checked.get('head') if isinstance(checked, dict) else False
                if (not isinstance(checked, dict) or 'head' not in checked
                        or (head is not None and not valid_marker(head))):
                    self.send_json(503, {'error': '来源水位校验结果无效，阅读状态未对齐'})
                    return True
                self.send_json(200, {'user': user, 'machine': machine['id'], 'provider': provider,
                                     'thread': tid, 'read_sync_available': True, 'read_head': head})
                return True
            code, checked = self.bridge_request('/threads/' + tid + '/read-progress?' + urlencode({'provider': provider}),
                                                 {'marker': payload['marker']})
            if code != 200:
                # An older bridge has no verification protocol; never persist an unchecked cursor.
                if code == 404:
                    code, checked = 503, {'error': '此设备尚不支持阅读状态核对，原有未读保留'}
                self.send_json(code, checked)
                return True
            trusted = checked.get('marker') if isinstance(checked, dict) else None
            if not valid_marker(trusted) or trusted != payload['marker']:
                self.send_json(503, {'error': '来源水位校验结果无效，阅读状态未保存'})
                return True
            head = checked.get('head')
            if (not valid_marker(head) or head['stream'] != trusted['stream']
                    or head['seq'] < trusted['seq']
                    or (head['seq'] == trusted['seq'] and head != trusted)):
                self.send_json(503, {'error': '来源消息头校验结果无效，阅读状态未保存'})
                return True
            # Different source generations have incomparable positions. An
            # older-history view cannot replace progress in a newer generation;
            # only a source-verified current head can enter another generation.
            if (previous and previous['marker']['stream'] != trusted['stream']
                    and trusted != checked.get('head')):
                self.send_json(409, {'error': '来源历史版本已变化，请查看最新消息后再对齐阅读状态'})
                return True
            try:
                result = self.read_progress_store.put(user, key, trusted,
                                                      expected=previous['revision'] if previous else 0)
            except ProgressConflict as conflict:
                current = conflict.current
                # Two genuinely newer native reads may race. Merge only a strict
                # advance in the same verified stream; equal-position edits and
                # changed streams require a fresh source verification.
                if (current and current['marker']['stream'] == trusted['stream']
                        and current['marker']['seq'] < trusted['seq']):
                    result = self.read_progress_store.put(user, key, trusted, expected=current['revision'])
                else:
                    raise
            self.send_json(200, {'user': user, 'machine': machine['id'], 'provider': provider,
                                 'thread': tid, **result})
        except ProgressConflict as conflict:
            self.send_json(409, {'error': '阅读进度已在其他页面更新，请重新对齐',
                                 'user': user, 'current': conflict.current})
        except (ValueError, TypeError, KeyError):
            self.send_json(400, {'error': 'Invalid reading request'})
        except (OSError, sqlite3.Error):
            self.send_json(503, {'error': '阅读状态暂时无法读取或保存，原有记录保留'})
        return True
