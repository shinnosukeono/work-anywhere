"""Durable section metadata and authenticated HTTP; never touches native data."""
import concurrent.futures
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sidebar_sections import SectionStore, SectionConflict
import test_thread_pins as fixture


class SectionStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = SectionStore(self.temp.name)

    def update(self, **operation):
        return self.store.update('alice', self.store.get('alice')['revision'], operation)

    def test_sections_membership_collapse_delete_keeps_open_projects(self):
        a = self.update(action='create', name='研究')['sections'][0]['id']
        b = self.update(action='create', name='生活')['sections'][1]['id']
        self.update(action='move', project='machine-a:folder:p', section=a)
        self.update(action='move', project='machine-b:folder:p', section=b)
        self.update(action='project_open', project='machine-a:folder:p', open=True)
        self.update(action='collapse', section=a, collapsed=True)
        state = self.update(action='rename', section=a, name='研究二')
        self.assertTrue(state['sections'][0]['collapsed'])
        self.assertEqual(SectionStore(self.temp.name).get('alice'), state)
        self.assertEqual(self.store.get('bob')['sections'], [])
        state = self.update(action='delete', section=a)
        self.assertEqual(state['projects'], {'machine-b:folder:p': b})
        self.assertEqual(state['open_projects'], ['machine-a:folder:p'])
        self.assertEqual(state['sections'][0]['id'], b)

    def test_two_tabs_cannot_overwrite_newer_state_and_retry_can_be_reviewed(self):
        def attempt(name):
            try:
                return self.store.update('alice', 0, {'action': 'create', 'name': name})
            except SectionConflict as error:
                return error
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(attempt, ['First', 'Second']))
        self.assertEqual(sum(isinstance(r, SectionConflict) for r in results), 1)
        state = self.store.get('alice')
        self.assertEqual(state['revision'], 1)
        self.assertEqual(len(state['sections']), 1)
        conflict = next(r for r in results if isinstance(r, SectionConflict))
        self.assertEqual(conflict.current, state)

    def test_invalid_names_unknown_sections_and_opaque_machine_keys(self):
        section = self.update(action='create', name='Lab')['sections'][0]['id']
        for name in ('', ' ', ' Lab', 'a\nb', 'x' * 81, 'lab'):
            with self.assertRaises(ValueError): self.update(action='create', name=name)
        for op in (
                {'action': 'move', 'project': 'm:p', 'section': 'missing'},
                {'action': 'delete', 'section': 'missing'},
                {'action': 'collapse', 'section': section, 'collapsed': 1},
                {'action': 'project_open', 'project': '', 'open': True},
                {'action': 'create', 'name': 'New', 'user': 'bob'}):
            with self.assertRaises(ValueError): self.update(**op)
        self.update(action='move', project='m1:folder:p', section=section)
        self.update(action='move', project='m2:folder:p', section=section)
        state = self.update(action='move', project='m1:folder:p', section=None)
        self.assertEqual(state['projects'], {'m2:folder:p': section})

    def test_failed_save_and_corruption_do_not_reset_metadata(self):
        state = self.update(action='create', name='Keep')
        before = self.store.path('alice').read_bytes()
        with patch('sidebar_sections.os.replace', side_effect=OSError('synthetic disk failure')):
            with self.assertRaises(OSError): self.update(action='create', name='Fails')
        self.assertEqual(self.store.path('alice').read_bytes(), before)
        self.assertEqual(list(Path(self.temp.name).glob('*.tmp')), [])
        self.store.path('alice').write_text('{', encoding='utf-8')
        with self.assertRaises(OSError): self.store.get('alice')
        with self.assertRaises(OSError): self.store.update('alice', state['revision'], {'action': 'create', 'name': 'Lost'})
        self.assertEqual(self.store.path('alice').read_text(), '{')


class SectionApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.ApiTests.setUpClass()
        cls.temp = tempfile.TemporaryDirectory()
        cls.previous = fixture.app.Handler.section_store
        fixture.app.Handler.section_store = SectionStore(cls.temp.name)

    @classmethod
    def tearDownClass(cls):
        fixture.app.Handler.section_store = cls.previous
        fixture.ApiTests.tearDownClass()
        cls.temp.cleanup()

    def request(self, operation=None, revision=0, user='alice', expected_user=None, **headers):
        if operation is None:
            return fixture.ApiTests().request('/api/sidebar', user=user)
        payload = {'operation': operation, 'revision': revision, 'expected_user': expected_user or user}
        return fixture.ApiTests().request('/api/sidebar', 'POST', json.dumps(payload), user=user,
                                         **{'Content-Type': 'application/json', **headers})

    def test_http_durable_accounts_conflict_and_no_bridge_dependency(self):
        # bob's bridge is offline; sidebar storage remains usable without granting project access.
        code, original = self.request(user='bob')
        self.assertEqual(code, 200)
        code, state = self.request({'action': 'create', 'name': 'Offline'}, original['revision'], user='bob')
        self.assertEqual(code, 200)
        code, conflict = self.request({'action': 'create', 'name': 'Stale'}, original['revision'], user='bob')
        self.assertEqual(code, 409)
        self.assertEqual(conflict['sections'], state['sections'])
        self.assertNotIn('Offline', json.dumps(self.request(user='alice')[1]))
        self.assertEqual(self.request(user='bob')[1], state)

    def test_identity_origin_type_and_invalid_request_rejected(self):
        op = {'action': 'create', 'name': 'Restricted'}
        self.assertEqual(self.request(user='unknown')[0], 401)
        self.assertEqual(self.request(op, expected_user='bob')[0], 409)
        self.assertEqual(self.request(op, Origin='https://evil.example')[0], 403)
        self.assertEqual(self.request(op, **{'Content-Type': 'text/plain'})[0], 415)
        for rev in (-1, True, '0'):
            self.assertEqual(self.request(op, rev)[0], 400)
        self.assertEqual(self.request({'action': 'move', 'project': 'p', 'section': None, 'extra': 1})[0], 400)
        with patch.object(fixture.app.Handler.section_store, 'get', side_effect=OSError('disk unavailable')):
            self.assertEqual(self.request()[0], 503)


if __name__ == '__main__':
    unittest.main()
