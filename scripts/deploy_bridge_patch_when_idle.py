"""Hot-swap compatible Linux bridge patches. Restart only for idle-only releases.

Run outside the bridge cgroup (systemd-run --user). The stage contains manifest.json
with release, files, expected (live dependency hashes), and the files to install.
Only the named bridge modules are replaced; tokens, configuration and state are
never restored from a backup. A failed health check rolls back code.
"""
import argparse
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import socket
import tempfile
import time
import urllib.error
import urllib.request


# A previously unused package name can be installed beside the active generation.
# Replacing any already-loaded extension files still requires an idle restart.
HOSTED = {'wa_hosted_v2/' + name + '.py' for name in (
    '__init__', '__main__', 'e2ee', 'workspace_routes', 'user_preferences',
    'project_archive', 'thread_pins', 'sidebar_sections',
)}


def _send(stream, value):
    stream.write(json.dumps(value).encode() + b'\n')


def _receive(stream):
    line = stream.readline(8193)
    if not line.endswith(b'\n'):
        raise RuntimeError('Missing bridge update acknowledgement')
    reply = json.loads(line)
    if reply.get('state') == 'rejected':
        raise RuntimeError('Bridge rejected update: ' + reply['error'])
    return reply


def hot_update(destination, changes, backup, health):
    path = destination / '.bridge-update.sock'
    if not path.is_socket():
        return None
    if path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise RuntimeError('Unsafe bridge update socket')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(100)
        conn.connect(str(path))
        with conn.makefile('rwb', buffering=0) as stream:
            running = _receive(stream)
            if running.get('protocol') != 1 or running['root'] != str(destination.resolve()):
                raise RuntimeError('Wrong update service')
            if not changes.keys() <= running['files'].keys():
                _send(stream, 'status')
                return None
            digests = {name: hashlib.sha256(data).hexdigest() for name, data in changes.items()}
            staged = []
            try:
                for name, data in changes.items():
                    target = destination / (name + '.hot-next')
                    with tempfile.NamedTemporaryFile(dir=destination, delete=False) as f:
                        staged.append(Path(f.name))
                        f.write(data)
                    os.replace(f.name, target)
                    staged.append(target)
                _send(stream, digests)
                ready = _receive(stream)
                if ready.get('state') == 'restart':
                    return None
                if ready.get('state') != 'ready':
                    raise RuntimeError('Bridge did not prepare the patch')
                saved = backup()
                _send(stream, 'activate')
                if _receive(stream).get('state') != 'active':
                    raise RuntimeError('Bridge did not activate the patch')
                try:
                    details = health()
                    for name, data in changes.items():
                        if (destination / name).read_bytes() != data:
                            raise RuntimeError('Update readback failed: ' + name)
                except Exception:
                    _send(stream, 'abort')
                    stream.readline(8193)  # wait for the bridge to restore its prior code
                    raise
                _send(stream, 'commit')
                result = _receive(stream)
                if (result.get('state') != 'committed' or result['pid'] != running['pid']
                        or result['files'] != {**running['files'], **digests}):
                    raise RuntimeError('Unexpected bridge update receipt')
                return dict(backup=str(saved), mode='hot', pid=result['pid'], sha256=digests, **details)
            finally:
                for path in staged:
                    path.unlink(missing_ok=True)


