"""Real Linux Agent and installer, with a local stand-in for the CLI."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

import build_hosted_e2ee as hosted

SOURCE = Path(__file__).resolve().parents[1] / 'services/bridge'
INSTALLER = Path(__file__).with_name('deploy_bridge_patch_when_idle.py')
CLI = r"""
import json, sys
from pathlib import Path
if '-p' not in sys.argv:
    sys.exit()
for line in sys.stdin:
    data = json.loads(line)
    if data['type'] != 'user':
        continue
    text = data['message']['content']
    with (Path.home() / 'received').open('a') as log:
        print(text, file=log)
    if text.endswith('hold'):
        continue
    print(json.dumps({'type': 'result', 'subtype': 'success', 'result': text}), flush=True)
    break
"""


CODEX = r"""
import json, sys
from pathlib import Path
def emit(**data):
    print(json.dumps(data), flush=True)
for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get('method')
    if 'id' not in msg:
        continue
    if method == 'initialize':
        emit(id=msg['id'], result={})
    elif method == 'thread/start':
        emit(id=msg['id'], result={'thread': {'id': 'test-thread'}})
    elif method == 'turn/start':
        emit(id=msg['id'], result={'turn': {'id': 'active'}})
        Path.home().joinpath('turn-started').touch()
    elif method == 'turn/steer':
        p = msg['params']
        assert p['expectedTurnId'] == 'active' and p['threadId'] == 'test-thread'
        emit(id=msg['id'], result={'turnId': 'active'})
        emit(method='item/completed', params={'threadId': 'test-thread', 'item': {
             'type': 'userMessage', 'id': 'u2', 'clientId': p['clientUserMessageId'], 'content': p['input']}})
        emit(method='item/completed', params={'threadId': 'test-thread', 'item': {
             'type': 'agentMessage', 'id': 'reply', 'text': 'after-upgrade', 'phase': 'final_answer'}})
        emit(method='turn/completed', params={'threadId': 'test-thread', 'turn': {'id': 'active', 'status': 'completed'}})
        break
    else:
        emit(id=msg['id'], error={'message': 'not supported'})
