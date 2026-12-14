"""Exercise the native scan against two isolated Antigravity stores."""
from contextlib import closing
import json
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

    def test_auto_discovery_same_files_and_origin_on_refresh(self):
        for _ in range(2):
            self.assertTrue(links.expose(self.home, self.scan()))
        for path in (self.name, self.brain):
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

    def test_cli_summary_mirrored_before_first_link(self):
        self.add(self.editor, links.CLI)
        self.assertTrue(links.expose(self.home, self.scan()))
        self.assertEqual(self.scan()['gemini_origin'], 'cli')

    def test_never_replace_existing_database_or_incomplete_editor_record(self):
        db = self.editor / self.name
        db.write_bytes(b'other conversation')
        self.assertFalse(links.expose(self.home, self.scan()))
        self.assertEqual(db.read_bytes(), b'other conversation')
        db.unlink()
        self.add(self.editor, links.EDITOR)
        self.assertFalse(links.expose(self.home, self.scan()))
        self.assertFalse((self.editor / self.brain).exists())

    def test_skip_busy_or_changed_since_scan_and_invalid_ids(self):
        row = self.scan()
        self.sql(self.cli, 'UPDATE conversation_summaries SET not_fully_idle=1')
        self.assertFalse(links.expose(self.home, row))
        self.sql(self.cli, 'UPDATE conversation_summaries SET not_fully_idle=0')
        self.assertFalse(links.expose(self.home, dict(row, native_id='../escape')))
        self.assertFalse(links.expose(self.home, dict(row, external_active=True)))
        self.assertFalse((self.editor / self.name).exists())

    def test_unwritable_db_link_rolls_back_created_history_link(self):
        create = Path.symlink_to
        def conflict(path, src, **kwargs):
            if path.suffix == '.db':
                raise FileExistsError()
            create(path, src, **kwargs)
        with patch.object(Path, 'symlink_to', conflict):
            self.assertFalse(links.expose(self.home, self.scan()))
        self.assertFalse((self.editor / self.brain).is_symlink())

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
