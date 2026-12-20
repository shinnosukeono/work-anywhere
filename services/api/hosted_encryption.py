"""Authenticated opaque relay for directly owned, enrolled SSH bridges."""
import hashlib
import html
import http.client
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import workbench_ui
from login_page import LANGUAGE_RUNTIME

MAX_ENVELOPE = 32*1024*1024 + 16384
PAGE = re.compile(r'/d/([a-f0-9]{24})')
ROUTE = re.compile(r'/d/([a-f0-9]{24})/api/e2ee(/challenge)?')
BINARY = 'application/octet-stream'


def machines(handler):
    workspace = handler.workspace()
    if not workspace:
        return {}
    login, _ = workspace
    # Only direct ownership or the owner's fixed 217 -> 130 route. Never
    # resolve a user-provided path, discovered relay or guest share.
    if login != 'jontyhuang':
        return {}
    owned = {m['id']: m for m in handler.own_machines() if m['id'] in ('217', '218', '130')}
    if '217' in owned and '130' not in owned:
        owned['130'] = dict(owned['217'], id='130', label='130', via_217=True)
    return {hashlib.sha256(f'wa-ssh:{login}:{name}'.encode()).hexdigest()[:24]: m
            for name, m in owned.items()}


def upstream(machine, method, target, body=None):
    url = urlsplit(machine['base'])
    if url.hostname != '127.0.0.1' or url.scheme != 'http' or not url.port:
        raise ValueError()
    if machine.get('via_217'):
        if machine['id'] != '130' or (method, target) not in (
                ('GET', '/e2ee'), ('POST', '/e2ee/challenge'), ('POST', '/e2ee')):
            raise ValueError()
        target = '/relay/130' + target
    headers = {'X-Voiceide-Bridge-Token': machine['token_file'].read_text(encoding='ascii').strip(),
               'Content-Type': BINARY, 'Connection':'close'}
    client = http.client.HTTPConnection('127.0.0.1', url.port, timeout=35 if body is not None else 2)
    try:
        client.request(method, target, body, headers)
        return client, client.getresponse()
    except Exception:
        client.close()
        raise


def state(machine):
    try:
        client, response = upstream(machine, 'GET', '/e2ee')
        try:
            if response.status == 200:
                value = json.loads(response.read(512))
                if value.get('version') == 1 and value.get('device') == machine['id']:
                    return 'active' if value.get('active') is True else 'prepared'
        finally:
            client.close()
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        pass
    return 'unavailable'


def private_page(handler, body):
    handler._write_body(200, 'text/html; charset=utf-8', body.encode(), 'no-store', [
        ('Content-Security-Policy', "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
         "img-src 'self' data: blob:; frame-src 'self' blob:; base-uri 'none'; form-action 'self'; frame-ancestors 'self'"),
        ('Referrer-Policy','no-referrer'), ('X-Content-Type-Options','nosniff')])


def enrollment(handler, entries, *, refresh=False):
    # An unavailable device cannot attest to being unencrypted. Remember a
    # confirmed cutover across API restarts, separate from editable settings.
    marker = handler.preference_store.directory.parent/'hosted-e2ee'/'jontyhuang'
    try:
        marker.lstat()
        pinned = True
    except FileNotFoundError:
        pinned = False
    except OSError:
        pinned = True
    if pinned and not refresh:
        return True, {}
    states = {scope: state(machine) for scope,machine in entries.items()}
    if not pinned and 'active' in states.values():
        marker.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        marker.touch(mode=0o600, exist_ok=True)
        pinned = True
    return pinned, states


def selector(handler, entries, pinned, states):
    labels = {
        '加密工作台 · Work Anywhere': ['Encrypted workspace · Work Anywhere', '暗号化ワークスペース · Work Anywhere'],
        '加密工作台': ['Encrypted workspace', '暗号化ワークスペース'],
        '端到端加密 ›': ['End-to-end encrypted ›', 'エンドツーエンド暗号化 ›'],
        '等待配对 · 尚未启用 ›': ['Pairing pending · Inactive ›', 'ペアリング待ち · 無効 ›'],
        '离线或尚未安装 ›': ['Offline or not installed ›', 'オフラインまたは未導入 ›'],
    }
    if not pinned:
        labels['返回普通工作台'] = ['Back to workspace', 'ワークスペースに戻る']
    cards = []
    for scope, machine in entries.items():
        status = states[scope]
        label = {'active':'端到端加密', 'prepared':'等待配对 · 尚未启用', 'unavailable':'离线或尚未安装'}[status]
        name = html.escape(machine['label'])
        if name != machine['id']:
            name += ' · '+machine['id']
        cards.append(f'<a href="/d/{scope}"><strong translate="no">{name}</strong><span>{label} ›</span></a>')
    private_page(handler, '''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>加密工作台 · Work Anywhere</title>
<style>
body{margin:0;padding:24px;background:#f6f8fa;color:#1b3443;font:16px system-ui,sans-serif}
main{margin:14vh auto;max-width:420px}h1{font-size:24px;margin:6px 0 24px}
a{display:flex;align-items:center;justify-content:space-between;padding:20px 16px;border-radius:14px;background:white;
color:inherit;text-decoration:none;margin-bottom:12px;gap:12px;overflow-wrap:anywhere}
span,small{color:#146a56;font-size:14px}a:focus-visible,a:hover{outline:2px solid #146a56}
footer a{justify-content:center;background:transparent;color:#435663;font-size:14px}
</style><main><small>Work Anywhere</small><h1>加密工作台</h1>''' + ''.join(cards) +
        ('<footer><a href="/">返回普通工作台</a></footer>' if not pinned else '') + '</main><script>' +
        LANGUAGE_RUNTIME + '''
initLanguage(''' + json.dumps(labels, ensure_ascii=False) + ''');
</script></html>''')


