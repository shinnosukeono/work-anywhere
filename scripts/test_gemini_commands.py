"""Gemini command routing and native receipts; isolated files, no model requests."""
import io
import json
from pathlib import Path
import threading
import subprocess
import sys
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

import test_claude_bridge as fixture

SID = '22222222-2222-4222-8222-222222222222'
TID = '11111111-1111-4111-8111-111111111111'


class Commands(unittest.TestCase):
    def setUp(self):
        fixture.BridgeTests.setUp(self)
        self.b = b = self.bridge
        b.GEMINI = True
        b.CONFIG['gemini'] = 'synthetic-agy'
        self.home = Path(self.tmp.name)
        setting = patch.object(b.native_sessions, 'HOME', self.home)
        setting.start(); self.addCleanup(setting.stop)
        b.STATE['threads'][TID] = {'id': TID, 'native_id': SID, 'native_store': 'cli',
            'title': 'Synthetic conversation', 'provider': 'gemini', 'cwd': str(self.home),
            'updated_at': 1, 'model': 'default', 'resumable': True, 'messages': []}
        self.db = self.home / '.gemini' / b.native_sessions.GEMINI_CLI_STORE / 'conversations' / (SID + '.db')
        self.db.parent.mkdir(parents=True); self.db.write_bytes(b'')

    def submit(self, text='/compact', **extra):
        return self.b.post_turn(TID, {'confirmed': True, 'text': text, **extra})

    def process(self, events):
        return fixture.BridgeTests.command_process(self, events)

    def events(self, *, checkpoint=True, status='SUCCESS', final='', checkpoint_id=SID, result_id=SID):
        return [{'event': 'init', 'conversation_id': SID},
                *([{'event': 'step_update', 'step_update': {'conversation_id': checkpoint_id,
                    'step_type': 'checkpoint', 'step_index': 4, 'state': state}} for state in ['ACTIVE', 'DONE']] if checkpoint else []),
                {'event': 'result', 'result': {'conversation_id': result_id, 'status': status, 'response': final}}]

    def execute(self, accepted, events=None, report=None):
        process, writes = self.process(events or [])
        if report is not None: process.stdout = io.StringIO(report)
        with patch.object(self.b.subprocess, 'Popen', return_value=process) as launch:
            self.b.execute(self.b.STATE['jobs'][accepted['job_id']])
        return self.b.STATE['jobs'][accepted['job_id']], writes, launch

    def test_compact_resumes_original_and_requires_native_checkpoint(self):
        accepted = self.submit()
        job, writes, launch = self.execute(accepted, self.events())
        self.assertEqual(job['status'], 'completed', job.get('error'))
        self.assertEqual(job['compaction']['state'], 'completed')
        self.assertEqual(writes, [{'event': 'user', 'message': {'role': 'user', 'content': '/compact'}}])
        argv = launch.call_args.args[0]
        self.assertEqual(argv[argv.index('--conversation')+1], SID)
        self.assertNotIn('--disable-slash-commands', argv)
        self.assertEqual(job['notes'][0]['role'], 'system')
        self.assertEqual(self.b.STATE['threads'][TID]['native_id'], SID)
        self.assertNotIn(TID, self.b.GEMINI_POOL)

    def test_compact_followup_is_passed_verbatim_and_result_retained(self):
        text = '/compact Now add tests'
        job, writes, _ = self.execute(self.submit(text), self.events(final='Tests added'))
        self.assertEqual(job['status'], 'completed', job.get('error'))
        self.assertEqual(writes[0]['message']['content'], text)
        self.assertEqual(job['reply_snapshot']['text'], 'Tests added')

    def test_real_stdio_process_routing(self):
        child = self.home / 'synthetic_agy.py'
        child.write_text("""import json,sys
args=sys.argv[1:]
sid=args[args.index('--conversation')+1] if '--conversation' in args else None
if '--print' in args:
 assert '--input-format' not in args and args[args.index('--output-format')+1]=='text'
 print('Synthetic native report')
else:
 assert args[args.index('--input-format')+1]=='stream-json'
 msg=json.loads(sys.stdin.readline())
 assert msg['message']['content']=='/compact'
 print(json.dumps({'event':'init','conversation_id':sid}),flush=True)
 print(json.dumps({'event':'step_update','step_update':{'conversation_id':sid,'step_type':'checkpoint','state':'DONE'}}),flush=True)
 print(json.dumps({'event':'result','result':{'conversation_id':sid,'status':'SUCCESS','response':''}}),flush=True)
""")
        native_popen = subprocess.Popen
        for name in ('compact', 'usage'):
            with self.subTest(name=name):
                accepted = self.submit('/'+name)
                children = []
                def launch(command, **kwargs):
                    process = native_popen([sys.executable, str(child), *command[1:]], **kwargs)
                    children.append(process)
                    return process
                with patch.object(self.b.subprocess, 'Popen', side_effect=launch):
                    self.b.execute(self.b.STATE['jobs'][accepted['job_id']])
                job = self.b.STATE['jobs'][accepted['job_id']]
                self.assertEqual(job['status'], 'completed', job.get('error'))
                self.assertFalse(self.b.RUNNING)
                self.assertNotIn(TID, self.b.GEMINI_POOL)
                self.assertTrue(all(stream.closed for process in children for stream in (process.stdin, process.stdout, process.stderr)))

    def test_failed_result_does_not_mark_checkpoint_as_completed(self):
        job, _, _ = self.execute(self.submit(), self.events(status='ERROR'))
        self.assertEqual(job['status'], 'failed')
        self.assertNotEqual(job.get('compaction', {}).get('state'), 'completed')
        self.assertFalse(job.get('notes'))

    def test_no_checkpoint_is_not_reported_as_success(self):
        job, _, _ = self.execute(self.submit(), self.events(checkpoint=False))
        self.assertEqual(job['status'], 'failed')
        self.assertIn('未返回原生压缩完成记录', job['error'])
        self.assertFalse(job.get('notes'))

    def test_foreign_checkpoint_and_result_are_rejected(self):
        for field in ['checkpoint_id', 'result_id']:
            with self.subTest(field=field):
                job, _, _ = self.execute(self.submit(), self.events(**{field: TID}))
                self.assertEqual(job['status'], 'failed')
                self.assertEqual(self.b.STATE['threads'][TID]['native_id'], SID)

    def test_foreign_init_does_not_replace_original_session(self):
        job, _, _ = self.execute(self.submit(), [{'event': 'init', 'conversation_id': TID}])
        self.assertEqual(job['status'], 'failed')
        self.assertEqual(self.b.STATE['threads'][TID]['native_id'], SID)

    def test_missing_history_does_not_start_a_new_conversation(self):
        accepted = self.submit(); self.db.unlink()
        job, _, launch = self.execute(accepted)
        launch.assert_not_called()
        self.assertEqual(job['status'], 'failed')
        self.assertIn('记录缺失', job['error'])
        self.assertTrue(self.b.STATE['threads'][TID]['resumable'])
        self.assertFalse(any('新会话' in m['text'] for m in self.b.STATE['threads'][TID]['messages']))

    def test_retargeted_queue_is_not_executed(self):
        accepted = self.submit(); self.b.STATE['threads'][TID]['native_id'] = TID
        job, _, launch = self.execute(accepted)
        launch.assert_not_called(); self.assertEqual(job['status'], 'failed')

    def test_new_conversation_compact_is_rejected(self):
        self.b.STATE['threads'][TID]['resumable'] = False
        for text in ['/compact']:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, '已有对话'):
                self.submit(text)
        self.assertFalse(self.b.STATE['jobs'])

    def test_query_commands_use_separate_print_processes(self):
        for name, raw in [('usage', '{"response":"Gemini remaining: 90%"}'), ('usage', 'Gemini remaining: 90%')]:
            with self.subTest(name=name):
                job, writes, launch = self.execute(self.submit('/'+name), report=raw)
                self.assertEqual(job['status'], 'completed', job.get('error'))
                argv=launch.call_args.args[0]
                self.assertEqual(argv[argv.index('--print')+1], '/'+name)
                self.assertNotIn('--input-format', argv)
                self.assertEqual(argv[argv.index('--output-format')+1], 'text')
                self.assertNotIn('--dangerously-skip-permissions', argv)
                self.assertEqual(writes, [])
                self.assertEqual(job['notes'][0]['text'], job['reply_snapshot']['text'])

    def test_context_is_rejected_as_an_interactive_only_command(self):
        # Observed agy 1.6.1: --print /context exits 2 before any model turn.
        with self.assertRaisesRegex(ValueError, '终端交互'):
            self.submit('/context')
        self.assertFalse(self.b.STATE['jobs'])
        row=next(row for row in self.b.gemini_commands.catalog(self.b.STATE['threads'][TID])['commands'] if row['name']=='context')
        self.assertTrue(row['disabled'])

    def test_usage_does_not_mark_an_empty_conversation_resumable(self):
        self.b.STATE['threads'][TID]['resumable'] = False
        job, _, launch = self.execute(self.submit('/usage'), report='Remaining: 90%')
        self.assertEqual(job['status'], 'completed')
        self.assertNotIn('--conversation', launch.call_args.args[0])
        self.assertFalse(self.b.STATE['threads'][TID]['resumable'])

    def test_empty_and_failed_query_are_not_successful(self):
        for output in ['', '{"status":"ERROR","error":"unavailable"}']:
            with self.subTest(output=output):
                job, _, _ = self.execute(self.submit('/usage'), report=output)
                self.assertEqual(job['status'], 'failed')

    def test_commands_do_not_steer_an_active_model_turn(self):
        first = self.submit('normal task')
        self.b.STATE['jobs'][first['job_id']]['status'] = 'running'
        with patch.object(self.b, 'steer_running_job') as steer:
            second = self.submit('/compact', mode='steer')
        steer.assert_not_called()
        self.assertEqual(second['status'], 'waiting')
        self.assertEqual(self.b.STATE['jobs'][second['job_id']]['input_text'], '/compact')

    def test_unsupported_arguments_attachments_and_forwarding_are_rejected(self):
        for text, extra in [('/clear', {}), ('/compcat', {}), ('/COMPACT', {}), ('/context explain', {}),
                            ('/usage extra', {}), ('/compact', {'files':[{'name':'fixture'}]})]:
            with self.subTest(text=text), self.assertRaises(ValueError): self.submit(text, **extra)
        with self.b.LOCK, self.assertRaisesRegex(ValueError, '转发'):
            self.b.submit(TID, {'text':'/compact','confirmed':True}, delivery={'id':'a'*32})
        self.assertFalse(self.b.STATE['jobs'])

    def test_queued_edit_cannot_bypass_command_admission(self):
        job = self.submit()
        with self.assertRaisesRegex(Exception, '不能编辑'):
            self.b.edit_waiting_job(job['job_id'])
        normal = self.submit('ordinary', mode='queue')
        original = self.b.edit_waiting_job(normal['job_id'])
        self.assertEqual(original['text'], 'ordinary')
        with self.assertRaisesRegex(Exception, '单独发送'):
            self.b.edit_waiting_job(normal['job_id'], {'thread_id':TID, 'text':'/compact', 'version':original['version']})

    def test_catalog_and_query_result_survive_actual_http_read(self):
        job, _, _ = self.execute(self.submit('/usage'), report='Gemini remaining: 90%')
        server=ThreadingHTTPServer(('127.0.0.1',0),self.b.Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        def read(query):
            req=urllib.request.Request('http://127.0.0.1:%s/threads/%s?%s'%(server.server_port,TID,query),
                headers={'X-Voiceide-Bridge-Token':'test-token'})
            with urllib.request.urlopen(req,timeout=5) as response:return json.load(response)
        catalog=read('commands=1')['native_commands']
        self.assertEqual([c['name'] for c in catalog['commands']],['compact','context','usage'])
        self.b.STATE['threads'][TID]['native_path']=str(self.db)
        with patch.object(self.b.native_sessions,'history',return_value=[{'id':'native','role':'user','text':'previous'}]):
            history=read('limit=20')
        self.assertTrue(any(m['text']=='Gemini remaining: 90%' for m in history['messages']))


if __name__ == '__main__': unittest.main()
