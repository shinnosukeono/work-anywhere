import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/bridge'))
import account_details as a


class AccountTests(unittest.TestCase):
    def test_codex_subscription_api_and_signed_out_are_distinct(self):
        data = {'account': {'type': 'chatgpt', 'email': 'user@example.com', 'planType': 'pro', 'accessToken': 'secret'}}
        info = a.codex_details(data)
        self.assertEqual((info['identity'], info['plan']), ('user@example.com', 'ChatGPT Pro'))
        self.assertNotIn('secret', json.dumps(info))
        self.assertEqual(a.codex_details({'account': {'type': 'apiKey', 'email': 'old@example.com'}})['plan'], 'API 按量计费')
        self.assertNotIn('identity', a.codex_details({'account': {'type': 'apiKey', 'email': 'old@example.com'}}))
        self.assertEqual(a.codex_details({'account': None, 'requiresOpenaiAuth': True})['state'], 'signed_out')
        self.assertEqual(a.codex_details({'account': None, 'requiresOpenaiAuth': False})['state'], 'unknown')
        self.assertEqual(a.codex_details({'account': {'type': 'chatgpt', 'planType': 'sci'}})['plan'], 'sci')
        self.assertIsNone(a.codex_details({'account': {'type': 'chatgpt', 'planType': 'unknown'}})['plan'])

    def test_claude_max_and_api_never_infer_tier_from_limits(self):
        data = {'loggedIn': True, 'authMethod': 'claude.ai', 'subscriptionType': 'max', 'email': 'claude@example.com'}
        self.assertEqual(a.claude_details(data)['plan'], 'Claude Max')
        self.assertEqual(a.claude_details({**data, 'planTier': '20x'})['plan'], 'Claude Max 20x')
        signed_out = a.claude_details({**data, 'loggedIn': False})
        self.assertEqual(signed_out, {'state': 'signed_out'})
        self.assertNotIn('identity', a.claude_details({**data, 'authMethod': 'api_key'}))
        self.assertEqual(a.claude_details({**data, 'authMethod': 'third_party'})['billing'], 'external')
        self.assertIsNone(a.claude_details({**data, 'subscriptionType': None})['plan'])

    def test_claude_status_exit_one_is_a_signout_not_a_failure(self):
        done = subprocess.CompletedProcess([], 1, json.dumps({'loggedIn': False}), 'credential-secret')
        with patch.object(a.subprocess, 'run', return_value=done) as run:
            self.assertEqual(a.read_claude('claude', '/tmp'), {'state': 'signed_out'})
            self.assertEqual(run.call_args.args[0], ['claude', 'auth', 'status', '--json'])
        done.returncode = 2
        with patch.object(a.subprocess, 'run', return_value=done), self.assertRaises(ValueError):
            a.read_claude('claude', '/tmp')

    def test_gemini_only_reads_email_and_does_not_call_consumer_a_paid_plan(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'GEMINI_API_KEY': '', 'GOOGLE_API_KEY': ''}):
            p = Path(folder) / '.gemini/antigravity-cli/antigravity-oauth-token'
            p.parent.mkdir(parents=True)
            p.write_text(json.dumps({'auth_method': 'consumer', 'id_token_email': 'google@example.com',
                                    'token': {'access_token': 'secret-access', 'refresh_token': 'secret-refresh'}}))
            result = a.read_gemini(folder)
            self.assertEqual(result['identity'], 'google@example.com')
            self.assertNotIn('plan', result)
            self.assertNotIn('secret', json.dumps(result))
            self.assertEqual(a.read_gemini(folder, signed_out=True), {'state': 'signed_out'})
            with patch.dict(os.environ, {'GEMINI_API_KEY': 'secret-api'}):
                self.assertNotIn('identity', a.read_gemini(folder))
            p.unlink()
            self.assertEqual(a.read_gemini(folder)['state'], 'unknown')

    def test_account_reads_are_async_deduplicated_and_failure_clears_old_identity(self):
        started, release = threading.Event(), threading.Event()
        calls = []
        def read():
            calls.append(True);started.set();release.wait(2)
            return {'state': 'ready', 'identity': 'first@example.com', 'plan': 'ChatGPT Pro', 'accessToken': 'secret'}
        cache = a.AccountDetails({'codex': read}, ttl=60)
        before = time.monotonic()
        self.assertEqual(cache.snapshot()['providers']['codex']['state'], 'loading')
        self.assertLess(time.monotonic() - before, .2)
        self.assertTrue(started.wait(1))
        for _ in range(10): cache.snapshot()
        self.assertEqual(len(calls), 1)
        release.set()
        self.wait_read(cache)
        result = cache.snapshot()['providers']['codex']
        self.assertEqual(result['identity'], 'first@example.com')
        self.assertNotIn('secret', json.dumps(result))
        result['identity'] = 'mutated'
        self.assertEqual(cache.snapshot()['providers']['codex']['identity'], 'first@example.com')
        def fail(): raise RuntimeError('secret-from-cli')
        cache.readers['codex'] = fail
        cache.next_read['codex'] = 0
        cache.snapshot();self.wait_read(cache)
        result = cache.snapshot()['providers']['codex']
        self.assertEqual(result['state'], 'unknown')
        self.assertNotIn('identity', result)
        self.assertNotIn('secret', json.dumps(result))

    def test_gemini_unified_metadata_does_not_claim_background_auth_succeeded(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'GEMINI_API_KEY': '', 'GOOGLE_API_KEY': ''}):
            store = Path(folder) / '.gemini/antigravity-cli'
            store.mkdir(parents=True)
            (store / 'antigravity-oauth-token-unified').write_text(json.dumps({
                'auth_method': 'consumer', 'unified': True, 'id_token_email': 'new@example.com',
                'token': {'access_token': 'secret-access', 'refresh_token': 'secret-refresh'}}))
            result = a.read_gemini(folder)
            self.assertEqual(result['identity'], 'new@example.com')
            self.assertNotIn('secret', json.dumps(result))
            blocked = a.read_gemini(folder, signed_out=True)
            self.assertEqual(blocked['state'], 'unknown')
            self.assertIn('后台 CLI 未通过登录检查', blocked['note'])
            self.assertNotIn('identity', blocked)
            legacy = store / 'antigravity-oauth-token'
            legacy.write_text(json.dumps({'auth_method': 'consumer', 'id_token_email': 'old@example.com'}))
            self.assertEqual(a.read_gemini(folder)['identity'], 'old@example.com')
            legacy.write_text('invalid')
            with self.assertRaises(ValueError):
                a.read_gemini(folder)

    def test_gemini_native_account_wins_over_old_record_and_cached_signout(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'GEMINI_API_KEY': '', 'GOOGLE_API_KEY': ''}):
            store = Path(folder) / '.gemini/antigravity-cli'
            store.mkdir(parents=True)
            for name, email in [('antigravity-oauth-token', 'old@example.com'),
                                ('antigravity-oauth-token-unified', 'new@example.com')]:
                (store / name).write_text(json.dumps({'auth_method': 'consumer', 'id_token_email': email}))
            before = {p.name: p.read_bytes() for p in store.iterdir()}
            done = subprocess.CompletedProcess([], 0, 'Signed in as new@example.com (Google OAuth).\n', '')
            with patch.object(a.subprocess, 'run', return_value=done) as run:
                result = a.read_gemini(folder, signed_out=True, binary='/configured/agy')
            self.assertEqual(result['identity'], 'new@example.com')
            self.assertEqual(result['state'], 'ready')
            self.assertNotIn('plan', result)
            self.assertEqual(run.call_args.args[0], ['/configured/agy', '--log-file', os.devnull, 'login', '--status'])
            self.assertEqual(before, {p.name: p.read_bytes() for p in store.iterdir()})

    def test_gemini_native_failures_never_fall_back_to_another_account(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'GEMINI_API_KEY': '', 'GOOGLE_API_KEY': ''}):
            store = Path(folder) / '.gemini/antigravity-cli'
            store.mkdir(parents=True)
            (store / 'antigravity-oauth-token').write_text(json.dumps({'auth_method': 'consumer', 'id_token_email': 'old@example.com'}))
            for code, output, state in [(1, "Error: not signed in; run 'agy login' to sign in", 'signed_out'),
                                        (1, 'flag not defined: secret-from-cli', 'unknown'),
                                        (2, 'secret-from-cli', 'unknown')]:
                with self.subTest(code=code, output=output), patch.object(a.subprocess, 'run',
                        return_value=subprocess.CompletedProcess([], code, '', output)):
                    result = a.read_gemini(folder, binary='agy')
                self.assertEqual(result['state'], state)
                self.assertNotIn('identity', result)
                self.assertNotIn('secret', json.dumps(result))
            with patch.object(a.subprocess, 'run', side_effect=subprocess.TimeoutExpired('agy', 8)):
                self.assertEqual(a.read_gemini(folder, binary='agy')['state'], 'unknown')
            with patch.object(a.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, 'secret-unrecognized-format', '')):
                result = a.read_gemini(folder, binary='agy')
                self.assertEqual(result['state'], 'ready')
                self.assertIsNone(result['identity'])
                self.assertNotIn('secret', json.dumps(result))

    def wait_read(self, cache):
        until = time.monotonic() + 2
        while cache.running and time.monotonic() < until: time.sleep(.005)
        self.assertFalse(cache.running)

    def fake_codex(self, folder, source):
        path = Path(folder) / 'codex'
        path.write_text('#!' + sys.executable + '\n' + source)
        path.chmod(0o755)
        return lambda: str(path)

    def test_codex_uses_account_read_without_starting_or_refreshing_a_session(self):
        with tempfile.TemporaryDirectory() as folder:
            record = Path(folder) / 'requests'
            source = '''import json,sys
for line in sys.stdin:
 m=json.loads(line)
 with open(%r,'a') as f:f.write(line)
 if m.get('id')==1:print(json.dumps({'id':1,'result':{}}),flush=True)
 if m.get('id')==2:print(json.dumps({'id':2,'result':{'account':{'type':'chatgpt','email':'test@example.com','planType':'plus'}}}),flush=True)
''' % str(record)
            self.assertEqual(a.read_codex(self.fake_codex(folder, source))['plan'], 'ChatGPT Plus')
            rows = [json.loads(line) for line in record.read_text().splitlines()]
            self.assertEqual([m['method'] for m in rows], ['initialize', 'initialized', 'account/read'])
            self.assertEqual(rows[-1]['params'], {'refreshToken': False})

    def test_silent_codex_is_killed_at_the_deadline(self):
        with tempfile.TemporaryDirectory() as folder:
            pid = Path(folder) / 'pid'
            binary = self.fake_codex(folder, 'import os,time\nopen(%r,"w").write(str(os.getpid()))\ntime.sleep(30)\n' % str(pid))
            before = time.monotonic()
            with self.assertRaises(queue.Empty): a.read_codex(binary, timeout=.3)
            self.assertLess(time.monotonic() - before, 2)
            with self.assertRaises(ProcessLookupError): os.kill(int(pid.read_text()), 0)


if __name__ == '__main__':
    unittest.main()
