"""Import a desktop trajectory through agy's native ACP fork, in an isolated store.

The source is only read. SQLite backup includes committed WAL pages; agy owns the
protobuf/context transformation. No prompt is sent until the bridge resumes the
published CLI conversation. A failed import never falls back to a text summary.
"""
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import queue
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import threading
import time
import uuid

import gemini_links

CLI_STORE = 'antigravity-cli'
ARCHIVE = '.workanywhere-import'


def read_db(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=5)


def checked_id(value):
    try:
        if str(uuid.UUID(value)) != value:
            raise ValueError()
    except (ValueError, TypeError, AttributeError):
        raise RuntimeError('Gemini 原生会话 ID 无效') from None
    return value


def stamp(path):
    result = []
    for p in (path, Path(str(path) + '-wal')):
        stat = p.stat() if p.exists() else None
        result.append((stat.st_mtime_ns, stat.st_size) if stat else None)
    return result


def backup_db(source, destination, check):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with closing(read_db(source)) as src, closing(sqlite3.connect(destination)) as dst:
        src.backup(dst, pages=256, progress=lambda *args: check())
        if dst.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise RuntimeError('Gemini 会话记录校验失败')
    destination.chmod(0o600)


def copy_tree(source, target, check):
    if not source.is_dir():
        return
    def copy_file(src, dst):
        check()
        return shutil.copy2(src, dst)
    shutil.copytree(source, target, symlinks=True, dirs_exist_ok=True, copy_function=copy_file,
                    ignore=shutil.ignore_patterns(ARCHIVE))


class ACP:
    def __init__(self, binary, root, cwd, check, on_process):
        self.check = check
        self.lines = queue.Queue()
        self.serial = 0
        self.process = subprocess.Popen(
            [binary, 'acp', '--gemini-dir', str(root), '--app-data-dir', CLI_STORE, '--disable-telemetry'],
            cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding='utf-8', start_new_session=True,
            env={**os.environ, 'AGY_CLI_DISABLE_AUTO_UPDATE': '1'})
        def read():
            try:
                for line in self.process.stdout:
                    self.lines.put(line)
            finally:
                self.lines.put(None)
        self.reader = threading.Thread(target=read, daemon=True)
        self.reader.start()
        on_process(self.process)

    def call(self, method, params):
        self.serial += 1
        self.process.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': self.serial, 'method': method, 'params': params}) + '\n')
        self.process.stdin.flush()
        while True:
            self.check()
            try:
                line = self.lines.get(timeout=0.2)
            except queue.Empty:
                continue
            if line is None:
                raise RuntimeError('Gemini 原生导入进程提前退出，请重试')
            try:
                message = json.loads(line)
            except ValueError:
                continue
            # Import never needs a tool, filesystem action or approval from the ACP client.
            if message.get('method') and 'id' in message:
                self.process.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': message['id'], 'error': {
                    'code': -32601, 'message': 'Import-only client does not execute tools'}}) + '\n')
                self.process.stdin.flush()
            elif message.get('id') == self.serial:
                if message.get('error'):
                    if 'auth' in str(message['error'].get('message', '')).lower():
                        raise RuntimeError('Gemini 导入需要先在该机器的 CLI 登录')
                    raise RuntimeError('Gemini 原生导入失败（ACP %s），原会话未改变' % message['error'].get('code', 'error'))
                return message.get('result', {})

    def close(self):
        if self.process.poll() is None:
            os.killpg(self.process.pid, signal.SIGTERM)
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(self.process.pid, signal.SIGKILL)
            self.process.wait(timeout=5)
        self.reader.join(timeout=2)
        self.process.stdin.close()
        self.process.stdout.close()


def compare_steps(source, fork):
    with closing(read_db(source)) as src, closing(read_db(fork)) as dst:
        # Fork adds a parent reference, but must preserve all original steps and model context.
        for table in ('steps', 'gen_metadata', 'executor_metadata'):
            left = src.execute('SELECT * FROM ' + table + ' ORDER BY idx')
            right = dst.execute('SELECT * FROM ' + table + ' ORDER BY idx')
            while True:
                a, b = left.fetchmany(128), right.fetchmany(128)
                if a != b:
                    raise RuntimeError('Gemini 导入后的历史或上下文不完整，已停止导入')
                if not a:
                    break
        return dst.execute('SELECT count(*) FROM steps').fetchone()[0]


