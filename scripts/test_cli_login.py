import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/bridge'))
from account_details import AccountDetails
from cli_login import DEVICE_URL, LoginManager, google_link

GOOGLE = ('https://accounts.google.com/o/oauth2/auth?response_type=code&state=nonce&'
          'client_id=example.apps.googleusercontent.com&code_challenge_method=S256&code_challenge=challenge&'
          'redirect_uri=https%3A%2F%2Fantigravity.google%2Foauth-callback')


class LoginTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.done = []
        self.manager = LoginManager({key: lambda key=key: self.folder/key for key in ('codex', 'gemini')},
                                    self.done.append, timeout=5)
        self.addCleanup(self.stop)

    def stop(self):
        for a in self.manager.attempts.values():
            a.stop.set()
            a.worker.join(3)
            self.assertFalse(a.worker.is_alive())

    def cli(self, name, text):
        file = self.folder/name
        file.write_text('#!' + sys.executable + '\nimport sys,json,time\n' + text)
        file.chmod(0o700)

    def start(self, name):
        status, body = self.manager.request({'provider': name, 'action': 'start'}, 'me')
        self.assertEqual(status, 200)
        self.assertEqual(body['state'], 'starting')
        return {'provider': name, 'id': body['id']}

    def wait(self, ref, state):
        for _ in range(300):
            code, view = self.manager.request(dict(ref, action='status'), 'me')
            self.assertEqual(code, 200)
            if view['state'] == state:
                return view
            time.sleep(.01)
        self.fail(view.get('state'))

    def test_codex_requires_matching_completion_and_readback(self):
        self.cli('codex', '''
def recv():
    return json.loads(input())
def send(**values):
    print(json.dumps(values),flush=True)
assert recv()['method']=='initialize'
send(id=1, result={})
assert recv()['method']=='initialized'
assert recv()['params']=={'type':'chatgptDeviceCode'}
send(id=2, result=dict(type="chatgptDeviceCode",loginId="private",verificationUrl="https://auth.openai.com/codex/device",userCode="ABC1-DE234",accessToken="secret"))
send(method="account/login/completed",params=dict(loginId="other",success=True))
time.sleep(.2)
send(method="account/login/completed",params=dict(loginId="private",success=True))
assert recv()['method']=='account/read'
send(id=3,result=dict(account=dict(type="chatgpt",email="private",token="secret")))
''')
        ref = self.start('codex')
        self.assertEqual(self.wait(ref, 'waiting'), dict(ref, state='waiting', url=DEVICE_URL, userCode='ABC1-DE234'))
        self.assertEqual(self.manager.request(dict(ref, action='status'), 'other')[0], 404)
        self.assertEqual(self.manager.request(dict(ref, action='cancel', id='wrong'), 'me')[0], 404)
        self.assertEqual(self.manager.request(dict(ref, action='submit', code='ABCDEFGH'), 'me')[0], 400)
        self.assertEqual(self.wait(ref, 'success'), dict(ref, state='success'))
        self.assertEqual(self.done, ['codex'])

    def test_unsupported_and_failures_never_echo_credentials(self):
        self.assertEqual(self.manager.request({'provider': 'claude', 'action': 'start'})[0], 404)
        self.assertEqual(self.manager.request({'provider': 'gemini', 'action': 'start', 'command': 'bad'})[0], 400)
        self.cli('codex', '''input()
print(json.dumps({'error': {'message': 'SECRET'}}),flush=True)''')
        ref = self.start('codex')
        self.assertEqual(self.wait(ref, 'failed'), dict(ref, state='failed'))
        self.assertFalse(self.done)

    def test_google_stdin_only_code_and_status_check(self):
        self.cli('gemini', f"""
if sys.argv[-1]=='--status':
    sys.exit(0)
assert sys.argv[-2:]==['login','--no-browser']
print('  {GOOGLE}',flush=True)
assert input()=='4/secret_test-code'
print('SECRET',flush=True)
""")
        ref = self.start('gemini')
        self.assertEqual(self.wait(ref, 'waiting'), dict(ref, state='waiting', url=GOOGLE))
        self.assertEqual(self.manager.request(dict(provider='gemini',action='start'), 'you')[0], 409)
        for value in ('12345678\nsecond', 'https://example.org/callback?code=secret', 'x'*1025, None):
            self.assertEqual(self.manager.request(dict(ref, action='submit', code=value), 'me')[0], 400)
        submit = dict(ref, action='submit', code='4/secret_test-code')
        self.assertEqual(self.manager.request(submit, 'other')[0], 404)
        self.assertEqual(self.manager.request(submit, 'me'), (200, dict(ref, state='verifying')))
        self.assertEqual(self.manager.request(submit, 'me')[0], 409)
        self.assertEqual(self.wait(ref, 'success'), dict(ref, state='success'))
        self.assertEqual(self.done, ['gemini'])

    def test_google_requires_verified_status_even_after_successful_exit(self):
        self.cli('gemini', f"""
if sys.argv[-1]=='--status':
    sys.exit(1)
print('{GOOGLE}',flush=True)
input()
""")
        ref = self.start('gemini')
        self.wait(ref, 'waiting')
        self.manager.request(dict(ref, action='submit', code='4/rejected'), 'me')
        self.wait(ref, 'failed')
        self.assertFalse(self.done)

    def test_google_endpoints_and_redirect_are_fixed(self):
        for url in (GOOGLE.replace('accounts.google.com', 'accounts.google.com@evil.test'),
                    GOOGLE.replace('antigravity.google', 'other.test'), GOOGLE+'&redirect_uri=https://example.org',
                    GOOGLE.replace('https:', 'http:'), GOOGLE.replace('S256', 'plain')):
            self.assertFalse(google_link(url))
        self.cli('gemini', 'print("https://evil.test/login")')
        self.wait(self.start('gemini'), 'failed')

    def test_timeout_cancel_and_stale_requests_do_not_leak(self):
        self.cli('gemini', f'print("{GOOGLE}",flush=True)\ntime.sleep(10)')
        old = self.start('gemini')
        self.wait(old, 'waiting')
        self.manager.request(dict(old, action='cancel'), 'me')
        self.assertEqual(self.wait(old, 'cancelled'), dict(old, state='cancelled'))
        self.manager.timeout = .3
        new = self.start('gemini')
        self.assertNotEqual(old, new)
        self.assertEqual(self.manager.request(dict(old, action='cancel'), 'me')[0], 404)
        self.assertEqual(self.wait(new, 'expired'), dict(new, state='expired'))
        self.assertFalse(self.done)

    def test_read_started_before_login_cannot_restore_old_identity(self):
        ready, release = threading.Event(), threading.Event()
        def read():
            ready.set()
            release.wait(2)
            return {'state':'signed_out'}
        cache = AccountDetails({'codex':read})
        cache.snapshot()
        self.assertTrue(ready.wait(1))
        cache.invalidate('codex')
        cache.readers['codex'] = lambda:{'state':'ready', 'plan':'Plus'}
        release.set()
        for _ in range(100):
            view = cache.snapshot()['providers']['codex']
            self.assertNotEqual(view['state'], 'signed_out')
            if view['state'] == 'ready':
                return
            time.sleep(.01)
        self.fail('stale cache')
