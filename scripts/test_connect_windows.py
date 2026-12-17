"""Portable Windows Connect regression tests, with optional native PowerShell parsing."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from build_connect import SOURCE, dependencies, windows_installer
sys.path[:0] = [str(SOURCE), str(SOURCE.parent/'bridge'), str(SOURCE.parent/'personal')]

import macos_sessions
import native_sessions
import wa_link
import windows_cli
import windows_launch as launch


class WindowsConnect(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)

    def test_bootstrap_payload(self):
        ps = windows_installer(dependencies())
        payload = base64.b64decode(b''.join(ps.split(b"FromBase64String(@'")[1].split(b"'@)")[0].split()),
                                   validate=True)
        self.assertIn(hashlib.sha256(payload).hexdigest().encode(), ps)
        self.assertIn(b'Get-FileHash -LiteralPath $zip', ps)
        self.assertIn(b'Get-FileHash -LiteralPath $app', ps)
        self.assertIn(b'SetAccessRuleProtection($true, $false)', ps)
        self.assertNotIn(b'ExecutionPolicy', ps)
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.read('WORKANYWHERE_CONNECT'), b'1')
            for name in ('windows_cli.py', 'windows_launch.py', 'wa_link.py', 'claude_bridge.py',
                         'codex_native.py', 'native_sessions.py', 'websockets/sync/client.py'):
                self.assertIn(name, archive.namelist())
            for forbidden in ('desktop_bridge.py', 'device.json', 'state.json', 'config.json'):
                self.assertNotIn(forbidden, archive.namelist())
        shell = shutil.which('pwsh') or shutil.which('powershell.exe')
        if shell:
            script = self.home/'install.ps1'
            script.write_bytes(ps)
            subprocess.run([shell, '-NoProfile', '-NonInteractive', '-Command',
                            "$ErrorActionPreference='Stop'; $null = [scriptblock]::Create((Get-Content -Raw ./install.ps1))"],
                           cwd=self.home, timeout=15, check=True)

    def test_native_and_npm_paths(self):
        env = dict(PATH='.', LOCALAPPDATA=str(self.home/'Local App'), APPDATA=str(self.home/'Roaming'))
        for agent, path in [('claude', '.local/bin/claude.exe'), ('agy','Local App/agy/bin/agy.exe'),
                            ('codex','Local App/Programs/OpenAI/Codex/bin/codex.exe')]:
            exe = self.home/path
            exe.parent.mkdir(parents=True)
            exe.touch()
            self.assertEqual(windows_cli.binary(agent, self.home, env), str(exe))
        with patch.object(sys, 'platform', 'win32'), patch.object(native_sessions, 'HOME', self.home), \
             patch.dict(os.environ, env, clear=True):
            self.assertEqual(native_sessions.codex_binary(), str(exe))
        exe.unlink()
        folder = self.home/'openai.chatgpt-0.1/bin'
        folder.mkdir(parents=True)
        (folder/'codex.exe').touch()
        (self.home/'codex.cmd').touch()
        env['PATH'] = os.pathsep.join([str(folder), '.', str(self.home)])
        self.assertIsNone(windows_cli.binary('codex', self.home, env))
        native = self.home/'Roaming/npm/node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/codex/codex.exe'
        native.parent.mkdir(parents=True)
        native.touch()
        self.assertEqual(windows_cli.binary('codex', self.home, env), str(native))

    def test_project_scope(self):
        project = self.home/'中文 abc'
        project.mkdir()
        self.assertEqual(windows_cli.directory(self.home, [project.name]), project.resolve())
        for name in ['..', 'COM1', 'NUL.txt', 'x:y', 'a*', 'a.', 'a ', 'C:\\temp', '..\\Desktop']:
            with self.assertRaises(ValueError, msg=name):
                windows_cli.directory(self.home, [name])
        if os.name != 'nt':
            (self.home/'other').symlink_to(project)
            with self.assertRaises(OSError):
                windows_cli.directory(self.home, ['other'])
        self.assertEqual(windows_cli.resume_command("C:\\a'b $test", 'codex', 'resume', 'id'),
                         "Set-Location -LiteralPath 'C:\\a''b $test' -ErrorAction Stop; & 'codex' resume 'id'")

    def test_live_registry_guard(self):
        registry = self.home/'.claude/sessions'
        registry.mkdir(parents=True)
        with patch.object(sys, 'platform', 'win32'), patch.object(windows_cli, 'processes',
                return_value={21: (1, 'claude'), 22: (os.getpid(),'claude')}) as reader:
            with self.assertRaises(RuntimeError):
                macos_sessions.check_claude(self.home, 'unknown')
            (registry/'21.json').write_text(json.dumps({'pid':21, 'sessionId':'busy'}))
            (registry/'22.json').write_text(json.dumps({'pid':22, 'sessionId':'owned'}))
            with self.assertRaises(RuntimeError):
                macos_sessions.check_claude(self.home,'busy')
            macos_sessions.check_claude(self.home,'owned')
            reader.side_effect = OSError()
            with self.assertRaises(RuntimeError):
                macos_sessions.check_claude(self.home,'other')

    def test_credentials_are_decrypted_by_current_user(self):
        path = self.home/'device.json'
        path.write_bytes(b'protected')
        with patch.object(sys,'platform','win32'), patch.object(launch,'protect',
                return_value=b'{"server":"https://host/connect","key":"ticket"}') as protect:
            link = wa_link.Link(self.home, {'server':'https://host/connect'}, ['gemini'])
            self.assertEqual(link.headers['X-WA-Platform'],'Windows')
            self.assertEqual(link.url,'wss://host/connect/link/socket')
            protect.assert_called_once_with(b'protected', decrypt=True)
            protect.side_effect=ValueError()
            with self.assertRaises(ValueError):
                wa_link.read_credentials(path)

    def test_only_own_login_command(self):
        reg = unittest.mock.MagicMock()
        reg.KEY_QUERY_VALUE,reg.KEY_SET_VALUE,reg.REG_SZ=1,2,1
        reg.QueryValueEx.side_effect=FileNotFoundError()
        program = self.home/'connect.pyz'
        (self.home/'pythonw.exe').touch()
        with patch.dict(sys.modules,winreg=reg), patch.object(sys,'executable',str(self.home/'python.exe')):
            launch.update_login(program,True)
            cmd = reg.SetValueEx.call_args.args[-1]
            self.assertIn('pythonw.exe',cmd)
            self.assertTrue(cmd.endswith('_serve'))
            self.assertNotIn('pair',cmd)
            reg.QueryValueEx.side_effect=None
            reg.QueryValueEx.return_value=('foreign',1)
            launch.update_login(program,False)
            reg.DeleteValue.assert_not_called()
            reg.QueryValueEx.return_value=(cmd,1)
            launch.update_login(program,False)
            reg.DeleteValue.assert_called_once()

    def test_control_does_not_replay_stale_stop(self):
        def write(path,data):
            temp=path.with_suffix('.tmp')
            temp.write_bytes(data)
            temp.replace(path)
        access=SimpleNamespace(stopping=False)
        seen=[]
        def command(op):
            seen.append(op)
            if op==b'stop':
                access.stopping=True
            return {'ok':True}
        write(self.home/'request',b'["stale","wrong","stop"]')
        t=threading.Thread(target=launch.serve_control,args=(self.home,access,command,write),daemon=True)
        t.start()
        try:
            for _ in range(100):
                if (self.home/'ready').exists() and not (self.home/'request').exists():
                    break
                time.sleep(.01)
            self.assertFalse(seen)
            with patch.object(launch,'lock_file',side_effect=BlockingIOError()):
                for op in ('status','stop'):
                    self.assertEqual(launch.control_request(self.home,op,write),{'ok':True})
            self.assertEqual(seen,[b'status',b'stop'])
        finally:
            access.stopping=True
            t.join(2)
        self.assertFalse((self.home/'ready').exists())


if __name__ == '__main__':
    unittest.main()
