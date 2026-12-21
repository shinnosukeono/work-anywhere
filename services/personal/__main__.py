"""Work Anywhere personal edition. Single-user launcher, packaged as a zipapp."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
import zipfile
if '_worker' in sys.argv[1:]:
    from release_control import acquire_process_lock
    acquire_process_lock()
from personal_access import unix_address

with zipfile.ZipFile(sys.argv[0]) as bundle:
    CONNECT = 'WORKANYWHERE_CONNECT' in bundle.namelist()
MAC = sys.platform == 'darwin'
WINDOWS = CONNECT and sys.platform == 'win32'
if WINDOWS:
    import windows_launch
    import windows_cli
else:
    import fcntl
if CONNECT:
    import wa_link
    if MAC:
        # The launchd environment is much smaller than an interactive shell.
        paths = [*os.get_exec_path(), '/opt/homebrew/bin', '/usr/local/bin',
                 str(Path.home()/'.local/bin'), str(Path.home()/'.npm-global/bin')]
        os.environ['PATH'] = os.pathsep.join(dict.fromkeys(p for p in paths if os.path.isabs(p)))
HOME = Path.home()
DATA = (Path(os.environ['WORKANYWHERE_DATA']) if os.environ.get('WORKANYWHERE_DATA')
        else HOME / '.local/share' / ('workanywhere-connect' if CONNECT else 'workanywhere-personal'))
PROGRAM = HOME / '.local/bin' / ('workanywhere-connect' if CONNECT else 'workanywhere')
if WINDOWS:
    DATA = windows_launch.directory()
    PROGRAM = DATA / 'connect.pyz'
CONFIG = DATA / 'settings.json'
CONTROL = DATA / 'control.sock'
LOG = DATA / 'service.log'
CLI = r'& "$env:LOCALAPPDATA\WorkAnywhereConnect\wa.cmd"' if WINDOWS else '~/.local/bin/' + PROGRAM.name
NAMES = {'codex': 'Codex', 'claude': 'Claude Code', 'gemini': 'Gemini (agy)'}


def agents():
    if WINDOWS:
        return {key: path for key, tool in [('codex','codex'), ('claude','claude'), ('gemini','agy')]
                if (path := windows_cli.binary(tool, HOME))}
    import native_sessions
    binaries = {}
    try:
        binaries['codex'] = native_sessions.codex_binary()
    except RuntimeError:
        pass
    for name, tool, extra in [('claude', 'claude', []), ('gemini', 'agy', [HOME / '.gemini/bin'])]:
        if MAC and name == 'gemini':
            continue
        paths = [p for p in os.get_exec_path() if os.path.isabs(p)] + [HOME / '.local/bin', *extra]
        binary = shutil.which(tool, path=os.pathsep.join(map(str, paths)))
        if binary:
            binaries[name] = binary
    return binaries


def check():
    binaries = agents()
    system = 'Windows 试用版' if WINDOWS else 'macOS 试用版' if MAC else 'Linux'
    print(f'Work Anywhere  ·  {system}  ·  Python {sys.version.split()[0]}')
    for name in binaries:
        print(f'  {NAMES[name]}  {binaries[name]}')
    if not binaries:
        if MAC:
            raise ValueError('未发现可用的 CLI。请先在当前账户安装并登录 claude 或 codex。')
        raise ValueError('没有找到可用的 CLI。请用平时运行 Agent 的账号安装并登录 codex、claude 或 agy，确认命令在 PATH 中后重试。')
    print('已检测到程序。请先在终端确认登录，网页沿用此账号的 CLI 配置。')
    print('登录者能查看本账号的 CLI 会话并操作文件。请只在个人设备上登录。')
    if 'gemini' in binaries:
        print('注意：Gemini 任务使用 agy 的完全放权模式，仅向它发送可信任务。')
    return binaries


def acquire(lock, blocking=True):
    if WINDOWS:
        windows_launch.lock_file(lock, blocking)
    else:
        fcntl.flock(lock, fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB)


def private_directory():
    if WINDOWS:
        return windows_launch.check_directory(DATA)
    DATA.mkdir(parents=True, mode=0o700, exist_ok=True)
    if DATA.is_symlink() or DATA.stat().st_uid != os.getuid() or DATA.stat().st_mode & 0o077:
        raise ValueError(f'请使用本人所有、权限为 700 的独立目录 {DATA}')


def atomic_write(path, content, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        f.write(content)
    try:
        temp.chmod(mode)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def installed():
    if PROGRAM.is_symlink():
        raise ValueError(f'检测到同名链接，保留原文件 {PROGRAM}')
    if not PROGRAM.exists():
        return False
    try:
        with zipfile.ZipFile(PROGRAM) as z:
            if z.read('WORKANYWHERE_CONNECT' if CONNECT else 'WORKANYWHERE_PERSONAL') == b'1':
                return True
    except (zipfile.BadZipFile, KeyError):
        pass
    raise ValueError(f'已有其他同名程序，保留原文件 {PROGRAM}')


def request(operation):
    if WINDOWS:
        result = windows_launch.control_request(DATA, operation, atomic_write)
        if result and 'error' in result:
            raise ValueError(result['error'])
        return result
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(5)
        try:
            with unix_address(CONTROL) as address:
                conn.connect(address)
        except (FileNotFoundError, ConnectionRefusedError):
            return None
        conn.sendall((operation + '\n').encode())
        result = json.loads(conn.makefile('rb').readline(16384))
        if 'error' in result:
            raise ValueError(result['error'])
        return result


def configure(args):
    saved = json.loads(CONFIG.read_text()) if CONFIG.exists() else {}
    project = Path(args.project or saved.get('project') or Path.cwd()).expanduser().resolve()
    if not project.is_dir():
        raise ValueError(f'项目目录不存在，请通过 --project 指定已有目录。当前路径为 {project}')
    if project == project.parent:
        raise ValueError('请在项目目录执行命令，或通过 --project 指定项目。')
    port = args.port if args.port is not None else saved.get('port', 19686)
    if not 1024 <= port <= 65535:
        raise ValueError('端口必须在 1024 到 65535 之间。')
    origin = args.origin if args.origin is not None else saved.get('origin', '')
    if origin:
        origin = origin.rstrip('/').lower()
        parsed = urlsplit(origin)
        if not re.fullmatch(r'https://[a-z0-9][a-z0-9.-]*(?::[0-9]{1,5})?', origin) or parsed.port == 0:
            raise ValueError('--origin 只能填写你控制的完整 HTTPS 站点地址，不含路径。')
        if parsed.port == 443:
            origin = origin[:-4]
    result = dict(project=str(project), port=port, origin=origin)
    if not CONNECT:
        from release_updates import feed_url
        # No update source unless one is given: an empty feed turns update checks off.
        feed = args.update_feed or saved.get('update_feed') or ''
        if feed:
            feed_url(feed)
        result['update_feed'] = feed
    return result


def serve():
    # A single owner for the catalog, including when two shells start at once.
    with (DATA / 'service.lock').open('a') as lock:
        acquire(lock, blocking=False)
        settings = json.loads(CONFIG.read_text())
        binaries = agents()
        if not binaries:
            raise ValueError('当前环境找不到 Agent CLI')
        os.environ['PATH'] = os.pathsep.join([*os.get_exec_path(), str(HOME / '.local/bin')])
        token = DATA / 'bridge.token'
        if not token.exists():
            atomic_write(token, os.urandom(32).hex().encode())
        config = dict(project_root=settings['project'], state_file=str(DATA / 'state.json'),
                      token_file=str(token), device_name=socket.gethostname(), multi_provider=True,
                      enabled_providers=list(binaries), claude=binaries.get('claude', ''),
                      gemini_enabled='gemini' in binaries, gemini=binaries.get('gemini'))
        runtime = DATA / 'bridge.json'
        atomic_write(runtime, json.dumps(config).encode())
        os.environ['WORKANYWHERE_CONFIG'] = str(runtime)
        import personal_web
        link = wa_link.Link(DATA, settings, list(binaries)) if CONNECT else None
        if WINDOWS:
            return personal_web.serve_windows(settings, link, atomic_write)
        personal_web.serve(settings, CONTROL, link)


def show(result):
    if not result:
        print(f'Work Anywhere 未运行。运行 {CLI} start 启动。')
        return
    print(f"Work Anywhere 正在运行  ·  {result['projects']} 个项目  ·  {result['threads']} 条会话")
    print('默认项目  ' + result['project'])
    if CONNECT:
        print(f"中转服务  {result['server']}  ·  {result['connection']}")
        print(f'查看状态  {CLI} status     停止  {CLI} stop')
        return
    if 'url' not in result:
        print(f"服务地址  {result['origin']}  ·  获取新链接请运行 {CLI} login")
        return
    if result['origin'].startswith('http://'):
        port = result['port']
        print('如果装在远程服务器，请先在要访问的设备上建立 SSH 转发，将 user@server 换成平时的连接地址。')
        print(f'  ssh -N -L 127.0.0.1:{port}:127.0.0.1:{port} user@server')
    print('在可信设备上打开下方一次性链接，10 分钟内有效。请勿转发。')
    print(result['url'])
    print(f'再次登录  {CLI} login     停止  {CLI} stop')


def start(args):
    binaries = check()
    settings = configure(args)
    current = request('status')
    if CONNECT:
        wa_link.preflight(args, DATA, current)
    if CONNECT and args.pair and current:
        raise ValueError(f'已安装客户端，请先运行 {CLI} stop 并确认旧设备已解绑。')
    if args.command == 'install' and Path(sys.argv[0]) != PROGRAM:
        payload = Path(sys.argv[0]).read_bytes()
        executable = payload if WINDOWS else (f'#!{sys.executable} -I\n').encode() + payload
        if not installed() or PROGRAM.read_bytes() != executable:
            if current:
                raise ValueError(f'更新前请先运行 {CLI} stop，再重新安装。')
            PROGRAM.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if WINDOWS:
                windows_launch.install_wrapper(DATA, atomic_write)
            atomic_write(PROGRAM, executable, 0o700)
            print('已安装  ' + CLI)
    if CONNECT:
        wa_link.configure(args, DATA, settings, binaries, atomic_write, acquire)
    if current:
        if settings != json.loads(CONFIG.read_text()):
            raise ValueError(f'更改配置前请运行 {CLI} stop，然后重新执行此命令。')
        if WINDOWS and args.autostart:
            wa_link.service(True, PROGRAM)
        return show(current if CONNECT or args.no_start else request('login'))
    atomic_write(CONFIG, json.dumps(settings, ensure_ascii=False, indent=2).encode())
    if args.no_start:
        print(f'配置已保存。运行 {CLI} start 启动。')
        return
    managed = CONNECT and wa_link.service(args.autostart, PROGRAM)
    proc = None
    if not managed:
        with LOG.open('wb') as log:
            options = (dict(creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
                       if WINDOWS else dict(start_new_session=True))
            proc = subprocess.Popen([sys.executable, '-I', '-X', 'utf8', str(PROGRAM), '_serve'], cwd=DATA,
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=log, **options)
    for _ in range(300):
        if proc and proc.poll() is not None:
            detail = LOG.read_text(errors='replace').splitlines()
            if any('Address already in use' in s for s in detail):
                raise ValueError(f"端口 {settings['port']} 已占用，请指定其他端口，例如 {CLI} start --port 19700")
            raise ValueError(f'启动失败，请检查 {LOG}。' + (detail[-1] if detail else ''))
        result = request('status' if CONNECT else 'login')
        if result:
            if CONNECT and result['connection'] == '正在连接' and _ < 50:
                time.sleep(.1)
                continue
            return show(result)
        time.sleep(.1)
    raise ValueError(f'启动仍未就绪，请运行 {CLI} status 并检查 {LOG}。')


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog=PROGRAM.name, description='Work Anywhere · 在你自己的设备上接续 Agent 会话')
    parser.add_argument('command', nargs='?', default='start',
                        metavar='操作', help='start 启动，login 生成链接，status 查看状态，doctor 检查环境，stop 停止，uninstall 卸载',
                        choices=['install', 'start', 'login', 'status', 'doctor', 'stop', 'uninstall', '_serve', '_worker'] + (['e2ee'] if CONNECT else []))
    parser.add_argument('--project', help='默认项目目录，首次默认为当前目录。还会发现本账号的 CLI 会话。')
    if CONNECT:
        parser.set_defaults(port=None, origin=None)
        parser.add_argument('--e2ee', action='store_true', help='绑定新设备时要求端到端加密')
        parser.add_argument('--rotate', action='store_true', help='配合 e2ee 更换密钥，使旧密钥失效')
        parser.add_argument('--server', help='Work Anywhere 网站地址')
        parser.add_argument('--pair', help='网站生成的短期绑定请求编号')
        parser.add_argument('--autostart', action='store_true', help='尝试配置登录自启服务')
    else:
        parser.add_argument('--update-feed', help='可信发布站点的 HTTPS 稳定版本清单地址')
        parser.add_argument('--port', type=int, help='本机回环端口，默认为 19686')
        parser.add_argument('--origin', help='已配置的私有 HTTPS 反向代理地址，传空字符串可恢复本机访问')
    parser.add_argument('--no-start', action='store_true', help='仅安装或配置，暂不启动')
    args = parser.parse_args()
    if CONNECT and args.rotate and args.command != 'e2ee':
        parser.error('--rotate 仅适用于 e2ee 命令')
    if WINDOWS and args.command == '_serve' and sys.stderr is None:
        sys.stdout = sys.stderr = LOG.open('w', encoding='utf-8', buffering=1)
    if not WINDOWS and os.geteuid() == 0:
        raise ValueError('请使用运行 Agent 的普通账号，勿使用 root 或 sudo。')
    if args.command == 'doctor':
        check()
        show(request('status'))
        return
    private_directory()
    if args.command == '_worker':
        return serve()
    if args.command == '_serve':
        from release_supervisor import Supervisor
        settings = json.loads(CONFIG.read_text())
        feed = (settings['server'] + '/updates/connect/stable.json' if CONNECT
                else settings.get('update_feed', ''))
        # The parent remains alive while the child closes its archive and sockets.
        # This also permits atomic replacement of the zipapp on Windows.
        def update_probe():
            from release_updates import file_lock
            with file_lock(DATA/'command.lock', blocking=False):
                return bool(request('status'))
        code = Supervisor(PROGRAM, 'connect' if CONNECT else 'personal', DATA/'updates', feed,
                          [sys.executable, '-I', '-X', 'utf8', str(PROGRAM), '_worker'], probe=update_probe,
                          restart_command=[sys.executable,'-I','-X','utf8',str(PROGRAM),'_serve']).run()
        raise SystemExit(code)
    with (DATA / 'command.lock').open('a') as lock:
        acquire(lock)
        if CONNECT and args.command == 'e2ee':
            return wa_link.pairing(DATA, atomic_write, args.rotate, acquire)
        if args.command in ('start', 'install'):
            return start(args)
        if args.command in ('status', 'login'):
            return show(request(args.command))
        if request('stop'):
            with (DATA / 'service.lock').open('a') as service_lock:
                acquire(service_lock)
            from release_updates import file_lock
            with file_lock(DATA/'updates/supervisor.lock'):
                pass
        print('Work Anywhere 已停止，登录链接与浏览器会话已失效。')
        if args.command == 'uninstall' and installed():
            if CONNECT:
                wa_link.uninstall(DATA)
            if WINDOWS:
                windows_launch.remove_program(PROGRAM)
                wrapper = DATA / windows_launch.LAUNCHER
                if wrapper.is_file() and wrapper.read_bytes() == windows_launch.WRAPPER:
                    wrapper.unlink()
            else:
                PROGRAM.unlink()
            print(f'已移除程序。保留原项目、Agent 会话和个人数据目录 {DATA}。')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f'Work Anywhere  ·  {exc}')
    except KeyboardInterrupt:
        sys.exit('已取消操作')
