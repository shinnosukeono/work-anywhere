"""Explicit, versioned recovery of retained jobs. Discovery never invokes this."""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import parse_qs, urlsplit


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + '.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            json.dump(value, out, ensure_ascii=False)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def validate_assets(store, thread, job):
    """Verify retained original bytes through their existing thread binding."""
    import sqlite3
    from attachment_store import AttachmentError
    try:
        for asset in job.get('attachments', []):
            if not asset.get('sha256') or not isinstance(asset.get('size'), int):
                return '附件原始校验信息不足，保留记录'
            _, raw = store.read(thread, asset['id'])
            if len(raw) != asset['size'] or hashlib.sha256(raw).hexdigest() != asset['sha256']:
                return '附件原件校验不一致，未恢复执行'
    except (KeyError, OSError, sqlite3.Error, AttachmentError):
        return '附件原件或绑定暂不可用，未恢复执行'


def backup_file(path):
    """Keep a content-addressed local pre-change copy; never overwrite a backup."""
    path = Path(path)
    if not path.exists():
        return
    def digest(file):
        result = hashlib.sha256()
        with file.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                result.update(block)
        return result.hexdigest()
    expected = digest(path)
    folder = path.parent / 'recovery-backups'
    folder.mkdir(mode=0o700, exist_ok=True)
    target = folder / (path.name + '.' + expected + '.bak')
    created = False
    try:
        with target.open('xb') as out:
            created = True
            result = hashlib.sha256()
            with path.open('rb') as source:
                for block in iter(lambda: source.read(1024 * 1024), b''):
                    result.update(block)
                    out.write(block)
            out.flush()
            os.fsync(out.fileno())
        if result.hexdigest() != expected:
            raise OSError('Recovery source changed during backup')
    except FileExistsError:
        if digest(target) != expected:
            raise OSError('Recovery backup mismatch')
    except BaseException:
        if created:
            target.unlink(missing_ok=True)
        raise


