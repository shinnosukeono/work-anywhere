from contextlib import closing
"""Native history receipt tests with temporary stores; no CLI/model execution."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
import test_claude_bridge as fixture
from test_attachment_store import image, PNG

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/bridge'))
import native_sessions as native
from image_attachments import attachment_client_id, attachment_message_id


class CodexAttachmentIdentityTests(unittest.TestCase):
    def test_running_turn_attachment_receipts_and_rejected_steer_keep_assets(self):
        for mode in ('receipt_first', 'answer_first', 'rejected'):
            with self.subTest(mode=mode):
                f = fixture.BridgeTests()
                f.setUp()
                try:
                    b = f.bridge
                    tid, job = f._codex_job()
                    def reply(request, output):
                        if mode == 'rejected':
                            output.put({'id': request['id'], 'error': {'code': -32000, 'message': 'turn ended'}})
                            return
                        receipt = {'method': 'item/completed', 'params': {'threadId': 'codex-t', 'item': {
                            'type': 'userMessage', 'id': 'native-steer', 'clientId': request['params']['clientUserMessageId'],
                            'content': request['params']['input']}}}
                        answer = {'id': request['id'], 'result': {'turnId': 'turn-1'}}
                        for event in ([receipt, answer] if mode == 'receipt_first' else [answer, receipt]):
                            output.put(event)
                    process, output, sent = f._live_codex(reply)
                    with patch.object(native, 'codex_binary', return_value='synthetic-codex'), \
                         patch.object(native, 'codex_attachment_ids_available', return_value=True), \
                         patch.object(b.subprocess, 'Popen', return_value=process), \
                         patch.object(b.os, 'killpg', create=True), patch.object(b.os, 'kill'):
                        worker = f._run_in_thread(job)
                        try:
                            f._wait_for(lambda: b.RUNNING.get(job['id'], {}).get('steer'))
                            code, accepted = f._post_turn(tid, {'text': '', 'confirmed': True, 'mode': 'steer', 'images': [image()]})
                            self.assertEqual(code, 202)
                            request = next(m for m in sent if m.get('method') == 'turn/steer')
                            receipt_id = attachment_message_id(request['params']['clientUserMessageId'])
                            self.assertIsNotNone(receipt_id)
                            local = next(part for part in request['params']['input'] if part['type'] == 'localImage')
                            self.assertEqual(Path(local['path']).read_bytes(), PNG)
                            if mode != 'rejected':
                                f._wait_for(lambda: job['steers'][0].get('delivered'))
                                self.assertEqual(accepted['status'], 'steered')
                                restored = b.asset_store().enrich(tid, [{'id': receipt_id, 'role': 'user', 'text': ''}])[0]
                                self.assertEqual(restored['attachments'], accepted['attachments'])
                                self.assertEqual(restored['text'], '')
                            else:
                                queued = next(j for j in b.STATE['jobs'].values() if j['status'] == 'waiting')
                                self.assertEqual(b.user_text(queued), '')
                                self.assertEqual(queued['attachments'], accepted['attachments'])
                                restored = b.asset_store().enrich(tid, [{'id': queued['id'] + ':user', 'role': 'user', 'text': ''}])[0]
                                self.assertEqual(restored['attachments'], accepted['attachments'])
                            output.put({'method': 'turn/completed', 'params': {'threadId': 'codex-t', 'turn': {'id': 'turn-1', 'status': 'completed'}}})
                            worker.join(5)
                            self.assertFalse(worker.is_alive())
                        finally:
                            output.put(None)
                            worker.join(5)
                finally:
                    f.doCleanups()

    def test_plain_turn_keeps_bridge_user_id_when_receipts_are_supported(self):
        for supported in (True, False):
            with self.subTest(supported=supported):
                f = fixture.BridgeTests()
                f.setUp()
                self.addCleanup(f.doCleanups)
                b = f.bridge
                tid, job = f._codex_job()

                def replies(msg):
                    return {
                        'initialize': [{'id': 1, 'result': {}}],
                        'thread/start': [{'id': 2, 'result': {'thread': {'id': 'native'}}}],
                        'turn/start': [{'id': 3, 'result': {'turn': {'id': 't'}}},
                                       {'method': 'turn/completed', 'params': {'turn': {'id': 't', 'status': 'completed'}}}, None],
                    }.get(msg.get('method'), [])

                Process, written = f._scripted_process(replies)
                with patch.object(native, 'codex_binary', return_value='synthetic-codex'), \
                     patch.object(native, 'codex_attachment_ids_available', return_value=supported), \
                     patch.object(b.subprocess, 'Popen', side_effect=lambda *a, **k: Process()):
                    b.execute(job)
                self.assertEqual(job['status'], 'completed', job.get('error'))
                turn = next(m['params'] for m in written if m.get('method') == 'turn/start')
                if not supported:
                    self.assertNotIn('clientUserMessageId', turn)
                    continue
                prompt = job['input_text']
                bridge_id = b.STATE['threads'][tid]['messages'][0]['id']
                self.assertEqual(attachment_message_id(turn.get('clientUserMessageId')), bridge_id)
                rows = [{'type': 'response_item', 'payload': {'type': 'message', 'role': 'user',
                         'content': [{'type': 'input_text', 'text': prompt}]}},
                        {'type': 'event_msg', 'payload': {'type': 'item_completed', 'item': {
                            'type': 'UserMessage', 'client_id': turn['clientUserMessageId'], 'content': turn['input']}}}]
                path = Path(b.ROOT) / 'turn.jsonl'
                path.write_text(''.join(json.dumps(row) + '\n' for row in rows))
                self.assertEqual([(m['id'], m['text']) for m in native.codex_rollout(path, 'native')], [(bridge_id, prompt)])

    def test_native_start_and_receipt_preserve_image_and_original_body(self):
        f = fixture.BridgeTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        b = f.bridge
        b.MULTI = True
        with b.LOCK, patch.object(native, 'codex_attachment_ids_available', return_value=True):
            accepted = b.submit(None, {'text': '', 'confirmed': True, 'images': [image()]},
                                {'provider': 'codex', 'root': str(b.ROOT)})
        job = b.STATE['jobs'][accepted['job_id']]
        subscriber = b.subscribe_events(accepted['thread_id'])
        self.addCleanup(b.unsubscribe_events, subscriber)
        def replies(msg):
            method = msg.get('method')
            if method == 'initialize':
                return [{'id': 1, 'result': {}}]
            if method == 'thread/start':
                return [{'id': 2, 'result': {'thread': {'id': 'native-thread'}}}]
            if method == 'turn/start':
                return [{'id': 3, 'result': {'turn': {'id': 'turn'}}},
                        {'method': 'item/completed', 'params': {'threadId': 'native-thread', 'item': {
                            'id': 'arbitrary-native-item', 'type': 'userMessage', 'clientId': msg['params']['clientUserMessageId']}}},
                        {'method': 'turn/completed', 'params': {'turn': {'id': 'turn', 'status': 'completed'}}}, None]
            return []
        Process, written = f._scripted_process(replies)
        with patch.object(native, 'codex_binary', return_value='synthetic-codex'), patch.object(b.subprocess, 'Popen', side_effect=lambda *a, **k: Process()):
            b.execute(job)
        self.assertEqual(job['status'], 'completed', job.get('error'))
        params = next(m['params'] for m in written if m.get('method') == 'turn/start')
        self.assertEqual(params['clientUserMessageId'], attachment_client_id(job['id']))
        local = next(i for i in params['input'] if i['type'] == 'localImage')
        self.assertEqual(Path(local['path']).read_bytes(), PNG)
        events = [p for k, p in subscriber.drain(0.1) if k == 'stream' and p.get('attachments')]
        self.assertTrue(events)
        self.assertEqual(events[-1]['id'], job['id'] + ':user')
        self.assertEqual(events[-1]['text'], '')
        self.assertEqual(events[-1]['attachments'], accepted['attachments'])
        # Raw native history is resolved through the persistent asset index, not text/path guessing.
        rows = native._parse_codex_tail_lines([(0, json.dumps({'type': 'event_msg', 'payload': {
            'type': 'user_message', 'message': '', 'client_id': params['clientUserMessageId']}}))], 'native-thread')
        restored = b.asset_store().enrich(accepted['thread_id'], rows)
        self.assertEqual(restored[0]['attachments'], accepted['attachments'])
        self.assertEqual(restored[0]['text'], '')

    def test_capability_requires_start_and_steer_schema_support(self):
        def generated(command, **kwargs):
            root = Path(command[-1]) / 'v2'
            root.mkdir()
            for name in ('TurnStartParams', 'TurnSteerParams'):
                (root / (name + '.json')).write_text(json.dumps({'properties': {
                    'clientUserMessageId': {}} if name in supported else {}}), encoding='utf-8')
        for index, supported in enumerate([{'TurnStartParams'}, {'TurnStartParams', 'TurnSteerParams'}]):
            with patch.object(native.subprocess, 'run', side_effect=generated):
                self.assertEqual(native._has_attachment_client_ids('synthetic', index), len(supported) == 2)
        native._has_attachment_client_ids.cache_clear()

    def test_unsupported_native_version_rejects_before_creating_job(self):
        f = fixture.BridgeTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        b = f.bridge
        b.MULTI = True
        with patch.object(native, 'codex_attachment_ids_available', return_value=False):
            with self.assertRaisesRegex(ValueError, '尚未发送'):
                b.submit(None, {'text': '', 'confirmed': True, 'images': [image()]},
                         {'provider': 'codex', 'root': str(b.ROOT)})
        self.assertFalse(b.STATE['jobs'])

    def test_namespace_does_not_guess_unrelated_receipts(self):
        for value in (None, '', 'a' * 32, 'workanywhere-attachment:../file',
                      'workanywhere-attachment:' + 'x' * 32):
            self.assertIsNone(attachment_message_id(value))
        job = 'a' * 32
        steer = '11111111-2222-3333-4444-555555555555'
        self.assertEqual(attachment_message_id(attachment_client_id(job)), job + ':user')
        self.assertEqual(attachment_message_id(attachment_client_id(steer)), steer)

    def test_rollout_and_incremental_preserve_empty_and_same_caption_images(self):
        ids = ['a' * 32, 'b' * 32, '11111111-2222-3333-4444-555555555555']
        rows = [{'type': 'event_msg', 'payload': {'type': 'user_message',
                 'message': text, 'client_id': attachment_client_id(mid)}}
                for mid, text in zip(ids, ['', 'same caption', 'same caption'])]
        # Unknown clients cannot turn an otherwise empty record into a message.
        rows.append({'type': 'event_msg', 'payload': {'type': 'user_message', 'message': '', 'client_id': 'unrelated'}})
        lines = [json.dumps(row) + '\n' for row in rows]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'rollout.jsonl'
            path.write_text(''.join(lines), encoding='utf-8')
            full = native.codex_rollout(path, 'synthetic-thread')
            tail = native._parse_codex_tail_lines(enumerate(lines), 'synthetic-thread')
        expected = [(ids[0] + ':user', ''), (ids[1] + ':user', 'same caption'), (ids[2], 'same caption')]
        self.assertEqual([(r['id'], r['text']) for r in full], expected)
        self.assertEqual([(r['id'], r['text']) for r in tail], expected)

    def test_local_queue_completed_user_receipts_preserve_repeated_text_and_image_only(self):
        rows = []
        expected = []
        for key, text in [('a', 'same'), ('b', 'same'), ('c', '')]:
            mid = key * 32
            expected.append((mid + ':user', text))
            rows.append({'type': 'response_item', 'payload': {'type': 'message', 'role': 'user',
                         'content': [{'type': 'input_text', 'text': text}]}})
            rows.append({'type': 'event_msg', 'payload': {'type': 'item_completed', 'item': {
                'type': 'UserMessage', 'client_id': attachment_client_id(mid), 'content': [{'type': 'text', 'text': text}]}}})
        lines = [json.dumps(row) + '\n' for row in rows]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'rollout.jsonl'
            path.write_text(''.join(lines))
            full = native.codex_rollout(path, 'original')
            tail = native._parse_codex_tail_lines(enumerate(lines), 'original')
        for messages in (full, tail):
            self.assertEqual([(m['id'], m['text']) for m in messages], expected)

    @staticmethod
    def image_rows(key, caption, count=1):
        prompt = [{'type': 'input_text', 'text': caption}] if caption else []
        original = [{'type': 'text', 'text': caption}] if caption else []
        for number in range(1, count + 1):
            path = f'/tmp/My Files/attachments/{key * 32}/data-{number}.png'
            prompt.extend([{'type': 'input_text', 'text': f'<image name=[Image #{number}] path="{path}">'},
                           {'type': 'input_image', 'image_url': 'data:image/png;base64,AA=='},
                           {'type': 'input_text', 'text': '</image>'}])
            original.append({'type': 'local_image', 'path': path})
        return [{'type': 'response_item', 'payload': {'type': 'message', 'role': 'user', 'content': prompt}},
                {'type': 'event_msg', 'payload': {'type': 'item_completed', 'item': {
                    'type': 'UserMessage', 'client_id': attachment_client_id(key * 32), 'content': original}}}]

    def test_wrapped_codex_images_keep_one_message_per_receipt(self):
        rows = self.image_rows('a', '检查截图', 2) + self.image_rows('b', '检查截图') + self.image_rows('c', '')
        lines = [json.dumps(row) + '\n' for row in rows]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'rollout.jsonl'
            path.write_text(''.join(lines), encoding='utf-8')
            full = native.codex_rollout(path, 'test')
            tail = native._parse_codex_tail_lines(enumerate(lines), 'test')
        for messages in (full, tail):
            self.assertEqual([(m['id'], m['text']) for m in messages], [
                ('a' * 32 + ':user', '检查截图'), ('b' * 32 + ':user', '检查截图'), ('c' * 32 + ':user', '')])

    def test_image_receipt_can_arrive_in_the_next_poll(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'rollout.jsonl'
            path.touch()
            item = {'provider': 'codex', 'native_id': 'test', 'native_path': str(path)}
            state = {}
            native.tail_native(item, state)
            prompt, receipt = self.image_rows('a', '检查截图')
            for row in (prompt, {'type': 'token_usage_record'}, receipt):
                with path.open('a', encoding='utf-8') as out:
                    out.write(json.dumps(row) + '\n')
                messages, reset = native.tail_native(item, state)
                self.assertFalse(reset)
                if row is not receipt:
                    self.assertEqual(messages, [])
                    self.assertNotIn('base64', repr(state))
            self.assertEqual([(m['id'], m['text']) for m in messages], [('a' * 32 + ':user', '检查截图')])

    def test_legacy_image_receipt_and_unbound_cli_prompt(self):
        prompt, _ = self.image_rows('a', '截图')
        event = {'type': 'event_msg', 'payload': {'type': 'user_message', 'message': '截图',
                 'client_id': attachment_client_id('a' * 32)}}
        rows = native._parse_codex_tail_lines(enumerate(map(json.dumps, [prompt, event])), 'test')
        self.assertEqual([(m['id'], m['text']) for m in rows], [('a' * 32 + ':user', '截图')])
        # A CLI message with no Work Anywhere receipt still retains its caption.
        rows = native._parse_codex_tail_lines([(0, json.dumps(prompt))], 'test')
        self.assertEqual([(m['id'], m['text']) for m in rows], [('test:line:0', '截图')])

    def test_literal_image_markup_is_user_text(self):
        literal = '<image name=[Image #1] path="/tmp/demo.png">'
        parts = [{'type': 'input_text', 'text': t} for t in (literal, 'example', '</image>')]
        self.assertEqual(native.codex_user_text(parts), literal + '\nexample\n</image>')
        self.assertEqual(native.codex_user_text(literal), literal)

    def test_sqlite_full_and_incremental_keep_canonical_identity(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(native, 'HOME', Path(folder)):
            path = Path(folder) / '.codex/thread_history_1.sqlite'
            path.parent.mkdir()
            with closing(sqlite3.connect(path)) as db:
                db.execute('CREATE TABLE thread_items(thread_id TEXT, turn_id TEXT, rollout_ordinal INTEGER, item_json TEXT)')
                db.execute('CREATE TABLE thread_turns(thread_id TEXT, turn_id TEXT, rollout_ordinal INTEGER, status TEXT, completed_at INTEGER)')
                db.execute('INSERT INTO thread_turns VALUES (?, ?, 0, ?, NULL)', ('thread', 'turn', 'inProgress'))
                db.commit()
            item = {'provider': 'codex', 'native_id': 'thread', 'id': 'thread'}
            state = {}
            native.tail_native(item, state)
            row = {'id': 'native-unrelated-id', 'type': 'userMessage', 'content': [],
                   'clientId': attachment_client_id('c' * 32)}
            with closing(sqlite3.connect(path)) as db:
                db.execute('INSERT INTO thread_items VALUES (?, ?, 1, ?)', ('thread', 'turn', json.dumps(row)))
                db.commit()
            # WSL/DrvFS can coalesce the create/write timestamps within one tick.
            stamp = path.stat()
            os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000_000))
            full = native._read_history(item)
            tail, reset = native.tail_native(item, state)
            self.assertFalse(reset)
            self.assertEqual([(r['id'], r['text']) for r in full], [('c' * 32 + ':user', '')])
            self.assertEqual([(r['id'], r['text']) for r in tail], [('c' * 32 + ':user', '')])


if __name__ == '__main__':
    unittest.main()