def get(handler, url, root):
    path = url.path
    page = PAGE.fullmatch(path)
    if not page and path not in ('/secure','/api/devices','/','/inbox'):
        return False
    entries = machines(handler)
    if not entries or (page and page[1] not in entries):
        if path in ('/', '/inbox'):
            return False
        handler.send_json(404, {'error':'未找到此设备'})
        return True
    try:
        pinned, states = enrollment(handler, entries, refresh=path in ('/secure','/api/devices'))
    except OSError:
        handler.send_json(503, {'error':'无法保存加密状态，请重试'})
        return True
    if path in ('/', '/inbox'):
        if not pinned:
            return False
        handler._write_body(303, 'text/plain', b'', extra_headers=[('Location','/secure')])
    elif path == '/secure':
        selector(handler, entries, pinned, states)
    elif path == '/api/devices':
        handler.send_json(200, dict(devices=[dict(id=k, label=m['label'], device=m['id'], online=states[k]=='active', encrypted=True, state=states[k])
                                             for k,m in entries.items()]))
    else:
        scope = page[1]
        # The device provides bytes only, never HTML, scripts or response headers.
        try:
            body = workbench_ui.workbench(Path(root)/'apps/mobile', hosted=True)
        except (OSError, ValueError):
            handler.send_json(503, {'error':'加密工作台资源未就绪'})
            return True
        private_page(handler, body.replace('__WA_BASE__','').replace('__WA_DEVICE_ID__',scope)
                     .replace('__WA_DEVICE_NAME__', entries[scope]['id']).replace('__WA_E2EE__','required'))
    return True


def post(handler, origin):
    route = ROUTE.fullmatch(handler.path)
    if not route:
        return False
    machine = machines(handler).get(route[1])
    if not machine:
        handler.send_json(404, {'error':'未找到此设备'})
        return True
    if handler.headers.get_all('Origin') != [origin]:
        handler.send_json(403, {'error':'请求来源不匹配'})
        return True
    lengths = handler.headers.get_all('Content-Length', [])
    if (handler.headers.get_content_type() != BINARY or handler.headers.get('Transfer-Encoding')
            or handler.headers.get('Content-Encoding') or len(lengths)!=1
            or not re.fullmatch('[0-9]{1,9}', lengths[0]) or int(lengths[0])>MAX_ENVELOPE
            or (int(lengths[0]) != 0 if route[2] else int(lengths[0]) < 80)):
        handler.send_json(400, {'error':'加密请求格式无效'})
        return True
    streaming = False
    client = None
    try:
        body = handler.rfile.read(int(lengths[0]))
        if len(body) != int(lengths[0]) or machines(handler).get(route[1]) != machine:
            raise ValueError()
        client, response = upstream(machine, 'POST', '/e2ee'+(route[2] or ''), body)
        if response.status != 200 or response.headers.get_content_type() != BINARY:
            raise ValueError()
        # The existing relay forwards Content-Length but drops extension
        # headers. Only event streams have no length. The browser verifies
        # the opening record before dispatching events.
        relayed_stream = machine.get('via_217') and response.getheader('Content-Length') is None
        if not route[2] and (response.getheader('X-WA-Stream') == '1' or relayed_stream):
            streaming = True
            handler.close_connection = True
            handler.send_response(200)
            handler.send_header('Content-Type', BINARY)
            handler.send_header('X-Accel-Buffering','no')
            handler.send_header('Connection','close')
            handler.send_header('Cache-Control','no-store')
            handler.end_headers()
            while True:
                chunk = response.read1(65536)
                if (not chunk or machines(handler).get(route[1]) != machine
                        or handler.session_user() != 'jontyhuang'):
                    break
                handler.wfile.write(chunk)
                handler.wfile.flush()
        else:
            result = response.read(MAX_ENVELOPE+1)
            if not (len(result)==32 if route[2] else 16<=len(result)<=MAX_ENVELOPE):
                raise ValueError()
            handler._write_body(200, BINARY, result)
    except (ValueError, OSError, http.client.HTTPException):
        if not streaming:
            handler.send_json(502, {'error':'设备未连接或加密验证失败'})
    finally:
        if client:
            client.close()
    return True
