"""Identify Antigravity origins and expose idle CLI records in the editor store."""
from contextlib import closing
from functools import lru_cache
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid

CLI = 'antigravity-cli'
EDITOR = 'antigravity'


@lru_cache(maxsize=2048)
def _origin(path, inode, modified, changed):
    # The summary source is often blank or reflects the most recent client.
    # Read the creation client from the first generation, never the prompt.
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=0)) as db:
        row = db.execute('SELECT substr(data,1,65536) FROM gen_metadata ORDER BY idx LIMIT 1').fetchone()
        if row and isinstance(row[0], bytes):
            match = re.search(rb'CORTEX_TRAJECTORY_SOURCE_([A-Z_]+)', row[0])
            if match:
                return match[1].decode('ascii')
        # Confirmed in agy 1.5.30 even before the first model response.
        meta = db.execute('SELECT source FROM trajectory_meta LIMIT 1').fetchone()
        return {17: 'CLI', 22: 'VSCODE'}.get(meta[0]) if meta else None


def origin(path, summary_source=''):
    try:
        info = path.stat()
        # A quickly replaced database can reuse its inode and filesystem clock tick.
        # Only cache once that tick is safely in the past.
        read = _origin if time.time_ns() - info.st_ctime_ns > 2_000_000_000 else _origin.__wrapped__
        name = read(path, info.st_ino, info.st_mtime_ns, info.st_ctime_ns)
    except (OSError, sqlite3.Error):
        name = None
    name = name or (summary_source or '').removeprefix('CORTEX_TRAJECTORY_SOURCE_')
    if name == 'CLI':
        return 'cli'
    if name in ('VSCODE', 'VS_CODE', 'VISUAL_STUDIO'):
        return 'plugin'
    if name in ('DESKTOP', 'ANTIGRAVITY', 'ANTIGRAVITY_APP', 'APP', 'GEMINI_APP', 'JETBOX'):
        return 'desktop'
    return 'cli' if path.parent.parent.name == CLI else 'editor'


def alias_target(path):
    """Recognize only links to the same ID in the sibling CLI store."""
    cli = path.parent.parent.parent / CLI / 'conversations' / path.name
    try:
        if path.is_symlink() and path.readlink() == cli and not cli.is_symlink():
            return cli
    except OSError:
        pass
    return None


def expose(home, item):
    """Never change an existing file or write to either client's SQLite index."""
    sid = item.get('native_id')
    if (os.name != 'posix' or not isinstance(sid, str) or item.get('desktop_only')
            or item.get('external_active') or not item.get('editor_link_ready')):
        return False
    try:
        if str(uuid.UUID(sid)) != sid:
            return False
        cli = home / '.gemini' / CLI
        editor = cli.parent / EDITOR
        db = Path('conversations') / (sid + '.db')
        if (str(cli / db) != item.get('native_path') or not (editor / 'conversation_summaries.db').is_file()
                or cli.resolve() != cli or editor.resolve() != editor):
            return False
        paths = [Path('brain') / sid]
        annotation = Path('annotations') / (sid + '.pbtxt')
        if (cli / annotation).is_file():
            paths.append(annotation)
        paths.append(db)  # the editor can discover the conversation only after the other links are ready
        if not (cli / db).is_file() or not (cli / paths[0]).is_dir():
            return False
        pending = []
        for rel in paths:
            source, target = cli / rel, editor / rel
            if source.resolve() != source or target.parent.resolve() != target.parent:
                return False
            if target.is_symlink():
                if target.readlink() != source:
                    return False
            elif target.exists():
                return False
            else:
                pending.append((source, target))
        if not pending:
            return True
        # Check again just before publishing. Do not take over a real editor record
        # whose DB is temporarily missing but whose index still claims this ID.
        for store in (cli, editor):
            index = store / 'conversation_summaries.db'
            with closing(sqlite3.connect(index.as_uri()+'?mode=ro', uri=True, timeout=0)) as conn:
                row = conn.execute('SELECT app_data_dir,status,not_fully_idle,nesting_depth,parent_conversation_id '
                                   'FROM conversation_summaries WHERE conversation_id=?', (sid,)).fetchone()
            if not row:
                if store == cli:
                    return False
                continue
            if row[1] != 'CASCADE_RUN_STATUS_IDLE' or row[2] != 0 or row[3] != 0 or row[4]:
                return False
            if row[0] != CLI and not (store == editor and alias_target(editor / db)):
                return False
        created = []
        try:
            for source, target in pending:
                target.parent.mkdir(mode=0o700, exist_ok=True)
                target.symlink_to(source, target_is_directory=source.is_dir())
                created.append((source, target))
        except OSError:
            for source, target in reversed(created):
                if target.is_symlink() and target.readlink() == source:
                    target.unlink()
            return False
        return True
    except (OSError, sqlite3.Error, ValueError, RuntimeError):
        return False


def check_editor_idle(home, sid):
    # A queued web turn can start after the editor has taken over the same file.
    if not isinstance(sid, str) or not re.fullmatch(r'[0-9a-f-]{36}', sid):
        return
    editor = home / '.gemini' / EDITOR
    if not alias_target(editor / 'conversations' / (sid + '.db')):
        return
    try:
        index = editor / 'conversation_summaries.db'
        with closing(sqlite3.connect(index.as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            row = db.execute('SELECT status, not_fully_idle FROM conversation_summaries '
                             'WHERE conversation_id=?', (sid,)).fetchone()
    except sqlite3.Error as exc:
        raise RuntimeError('暂时无法确认编辑器状态，请检查原会话') from exc
    if row and (row[0] != 'CASCADE_RUN_STATUS_IDLE' or row[1] != 0):
        raise RuntimeError('编辑器正在使用这条 CLI 会话，请稍后再发送')
