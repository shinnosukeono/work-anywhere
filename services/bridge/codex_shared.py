"""Owner-only settings for CLI sessions on Work Anywhere's local Codex socket.

No thread is started by this module. Subscribe only to a thread already loaded
by the sharing CLI. In particular, never claim a private editor's writer lock.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import threading
import time
import uuid

import native_sessions

try:
    from websockets.sync.client import unix_connect
    from websockets.exceptions import WebSocketException
except ImportError:  # Optional for machines using only private Codex processes.
    unix_connect = None
    WebSocketException = OSError

ACCESS = {'read-only': 'readOnly', 'workspace-write': 'workspaceWrite', 'full': 'dangerFullAccess'}
APPROVAL = ('untrusted', 'on-request', 'never')
REVIEWER = ('user', 'auto_review')
_FIELDS = {'model', 'effort', 'fast', 'access', 'approval', 'reviewer'}
_LOCKS = [threading.Lock() for _ in range(32)]
_CHALLENGES = {}
_CHALLENGE_LOCK = threading.Lock()


class Unavailable(RuntimeError):
    pass


def socket_path():
    home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    return home / 'workanywhere' / 'cli.sock'


def available():
    if unix_connect is None or os.name != 'posix':
        return False
    path = socket_path()
    try:
        # Codex may itself use a symlink to a shorter Unix socket path.
        folder, sock = path.parent.lstat(), path.stat()
        return (stat.S_ISDIR(folder.st_mode) and stat.S_ISSOCK(sock.st_mode)
                and folder.st_uid == sock.st_uid == os.getuid()
                and not (folder.st_mode | sock.st_mode) & 0o077)
    except OSError:
        return False


@contextmanager
def connection():
    if not available():
        raise Unavailable('共享终端未连接，请用 wa-codex resume 打开原会话')
    try:
        with unix_connect(str(socket_path()), open_timeout=2, close_timeout=.2,
                          max_size=16 * 1024 * 1024, compression=None) as ws:
            deadline = time.monotonic() + 7

            def call(method, params):
                key = uuid.uuid4().hex
                ws.send(json.dumps({'id': key, 'method': method, 'params': params}))
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError
                    msg = json.loads(ws.recv(timeout=remaining))
                    if msg.get('id') != key:
                        continue
                    if 'error' in msg or not isinstance(msg.get('result'), dict):
                        raise Unavailable('Codex 未确认设置，请刷新核对')
                    return msg['result']

            call('initialize', {'clientInfo': {'name': 'work-anywhere', 'version': '1.0'},
                                'capabilities': {'experimentalApi': True}})
            ws.send(json.dumps({'method': 'initialized', 'params': {}}))
            yield call
    except (WebSocketException, OSError, EOFError, json.JSONDecodeError) as exc:
        raise Unavailable('无法确认终端状态，请重新连接后刷新核对') from exc


def _require_loaded(call, tid):
    params = {'limit': 100}
    for _ in range(20):
        page = call('thread/loaded/list', params)
        if tid in page.get('data', []):
            return
        if not page.get('nextCursor'):
            break
        params['cursor'] = page['nextCursor']
    raise Unavailable('当前会话未连接共享终端，请用 wa-codex resume 打开原会话')


def _catalog(call):
    params = {'limit': 100, 'includeHidden': False}
    models = {}
    for _ in range(4):
        page = call('model/list', params)
        for raw in page.get('data', []):
            entry = native_sessions._codex_model_entry(raw, True)
            if entry:
                models[entry['id']] = entry
        if not page.get('nextCursor'):
            break
        params['cursor'] = page['nextCursor']
    return models


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _snapshot(call, tid):
    raw = call('thread/resume', {'threadId': tid, 'excludeTurns': True})
    if (raw.get('thread', {}).get('id') != tid or not raw.get('model')
            or not {'reasoningEffort', 'serviceTier', 'sandbox', 'approvalPolicy', 'approvalsReviewer'} <= raw.keys()):
        raise Unavailable('当前 Codex 不支持完整设置回读')
    sandbox = raw['sandbox']
    access = next((k for k, v in ACCESS.items() if v == sandbox.get('type')), 'custom')
    policy = raw['approvalPolicy']
    reviewer = raw['approvalsReviewer']
    tier = raw['serviceTier']
    # Include the complete policy in the revision without sending local paths to the browser.
    revision = _digest([tid, raw.get('modelProvider'), raw['model'], raw['reasoningEffort'],
                        tier, sandbox, policy, reviewer, raw.get('activePermissionProfile'),
                        raw.get('collaborationMode')])
    return {'revision': revision, 'model': raw['model'], 'effort': raw['reasoningEffort'],
            'fast': tier in ('fast', 'priority'), 'access': access,
            'approval': policy if policy in APPROVAL else 'custom',
            'reviewer': reviewer if reviewer in REVIEWER else 'custom',
            'running': raw['thread'].get('status', {}).get('type') == 'active'}


def _patch(current, changes, models):
    if not isinstance(changes, dict) or not changes or not changes.keys() <= _FIELDS:
        raise ValueError('请选择要修改的会话设置')
    if any(type(v) is not (bool if k == 'fast' else str) for k, v in changes.items()):
        raise ValueError('无效的设置类型')
    values = {**current, **changes}
    model = models.get(values['model'])
    if 'model' in changes and not model:
        raise ValueError('请选择终端提供的模型')
    clear_effort = ('model' in changes and 'effort' not in changes
                    and model is not None and not model.get('reasoning_efforts')
                    and current.get('effort') is not None)
    if clear_effort:
        values['effort'] = None
    if ('effort' in changes or 'model' in changes) and values['effort'] is not None:
        if not model or values['effort'] not in model.get('reasoning_efforts', []):
            raise ValueError('该模型不支持所选推理强度')
    params = {k: changes[k] for k in ('model', 'effort') if k in changes}
    if clear_effort:
        params['effort'] = None
    if 'fast' in changes or ('model' in changes and values['fast']):
        if values['fast'] and not (model and model.get('fast_tier')):
            raise ValueError('该模型不支持 Fast')
        params['serviceTier'] = model['fast_tier'] if values['fast'] else None
    if 'access' in changes:
        if changes['access'] not in ACCESS:
            raise ValueError('无效的执行权限')
        params['sandboxPolicy'] = {'type': ACCESS[changes['access']]}
    if 'approval' in changes:
        if changes['approval'] not in APPROVAL:
            raise ValueError('无效的审批策略')
        params['approvalPolicy'] = changes['approval']
    if 'reviewer' in changes:
        if changes['reviewer'] not in REVIEWER:
            raise ValueError('无效的审批人')
        params['approvalsReviewer'] = changes['reviewer']
    return params


def _needs_confirmation(tid, revision, changes, confirmation):
    # Bind explicit consent to this thread, current native policy, and the entire patch.
    if not changes.keys() & {'access', 'approval', 'reviewer'}:
        return None
    key = _digest([tid, revision, changes])
    now = time.monotonic()
    with _CHALLENGE_LOCK:
        for token in list(_CHALLENGES):
            if _CHALLENGES[token][1] <= now:
                del _CHALLENGES[token]
        if isinstance(confirmation, str) and _CHALLENGES.pop(confirmation, (None,))[0] == key:
            return None
        if len(_CHALLENGES) >= 256:
            _CHALLENGES.pop(next(iter(_CHALLENGES)))
        token = secrets.token_urlsafe(24)
        _CHALLENGES[token] = key, now + 90
        return token


def exchange(call, tid, payload=None):
    """Read/patch only native settings. Never start, steer, or interrupt a turn."""
    _require_loaded(call, tid)
    models = _catalog(call)
    current = _snapshot(call, tid)
    data = {'settings': current, 'models': list(models.values())}
    if payload is None:
        return 200, data
    if not isinstance(payload, dict) or payload.keys() - {'revision', 'changes', 'confirmation'}:
        raise ValueError('无效的设置请求')
    if payload.get('revision') != current['revision']:
        return 409, {**data, 'code': 'settings_changed', 'error': '设置已在其他窗口修改，请核对后再保存'}
    changes = payload.get('changes')
    patch = _patch(current, changes, models)
    challenge = _needs_confirmation(tid, current['revision'], changes, payload.get('confirmation'))
    if challenge:
        return 409, {**data, 'code': 'confirmation_required', 'confirmation': challenge,
                     'error': '请确认原会话的权限或审批变更'}
    call('thread/settings/update', {'threadId': tid, **patch})
    after = _snapshot(call, tid)
    data['settings'] = after
    expected = {**current, **changes}
    if 'effort' in patch and patch['effort'] is None:
        expected['effort'] = None
    if any(after[k] != expected[k] for k in _FIELDS):
        return 409, {**data, 'code': 'settings_mismatch', 'error': '终端实际设置与请求不同，已显示回读结果，请核对'}
    return 200, data


def request(tid, payload=None):
    with _LOCKS[uuid.UUID(tid).int % len(_LOCKS)], connection() as call:
        return exchange(call, tid, payload)
