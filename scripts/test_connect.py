"""Real TLS+WSS relay, generated installer and fake CLI, all confined to temporary user directories."""
import http.client
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlsplit

from aiohttp import web
from aiohttp.test_utils import make_mocked_request

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_connect import SOURCE, build
sys.path.insert(0, str(SOURCE))
from auth import Auth
from store import Store

UI = '--ui' in sys.argv
if UI:
    sys.argv.remove('--ui')

TLS_SERVER = """
import os, sys, ssl
from pathlib import Path
from server import create, web
os.umask(0o077)
ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain('cert.pem','key.pem')
port=int(sys.argv[1])
web.run_app(create(f'https://127.0.0.1:{port}',Path(sys.argv[3]),os.getenv('WA_REQUIRE_EMAIL_CODE')!='0',sys.argv[2]),host='127.0.0.1',port=port,
            access_log=None,ssl_context=ctx,shutdown_timeout=1)
"""


def wait_for(check, seconds=15):
    deadline = time.monotonic()+seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(.15)
    raise AssertionError('condition timed out')


class AuthTests(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_signup_does_not_replace_password(self):
        with tempfile.TemporaryDirectory() as tmp:
            auth = Auth(Store(Path(tmp)/'db'), 'https://example.test')
            email = 'registered@example.test'
            auth.db.password(email, 'original')
            req = make_mocked_request('POST', '/api/auth/code')
            with patch('auth.send_mail') as mail:
                result = await auth.handle(req, 'code', dict(email=email, purpose='register'))
                self.assertEqual(json.loads(result.body), {'ok': True})
                mail.assert_called_once()
                code = mail.call_args.args[2]
            with self.assertRaises(web.HTTPConflict):
                await auth.handle(req, 'register', dict(email=email, code=code, password='new test password'))
            self.assertEqual(auth.db.user(email)['password'], 'original')

    async def test_unverified_account_does_not_link_or_reset_after_mail_is_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'db'
            with sqlite3.connect(path) as db:
                db.execute('CREATE TABLE users(id TEXT PRIMARY KEY,email TEXT UNIQUE NOT NULL,password TEXT)')
                db.execute("INSERT INTO users VALUES('uid','legacy@example.test','old')")
            store = Store(path)
            self.assertTrue(store.verified('legacy@example.test'))
            email = 'unverified@example.test'
            store.password(email, 'initial', verified=False)
            store = Store(path)
            self.assertFalse(store.verified(email))
            with self.assertRaises(web.HTTPConflict):
                store.session(email, '', oauth=True)
            with self.assertRaises(web.HTTPBadRequest):
                store.password(email, 'unexpected', reset=True)
            auth = Auth(store, 'https://example.test')
            with patch('auth.send_mail') as mail:
                await auth.handle(make_mocked_request('POST', '/api/auth/code'), 'code',
                                  dict(email=email, purpose='reset'))
                mail.assert_not_called()
            self.assertEqual(store.user(email)['password'], 'initial')

    async def test_state_and_verified_email(self):
        with tempfile.TemporaryDirectory() as tmp:
            auth = Auth(Store(Path(tmp)/'db'), 'https://example.test')
            for provider in ('github','google'):
                auth.providers[provider] = ('id','secret')
                for verified in (False,True):
                    path = '/oauth/'+provider
                    info = dict(provider=provider)
                    with self.assertRaises(web.HTTPFound) as begin:
                        await auth.oauth(make_mocked_request('GET',path,match_info=info))
                    params = parse_qs(urlsplit(begin.exception.location).query)
                    self.assertEqual(params['code_challenge_method'],['S256'])
                    state = params['state'][0]
                    callback = path+'/callback?code=dummy&state='+state
                    with self.assertRaises(web.HTTPBadRequest):
                        await auth.oauth(make_mocked_request('GET',callback,match_info=info))
                    headers = {'Cookie':auth.cookie+'_oauth='+state}
                    email = provider+'@example.test'
                    profile = ([dict(verified=verified,primary=True,email=email)] if provider=='github'
                               else dict(email=email,email_verified=verified))
                    with patch('auth.aiohttp.ClientSession') as session:
                        http = MagicMock()
                        session.return_value.__aenter__.return_value = http
                        http.post.return_value.__aenter__.return_value.json = AsyncMock(return_value={'access_token':'fake'})
                        http.get.return_value.__aenter__.return_value.json = AsyncMock(return_value=profile)
                        with self.assertRaises(web.HTTPSeeOther) as done:
                            await auth.oauth(make_mocked_request('GET',callback,headers,match_info=info))
                    self.assertEqual(auth.cookie in done.exception.cookies,verified)
                    self.assertEqual(bool(auth.db.user(email)),verified)
                    with self.assertRaises(web.HTTPBadRequest):
                        await auth.oauth(make_mocked_request('GET',callback,headers,match_info=info))

    async def test_existing_verification_failures_preserve_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            auth = Auth(Store(Path(tmp)/'db'), 'https://example.test')
            email, password = 'old@example.test', 'original test password'
            hashed = auth.hasher.hash(password)
            auth.db.password(email, hashed, verified=False)
            uid = auth.db.user(email)['id']
            token = auth.db.session(email, '', password=hashed)
            req = make_mocked_request('POST', '/api/auth/verify-email', {'Cookie':auth.cookie+'='+token})
            data = dict(password=password, code='TESTCODE01')
            with patch('auth.send_mail', side_effect=OSError('mail offline')):
                with self.assertRaises(web.HTTPServiceUnavailable):
                    await auth.handle(req, 'verification-code', data)
            self.assertFalse(auth.db.verified(email))
            purpose = 'verify:'+uid
            auth.db.save_code(email, 'reset', data['code'])
            with self.assertRaises(web.HTTPBadRequest):
                await auth.handle(req, 'verify-email', data)
            auth.db.save_code(email, purpose, data['code'])
            for _ in range(5):
                with self.assertRaises(web.HTTPBadRequest):
                    auth.db.confirm_email(token, uid, email, hashed, 'WRONG')
            with self.assertRaises(web.HTTPBadRequest):
                auth.db.confirm_email(token, uid, email, hashed, data['code'])
            auth.db.save_code(email, purpose, data['code'])
            with auth.db.transaction() as db:
                db.execute('UPDATE codes SET expires=0 WHERE purpose=?', (purpose,))
            with self.assertRaises(web.HTTPBadRequest):
                auth.db.confirm_email(token, uid, email, hashed, data['code'])
            auth.db.save_code(email, purpose, data['code'])
            with self.assertRaises(web.HTTPUnauthorized):
                auth.db.confirm_email(token, uid, email, 'stale password', data['code'])
            auth.db.logout(token)
            with self.assertRaises(web.HTTPUnauthorized):
                auth.db.confirm_email(token, uid, email, hashed, data['code'])
            self.assertFalse(auth.db.verified(email))
            self.assertEqual(auth.db.user(email)['password'], hashed)


@unittest.skipUnless(sys.platform.startswith('linux') and os.getuid() != 0, 'requires ordinary Linux user')
class Connect(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.bundle = cls.root/'vps'
        build(cls.bundle)
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-subj','/CN=localhost',
                        '-days','1','-addext','subjectAltName=IP:127.0.0.1','-keyout','key.pem','-out','cert.pem'],
                       cwd=cls.bundle, check=True, stderr=subprocess.DEVNULL)
        cls.context = ssl.create_default_context(cafile=cls.bundle/'cert.pem')

    def setUp(self):
        # Build once, isolate every test's database, clients and modified assets.
        case = tempfile.TemporaryDirectory()
        self.addCleanup(case.cleanup)
        self.root = Path(case.name)
        self.bundle = self.root/'vps'
        shutil.copytree(type(self).bundle, self.bundle)
        self.http = self._testMethodName.startswith('test_ui')
        self.password_only = 'password_only' in self._testMethodName
        self.prefix = '/connect' if self._testMethodName.endswith('_shared') else ''
        with socket.socket() as s:
            s.bind(('127.0.0.1',0))
            self.port = s.getsockname()[1]
        self.origin = ('http' if self.http else 'https') + '://127.0.0.1:' + str(self.port)
        # Keep accounts, mail and device pins independent across scenarios.
        self.state = self.bundle/('state-' + self._testMethodName)
        self.mail = self.state/'test-mail.txt'
        self.path = self.state/'connect.sqlite'
        self.launch()
        self.addCleanup(self.shutdown)
        self.cookies = {}

    def shutdown(self):
        if self.server.poll() is None:
            self.server.terminate()
            self.server.wait(timeout=8)

    def launch(self):
        args = ['server.py','--demo','--port',str(self.port),'--state',str(self.state),
                '--base-path',self.prefix] if self.http else ['-c', TLS_SERVER, str(self.port),self.prefix,str(self.state)]
        self.server = subprocess.Popen([sys.executable,*args],cwd=self.bundle,
            env={'HOME':str(self.root),'PATH':'/usr/bin:/bin','LANG':'C.UTF-8',
                 'WA_REQUIRE_EMAIL_CODE':'0' if self.password_only else '1'},stdout=subprocess.DEVNULL)
        def ready():
            self.assertIsNone(self.server.poll())
            with socket.socket() as s:
                return s.connect_ex(('127.0.0.1',self.port))==0
        wait_for(ready)

    def open(self, path, data=None, user='alice', **headers):
        conn = http.client.HTTPSConnection('127.0.0.1', self.port, context=self.context, timeout=10)
        if user in self.cookies:
            headers.setdefault('Cookie', self.cookies[user])
        if data is not None:
            headers['Content-Type'] = 'application/json'
            if user:
                headers.setdefault('Origin',self.origin)
        conn.request('GET' if data is None else 'POST',path,json.dumps(data) if data is not None else None,headers)
        return conn, conn.getresponse()

    def req(self, path, data=None, status=200, user='alice', **headers):
        conn, response = self.open(path, data, user, **headers)
        try:
            raw = response.read()
            self.assertEqual(response.status,status,(path,raw[:130]))
            if response.getheader('Set-Cookie'):
                self.assertIn('Secure',response.getheader('Set-Cookie'))
                self.assertIn('HttpOnly',response.getheader('Set-Cookie'))
                self.cookies[user] = response.getheader('Set-Cookie').split(';')[0]
            return json.loads(raw) if response.headers.get_content_type()=='application/json' else raw
        finally:
            conn.close()

    def signup(self, name):
        data = dict(email=name+'@example.test',password='a good test phrase')
        self.req('/api/auth/code',dict(email=data['email'],purpose='register'),user=name)
        code = self.mail.read_text().splitlines()[-1].split()[-1]
        self.req('/api/auth/register',dict(data,code='wrong'),400,user=name)
        self.req('/api/auth/register',dict(data,code=code),user=name)
        self.req('/api/auth/register',dict(data,code=code),400,user=name)
        return data

    def ticket(self):
        self.req('/api/devices/invite',{})
        return self.req('/api/devices')['pending']['ticket']

    def test_create_account_pages_and_verification(self):
        for path in ('/register','/login','/reset-password'):
            self.assertIn(b'id="credentials"',self.req(path))
        self.req('/api/devices',status=401)
        data = dict(email='New.User@example.test',password='a good test phrase')
        request = dict(email=data['email'],purpose='register')
        self.req('/api/auth/code',request,status=403,Origin='https://other.example.test')
        self.assertEqual(self.req('/api/auth/code',request),{'ok':True})
        code = self.mail.read_text().splitlines()[-1].split()[-1]
        self.req('/api/auth/code',request,status=429)
        self.req('/api/auth/register',dict(data,code=code,password='short'),400)
        self.req('/api/auth/reset',dict(data,code=code),400)
        self.req('/api/auth/register',dict(data,code=code,email='other@example.test'),400)
        self.assertFalse(self.req('/api/auth/session')['remembered'])
        self.req('/api/auth/register',dict(data,code=code.lower()))
        self.assertEqual(self.req('/api/auth/session')['username'],data['email'].lower())
        self.assertEqual(self.req('/api/devices')['devices'],[])
        for path in ('/register','/login','/reset-password'):
            self.req(path,status=303)

    def test_existing_account_email_verification_and_recovery(self):
        data = self.signup('alice')
        self.signup('other')
        with sqlite3.connect(self.path) as db:
            db.execute('UPDATE users SET email_verified=0')
        store = Store(self.path)
        uid = store.user(data['email'])['id']
        ticket = self.ticket()
        claim = store.claim(ticket, 'retained device', ['claude'])
        device = store.confirm(uid, ticket, claim['code'])
        self.assertFalse(self.req('/api/devices')['email_verified'])
        op = '/api/auth/'
        self.req(op+'verification-code', data, 401, user='anonymous')
        self.req(op+'verification-code', data, 403, Origin='https://other.example.test')
        self.req(op+'verification-code', dict(password='incorrect password'), 403)
        # The browser cannot redirect proof to an arbitrary mailbox.
        self.req(op+'verification-code', dict(data,email='other@example.test'))
        destination, purpose, code = self.mail.read_text().splitlines()[-1].split()
        self.assertEqual((destination,purpose),(data['email'],'verify:'+uid))
        self.req(op+'verification-code', data, 429)
        self.req(op+'verify-email', dict(data,code=code), 400, user='other')
        self.req(op+'verify-email', dict(data,code=code,password='incorrect password'), 403)
        self.req(op+'verify-email', dict(data,code='WRONG'), 400)
        self.assertFalse(store.verified(data['email']))
        self.req(op+'verify-email', dict(data,code=code.lower()))
        self.req(op+'verify-email', dict(data,code=code), 409)
        self.assertTrue(self.req(op+'session')['email_verified'])
        self.assertEqual(store.user(data['email'])['id'],uid)
        self.assertEqual(self.req('/api/devices')['devices'][0]['id'],device)
        cookie = self.cookies['alice']
        self.req(op+'code', dict(email=data['email'],purpose='reset'), user='recovery')
        code = self.mail.read_text().splitlines()[-1].split()[-1]
        self.req(op+'reset', dict(data,code=code,password='replacement password'), user='recovery')
        self.req('/api/devices',  status=401, Cookie=cookie)
        self.assertEqual(self.req('/api/devices',user='recovery')['devices'][0]['id'],device)

    def test_avatar_password_only_shared(self):
        path = '/connect/api/preferences/avatar'
        self.req(path, status=401)
        for name in ('alice', 'second'):
            self.req('/connect/api/auth/register', dict(email=name+'@example.test', password='sample long password'), user=name)
        profile = self.req(path)
        self.assertEqual(profile['revision'], 0)
        payload = dict(expected_user=profile['user'], revision=0, choice='orbit')
        self.req(path, payload, status=409, user='second')
        self.req(path, payload, status=403, Origin='https://other.example.test')
        self.assertEqual(self.req(path, payload)['revision'], 1)
        self.assertEqual(self.req(path)['choice'], 'orbit')
        self.assertIsNone(self.req(path, user='second')['choice'])
        self.assertTrue(self.req(path, **{'X-Avatar-Revision': '1'})['unchanged'])
        self.req(path, dict(payload, choice='sun'), status=409)
        self.assertEqual(self.req(path, dict(payload, revision=1, choice='coder'))['choice'], 'coder')

    def test_password_only_shared(self):
        auth = '/connect/api/auth/'
        data = dict(email='Simple@example.test',password='sample long password')
        mail = self.mail.read_bytes() if self.mail.exists() else b''
        state = self.req(auth+'session')
        self.assertFalse(state['demo'])
        self.assertFalse(state['require_email_code'])
        self.req('/connect/reset-password',status=303)
        self.req(auth+'code',dict(email=data['email'],purpose='register'),403)
        self.req(auth+'code',dict(email=data['email'],purpose='reset'),403)
        self.req(auth+'register',dict(data,password='short'),400)
        self.req(auth+'register',dict(data,email='invalid'),400)
        self.req(auth+'register',data,403,Origin='https://other.example.test')
        self.req(auth+'register',data)
        self.assertEqual(self.req(auth+'session')['username'], data['email'].lower())
        self.assertFalse(self.req(auth+'session')['email_verified'])
        self.req(auth+'verification-code',data,403)
        self.req(auth+'verify-email',dict(data,code='FAKECODE00'),403)
        self.assertEqual(self.req('/connect/api/devices')['devices'],[])
        self.req('/connect/api/devices/invite',{})
        self.req(auth+'logout',{})
        self.req(auth+'reset',dict(data,code=''),403)
        self.req(auth+'register',dict(email=data['email'].lower(),password='a different password'),409)
        self.req(auth+'login',dict(data,password='a different password'),401)
        self.req(auth+'login',data)
        self.assertTrue(self.req('/connect/api/devices')['pending'])
        self.assertEqual(self.mail.read_bytes() if self.mail.exists() else b'', mail)

    def test_reset_and_logout(self):
        data = self.signup('amy')
        self.cookies['old'] = self.cookies['amy']
        self.req('/api/auth/login',data,user='amy')
        self.req('/api/auth/code',dict(email=data['email'],purpose='reset'),user='amy')
        self.req('/api/auth/code',dict(email=data['email'],purpose='reset'),status=429,user='amy')
        code = self.mail.read_text().splitlines()[-1].split()[-1]
        self.req('/api/auth/reset',dict(data,password='new test password',code=code),user='amy')
        self.req('/api/devices',status=401,user='old')
        self.req('/api/auth/login',data,status=401,user='amy')
        self.req('/api/auth/logout',{},user='amy')
        self.req('/api/devices',status=401,user='amy')
        self.req('/api/auth/login',dict(data,password='new test password'),user='amy')

    def test_pairing_guards(self):
        self.signup('alice')
        self.signup('bob')
        self.req('/api/devices/invite',{},403,Origin='https://unrelated.invalid')
        self.req('/api/devices',status=401,user=None,**{'X-WorkAnywhere-User':'alice'})
        ticket = self.ticket()
        body = dict(ticket=ticket, label='dev', agents=['codex'])
        claim = self.req('/link/claim',body,user=None)
        self.req('/link/claim',body,409,user=None)
        self.assertNotIn('key',self.req('/api/devices')['pending'])
        self.assertNotIn('code',self.req('/api/devices')['pending'])
        self.assertIsNone(self.req('/api/devices',user='bob')['pending'])
        approval = dict(ticket=ticket,code=claim['code'])
        self.req('/api/devices/confirm',approval,404,user='bob')
        self.req('/d/'+claim['device']+'/api/codex/projects',status=404)
        for _ in range(5):
            self.req('/api/devices/confirm',dict(ticket=ticket,code='bad'),400)
        self.req('/api/devices/confirm',approval,404)
        headers = {'Authorization':'Bearer '+claim['key']}
        self.req('/link/approval',status=401,user=None,**headers)
        old = self.ticket()
        with sqlite3.connect(self.path) as db:
            db.execute('UPDATE tickets SET expires=0')
        self.req('/link/claim',dict(body,ticket=old),409,user=None)
        ticket = self.ticket()
        self.req('/api/devices/cancel',dict(ticket=ticket))
        self.req('/link/claim',dict(body,ticket=ticket),409,user=None)

    def test_relay(self):
        self.relay_scenario(False)

    def test_e2ee(self):
        self.relay_scenario(True)

    def relay_scenario(self, encrypted):
        self.signup('first')
        self.signup('second')
        self.cookies['alice'] = self.cookies['first']
        home = self.root/('protected' if encrypted else 'customer')
        data = home/'.local/share/workanywhere-connect'
        program = home/'.local/bin/workanywhere-connect'
        project = home/'我的项目'
        project.mkdir(parents=True)
        tools = home/'bin'
        tools.mkdir()
        if not encrypted:
            (tools/'python3').symlink_to(sys.executable)
        fake = tools/'claude'
        fake.write_text("""#!/usr/bin/env python3
import json,sys
from pathlib import Path
if '--resume' not in sys.argv:
    sys.exit(1)
with (Path.home()/'received').open('a') as f:
    print(json.dumps([sys.argv,json.loads(sys.stdin.readline())]),file=f)
print(json.dumps(dict(type='result',result='done',is_error=False)),flush=True)
""")
        fake.chmod(0o700)
        env = dict(HOME=str(home),PATH=str(tools)+':/usr/bin:/bin',LANG='C.UTF-8',
                   SSL_CERT_FILE=str(self.bundle/'cert.pem'))
        if encrypted:
            env['PATH'] = str(Path(sys.executable).parent) + ':' + env['PATH']
        sid='9f60bc8c-a427-4dc8-9644-8ca3442ea150'
        history=home/'.claude/projects/demo'/(sid+'.jsonl')
        history.parent.mkdir(parents=True)
        history.write_text(json.dumps(dict(type='user',uuid='abc',sessionId=sid,entrypoint='cli',
            cwd=str(project),timestamp='2026-08-02T08:00:00Z',message=dict(role='user',content='Existing session')))+'\n')
        os.utime(history,(time.time()-60,time.time()-60))
        ticket = self.ticket()
        # Ensure a leading hyphen is passed as ticket data, not a CLI option.
        with sqlite3.connect(self.path) as db:
            db.execute('UPDATE tickets SET id=? WHERE id=?', ('-'+ticket[1:], ticket))
        ticket = '-'+ticket[1:]
        def cli(op):
            return subprocess.run([program,op],env=env,cwd=project,timeout=10,check=True,capture_output=True)
        def clean():
            if program.exists():
                cli('uninstall')
        self.addCleanup(clean)
        command = self.req('/api/devices')['pending']['command']
        self.assertEqual(command, f'curl -fsS {self.origin}/install.sh | bash -s -- --server {self.origin} --pair={ticket} --autostart')
        terminal=home/'output'
        with terminal.open('wb') as out:
            proc = subprocess.Popen(['bash','-c',command],env=env,cwd=project,stdout=out,stderr=out)
        def code():
            self.assertIsNone(proc.poll(),terminal.read_text()[-450:])
            return re.search('绑定码 +([0-9]{6})',terminal.read_text())
        try:
            number = wait_for(code)[1]
            confirm = dict(ticket=ticket,code=number)
            device = self.req('/api/devices/confirm',confirm)['device']
            self.req('/api/devices/confirm',confirm,404)
            self.assertEqual(proc.wait(timeout=35),0,terminal.read_text()[-400:])
        finally:
            if proc.poll() is None:
                proc.terminate()
        self.assertEqual((data/'device.json').stat().st_mode & 0o777,0o600)
        key = json.loads((data/'device.json').read_text())['key']
        self.assertNotIn(key,terminal.read_text())
        self.assertNotIn(key.encode(),self.path.read_bytes())
        def online():
            return self.req('/api/devices')['devices'][0]['online']
        def wait_online():
            # A cold server restart may take longer than the initial retry delay.
            try:
                wait_for(online, 35)
            except AssertionError:
                self.fail(str(cli('status').stdout.decode())+' '+(data/'service.log').read_text()[-400:])
        wait_online()
        if encrypted:
            from connect_e2ee_checks import check_transport
            return check_transport(self, device, env, program, cli, wait_online, project, sid, data)
        self.check_static_update('workspace.html', '/d/'+device)
        self.assertTrue(online())
        self.assertNotIn(b'__WA_DEVICE_ID__', self.req('/d/'+device))
        live_device = self.req('/api/devices')['devices'][0]
        self.assertEqual(live_device['platform'], 'Linux')
        self.assertRegex(live_device['version'], r'^\d{4}\.\d+\.\d+\.\d+$')
        root = '/d/'+device+'/api/codex/'
        self.req(root+'updates',status=404,user='second')
        self.assertTrue(self.req(root+'updates')['supported'])
        self.req(root+'updates',dict(automatic=False))
        self.assertFalse(self.req(root+'updates')['automatic'])
        self.req(root+'updates',dict(feed='https://other.test'),400)
        self.req(root+'projects',status=404,user='second')
        sidebar = '/d/'+device+'/api/sidebar'
        self.req(sidebar,status=404,user='second')
        user = self.req(sidebar)['user']
        self.assertEqual(self.req('/d/'+device+'/api/preferences')['user'],user)
        self.req(root+'projects/pin',dict(expected_user='other',project='demo',pinned=True),status=409)
        self.req(root+'projects/pin',dict(expected_user=user,project='demo',pinned=True))
        self.assertEqual(self.req(root+'projects')['pinned_projects'],['demo'])
        self.req('/api/devices/revoke',dict(device=device),404,user='second')
        self.req(root+'relays',status=404)
        self.req(root+'projects?machine=other',status=404)
        self.assertEqual(self.req(root+'projects')['projects'][0]['threads'][0]['id'],sid)
        folder = self.req(root+'projects')['projects'][0]
        self.assertTrue(folder['threads'][0]['can_delete'])
        draft = self.req(root+'projects/'+folder['id']+'/threads', dict(title='Disposable'), 201)
        disposable = root+'threads/'+draft['thread_id']
        self.req(disposable+'/delete', {}, status=404, user='second')
        self.req(disposable+'/delete', status=404)
        self.assertEqual(self.req(disposable+'/delete', {}), dict(deleted=True, thread_id=draft['thread_id']))
        self.req(disposable, status=404)
        # Exercise the packaged client, local server, relay and browser-facing headers.
        from urllib.parse import quote
        files = root+'threads/'+sid+'/'
        svg = project/'结果.svg'
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script><rect width="20" height="20"/></svg>')
        vector = files+'vector?path='+quote(svg.name)
        conn, response = self.open(vector)
        try:
            self.assertEqual(response.status,200)
            self.assertEqual(response.headers.get_content_type(),'image/svg+xml')
            self.assertEqual(response.getheader('Content-Security-Policy'),"sandbox; default-src 'none'; style-src 'unsafe-inline'")
            self.assertEqual(response.getheader('X-Frame-Options'),'DENY')
            self.assertNotIn(b'<script',response.read())
        finally:
            conn.close()
        self.assertEqual(self.req(files+'download?path='+quote(svg.name)),svg.read_bytes())
        self.req(vector,status=404,user='second')
        self.req(vector,data={},status=404)
        doc = project/'结果 空格.pdf'
        doc.write_bytes(b'%PDF-1.4\n% original bytes\n%%EOF\n')
        for op, disposition, content in [('download','attachment','application/octet-stream'),
                                         ('pdf','inline','application/pdf'),
                                         ('pdf','attachment','application/pdf')]:
            query = '?path='+quote(doc.name)+'&download='+str(int(disposition == 'attachment'))
            conn, response = self.open(files+op+query)
            try:
                self.assertEqual(response.status,200)
                self.assertEqual(response.headers.get_content_disposition(),disposition)
                self.assertEqual(response.headers.get_content_type(),content)
                self.assertEqual(response.read(),doc.read_bytes())
            finally:
                conn.close()
        self.req(files+'download?path='+quote(doc.name),status=404,user='second')
        self.req(files+'download?path='+quote(doc.name),data={},status=404)
        self.req(files+'download?path='+quote(str(home/'bin/claude')),status=403)
        self.req(files+'download?path=missing.txt',status=404)
        self.req('/api/devices/rename',dict(device=device,label='test machine'))
        self.assertEqual(self.req('/api/devices')['devices'][0]['label'],'test machine')
        self.assertEqual(self.req(root+'projects')['machines'][0]['label'],'test machine')
        stream,response=self.open(root+'events?thread='+sid)
        self.assertEqual(response.status,200)
        self.assertEqual(response.readline(),b'event: ready\n')
        response.close()
        stream.close()
        self.req(root+'threads/'+sid+'/turns',dict(text='continue',confirmed=True,permission='ask'),202)
        received=home/'received'
        wait_for(lambda:received.exists() and received.stat().st_size)
        args,_ = json.loads(received.read_text())
        self.assertEqual(args[args.index('--resume')+1],sid)
        self.shutdown()
        self.launch()
        wait_online()
        self.assertEqual(len(received.read_text().splitlines()),1)
        self.assertEqual(self.req(root+'projects')['online'],True)
        # Publish a real package through the TLS portal, then update this
        # already paired client without rebinding or replaying its prior task.
        binding=(data/'device.json').read_bytes()
        with zipfile.ZipFile(program) as archive:
            members={name:archive.read(name) for name in archive.namelist()}
        release=json.loads(members['release.json'])
        old=release['version'];new=old.rsplit('.',1)[0]+'.'+str(int(old.rsplit('.',1)[1])+1)
        members['release_info.py']=members['release_info.py'].replace(old.encode(),new.encode()).replace(
            str(release['sequence']).encode(),str(release['sequence']+1).encode())
        release.update(version=new,sequence=release['sequence']+1)
        release['files']={name:hashlib.sha256(content).hexdigest() for name,content in members.items() if name!='release.json'}
        members['release.json']=json.dumps(release).encode()
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w') as archive:
            for name,content in members.items():archive.writestr(name,content,compress_type=zipfile.ZIP_DEFLATED)
        payload=stream.getvalue();checksum=hashlib.sha256(payload).hexdigest()
        manifest={k:v for k,v in release.items() if k!='files'}
        manifest.update(artifact='v'+new+'-'+checksum[:12]+'.pyz',sha256=checksum,size=len(payload),
                        platforms=['linux'],rollout=100,notes='测试已绑定设备更新')
        published=self.bundle/'static/releases/connect';published.mkdir(parents=True)
        (published/manifest['artifact']).write_bytes(payload)
        (published/'stable.json').write_text(json.dumps(manifest))
        self.req(root+'updates',dict(action='check'))
        def update_state(expected):
            status=json.loads((data/'updates/status.json').read_bytes())
            self.assertNotIn(status.get('state'),('error','rolled_back'),status)
            return status.get('state')==expected
        wait_for(lambda:update_state('available'),25)
        self.assertEqual(self.req(root+'updates')['current_version'],old)
        self.req(root+'updates',dict(action='install'))
        wait_for(lambda:update_state('up_to_date'),35)
        wait_online()
        wait_for(lambda:self.req('/api/devices')['devices'][0]['version']==new)
        self.assertEqual((data/'device.json').read_bytes(),binding)
        self.assertEqual(self.req(root+'updates')['current_version'],new)
        self.assertEqual(self.req(root+'projects')['pinned_projects'],['demo'])
        self.assertEqual(self.req(root+'projects')['projects'][0]['threads'][0]['id'],sid)
        self.assertEqual(len(received.read_text().splitlines()),1)
        cli('stop')
        wait_for(lambda:not online())
        self.req(root+'projects',status=503)
        cli('start')
        wait_online()
        self.req('/api/devices/revoke',dict(device=device))
        self.req(root+'projects',status=404)
        self.req('/link/approval',status=401,user=None,Authorization='Bearer '+key)
        self.assertEqual(self.req('/api/devices')['devices'],[])

    def check_static_update(self, name, route):
        path = self.bundle/'static'/name
        original = path.read_bytes()
        before = self.req(route)
        marker = b'\n# updated fixture'
        pending = path.with_suffix('.next')
        try:
            pending.write_bytes(original + marker)
            pending.replace(path)
            self.assertEqual(self.req(route), before + marker)
        finally:
            pending.write_bytes(original)
            pending.replace(path)
        self.assertEqual(self.req(route), before)
        self.assertIsNone(self.server.poll())

    def test_paths_and_cookies_shared(self):
        self.check_static_update('index.html', '/connect/login')
        self.check_static_update('install.sh', '/connect/install.sh')
        self.check_static_update('install.ps1', '/connect/install.ps1')
        self.req('/api/auth/session',status=404)
        self.req('/api/devices',status=404)
        self.req('/register',status=404)
        conn,resp=self.open('/connect/')
        try:
            self.assertEqual(resp.status,303)
            self.assertEqual(resp.getheader('Location'),'/connect/login')
        finally:
            conn.close()
        self.assertIn(b'href="/connect/register"', self.req('/connect/login'))
        self.assertEqual(self.req('/connect/manifest.webmanifest')['scope'],'/connect/')
        api='/connect/api/'
        self.req(api+'devices',status=401,Cookie='__Host-workanywhere-session=legacy')
        data=dict(email='personal@example.test',password='correct horse battery')
        self.req(api+'auth/code',dict(email=data['email'],purpose='register'))
        code=self.mail.read_text().splitlines()[-1].split()[-1]
        conn,resp=self.open(api+'auth/register',dict(data,code=code))
        try:
            self.assertEqual(resp.status,200)
            cookie=resp.getheader('Set-Cookie')
            self.assertTrue(cookie.startswith('__Secure-wa_connect='))
            for field in ('Secure', 'HttpOnly', 'Path=/connect/'):
                self.assertIn(field,cookie)
            self.cookies['alice']=cookie.split(';')[0]
        finally:
            conn.close()
        self.req(api+'devices/invite',{})
        pending = self.req(api+'devices')['pending']
        self.assertIn('--server '+self.origin+'/connect --pair=',pending['command'])
        self.assertIn(self.origin+'/connect/install.ps1',pending['windows_command'])
        self.assertIn(f"-Pair '{pending['ticket']}'",pending['windows_command'])
        self.assertEqual(self.req('/connect/install.ps1'),(self.bundle/'static/install.ps1').read_bytes())
        self.req('/install.ps1',status=404)
        conn,resp=self.open(api+'auth/logout',{})
        try:
            self.assertEqual(resp.status,200)
            self.assertIn('Path=/connect/',resp.getheader('Set-Cookie'))
            self.assertIsNone(resp.getheader('Clear-Site-Data'))
        finally:
            conn.close()
        self.req(api+'devices',status=401)

    def check_ui(self, mode='legacy'):
        subprocess.run(['node',Path(__file__).with_name('test_connect_ui.cjs'),self.origin+self.prefix,
                        self.state,sys.executable,'password' if self.password_only else 'mail',mode],timeout=90,check=True)

    @unittest.skipUnless(UI,'pass --ui with Playwright and Chromium')
    def test_ui_e2ee_shared(self):
        self.check_ui('encrypted')

    @unittest.skipUnless(UI,'pass --ui with Playwright and Chromium')
    def test_ui(self):
        self.check_ui()

    @unittest.skipUnless(UI,'pass --ui with Playwright and Chromium')
    def test_ui_shared(self):
        self.check_ui()

    @unittest.skipUnless(UI,'pass --ui with Playwright and Chromium')
    def test_ui_password_only_shared(self):
        self.check_ui()

    @unittest.skipUnless(UI,'pass --ui with Playwright and Chromium')
    def test_ui_email_recovery_shared(self):
        store = Store(self.path)
        store.password('existing@example.test', Auth(store,self.origin).hasher.hash('original test password'), verified=False)
        subprocess.run(['node',Path(__file__).with_name('test_connect_recovery.cjs'),
                        self.origin+self.prefix,self.mail],timeout=60,check=True)


if __name__ == '__main__':
    unittest.main()
