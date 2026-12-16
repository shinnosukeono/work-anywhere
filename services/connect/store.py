"""Durable account and device ownership. Only credential digests leave process memory."""
from contextlib import contextmanager
import hashlib
import hmac
import json
import secrets
import sqlite3
import time

from aiohttp import web


def secret():
    return secrets.token_urlsafe(32)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Store:
    def __init__(self, path):
        self.path = path
        with self.transaction() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS users(
                    id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, password TEXT);
                CREATE TABLE IF NOT EXISTS sessions(
                    sha TEXT PRIMARY KEY, uid TEXT NOT NULL, expires INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS codes(
                    email TEXT, purpose TEXT, sha TEXT, expires INTEGER, tries INTEGER,
                    PRIMARY KEY(email,purpose));
                CREATE TABLE IF NOT EXISTS tickets(
                    id TEXT PRIMARY KEY, uid TEXT NOT NULL, expires INTEGER NOT NULL,
                    device TEXT UNIQUE, sha TEXT UNIQUE, code TEXT, tries INTEGER, label TEXT, agents TEXT);
                CREATE TABLE IF NOT EXISTS devices(
                    id TEXT PRIMARY KEY, uid TEXT NOT NULL, sha TEXT UNIQUE NOT NULL,
                    label TEXT NOT NULL, agents TEXT NOT NULL, seen INTEGER NOT NULL);
                CREATE INDEX IF NOT EXISTS owned ON devices(uid);
            """)

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def user(self, email):
        with self.transaction() as db:
            return db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()

    def save_code(self, email, purpose, code):
        now = int(time.time())
        with self.transaction() as db:
            db.execute("DELETE FROM codes WHERE expires<=?", (now,))
            db.execute("INSERT OR REPLACE INTO codes VALUES(?,?,?,?,5)",
                       (email, purpose, digest(code), now + 600))

    def verify(self, email, purpose, code):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM codes WHERE email=? AND purpose=?", (email, purpose)).fetchone()
            if row and row['expires'] > time.time() and row['tries'] > 0:
                if hmac.compare_digest(digest(code), row['sha']):
                    db.execute("DELETE FROM codes WHERE email=? AND purpose=?", (email, purpose))
                    return
                db.execute("UPDATE codes SET tries=tries-1 WHERE email=? AND purpose=?", (email, purpose))
        raise web.HTTPBadRequest(text='验证码无效或已过期，请重新获取')

    def password(self, email, hashed, reset=False):
        with self.transaction() as db:
            if reset:
                if not db.execute("UPDATE users SET password=? WHERE email=?", (hashed, email)).rowcount:
                    raise web.HTTPBadRequest(text='没有可重置的账号')
                db.execute("DELETE FROM sessions WHERE uid=(SELECT id FROM users WHERE email=?)", (email,))
            elif not db.execute("INSERT OR IGNORE INTO users VALUES(?,?,?)",
                                (secret(), email, hashed)).rowcount:
                raise web.HTTPConflict(text='邮箱已注册，请登录或重置密码')

    def session(self, email, old, oauth=False, password=None):
        now = int(time.time())
        token = secret()
        with self.transaction() as db:
            if oauth:
                db.execute("INSERT OR IGNORE INTO users VALUES(?,?,NULL)", (secret(), email))
            row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            if not row or (not oauth and (not password or row['password'] != password)):
                raise web.HTTPUnauthorized(text='登录已失效，请重试')
            db.execute("DELETE FROM sessions WHERE expires<=? OR sha=?", (now, digest(old)))
            db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), row['id'], now + 7*86400))
        return token

    def browser(self, token):
        if not token:
            return None
        with self.transaction() as db:
            return db.execute("""SELECT id,email FROM users JOIN sessions ON uid=id
                              WHERE sha=? AND expires>?""", (digest(token), time.time())).fetchone()

    def logout(self, token):
        with self.transaction() as db:
            db.execute("DELETE FROM sessions WHERE sha=?", (digest(token),))

    def invite(self, uid):
        ticket = secret()
        expires = int(time.time()) + 600
        with self.transaction() as db:
            db.execute("DELETE FROM tickets WHERE uid=? OR expires<=?", (uid, time.time()))
            db.execute("INSERT INTO tickets(id,uid,expires) VALUES(?,?,?)", (ticket, uid, expires))
        return dict(ticket=ticket, expires=expires)

    def cancel(self, uid, ticket):
        with self.transaction() as db:
            db.execute("DELETE FROM tickets WHERE uid=? AND id=?", (uid, ticket))

    def claim(self, ticket, label, agents):
        device = secrets.token_hex(12)
        key = secret()
        code = f'{secrets.randbelow(10**6):06d}'
        with self.transaction() as db:
            updated = db.execute("""UPDATE tickets SET device=?,sha=?,code=?,tries=5,label=?,agents=?
                WHERE id=? AND expires>? AND device IS NULL""",
                (device, digest(key), digest(ticket + code), label, json.dumps(agents), ticket, time.time()))
            if not updated.rowcount:
                raise web.HTTPConflict(text='安装命令已使用或过期，请在网站重新生成')
        return dict(device=device, key=key, code=code)

    def confirm(self, uid, ticket, code):
        with self.transaction() as db:
            row = db.execute("""SELECT * FROM tickets WHERE uid=? AND id=? AND device IS NOT NULL
                             AND expires>? AND tries>0""", (uid, ticket, time.time())).fetchone()
            if not row:
                raise web.HTTPNotFound(text='绑定请求已失效，请重新添加设备')
            if hmac.compare_digest(row['code'], digest(ticket + code)):
                db.execute("INSERT INTO devices VALUES(?,?,?,?,?,0)",
                           (row['device'], uid, row['sha'], row['label'], row['agents']))
                db.execute("DELETE FROM tickets WHERE id=?", (ticket,))
                return row['device']
            db.execute("UPDATE tickets SET tries=tries-1 WHERE id=?", (ticket,))
        raise web.HTTPBadRequest(text='绑定码不正确，请核对设备终端显示的数字')

    def state(self, uid):
        with self.transaction() as db:
            devices = db.execute("SELECT id,label,agents,seen FROM devices WHERE uid=? ORDER BY rowid", (uid,))
            listing = [dict(dict(d), agents=json.loads(d['agents'])) for d in devices]
            pending = db.execute("""SELECT id AS ticket,device,label,agents,expires FROM tickets
                                WHERE uid=? AND expires>? AND (tries IS NULL OR tries>0)""",
                                 (uid, time.time())).fetchone()
        return listing, dict(dict(pending), agents=json.loads(pending['agents'] or '[]')) if pending else None

    def authorize(self, key):
        with self.transaction() as db:
            row = db.execute("SELECT id,uid FROM devices WHERE sha=?", (digest(key),)).fetchone()
            if row:
                return dict(row)
            if db.execute("SELECT 1 FROM tickets WHERE sha=? AND expires>? AND tries>0",
                          (digest(key), time.time())).fetchone():
                return None
        raise web.HTTPUnauthorized(text='设备授权已失效')

    def touch(self, device, agents=None):
        with self.transaction() as db:
            db.execute("UPDATE devices SET seen=?, agents=coalesce(?,agents) WHERE id=?",
                       (int(time.time()), json.dumps(agents) if agents else None, device))

    def owned(self, uid, device):
        with self.transaction() as db:
            row = db.execute("SELECT label FROM devices WHERE uid=? AND id=?", (uid, device)).fetchone()
            if not row:
                raise web.HTTPNotFound(text='设备不存在或已解绑')
            return row['label']

    def change(self, uid, device, label=None):
        with self.transaction() as db:
            if label is None:
                query = db.execute("DELETE FROM devices WHERE uid=? AND id=?", (uid, device))
            else:
                query = db.execute("UPDATE devices SET label=? WHERE uid=? AND id=?", (label, uid, device))
            if not query.rowcount:
                raise web.HTTPNotFound(text='设备不存在或已解绑')
