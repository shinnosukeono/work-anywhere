"""Regression tests for batch-2 bridge preview, tailing, and SSE snapshot fixes."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'services' / 'bridge')]

import file_preview
import native_sessions


class FilePreviewBatch2Tests(unittest.TestCase):
    def test_sensitive_dotfiles_are_blocked_in_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('.env.json', '.env.yaml', '.env.local.txt', '.npmrc'):
                f = root / name
                f.write_text('SECRET=1\n', encoding='utf-8')
                with self.assertRaises(file_preview.PreviewError) as ctx:
                    file_preview.resolve_scoped_path(name, root, root, allowed_roots=[])
                self.assertEqual(ctx.exception.status, 403, name)

    def test_preview_config_without_roots_key_defaults_to_empty_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            cfg = home / '.config' / 'voice-ide' / 'file-preview-roots.json'
            cfg.parent.mkdir(parents=True, exist_ok=True)
            cfg.write_text(json.dumps({'project_files': []}), encoding='utf-8')
            with patch.object(Path, 'home', return_value=home):
                self.assertEqual(file_preview.configured_preview_roots(), [])


class NativeSessionsBatch2Tests(unittest.TestCase):
    def test_read_new_complete_lines_does_not_skip_partial_line_on_init(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'rollout.jsonl'
            p.write_bytes(b'{"a":1}\n{"b":')
            state = {}
            lines, reset = native_sessions._read_new_complete_lines(p, state)
            self.assertEqual((lines, reset), ([], False))
            self.assertEqual(state['line_count'], 1)
            self.assertEqual(state['offset'], len(b'{"a":1}\n'))
            with p.open('ab') as handle:
                handle.write(b'2}\n')
            lines, reset = native_sessions._read_new_complete_lines(p, state)
            self.assertEqual(reset, False)
            self.assertEqual(lines, [(1, '{"b":2}')])


if __name__ == '__main__':
    unittest.main()
