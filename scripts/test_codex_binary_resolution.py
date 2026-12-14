"""Executable discovery regression; never launches Codex."""
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/bridge'))
import codex_native


class BinaryTests(unittest.TestCase):
    def test_valid_configured_binary_wins(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / 'codex.exe'
            binary.touch()
            with patch('shutil.which', return_value='other'):
                self.assertEqual(codex_native.resolve_binary(str(binary)), str(binary))

    def test_removed_store_version_uses_current_path(self):
        old = 'C:/Program Files/WindowsApps/OpenAI.Codex_old/app/resources/codex.exe'
        with patch('shutil.which', return_value='current-codex.exe'):
            self.assertEqual(codex_native.resolve_binary(old), 'current-codex.exe')

    def test_version_probe_uses_recovered_store_binary(self):
        old = r'C:\Program Files\WindowsApps\OpenAI.Codex_old\app\resources\codex.exe'
        with patch('shutil.which', return_value='current-codex.exe'), \
                patch.object(codex_native.subprocess, 'run') as run:
            run.return_value.stdout = 'codex-cli test-version'
            run.return_value.stderr = ''
            self.assertEqual(codex_native.codex_version(old), 'codex-cli test-version')
            self.assertEqual(run.call_args.args[0][0], 'current-codex.exe')

    def test_missing_custom_path_is_not_silently_replaced(self):
        with patch('shutil.which', return_value='other'):
            with self.assertRaises(codex_native.CodexRpcError):
                codex_native.resolve_binary('/missing/custom/codex.exe')


if __name__ == '__main__':
    unittest.main()