class PreparedImport:
    def __init__(self, store, native_id, steps, source_id, web_thread_id):
        self.store, self.native_id, self.steps = store, native_id, steps
        self.source_id, self.web_thread_id = source_id, web_thread_id

    def publish(self, destination):
        """Called under the bridge lock, together with binding the web thread to this id."""
        destination = Path(destination)
        dbpath = destination / 'conversations' / (self.native_id + '.db')
        brain = destination / 'brain' / self.native_id
        annotation = destination / 'annotations' / (self.native_id + '.pbtxt')
        if dbpath.exists() or brain.exists() or annotation.exists():
            raise RuntimeError('Gemini 导入目标已存在，未覆盖已有会话')
        with closing(read_db(self.store / 'conversation_summaries.db')) as src:
            src.row_factory = sqlite3.Row
            row = dict(src.execute('SELECT * FROM conversation_summaries WHERE conversation_id=?', (self.native_id,)).fetchone())
        created = []
        try:
            dbpath.parent.mkdir(parents=True, exist_ok=True)
            brain.parent.mkdir(parents=True, exist_ok=True)
            os.rename(self.store / 'brain' / self.native_id, brain)
            brain.chmod(0o700)
            created.append(brain)
            os.link(self.store / 'conversations' / (self.native_id + '.db'), dbpath)
            created.append(dbpath)
            source_annotation = self.store / 'annotations' / annotation.name
            if source_annotation.is_file():
                annotation.parent.mkdir(parents=True, exist_ok=True)
                os.link(source_annotation, annotation)
                created.append(annotation)
            manifest = brain / ARCHIVE / 'manifest.json'
            manifest.write_text(json.dumps({'source_id': self.source_id, 'web_thread_id': self.web_thread_id,
                                            'native_id': self.native_id, 'steps': self.steps}))
            with closing(sqlite3.connect(destination / 'conversation_summaries.db', timeout=5)) as dst:
                columns = {r[1] for r in dst.execute('PRAGMA table_info(conversation_summaries)')}
                row = {k: v for k, v in row.items() if k in columns}
                if 'conversation_id' not in row:
                    raise RuntimeError('Gemini CLI 的会话索引不可用，请先在终端登录并运行一次')
                names = ','.join('"' + name.replace('"', '""') + '"' for name in row)
                dst.execute('INSERT INTO conversation_summaries (' + names + ') VALUES (' + ','.join('?' for _ in row) + ')', list(row.values()))
                dst.commit()
        except Exception:
            for path in reversed(created):
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink(missing_ok=True)
            raise
        return {'native_id': self.native_id, 'native_path': str(dbpath), 'resumable': True,
                'gemini_import': {'kind': 'native', 'source_id': self.source_id, 'steps': self.steps}}


