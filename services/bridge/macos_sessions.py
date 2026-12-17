"""Check the Claude session registry on macOS and Windows without reading process arguments."""
import json
import os
from pathlib import Path
import subprocess
import sys


def processes():
    result = subprocess.run(['/bin/ps', '-x', '-U', str(os.getuid()), '-o', 'pid=,ppid=,comm='],
                            stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            errors='replace', timeout=3, check=True)
    rows = {}
    for line in result.stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3:
            rows[int(parts[0])] = (int(parts[1]), Path(parts[2]).name.lower())
    if os.getpid() not in rows:
        raise ValueError('Incomplete process list')
    return rows


def claude_sessions(home):
    """Return (occupied IDs, uncertain). A live registry PID is a reason to wait,
    never a reason to terminate the process. Ignore the bridge's own CLI children.
    """
    active = {}
    try:
        if sys.platform == 'win32':
            import windows_cli
            rows = windows_cli.processes()
        else:
            rows = processes()
        unknown = {pid for pid, (parent, exe) in rows.items()
                   if parent != os.getpid() and exe in ('claude', 'claude-code')}
        registry = home / '.claude/sessions'
        if registry.exists():
            for path in registry.iterdir():
                if path.suffix != '.json':
                    continue
                try:
                    entry = json.loads(path.read_text())
                    pid, sid = int(entry['pid']), entry['sessionId']
                    if not isinstance(sid, str) or not sid:
                        raise ValueError('Missing session ID')
                except FileNotFoundError:
                    continue
                except (ValueError, TypeError, KeyError):
                    if path.stem.isdecimal() and int(path.stem) not in rows:
                        continue
                    return active, True
                if pid in rows and rows[pid][0] != os.getpid():
                    unknown.discard(pid)
                    active[sid] = True
        return active, bool(unknown)
    except (OSError, ValueError, subprocess.SubprocessError):
        return active, True


def check_claude(home, sid):
    active, uncertain = claude_sessions(home)
    if uncertain or sid in active:
        raise RuntimeError('本机 Claude Code 仍在使用会话或无法确认状态，请退出原终端会话后重试。')
