"""Synthetic native JSONL only: no model, queue, or real account writes."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/bridge'))
import native_sessions as native
import read_watermarks as reading


class ClaudeReadingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'session.jsonl'
        self.item = {'provider': 'claude', 'native_id': 'synthetic', 'native_path': str(self.path)}
        self.rows = [self.row('u', 'user', 'question'), self.row('a', 'assistant', 'answer', 'u')]
        self.save(self.rows)

    def tearDown(self):
        native.forget(self.path)
        self.temp.cleanup()

    @staticmethod
    def row(uid, role, text, parent=None):
        return {'uuid': uid, 'parentUuid': parent, 'type': role,
                'message': {'content': [{'type': 'text', 'text': text}], 'stop_reason': 'end_turn' if role == 'assistant' else None}}

    def save(self, rows, *, append=False, newline=True):
        with self.path.open('ab' if append else 'wb') as stream:
            stream.write(('\n'.join(json.dumps(r, ensure_ascii=False) for r in rows) + ('\n' if newline else '')).encode())

    def test_same_snapshot_marks_and_native_byte_order_no_public_history_change(self):
        plain = native.history(self.item)
        marked = native.history(self.item, reading=True)
        self.assertEqual(plain, [{k:v for k,v in m.items() if k != 'read_marker'} for m in marked])
        snap = reading.claude_snapshot(self.item, wanted={'u','a'})
        self.assertEqual(snap['head']['id'], 'a')
        self.assertGreater(snap['messages']['a']['seq'], snap['messages']['u']['seq'])
        self.assertEqual(reading.verify(snap, marked[-1]['read_marker']), snap['head'])
        self.assertEqual(snap['head']['seq'], self.path.stat().st_size)

    def test_append_reused_uuid_advances_and_rejects_old_image_content(self):
        old = reading.claude_snapshot(self.item, wanted={'u'})['messages']['u']
        replacement = self.row('u','user','question')
        replacement['message']['content'].append({'type':'image','source':{'type':'base64','data':'synthetic-image'}})
        self.save([replacement], append=True)
        snap = reading.claude_snapshot(self.item, wanted={'u'})
        self.assertGreater(snap['head']['seq'], old['seq'])
        self.assertNotEqual(snap['head']['digest'], old['digest'])
        self.assertIsNone(reading.verify(snap, old))

    def test_partial_append_cannot_borrow_previous_same_uuid_proof(self):
        old = reading.claude_snapshot(self.item, wanted={'a'})['messages']['a']
        self.save([self.row('a','assistant','edited','u')], append=True, newline=False)
        with self.assertRaises(reading.WatermarkUnavailable):
            reading.claude_snapshot(self.item, wanted={'a'})
        with self.path.open('ab') as stream: stream.write(b'\n')
        snap = reading.claude_snapshot(self.item, wanted={'a'})
        self.assertEqual(snap['head']['seq'], self.path.stat().st_size)
        self.assertIsNone(reading.verify(snap, old))

    def test_replacement_file_changes_stream_and_other_native_id_is_isolated(self):
        old = reading.claude_snapshot(self.item, wanted={'a'})['messages']['a']
        other = {**self.item, 'native_id':'another'}
        self.assertNotEqual(reading.claude_snapshot(other, wanted={'a'})['head']['stream'], old['stream'])
        replacement = self.path.with_suffix('.replacement')
        replacement.write_bytes(self.path.read_bytes())
        native.forget(self.path)
        replacement.replace(self.path)
        self.assertNotEqual(reading.claude_snapshot(self.item, wanted={'a'})['head']['stream'], old['stream'])

    def test_queued_prompt_explicit_source_uuid_and_rewound_branch(self):
        self.save([self.row('old','assistant','rewound','u'),
                   {'uuid':'receipt','parentUuid':'u','type':'attachment',
                    'attachment':{'type':'queued_command','source_uuid':'sent-id','prompt':'queued question'}},
                   self.row('final','assistant','latest','receipt')], append=True)
        snap = reading.claude_snapshot(self.item, wanted={'sent-id','old','final'})
        self.assertIn('sent-id',snap['messages']);self.assertNotIn('old',snap['messages'])
        self.assertEqual(snap['head']['id'],'final')

    def test_missing_file_and_wrong_provider_fail_closed(self):
        with self.assertRaises(reading.WatermarkUnavailable):reading.claude_snapshot({**self.item,'provider':'codex'})
        native.forget(self.path);self.path.unlink()
        with self.assertRaises(reading.WatermarkUnavailable):reading.claude_snapshot(self.item)

    def test_same_size_middle_edit_invalidates_cached_native_proof(self):
        self.save([self.row('u','user','prefix ' * 40),self.row('middle','assistant','AAAA','u'),
                   self.row('tail','user','suffix ' * 40,'middle')])
        old = reading.claude_snapshot(self.item,wanted={'middle'})['messages']['middle']
        data = self.path.read_bytes();changed=data.replace(b'AAAA',b'BBBB')
        self.assertEqual(changed[:64],data[:64]);self.assertEqual(changed[-64:],data[-64:])
        before = self.path.stat()
        self.path.write_bytes(changed)
        # DrvFS can coalesce back-to-back same-size writes' mtime. This case
        # exercises a changed native file signature, not a forged timestamp.
        os.utime(self.path,ns=(before.st_atime_ns,before.st_mtime_ns+1_000_000_000))
        snap=reading.claude_snapshot(self.item,wanted={'middle'})
        self.assertIsNone(reading.verify(snap,old))


if __name__ == '__main__': unittest.main()
