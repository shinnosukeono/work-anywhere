"""One-use login links and session lifetime for the local web listener."""
from contextlib import contextmanager
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time

SESSION_SECONDS = 30 * 86400


@contextmanager
def unix_address(path):
    """Linux limits sockaddr_un to 107 bytes, even for private home directories."""
    if sys.platform == 'darwin':
        if len(os.fsencode(path)) >= 104:
            raise ValueError('用户主目录路径过长，无法创建 macOS 本机通信套接字。')
        yield str(path)
        return
    if len(os.fsencode(path)) <= 107:
        yield str(path)
        return
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        yield f'/proc/self/fd/{directory}/{path.name}'
    finally:
        os.close(directory)


class Access:
    def __init__(self, settings, store=None):
        self.settings = settings
        self.origin = settings['origin'] or f"http://127.0.0.1:{settings['port']}"
        self.cookie = 'wa_personal_' + str(settings['port'])
        self.lock = threading.Lock()
        self.sessions = {}
        self.store = store  # a private file that keeps browser sign-ins across restarts
        self.load()
        self.link = ''
        self.expires = 0
        self.writers = 0
        self.stopping = False

    def load(self):
        """Restore the sign-ins an earlier run saved for this same address."""
        try:
            record = json.loads(self.store.read_text()) if self.store else {}
        except (OSError, ValueError):
            return
        if not isinstance(record, dict) or record.get('origin') != self.origin:
            return
        now, clock = time.time(), time.monotonic()
        self.sessions = {key: clock + expiry - now for key, expiry in (record.get('sessions') or {}).items()
                         if re.fullmatch('[A-Za-z0-9_-]{43}', key) and isinstance(expiry, (int, float))
                         and now < expiry <= now + SESSION_SECONDS}

    def save(self):
        """Write the live sign-ins with wall-clock expiry. Call with the lock held."""
        if not self.store:
            return
        now, clock = time.time(), time.monotonic()
        record = {'origin': self.origin,
                  'sessions': {key: now + expiry - clock for key, expiry in self.sessions.items() if expiry > clock}}
        temporary = self.store.with_name(self.store.name + '.tmp')
        try:
            with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as file:
                json.dump(record, file)
            os.replace(temporary, self.store)
        except OSError:
            pass  # the sign-in still works until the next restart

    def issue(self):
        with self.lock:
            self.link = secrets.token_urlsafe(32)
            self.expires = time.monotonic() + 600
            return self.origin + '/login#' + self.link

    def redeem(self, code):
        with self.lock:
            now = time.monotonic()
            if not code or now >= self.expires or not hmac.compare_digest(code, self.link):
                return None
            self.link = ''
            self.sessions = {s: ts for s, ts in self.sessions.items() if ts > now}
            session = secrets.token_urlsafe(32)
            self.sessions[session] = now + SESSION_SECONDS
            self.save()
            return session
