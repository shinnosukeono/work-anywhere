"""A second personal copy (another Claude Code account) appears as one more machine on the first copy's page."""
import http.client
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_personal_install as base
import test_config_dirs as dirs
from test_config_dirs import LAB_SID, MAIN_SID, write_session

PEER_HEADER = 'X-WorkAnywhere-Peer'


def threads(catalog):
    return {t['id'] for p in catalog['projects'] for t in p['threads']}


class PeerMachine(unittest.TestCase):
    # Borrow the harness of the personal install tests without inheriting their test methods.
    setUpClass = base.PersonalInstall.__dict__['setUpClass']
    setUp = base.PersonalInstall.setUp
    stop = base.PersonalInstall.stop
    run_cli = base.PersonalInstall.run_cli
    call = base.PersonalInstall.call
    link = base.PersonalInstall.link
    fake_claude = dirs.TwoCopies.fake_claude

    def lab_request(self, port, path, token):
        connection = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
        try:
            connection.request('GET', path, headers={PEER_HEADER: token})
            return connection.getresponse().status
        finally:
            connection.close()

    def test_lab_copy_is_a_second_machine(self):
        self.fake_claude()
        main_config, lab_config = self.home / '.claude', self.home / '.claude-lab'
        write_session(main_config, MAIN_SID, self.project)
        write_session(lab_config, LAB_SID, self.project)
        lab_data = self.home / '.local/share/workanywhere-lab'
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            lab_port = s.getsockname()[1]
        lab_env = dict(self.env, CLAUDE_CONFIG_DIR=str(lab_config), WORKANYWHERE_DATA=str(lab_data))
        self.env = dict(self.env, WORKANYWHERE_LABEL='Main plan',
                        WORKANYWHERE_PEERS=json.dumps([{'id': 'lab', 'label': 'Lab plan', 'data': str(lab_data)}]))

        self.call('/login', self.link(self.run_cli(command=['bash', self.package, '--port', str(self.port)])).fragment)
        cookie = self.cookie.split(';')[0]
        self.call('/api/codex/projects?machine=lab', Cookie=cookie, status=502)  # the lab copy is not running yet

        lab = subprocess.run([self.program, 'start', '--port', str(lab_port)], cwd=self.project, env=lab_env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=40)
        self.assertEqual(lab.returncode, 0, lab.stderr.decode())
        self.addCleanup(subprocess.run, [self.program, 'stop'], cwd=self.project, env=lab_env,
                        capture_output=True, timeout=40)
        self.assertEqual((lab_data / 'peer-token').stat().st_mode & 0o777, 0o600)

        machines = [{'id': 'local', 'label': 'Main plan'}, {'id': 'lab', 'label': 'Lab plan'}]
        local = self.call('/api/codex/projects', Cookie=cookie)
        self.assertEqual((local['machine'], local['machines']), ('local', machines))
        self.assertIn(MAIN_SID, threads(local))
        self.assertNotIn(LAB_SID, threads(local))
        remote = self.call('/api/codex/projects?machine=lab', Cookie=cookie)
        self.assertEqual((remote['machine'], remote['machines']), ('lab', machines))
        self.assertIn(LAB_SID, threads(remote))
        self.assertNotIn(MAIN_SID, threads(remote))

        # A reply on the lab machine runs with the lab account.
        thread = '/api/codex/threads/' + LAB_SID
        self.call(thread + '?machine=lab', Cookie=cookie)
        self.call(thread + '/turns?machine=lab', dict(text='continue', confirmed=True, permission='ask'),
                  Cookie=cookie, status=202)
        marker = lab_config / 'resumed.json'
        for _ in range(70):
            if marker.exists() and marker.stat().st_size:
                break
            time.sleep(.1)
        record = json.loads(marker.read_text())
        self.assertEqual(record['argv'][record['argv'].index('--resume') + 1], LAB_SID)
        self.assertEqual(record['config'], str(lab_config))
        self.assertFalse((main_config / 'resumed.json').exists())

        # Live updates of a lab session stream through this copy.
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        connection.request('GET', '/api/codex/events?thread=' + LAB_SID + '&machine=lab', headers={'Cookie': cookie})
        response = connection.getresponse()
        self.assertEqual((response.status, response.getheader('Content-Type')), (200, 'text/event-stream'))
        self.assertIn(b'event: ready', response.read1(4096))
        connection.close()

        # The lab copy takes peer requests only with its current token, and only for session routes.
        token = (lab_data / 'peer-token').read_text()
        self.assertEqual(self.lab_request(lab_port, '/api/codex/projects', 'wrong'), 401)
        self.assertEqual(self.lab_request(lab_port, '/api/preferences', token), 401)
        self.call('/api/codex/projects?machine=nope', Cookie=cookie, status=404)


if __name__ == '__main__':
    unittest.main()
