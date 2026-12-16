"""Native SQLite evidence for shared reading cursors; no model, no native writes."""
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import tracemalloc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services/bridge'))
from read_watermarks import codex_snapshot, codex_page, same_content, verify, WatermarkUnavailable

THREAD = '11111111-1111-4111-8111-111111111111'
OTHER = '22222222-2222-4222-8222-222222222222'


class CodexWatermarkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.db = sqlite3.connect(self.home / 'thread_history_1.sqlite')
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE thread_items(thread_id TEXT,turn_id TEXT,item_id TEXT,'
                        'rollout_ordinal INTEGER,updated_at_ordinal INTEGER,item_json TEXT,item_type TEXT)')

    def add(self, item_id, seq, text='synthetic', *, thread=THREAD, updated=None, kind='agentMessage'):
        item = {'id': item_id, 'type': kind, 'text': text}
        if kind == 'userMessage': item['content'] = [{'type': 'text', 'text': text}]
        self.db.execute('INSERT INTO thread_items VALUES(?,?,?,?,?,?,?)',
                        (thread, 'turn', item_id, seq, updated, json.dumps(item), kind))
        self.db.commit()

    def test_same_timestamp_is_irrelevant_native_ordinal_orders_replies(self):
        self.add('first', 10)
        old = codex_snapshot(self.home, THREAD)['head']
        self.add('second', 11)
        snapshot = codex_snapshot(self.home, THREAD)
        self.assertEqual(snapshot['head']['id'], 'turn:second')
        self.assertEqual(verify(snapshot, old), old)
        self.assertFalse(same_content(old, snapshot['head']))
        self.assertIsNone(verify(snapshot, {**old, 'seq': 1000000}))
        self.assertIsNone(verify(snapshot, {**old, 'id': 'turn:second'}))
        for changed in ({'id': []}, {'seq': True}, {'seq': 10.0}, {'digest': 'wrong'}, {'id': ''}):
            self.assertIsNone(verify(snapshot, {**old, **changed}))

    def test_edit_changes_digest_and_native_update_ordinal_without_new_id(self):
        self.add('same', 1)
        before = codex_snapshot(self.home, THREAD)['head']
        self.db.execute('UPDATE thread_items SET updated_at_ordinal=5,item_json=?',
                        (json.dumps({'id': 'same', 'type': 'agentMessage', 'text': 'edited'}),))
        self.db.commit()
        snapshot = codex_snapshot(self.home, THREAD)
        self.assertEqual(snapshot['head']['seq'], 5)
        self.assertFalse(same_content(before, snapshot['head']))
        self.assertIsNone(verify(snapshot, before))

    def test_other_threads_context_only_users_and_empty_messages_do_not_advance_head(self):
        self.add('original', 1)
        self.add('other', 900, thread=OTHER)
        self.add('context', 1000, '<environment_context>internal</environment_context>', kind='userMessage')
        self.add('empty', 1001, '')
        snapshot = codex_snapshot(self.home, THREAD, wanted={'turn:original'})
        self.assertEqual(snapshot['head']['seq'], 1)
        self.assertEqual(list(snapshot['messages']), ['turn:original'])
        self.assertIsNone(verify(snapshot, codex_snapshot(self.home, OTHER)['head']))

    def test_missing_corrupt_or_ambiguous_index_is_unavailable_not_empty_success(self):
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(WatermarkUnavailable): codex_snapshot(empty, THREAD)
        self.add('a', 1)
        self.add('b', 1)
        with self.assertRaises(WatermarkUnavailable): codex_snapshot(self.home, THREAD)
        self.db.execute('DELETE FROM thread_items')
        self.db.execute('INSERT INTO thread_items VALUES(?,?,?,?,?,?,?)',
                        (THREAD, 'turn', 'bad', 1, 1, '{bad', 'agentMessage'))
        self.db.commit()
        with self.assertRaises(WatermarkUnavailable): codex_snapshot(self.home, THREAD)

    def test_selected_message_lookup_keeps_current_head_separate(self):
        self.add('older', 1)
        self.add('newest', 2)
        snapshot = codex_snapshot(self.home, THREAD, wanted={'turn:older'})
        self.assertEqual(list(snapshot['messages']), ['turn:older'])
        self.assertEqual(snapshot['head']['id'], 'turn:newest')
        self.assertNotIn('synthetic', json.dumps(snapshot))

    def test_large_old_history_does_not_become_a_resident_head_cache(self):
        # A catalog head must not copy/parse every prior attachment-sized item.
        for n in range(50):
            self.add('large-' + str(n), n + 1, 'x' * (512 * 1024))
        self.add('latest-small', 100, 'latest')
        tracemalloc.start()
        try:
            snapshot = codex_snapshot(self.home, THREAD, wanted=set())
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(snapshot['head']['id'], 'turn:latest-small')
        self.assertEqual(snapshot['messages'], {})
        self.assertLess(peak, 4 * 1024 * 1024)

    def test_rpc_index_race_never_certifies_old_rendered_body_as_an_edit(self):
        self.add('a', 1, 'current native body')
        old_rpc = [{'id': 'turn', 'items': [{'id': 'a', 'type': 'agentMessage', 'text': 'old RPC body'}]}]
        result = codex_page(self.home, THREAD, old_rpc)
        self.assertEqual(result['messages'], {})
        self.assertEqual(result['head']['id'], 'turn:a')
        current_rpc = [{'id': 'turn', 'items': [{'id': 'a', 'type': 'agentMessage', 'text': 'current native body'}]}]
        self.assertEqual(list(codex_page(self.home, THREAD, current_rpc)['messages']), ['turn:a'])
        self.assertEqual(codex_page(self.home, OTHER, current_rpc)['messages'], {})


if __name__ == '__main__':
    unittest.main()
