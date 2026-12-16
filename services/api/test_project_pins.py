"""Account-scoped project pins; real isolated API and durable storage, no models."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from thread_pins import PinStore
import test_thread_pins as fixture

class ProjectStoreTests(unittest.TestCase):
    def test_newest_first_idempotence_unpin_and_reload(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PinStore(directory, field='pinned_projects', newest_first=True)
            self.assertEqual(store.set('a', 'm1:p1', True), ['m1:p1'])
            self.assertEqual(store.set('a', 'm2:p1', True), ['m2:p1', 'm1:p1'])
            self.assertEqual(store.set('a', 'm1:p1', True), ['m2:p1', 'm1:p1'])
            self.assertEqual(store.get('b'), [])
            self.assertEqual(PinStore(directory, field='pinned_projects', newest_first=True).get('a'), ['m2:p1', 'm1:p1'])
            self.assertEqual(store.set('a', 'm2:p1', False), ['m1:p1'])

    def test_failed_atomic_save_keeps_previous_order(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PinStore(directory, field='pinned_projects', newest_first=True)
            store.set('a', 'p1', True)
            with patch('thread_pins.os.replace', side_effect=OSError('synthetic save failure')):
                with self.assertRaises(OSError): store.set('a', 'p2', True)
            self.assertEqual(store.get('a'), ['p1'])
            self.assertEqual(list(Path(directory).glob('*.tmp')), [])

class ProjectApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.ApiTests.setUpClass()
        cls.temp = tempfile.TemporaryDirectory()
        cls.original = fixture.app.Handler.project_pin_store
        fixture.app.Handler.project_pin_store = PinStore(cls.temp.name, field='pinned_projects', newest_first=True)

    @classmethod
    def tearDownClass(cls):
        fixture.app.Handler.project_pin_store = cls.original
        fixture.ApiTests.tearDownClass()
        cls.temp.cleanup()

    def pin(self, data, user='alice', path='/api/codex/projects/pin', **headers):
        return fixture.ApiTests().request(path, 'POST', json.dumps(data), user=user,
                                         **{'Content-Type':'application/json', **headers})

    def test_order_account_machine_and_thread_pin_independence(self):
        fixture.app.Handler.pin_store.set('alice', 'thread-original', True)
        self.assertEqual(self.pin({'project':'217:p1','pinned':True}), (200, {'pinned_projects':['217:p1']}))
        self.assertEqual(self.pin({'project':'218:p1','pinned':True}), (200, {'pinned_projects':['218:p1','217:p1']}))
        self.assertEqual(fixture.app.Handler.pin_store.get('alice'), ['thread-original'])
        self.assertEqual(fixture.app.Handler.project_pin_store.get('other'), [])
        status, data = fixture.ApiTests().request('/api/codex/projects', user='alice')
        self.assertEqual(status, 200)
        self.assertEqual(data['pinned_projects'], ['218:p1','217:p1'])
        self.assertEqual(data['pinned_threads'], ['thread-original'])

    def test_validation_and_origin_protect_mutations(self):
        self.assertEqual(self.pin({'project':'p','pinned':True}, user='unknown')[0], 401)
        for value in ('', '   ', 'x'*513, None):
            self.assertEqual(self.pin({'project':value,'pinned':True})[0], 400)
        self.assertEqual(self.pin({'project':'p','pinned':'yes'})[0], 400)
        self.assertEqual(self.pin({'project':'p','pinned':True}, Origin='https://invalid.example')[0], 403)
        self.assertEqual(self.pin({'project':'p','pinned':True}, path='/api/codex/projects/pin?machine=missing')[0], 404)

if __name__ == '__main__': unittest.main()
