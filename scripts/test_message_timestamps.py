"""Source times survive native history and tail/reconnect paths without invented dates."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/bridge'))
import native_sessions as native


class MessageTimestampTests(unittest.TestCase):
    def test_codex_history_and_tail_keep_source_dates(self):
        rows = [
            {'timestamp': '2026-12-19T15:59:58Z', 'type': 'event_msg',
             'payload': {'type': 'user_message', 'message': '开始检查'}},
            {'timestamp': '2026-12-19T16:00:01Z', 'type': 'response_item',
             'payload': {'type': 'message', 'role': 'assistant', 'phase': 'final_answer',
                         'content': [{'type': 'output_text', 'text': '已完成'}]}},
            {'timestamp': '2026-12-19T16:00:02Z', 'type': 'event_msg',
             'payload': {'type': 'task_complete', 'last_agent_message': '已完成'}},
        ]
        lines = [json.dumps(row) for row in rows]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'rollout.jsonl'
            path.write_text('\n'.join(lines) + '\n')
            history = native.codex_rollout(path, 'thread')
        tail = native._parse_codex_tail_lines(list(enumerate(lines)), 'thread')
        for messages in (history, tail):
            visible = [m for m in messages if m['role'] in ('user', 'assistant')]
            self.assertEqual([m['text'] for m in visible], ['开始检查', '已完成'])
            self.assertEqual([m['timestamp'] for m in visible],
                             [native.timestamp(row['timestamp']) for row in rows[:2]])
        state = {}
        first = native._parse_codex_tail_lines(list(enumerate(lines[:2])), 'thread', state=state)
        later = native._parse_codex_tail_lines([(2, lines[2])], 'thread', state=state)
        self.assertEqual(first[-1]['timestamp'], native.timestamp(rows[1]['timestamp']))
        self.assertEqual([m for m in later if m['role'] == 'assistant'], [])

    def test_codex_receipt_replacement_preserves_the_original_input_time(self):
        from image_attachments import attachment_client_id
        rows = [
            {'timestamp': '2026-12-19T15:59:58Z', 'type': 'response_item',
             'payload': {'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': '检查截图'}]}},
            {'timestamp': '2026-12-19T16:00:01Z', 'type': 'event_msg',
             'payload': {'type': 'item_completed', 'item': {'type': 'UserMessage',
                 'client_id': attachment_client_id('a' * 32), 'content': [{'type': 'text', 'text': '检查截图'}]}}},
        ]
        lines = [json.dumps(row) for row in rows]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'rollout.jsonl'
            path.write_text('\n'.join(lines) + '\n')
            history = native.codex_rollout(path, 'thread')
        tail = native._parse_codex_tail_lines(list(enumerate(lines)), 'thread')
        for messages in (history, tail):
            self.assertEqual(len(messages), 1)
            self.assertEqual(messages[0]['id'], 'a' * 32 + ':user')
            self.assertEqual(messages[0]['timestamp'], native.timestamp(rows[0]['timestamp']))

    def test_claude_history_and_tail_use_message_dates(self):
        rows = [
            {'uuid': 'u', 'type': 'user', 'timestamp': '2026-12-19T15:59:58Z',
             'message': {'content': '开始检查'}},
            {'uuid': 'a', 'parentUuid': 'u', 'type': 'assistant', 'timestamp': '2026-12-19T16:00:01Z',
             'message': {'content': [{'type': 'text', 'text': '已完成'}], 'stop_reason': 'end_turn'}},
        ]
        lines = [json.dumps(row) for row in rows]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'session.jsonl'
            path.write_text('\n'.join(lines) + '\n')
            history = native.history({'provider': 'claude', 'native_path': str(path)})
        tail = native._parse_claude_tail_lines(list(enumerate(lines)))
        self.assertEqual([m['timestamp'] for m in history], [m['timestamp'] for m in tail])
        self.assertEqual(history[1]['timestamp'], native.timestamp(rows[1]['timestamp']))

    def test_gemini_transcript_dates_and_missing_dates(self):
        row = {'type': 'PLANNER_RESPONSE', 'step_index': 2, 'content': '完成',
               'created_at': '2026-12-19T16:00:01Z'}
        message = native._parse_antigravity_transcript_row(row, 'thread', 5, {}, {})[0]
        self.assertEqual(message['timestamp'], native.timestamp(row['created_at']))
        for invalid in (None, '', 'bad date', True, float('inf'), float('nan'), -1):
            with self.subTest(value=invalid):
                self.assertEqual(native.message_time(invalid), {})
        row.pop('created_at')
        self.assertNotIn('timestamp', native._parse_antigravity_transcript_row(row, 'thread', 5, {}, {})[0])
        self.assertEqual(native.message_time(1797696001000), {'timestamp': 1797696001})


if __name__ == '__main__':
    unittest.main()
