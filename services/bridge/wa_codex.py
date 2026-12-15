#!/usr/bin/env python3
"""Run the native Codex CLI on the same local app-server as Work Anywhere."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import time
import uuid

import codex_shared as shared
import native_sessions


def ensure_server(binary):
    if shared.unix_connect is None:
        raise SystemExit('此 Python 缺少 websockets，请安装 services/bridge/requirements-codex.txt')
    path = shared.socket_path()
    folder = path.parent
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = folder.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise SystemExit('共享终端目录应仅限当前用户访问')
    with (folder / 'startup.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            with shared.connection():
                return path
        except shared.Unavailable:
            pass
        # Codex owns its socket lock. Never unlink it or replace a live server.
        previous_mask = os.umask(0o077)
        try:
            proc = subprocess.Popen([binary, 'app-server', '--listen', 'unix://' + str(path)],
                                    cwd=Path.home(), start_new_session=True, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        finally:
            os.umask(previous_mask)
        for _ in range(100):
            if proc.poll() is not None:
                break
            if shared.available():
                try:
                    with shared.connection():
                        return path
                except shared.Unavailable:
                    pass
            time.sleep(.05)
        raise SystemExit('无法启动共享终端，请检查 Codex 的 app-server 和 Unix socket 支持')


def settings(args):
    parser = argparse.ArgumentParser(prog='wa-codex settings', description='读取或修改已连接的原会话，下一轮生效')
    parser.add_argument('thread', type=uuid.UUID)
    parser.add_argument('--model')
    parser.add_argument('--effort')
    speed = parser.add_mutually_exclusive_group()
    speed.add_argument('--fast', dest='fast', action='store_true', default=None)
    speed.add_argument('--no-fast', dest='fast', action='store_false')
    parser.add_argument('--access', choices=shared.ACCESS)
    parser.add_argument('--approval', choices=shared.APPROVAL)
    parser.add_argument('--reviewer', choices=shared.REVIEWER)
    options = vars(parser.parse_args(args))
    tid = str(options.pop('thread'))
    changes = {k: v for k, v in options.items() if v is not None}
    _, info = shared.request(tid)
    if changes:
        request = {'revision': info['settings']['revision'], 'changes': changes}
        code, result = shared.request(tid, request)
        if result.get('code') == 'confirmation_required':
            for k, value in changes.items():
                print(f"{k}  {info['settings'][k]} → {value}", file=sys.stderr)
            if not sys.stdin.isatty() or input('确认修改原会话的执行权限或审批策略？输入 yes 继续 ').strip() != 'yes':
                raise SystemExit('已取消，设置未修改')
            request['confirmation'] = result['confirmation']
            code, result = shared.request(tid, request)
        if code != 200:
            raise SystemExit(result['error'])
        info = result
    print(json.dumps(info['settings'], ensure_ascii=False, indent=2))


def main(args):
    if args[:1] == ['settings']:
        return settings(args[1:])
    if any(arg.split('=')[0] in ('--remote', '--remote-auth-token-env') for arg in args):
        raise SystemExit('wa-codex 仅连接当前用户的本机服务')
    binary = shutil.which('codex') or native_sessions.codex_binary()
    if not binary:
        raise SystemExit('找不到 Codex CLI')
    path = ensure_server(binary)
    # Remote Codex otherwise inherits the server's cwd instead of this terminal's.
    if not any(arg == 'resume' or arg == '-C' or arg.split('=')[0] == '--cd' for arg in args):
        args = ['--cd', str(Path.cwd()), *args]
    os.execv(binary, [binary, '--remote', 'unix://' + str(path), *args])


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except (shared.Unavailable, OSError, ValueError, EOFError) as exc:
        raise SystemExit(str(exc)) from None
