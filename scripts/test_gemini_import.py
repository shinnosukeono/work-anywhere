from contextlib import closing
import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services/bridge'))
spec = importlib.util.spec_from_file_location('gemini_import_test', ROOT / 'services/bridge/gemini_import.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
SOURCE = '11111111-1111-4111-8111-111111111111'
FORK = '22222222-2222-4222-8222-222222222222'


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.source = self.home / '.gemini/antigravity'
        self.target = self.home / '.gemini/antigravity-cli'
        (self.source / 'conversations').mkdir(parents=True)
        self.target.mkdir()
        schema = 'CREATE TABLE conversation_summaries (conversation_id TEXT PRIMARY KEY, status TEXT, not_fully_idle INTEGER, app_data_dir TEXT, step_count INTEGER)'
        for base in (self.source, self.target):
            with closing(sqlite3.connect(base / 'conversation_summaries.db')) as db, db:
                db.execute(schema)
                if base == self.source:
                    db.execute('INSERT INTO conversation_summaries VALUES (?,?,?,?,?)', (SOURCE, 'CASCADE_RUN_STATUS_IDLE', 0, 'antigravity', 2))
        self.dbpath = self.source / 'conversations' / (SOURCE + '.db')
        self.db = sqlite3.connect(self.dbpath)
        self.addCleanup(self.db.close)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA wal_autocheckpoint=0')
        for table in ('steps', 'gen_metadata', 'executor_metadata'):
            self.db.execute('CREATE TABLE ' + table + ' (idx INTEGER PRIMARY KEY, data BLOB)')
            self.db.executemany('INSERT INTO ' + table + ' VALUES (?,?)', [(0, b'original user and tool arguments'), (1, b'full native context\x00\xff')])
        self.db.execute('UPDATE gen_metadata SET data=? WHERE idx=0', (b'CORTEX_TRAJECTORY_SOURCE_GEMINI_APP',))
        self.db.execute('CREATE TABLE trajectory_metadata_blob (id TEXT, data BLOB)')
        self.db.commit()  # committed pages stay in WAL while this connection is open
        logs = self.source / 'brain' / SOURCE / '.system_generated/logs'
        logs.mkdir(parents=True)
        (logs / 'transcript.jsonl').write_text('{"step_index":0,"type":"USER_INPUT","content":"history"}\n')
        (logs / 'transcript_full.jsonl').write_text('full original tool log')
        (self.target / 'antigravity-oauth-token').write_text('test credential')
        self.item = {'native_id': SOURCE, 'native_path': str(self.dbpath), 'cwd': str(self.home), 'desktop_only': True}
        self.calls = []
        owner = self
        class FakeACP:
            def __init__(self, binary, root, cwd, check, on_process):
                self.store = root / module.CLI_STORE
                owner.stage = root
                owner.assertEqual((self.store / 'antigravity-oauth-token').stat().st_mode & 0o777, 0o600)
            def call(self, method, params):
                owner.calls.append(method)
                if method == 'initialize':
                    return {'agentCapabilities': {'sessionCapabilities': {'fork': {}}}}
                owner.assertEqual(params['sessionId'], SOURCE)
                shutil.copy2(self.store / 'conversations' / (SOURCE + '.db'), self.store / 'conversations' / (FORK + '.db'))
                with closing(sqlite3.connect(self.store / 'conversation_summaries.db')) as db, db:
                    db.execute('INSERT INTO conversation_summaries VALUES (?,?,?,?,?)', (FORK, 'CASCADE_RUN_STATUS_IDLE', 0, module.CLI_STORE, 2))
                return {'sessionId': FORK}
            def close(self):
                pass
        self.fake = FakeACP

    def test_stale_plugin_import_is_rejected_before_acp(self):
        self.db.execute('UPDATE gen_metadata SET data=? WHERE idx=0', (b'CORTEX_TRAJECTORY_SOURCE_VSCODE',))
        self.db.commit()
        with patch.object(module, 'ACP') as acp, self.assertRaisesRegex(RuntimeError, 'VS Code'):
            with module.prepare('agy', self.item, self.home, 'web-id'):
                self.fail()
        acp.assert_not_called()

    def test_wal_context_and_tool_history_survive_import_without_changing_source(self):
        original = self.db.execute('SELECT * FROM steps').fetchall()
        with patch.object(module, 'ACP', self.fake), module.prepare('agy', self.item, self.home, 'web-id') as prepared:
            self.assertEqual(prepared.steps, 2)
            self.assertFalse((prepared.store / 'antigravity-oauth-token').exists())
            result = prepared.publish(self.target)
            self.assertEqual(result['native_id'], FORK)
            self.assertEqual(module.compare_steps(self.dbpath, Path(result['native_path'])), 2)
        self.assertFalse(self.stage.exists(), 'temporary native records and credentials are removed')
        self.assertEqual(self.db.execute('SELECT * FROM steps').fetchall(), original)
        self.assertEqual(self.calls, ['initialize', 'session/fork'], 'import never submits a model prompt')
        archive = self.target / 'brain' / FORK / module.ARCHIVE
        self.assertEqual((archive / 'transcript_full.jsonl').read_text(), 'full original tool log')
        self.assertEqual(json.loads((archive / 'manifest.json').read_text())['web_thread_id'], 'web-id')

    def test_publish_does_not_overwrite_an_existing_conversation(self):
        with patch.object(module, 'ACP', self.fake), module.prepare('agy', self.item, self.home, 'web-id') as prepared:
            target = self.target / 'conversations' / (FORK + '.db')
            target.parent.mkdir()
            target.write_bytes(b'keep this conversation')
            with self.assertRaisesRegex(RuntimeError, '未覆盖'):
                prepared.publish(self.target)
            self.assertEqual(target.read_bytes(), b'keep this conversation')

    def test_failed_index_commit_rolls_back_only_the_new_conversation(self):
        with patch.object(module, 'ACP', self.fake), module.prepare('agy', self.item, self.home, 'web-id') as prepared:
            with closing(sqlite3.connect(self.target / 'conversation_summaries.db')) as db, db:
                db.execute('INSERT INTO conversation_summaries VALUES (?,?,?,?,?)', (FORK, 'keep', 0, '', 99))
            with self.assertRaises(sqlite3.IntegrityError):
                prepared.publish(self.target)
            self.assertFalse((self.target / 'brain' / FORK).exists())
            self.assertFalse((self.target / 'conversations' / (FORK + '.db')).exists())
            with closing(sqlite3.connect(self.target / 'conversation_summaries.db')) as db, db:
                self.assertEqual(db.execute('SELECT status FROM conversation_summaries WHERE conversation_id=?', (FORK,)).fetchone()[0], 'keep')

    def test_stopped_running_or_missing_source_never_starts_acp(self):
        with patch.object(module, 'ACP') as acp:
            for item, cancelled in [({**self.item, 'external_active': True}, False), (self.item, True),
                                    ({**self.item, 'native_path': '/wrong/path'}, False)]:
                with self.assertRaises(RuntimeError):
                    with module.prepare('agy', item, self.home, 'web-id', cancelled=lambda: cancelled):
                        self.fail('must not import')
            acp.assert_not_called()
        self.assertEqual(list(self.target.glob('.workanywhere-import-*')), [])

    def test_changed_or_incomplete_native_context_is_rejected(self):
        other = self.home / 'incomplete.db'
        module.backup_db(self.dbpath, other, lambda: None)
        with closing(sqlite3.connect(other)) as db, db:
            db.execute('DELETE FROM gen_metadata WHERE idx=1')
        with self.assertRaisesRegex(RuntimeError, '不完整'):
            module.compare_steps(self.dbpath, other)


if __name__ == '__main__':
    unittest.main()
