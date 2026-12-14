"""Resume one idle Antigravity editor conversation via agy ACP, without a fork.

The terminal adapter and web worker take the same advisory lease. Native editors
do not take this lease, so users must leave the editor session idle until done.
"""
import argparse
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit

from gemini_import import backup_db, checked_id, read_db, stamp


def paths(home, sid):
    source = home / '.gemini' / 'antigravity'
    return source, source / 'conversations' / (checked_id(sid) + '.db')


def supported(item, home):
    if os.name != 'posix' or not item.get('resumable') or not item.get('desktop_only'):
        return False
    try:
        source, db = paths(home, item.get('native_id'))
        return (item.get('provider') == 'gemini' and str(db) == item.get('native_path')
                and db.is_file() and (source / 'conversation_summaries.db').is_file()
                and (source / 'brain' / item['native_id']).is_dir()
                and (source.parent / 'antigravity-cli/antigravity-oauth-token').is_file())
    except (OSError, RuntimeError):
        return False


def revision(db):
    # A read-only SQLite backup can create a zero-byte WAL on its first open.
    main, wal = stamp(db)
    return main, wal if wal and wal[1] else None


def idle(source, sid, cwd):
    with closing(read_db(source / 'conversation_summaries.db')) as conn:
        row = conn.execute('SELECT status, not_fully_idle, workspace_uris, last_modified_time '
                           'FROM conversation_summaries WHERE conversation_id=? AND nesting_depth=0', (sid,)).fetchone()
    if not row or row[0] != 'CASCADE_RUN_STATUS_IDLE' or row[1] != 0:
        raise RuntimeError('原会话正在运行或状态不明，请等编辑器结束后再试')
    if not any(Path(unquote(urlsplit(uri).path)).resolve() == cwd.resolve() for uri in json.loads(row[2])):
        raise RuntimeError('原会话项目目录已变化，请刷新会话')
    return row[3]


