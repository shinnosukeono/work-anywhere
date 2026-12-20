"""Only workspace operations can cross the authenticated, device-initiated connection."""
import json
import re
from urllib.parse import urlsplit

from workspace_routes import allowed_route

from release_info import VERSION as CLIENT_VERSION
MAX_BODY = 32 * 1024 * 1024
MAX_ENVELOPE = MAX_BODY + 16384
MAX_FRAME = MAX_ENVELOPE + 16384
CHALLENGE = '/api/e2ee/challenge'
SEALED = '/api/e2ee'
EVENTS = '/api/codex/events'


def encrypted_route(method, target):
    return method == 'POST' and target in (CHALLENGE, SEALED)


def allowed(method, target):
    if len(target) > 8192 or not re.fullmatch(r'/[!-~]+', target):
        return False
    url = urlsplit(target)
    if url.netloc or url.fragment or url.scheme or target.startswith('//'):
        return False
    if method not in ('GET', 'POST'):
        return False
    if url.path in ('/api/preferences', '/api/sidebar') or (method == 'POST' and url.path in (
            '/api/codex/archive', '/api/codex/pin', '/api/codex/projects/pin')):
        return True
    return url.path.startswith('/api/codex/') and allowed_route(method, url.path[len('/api/codex'):])


def pack(identity, kind, body=b'', **fields):
    return json.dumps(dict(id=identity, kind=kind, **fields), separators=(',', ':')).encode() + b'\n' + body


def unpack(frame):
    if not isinstance(frame, bytes) or len(frame) > MAX_FRAME:
        raise ValueError()
    header, separator, body = frame.partition(b'\n')
    if not separator or len(header) > 16384 or len(body) > MAX_ENVELOPE:
        raise ValueError()
    meta = json.loads(header)
    if not isinstance(meta, dict) or not re.fullmatch('[0-9a-f]{32}', meta.get('id', '')):
        raise ValueError()
    return meta, body
