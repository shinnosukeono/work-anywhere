"""Read-only native message anchors; no client clocks and no task control.

The API must verify a submitted anchor against its originating bridge before
saving it. A missing/older native index is unavailable, never an empty history.
"""
import hashlib
import json
from pathlib import Path
import sqlite3
import re
from contextlib import closing
from urllib.parse import parse_qs, urlsplit


class WatermarkUnavailable(Exception):
    def __init__(self, message, *, index_unavailable=False):
        super().__init__(message)
        self.index_unavailable = index_unavailable


def anchor(stream, sequence, message_id, content):
    if (not isinstance(message_id, str) or not 0 < len(message_id) <= 512
            or not message_id.isprintable() or type(sequence) is not int
            or not 0 <= sequence < 2**53):
        raise WatermarkUnavailable('Stable message identity unavailable')
    digest = hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True,
                                      separators=(',', ':')).encode()).hexdigest()
    return {'stream': hashlib.sha256(stream.encode()).hexdigest(), 'seq': sequence,
            'id': message_id, 'digest': digest}


def same_content(left, right):
    return bool(isinstance(left, dict) and isinstance(right, dict)
                and all(left.get(k) == right.get(k) for k in ('stream', 'id', 'digest')))


def codex_snapshot(home, thread_id, *, wanted=None):
    """Trusted Codex database ordinals, scoped to one native thread.

    Both the head and the selected anchors come from the same SQLite read
    snapshot. updated_at_ordinal covers edits without relying on timestamps.
    IDs match the original turn:item IDs returned by thread/turns/list.
    """
    from native_sessions import codex_user_text
    path = Path(home) / 'thread_history_1.sqlite'
    marks = {}
    head = None
    if wanted is not None and (not isinstance(wanted, (set, frozenset)) or len(wanted) > 128
                               or any(not isinstance(k, str) or ':' not in k for k in wanted)):
        raise WatermarkUnavailable('Message selection exceeds reading budget')
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
            db.execute('BEGIN')  # Head and validation lookup must observe one native read snapshot.
            columns = 'turn_id,item_id,rollout_ordinal,updated_at_ordinal,item_json,item_type'
            base = ("SELECT " + columns + " FROM thread_items WHERE thread_id=? "
                    "AND item_type IN ('userMessage','agentMessage')")
            # Catalogs need only the head. Do not parse every long native history on every refresh.
            def selected_rows():
                # Stream rows: a history containing many large image inputs must
                # not materialize them all just to calculate its current head.
                query = ("SELECT turn_id,item_id,rollout_ordinal,updated_at_ordinal,item_type "
                         "FROM thread_items WHERE thread_id=? AND item_type IN ('userMessage','agentMessage') "
                         "ORDER BY MAX(rollout_ordinal,COALESCE(updated_at_ordinal,rollout_ordinal)) DESC LIMIT 129")
                # Sort small identity/ordinal columns, not many base64-bearing item_json values.
                for number, (turn, item, ordinal, updated, kind) in enumerate(db.execute(query, (thread_id,))):
                    if type(ordinal) is not int or (updated is not None and type(updated) is not int):
                        raise WatermarkUnavailable('Native message ordinal unavailable')
                    if head and max(ordinal, updated or ordinal) < head['seq']:
                        break
                    if number >= 128:
                        raise WatermarkUnavailable('Visible native message head could not be bounded')
                    raw = db.execute('SELECT item_json FROM thread_items WHERE thread_id=? AND turn_id=? AND item_id=?',
                                     (thread_id, turn, item)).fetchone()
                    if raw is None:
                        raise WatermarkUnavailable('Native message disappeared from read snapshot')
                    yield True, (turn, item, ordinal, updated, raw[0], kind)
                if wanted is None:
                    query, params = base + ' LIMIT 1025', (thread_id,)
                elif wanted:
                    item_ids = list({key.split(':', 1)[1] for key in wanted})
                    query = base + ' AND item_id IN (' + ','.join('?' for _ in item_ids) + ')'
                    params = (thread_id, *item_ids)
                else:
                    return
                for number, row in enumerate(db.execute(query, params)):
                    if number >= 1024:
                        raise WatermarkUnavailable('Use a bounded message selection')
                    yield False, row
            consumed = 0
            for is_head, (turn_id, item_id, ordinal, updated, raw, kind) in selected_rows():
                if len(raw) > 32 * 1024 * 1024:
                    raise WatermarkUnavailable('Native reading item exceeds budget')
                consumed += len(raw.encode('utf-8')) if isinstance(raw, str) else len(raw)
                if consumed > 64 * 1024 * 1024:
                    raise WatermarkUnavailable('Native reading snapshot exceeds budget')
                item = json.loads(raw)
                if (not isinstance(item, dict) or not turn_id or not item_id
                        or item.get('id') != item_id or item.get('type') != kind
                        or type(ordinal) is not int or (updated is not None and type(updated) is not int)):
                    raise WatermarkUnavailable('Native message index identity mismatch')
                content = item.get('content', []) if kind == 'userMessage' else item.get('text', '')
                # Match the public history's context-only user-message filtering.
                if kind == 'userMessage' and not codex_user_text(content) and not item.get('clientId'):
                    continue
                if kind == 'agentMessage' and (not isinstance(content, str) or not content.strip()):
                    continue
                message_id = str(turn_id) + ':' + str(item_id)
                mark = anchor('codex-index-v1:' + thread_id, max(ordinal, updated or ordinal), message_id,
                              [kind, content, item.get('phase'), item.get('clientId')])
                if is_head and (head is None or mark['seq'] > head['seq']):
                    head = mark
                elif is_head and mark['seq'] == head['seq'] and mark['id'] != head['id']:
                    raise WatermarkUnavailable('Native message ordinal is ambiguous')
                if wanted is None or message_id in wanted:
                    marks[message_id] = mark
        return {'head': head, 'messages': marks}
    except (OSError, sqlite3.Error) as error:
        raise WatermarkUnavailable('Native message index unavailable', index_unavailable=True) from error
    except (ValueError, TypeError) as error:
        raise WatermarkUnavailable('Native message content unavailable') from error


