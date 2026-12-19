"""Explicit Linux repair for agy 1.6.1 unified sign-in / background CLI mismatch.

Create a relative compatibility link only when the legacy record is absent.
Credentials stay in their original file. Never overwrite an existing account,
decode token contents, or run this automatically during account polling.
"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import stat
import subprocess


LEGACY = 'antigravity-oauth-token'
UNIFIED = LEGACY + '-unified'


def status(binary, home):
    # Let agy perform authentication. Do not print its stdout/stderr, which may
    # contain account details. The existing file is usable without a GUI keyring.
    return subprocess.run([str(binary), '--log-file', os.devnull, 'login', '--status'],
                          cwd=home, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=15,
                          env={**os.environ, 'DBUS_SESSION_BUS_ADDRESS': 'disabled:'}).returncode


def repair(home, binary, *, apply=False, probe=status):
    home = Path(home)
    store = home / '.gemini/antigravity-cli'
    directory = store.stat()
    if directory.st_uid != os.getuid() or directory.st_mode & 0o022:
        raise RuntimeError('登录目录所有者或权限不安全，未修改')
    source, legacy = store / UNIFIED, store / LEGACY
    with (store / '.workanywhere-login-repair.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if os.path.lexists(legacy):
            if legacy.is_symlink() and os.readlink(legacy) == UNIFIED:
                if probe(binary, home) == 0:
                    return {'state': 'already_repaired'}
            raise RuntimeError('已有旧版登录记录，保留原账号，不覆盖')
        info = source.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size > 65536):
            raise RuntimeError('统一登录文件所有者、权限或格式不符合要求，未修改')
        data = json.loads(source.read_text(encoding='utf-8'))
        if (not isinstance(data, dict) or data.get('unified') is not True
                or data.get('auth_method') not in ('consumer', 'enterprise')
                or not isinstance(data.get('id_token_email'), str) or not data['id_token_email'].strip()):
            raise RuntimeError('不是受支持的统一登录记录，未修改')
        before = probe(binary, home)
        if before not in (0, 1):
            raise RuntimeError('CLI 状态检查失败，未修改')
        if not apply:
            return {'state': 'repair_available', 'action': 'link_legacy_to_unified',
                    'native_ready': before == 0}
        # symlink creation is atomic and refuses a concurrently created record.
        legacy.symlink_to(UNIFIED)
        created = legacy.lstat()
        try:
            if probe(binary, home) != 0:
                raise RuntimeError('官方 CLI 仍未通过登录检查，已撤回兼容链接')
        except BaseException:
            try:
                current = legacy.lstat()
                if ((current.st_dev, current.st_ino) == (created.st_dev, created.st_ino)
                        and legacy.is_symlink() and os.readlink(legacy) == UNIFIED):
                    legacy.unlink()
            except FileNotFoundError:
                pass
            raise
        return {'state': 'repaired', 'legacy_link': str(legacy), 'credentials_copied': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Create and verify the compatibility link')
    args = parser.parse_args()
    home = Path.home()
    try:
        config = json.loads((home / '.config/workanywhere/config.json').read_text())
        result = repair(home, config['gemini'], apply=args.apply)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        raise SystemExit('无法完成检查或修复；请核对 CLI 和登录文件，未输出账号或凭据') from None
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
