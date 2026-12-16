"""Exercise the native scan against two isolated Antigravity stores."""
from contextlib import closing
import json
import copy
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/bridge'))
import gemini_links as links
import session_policy
import native_sessions as native


class Links(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name).resolve()
        override = patch.object(native, 'HOME', self.home)
        override.start()
        self.addCleanup(override.stop)
        self.sid = str(uuid.uuid4())
        self.cli = self.home / '.gemini' / links.CLI
        self.editor = self.home / '.gemini' / links.EDITOR
        self.name = Path('conversations') / (self.sid + '.db')
        self.brain = Path('brain') / self.sid
        for store in [self.cli, self.editor]:
            (store / 'conversations').mkdir(parents=True)
            self.sql(store, 'CREATE TABLE conversation_summaries (conversation_id, title, app_data_dir, status, '
                     'not_fully_idle, nesting_depth, parent_conversation_id, workspace_uris, last_modified_time)')
        self.add(self.cli, links.CLI)
        (self.cli / self.brain).mkdir(parents=True)
        with closing(sqlite3.connect(self.cli / self.name)) as db:
            db.execute('CREATE TABLE trajectory_meta (source INTEGER)')
            db.execute('CREATE TABLE gen_metadata (idx INTEGER, data BLOB)')
            db.execute('INSERT INTO trajectory_meta VALUES (17)')
            db.commit()

    def sql(self, store, text, args=()):
        with closing(sqlite3.connect(store / 'conversation_summaries.db')) as db:
            db.execute(text, args)
            db.commit()

    def add(self, store, owner, status='CASCADE_RUN_STATUS_IDLE'):
        self.sql(store, 'INSERT INTO conversation_summaries VALUES (?,?,?,?,?,?,?,?,?)',
                 (self.sid, 'fixture', owner, status, 0, 0, '', json.dumps([self.home.as_uri()]), time.time()))

    def scan(self):
        rows = native.gemini_discover()
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_legacy_links_guard_the_same_cli_file_on_refresh(self):
        for path in (self.name, self.brain):
            (self.editor / path).parent.mkdir(parents=True, exist_ok=True)
            (self.editor / path).symlink_to(self.cli / path)
            self.assertTrue((self.cli / path).samefile(self.editor / path))
        self.add(self.editor, links.EDITOR, 'CASCADE_RUN_STATUS_RUNNING')
        row = self.scan()
        self.assertEqual(row['gemini_origin'], 'cli')
        self.assertFalse(row['desktop_only'])
        self.assertEqual(row['native_path'], str(self.cli / self.name))
        self.assertTrue(row['external_active'])
        with self.assertRaisesRegex(RuntimeError, '编辑器正在使用'):
            links.check_editor_idle(self.home, self.sid)
        self.sql(self.editor, "UPDATE conversation_summaries SET status='CASCADE_RUN_STATUS_IDLE'")
        self.assertFalse(self.scan()['external_active'])
        links.check_editor_idle(self.home, self.sid)

    def test_refresh_never_links_cli_into_the_editor_store(self):
        from test_claude_bridge import BridgeTests
        case = BridgeTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        bridge = case.bridge
        bridge.MULTI = bridge.GEMINI = True
        bridge.CONFIG['gemini_editor_sync'] = True
        with patch.object(native, 'discover', return_value=[]):
            bridge.refresh_native()
            bridge.refresh_native()
        self.assertIn(self.sid, bridge.STATE['threads'])
        for path in (self.name, self.brain):
            self.assertFalse((self.editor / path).is_symlink())
            self.assertFalse((self.editor / path).exists())

    def test_plugin_metadata_without_generation_table(self):
        self.add(self.editor, links.EDITOR)
        self.sql(self.cli, 'DELETE FROM conversation_summaries')
        with closing(sqlite3.connect(self.editor / self.name)) as db:
            db.execute('CREATE TABLE trajectory_meta (source INTEGER)')
            db.execute('INSERT INTO trajectory_meta VALUES (22)')
            db.commit()
        self.assertEqual(links.origin(self.editor / self.name), 'plugin')
        rows=native.gemini_discover()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['gemini_origin'],'plugin')
        self.assertTrue(rows[0]['desktop_only'])
        self.assertFalse(rows[0]['resumable'])
        self.assertEqual(links.origin(self.home / 'missing.db', 22), 'plugin')

    def test_windows_and_standalone_retain_plugins_and_hold_legacy_pending_jobs(self):
        import gemini_provider
        import gemini_standalone_bridge
        row = self.scan()
        for module, cls in [(gemini_provider, gemini_provider.GeminiProvider),
                            (gemini_standalone_bridge, gemini_standalone_bridge.GeminiBridge)]:
            path = self.home / (module.__name__ + '.json')
            old = dict(row, imported=True, gemini_origin='plugin', workspace_less=False)
            path.write_text(json.dumps({'threads': {self.sid: old},
                                        'jobs': {'j': {'thread_id': self.sid, 'status': 'waiting'}}}))
            cli = dict(row, id='allowed', native_id='allowed', workspace_less=False)
            other = dict(old, id='other', native_id='other')
            with patch.object(module, 'STATE_FILE', path), patch.object(gemini_provider, 'is_ready', return_value=True):
                obj = cls()
                self.assertIn(self.sid, obj.state['threads'])
                self.assertIsNone(obj._claim_job())
                with patch.object(obj, '_discover_native', return_value=[old, other, cli]):
                    obj.refresh_native()
                    obj.refresh_native()
                self.assertEqual(set(obj.state['threads']), {self.sid,'other','allowed'})
                saved = json.loads(path.read_text())
                self.assertNotIn('excluded_jobs', saved)
                self.assertNotIn('excluded_threads', saved)
                self.assertIn(self.sid, saved['threads'])
                self.assertEqual(saved['jobs']['j']['status'],'recovery_pending')
                self.assertIsNone(cls()._claim_job())

    def test_upgrade_retains_archived_plugin_and_queue_without_guessing_mapping(self):
        path = self.editor / self.name
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE trajectory_meta (source INTEGER)')
            db.execute('INSERT INTO trajectory_meta VALUES (22)')
        before = path.read_bytes()
        state = {'threads': {}, 'jobs': {},
                 'excluded_threads': {'old': {'id': 'old', 'provider': 'gemini', 'imported': True,
                                              'native_path': str(path), 'desktop_only': True, 'messages': ['old content']}},
                 'excluded_jobs': {'job': {'thread_id': 'old', 'status': 'waiting', 'input_text': 'queued'}}}
        expected = copy.deepcopy(state)
        expected['source_retention_version'] = 1
        self.assertEqual(session_policy.select_native(state)[1], set())
        self.assertEqual(state, expected)
        self.assertEqual(session_policy.select_native(state)[1], set())
        self.assertEqual(path.read_bytes(), before)

    def test_source_from_first_generation_even_after_switching(self):
        path = self.editor / self.name
        for name, origin in [('VSCODE','plugin'), ('GEMINI_APP','desktop'), ('CLI','cli')]:
            with closing(sqlite3.connect(path)) as db:
                db.execute('CREATE TABLE gen_metadata (idx INTEGER, data BLOB)')
                db.executemany('INSERT INTO gen_metadata VALUES (?,?)',
                               [(1,b'CORTEX_TRAJECTORY_SOURCE_CLI'), (0,b'CORTEX_TRAJECTORY_SOURCE_'+name.encode())])
                db.commit()
            self.assertEqual(links.origin(path), origin)
            path.unlink()


if __name__ == '__main__':
    unittest.main()
