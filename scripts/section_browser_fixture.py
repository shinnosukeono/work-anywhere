"""Isolated real API + durable section store for browser tests. No native bridge."""
import json
from pathlib import Path
import sys
import tempfile
import threading
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services/api'))
import test_thread_pins as fixture
from sidebar_sections import SectionStore
from thread_pins import PinStore
from user_preferences import PreferenceStore

MATRIX = '--matrix' in sys.argv
MATRIX_STATE = {'offline': False, 'revoked': False, 'requests': []}
FLAT_LONG_NAMES = False


def catalog(self):
    machine = getattr(self.server, 'synthetic_machine', 'alpha')
    if MATRIX:
        MATRIX_STATE['requests'].append({'machine': machine, 'path': self.path})
        if machine == 'beta' and MATRIX_STATE['revoked'] and self.path.startswith('/threads/'):
            self.send_response(403)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"error":"Synthetic source permission revoked"}')
            return
        if machine == 'beta' and MATRIX_STATE['offline']:
            self.send_response(503)
            self.end_headers()
            return
    threads = [{'id': '11111111-1111-4111-8111-111111111111', 'title': 'Synthetic Chat',
                'provider': 'codex', 'updated_at': 100, 'status': {'type': 'idle'}}]
    data = {'provider': 'multi', 'desktop_ui': True, 'providers': [{'id': 'codex', 'ready': True}],
            'projects': [{'id': 'p1', 'name': 'One', 'root': 'p1', 'provider': 'codex', 'threads': threads},
                         {'id': 'p2', 'name': 'Two', 'root': 'p2', 'provider': 'codex', 'threads': []},
                         {'id': 'p3', 'name': 'Three', 'root': 'p3', 'provider': 'claude', 'threads': []}]}
    if self.path.startswith('/models'):
        data = {'models': [{'id': 'default', 'provider': 'codex', 'name': 'Default'}]}
    if FLAT_LONG_NAMES and self.path.startswith('/projects'):
        data['projects'][0]['name'] = 'One 中文 long project ' * 12
        data['projects'][0]['threads'][0].update(title='中文长会话标题需要能够辨认其具体内容', status={'type':'active'}, queued_count=99)
        data['projects'][1]['threads'] = [{**threads[0], 'id':'22222222-2222-4222-8222-'+str(n).zfill(12),
                                          'title':'Synthetic extra '+str(n)} for n in range(1,13)]
    if MATRIX:
        path = urlsplit(self.path).path
        if path == '/projects':
            projects = []
            for index, provider in enumerate(('codex', 'claude', 'gemini')):
                rows = [{'id': '11111111-1111-4111-8111-' + str(index * 4 + n + 1).zfill(12),
                         'title': 'Same title ' + source, 'provider': provider, 'source': source,
                         'updated_at': 100 + n, 'status': {'type': 'idle'}}
                        for n, source in enumerate(('desktop', 'cli', 'plugin', 'unknown'))]
                projects.append({'id': provider + '-p', 'root': '/same/project', 'name': 'Same project',
                                 'provider': provider, 'threads': rows})
            data = {'provider': 'multi', 'desktop_ui': True,
                    'providers': [{'id': p, 'ready': True} for p in ('codex', 'claude', 'gemini')],
                    'projects': [] if machine == 'beta' and MATRIX_STATE['revoked'] else projects}
        elif path.startswith('/threads/'):
            data = {'messages': [{'id': 'synthetic-' + machine, 'role': 'assistant',
                                  'text': 'Verified source ' + machine}], 'next_cursor': None,
                    'queued_instructions': []}
        elif path == '/models':
            data = {'models': [{'id': 'default', 'provider': p, 'name': p}
                               for p in ('codex', 'claude', 'gemini')]}
    body = json.dumps(data).encode()
    self.send_response(200)
    self.send_header('Content-Type', 'application/json')
    self.send_header('Content-Length', str(len(body)))
    self.end_headers()
    self.wfile.write(body)


fixture.FakeBridge.do_GET = catalog
fixture.ApiTests.setUpClass()
extra_bridge = None
try:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        handler = fixture.app.Handler
        handler.section_store = SectionStore(root / 'sections')
        handler.preference_store = PreferenceStore(root / 'settings')
        handler.project_pin_store = PinStore(root / 'projects', field='pinned_projects', newest_first=True)
        if MATRIX:
            fixture.ApiTests.bridge.synthetic_machine = 'alpha'
            extra_bridge = fixture.app.ApiHTTPServer(('127.0.0.1', 0), fixture.FakeBridge)
            extra_bridge.synthetic_machine = 'beta'
            threading.Thread(target=extra_bridge.serve_forever, daemon=True).start()
            registry = json.loads(fixture.app.WORKSPACES.read_text())
            token = registry['alice']['bridge_token_file']
            registry['alice'] = {'machines': [
                {'id': 'alpha', 'label': 'Device Alpha', 'bridge_port': fixture.ApiTests.bridge.server_port,
                 'bridge_token_file': token},
                {'id': 'beta', 'label': 'Device Beta', 'bridge_port': extra_bridge.server_port,
                 'bridge_token_file': token}]}
            fixture.app.WORKSPACES.write_text(json.dumps(registry))
        origin = 'http://127.0.0.1:' + str(fixture.ApiTests.server.server_port)
        handler.allowed_sidebar_origin = origin
        fixture.app.ALLOWED_ORIGIN = origin
        handler.allowed_origin = origin
        original_update = handler.section_store.update
        mode = {'fail': False}
        def update(*args, **kwargs):
            if mode['fail']:
                raise OSError('Synthetic disk unavailable')
            return original_update(*args, **kwargs)
        handler.section_store.update = update
        print(json.dumps({'origin': origin}), flush=True)
        for line in sys.stdin:
            command = json.loads(line)
            if command['op'] == 'stop':
                break
            if command['op'] == 'fail': mode['fail'] = True
            if command['op'] == 'repair': mode['fail'] = False
            if command['op'] == 'offline': MATRIX_STATE['offline'] = True
            if command['op'] == 'online': MATRIX_STATE['offline'] = False
            if command['op'] == 'revoke': MATRIX_STATE['revoked'] = True
            if command['op'] == 'grant': MATRIX_STATE['revoked'] = False
            if command['op'] == 'long_names': FLAT_LONG_NAMES = True
            if command['op'] == 'reorder':
                registry['alice']['machines'].reverse()
                fixture.app.WORKSPACES.write_text(json.dumps(registry))
            print(json.dumps({'state': handler.section_store.get('alice'),
                              'requests': MATRIX_STATE['requests'][-100:]}), flush=True)
finally:
    if extra_bridge:
        extra_bridge.shutdown()
        extra_bridge.server_close()
    fixture.ApiTests.tearDownClass()
