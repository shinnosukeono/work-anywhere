"""Two personal copies on one system account, one per Claude Code config directory.

CLAUDE_CONFIG_DIR selects the Claude Code account; WORKANYWHERE_DATA selects the copy's own data directory.
"""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/bridge'))
import native_sessions as native
import test_personal_install as base

MAIN_SID = '11111111-1111-4111-8111-111111111111'
LAB_SID = '22222222-2222-4222-8222-222222222222'


def write_session(config, sid, cwd):
    path = config / 'projects/sample' / (sid + '.jsonl')
    path.parent.mkdir(parents=True)
    row = dict(type='user', uuid='message-' + sid[:8], entrypoint='cli', sessionId=sid, cwd=str(cwd),
               timestamp='2026-12-10T08:25:00Z', message=dict(role='user', content='hello ' + sid[:8]))
    path.write_text(json.dumps(row) + '\n')
    os.utime(path, (time.time() - 60, time.time() - 60))


class ClaudeHome(unittest.TestCase):
    def test_discover_follows_claude_config_dir(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(native, 'HOME', Path(tmp)):
            home = Path(tmp)
            write_session(home / '.claude', MAIN_SID, home)
            write_session(home / '.claude-lab', LAB_SID, home)
            env = {k: v for k, v in os.environ.items() if k != 'CLAUDE_CONFIG_DIR'}
            with patch.dict(os.environ, env, clear=True):
                self.assertEqual(native.claude_home(), home / '.claude')
                found = {i['id'] for i in native.discover() if i['provider'] == 'claude'}
                self.assertEqual(found, {MAIN_SID})
            with patch.dict(os.environ, dict(env, CLAUDE_CONFIG_DIR=str(home / '.claude-lab')), clear=True):
                self.assertEqual(native.claude_home(), home / '.claude-lab')
                found = {i['id'] for i in native.discover() if i['provider'] == 'claude'}
                self.assertEqual(found, {LAB_SID})


class TwoCopies(unittest.TestCase):
    # Borrow the harness of the personal install tests without inheriting their test methods.
    setUpClass = base.PersonalInstall.__dict__['setUpClass']
    setUp = base.PersonalInstall.setUp
    stop = base.PersonalInstall.stop
    run_cli = base.PersonalInstall.run_cli
    call = base.PersonalInstall.call
    link = base.PersonalInstall.link

    def fake_claude(self):
        """Resumes only, and records which config directory it was given next to that directory's sessions."""
        binary = self.bin / 'claude'
        binary.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
if '--resume' not in sys.argv:
    sys.exit(1)
sys.stdin.readline()
config = os.environ.get('CLAUDE_CONFIG_DIR') or str(Path.home() / '.claude')
record = dict(argv=sys.argv, config=os.environ.get('CLAUDE_CONFIG_DIR'))
(Path(config) / 'resumed.json').write_text(json.dumps(record))
print(json.dumps({'type': 'result', 'result': 'done', 'is_error': False}), flush=True)
""")
        binary.chmod(0o700)

    def test_two_copies_keep_sessions_apart(self):
        self.fake_claude()
        main_config, lab_config = self.home / '.claude', self.home / '.claude-lab'
        write_session(main_config, MAIN_SID, self.project)
        write_session(lab_config, LAB_SID, self.project)
        lab_data = self.home / '.local/share/workanywhere-lab'
        lab_env = dict(self.env, CLAUDE_CONFIG_DIR=str(lab_config), WORKANYWHERE_DATA=str(lab_data))
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            lab_port = s.getsockname()[1]

        main_link = self.link(self.run_cli(command=['bash', self.package, '--port', str(self.port)]))
        lab = subprocess.run([self.program, 'start', '--port', str(lab_port)], cwd=self.project, env=lab_env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=40)
        self.assertEqual(lab.returncode, 0, lab.stderr.decode())
        self.addCleanup(subprocess.run, [self.program, 'stop'], cwd=self.project, env=lab_env,
                        capture_output=True, timeout=40)
        lab_link = self.link(lab)

        for data in (self.data, lab_data):
            self.assertEqual(data.stat().st_mode & 0o777, 0o700)
            self.assertEqual(json.loads((data / 'settings.json').read_text())['update_feed'], '')

        main_port = self.port
        copies = ((main_port, main_link, MAIN_SID, LAB_SID, main_config),
                  (lab_port, lab_link, LAB_SID, MAIN_SID, lab_config))
        for port, link, own, other, config in copies:
            with self.subTest(config=config.name):
                self.port, self.origin = port, f'http://127.0.0.1:{port}'
                self.call('/login', link.fragment)
                cookie = self.cookie.split(';')[0]
                projects = self.call('/api/codex/projects', Cookie=cookie)['projects']
                threads = {t['id'] for p in projects for t in p['threads']}
                self.assertIn(own, threads)
                self.assertNotIn(other, threads)
                thread = '/api/codex/threads/' + own
                self.call(thread + '?machine=local', Cookie=cookie)
                self.call(thread + '/turns', dict(text='continue', confirmed=True, permission='ask'),
                          Cookie=cookie, status=202)
                marker = config / 'resumed.json'
                for _ in range(70):
                    if marker.exists() and marker.stat().st_size:
                        break
                    time.sleep(.1)
                record = json.loads(marker.read_text())
                self.assertEqual(record['argv'][record['argv'].index('--resume') + 1], own)
                self.assertEqual(record['config'], None if config == main_config else str(lab_config))
        self.port, self.origin = main_port, f'http://127.0.0.1:{main_port}'


if __name__ == '__main__':
    unittest.main()
