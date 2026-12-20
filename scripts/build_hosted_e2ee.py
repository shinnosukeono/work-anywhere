"""Package the device-only extension and prepare a version-matched bridge diff.

Run in a checkout to build; the staged helper only reads the installed program.
No service operations, workspaces, tokens, private keys or user data in the kit.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]


def build(out):
    out.mkdir(parents=True, exist_ok=False, mode=0o700)
    plugin = out/'wa_hosted'
    plugin.mkdir(mode=0o700)
    for source in ('hosted/__init__.py','hosted/__main__.py','connect/e2ee.py','personal/workspace_routes.py',
                   'api/user_preferences.py','api/project_archive.py','api/thread_pins.py','api/sidebar_sections.py'):
        shutil.copyfile(ROOT/'services'/source, plugin/Path(source).name)
    shutil.copyfile(ROOT/'services/connect/requirements-e2ee.txt', out/'requirements.txt')
    shutil.copyfile(__file__, out/'stage.py')
    shutil.copyfile(ROOT/'scripts/check_hosted_candidate.py', out/'check.py')
    current = (ROOT/'services/bridge/claude_bridge.py').read_bytes()
    hook = current[current.index(b'    def encryption_request(self):'):current.index(b'    def authorized(self):')]
    (out/'handler.txt').write_bytes(hook)


def patch(source, hook):
    # Older live bridges use do_POST, newer ones use _do_POST inside an update guard.
    if b'def encryption_request(self)' in source:
        if hook not in source or source.count(b'if self.encryption_request():') != 2:
            raise ValueError('Unrecognized existing encryption handler')
        return source
    lines = source.splitlines(keepends=True)
    for text, count, extra, before in (
        (b'    def authorized(self):', 1, hook, True),
        (b"            return self.send_json(403, {'error': 'Forbidden'})", 2,
         b"        if self.encryption_request():\n            return\n", False),
        (b'                    events = subscriber.drain(8)', 1,
         b"                    if not getattr(self, '_wa_private', False) and os.path.lexists(STATE_FILE.parent / 'e2ee/required'):\n                        break\n", False),
    ):
        indexes = [i for i,line in enumerate(lines) if line.rstrip() == text]
        if len(indexes) != count:
            raise ValueError('Unexpected bridge layout')
        for i in reversed(indexes):
            if count == 2 and lines[i-1].strip() != b'if not self.authorized():':
                raise ValueError('Unexpected authorization check')
            lines.insert(i if before else i+1, extra)
    result = b''.join(lines)
    compile(result, 'claude_bridge.py', 'exec')
    return result


def stage(directory, name, bridge):
    source = (bridge/'claude_bridge.py').read_bytes()
    candidate = patch(source, (directory/'handler.txt').read_bytes())
    target = directory/'candidate'
    target.mkdir(mode=0o700)
    (target/'claude_bridge.py').write_bytes(candidate)
    files = {'claude_bridge.py': hashlib.sha256(candidate).hexdigest()}
    original = {'claude_bridge.py': hashlib.sha256(source).hexdigest()}
    manifest = dict(machine=name, release='e2ee-'+files['claude_bridge.py'][:10], label='hosted-e2ee',
                    files=list(files), expected=original, sha256=files)
    (target/'manifest.json').write_text(json.dumps(manifest, indent=2))
    print(name, 'baseline', original['claude_bridge.py'], 'candidate', files['claude_bridge.py'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument('--build', type=Path)
    options.add_argument('--stage', choices=['217','218'])
    args = parser.parse_args()
    if args.build:
        build(args.build)
    else:
        stage(Path(__file__).resolve().parent, args.stage, Path.home()/'.local/share/workanywhere')
