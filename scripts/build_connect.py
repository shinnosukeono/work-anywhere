"""Build the VPS application and the customer-only self-contained installer."""
import argparse
import gzip
import hashlib
import io
from importlib.metadata import distribution
from pathlib import Path
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_installer as base

SOURCE = base.ROOT / 'services/connect'


def client():
    ws = distribution('websockets')
    if ws.version != '15.0.1':
        raise ValueError('请使用 services/connect/requirements.txt 创建构建环境')
    extra = {n: (SOURCE/n).read_bytes() for n in ('wa_link.py', 'wire.py')}
    for entry in ws.files:
        if str(entry).startswith('websockets/') and entry.suffix == '.py':
            extra[str(entry)] = entry.read_binary()
        elif entry.name == 'LICENSE':
            extra['websockets/LICENSE'] = entry.read_binary()
    if 'websockets/LICENSE' not in extra:
        raise ValueError('missing websockets license')
    return base.build(extra)


def workbench():
    # Every tab addresses one immutable device, even when another tab switches devices.
    html = base.mobile().decode()
    page = '/d/__WA_DEVICE_ID__'
    start = html.index('  const $=id=>document.getElementById(id);')
    main = html[start:].replace('localStorage', 'deviceLocal').replace('sessionStorage', 'deviceSession')
    script = (SOURCE/'workspace.js').read_text()
    html = html[:start] + script + '\n' + main
    link = '<a style="color:var(--accent);font-size:13px;white-space:nowrap;text-decoration:none" href="/">我的设备</a>'
    overrides = [
        ("function machineUrl(path,id=currentMachine){return ",
         "function machineUrl(path,id=currentMachine){return (path.startsWith('/api/codex/')||path==='/api/preferences'||path==='/api/sidebar'?'"
         +page+"':'') + ("),
        ("+'machine='+encodeURIComponent(id):path}", "+'machine='+encodeURIComponent(id):path)}"),
        ("frame.src='/';", "frame.src='"+page+"';"),
        ("'workanywhere-draft-assets'", "'workanywhere-draft-assets-__WA_DEVICE_ID__'"),
        ("indexedDB.open('workanywhere',", "indexedDB.open('workanywhere-__WA_DEVICE_ID__',"),
        ("indexedDB.deleteDatabase('workanywhere')", "indexedDB.deleteDatabase('workanywhere-__WA_DEVICE_ID__')"),
        ('<button id="settingsButton"', link+'<button id="settingsButton"')
    ]
    for before, after in overrides:
        if html.count(before) != 1:
            raise ValueError('Check connected workspace compatibility: ' + before)
        html = html.replace(before, after)
    return html


def build(output):
    installer = client()
    html = workbench()
    files = []
    for module in ('server.py', 'auth.py', 'store.py', 'relay.py', 'wire.py', 'requirements.txt',
                   'static/index.html', 'static/connect.js', 'static/connect.css'):
        files.append((module, (SOURCE/module).read_bytes()))
    files.extend([('workspace_routes.py', (base.PERSONAL/'workspace_routes.py').read_bytes()),
                  ('static/workspace.html', html.encode()), ('static/install.sh', installer)])
    files.extend(('static/'+k, data) for k, data in base.assets().items())
    files.extend((name, (SOURCE/name).read_bytes()) for name in ('connect.service', 'nginx.conf', 'site.nginx.example'))
    files.append(('README.md', (base.ROOT/'docs/CONNECT.md').read_bytes()))
    package = output.with_suffix('.tar.gz')
    output.mkdir(parents=True, exist_ok=True)
    with gzip.GzipFile(str(package), mode='wb', mtime=0) as compressed, tarfile.open(fileobj=compressed, mode='w') as bundle:
        for name, data in files:
            target = output/name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            entry = tarfile.TarInfo('workanywhere-connect/'+name)
            entry.size = len(data)
            bundle.addfile(entry, io.BytesIO(data))
    checksum = hashlib.sha256(package.read_bytes()).hexdigest()
    Path(str(package)+'.sha256').write_text(f'{checksum}  {package.name}\n')
    print(f'{package}  SHA256 {checksum}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=base.ROOT/'dist/workanywhere-connect')
    build(parser.parse_args().output)
