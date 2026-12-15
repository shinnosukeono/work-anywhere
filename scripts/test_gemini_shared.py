"""Editor handoff tests with an isolated SQLite store, no network or live credentials."""
from contextlib import closing
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/bridge'))
import gemini_shared as shared


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux bridge')
class EditorSession(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.sid = str(uuid.uuid4())
        self.store, self.db = shared.paths(self.home, self.sid)
        self.db.parent.mkdir(parents=True)
        (self.store / 'brain' / self.sid).mkdir(parents=True)
        cli = self.store.parent / 'antigravity-cli'
        cli.mkdir()
        (cli / 'antigravity-oauth-token').write_text('test-only')
        self.index = sqlite3.connect(self.store / 'conversation_summaries.db')
        self.addCleanup(self.index.close)
        self.index.execute('CREATE TABLE conversation_summaries (conversation_id, status, not_fully_idle, workspace_uris, last_modified_time, nesting_depth)')
        self.index.execute('INSERT INTO conversation_summaries VALUES (?, ?, 0, ?, 1, 0)',
                           (self.sid, 'CASCADE_RUN_STATUS_IDLE', json.dumps([self.home.as_uri()])))
        self.index.commit()
        self.conn = sqlite3.connect(self.db)
        self.addCleanup(self.conn.close)
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute('CREATE TABLE gen_metadata (idx INTEGER, data BLOB)')
        self.conn.execute('INSERT INTO gen_metadata VALUES (0, ?)', (b'CORTEX_TRAJECTORY_SOURCE_GEMINI_APP',))
        self.conn.execute('CREATE TABLE steps (id)')
        self.conn.execute('INSERT INTO steps VALUES (1)')
        self.conn.commit()

    def test_saved_command_cannot_open_a_plugin_session(self):
        self.conn.execute('UPDATE gen_metadata SET data=?', (b'CORTEX_TRAJECTORY_SOURCE_VSCODE',))
        self.conn.commit()
        with patch.object(shared.subprocess, 'Popen') as launch, self.assertRaisesRegex(RuntimeError, 'VS Code'):
            shared.turn('agy', self.home, self.sid, self.home, 'hello', 'default', print)
        launch.assert_not_called()

    def test_live_data_and_backup_include_wal_and_lease_released(self):
        with shared.view(self.home, self.sid, self.home) as (root, version, before):
            self.assertEqual(version, 1)
            self.assertEqual(before, shared.revision(self.db))
            db = root / 'antigravity/conversations' / self.db.name
            self.assertTrue(db.samefile(self.db))
            with closing(sqlite3.connect(db)) as writer:
                writer.execute('INSERT INTO steps VALUES (2)')
                writer.commit()
            self.assertEqual(self.conn.execute('SELECT * FROM steps').fetchall(), [(1,), (2,)])
            with self.assertRaisesRegex(RuntimeError, '另一个'):
                with shared.lease(self.home, self.sid):
                    self.fail()
        self.assertFalse(root.exists())
        with shared.lease(self.home, self.sid) as state, closing(shared.read_db(state/'before-turn.db')) as old:
            self.assertEqual(old.execute('SELECT * FROM steps').fetchall(), [(1,)])

    def test_reject_missing_active_wrong_project(self):
        with self.assertRaises(RuntimeError):
            shared.paths(self.home, '../other')
        with self.assertRaisesRegex(RuntimeError, '目录'):
            shared.idle(self.store, self.sid, self.home.parent)
        self.index.execute('UPDATE conversation_summaries SET not_fully_idle=1')
        self.index.commit()
        with self.assertRaisesRegex(RuntimeError, '运行'):
            shared.idle(self.store, self.sid, self.home)
        with self.assertRaisesRegex(RuntimeError, '不明'):
            shared.idle(self.store, str(uuid.uuid4()), self.home)

    def test_wrong_id_busy_or_changed_before_send_never_prompt(self):
        for change in ('wrong', 'busy', 'changed', 'ok'):
            calls = []
            def fake(proc, n, method, params, on_text=None):
                calls.append(method)
                if method == 'session/load':
                    if change == 'busy':
                        self.index.execute('UPDATE conversation_summaries SET not_fully_idle=1')
                        self.index.commit()
                    if change == 'changed':
                        self.conn.execute('INSERT INTO steps VALUES (3)')
                        self.conn.commit()
                    return {'sessionId': 'other' if change == 'wrong' else self.sid}
                if method == 'session/prompt':
                    self.assertEqual(params['sessionId'], self.sid)
                    return {'stopReason': 'end_turn'}
            self.index.execute('UPDATE conversation_summaries SET not_fully_idle=0')
            self.index.commit()
            with patch.object(shared, 'rpc', side_effect=fake), patch.object(shared.subprocess, 'Popen'):
                args = ('agy', self.home, self.sid, self.home, 'hello', 'default', print)
                if change == 'ok':
                    shared.turn(*args)
                    self.assertEqual(calls, ['initialize','session/load','session/prompt'])
                else:
                    with self.assertRaises(RuntimeError):
                        shared.turn(*args)
                    self.assertEqual(calls, ['initialize','session/load'])

    def test_replayed_history_not_emitted_and_permission_not_auto_approved(self):
        proc = type('Proc', (), {'stdin': io.StringIO(), 'stdout': io.StringIO()})()
        for msg in [{'id':7,'method':'session/request_permission'},
                    {'method':'session/update','params':{'sessionId':self.sid,'update':{
                        'sessionUpdate':'agent_message_chunk','content':{'text':'history'}}}},
                    {'id':1,'result':{'sessionId':self.sid}}]:
            print(json.dumps(msg),file=proc.stdout)
        proc.stdout.seek(0)
        self.assertEqual(shared.rpc(proc,1,'session/load',{'sessionId':self.sid})['sessionId'],self.sid)
        self.assertEqual(json.loads(proc.stdin.getvalue().splitlines()[-1])['result']['outcome']['outcome'],'cancelled')


if __name__ == '__main__':
    unittest.main()