@contextmanager
def lease(home, sid):
    import fcntl
    state = home / '.local/state/workanywhere/gemini' / checked_id(sid)
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (state / 'lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('原会话正由另一个网页或终端使用') from None
        yield state


@contextmanager
def view(home, sid, cwd):
    source, db = paths(home, sid)
    with lease(home, sid) as state, tempfile.TemporaryDirectory(dir=state) as tmp:
        version = idle(source, sid, cwd)
        before = revision(db)
        if not db.is_file() or db.resolve() != db:
            raise RuntimeError('无法确认原生会话文件，请刷新会话')
        root = Path(tmp)
        store = root / 'antigravity'
        # Keep the CLI login and generated settings outside the editor profile.
        # SQLite must use the same physical database (including its WAL).
        for path in (db, source / 'conversation_summaries.db', source / 'brain' / sid,
                     source / 'annotations' / (sid + '.pbtxt')):
            if path.exists():
                link = store / path.relative_to(source)
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(path)
        if not (store / 'brain' / sid).is_dir():
            raise RuntimeError('原会话日志目录缺失，请先在编辑器打开一次')
        token = 'antigravity-oauth-token'
        shutil.copyfile(source.parent / 'antigravity-cli' / token, store / token)
        (store / token).chmod(0o600)
        backup_db(db, root / 'backup.db', lambda: None)
        if before != revision(db) or version != idle(source, sid, cwd):
            raise RuntimeError('原会话有新活动，请刷新后再发送')
        os.replace(root / 'backup.db', state / 'before-turn.db')
        yield root, version, before


def rpc(process, number, method, params, on_text=None):
    def write(obj):
        process.stdin.write(json.dumps({'jsonrpc': '2.0', **obj}) + '\n')
        process.stdin.flush()
    write({'id': number, 'method': method, 'params': params})
    for line in process.stdout:
        msg = json.loads(line)
        if 'method' not in msg:
            if msg.get('id') != number:
                continue
            if 'error' in msg:
                raise RuntimeError('Gemini 原会话操作失败 (%s, %s)，请先检查原会话' %
                                   (method, msg['error'].get('code')))
            return msg.get('result', {})
        if 'id' in msg:
            # No implicit elevation or filesystem/terminal delegation.
            if msg['method'] == 'session/request_permission':
                write({'id': msg['id'], 'result': {'outcome': {'outcome': 'cancelled'}}})
            else:
                write({'id': msg['id'], 'error': {'code': -32601, 'message': 'Unsupported client operation'}})
        elif on_text and msg['method'] == 'session/update':
            data = msg['params']
            if data.get('sessionId') != params['sessionId']:
                raise RuntimeError('Gemini 返回了其他会话的消息，已停止')
            update = data['update']
            if update.get('sessionUpdate') == 'agent_message_chunk':
                on_text(update['content'].get('text', ''))
    raise RuntimeError('Gemini 连接中断，请先检查原会话，避免重复发送')


def turn(binary, home, sid, cwd, prompt, model, on_text):
    with view(home, sid, cwd) as (root, version, before):
        cmd = [binary, 'acp', '--gemini-dir', str(root), '--app-data-dir', 'antigravity', '--disable-telemetry']
        with subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                              stderr=subprocess.DEVNULL, env={**os.environ, 'AGY_CLI_DISABLE_AUTO_UPDATE': '1'}) as proc:
            try:
                rpc(proc, 1, 'initialize', {'protocolVersion': 1, 'clientCapabilities': {}})
                loaded = rpc(proc, 2, 'session/load', {'sessionId': sid, 'cwd': str(cwd), 'mcpServers': []})
                if loaded.get('sessionId') != sid:
                    raise RuntimeError('Gemini 未确认原会话 ID，消息未发送')
                if model != 'default':
                    rpc(proc, 3, 'session/set_model', {'sessionId': sid, 'modelId': model})
                source, db = paths(home, sid)
                if version != idle(source, sid, cwd) or revision(db) != before:
                    raise RuntimeError('原会话在接管期间发生变化，消息未发送')
                result = rpc(proc, 4, 'session/prompt', {'sessionId': sid, 'prompt': [
                    {'type': 'text', 'text': prompt}]}, on_text)
                if result.get('stopReason') != 'end_turn':
                    raise RuntimeError('原会话未正常结束，请检查编辑器中的记录')
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--agy', required=True)
    parser.add_argument('--conversation', required=True)
    parser.add_argument('--model', default='default')
    parser.add_argument('--bridge', action='store_true')
    args = parser.parse_args()
    def emit(event, **data):
        print(json.dumps(dict(event=event, **data)), flush=True)
    def run(text):
        parts = []
        def receive(chunk):
            parts.append(chunk)
            if args.bridge:
                emit('step_update', step_update=dict(step_type='agent_response', step_index=0, text_delta=chunk))
            else:
                print(chunk, end='', flush=True)
        turn(args.agy, Path.home(), args.conversation, Path.cwd(), text, args.model, receive)
        if args.bridge:
            emit('step_update', step_update=dict(step_type='agent_response', step_index=0, state='DONE'))
            emit('result', result=dict(status='SUCCESS', response=''.join(parts)))
        else:
            print()
    try:
        if args.bridge:
            run(json.loads(sys.stdin.readline())['message']['content'])
        else:
            print('Gemini 原会话', args.conversation, '· 请先停止其他端的操作。输入 /exit 退出。')
            while True:
                text = input('> ').strip()
                if text == '/exit':
                    return
                if text:
                    run(text)
    except (KeyboardInterrupt, EOFError):
        return
    except (RuntimeError, OSError, sqlite3.Error, ValueError, KeyError) as exc:
        message = str(exc) if isinstance(exc, RuntimeError) else '无法确认 Gemini 原会话状态，请检查本机登录和历史'
        if args.bridge:
            emit('result', result=dict(status='ERROR', error=message))
        else:
            print(message, file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    main()