def verify(snapshot, requested):
    """Return only an exact current native marker, never a client supplied seq."""
    if (not isinstance(requested, dict) or set(requested) != {'stream', 'seq', 'id', 'digest'}
            or type(requested['seq']) is not int or not 0 <= requested['seq'] < 2**53
            or not isinstance(requested['id'], str) or not 0 < len(requested['id']) <= 512
            or not requested['id'].isprintable()
            or any(not isinstance(requested[k], str) or not re.fullmatch(r'[0-9a-f]{64}', requested[k])
                   for k in ('stream', 'digest'))):
        return None
    trusted = snapshot['messages'].get(requested.get('id'))
    return trusted if trusted == requested else None


def codex_page(home, thread_id, turns):
    """Only anchor RPC items whose raw public content matches the native index.

    An index update between the RPC read and index read must not certify an old
    rendered body as the newly edited message. Enrichment may later replace a
    displayed ID, so the bridge attaches the matched anchor before enrichment.
    """
    items = []
    for turn in reversed(turns):
        if not isinstance(turn, dict) or not isinstance(turn.get('id'), str):
            raise WatermarkUnavailable('Native turn identity unavailable')
        if not isinstance(turn.get('items', []), list):
            raise WatermarkUnavailable('Native message list unavailable')
        for item in turn.get('items', []):
            if not isinstance(item, dict):
                raise WatermarkUnavailable('Native message identity unavailable')
            if item.get('type') in ('userMessage', 'agentMessage') and isinstance(item.get('id'), str) and item['id']:
                items.append((turn['id'] + ':' + item['id'], item))
    items = items[-128:]
    snapshot = codex_snapshot(home, thread_id, wanted={mid for mid, _ in items})
    matched = {}
    for message_id, item in items:
        trusted = snapshot['messages'].get(message_id)
        if not trusted:
            continue
        kind = item['type']
        content = item.get('content', []) if kind == 'userMessage' else item.get('text', '')
        observed = anchor('codex-index-v1:' + thread_id, trusted['seq'], message_id,
                          [kind, content, item.get('phase'), item.get('clientId')])
        if same_content(trusted, observed):
            matched[message_id] = trusted
    return {'head': snapshot['head'], 'messages': matched}


def claude_snapshot(item, *, wanted=None, nonblocking=False):
    """Anchors from the same incremental native JSONL parser snapshot as history.

    Physical committed byte offsets order writes, including edits with reused
    UUIDs; full raw row hashes cover images without caching their encoded bytes.
    """
    import native_sessions
    if item.get('provider') != 'claude' or not item.get('native_path'):
        raise WatermarkUnavailable('Native Claude source unavailable')
    if wanted is not None and (not isinstance(wanted, (set, frozenset)) or len(wanted) > 128):
        raise WatermarkUnavailable('Message selection exceeds reading budget')
    try:
        messages = native_sessions.claude_reading(item, nonblocking=nonblocking)
        return claude_messages_snapshot(messages, wanted=wanted)
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise WatermarkUnavailable('Native Claude source unavailable') from error


