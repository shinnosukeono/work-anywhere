"""Windows Connect lifecycle. No machine-wide changes or network control port."""
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys
import time

RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
VALUE = 'WorkAnywhereConnect'
LAUNCHER = 'wa.cmd'
WRAPPER = (b'@echo off\r\n@rem Work Anywhere Connect\r\n'
           b'"%~dp0runtime\\python.exe" -I -X utf8 "%~dp0connect.pyz" %*\r\n')


def directory():
    return Path(os.environ['LOCALAPPDATA']) / 'WorkAnywhereConnect'


def check_directory(data):
    # The bootstrap creates this user-only directory before installing the runtime.
    if not data.is_absolute() or not data.is_dir() or data.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError('请使用网站上的 PowerShell 命令安装到当前用户的本地目录。')


def lock_file(file, blocking):
    import ctypes as ct
    import msvcrt
    kernel = ct.WinDLL('kernel32', use_last_error=True)
    handle = ct.c_void_p(msvcrt.get_osfhandle(file.fileno()))
    deadline = time.monotonic() + 15
    while not kernel.LockFile(handle, 0, 0, 1, 0):
        error = ct.get_last_error()
        if error != 33:  # ERROR_LOCK_VIOLATION
            raise ct.WinError(error)
        if not blocking or time.monotonic() >= deadline:
            raise BlockingIOError('另一项操作仍在运行，请稍后重试。')
        time.sleep(.1)
    # The lock is released when its handle closes.


def control_request(data, operation, write):
    # Commands are serialized by command.lock. Bind a request to this service
    # instance so a timed-out stop cannot be replayed after a restart.
    ready = data / 'ready'
    if not ready.exists():
        return None
    with (data/'service.lock').open('a') as lock:
        try:
            lock_file(lock, False)
            return None
        except BlockingIOError:
            pass
    try:
        instance = ready.read_text('ascii')
    except FileNotFoundError:
        return None
    nonce = secrets.token_hex(16)
    request = data/'request'
    reply = data/'response'
    write(request, json.dumps([instance, nonce, operation]).encode())
    try:
        for _ in range(100):
            try:
                ident, response = json.loads(reply.read_bytes())
                if ident == nonce:
                    return response
            except FileNotFoundError:
                pass
            time.sleep(.05)
        raise ValueError('后台服务暂未响应，请稍后重试。')
    finally:
        request.unlink(missing_ok=True)
        reply.unlink(missing_ok=True)


def serve_control(data, access, action, write):
    instance = secrets.token_hex(16)
    ready = data/'ready'
    request = data/'request'
    write(ready, instance.encode())
    try:
        while not access.stopping:
            try:
                target, nonce, operation = json.loads(request.read_bytes())
            except FileNotFoundError:
                time.sleep(.15)
                continue
            request.unlink(missing_ok=True)
            if target == instance and operation in ('status', 'login', 'stop'):
                write(data/'response', json.dumps([nonce, action(operation.encode())]).encode())
    finally:
        ready.unlink(missing_ok=True)


def install_wrapper(data, write):
    path = data/LAUNCHER
    if path.is_symlink() or (path.exists() and path.read_bytes() != WRAPPER):
        raise ValueError('已有其他同名程序，保留原文件 ' + str(path))
    if not path.exists():
        write(path, WRAPPER)


def remove_program(program):
    # A just-stopped interpreter may still be releasing the zipapp on Windows.
    for attempt in range(30):
        try:
            program.unlink()
            return
        except OSError as exc:
            if getattr(exc, 'winerror', None) != 32 or attempt == 29:
                raise
            time.sleep(.1)


def update_login(program, enable):
    """Only own our exact value. The Run key never contains the binding code or a token."""
    import winreg
    python = Path(sys.executable).with_name('pythonw.exe')
    cmd = subprocess.list2cmdline([str(python), '-I', '-X', 'utf8', str(program), '_serve'])
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
        try:
            current = winreg.QueryValueEx(key, VALUE)
        except FileNotFoundError:
            current = None
        if current and current != (cmd, winreg.REG_SZ):
            print('已保留其他同名登录项。')
            return
        if enable:
            if len(cmd) >= 260 or not python.is_file():
                raise ValueError('无法注册登录项，请手动启动。')
            winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, cmd)
            print('已启用当前 Windows 账号登录自启。')
        elif current:
            winreg.DeleteValue(key, VALUE)


def protect(payload, *, decrypt=False):
    """DPAPI binds the relay credential to the interactive Windows account."""
    import ctypes as ct
    from ctypes import wintypes as wt
    class Blob(ct.Structure):
        _fields_ = [('size', wt.DWORD), ('data', ct.c_void_p)]
    buf = ct.create_string_buffer(payload)
    source, target = Blob(len(payload), ct.addressof(buf)), Blob()
    crypt = ct.windll.crypt32
    function = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not function(ct.byref(source), None, None, None, None, 1, ct.byref(target)):
        raise ValueError('无法访问该 Windows 用户的设备凭据，请使用原 Windows 账号。')
    try:
        return ct.string_at(target.data, target.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(target.data))
