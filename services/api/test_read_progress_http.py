"""Authenticated API -> token bridge -> native-shaped SQLite -> account JSON."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import threading
import concurrent.futures
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bridge'))
import read_watermarks
from read_progress import ProgressStore
import test_thread_pins as fixture

THREAD = '11111111-1111-4111-8111-111111111111'


class ReadingHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        cls.dbpath = cls.root / 'thread_history_1.sqlite'
        cls.requests = []
        cls.denied = cls.offline = False
        cls.bad_proof = False
        cls.bad_head = False
        cls.verification_gate = None
        cls.previous_get = fixture.FakeBridge.do_GET
        cls.previous_post = getattr(fixture.FakeBridge, 'do_POST', None)

        def send(handler, code, value):
            raw = json.dumps(value).encode()
            handler.send_response(code)
            handler.send_header('Content-Type', 'application/json')
            handler.send_header('Content-Length', str(len(raw)))
            handler.end_headers()
            handler.wfile.write(raw)

        def snapshot(tid, provider, wanted):
            if tid != THREAD or provider != 'codex' or cls.denied:
                return None
            return read_watermarks.codex_snapshot(cls.root, tid, wanted=wanted)

        def get(handler):
            if handler.headers.get('X-Voiceide-Bridge-Token') != 'secret':
                return send(handler, 403, {'error': 'Forbidden'})
            if cls.offline:
                return send(handler, 503, {'error': 'Synthetic offline'})
            if handler.path == '/projects':
                rows = [] if cls.denied else [{'id': THREAD, 'provider': 'codex'}]
                return send(handler, 200, {'can_manage_projects': True, 'projects': [{'id': 'p', 'provider': 'codex', 'threads': rows}]})
            if handler.path.startswith('/threads/') and '/read-progress?' in handler.path:
                cls.requests.append(handler.path)
                if cls.bad_head is not False:
                    return send(handler, 200, cls.bad_head)
                handler.send_json = lambda code,value:send(handler,code,value)
                if read_watermarks.handle(handler,handler.path.split('?')[0],snapshot):
                    return
            return send(handler, 404, {'error': 'Not found'})

        def post(handler):
            cls.requests.append(handler.path)
            if handler.headers.get('X-Voiceide-Bridge-Token') != 'secret':
                return send(handler, 403, {'error': 'Forbidden'})
            handler.send_json = lambda code, value: send(handler, code, value)
            if cls.verification_gate:
                cls.verification_gate.wait(timeout=4)
            if cls.bad_proof:
                return send(handler, 200, cls.bad_proof if isinstance(cls.bad_proof,dict) else {'marker': {'seq': 999999}})
            if not read_watermarks.handle(handler, handler.path.split('?')[0], snapshot, post=True):
                send(handler, 404, {'error': 'Not found'})

        fixture.FakeBridge.do_GET = get
        fixture.FakeBridge.do_POST = post
        fixture.ApiTests.setUpClass()
        cls.previous_store = fixture.app.Handler.read_progress_store
        fixture.app.Handler.read_progress_store = ProgressStore(cls.root / 'read-marks')
        cls.registry = json.loads(fixture.app.WORKSPACES.read_text())
        cls.registry['bob'] = dict(cls.registry['alice'])
        fixture.app.WORKSPACES.write_text(json.dumps(cls.registry))

    @classmethod
    def tearDownClass(cls):
        fixture.app.Handler.read_progress_store = cls.previous_store
        fixture.ApiTests.tearDownClass()
        fixture.FakeBridge.do_GET = cls.previous_get
        if cls.previous_post is None:
            del fixture.FakeBridge.do_POST
        else:
            fixture.FakeBridge.do_POST = cls.previous_post
        cls.temp.cleanup()

    def setUp(self):
        type(self).requests.clear()
        type(self).denied = type(self).offline = type(self).bad_proof = False
        type(self).bad_head = False
        type(self).verification_gate = None
        for file in (self.root / 'read-marks').glob('*.json'):
            file.unlink()
        with sqlite3.connect(self.dbpath) as db:
            db.execute('DROP TABLE IF EXISTS thread_items')
            db.execute('CREATE TABLE thread_items(thread_id,turn_id,item_id,rollout_ordinal,updated_at_ordinal,item_json,item_type)')
        self.add('a', 1)

    def add(self, mid, seq):
        raw = json.dumps({'id': mid, 'type': 'agentMessage', 'text': 'Synthetic ' + mid})
        with sqlite3.connect(self.dbpath) as db:
            db.execute('INSERT INTO thread_items VALUES(?,?,?,?,?,?,?)', (THREAD, 'turn', mid, seq, seq, raw, 'agentMessage'))

    def native(self, mid='a'):
        return read_watermarks.codex_snapshot(self.root, THREAD)['messages']['turn:' + mid]

    def read(self, marker=None, *, user='alice', expected_user=None, provider='codex', **headers):
        if marker is None:
            return fixture.ApiTests().request('/api/codex/read-progress', user=user)
        path = '/api/codex/threads/' + THREAD + '/read-progress' + ('?provider=' + provider if provider else '')
        return fixture.ApiTests().request(path, 'POST', json.dumps({'expected_user': expected_user or user, 'marker': marker}),
                                         user=user, **{'Content-Type': 'application/json', **headers})

    def test_roundtrip_is_native_verified_durable_and_account_isolated(self):
        marker = self.native()
        status, saved = self.read(marker)
        self.assertEqual(status, 200)
        self.assertEqual(saved['marker'], marker)
        self.assertEqual(self.read()[1]['marks'][0]['marker'], marker)
        self.assertEqual(self.read(user='bob')[1]['marks'], [])
        self.assertEqual(len(ProgressStore(self.root / 'read-marks').get('alice')), 1)
        self.assertEqual(self.requests, ['/threads/' + THREAD + '/read-progress?provider=codex'])
        self.assertNotIn('Synthetic a', ''.join(p.read_text() for p in (self.root / 'read-marks').glob('*.json')))

    def test_forged_sequence_and_source_proof_do_not_persist(self):
        marker = self.native()
        self.assertEqual(self.read({**marker, 'seq': 999999})[0], 409)
        self.assertEqual(self.read()[1]['marks'], [])
        type(self).bad_proof = True
        self.assertEqual(self.read(marker)[0], 503)
        type(self).bad_proof = False
        self.assertEqual(self.read()[1]['marks'], [])

    def test_missing_or_inconsistent_source_head_cannot_save_a_valid_looking_marker(self):
        marker=self.native()
        for proof in ({'marker':marker},{'marker':marker,'head':None},
                      {'marker':marker,'head':{**marker,'stream':'f'*64}},
                      {'marker':marker,'head':{**marker,'seq':0}}):
            with self.subTest(proof=proof):
                type(self).bad_proof=proof
                self.assertEqual(self.read(marker)[0],503)
        type(self).bad_proof=False
        self.assertEqual(self.read()[1]['marks'],[])

    def test_cold_head_get_is_authorized_readonly_and_invalid_response_is_not_empty_success(self):
        route='/api/codex/threads/'+THREAD+'/read-progress?provider=codex'
        client=fixture.ApiTests()
        code,data=client.request(route);self.assertEqual(code,200,data)
        self.assertEqual(data['read_head'],self.native())
        self.assertEqual(self.read()[1]['marks'],[])
        for invalid in ({},{'head':'invalid'}):
            type(self).bad_head=invalid
            self.assertEqual(client.request(route)[0],503)
        type(self).bad_head=False
        before=list(self.requests);type(self).denied=True
        self.assertEqual(client.request(route)[0],403)
        self.assertEqual(self.requests,before,'An unauthorized source head must not be requested')

    def test_new_reply_read_then_late_old_read_does_not_regress(self):
        older = self.native()
        self.add('b', 2)
        newer = self.native('b')
        self.assertEqual(self.read(newer)[0], 200)
        status, result = self.read(older)
        self.assertEqual(status, 200)
        self.assertEqual(result['marker'], newer)
        self.assertEqual(self.read()[1]['marks'][0]['marker'], newer)

    def test_two_http_devices_racing_always_keep_the_newer_verified_native_position(self):
        older = self.native()
        self.add('b', 2)
        newer = self.native('b')
        # Both API requests capture the old store revision before either native
        # verification returns. Arrival order must not choose an older frontier.
        type(self).verification_gate = threading.Barrier(2)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(self.read, [older, newer]))
        type(self).verification_gate = None
        self.assertTrue(all(code in (200, 409) for code, _ in results), results)
        self.assertEqual(self.read()[1]['marks'][0]['marker'], newer)

    def test_revocation_and_offline_preserve_storage_without_exposing_marks(self):
        self.assertEqual(self.read(self.native())[0], 200)
        type(self).denied = True
        self.assertEqual(self.read()[1]['marks'], [])
        self.assertEqual(self.read(self.native())[0], 403)
        type(self).denied = False
        type(self).offline = True
        self.assertEqual(self.read()[0], 503)
        self.assertEqual(len(fixture.app.Handler.read_progress_store.get('alice')), 1)
        type(self).offline = False
        with patch.object(fixture.app.Handler.team_store, 'host_hidden_thread_ids',
                          side_effect=sqlite3.OperationalError('synthetic permission index unavailable')):
            self.assertEqual(self.read()[0], 503)
            self.assertEqual(self.read(self.native())[0], 503)
        self.assertEqual(len(fixture.app.Handler.read_progress_store.get('alice')), 1)

    def test_identity_origin_provider_and_shape_are_validated(self):
        marker = self.native()
        self.assertEqual(self.read(marker, user='unknown')[0], 401)
        self.assertEqual(self.read(marker, expected_user='bob')[0], 409)
        self.assertEqual(self.read(marker, Origin='https://invalid.example')[0], 403)
        self.assertEqual(self.read(marker, **{'Content-Type': 'text/plain'})[0], 415)
        self.assertEqual(self.read(marker, provider='')[0], 400)
        self.assertEqual(self.read(marker, provider='claude')[0], 403)
        self.assertEqual(self.read({**marker, 'seq': True})[0], 400)
        self.assertEqual(self.read({**marker, 'text': 'not metadata'})[0], 400)
        self.assertEqual(self.requests, [])

    def test_failed_atomic_save_reports_not_saved_and_does_not_drop_existing(self):
        self.assertEqual(self.read(self.native())[0], 200)
        self.add('b', 2)
        with patch('read_progress.os.replace', side_effect=OSError('synthetic disk full')):
            self.assertEqual(self.read(self.native('b'))[0], 503)
        self.assertEqual(self.read()[1]['marks'][0]['marker'], self.native())

    def test_shared_read_alignment_does_not_provision_projects_but_normal_catalog_still_can(self):
        share = {'id': 'readingtest1', 'providers': ['codex'], 'host_user': 'read-test-host',
                 'host_machine': 'box', 'guest_user': 'alice', 'project_name': 'wa-team-alice',
                 'label': 'Synthetic share'}
        machine = {'id': 'team-readingtest1', 'shared_share': share,
                   'base': 'http://127.0.0.1:' + str(fixture.ApiTests.bridge.server_port),
                   'token_file': Path(self.registry['alice']['bridge_token_file'])}
        fixture.app.Handler.team_store.record_thread(THREAD, share, 'codex')
        self.addCleanup(lambda: fixture.app.Handler.team_store.forget_thread(THREAD, 'alice'))
        self.addCleanup(lambda: fixture.app.NO_CREATE_PROJECTS.pop(('read-test-host', 'box'), None))
        with patch.object(fixture.app.Handler, 'machine_target', return_value=(machine, [], None)):
            self.assertEqual(self.read()[0], 200)
            self.assertEqual(self.requests, [], 'reading alignment must not create a guest project')
            self.assertEqual(self.read(self.native())[0], 200)
            self.assertTrue(all('/read-progress?' in path for path in self.requests))
            # Keep the pre-existing ordinary project catalog behavior; only the
            # reading alignment path opts out of its provisioning step.
            fixture.ApiTests().request('/api/codex/projects', user='alice')
            self.assertIn('/projects', self.requests)


if __name__ == '__main__':
    unittest.main()
