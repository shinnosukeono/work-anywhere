"""API -> relay -> multi-provider bridge file access; synthetic files, no workers/models."""
import copy
import json
from pathlib import Path
import sys
import unittest
from urllib.parse import urlencode
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_attachment_http as stack_fixture
from test_attachment_store import PNG


class LinuxFileAccessUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.stack = stack_fixture.AttachmentHTTPTests()
        self.stack.setUp()
        self.addCleanup(self.stack.doCleanups)
        self.home = patch('file_preview.Path.home', return_value=self.stack.root)
        self.home.start()
        self.addCleanup(self.home.stop)
        self.cwd = self.stack.root / 'archive' / 'old-project'
        self.cwd.mkdir(parents=True)
        self.figures = self.stack.root / 'live-project' / 'docs' / 'figures'
        self.figures.mkdir(parents=True)
        thread = self.stack.b.STATE['threads'][self.stack.thread]
        thread.update(cwd=str(self.cwd), provider='codex', imported=True)
        self.jobs_before = copy.deepcopy(self.stack.b.STATE['jobs'])
        self.config = self.stack.root / '.config' / 'voice-ide' / 'file-preview-roots.json'
        self.config.parent.mkdir(parents=True)

    def get(self, kind, path, *, thread=None, machine='host/device'):
        base = '/api/codex/threads/' + (thread or self.stack.thread)
        return self.stack.call(base + '/' + kind + '?' + urlencode({'machine': machine, 'path': str(path)}))

    def grant(self, roots):
        self.config.write_text(json.dumps({'roots': [str(root) for root in roots]}), encoding='utf-8')

    def tearDown(self):
        self.assertEqual(self.stack.b.STATE['jobs'], self.jobs_before, 'File reads must preserve queued work')

    def test_svg_original_download_and_preview_type_have_independent_scope(self):
        svg = self.figures / '图 with spaces.svg'
        original = '<svg xmlns="http://www.w3.org/2000/svg"><text>合成图</text></svg>'.encode()
        svg.write_bytes(original)
        for kind in ('file', 'download', 'image'):
            self.assertEqual(self.get(kind, svg)[0], 403, kind)
        self.grant([self.figures])
        status, raw, headers = self.get('download', svg)
        self.assertEqual(status, 200)
        self.assertEqual(raw, original)
        self.assertEqual(headers['Content-Type'], 'application/octet-stream')
        self.assertTrue(headers['Content-Disposition'].startswith("attachment; filename*=UTF-8''"))
        self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
        for kind in ('file', 'image'):
            status, raw, _ = self.get(kind, svg)
            self.assertEqual(status, 415, raw)
            self.assertIn('不支持', json.loads(raw)['error'])
            self.assertNotIn(b'<svg', raw, 'Never serve active SVG as same-origin markup')
        self.assertEqual(self.get('download', svg, thread='99999999-9999-4999-8999-999999999999')[0], 404)
        self.assertEqual(self.get('download', svg, machine='missing')[0], 404)
        self.grant([])
        self.assertEqual(self.get('download', svg)[0], 403)

    def test_granted_raster_pdf_and_private_paths_preserve_bytes_and_boundaries(self):
        self.grant([self.figures])
        for name, raw, kind, mime in [('image.png', PNG, 'image', 'image/png'),
                                      ('notes.pdf', b'%PDF-1.4\nsynthetic\n%%EOF', 'pdf', 'application/pdf')]:
            target = self.figures / name
            target.write_bytes(raw)
            status, body, headers = self.get(kind, target)
            self.assertEqual(status, 200, body)
            self.assertEqual(body, raw)
            self.assertEqual(headers['Content-Type'], mime)
        private = self.figures / '.ssh' / 'secret.txt'
        private.parent.mkdir()
        private.write_text('private synthetic')
        self.assertEqual(self.get('download', private)[0], 403)
        outside = self.figures.parent / 'outside.txt'
        outside.write_text('outside synthetic')
        self.assertEqual(self.get('download', outside)[0], 403)
        self.assertEqual(self.get('download', '../live-project/docs/figures/image.png')[0], 404)
        status, raw, _ = self.get('download', self.figures / 'absent.svg')
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(raw)['code'], 'file_not_found')


if __name__ == '__main__':
    unittest.main()
