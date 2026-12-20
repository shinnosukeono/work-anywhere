"""Black-box checks for the release, without a checkout, real Agent credentials or a remote host."""
import http.client
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_installer import ROOT, build

sys.path.insert(0, str(ROOT / 'services/personal'))
from personal_access import Access, SESSION_SECONDS


class PersonalLogin(unittest.TestCase):
    def test_expiration_and_one_use(self):
        access = Access(dict(origin='', port=19686))
        with patch('personal_access.time.monotonic', return_value=0) as clock:
            code = urlsplit(access.issue()).fragment
            self.assertIsNone(access.redeem(''))
            clock.return_value = 600
            self.assertIsNone(access.redeem(code))
            code = urlsplit(access.issue()).fragment
            clock.return_value += 599
            session = access.redeem(code)
            self.assertEqual(access.sessions[session], clock.return_value + SESSION_SECONDS)
            self.assertIsNone(access.redeem(code))
            clock.return_value += SESSION_SECONDS
            access.redeem(urlsplit(access.issue()).fragment)
            self.assertNotIn(session, access.sessions)


@unittest.skipUnless(sys.platform.startswith('linux') and os.getuid() != 0, 'requires an ordinary Linux user')
class PersonalInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.release = build()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.project = self.home / '我的项目 demo'
        self.project.mkdir()
        self.bin = self.home / 'bin'
        self.bin.mkdir()
        (self.bin / 'python3').symlink_to(sys.executable)
        self.env = dict(HOME=tmp.name, PATH=f'{self.bin}:/usr/bin:/bin', LANG='C.UTF-8')
        self.program = self.home / '.local/bin/workanywhere'
        self.data = self.home / '.local/share/workanywhere-personal'
        self.package = self.home / 'standalone.sh'
        self.package.write_bytes(self.release)
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            self.port = s.getsockname()[1]
        self.origin = 'http://127.0.0.1:' + str(self.port)
        self.addCleanup(self.stop)

    def stop(self):
        if (self.data / 'control.sock').exists():
            (self.home / 'finish').touch()
            for _ in range(30):
                if self.run_cli('stop', ok=None).returncode == 0:
                    return
                time.sleep(.2)
            self.fail('service did not stop')

    def run_cli(self, *args, ok=True, command=None, stdin=None):
        result = subprocess.run([*(command or [self.program]), *args], cwd=self.project, env=self.env,
                                input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=40)
        if ok is not None:
            self.assertEqual(result.returncode == 0, ok, result.stderr.decode())
        return result

    def agent(self, name):
        binary = self.bin / name
        binary.write_text("""#!/usr/bin/env python3
import json, sys, time
from pathlib import Path
if '--resume' not in sys.argv:
    sys.exit(1)
out = Path.home() / 'resumed.json'
out.write_text(json.dumps([sys.argv, json.loads(sys.stdin.readline())]))
for _ in range(100):
    if (Path.home() / 'finish').exists():
        break
    time.sleep(.1)
print(json.dumps({'type':'result','result':'done','is_error':False}),flush=True)
""")
        binary.chmod(0o700)

    def call(self, path, body=None, status=200, **headers):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=8)
        try:
            if body is not None:
                headers.setdefault('Origin', self.origin)
                headers['Content-Type'] = 'application/json'
            conn.request('GET' if body is None else 'POST', path, None if body is None else json.dumps(body), headers)
            response = conn.getresponse()
            data = response.read()
            self.assertEqual(response.status, status, data[:160])
            self.cookie = response.getheader('Set-Cookie', '')
            return json.loads(data) if 'application/json' in response.getheader('Content-Type') else data
        finally:
            conn.close()

    def link(self, result):
        return urlsplit(re.search(r'https?://[^\s]+/login#[^\s]+', result.stdout.decode())[0])

    def test_missing_cli_conflict_and_invalid_settings(self):
        self.assertIn('CLI', self.run_cli(command=['bash', self.package], ok=False).stderr.decode())
        self.assertFalse(self.program.exists())
        self.agent('codex')
        for args in [('--origin', 'http://nonlocal.test'), ('--project', 'missing'), ('--port', '0')]:
            self.run_cli(*args, command=['bash', self.package], ok=False)
        self.program.parent.mkdir(parents=True)
        self.program.write_text('not ours')
        self.run_cli(command=['bash', self.package], ok=False)
        self.assertEqual(self.program.read_text(), 'not ours')

    def test_source_install_port_conflict_and_https(self):
        self.agent('codex')
        with socket.socket() as s:
            s.bind(('127.0.0.1', self.port))
            s.listen()
            err = self.run_cli('--port', str(self.port), command=['bash', ROOT / 'install.sh'], ok=False)
            self.assertIn('端口', err.stderr.decode())
        link = self.link(self.run_cli('start', '--origin', 'https://wa.example.test'))
        self.assertEqual(link.netloc, 'wa.example.test')
        self.call('/login', link.fragment, status=403)
        self.call('/login', link.fragment, Host=link.netloc, Origin='https://' + link.netloc)
        self.assertIn('Secure', self.cookie)
        data = self.call('/api/codex/projects', Cookie=self.cookie.split(';')[0], Host=link.netloc)
        self.assertEqual([p['id'] for p in data['providers']], ['codex'])
        self.assertEqual([p['root'] for p in data['projects']], [str(self.project)])
        self.assertNotIn(b'/login#', self.run_cli('doctor').stdout)

    def test_config_only_then_three_tools(self):
        for name in ('agy', 'codex', 'claude'):
            self.agent(name)
        self.run_cli('--no-start', '--port', str(self.port), command=['bash', self.package])
        self.assertFalse((self.data / 'control.sock').exists())
        link = self.link(self.run_cli('start'))
        self.call('/login', link.fragment)
        data = self.call('/api/codex/projects', Cookie=self.cookie.split(';')[0])
        self.assertEqual({p['id'] for p in data['providers']}, {'claude', 'codex', 'gemini'})

    def test_installed_login_uses_local_cli_and_refreshes_account(self):
        self.agent('agy')
        (self.bin/'agy').write_text("""#!/usr/bin/env python3
import sys,json
from pathlib import Path
record = Path.home()/'.gemini/antigravity-cli/antigravity-oauth-token'
if sys.argv[-1]=='--status':
    print('Signed in as test@example.test (Google OAuth).' if record.exists() else 'Not signed in')
    sys.exit(0 if record.exists() else 1)
if sys.argv[-1]!='--no-browser':
    sys.exit(1)
print('https://accounts.google.com/o/oauth2/auth?client_id=example.apps.googleusercontent.com&'
      'redirect_uri=https%3A%2F%2Fantigravity.google%2Foauth-callback&state=fixture&'
      'code_challenge=challenge&code_challenge_method=S256&response_type=code',flush=True)
assert input()=='4/one-use-fixture'
record.parent.mkdir(parents=True,exist_ok=True)
record.write_text(json.dumps(dict(auth_method='consumer',id_token_email='test@example.test')))
""")
        link = self.link(self.run_cli('--port', str(self.port), command=['bash', self.package]))
        self.call('/login', link.fragment)
        cookie = self.cookie.split(';')[0]
        endpoint = '/api/codex/account-login?machine=local'
        payload = {'provider':'gemini', 'action':'start'}
        self.call(endpoint, payload, 401)
        self.call(endpoint, payload, 403, Cookie=cookie, Origin='https://other.test')
        self.call(endpoint, status=404, Cookie=cookie)
        usage = self.call('/api/codex/usage', Cookie=cookie)
        self.assertEqual(usage['loginProviders'], ['gemini'])
        login = self.call(endpoint, payload, Cookie=cookie)
        ref = dict(provider='gemini',id=login['id'])
        for goal in ('waiting','success'):
            for _ in range(60):
                login = self.call(endpoint, dict(ref,action='status'), Cookie=cookie)
                if login['state']==goal:
                    break
                time.sleep(.05)
            self.assertEqual(login['state'], goal)
            if goal=='waiting':
                self.call(endpoint, dict(ref,action='submit',code='4/one-use-fixture'), Cookie=cookie)
        for _ in range(60):
            info = self.call('/api/codex/usage', Cookie=cookie)['accounts']['providers']['gemini']
            if info['state']!='loading':
                break
            time.sleep(.05)
        self.assertEqual(info.get('identity'),'test@example.test')
        self.assertNotIn('one-use-fixture', json.dumps(info))

    def test_piped_install_resume_stop_restart_uninstall(self):
        self.agent('claude')
        sid = '9f60bc8c-a427-4dc8-9644-8ca3442ea150'
        source = self.home / '.claude/projects/sample' / (sid + '.jsonl')
        source.parent.mkdir(parents=True)
        row = dict(type='user', uuid='example-message', entrypoint='cli', sessionId=sid, cwd=str(self.project),
                   timestamp='2026-12-10T08:25:00Z', message=dict(role='user', content='请继续分析模型训练日志'))
        original = json.dumps(row) + '\n'
        source.write_text(original)
        os.utime(source, (time.time()-60, time.time()-60))
        first = self.link(self.run_cli(command=['bash', '-s', '--', '--port', str(self.port)], stdin=self.release))
        self.assertEqual(self.program.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.data.stat().st_mode & 0o777, 0o700)
        self.assertFalse((self.project / '.env').exists())
        self.assertIn(b'workanywhere login', self.call('/'))
        projects = '/api/codex/projects'
        self.call(projects, status=401, **{'X-WorkAnywhere-User':'personal', 'X-Voiceide-Bridge-Token':'x'})
        second = self.link(self.run_cli(command=['bash', self.package]))
        self.call('/login', first.fragment, status=401)
        self.call('/login', second.fragment, Origin='https://foreign.test', status=403)
        self.call('/login', second.fragment)
        self.assertIn('HttpOnly', self.cookie)
        cookie = self.cookie.split(';')[0]
        self.call('/login', second.fragment, status=401)
        self.call('/api/codex/relays', Cookie=cookie, status=404)
        self.call(projects, Cookie=cookie, Host='foreign.test', status=403)
        self.call(projects + '?machine=other', Cookie=cookie, status=404)
        self.assertIn(b'Work Anywhere', self.call('/', Cookie=cookie))
        avatar_path = '/api/preferences/avatar'
        self.call(avatar_path, status=401)
        profile = self.call(avatar_path, Cookie=cookie)
        self.call(avatar_path, dict(expected_user=profile['user'], revision=0, choice='mint'), Cookie=cookie)
        self.assertEqual(self.call(avatar_path, Cookie=cookie)['choice'], 'mint')
        data = self.call(projects, Cookie=cookie)
        self.assertEqual([p['id'] for p in data['providers']], ['claude'])
        self.assertEqual(data['projects'][0]['threads'][0]['id'], sid)
        folder = data['projects'][0]
        self.assertTrue(folder['threads'][0]['can_delete'])
        draft = self.call('/api/codex/projects/'+folder['id']+'/threads', {'title':'Disposable'}, 201, Cookie=cookie)
        disposable = '/api/codex/threads/' + draft['thread_id']
        self.call(disposable+'/delete', {}, status=401)
        self.call(disposable+'/delete', status=404, Cookie=cookie)
        self.assertTrue(self.call(disposable+'/delete', {}, Cookie=cookie)['deleted'])
        self.call(disposable, status=404, Cookie=cookie)
        thread = '/api/codex/threads/' + sid
        svg = self.project/'diagram.svg'
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script><circle r="5"/></svg>')
        vector = thread+'/vector?path=diagram.svg'
        self.call(vector, status=401)
        conn = http.client.HTTPConnection('127.0.0.1',self.port,timeout=8)
        try:
            conn.request('GET',vector,headers={'Cookie':cookie})
            response = conn.getresponse()
            self.assertEqual(response.status,200)
            self.assertEqual(response.getheader('Content-Security-Policy'),"sandbox; default-src 'none'; style-src 'unsafe-inline'")
            self.assertNotIn(b'<script',response.read())
        finally:
            conn.close()
        self.assertEqual(self.call(thread+'/download?path=diagram.svg',Cookie=cookie),svg.read_bytes())
        self.call(vector, {}, status=404, Cookie=cookie)
        history = self.call(thread + '?machine=local', Cookie=cookie)
        self.assertEqual(history['messages'][0]['text'], row['message']['content'])
        self.call(thread + '/turns', dict(text='continue', confirmed=True, permission='ask'),
                  Cookie=cookie, status=202)
        marker = self.home / 'resumed.json'
        for _ in range(70):
            if marker.exists() and marker.stat().st_size:
                break
            time.sleep(.1)
        args, _ = json.loads(marker.read_text())
        self.assertEqual(args[args.index('--resume')+1], sid)
        self.assertIn('manual', args)
        self.assertIn('任务', self.run_cli('stop', ok=False).stderr.decode())
        (self.home / 'finish').touch()
        self.call('/api/auth/logout', {}, Cookie=cookie)
        self.call(projects, Cookie=cookie, status=401)
        self.stop()
        self.run_cli('start')
        self.call(projects, Cookie=cookie, status=401)
        self.run_cli('uninstall')
        self.assertFalse(self.program.exists())
        self.assertTrue((self.data / 'state.json').exists())
        self.assertEqual(source.read_text(), original)


if __name__ == '__main__':
    unittest.main()