@contextmanager
def prepare(binary, item, home, web_thread_id, cancelled=lambda: False, on_process=lambda p: None, timeout=180):
    native_id = checked_id(item.get('native_id'))
    home = Path(home)
    source = home / '.gemini' / 'antigravity'
    source_db = source / 'conversations' / (native_id + '.db')
    if not item.get('desktop_only') or item.get('external_active'):
        raise RuntimeError('请等待桌面原会话结束后再完整导入')
    if Path(item.get('native_path', '')).resolve() != source_db.resolve() or source_db.is_symlink() or not source_db.is_file():
        raise RuntimeError('Gemini 桌面原会话记录不存在或路径不符')
    destination = home / '.gemini' / CLI_STORE
    destination.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    def check():
        if cancelled():
            raise RuntimeError('已停止导入')
        if time.monotonic() - started > timeout:
            raise RuntimeError('Gemini 完整导入超时，请稍后重试')
    before = stamp(source_db)
    # Same filesystem permits an atomic, no-overwrite installation of the native database.
    with tempfile.TemporaryDirectory(prefix='.workanywhere-import-', dir=destination) as temp:
        root = Path(temp)
        store = root / CLI_STORE
        store.mkdir(mode=0o700)
        with closing(read_db(source / 'conversation_summaries.db')) as src:
            src.row_factory = sqlite3.Row
            original = src.execute('SELECT * FROM conversation_summaries WHERE conversation_id=?', (native_id,)).fetchone()
            if not original or original['not_fully_idle'] or original['status'] != 'CASCADE_RUN_STATUS_IDLE':
                raise RuntimeError('桌面会话仍在运行或索引不可用，请等它结束后重试')
            row = dict(original)
            gemini_links.require_supported_source(source_db, row.get('source'))
            row['app_data_dir'] = CLI_STORE
            with closing(sqlite3.connect(store / 'conversation_summaries.db')) as dst:
                dst.execute(src.execute("SELECT sql FROM sqlite_master WHERE name='conversation_summaries'").fetchone()[0])
                dst.execute('INSERT INTO conversation_summaries VALUES (' + ','.join('?' for _ in row) + ')', list(row.values()))
                dst.commit()
        snapshot = store / 'conversations' / (native_id + '.db')
        backup_db(source_db, snapshot, check)
        copy_tree(source / 'brain' / native_id, store / 'brain' / native_id, check)
        annotation = source / 'annotations' / (native_id + '.pbtxt')
        if annotation.is_file():
            (store / 'annotations').mkdir(exist_ok=True)
            shutil.copy2(annotation, store / 'annotations' / annotation.name)
        credential = destination / 'antigravity-oauth-token'
        if credential.is_file():
            shutil.copyfile(credential, store / credential.name)
            (store / credential.name).chmod(0o600)
        client = None
        try:
            check()
            client = ACP(binary, root, item['cwd'], check, on_process)
            info = client.call('initialize', {'protocolVersion': 1, 'clientCapabilities': {},
                                              'clientInfo': {'name': 'workanywhere-import', 'version': '1'}})
            if 'fork' not in info.get('agentCapabilities', {}).get('sessionCapabilities', {}):
                raise RuntimeError('此版本 agy 不支持完整导入，请升级至支持 ACP session/fork 的版本')
            result = client.call('session/fork', {'sessionId': native_id, 'cwd': item['cwd'], 'mcpServers': []})
            new_id = checked_id(result.get('sessionId'))
            if new_id == native_id:
                raise RuntimeError('Gemini 未创建独立导入会话，已停止')
        finally:
            if client:
                client.close()
            (store / 'antigravity-oauth-token').unlink(missing_ok=True)
        check()
        with closing(read_db(source / 'conversation_summaries.db')) as current_index:
            current = current_index.execute('SELECT status,not_fully_idle FROM conversation_summaries WHERE conversation_id=?', (native_id,)).fetchone()
            if not current or current[0] != 'CASCADE_RUN_STATUS_IDLE' or current[1]:
                raise RuntimeError('桌面会话在导入期间开始运行，请等待结束后重试')
        if stamp(source_db) != before:
            # SQLite checkpoints can change file stamps without changing a single turn.
            # Compare committed records, rather than rejecting an unchanged WAL snapshot.
            compare_steps(source_db, snapshot)
            with closing(read_db(source_db)) as current, closing(read_db(snapshot)) as saved:
                if current.execute('SELECT * FROM trajectory_metadata_blob ORDER BY id').fetchall() != saved.execute('SELECT * FROM trajectory_metadata_blob ORDER BY id').fetchall():
                    raise RuntimeError('桌面会话在导入期间发生变化，请等待结束后重试')
        fork_db = store / 'conversations' / (new_id + '.db')
        clean_db = root / 'fork.db'
        backup_db(fork_db, clean_db, check)
        steps = compare_steps(snapshot, clean_db)
        os.replace(clean_db, fork_db)
        for suffix in ('-wal', '-shm'):
            Path(str(fork_db) + suffix).unlink(missing_ok=True)
        # The native fork retains context, but does not regenerate the historical transcript.
        # Keep artifacts and an immutable transcript for the web after agy rewrites its live log.
        copy_tree(store / 'brain' / native_id, store / 'brain' / new_id, check)
        archive = store / 'brain' / new_id / ARCHIVE
        archive.mkdir(parents=True, exist_ok=True)
        for name in ('transcript.jsonl', 'transcript_full.jsonl'):
            log = store / 'brain' / native_id / '.system_generated/logs' / name
            if log.is_file():
                shutil.copy2(log, archive / name)
        yield PreparedImport(store, new_id, steps, native_id, web_thread_id)
