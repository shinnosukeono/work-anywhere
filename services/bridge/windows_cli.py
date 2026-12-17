"""Locate Windows CLI executables without invoking shells or searching the project."""
import os
from pathlib import Path, PureWindowsPath
import stat


def binary(tool, home, env=None):
    env = os.environ if env is None else env
    local = Path(env.get('LOCALAPPDATA') or home/'AppData/Local')
    roaming = Path(env.get('APPDATA') or home/'AppData/Roaming')
    folders = [Path(p) for p in env.get('PATH', '').split(os.pathsep) if p]
    folders.extend([home/'.local/bin', local/'Programs/OpenAI/Codex/bin', local/'agy/bin',
                    home/'.gemini/bin', roaming/'npm', home/'.npm-global/bin'])
    # npm shims are batch files. Resolve a packaged executable directly so that
    # neither arguments nor paths are interpreted by cmd.exe.
    for folder in folders:
        if not folder.is_absolute():
            continue
        paths = [folder/(tool+'.exe')]
        arch = 'aarch64' if env.get('PROCESSOR_ARCHITECTURE','').lower() == 'arm64' else 'x86_64'
        if tool == 'codex':
            target = arch+'-pc-windows-msvc'
            pkg = folder/'node_modules/@openai/codex'
            for base in (pkg/'node_modules/@openai'/('codex-win32-'+('arm64' if arch == 'aarch64' else 'x64')),
                         folder/'node_modules/@openai'/('codex-win32-'+('arm64' if arch == 'aarch64' else 'x64')), pkg):
                paths.append(base/'vendor'/target/'codex/codex.exe')
        if tool == 'claude':
            package = '@anthropic-ai/claude-code-win32-'+('arm64' if arch == 'aarch64' else 'x64')
            for base in (folder/'node_modules', folder/'node_modules/@anthropic-ai/claude-code/node_modules'):
                paths.append(base/package/'claude.exe')
        for candidate in paths:
            try:
                if not candidate.is_file():
                    continue
                resolved = candidate.resolve(strict=True)
                if any(p.lower().startswith('openai.chatgpt-') for p in (*candidate.parts, *resolved.parts)):
                    continue
                return str(candidate)
            except (OSError, RuntimeError):
                continue
    return None


def valid_component(name):
    return (not any(c in name for c in '\\:*?"<>|') and not name.endswith((' ', '.'))
            and not PureWindowsPath(name).is_reserved())


def directory(home, parts, ensure_workspace=False):
    """Only ordinary folders below the profile. No junctions, drive or stream syntax."""
    root = home.resolve(strict=True)
    if ensure_workspace:
        (root/'workspace').mkdir(exist_ok=True)
    current = root
    for part in parts:
        if not part or part.startswith('.') or not valid_component(part):
            raise ValueError('请选择主目录下的有效文件夹')
        current = current / part
        info = current.lstat()
        if (getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or not stat.S_ISDIR(info.st_mode) or current.resolve(strict=True) != current):
            raise OSError('请选择普通文件夹，不能使用链接或目录联接。')
    return current


def processes():
    """Read process names and parents without accessing command lines or tokens."""
    import ctypes as ct
    from ctypes import wintypes as wt
    class Entry(ct.Structure):
        _fields_ = [('size', wt.DWORD), ('usage', wt.DWORD), ('pid', wt.DWORD), ('heap', ct.c_size_t),
                    ('module', wt.DWORD), ('threads', wt.DWORD), ('parent', wt.DWORD), ('priority', wt.LONG),
                    ('flags', wt.DWORD), ('name', wt.WCHAR * 260)]
    kernel = ct.WinDLL('kernel32', use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype = wt.HANDLE
    handle = wt.HANDLE(kernel.CreateToolhelp32Snapshot(2, 0))
    if handle.value == ct.c_void_p(-1).value:
        raise ct.WinError(ct.get_last_error())
    rows = {}
    try:
        entry = Entry()
        entry.size = ct.sizeof(entry)
        more = kernel.Process32FirstW(handle, ct.byref(entry))
        while more:
            rows[entry.pid] = (entry.parent, entry.name.lower().removesuffix('.exe'))
            more = kernel.Process32NextW(handle, ct.byref(entry))
        if ct.get_last_error() != 18 or os.getpid() not in rows:
            raise OSError('无法读取 Windows 进程状态')
        return rows
    finally:
        kernel.CloseHandle(handle)


def resume_command(cwd, tool, option, session):
    """Quote even an apostrophe or a dollar sign in a PowerShell literal."""
    def literal(value):
        return "'" + str(value).replace("'", "''") + "'"

    return (f"Set-Location -LiteralPath {literal(cwd)} -ErrorAction Stop; "
            f"& {literal(tool)} {option} {literal(session)}")
