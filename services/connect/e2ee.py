"""Device-only Connect transport. The relay never imports this module."""
import base64
import json
import re
import secrets
import threading
import time

# Shared by the Connect zipapp and the standalone SSH-bridge extension.
MAX_BODY = 32 * 1024 * 1024

INFO = b'Work Anywhere Connect/e2ee/v1'
VERIFY = '/api/e2ee/verify'


def decode_key(text):
    if not isinstance(text, str) or not re.fullmatch('[A-Za-z0-9_-]{43}', text):
        raise ValueError('加密密钥格式错误')
    key = base64.urlsafe_b64decode(text + '=')
    if base64.urlsafe_b64encode(key).rstrip(b'=') != text.encode():
        raise ValueError('加密密钥格式错误')
    return key


def dependencies():
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF
        from cryptography.exceptions import InvalidTag
        return AESGCM, HKDF, hashes.SHA256, InvalidTag
    except ImportError:
        raise ValueError('端到端加密需要在客户端使用的 Python 环境中安装 cryptography，请参阅 Connect 文档。') from None


class Channel:
    """One request per challenge. Reconnecting discards all outstanding challenges."""
    def __init__(self, secret):
        self.key = decode_key(secret)
        self.crypto = dependencies()
        self.pending = {}
        self.lock = threading.Lock()

    def challenge(self):
        with self.lock:
            now = time.monotonic()
            while self.pending and next(iter(self.pending.values())) <= now:
                del self.pending[next(iter(self.pending))]
            if len(self.pending) >= 256:
                raise ValueError()
            value = secrets.token_bytes(32)
            self.pending[value] = now + 90
            return value

    def open(self, data):
        if len(data) < 80:
            raise ValueError()
        with self.lock:
            if self.pending.pop(data[:32], 0) <= time.monotonic():
                raise ValueError()
        # Both endpoints contribute randomness. A replayed challenge alone cannot
        # cause the browser to reuse a traffic key. Counter 0 is request-only.
        AESGCM, HKDF, SHA256, InvalidTag = self.crypto
        key = HKDF(algorithm=SHA256(), length=32, salt=data[:64], info=INFO).derive(self.key)
        cipher = AESGCM(key)
        try:
            plain = cipher.decrypt(bytes(12), data[64:], INFO + b'/request')
        except InvalidTag:
            raise ValueError() from None
        header, sep, body = plain.partition(b'\n')
        if not sep or len(header) > 8192 or len(body) > MAX_BODY:
            raise ValueError()
        meta = json.loads(header)
        if not isinstance(meta, dict) or not all(isinstance(meta.get(k), str) for k in ('method', 'target')):
            raise ValueError()
        return Reply(cipher), meta['method'], meta['target'], body


class Reply:
    def __init__(self, cipher):
        self.cipher = cipher
        self.counter = 0

    def seal(self, kind, data):
        self.counter += 1
        if self.counter >= 2**32:
            raise ValueError()
        return self.cipher.encrypt(self.counter.to_bytes(12, 'big'), data, INFO + b'/' + kind)

    def response(self, status, mime, body):
        meta = json.dumps(dict(status=status, mime=mime), separators=(',', ':')).encode()
        if len(meta) > 256:
            raise ValueError()
        return self.seal(b'response', meta + b'\n' + body)

    def record(self, kind, line=b''):
        frame = self.seal(kind, line)
        return len(frame).to_bytes(4, 'big') + frame
