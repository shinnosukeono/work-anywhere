"""Regression tests for batch-1 API security and persistence fixes."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'services' / 'api'), str(ROOT / 'scripts')]

from project_archive import ArchiveStore
from push import PushStore, Vapid


class PersistenceSafetyTests(unittest.TestCase):
    def test_archive_store_preserves_data_on_transient_read_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ArchiveStore(tmp)
            store.set('alice', 'proj-1', True)
            self.assertEqual(store.get('alice'), ['proj-1'])
            with patch.object(Path, 'read_text', side_effect=OSError('transient disk error')):
                with self.assertRaises(OSError):
                    store.set('alice', 'proj-2', True)
            self.assertEqual(store.get('alice'), ['proj-1'])

    def test_push_store_preserves_subscriptions_on_transient_read_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = PushStore(tmp)
            sub = {'endpoint': 'https://push.example/1', 'keys': {'p256dh': 'a', 'auth': 'b'}}
            store.add('alice', sub)
            self.assertEqual(len(store.subscriptions('alice')), 1)
            with patch.object(Path, 'read_text', side_effect=OSError('transient disk error')):
                with self.assertRaises(OSError):
                    store.add('alice', {'endpoint': 'https://push.example/2', 'keys': {'p256dh': 'c', 'auth': 'd'}})
            self.assertEqual(len(store.subscriptions('alice')), 1)

    def test_vapid_does_not_overwrite_key_on_transient_read_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            key_path = Path(tmp) / 'vapid.json'
            first = Vapid(key_path)
            saved = key_path.read_text()
            with patch.object(Path, 'read_text', side_effect=PermissionError('busy')):
                with self.assertRaises(PermissionError):
                    Vapid(key_path)
            self.assertEqual(key_path.read_text(), saved)
            self.assertEqual(Vapid(key_path).public, first.public)


class SharedMachineIsolationTests(unittest.TestCase):
    def setUp(self):
        from test_api_machines import MachineRoutingTests
        self.fixture = MachineRoutingTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)

    def test_guest_cannot_access_usage_capabilities_or_create_meeting_on_shared_machine(self):
        self.fixture.use({
            'host': {'machines': [self.fixture.machine('217')]},
            'guest': {'machines': [self.fixture.machine('218')]},
        })
        share = self.fixture.app.Handler.team_store.upsert_share(
            'host', '217', 'guest', ['codex'], '217-shared'
        )
        shared_id = share['machine_id']
        code_u, _ = self.fixture.call_json('/api/codex/usage?machine=' + shared_id, user='guest')
        self.assertEqual(code_u, 403)
        code_c, _ = self.fixture.call_json('/api/codex/capabilities?machine=' + shared_id, user='guest')
        self.assertEqual(code_c, 403)
        import urllib.error, urllib.request
        req = urllib.request.Request(
            f'http://127.0.0.1:{self.fixture.api.server_port}/api/meetings?machine=' + shared_id,
            data=json.dumps({'project': '11111111-1111-4111-8111-111111111111'}).encode(),
            headers={
                'Content-Type': 'application/json',
                'Origin': self.fixture.app.ALLOWED_ORIGIN,
                'X-WorkAnywhere-User': 'guest',
            },
        )
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code, 403)


if __name__ == '__main__':
    unittest.main()