"""


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux standalone Agent')
class BridgeUpdateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.live = self.root / '.local/share/workanywhere'
        self.sock = self.live / '.bridge-update.sock'
        self.hosted = self._testMethodName.startswith('test_hosted_')
        self.state = self.root / ('.config/workanywhere/state.json' if self.hosted else 'state.json')
        self.stage = self.root / 'patch'
        self.stage.mkdir()
        shutil.copytree(SOURCE, self.live, ignore=shutil.ignore_patterns('__pycache__'))
        self.live.chmod(0o700)
        for module in self.live.glob('*.py'):
            module.chmod(0o600)
        self.write_version(self.live, 'one')
        config = self.root / '.config/workanywhere/config.json'
        config.parent.mkdir(parents=True)
        token = self.root / 'token'
        token.write_text('test-token')
        cli = self.root / 'claude'
        cli.write_text('#!' + sys.executable + '\n' + CLI)
        cli.chmod(0o700)
        codex = self.root / 'codex'
        codex.write_text('#!' + sys.executable + '\n' + CODEX)
        codex.chmod(0o700)
        multi = self._testMethodName == 'test_codex_stream'
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        self.base = 'http://127.0.0.1:%d' % port
        if self.hosted:
            config.parent.chmod(0o700)
            # Model the existing standalone handler alongside a v1 package that
            # has already been imported before the hot update.
            bridge = self.live/'claude_bridge.py'
            source = bridge.read_text()
            lo = source.index('            try:\n                from wa_hosted_v2')
            hi = source.index('        except ImportError:',lo)
            bridge.write_text(source[:lo]+'            from wa_hosted import intercept\n'+source[hi:])
            self.kit = self.root/'kit'
            hosted.build(self.kit)
            shutil.copytree(self.kit/'wa_hosted_v2', self.live/'wa_hosted')
            package = self.live/'wa_hosted/__init__.py'
            package.write_text(package.read_text().replace('extension=2','extension=1'))
        config.write_text(json.dumps(dict(project_root=str(self.root), project_name='demo', device_name='217' if self.hosted else 'test',
            state_file=str(self.state), token_file=str(token), port=port, claude=str(cli),
            multi_provider=multi, enabled_providers=['codex'] if multi else ['claude'], max_workers=3)))
        self.env = dict(HOME=str(self.root), PATH=str(self.root) + os.pathsep + os.defpath, WORKANYWHERE_CONFIG=str(config))
        self.log = self.root / 'bridge.log'
        with self.log.open('w') as log:
            self.agent = subprocess.Popen([sys.executable, '-B', str(self.live / 'claude_bridge.py')],
                env=self.env, stdout=log, stderr=log)
        self.addCleanup(self.shutdown)
        self.wait(self.sock.is_socket)
        self.assertEqual(self.request()['test_version'], 'one')

    def shutdown(self):
        self.agent.terminate()
        self.agent.wait(timeout=5)

    def write_version(self, directory, version):
        bridge = (SOURCE / 'claude_bridge.py').read_text()
        bridge = bridge.replace("'online': True,", "'online': True, 'test_version': %r," % version)
        bridge = bridge.replace('def claude_input(text, message_id=None):',
            'def claude_input(text, message_id=None):\n                    text = native_sessions.version() + text')
        (directory / 'claude_bridge.py').write_text(bridge)
        native = (SOURCE / 'native_sessions.py').read_text()
        (directory / 'native_sessions.py').write_text(native + '\ndef version(): return %r\n' % (version + '-'))

    def wait(self, predicate):
        deadline = time.monotonic() + 8
        while self.agent.poll() is None and time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(.03)
        self.fail('Timed out or Agent died\n' + self.log.read_text()[-1600:] + str(self.received()))

    def received(self):
        path = self.root / 'received'
        return path.read_text().splitlines() if path.exists() else []

    def status(self, response):
        return json.loads(self.state.read_text())['jobs'][response['job_id']]['status']

    def request(self, path='/projects', **payload):
        body = json.dumps(dict(confirmed=True, **payload)).encode() if payload else None
        req = urllib.request.Request(self.base + path, data=body,
            headers={'X-Voiceide-Bridge-Token': 'test-token', 'Content-Type': 'application/json'})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=4) as response:
            return json.load(response)

    def deploy(self, failure=None, mode='hot'):
        names = ['claude_bridge.py', 'native_sessions.py']
        manifest = dict(release='test', files=names, expected={n: digest(self.live / n) for n in names},
                        sha256={n: digest(self.stage / n) for n in names})
        (self.stage / 'manifest.json').write_text(json.dumps(manifest))
        result = subprocess.run([sys.executable, str(INSTALLER), str(self.stage), '--mode', mode],
            env=self.env, capture_output=True, text=True, timeout=12)
        if failure:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(failure, result.stderr)
            self.assertFalse((self.stage / 'result.json').exists())
            self.assertEqual({n: digest(self.live / n) for n in names}, manifest['expected'])
            self.assertEqual(self.request()['test_version'], 'one')
            return
        self.assertEqual(result.returncode, 0, result.stderr + self.log.read_text())
        receipt = json.loads((self.stage / 'result.json').read_text())
        self.assertEqual(receipt['pid'], self.agent.pid)
        self.assertEqual(receipt['mode'], 'hot')
        self.assertEqual(receipt['sha256'], manifest['sha256'])
        self.assertEqual({n: digest(Path(receipt['backup']) / n) for n in names}, manifest['expected'])

    def test_hosted_busy_handover(self):
        try:
            import cryptography
        except ImportError:
            self.skipTest('Hosted integration requires cryptography')
        subprocess.run([sys.executable, '-I', str(self.live/'wa_hosted'), 'prepare'], env=self.env, check=True)
        self.assertEqual(self.request('/e2ee')['extension'], 1)
        old = self.request('/quick-chat', provider='claude', text='hold')
        self.wait(lambda: self.received() == ['one-hold'])
        turns = '/threads/' + old['thread_id'] + '/turns'
        queued = self.request(turns, text='queued', mode='queue')
        hosted.stage(self.kit, '217', self.live)
        stage = self.kit/'candidate'
        result = subprocess.run([sys.executable, '-I', str(INSTALLER), str(stage), '--mode','hot'],
                                text=True, env=self.env, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr+self.log.read_text()[-600:])
        receipt = json.loads((stage/'result.json').read_bytes())
        self.assertEqual(receipt['pid'], self.agent.pid)
        self.assertEqual(receipt['extension'], 2)
        self.assertEqual(receipt['sha256'],json.loads((stage/'manifest.json').read_bytes())['sha256'])
        self.assertEqual(self.request('/e2ee')['extension'],2)
        self.assertFalse(self.request('/e2ee')['active'])
        self.assertEqual(self.status(old), 'running')
        self.assertEqual(self.status(queued), 'waiting')
        self.request(turns, text='finish', mode='insert')
        self.wait(lambda: self.status(queued)=='completed')
        self.assertEqual(self.received(), ['one-hold','one-finish','one-queued'])

    def test_busy_update(self):
        old = self.request('/quick-chat', provider='claude', text='hold')
        turns = '/threads/' + old['thread_id'] + '/turns'
        self.wait(lambda: self.received() == ['one-hold'])
        queued = self.request(turns, text='queued', mode='queue')
        self.write_version(self.stage, 'two')
        self.deploy(mode='auto')
        self.assertEqual(self.request()['test_version'], 'two')
        new = self.request('/quick-chat', provider='claude', text='new')
        self.wait(lambda: self.status(new) == 'completed')
        self.assertEqual(self.status(old), 'running')
        self.assertEqual(self.status(queued), 'waiting')
        self.write_version(self.stage, 'three')
        self.deploy()
        inserted = self.request(turns, text='finish', mode='insert')
        self.assertEqual(inserted['job_id'], old['job_id'])
        self.wait(lambda: self.status(queued) == 'completed')
        self.assertEqual(self.status(old), 'completed')
        self.assertEqual(self.received(), ['one-hold', 'two-new', 'one-finish', 'three-queued'])

    def test_failed_health_and_stop(self):
        old = self.request('/quick-chat', provider='claude', text='hold')
        self.wait(lambda: self.received() == ['one-hold'])
        self.write_version(self.stage, 'two')
        bridge = self.stage / 'claude_bridge.py'
        bridge.write_text(bridge.read_text().replace('def do_GET(self):',
            "def do_GET(self):\n        if self.path == '/projects': return self.send_json(503, {})"))
        self.deploy(failure='503')
        self.write_version(self.stage, 'two')
        self.deploy()
        stop = self.request('/threads/' + old['thread_id'] + '/stop', stop=True)
        self.assertEqual(stop['stopped'], old['job_id'])
        self.wait(lambda: self.status(old) == 'cancelled')
        self.assertEqual(self.received(), ['one-hold'])

    def test_disconnect_before_commit(self):
        self.write_version(self.stage, 'two')
        name = 'claude_bridge.py'
        target = self.live / (name + '.hot-next')
        shutil.copyfile(self.stage / name, target)
        before = digest(self.live / name)
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(5)
            conn.connect(str(self.sock))
            with conn.makefile('rwb', buffering=0) as stream:
                self.assertEqual(json.loads(stream.readline())['pid'], self.agent.pid)
                stream.write(json.dumps({name: digest(target)}).encode() + b'\n')
                self.assertEqual(json.loads(stream.readline())['state'], 'ready')
                stream.write(b'"activate"\n')
                self.assertEqual(json.loads(stream.readline())['state'], 'active')
                self.assertEqual(digest(self.live / name), digest(target))
                pending = self.request('/quick-chat', provider='claude', text='pending')
                self.assertEqual(self.status(pending), 'waiting')
        self.wait(lambda: digest(self.live / name) == before)
        self.wait(lambda: self.status(pending) == 'completed')
        self.assertEqual(self.received(), ['one-pending'])
        self.assertEqual(self.request()['test_version'], 'one')

    def test_codex_stream(self):
        old = self.request('/quick-chat', provider='codex', text='start')
        self.wait((self.root / 'turn-started').exists)
        tid = old['thread_id']
        req = urllib.request.Request(self.base + '/events?thread=' + tid,
                                     headers={'X-Voiceide-Bridge-Token': 'test-token'})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=6) as events:
            self.assertEqual(events.readline(), b'event: ready\n')
            self.write_version(self.stage, 'two')
            self.deploy()
            reply = self.request('/threads/' + tid + '/turns', text='continue', mode='steer')
            self.assertEqual((reply['status'], reply['job_id']), ('steered', old['job_id']))
            self.wait(lambda: self.status(old) == 'completed')
            for _ in range(60):
                line = events.readline()
                self.assertTrue(line, 'Stream closed on update')
                if b'after-upgrade' in line:
                    break
            else:
                self.fail('No result on original stream')
        state = json.loads(self.state.read_text())
        self.assertEqual(len(state['jobs']), 1)
        messages = state['threads'][tid]['messages']
        self.assertEqual([m['text'] for m in messages if m['role'] == 'user'], ['start', 'continue'])

    def test_missing_entry_point(self):
        self.write_version(self.stage, 'two')
        path = self.stage / 'claude_bridge.py'
        path.write_text(path.read_text().replace('def execute(job):', 'def renamed(job):'))
        self.deploy(failure='ValueError', mode='auto')

    def test_restart_required(self):
        self.write_version(self.stage, 'two')
        with (self.stage / 'claude_bridge.py').open('a') as f:
            f.write('\nNEW_STARTUP_SETTING = 1\n')
        self.deploy(failure='Incompatible')


if __name__ == '__main__':
    unittest.main()