def claude_messages_snapshot(messages, *, wanted=None):
    """Use markers from the exact parser snapshot that supplied rendered text."""
    head, marks = None, {}
    for message in messages:
        if message.get('role') not in ('user', 'assistant'):
            continue
        marker = message.get('read_marker')
        if marker is None:
            raise WatermarkUnavailable('Native Claude append is not yet committed')
        if head is None or marker['seq'] > head['seq']:
            head = marker
        if wanted is None or message['id'] in wanted:
            if message['id'] in marks:
                raise WatermarkUnavailable('Ambiguous native Claude identity')
            marks[message['id']] = marker
            if len(marks) > 128:
                raise WatermarkUnavailable('Use a bounded message selection')
    return {'head': head, 'messages': marks}


def ordered_snapshot(source, messages, *, wanted=None):
    """Generation-verified positions for a bridge-owned composite history.

    The caller holds its source lock and supplies its actual ordered history,
    excluding waiting drafts. IDs come from that history, never text matching.
    A content-addressed generation changes on append/edit/reorder; the API may
    enter a different generation only by reading its verified current head.
    Positions are server source order, not client or message timestamps.
    """
    if not isinstance(source, str) or not source or not isinstance(messages, list) or len(messages) > 65536:
        raise WatermarkUnavailable('Source reading snapshot exceeds budget')
    if wanted is not None and (not isinstance(wanted, (set, frozenset)) or len(wanted) > 128):
        raise WatermarkUnavailable('Message selection exceeds reading budget')
    generation = hashlib.sha256(('ordered-history-v1:' + source).encode())
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    identities, selected, head = set(), [], None
    budget = 64 * 1024 * 1024
    try:
        for sequence, message in enumerate(messages):
            if not isinstance(message, dict):
                raise WatermarkUnavailable('Invalid source message')
            if message.get('role') not in ('user', 'assistant'):
                continue
            mid = message.get('id')
            if not isinstance(mid, str) or mid in identities:
                raise WatermarkUnavailable('Ambiguous source message identity')
            identities.add(mid)
            # Include source-owned attachment identities and all content fields;
            # do not make the marker depend on a previously attached marker.
            content = {k: v for k, v in message.items() if k != 'read_marker'}
            digest = hashlib.sha256()
            for chunk in encoder.iterencode(content):
                raw = chunk.encode('utf-8');budget -= len(raw)
                if budget < 0:
                    raise WatermarkUnavailable('Source reading content exceeds budget')
                digest.update(raw)
            item = (sequence, mid, digest.hexdigest())
            generation.update(json.dumps(item, separators=(',', ':')).encode())
            head = item
            if wanted is None or mid in wanted:
                selected.append(item)
                if len(selected) > 128:
                    raise WatermarkUnavailable('Use a bounded message selection')
    except (TypeError, ValueError, UnicodeError) as error:
        raise WatermarkUnavailable('Invalid source reading content') from error
    stream = generation.hexdigest()
    def marker(item):
        seq, mid, digest = item
        # Reuse native marker validation without re-encoding message content.
        checked = anchor('shape-validation', seq, mid, None)
        return {**checked, 'stream': stream, 'digest': digest}
    return {'head': marker(head) if head else None,
            'messages': {mid: marker((seq, mid, digest)) for seq, mid, digest in selected}}


def ordered_page(source, messages, *, wanted=None, only=False):
    if only:
        return ordered_snapshot(source, messages, wanted=wanted)
    try:
        selection = {m.get('id') for m in messages[-128:] if m.get('role') in ('user', 'assistant')}
        snapshot = ordered_snapshot(source, messages, wanted=selection)
        marked = [{**m, **({'read_marker': snapshot['messages'][m['id']]} if m.get('id') in snapshot['messages'] else {})}
                  for m in messages]
        return marked, {'read_sync_available': True, 'read_head': snapshot['head']}
    except WatermarkUnavailable:
        return messages, {'read_sync_available': False, 'read_head': None}


def gemini_source_available(item):
    """Do not certify a fallback when every native backing source is missing."""
    if not item.get('native_path'):
        return True
    import native_sessions
    path = Path(item['native_path'])
    transcript = native_sessions.antigravity_transcript_path(item)
    indexed = path.parent.parent / 'conversation_summaries.db'
    if transcript is not None and transcript.is_file():
        with transcript.open('rb') as handle:
            handle.seek(0, 2)
            if handle.tell():
                handle.seek(-1, 2)
                if handle.read(1) != b'\n':
                    return False
        return True
    return indexed.is_file()


