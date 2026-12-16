"""Shared read metadata: monotonic cursors and races, never native message writes."""
import concurrent.futures
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from read_progress import ProgressStore, ProgressConflict, progress_key


def marker(position, text='synthetic', stream='source'):
    return {'stream': hashlib.sha256(stream.encode()).hexdigest(), 'seq': position,
            'id': 'message-' + str(position), 'digest': hashlib.sha256(text.encode()).hexdigest()}


class ProgressStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ProgressStore(self.temp.name)
        self.key = progress_key('machine-a', 'codex', '11111111-1111-4111-8111-111111111111')

    def test_monotonic_update_reload_and_idempotent_old_read(self):
        first = self.store.put('alice', self.key, marker(7), expected=0)
        self.assertEqual(first['revision'], 1)
        self.assertEqual(self.store.put('alice', self.key, marker(3), expected=1), first)
        second = self.store.put('alice', self.key, marker(11), expected=1)
        self.assertEqual(second['revision'], 2)
        self.assertEqual(self.store.put('alice', self.key, marker(11), expected=2), second)
        self.assertEqual(ProgressStore(self.temp.name).get('alice'), {self.key: second})

    def test_late_old_content_cannot_replace_new_content_at_same_sequence(self):
        self.store.put('alice', self.key, marker(7, 'first'), expected=0)
        # Both requests validated a native source at revision1. Only the first save wins.
        updated = self.store.put('alice', self.key, marker(7, 'edited'), expected=1)
        with self.assertRaises(ProgressConflict) as context:
            self.store.put('alice', self.key, marker(7, 'first'), expected=1)
        self.assertEqual(context.exception.current, updated)
        self.assertEqual(self.store.get('alice')[self.key], updated)

    def test_two_devices_same_key_and_independent_keys(self):
        def submit(seq):
            try:
                return self.store.put('alice', self.key, marker(seq), expected=0)
            except ProgressConflict:
                return None
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(submit, [10, 11]))
        self.assertEqual(sum(r is not None for r in results), 1)
        other = progress_key('machine-b', 'codex', '11111111-1111-4111-8111-111111111111')
        provider = progress_key('machine-a', 'claude', '11111111-1111-4111-8111-111111111111')
        self.store.put('alice', other, marker(1), expected=0)
        self.store.put('alice', provider, marker(2), expected=0)
        self.assertEqual(len(self.store.get('alice')), 3)
        self.assertEqual(self.store.get('bob'), {})

    def test_verified_stream_change_is_cas_guarded_and_not_mixed_with_old_stream(self):
        self.store.put('alice', self.key, marker(100, stream='original'), expected=0)
        changed = self.store.put('alice', self.key, marker(1, stream='new-native-lineage'), expected=1)
        self.assertEqual(changed['marker']['seq'], 1)
        with self.assertRaises(ProgressConflict):
            self.store.put('alice', self.key, marker(101, stream='original'), expected=1)

    def test_atomic_write_failure_and_corruption_preserve_existing_bytes(self):
        self.store.put('alice', self.key, marker(1), expected=0)
        original = self.store.path('alice').read_bytes()
        with patch('read_progress.os.replace', side_effect=OSError('synthetic disk failure')):
            with self.assertRaises(OSError): self.store.put('alice', self.key, marker(2), expected=1)
        self.assertEqual(self.store.path('alice').read_bytes(), original)
        self.assertEqual(list(Path(self.temp.name).glob('*.tmp')), [])
        self.store.path('alice').write_bytes(b'{invalid')
        with self.assertRaises(OSError): self.store.get('alice')
        with self.assertRaises(OSError): self.store.put('alice', self.key, marker(3), expected=1)
        self.assertEqual(self.store.path('alice').read_bytes(), b'{invalid')

    def test_only_bounded_metadata_not_body_or_caller_timestamps_is_accepted(self):
        for invalid in [dict(marker(1), text='private body'), dict(marker(1), updated_at=123),
                        marker(True), marker(-1), marker(2**53), dict(marker(1), stream='unknown'),
                        dict(marker(1), digest='not-a-digest')]:
            with self.assertRaises(ValueError): self.store.put('alice', self.key, invalid, expected=0)
        for expected in (True, -1, '0'):
            with self.assertRaises(ValueError): self.store.put('alice', self.key, marker(1), expected=expected)
        for args in [('', 'codex', 'id'), ('m', 'other', 'id'), ('m', 'codex', 'not-a-thread'),
                     ('m\n', 'codex', '11111111-1111-4111-8111-111111111111')]:
            with self.assertRaises(ValueError): progress_key(*args)


if __name__ == '__main__':
    unittest.main()
