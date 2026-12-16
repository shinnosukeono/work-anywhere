"""Owner, native protocol and API/relay checks. No remote model calls."""
import copy
import os
from pathlib import Path
import sys
import unittest
import uuid
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/bridge'))
import codex_shared as shared


class Owner:
    def __init__(self):
        self.tid = str(uuid.uuid4())
        self.loaded = True
        self.writes = []
        self.ignore = False
        self.state = {'thread': {'id': self.tid, 'status': {'type': 'active'}},
                      'model': 'one', 'reasoningEffort': 'low', 'serviceTier': None,
                      'approvalPolicy': 'untrusted', 'approvalsReviewer': 'user',
                      'sandbox': {'type': 'readOnly', 'writableRoots': ['/private/root']}}

    def __call__(self, method, params):
        if method == 'thread/loaded/list':
            return {'data': [self.tid] if self.loaded else []}
        if method == 'model/list':
            return {'data': [
                {'model': 'one', 'supportedReasoningEfforts': [{'reasoningEffort': 'low'}]},
                {'model': 'two', 'serviceTiers': [{'id': 'priority'}],
                 'supportedReasoningEfforts': [{'reasoningEffort': e} for e in ('high', 'xhigh')]},
                {'model': 'plain'}]}
        assert params['threadId'] == self.tid
        if method == 'thread/resume':
            assert params == {'threadId': self.tid, 'excludeTurns': True}
            return copy.deepcopy(self.state)
        assert method == 'thread/settings/update', method
        self.writes.append(params)
        if not self.ignore:
            for key, value in params.items():
                if key != 'threadId':
                    self.state[{'effort': 'reasoningEffort', 'sandboxPolicy': 'sandbox'}.get(key, key)] = value
        return {}


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.owner = Owner()
        self.tid = self.owner.tid
        code, data = shared.exchange(self.owner, self.tid)
        self.assertEqual(code, 200)
        self.assertNotIn('/private', str(data))
        self.assertTrue(data['settings']['running'])
        self.rev = data['settings']['revision']

    def change(self, changes, **kw):
        return shared.exchange(self.owner, self.tid, {'changes': changes, 'revision': self.rev, **kw})

    def test_live_patch_readback_and_reverse(self):
        code, data = self.change({'model': 'two', 'effort': 'xhigh', 'fast': True})
        self.assertEqual(code, 200)
        self.assertEqual(self.owner.writes, [{'threadId': self.tid, 'model': 'two', 'effort': 'xhigh', 'serviceTier': 'priority'}])
        self.rev = data['settings']['revision']
        self.assertEqual(self.change({'fast': False})[0], 200)
        self.assertIsNone(self.owner.state['serviceTier'])
        self.owner.state.update(reasoningEffort='high', approvalPolicy='never', sandbox={'type': 'workspaceWrite'})
        state = shared.exchange(self.owner, self.tid)[1]['settings']
        self.assertEqual((state['effort'], state['approval'], state['access']), ('high', 'never', 'workspace-write'))

    def test_switch_to_model_without_reasoning_efforts_clears_effort(self):
        code, data = self.change({'model': 'two', 'effort': 'xhigh', 'fast': True})
        self.assertEqual(code, 200)
        self.rev = data['settings']['revision']
        code, data = self.change({'model': 'plain', 'fast': False})
        self.assertEqual(code, 200, data)
        self.assertEqual(self.owner.writes[-1], {'threadId': self.tid, 'model': 'plain', 'effort': None, 'serviceTier': None})
        self.assertEqual((data['settings']['model'], data['settings']['effort'], data['settings']['fast']), ('plain', None, False))
        self.rev = data['settings']['revision']
        code, back = self.change({'model': 'two', 'effort': 'high'})
        self.assertEqual(code, 200, back)
        self.assertEqual((back['settings']['model'], back['settings']['effort']), ('two', 'high'))

    def test_policy_challenge_binds_entire_patch_expires_and_is_single_use(self):
        change = {'approval': 'never', 'access': 'full', 'reviewer': 'auto_review'}
        code, data = self.change(change, confirmation='forged')
        self.assertEqual((code, data['code']), (409, 'confirmation_required'))
        self.assertEqual(self.change({'access': 'full'}, confirmation=data['confirmation'])[0], 409)
        with patch.object(shared.time, 'monotonic', return_value=shared.time.monotonic() - 91):
            old = self.change(change)[1]['confirmation']
        # Issue in the past relative to the current clock, including fresh WSL.
        retry = self.change(change, confirmation=old)[1]
        self.assertFalse(self.owner.writes)
        token = retry['confirmation']
        self.assertEqual(self.change(change, confirmation=token)[0], 200)
        self.assertEqual(self.owner.writes[0]['sandboxPolicy'], {'type': 'dangerFullAccess'})
        self.assertEqual(self.owner.writes[0]['approvalsReviewer'], 'auto_review')
        self.assertEqual(self.change(change, confirmation=token)[1]['code'], 'settings_changed')
        self.assertEqual(len(self.owner.writes), 1)

    def test_terminal_changed_under_dialog(self):
        self.owner.state['sandbox']['writableRoots'].append('/new')
        code, data = self.change({'model': 'two', 'effort': 'high'})
        self.assertEqual((code, data['code']), (409, 'settings_changed'))
        self.assertFalse(self.owner.writes)

    def test_unknown_owner_catalog_and_injected_fields(self):
        for fields in ({'threadId': self.tid}, {'fast': 1}, {'fast': True}, {'model': 'hidden'},
                       {'effort': 'xhigh'}, {'approval': 'yolo'}, {'sandboxPolicy': {}}, {'access': 'no'}, {}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.change(fields)
        self.owner.loaded = False
        with self.assertRaises(shared.Unavailable):
            self.change({'effort': 'low'})
        self.assertFalse(self.owner.writes)

    def test_unconfirmed_result(self):
        self.owner.ignore = True
        code, data = self.change({'model': 'two', 'effort': 'high'})
        self.assertEqual((code, data['code'], data['settings']['model']), (409, 'settings_mismatch', 'one'))


class OwnerHTTP(unittest.TestCase):
    def test_http_and_relay(self):
        import test_goal_control as fixture
        f = fixture.GoalHTTPTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.url = f.case.base + '/settings'
        b = f.b
        owner = Owner()
        thread = b.STATE['threads'][f.case.thread]
        thread.update(native_id=owner.tid, local_open=True, resumable=True, codex_queue_available=True, codex_terminal=True,
                      native_path='isolated.jsonl')
        def exchange(native, payload=None):
            self.assertEqual(native, owner.tid)
            return shared.exchange(owner, native, payload)
        with patch.object(b, 'MULTI', True), patch.object(b.native_sessions, 'codex_thread_open', return_value=True), \
             patch.object(b.native_sessions, 'codex_terminal_writers', return_value={owner.tid}), \
             patch.object(b.codex_shared, 'request', side_effect=exchange):
            self.assertEqual(f.call(user=None)[0], 401)
            self.assertNotEqual(f.call(user='bob')[0], 200)
            code, data = f.call()
            self.assertEqual(code, 200, data)
            self.assertEqual(f.call(body={'threadId': owner.tid})[0], 400)
            body = {'changes': {'access': 'workspace-write'}, 'revision': data['settings']['revision']}
            code, denied = f.call(body=body)
            self.assertEqual(code, 409)
            self.assertFalse(owner.writes)
            code, saved = f.call(body={**body, 'confirmation': denied['confirmation']})
            self.assertEqual(code, 200, saved)
            self.assertEqual(f.call()[1]['settings']['access'], 'workspace-write')
            thread['local_open'] = False
            self.assertEqual(f.call(body=body)[0], 409)
            self.assertEqual(len(owner.writes), 1)
            self.assertFalse(f.starts)


@unittest.skipUnless(os.environ.get('WA_TEST_CODEX_BIN') and shared.unix_connect, 'set WA_TEST_CODEX_BIN to test native CLI')
class NativeSettings(unittest.TestCase):
    def test_settings_across_a_running_turn(self):
        """Independent native clients, real queue, local-only model, temporary Codex home."""
        import json
        import subprocess
        import tempfile
        import threading
        import time
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        received, release, started = [], threading.Event(), threading.Event()

        class Model(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                if self.path != '/v1/responses':
                    return self.send_error(400)
                received.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                started.set()
                release.wait(12)
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                key = uuid.uuid4().hex
                item = {'id': 'msg_' + key, 'type': 'message', 'role': 'assistant',
                        'content': [{'type': 'output_text', 'text': 'local test'}]}
                for event in [{'type': 'response.created', 'response': {'id': key}},
                              {'type': 'response.output_item.done', 'item': item},
                              {'type': 'response.completed', 'response': {'id': key, 'status': 'completed'}}]:
                    self.wfile.write(('data: ' + json.dumps(event) + '\n\n').encode())

        def until(condition):
            end = time.monotonic() + 12
            while time.monotonic() < end:
                if condition():
                    return
                time.sleep(.08)
            self.fail('native app-server timed out')

        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Model) as http:
            root = Path(tmp)
            home = root / '.codex'
            home.mkdir()
            env = {'HOME': tmp, 'CODEX_HOME': str(home), 'PATH': os.environ['PATH'], 'LANG': 'C.UTF-8'}
            (home / 'config.toml').write_text(
                'model="gpt-6-astra"\nmodel_provider="mock"\n[model_providers.mock]\nname="mock"\n'
                f'base_url="http://127.0.0.1:{http.server_port}/v1"\nwire_api="responses"\n')
            threading.Thread(target=http.serve_forever, daemon=True).start()
            with patch.dict(os.environ, env), patch.object(shared.native_sessions, 'HOME', root):
                shared.socket_path().parent.mkdir(mode=0o700)
                proc = subprocess.Popen([os.environ['WA_TEST_CODEX_BIN'], 'app-server', '--listen',
                                         'unix://' + str(shared.socket_path())], env=env, cwd=root,
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
                try:
                    until(shared.available)
                    with shared.connection() as local:
                        tid = local('thread/start', {'cwd': tmp, 'sandbox': 'read-only',
                                                    'approvalPolicy': 'untrusted'})['thread']['id']
                        local('turn/start', {'threadId': tid, 'input': [{'type': 'text', 'text': 'from CLI'}]})
                        self.assertTrue(started.wait(4))
                        if sys.platform.startswith('linux'):
                            self.assertEqual(shared.native_sessions.codex_terminal_writers([tid], shared.socket_path()), {tid})
                        _, before = shared.request(tid)
                        self.assertTrue(before['settings']['running'])
                        model = next(m for m in before['models'] if m.get('fast_tier') == 'priority'
                                     and 'xhigh' in m.get('reasoning_efforts', []) and m['id'] != 'gpt-6-astra')
                        changes = {'model': model['id'], 'fast': True, 'effort': 'xhigh',
                                   'access': 'workspace-write', 'approval': 'on-request'}
                        params = {'revision': before['settings']['revision'], 'changes': changes}
                        code, prompt = shared.request(tid, params)
                        self.assertEqual(code, 409)
                        code, saved = shared.request(tid, {**params, 'confirmation': prompt['confirmation']})
                        self.assertEqual(code, 200, saved)
                        self.assertEqual(len(received), 1)
                        self.assertEqual(received[0]['model'], 'gpt-6-astra')
                        release.set()
                        with shared.connection() as phone:
                            phone('thread/queue/add', {'threadId': tid, 'clientUserMessageId': str(uuid.uuid4()),
                                                       'input': [{'type': 'text', 'text': 'from web'}]})
                        def completed():
                            with shared.connection() as reader:
                                turns = reader('thread/turns/list', {'threadId': tid})['data']
                                return len(turns) == 2 and all(t['status'] == 'completed' for t in turns)
                        until(completed)
                    self.assertEqual(len(received), 2)
                    self.assertEqual(received[1]['model'], model['id'])
                    self.assertEqual(received[1]['service_tier'], 'priority')
                    self.assertEqual(received[1]['reasoning']['effort'], 'xhigh')
                    with shared.connection() as cli:
                        state = cli('thread/resume', {'threadId': tid, 'excludeTurns': True})
                        self.assertEqual(state['sandbox']['type'], 'workspaceWrite')
                        self.assertEqual(state['approvalPolicy'], 'on-request')
                        cli('thread/settings/update', {'threadId': tid, 'effort': 'high', 'serviceTier': None})
                    live = shared.request(tid)[1]['settings']
                    self.assertEqual((live['effort'], live['fast']), ('high', False))
                finally:
                    release.set()
                    proc.terminate()
                    try:
                        proc.wait(3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    http.shutdown()


if __name__ == '__main__':
    unittest.main()
