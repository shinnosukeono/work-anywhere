"""Real desktop bridge HTTP routes and history enrichment; synthetic native SQL."""
import json
from pathlib import Path
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import test_desktop_structured_attachments as fixture

bridge, THREAD = fixture.bridge, fixture.THREAD


class DesktopReadingTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture.DesktopAssetTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.home = self.case.root / 'native-codex'
        self.home.mkdir()
        changed = patch.object(bridge, 'CODEX_HOME', self.home)
        changed.start()
        self.addCleanup(changed.stop)
        self.item = {'id': 'message', 'type': 'agentMessage', 'text': 'Synthetic native reply', 'phase': 'final_answer'}
        self.case.turns.append({'id': 'turn', 'items': [self.item], 'status': 'completed', 'completedAt': 1})
        with sqlite3.connect(self.home / 'thread_history_1.sqlite') as db:
            db.execute('CREATE TABLE thread_items(thread_id,turn_id,item_id,rollout_ordinal,updated_at_ordinal,item_json,item_type)')
            db.execute('INSERT INTO thread_items VALUES(?,?,?,?,?,?,?)',
                        (THREAD, 'turn', 'message', 10, 10, json.dumps(self.item), 'agentMessage'))

    def call(self, suffix='', payload=None, token='test-token'):
        code, raw, _ = self.case.call('/threads/' + THREAD + suffix, payload=payload, token=token)
        return code, json.loads(raw)

    def test_rendered_raw_message_keeps_marker_through_public_history_enrichment(self):
        code, page = self.call('?limit=20&queue=separate')
        self.assertEqual(code, 200, page)
        message = next(m for m in page['messages'] if m['id'] == 'turn:message')
        self.assertTrue(page['read_sync_available'])
        self.assertEqual(message['read_marker'], page['read_head'])
        self.assertEqual(message['read_marker']['seq'], 10)
        self.assertNotIn('Synthetic native reply', json.dumps(message['read_marker']))

    def test_validation_is_authenticated_readonly_and_does_not_change_waiting_jobs(self):
        before = json.dumps(bridge.JOBS, sort_keys=True)
        files = {p.name: p.read_bytes() for p in bridge.QUEUE_DIR.glob('*.json')}
        self.assertEqual(self.call('/read-progress?provider=codex', token='wrong')[0], 403)
        code, data = self.call('/read-progress?provider=codex')
        self.assertEqual(code, 200, data)
        with patch.object(bridge, 'rpc', side_effect=AssertionError('Read validation must not start a model RPC')):
            self.assertEqual(self.call('/read-progress?provider=codex', {'marker': data['head']})[0], 200)
            self.assertEqual(self.call('/read-progress?provider=codex', {'marker': {**data['head'], 'seq': 1000}})[0], 409)
        self.assertEqual(json.dumps(bridge.JOBS, sort_keys=True), before)
        self.assertEqual({p.name: p.read_bytes() for p in bridge.QUEUE_DIR.glob('*.json')}, files)
        self.assertEqual(self.call('/read-progress?provider=claude')[0], 404)
        self.assertEqual(self.call('/read-progress?provider=invalid')[0], 400)

    def test_index_changes_between_rpc_and_render_do_not_certify_stale_body(self):
        with sqlite3.connect(self.home / 'thread_history_1.sqlite') as db:
            db.execute('UPDATE thread_items SET item_json=?,updated_at_ordinal=11',
                        (json.dumps({**self.item, 'text': 'Edited in native source'}),))
        code, page = self.call('?limit=20')
        self.assertEqual(code, 200, page)
        message = next(m for m in page['messages'] if m['id'] == 'turn:message')
        self.assertEqual(message['text'], 'Synthetic native reply')
        self.assertNotIn('read_marker', message)
        self.assertEqual(page['read_head']['seq'], 11)

    def test_missing_read_index_does_not_hide_successful_history(self):
        (self.home / 'thread_history_1.sqlite').unlink()
        code, page = self.call('?limit=20')
        self.assertEqual(code, 200, page)
        self.assertFalse(page['read_sync_available'])
        self.assertTrue(any(m.get('text') == 'Synthetic native reply' for m in page['messages']))
        self.assertEqual(self.call('/read-progress?provider=codex')[0], 503)

    def test_catalog_has_native_head_and_does_not_drop_thread_when_index_unavailable(self):
        metadata = {'id': THREAD, 'cwd': str(self.case.root), 'name': 'Synthetic thread',
                    'source': 'cli', 'status': {'type': 'idle'}, 'updatedAt': 1}
        with patch.object(bridge, '_codex_thread_metadata', return_value=[metadata]), \
             patch.object(bridge, 'project_roots', return_value=[{'id': 'p', 'name': 'P', 'root': str(self.case.root)}]), \
             patch.object(bridge, 'apply_recorded_runtime'), \
             patch.object(bridge.codex_native, 'read_goals_sqlite', return_value={}), \
             patch.object(bridge, 'gemini_ready', return_value=False), \
             patch.object(bridge, 'THREAD_CACHE', {}), patch.object(bridge, 'THREAD_CACHE_AT', 0), \
             patch.object(bridge.subprocess, 'run', return_value=SimpleNamespace(stdout=b'{"threads":[]}')):
            entry = bridge.threads_snapshot()['projects'][0]['threads'][0]
            self.assertTrue(entry['read_sync_available'])
            self.assertEqual(entry['read_head']['seq'], 10)
            (self.home / 'thread_history_1.sqlite').unlink()
            entry = bridge.threads_snapshot()['projects'][0]['threads'][0]
            self.assertEqual(entry['id'], THREAD)
            self.assertFalse(entry['read_sync_available'])

    def test_missing_index_is_not_retried_for_every_catalog_thread(self):
        (self.home / 'thread_history_1.sqlite').unlink()
        metadata = [{'id': tid, 'cwd': str(self.case.root), 'name': 'Synthetic', 'source': 'cli',
                     'status': {'type': 'idle'}, 'updatedAt': 1} for tid in (THREAD, fixture.OTHER)]
        original = bridge.read_watermarks.codex_snapshot
        with patch.object(bridge, '_codex_thread_metadata', return_value=metadata), \
             patch.object(bridge, 'project_roots', return_value=[{'id': 'p', 'name': 'P', 'root': str(self.case.root)}]), \
             patch.object(bridge, 'apply_recorded_runtime'), \
             patch.object(bridge.codex_native, 'read_goals_sqlite', return_value={}), \
             patch.object(bridge, 'gemini_ready', return_value=False), \
             patch.object(bridge, 'THREAD_CACHE', {}), patch.object(bridge, 'THREAD_CACHE_AT', 0), \
             patch.object(bridge.subprocess, 'run', return_value=SimpleNamespace(stdout=b'{"threads":[]}')), \
             patch.object(bridge.read_watermarks, 'codex_snapshot', wraps=original) as reads:
            threads = bridge.threads_snapshot()['projects'][0]['threads']
            self.assertEqual(len(threads), 2)
            self.assertTrue(all(t['read_sync_available'] is False for t in threads))
            self.assertEqual(reads.call_count, 1)


if __name__ == '__main__':
    unittest.main()