def version(job):
    return hashlib.sha256(json.dumps(job, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode()).hexdigest()


class Recovery:
    def __init__(self, state, lock, visible, save, *, verify=None, backup=None, wake=None,
                 started_is_execution=True):
        self.state, self.lock, self.visible, self.save = state, lock, visible, save
        self.verify = verify or (lambda thread, job: None)
        self.backup = backup or (lambda job: None)
        self.wake = wake or (lambda thread: None)
        self.started_is_execution = started_is_execution

    def _records(self, thread):
        for collection in ('jobs', 'excluded_jobs'):
            for key, job in self.state.get(collection, {}).items():
                if job.get('thread_id') == thread and (collection == 'excluded_jobs'
                        or job.get('status') == 'recovery_pending' or job.get('recovery_reason')):
                    yield collection, key, job

    def _version(self, thread, job):
        item = self.visible(thread) or {}
        target = {key: str(item[key]) for key in ('id', 'native_id', 'provider',
                  'account_id', 'machine_id', 'native_path', 'native_store', 'cwd') if item.get(key) is not None}
        return version({'job': job, 'target': target})

    def _reason(self, thread, job):
        if not re.fullmatch(r'[0-9a-f-]{36}', thread or '') or not re.fullmatch(r'[0-9a-f]{32}', str(job.get('id') or '')):
            return '原会话或任务标识无法可靠核对，保留记录'
        if job.get('recovery_reason') == 'delivery_uncertain':
            return '上次投递结果不确定，需核对原会话，不能自动重发'
        if job.get('status') not in ('waiting', 'recovery_pending'):
            return '已执行或执行状态不确定，保留记录，不自动重发'
        status = job.get('recovery_original_status', job.get('status'))
        if status != 'waiting':
            return '已执行或执行状态不确定，保留记录，不自动重发'
        if ((self.started_is_execution and job.get('started_at')) or
                any(job.get(key) for key in ('finished_at', 'turn_id',
                'native_turn_id', 'native_message_id', '_forward_delivery', 'delivery_id'))):
            return '存在执行或投递信息，需核对原始回执后处理'
        if not isinstance(job.get('draft_text'), str):
            return '无法独立确认消息原文，保留记录'
        if job.get('image_paths') or job.get('images'):
            return '旧版图片缺少可核对的原始字节绑定，保留记录，不自动恢复'
        item = self.visible(thread)
        if not item or item.get('catalog_unavailable'):
            return '原会话当前不可访问，请恢复连接及权限后重试'
        status = item.get('status')
        if (item.get('external_active') or item.get('local_open') or
                isinstance(status, dict) and status.get('type') in ('active', 'running', 'inProgress', 'busy')):
            return '原会话仍被其他实例占用，请确认释放后重试'
        if item.get('cwd') and not Path(item['cwd']).is_dir():
            return '原项目目录暂不可访问，保留记录'
        if job.get('cwd') and item.get('cwd') and os.path.normcase(os.path.abspath(job['cwd'])) != os.path.normcase(os.path.abspath(item['cwd'])):
            return '原任务与当前项目路径不一致，请核对后处理'
        return self.verify(thread, job)

    def review(self, thread):
        with self.lock:
            if not self.visible(thread):
                return 404, {'error': '原会话当前不可访问'}
            rows = []
            for collection, key, job in self._records(thread):
                reason = self._reason(thread, job)
                if key != job.get('id'):
                    reason = '保留记录编号不一致，需人工核对，不自动恢复'
                if collection == 'excluded_jobs' and key in self.state.get('jobs', {}):
                    reason = '存在同编号记录，需人工核对，不覆盖或合并'
                text = job.get('draft_text')
                if not isinstance(text, str):
                    text = ''
                assets = [{k: a[k] for k in ('id', 'name', 'kind', 'size', 'mime_type', 'sha256')
                           if k in a} for a in job.get('attachments', [])]
                item = self.visible(thread) or {}
                rows.append({'id': key, 'version': self._version(thread, job) if reason is None else None, 'text': text,
                             'provider': item.get('provider'),
                             'original_status': job.get('recovery_original_status', job.get('status')),
                             'attachments': assets, 'can_restore': reason is None, 'reason': reason,
                             'created_at': job.get('created_at', job.get('started_at', 0))})
            return 200, {'items': sorted(rows, key=lambda row: (row['created_at'], row['id']))}

    def review_all(self):
        """Unmapped records stay discoverable without exposing their private text."""
        with self.lock:
            threads = {job.get('thread_id') for collection in ('jobs', 'excluded_jobs')
                       for job in self.state.get(collection, {}).values()
                       if collection == 'excluded_jobs' or job.get('status') == 'recovery_pending' or job.get('recovery_reason')}
            rows = []
            for thread in threads:
                item = self.visible(thread) if thread else None
                if item:
                    _, data = self.review(thread)
                    rows.extend({**row, 'thread_id': thread, 'thread_title': item.get('title') or '原会话'}
                                for row in data['items'])
                else:
                    rows.extend({'id': key, 'thread_id': thread, 'thread_title': '原会话暂不可核对',
                                 'text': '', 'attachments': [], 'can_restore': False,
                                 'original_status': job.get('status'),
                                 'reason': '原会话、权限或映射暂不可核对；记录已保留，不会自动执行'}
                                for _, key, job in self._records(thread))
            return 200, {'items': sorted(rows, key=lambda row: (
                str(row.get('thread_id') or ''),
                row.get('created_at', 0) if isinstance(row.get('created_at', 0), (int, float)) else 0,
                str(row.get('id') or '')))}

    def confirm(self, thread, ident, payload):
        with self.lock:
            if not self.visible(thread):
                return 404, {'error': '原会话当前不可访问'}
            current = self.state.get('jobs', {}).get(ident)
            if current and current.get('thread_id') == thread and current.get('_recovery_confirmed'):
                if payload.get('version') == current['_recovery_confirmed']:
                    return 200, {'id': ident, 'status': current['status'], 'already_restored': True}
            found = [(c, j) for c, key, j in self._records(thread) if key == ident]
            if len(found) != 1:
                return 409, {'error': '记录已变化或存在冲突，请重新核对'}
            collection, job = found[0]
            if job.get('id') != ident:
                return 409, {'error': '保留记录编号不一致，请核对后处理'}
            reason = self._reason(thread, job)
            if reason:
                return 409, {'error': reason}
            token = self._version(thread, job)
            if payload.get('confirmed') is not True or payload.get('version') != token:
                return 409, {'error': '请重新打开并明确确认当前版本'}
            if collection == 'excluded_jobs' and ident in self.state.get('jobs', {}):
                return 409, {'error': '同编号记录冲突，不覆盖现有任务'}
            self.backup(job)
            restored = copy.deepcopy(job)
            restored.update(status='waiting', _recovery_confirmed=token)
            restored.pop('recovery_reason', None)
            self.state['jobs'][ident] = restored
            if collection == 'excluded_jobs':
                del self.state['excluded_jobs'][ident]
            try:
                self.save(ident, restored)
            except BaseException:
                if collection == 'excluded_jobs':
                    self.state['excluded_jobs'][ident] = job
                    self.state['jobs'].pop(ident, None)
                else:
                    self.state['jobs'][ident] = job
                raise
        try:
            self.wake(thread)
        except Exception:
            # The durable waiting record exists; a notification failure is not
            # an unsent response that would justify another task submission.
            pass
        return 200, {'id': ident, 'status': 'waiting', 'already_restored': False}


def state_controller(state, lock, visible, path, store, *, wake=None):
    def persist(ident, job):
        revision = state.get('revision', 0) + 1
        atomic_json(path, {**state, 'revision': revision})
        state['revision'] = revision
    return Recovery(state, lock, visible, persist,
                    verify=lambda thread, job: validate_assets(store(), thread, job),
                    backup=lambda job: backup_file(path), wake=wake)


def handle(handler, path, controller, *, post=False):
    if path == '/recovery' and not post:
        try:
            controllers = controller(None)
            if not isinstance(controllers, list):
                controllers = [controllers]
            items = [row for current in controllers if current is not None
                     for row in current.review_all()[1]['items']]
            handler.send_json(200, {'items': items})
        except (OSError, ValueError, TypeError):
            handler.send_json(503, {'error': '保留队列暂时无法核对，请稍后重试'})
        return True
    pattern = r'/threads/([0-9a-f-]{36})/recovery' + (r'/([0-9a-f]{32})' if post else '')
    match = re.fullmatch(pattern, path)
    if not match:
        return False
    try:
        provider = parse_qs(urlsplit(handler.path).query).get('provider', [None])[0]
        if provider not in (None, 'codex', 'claude', 'gemini'):
            raise ValueError()
        recovery = controller(match[1], provider=provider)
        if recovery is None:
            handler.send_json(404, {'error': '原会话当前不可访问'})
        elif post:
            if handler.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                handler.send_json(415, {'error': 'JSON required'})
                return True
            size = int(handler.headers.get('Content-Length', '0'))
            if not 1 <= size <= 1024:
                raise ValueError()
            payload = json.loads(handler.rfile.read(size))
            if not isinstance(payload, dict):
                raise ValueError()
            handler.send_json(*recovery.confirm(match[1], match[2], payload))
        else:
            handler.send_json(*recovery.review(match[1]))
    except (ValueError, TypeError):
        handler.send_json(400, {'error': '无效的恢复确认请求'})
    except OSError:
        handler.send_json(503, {'error': '恢复记录保存失败，未开始执行，请核对后重试'})
    return True