def main(stage, mode='auto'):
    # Serialize both paths, including operators deploying from separate shells.
    directory = Path.home() / '.local/share/workanywhere'
    with (directory / '.deploy-bridge.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _deploy(stage, mode, lock)


def _deploy(stage, mode, lock):
    os.umask(0o077)
    destination = Path.home() / '.local/share/workanywhere'
    config = json.loads((Path.home() / '.config/workanywhere/config.json').read_text())
    state_path = Path(config['state_file'])
    manifest = json.loads((stage / 'manifest.json').read_text())
    if 'machine' in manifest and manifest['machine'] != str(config['device_name']):
        raise RuntimeError('Wrong device')
    restart = manifest.get('restart', 'systemd')
    if restart not in ('systemd', 'script'):
        raise ValueError('Unsupported bridge supervisor')
    label = manifest.get('label', 'cli-controls')
    if not re.fullmatch(r'[a-z0-9-]+', label):
        raise ValueError('Invalid release label')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+', manifest['release']):
        raise ValueError('Invalid release')
    names = manifest['files']
    extension = label == 'hosted-e2ee'
    if extension and (set(names) != HOSTED | {'claude_bridge.py'} or 'sha256' not in manifest):
        raise ValueError('Hosted bridge updates need a complete, checked extension')
    if not names or any((Path(name).name != name or not name.endswith('.py'))
                        and not (extension and name in HOSTED) for name in names):
        raise ValueError('Only staged Python modules may be installed')
    if set(names) - manifest['expected'].keys() or len(set(names)) != len(names):
        raise ValueError('Every updated module needs one expected digest')
    changes = {}
    for name in names:
        data = changes[name] = (stage / name).read_bytes()
        if 'sha256' in manifest and hashlib.sha256(data).hexdigest() != manifest['sha256'][name]:
            raise RuntimeError('Staged code changed: ' + name)
        compile(data, name, 'exec')

    def verify_base():
        if extension and any((base/'wa_hosted_v2').is_symlink() for base in (stage, destination)):
            raise ValueError('Invalid extension directory')
        for name, expected in manifest['expected'].items():
            if Path(name).name != name and not (extension and name in HOSTED):
                raise ValueError('Invalid dependency path')
            path = destination / name
            actual = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
            if actual != expected:
                raise RuntimeError('Live code changed; refusing to overwrite: ' + name)

    def restart_bridge():
        command = (['/bin/bash', str(destination / 'restart-bridge.sh')] if restart == 'script'
                   else ['systemctl', '--user', 'restart', 'workanywhere-claude.service'])
        subprocess.run(command, check=True, timeout=30)

    def pending_jobs():
        return sum(job.get('status') in ('running', 'waiting')
                   for job in json.loads(state_path.read_text()).get('jobs', {}).values())

    def install(source, target):
        temporary = target.with_name(target.name + '.bridge-staged')
        shutil.copyfile(source, temporary)
        temporary.chmod(0o600)
        os.replace(temporary, target)

    def health():
        request = urllib.request.Request('http://127.0.0.1:%s/projects' % config.get('port', 18998),
            headers={'X-Voiceide-Bridge-Token': Path(config['token_file']).read_text().strip()})
        if any(os.path.lexists(state_path.parent/marker) for marker in ('e2ee-required', 'e2ee/required')):
            # A locked bridge must reject the normal catalog, including during upgrades.
            try:
                with urllib.request.urlopen(request, timeout=3):
                    raise RuntimeError('Encrypted bridge exposed its ordinary catalog')
            except urllib.error.HTTPError as error:
                error.close()
                if error.code != 423:
                    raise
            request.full_url = 'http://127.0.0.1:%s/e2ee' % config.get('port', 18998)
            with urllib.request.urlopen(request, timeout=3) as response:
                info = json.load(response)
            if info.get('active') is not True or info.get('device') != config['device_name']:
                raise RuntimeError('Encrypted bridge not ready')
            return dict(encrypted=True)
        with urllib.request.urlopen(request, timeout=3) as response:
            listing = json.load(response)
        threads = [t for project in listing['projects'] for t in project['threads']]
        if not listing.get('online') or not all(t.get('can_rename') and t.get('can_cancel_queued') for t in threads):
            raise RuntimeError('The bridge did not report the new controls')
        details = {'threads': len(threads), 'native_import_available': sum(bool(t.get('native_import_available')) for t in threads)}
        if manifest.get('require_codex_fast'):
            request.full_url = 'http://127.0.0.1:%s/models' % config.get('port', 18998)
            with urllib.request.urlopen(request, timeout=10) as response:
                models = json.load(response)['models']
            details['codex_fast_models'] = sum(m.get('provider') == 'codex' and bool(m.get('fast_tier')) for m in models)
            if not details['codex_fast_models']:
                raise RuntimeError('The bridge did not report Codex Fast support')
        if manifest.get('account_providers'):
            request.full_url = 'http://127.0.0.1:%s/usage' % config.get('port', 18998)
            with urllib.request.urlopen(request, timeout=10) as response:
                accounts = json.load(response).get('accounts', {}).get('providers', {})
            expected = manifest['account_providers']
            if any(accounts.get(p, {}).get('state') not in ('ready', 'unknown', 'signed_out') for p in expected):
                raise RuntimeError('Account readers are not ready')
            details['account_states'] = {p: accounts[p]['state'] for p in expected}
        return details

    def make_backup():
        verify_base()
        stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        backup = destination / ('backup-' + stamp + '-' + label + '-' + manifest['release'][:8])
        backup.mkdir(mode=0o700)
        if extension:
            (backup/'wa_hosted_v2').mkdir(mode=0o700)
        for name in names:
            if (destination / name).exists():
                shutil.copy2(destination / name, backup / name)
        shutil.copy2(state_path, backup / 'state.json')
        (backup / 'state.json').chmod(0o600)
        return backup

    def record(details):
        result = {'result': 'deployed', 'release': manifest['release'], **details}
        (stage / 'result.json').write_text(json.dumps(result, indent=2))
        print(json.dumps(result), flush=True)

    verify_base()
    if extension and mode == 'hot':
        # Only the first v2 installation, before the owner activates encryption.
        # No live Python package is overwritten and no active stream is switched.
        folder = destination / 'wa_hosted_v2'
        if (any(manifest['expected'][n] is not None for n in HOSTED)
                or (folder.exists() and any(p.name != 'deps' for p in folder.iterdir()))
                or any(os.path.lexists(state_path.parent/m) for m in ('e2ee-required','e2ee/required'))
                or b'from wa_hosted_v2 import' in (destination/'claude_bridge.py').read_bytes()):
            raise RuntimeError('Existing hosted extension requires an idle restart')
        folder.mkdir(mode=0o700, exist_ok=True)
        installed = []
        def prepare_extension():
            saved = make_backup()
            # The old handler imports only wa_hosted. Publish the new package
            # completely before allowing the new handler to receive requests.
            for name in sorted(HOSTED):
                if (stage/name).read_bytes() != changes[name] or os.path.lexists(destination/name):
                    raise RuntimeError('Unexpected extension file: ' + name)
                install(stage/name, destination/name)
                installed.append(name)
            return saved

        def checked():
            details = health()
            if any((destination/n).read_bytes() != changes[n] for n in HOSTED):
                raise RuntimeError('Extension readback failed')
            if (state_path.parent/'e2ee').exists():
                req = urllib.request.Request('http://127.0.0.1:%s/e2ee' % config.get('port', 18998),
                    headers={'X-Voiceide-Bridge-Token': Path(config['token_file']).read_text().strip()})
                with urllib.request.urlopen(req, timeout=3) as response:
                    proof = json.load(response)
                if (proof.get('device') != config['device_name'] or proof.get('active') is not False
                        or proof.get('extension') != 2 or proof.get('version') != 1):
                    raise RuntimeError('New hosted extension unavailable')
                details['extension'] = 2
            return details

        bridge = 'claude_bridge.py'
        try:
            result = hot_update(destination, {bridge:changes[bridge]}, prepare_extension, checked)
            if not result:
                raise RuntimeError('Bridge requires an idle restart')
        except BaseException:
            # If the bridge did not roll back, preserve the new package for recovery.
            if hashlib.sha256((destination/bridge).read_bytes()).hexdigest() == manifest['expected'][bridge]:
                for name in installed:
                    if (destination/name).read_bytes() == changes[name]:
                        (destination/name).unlink()
            raise
        result['sha256'].update({n:manifest['sha256'][n] for n in HOSTED})
        return record(result)
    if mode != 'idle' and not extension:
        result = hot_update(destination, changes, make_backup, health)
        if result is not None:
            return record(result)
        if mode == 'hot':
            raise RuntimeError('Incompatible with hot update; no live files changed')
        print('No compatible hot update; waiting for an idle restart.', flush=True)
    # A deferred restart must not hold up a later, compatible hot fix.
    fcntl.flock(lock, fcntl.LOCK_UN)
    idle = 0
    for attempt in range(2160):
        pending = pending_jobs()
        idle = 0 if pending else idle + 1
        if attempt % 60 == 0:
            print('Waiting for idle; pending web jobs:', pending, flush=True)
        if idle >= 2:
            fcntl.flock(lock, fcntl.LOCK_EX)
            verify_base()
            if not pending_jobs():
                break
            fcntl.flock(lock, fcntl.LOCK_UN)
            idle = 0
        time.sleep(5)
    else:
        raise RuntimeError('Still busy after three hours; no live files changed')

    backup = make_backup()
    # A last check after copying the backup avoids restarting over a newly queued request.
    if pending_jobs():
        raise RuntimeError('A new task arrived during staging; no live files changed; retry when idle')
    verify_base()
    print('Backup:', backup, flush=True)
    if extension:
        (destination/'wa_hosted_v2').mkdir(mode=0o700, exist_ok=True)
    try:
        for name in names:
            if (stage / name).read_bytes() != changes[name]:
                raise RuntimeError('Staged code changed: ' + name)
            install(stage / name, destination / name)
        restart_bridge()
        for attempt in range(30):
            try:
                details = health()
                break
            except (OSError, ValueError, RuntimeError):
                if attempt == 29:
                    raise
                time.sleep(1)
    except Exception:
        for name in names:
            if (backup / name).exists():
                install(backup / name, destination / name)
            else:
                (destination / name).unlink(missing_ok=True)
        restart_bridge()
        print('Restored original code; current state retained.', flush=True)
        raise
    record(dict(mode='idle', backup=str(backup), sha256={
        name: hashlib.sha256((destination/name).read_bytes()).hexdigest() for name in names
    }, **details))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', type=Path)
    parser.add_argument('--mode', choices=('auto', 'hot', 'idle'), default='auto')
    args = parser.parse_args()
    main(args.stage.resolve(), args.mode)
