"""Isolated real API + durable section store for browser tests. No native bridge."""
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services/api'))
import test_thread_pins as fixture
from sidebar_sections import SectionStore
from thread_pins import PinStore
from user_preferences import PreferenceStore


def catalog(self):
    threads = [{'id': '11111111-1111-4111-8111-111111111111', 'title': 'Synthetic Chat',
                'provider': 'codex', 'updated_at': 100, 'status': {'type': 'idle'}}]
    data = {'provider': 'multi', 'desktop_ui': True, 'providers': [{'id': 'codex', 'ready': True}],
            'projects': [{'id': 'p1', 'name': 'One', 'root': 'p1', 'provider': 'codex', 'threads': threads},
                         {'id': 'p2', 'name': 'Two', 'root': 'p2', 'provider': 'codex', 'threads': []},
                         {'id': 'p3', 'name': 'Three', 'root': 'p3', 'provider': 'claude', 'threads': []}]}
    if self.path.startswith('/models'):
        data = {'models': [{'id': 'default', 'provider': 'codex', 'name': 'Default'}]}
    body = json.dumps(data).encode()
    self.send_response(200)
    self.send_header('Content-Type', 'application/json')
    self.send_header('Content-Length', str(len(body)))
    self.end_headers()
    self.wfile.write(body)


fixture.FakeBridge.do_GET = catalog
fixture.ApiTests.setUpClass()
try:
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        handler = fixture.app.Handler
        handler.section_store = SectionStore(root / 'sections')
        handler.preference_store = PreferenceStore(root / 'settings')
        handler.project_pin_store = PinStore(root / 'projects', field='pinned_projects', newest_first=True)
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
            print(json.dumps({'state': handler.section_store.get('alice')}), flush=True)
finally:
    fixture.ApiTests.tearDownClass()
