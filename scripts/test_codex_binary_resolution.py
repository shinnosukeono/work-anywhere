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

    def test_missing_custom_path_is_not_silently_replaced(self):
        with patch('shutil.which', return_value='other'):
            with self.assertRaises(codex_native.CodexRpcError):
                codex_native.resolve_binary('/missing/custom/codex.exe')


if __name__ == '__main__':
    unittest.main()
