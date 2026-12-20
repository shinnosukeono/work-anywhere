"""Build the VPS application and the customer-only self-contained installer."""
import argparse
import base64
import gzip
import hashlib
import io
import re
from importlib.metadata import distribution
from pathlib import Path
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_installer as base

SOURCE = base.ROOT / 'services/connect'


def dependencies():
    ws = distribution('websockets')
    if ws.version != '15.0.1':
        raise ValueError('请使用 services/connect/requirements.txt 创建构建环境')
    extra = {n: (SOURCE/n).read_bytes() for n in ('wa_link.py', 'wire.py', 'e2ee.py', 'mac_launch.py', 'windows_launch.py')}
    for entry in ws.files:
        if str(entry).startswith('websockets/') and entry.suffix == '.py':
            extra[str(entry)] = entry.read_binary()
        elif entry.name == 'LICENSE':
            extra['websockets/LICENSE'] = entry.read_binary()
    if 'websockets/LICENSE' not in extra:
        raise ValueError('missing websockets license')
    return extra


def client():
    return base.build(dependencies())


def windows_installer(extra):
    payload = base.archive(extra)
    template = (SOURCE/'install.ps1').read_bytes()
    return template.replace(b'__PAYLOAD__', base64.encodebytes(payload).strip()).replace(
        b'__SHA256__', hashlib.sha256(payload).hexdigest().encode())


def workbench():
    # Every tab addresses one immutable device, even when another tab switches devices.
    html = base.mobile().decode()
    page = '__WA_BASE__/d/__WA_DEVICE_ID__'
    start = html.index('  const $=id=>document.getElementById(id);')
    main = html[start:].replace('localStorage', 'deviceLocal').replace('sessionStorage', 'deviceSession')
    # A single explicit transport for fetch, native image/PDF loads and SSE.
    main = re.sub(r'\bfetch\(', 'waTransport.request(', main)
    retry = "img.src=url+(url.includes('?')?'&':'?')+'retry='+Date.now()"
    if main.count(retry) != 2:
        raise ValueError('Check image retry requests')
    main = main.replace(retry, "waTransport.image(img,url+(url.includes('?')?'&':'?')+'retry='+Date.now())")
    script = (SOURCE/'workspace.js').read_text()
    html = html[:start] + script + '\n' + main
    link = '<a style="color:var(--accent);font-size:13px;white-space:nowrap;text-decoration:none" href="__WA_BASE__/">我的设备</a>'
    lock = ('<button type="button" id="waLock" hidden aria-label="已启用端到端加密，管理密钥" title="端到端加密">'
            '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
            'aria-hidden="true"><rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 1 1 8 0v3m-4 4v3"/></svg></button>')
    pairing = (SOURCE/'pairing.html').read_text()
    unlock = (SOURCE/'transport.js').read_text() + (SOURCE/'unlock.js').read_text()
    overrides = [
        ("<script>\n  window.waBootRecovery?.started();",
         pairing+'<script id="waWorkspace" type="text/plain">\n  window.waBootRecovery?.started();'),
        ("  window.waBootRecovery?.ready();\n</script>",
         "  window.waBootRecovery?.ready();\n</script>\n<script>"+unlock+"</script>"),
        ("new EventSource(machineUrl(", "new waTransport.Events(machineUrl("),
        ("img.src=context.downloadUrl;", "waTransport.image(img,context.downloadUrl);"),
        ("img.src=url;open.append(img);", "waTransport.image(img,url);open.append(img);"),
        ("await response.body?.cancel();const frame=document.createElement('iframe');",
         """if(waTransport.encrypted){
          if(response.headers.get('content-type')!=='application/pdf')throw Error('PDF 暂不可读取');
          const blob=await response.blob();
          if(version!==filePreviewVersion||!filePreviewCurrent(context))return;
          context.objectUrl=URL.createObjectURL(blob);
        }else await response.body?.cancel();
        const frame=document.createElement('iframe');"""),
        ("frame.src=url;body.replaceChildren(frame);", "frame.src=context.objectUrl||url;body.replaceChildren(frame);"),
        ("(await read('/api/devices')).devices.filter(d=>", "(await read('/api/devices')).devices.filter(d=>"
         "(waTransport.encrypted?d.id===connect.id:!d.encrypted)&&"),
        ("function machineUrl(path,id=currentMachine){return ",
         "function machineUrl(path,id=currentMachine){return (path.startsWith('/api/codex/')||path==='/api/preferences'||path==='/api/sidebar'?'"
         +page+"':'__WA_BASE__') + ("),
        ("+'machine='+encodeURIComponent(id):path}", "+'machine='+encodeURIComponent(id):path)}"),
        ("frame.src='/';", "frame.src='"+page+"';"),
        ("waTransport.request('/api/auth/session',", "waTransport.request('__WA_BASE__/api/auth/session',"),
        ("eventStream?.close();authRedirecting=true;", "eventStream?.close();authRedirecting=true;await clearConnectStorage();"),
        ('</head>', '<script src="__WA_BASE__/storage.js"></script></head>'),
        ('href="/manifest.webmanifest"', 'href="__WA_BASE__/manifest.webmanifest"'),
        ("'workanywhere-draft-assets'", "'workanywhere-draft-assets-__WA_DEVICE_ID__'"),
        ("indexedDB.open('workanywhere',", "indexedDB.open('workanywhere-__WA_DEVICE_ID__',"),
        ("indexedDB.deleteDatabase('workanywhere')", "indexedDB.deleteDatabase('workanywhere-__WA_DEVICE_ID__')"),
        ('<button id="settingsButton"', lock+link+'<button id="settingsButton"')
    ]
    for before, after in overrides:
        if html.count(before) != 1:
            raise ValueError('Check connected workspace compatibility: ' + before)
        html = html.replace(before, after)
    return html.replace('/assets/', '__WA_BASE__/assets/').replace(
        "location.replace('/login')", "location.replace('__WA_BASE__/login')")


def build(output):
    extra = dependencies()
    installer = base.build(extra)
    html = workbench()
    files = []
    for module in ('server.py', 'auth.py', 'store.py', 'relay.py', 'wire.py', 'requirements.txt',
                   'static/index.html', 'static/connect.js', 'static/connect.css', 'static/storage.js'):
        files.append((module, (SOURCE/module).read_bytes()))
    files.append(('release_info.py', (base.BRIDGE/'release_info.py').read_bytes()))
    files.append(('release_files.py', (base.ROOT/'services/api/release_files.py').read_bytes()))
    for name in ('svg_preview.py', 'file_preview.py'):
        files.append((name, (base.BRIDGE/name).read_bytes()))
    files.append(('user_preferences.py', (base.ROOT/'services/api/user_preferences.py').read_bytes()))
    files.extend([('workspace_routes.py', (base.PERSONAL/'workspace_routes.py').read_bytes()),
                  ('static/workspace.html', html.encode()), ('static/install.sh', installer),
                  ('static/install.ps1', windows_installer(extra))])
    files.extend(('static/'+k, data) for k, data in base.assets().items())
    files.extend((name, (SOURCE/name).read_bytes()) for name in (
        'connect.service', 'nginx.conf', 'site.nginx.example', 'connect-996.nginx'))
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
