import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import repair_gemini_login as r


class RepairTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.store = self.home / '.gemini/antigravity-cli'
        self.store.mkdir(parents=True)
        self.source = self.store / r.UNIFIED
        self.source.write_text(json.dumps({'unified': True, 'auth_method': 'consumer',
            'id_token_email': 'fixture@example.com', 'token': {'access_token': 'secret'}}))
        self.source.chmod(0o600)
        self.legacy = self.store / r.LEGACY
        self.original = self.source.read_bytes()

    def probe(self, binary, home):
        return 0 if self.legacy.exists() else 1

    def repair(self, **kwargs):
        return r.repair(self.home, '/fixture/agy', probe=self.probe, **kwargs)

    def test_dry_run_is_read_only_and_apply_keeps_one_credential_file(self):
        self.assertEqual(self.repair()['state'], 'repair_available')
        self.assertFalse(os.path.lexists(self.legacy))
        result = self.repair(apply=True)
        self.assertEqual(result['state'], 'repaired')
        self.assertFalse(result['credentials_copied'])
        self.assertEqual(os.readlink(self.legacy), r.UNIFIED)
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertEqual(self.source.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('secret', json.dumps(result))
        self.assertEqual(self.repair(apply=True)['state'], 'already_repaired')
        # A native refresh that replaces the unified file remains visible.
        updated = self.store / 'new'
        updated.write_bytes(self.original.replace(b'secret', b'refreshed'))
        updated.replace(self.source)
        self.assertEqual(self.legacy.read_bytes(), self.source.read_bytes())

    def test_existing_regular_or_dangling_records_are_never_replaced(self):
        for dangling in (False, True):
            with self.subTest(dangling=dangling):
                if dangling:
                    self.legacy.symlink_to('another-account')
                else:
                    self.legacy.write_text('existing-account')
                with self.assertRaisesRegex(RuntimeError, '不覆盖'):
                    self.repair(apply=True)
                self.assertTrue(os.path.lexists(self.legacy))
                self.legacy.unlink()

    def test_failed_native_verification_removes_only_its_own_link(self):
        with self.assertRaises(RuntimeError):
            r.repair(self.home, '/fixture/agy', apply=True, probe=lambda *args: 1)
        self.assertFalse(os.path.lexists(self.legacy))
        self.assertEqual(self.source.read_bytes(), self.original)
        calls = []
        def timeout(*args):
            calls.append(True)
            if len(calls) == 2:
                raise subprocess.TimeoutExpired('agy', 15)
            return 1
        with self.assertRaises(subprocess.TimeoutExpired):
            r.repair(self.home, '/fixture/agy', apply=True, probe=timeout)
        self.assertFalse(os.path.lexists(self.legacy))

    def test_concurrent_native_login_is_not_removed_on_verification_failure(self):
        def probe(*args):
            if self.legacy.is_symlink():
                self.legacy.unlink()
                self.legacy.write_text('new-native-login')
            return 1
        with self.assertRaises(RuntimeError):
            r.repair(self.home, '/fixture/agy', apply=True, probe=probe)
        self.assertEqual(self.legacy.read_text(), 'new-native-login')

    def test_unsafe_or_non_unified_source_does_not_create_a_link(self):
        self.source.chmod(0o644)
        with self.assertRaises(RuntimeError):
            self.repair(apply=True)
        self.source.chmod(0o600)
        self.source.write_text('{}')
        with self.assertRaises(RuntimeError):
            self.repair(apply=True)
        self.assertFalse(os.path.lexists(self.legacy))

    def test_ready_native_cli_can_still_repair_legacy_account_readers(self):
        result = r.repair(self.home, '/fixture/agy', apply=True, probe=lambda *args: 0)
        self.assertEqual(result['state'], 'repaired')
        self.assertTrue(self.legacy.is_symlink())

    def test_status_probe_never_exposes_native_output(self):
        with patch.object(r.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0)) as run:
            self.assertEqual(r.status('/fixture/agy', self.home), 0)
        self.assertEqual(run.call_args.args[0], ['/fixture/agy', '--log-file', os.devnull, 'login', '--status'])
        self.assertEqual(run.call_args.kwargs['stdout'], subprocess.DEVNULL)
        self.assertEqual(run.call_args.kwargs['stderr'], subprocess.DEVNULL)


if __name__ == '__main__':
    unittest.main()
