"""Build the self-contained installer. Do not package a working tree or any host configuration."""
import argparse
import ast
import base64
import hashlib
import io
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PERSONAL = ROOT / 'services/personal'
MOBILE = ROOT / 'apps/mobile'
BRIDGE = ROOT / 'services/bridge'


def release_metadata(kind, files):
    constants = {node.targets[0].id: ast.literal_eval(node.value)
                 for node in ast.parse((BRIDGE/'release_info.py').read_bytes()).body
                 if isinstance(node, ast.Assign)}
    return dict(schema=1, kind=kind, version=constants['VERSION'], sequence=constants['SEQUENCE'],
                channel='stable', data_schema=constants['DATA_SCHEMA'], min_updater=constants['UPDATE_PROTOCOL'],
                files={name:hashlib.sha256(data).hexdigest() for name,data in sorted(files.items())})


def bridge_modules():
    """Only the local Python import closure of the Linux bridge, including lazy imports."""
    seen, todo = set(), ['claude_bridge', 'release_supervisor']
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        source = (BRIDGE / (name + '.py')).read_bytes()
        yield name + '.py', source
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or '']
            else:
                continue
            for module in names:
                if module.isidentifier() and (BRIDGE / (module + '.py')).is_file():
                    todo.append(module)


def mobile():
    # Keep these overrides confined to the personal release. Fail on layout drift.
    page = (MOBILE / 'index.html').read_text(encoding='utf-8')
    overrides = [
        ('</head>', '<script>const hostedServices=false;</script><style>\n'
         + (PERSONAL / 'personal.css').read_text(encoding='utf-8') + '\n</style></head>'),
        ("if(!paneHost){\n    void loadInbox();", "if(!paneHost&&hostedServices){\n    void loadInbox();"),
        ('async function loadTeamShares(silent=false){', 'async function loadTeamShares(silent=false){if(!hostedServices)return;'),
        ("if(!paneHost&&typeof navigator!=='undefined'&&'serviceWorker' in navigator){",
         "if(hostedServices&&!paneHost&&'serviceWorker' in navigator){"),
        ('async function loadRelays(){', 'async function loadRelays(){if(!hostedServices)return;'),
        ('async function renderPush(){', 'async function renderPush(){if(!hostedServices)return;'),
        ("valid(permissionChoices.default))||'full'", "valid(permissionChoices.default))||'ask'"),
        ('const available=mergedProviderInfo(primary,single);',
         "const available=mergedProviderInfo(primary,single).filter(p=>p.ready||p.status==='signed_out');"),
        ("d.username==='lipengwan267'", 'false'),
        ("d.username==='yuhao'", 'false'),
        ('https://research.oridock.com', 'https://disabled.invalid'),
    ]
    for original, replacement in overrides:
        if original not in page:
            raise ValueError('Check personal UI compatibility: ' + original)
        page = page.replace(original, replacement)
    return page.encode()


def archive(extra=None):
    files = dict(bridge_modules())
    for name in ('user_preferences', 'project_archive', 'thread_pins', 'sidebar_sections'):
        files[name + '.py'] = (ROOT / 'services/api' / (name + '.py')).read_bytes()
    for name in ('__main__.py', 'personal_access.py', 'personal_web.py', 'workspace_routes.py', 'login.html'):
        files[name] = (PERSONAL / name).read_bytes()
    if extra:
        files.update(extra)
        files['WORKANYWHERE_CONNECT'] = b'1'
    else:
        files.update(assets())
        files['index.html'] = mobile()
        files['WORKANYWHERE_PERSONAL'] = b'1'
    files['release.json'] = json.dumps(release_metadata('connect' if extra else 'personal', files), sort_keys=True).encode()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as output:
        for name, content in sorted(files.items()):
            output.writestr(zipfile.ZipInfo(name), content, compress_type=zipfile.ZIP_DEFLATED)
    return stream.getvalue()


def assets():
    files = {}
    for name in ('redpanda.png', 'redpanda-lie.png', 'redpanda-dusk.jpg', 'capybara-corner.png',
                 'capybara-lie.png', 'owl-corner.png', 'owl-perch.png', 'owl-hang.png',
                 'owl-night.jpg', 'santa-sleigh.png'):
        files['assets/' + name] = (MOBILE / 'assets' / name).read_bytes()
    for name in ('markdown-it.min.js', 'markdown-it.LICENSE'):
        files['assets/' + name] = (MOBILE / 'vendor' / name).read_bytes()
    return files


def build(extra=None):
    src = (ROOT / 'install.sh').read_text()
    header = src[:src.index('# Source checkout only.')]
    footer = src.split('# End of source checkout block.\n', 1)[1]
    payload = archive(extra)
    if extra:
        header = header.replace('connect_build=0', 'connect_build=1')
        connect = ROOT / 'services/connect'
        deps = (connect/'requirements-e2ee.txt').read_text().split()
        bootstrap = (connect/'install_e2ee.sh').read_text()
        footer = bootstrap.replace('__WA_E2EE_DEPS__', ' '.join(deps)) + footer
    # Verify before invoking Python on the archive. No GNU-only base64 or sha256sum.
    decoder = '''"$python" -I -c '
import base64, hashlib, sys
from pathlib import Path
data = base64.b64decode(b"".join(sys.stdin.buffer.read().split()), validate=True)
if hashlib.sha256(data).hexdigest() != sys.argv[2]:
    sys.exit("安装包校验失败，请重新下载安装。")
Path(sys.argv[1]).write_bytes(data)
' "$tmp/workanywhere.pyz" '''
    digest = hashlib.sha256(payload).hexdigest()
    return ((header + decoder + digest + " <<'WA_PAYLOAD'\n").encode()
            + base64.encodebytes(payload) + b'WA_PAYLOAD\n' + footer.encode())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, help='write only the Python archive for a local install')
    parser.add_argument('--output', type=Path, default=ROOT / 'dist/workanywhere-install.sh')
    args = parser.parse_args()
    if args.archive:
        args.archive.write_bytes(archive())
    else:
        data = build()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(data)
        args.output.chmod(0o755)
        checksum = hashlib.sha256(data).hexdigest()
        args.output.with_suffix('.sh.sha256').write_text(f'{checksum}  {args.output.name}\n')
        print(f'{args.output}  {len(data):,} bytes  SHA256 {checksum}')
