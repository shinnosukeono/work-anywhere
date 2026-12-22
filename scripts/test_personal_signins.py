"""Browser sign-ins of a personal copy survive a restart of that copy."""
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/personal'))
from personal_access import Access, SESSION_SECONDS
import test_personal_install as base

SETTINGS = dict(origin='', port=19686)


def sign_in(access):
    return access.redeem(urlsplit(access.issue()).fragment)


class SavedSignIns(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Path(tmp.name) / 'web-sessions.json'

    def test_restart_keeps_sign_in_in_a_private_file(self):
        session = sign_in(Access(SETTINGS, self.store))
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o600)
        again = Access(SETTINGS, self.store)
        self.assertGreater(again.sessions[session], time.monotonic() + SESSION_SECONDS - 60)

    def test_other_address_expiry_and_sign_out_drop_it(self):
        access = Access(SETTINGS, self.store)
        session = sign_in(access)
        self.assertEqual(Access(dict(origin='https://wa.example.test', port=19686), self.store).sessions, {})
        with patch('personal_access.time.time', return_value=time.time() + SESSION_SECONDS + 1):
            self.assertEqual(Access(SETTINGS, self.store).sessions, {})
        with access.lock:
            access.sessions.pop(session)
            access.save()
        self.assertEqual(Access(SETTINGS, self.store).sessions, {})

    def test_unreadable_store_starts_empty(self):
        self.store.write_text('not json')
        self.assertEqual(Access(SETTINGS, self.store).sessions, {})
        self.assertEqual(Access(SETTINGS).sessions, {})


class InstalledCopy(unittest.TestCase):
    # Borrow the harness of the personal install tests without inheriting their test methods.
    setUpClass = base.PersonalInstall.__dict__['setUpClass']
    setUp = base.PersonalInstall.setUp
    stop = base.PersonalInstall.stop
    run_cli = base.PersonalInstall.run_cli
    call = base.PersonalInstall.call
    link = base.PersonalInstall.link
    agent = base.PersonalInstall.agent

    def test_sign_in_survives_stop_and_start(self):
        self.agent('claude')
        link = self.link(self.run_cli(command=['bash', self.package, '--port', str(self.port)]))
        self.call('/login', link.fragment)
        cookie = self.cookie.split(';')[0]
        self.assertEqual(self.call('/api/auth/session', Cookie=cookie)['remembered'], True)
        # Both pages open in English until the browser saves another language.
        for page in (self.call('/login'), self.call('/', Cookie=cookie)):
            self.assertIn(b'<html lang="zh-CN" data-default-language="en">', page)
        self.run_cli('stop')
        self.run_cli('start')
        self.assertEqual(self.call('/api/auth/session', Cookie=cookie)['remembered'], True)
        saved = json.loads((self.data / 'web-sessions.json').read_text())
        self.assertEqual(saved['origin'], self.origin)
        self.call('/api/auth/logout', {}, Cookie=cookie)
        self.run_cli('stop')
        self.run_cli('start')
        self.call('/api/auth/session', Cookie=cookie, status=401)


if __name__ == '__main__':
    unittest.main()
