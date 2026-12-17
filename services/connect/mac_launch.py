"""Login-scoped macOS LaunchAgent for the Connect client."""
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile

LABEL = 'com.oridock.workanywhere.connect'
PLIST = Path.home() / 'Library/LaunchAgents' / (LABEL + '.plist')
DOMAIN = f'gui/{os.getuid()}'
TARGET = DOMAIN + '/' + LABEL


def launchctl(*args):
    try:
        result = subprocess.run(['/bin/launchctl', *args], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=12)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def definition(program):
    log = str(Path.home() / '.local/share/workanywhere-connect/service.log')
    # Do not persist the shell environment, device credentials or pairing arguments.
    paths = dict.fromkeys(p for p in os.get_exec_path() if os.path.isabs(p) and '\n' not in p)
    return dict(Label=LABEL, ProgramArguments=[sys.executable, '-I', str(program), '_serve'],
                EnvironmentVariables={'PATH': os.pathsep.join(paths)}, RunAtLoad=True,
                KeepAlive={'SuccessfulExit': False}, ThrottleInterval=10, Umask=0o077,
                StandardOutPath=log, StandardErrorPath=log)


def owned():
    if PLIST.is_symlink() or not PLIST.is_file() or PLIST.stat().st_uid != os.getuid():
        return False
    try:
        settings = plistlib.loads(PLIST.read_bytes())
        args = settings.get('ProgramArguments')
        cli = str(Path.home()/'.local/bin/workanywhere-connect')
        return (settings.get('Label') == LABEL and isinstance(args, list)
                and len(args) == 4 and args[1:] == ['-I', cli, '_serve'])
    except (OSError, ValueError, plistlib.InvalidFileException, AttributeError):
        return False


def start(enable, program):
    existing = owned()
    if not enable and not existing:
        return False
    if (PLIST.exists() or PLIST.is_symlink()) and not existing:
        print('已有同名启动项，已保留。使用普通后台进程。')
        return False
    if not launchctl('print', DOMAIN):
        print('未检测到 macOS 桌面登录会话，改用普通后台进程。登录桌面后可运行 workanywhere-connect start --autostart。')
        return False
    new = definition(program)
    # Called under command.lock and only when the control socket is offline.
    if launchctl('print', TARGET):
        if not existing:
            raise ValueError('存在同名 macOS 服务，请先检查启动项。')
        if plistlib.loads(PLIST.read_bytes()) == new:
            if not launchctl('kickstart', TARGET):
                raise ValueError('无法启动 macOS 服务，请检查系统设置中的登录项。')
            return True
        if not launchctl('bootout', TARGET):
            raise ValueError('无法更新 macOS 启动项，请检查服务状态。')
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=PLIST.parent, delete=False) as fp:
        temp = Path(fp.name)
        plistlib.dump(new, fp)
    try:
        if existing:
            temp.replace(PLIST)
        else:
            os.link(temp, PLIST)
    finally:
        temp.unlink(missing_ok=True)
    if launchctl('bootstrap', DOMAIN, str(PLIST)) or launchctl('print', TARGET):
        print('已启用 macOS 登录自启，退出登录或系统睡眠时设备可能离线。')
        return True
    print('未能启用 macOS 登录自启，改用普通后台进程。请检查系统设置中的登录项。')
    if not existing:
        PLIST.unlink(missing_ok=True)
    return False


def remove():
    if owned():
        if launchctl('print', TARGET) and not launchctl('bootout', TARGET):
            raise ValueError('移除 macOS 服务失败，请稍后重试卸载。')
        PLIST.unlink(missing_ok=True)