def source_stamp(item):
    """Cheap validity guard, not a timestamp-based reading position.

    No native body or database query is read before project authorization.
    Own messages already reside in the trusted bridge state; hash them so an
    equal-length streamed edit invalidates a previously verified cached head.
    """
    own = hashlib.sha256()
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    budget = 64 * 1024 * 1024
    try:
        for chunk in encoder.iterencode(item.get('messages', [])):
            raw = chunk.encode();budget -= len(raw)
            if budget < 0:
                raise WatermarkUnavailable('Source reading content exceeds budget')
            own.update(raw)
        paths = []
        if item.get('native_path'):
            path = Path(item['native_path']);paths.append(path)
            if item.get('provider') == 'gemini':
                import native_sessions
                db = path.parent.parent / 'conversation_summaries.db'
                paths.extend((db, Path(str(db) + '-wal')))
                transcript = native_sessions.antigravity_transcript_path(item)
                if transcript is not None:
                    paths.extend((transcript, transcript.parent.parent.parent / '.workanywhere-import' / 'transcript.jsonl'))
        signatures = []
        for path in paths:
            try:
                stat = path.stat()
                signatures.append((str(path),stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns))
            except FileNotFoundError:
                signatures.append((str(path),None))
        return (item.get('provider'),item.get('native_id'),item.get('native_path'),own.hexdigest(),tuple(signatures))
    except (TypeError,ValueError,UnicodeError) as error:
        raise WatermarkUnavailable('Invalid source reading state') from error


def remember_head(cache, item, snapshot, before):
    try:
        unchanged = source_stamp(item) == before
    except (WatermarkUnavailable,OSError):
        unchanged = False
    if not unchanged:
        cache.pop(item['id'],None)
        return False
    if len(cache) >= 5000 and item['id'] not in cache:
        cache.pop(next(iter(cache)))
    cache[item['id']] = (before, dict(snapshot['head']) if snapshot['head'] else None)
    return True


def cached_head(cache, item):
    previous = cache.get(item['id'])
    if previous is None:
        return {'read_sync_available': False, 'read_head': None}
    try:
        if source_stamp(item) == previous[0]:
            return {'read_sync_available': True, 'read_head': previous[1]}
    except (WatermarkUnavailable,OSError):
        pass
    cache.pop(item['id'],None)
    return {'read_sync_available': False, 'read_head': None}


def handle(handler, path, resolver, *, post=False):
    """Authenticated bridge route, only observes and verifies native read metadata."""
    match = re.fullmatch(r'/threads/([0-9a-f-]{36})/read-progress', path)
    if not match:
        return False
    try:
        providers = parse_qs(urlsplit(handler.path).query).get('provider', ['codex'])
        if len(providers) != 1 or providers[0] not in ('codex', 'claude', 'gemini'):
            raise ValueError('Invalid reading provider')
        requested = None
        wanted = set()
        if post:
            length = int(handler.headers.get('Content-Length', '0'))
            if not 1 <= length <= 2048:
                raise ValueError('Invalid reading request size')
            if handler.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                handler.send_json(415, {'error': 'JSON required'})
                return True
            payload = json.loads(handler.rfile.read(length))
            if not isinstance(payload, dict) or set(payload) != {'marker'}:
                raise ValueError('Invalid reading request')
            requested = payload['marker']
            # Validate shape without touching the native source for malformed input.
            if (not isinstance(requested, dict) or not isinstance(requested.get('id'), str)
                    or verify({'messages': {requested.get('id'): requested}}, requested) is None):
                raise ValueError('Invalid reading marker')
            wanted = {requested['id']}
        snapshot = resolver(match[1], providers[0], wanted)
        if snapshot is None:
            handler.send_json(404, {'error': 'Thread not found'})
        elif post:
            checked = verify(snapshot, requested)
            if checked is None:
                handler.send_json(409, {'error': '消息版本已变化，阅读状态尚未对齐，请刷新后重试'})
            else:
                handler.send_json(200, {'marker': checked, 'head': snapshot['head']})
        else:
            handler.send_json(200, {'head': snapshot['head']})
    except (ValueError, TypeError):
        handler.send_json(400, {'error': 'Invalid reading request'})
    except (WatermarkUnavailable, OSError, sqlite3.Error):
        handler.send_json(503, {'error': '原生阅读水位暂不可核对，原有未读保留'})
    return True
