"""Run one VPS process behind a TLS reverse proxy. See docs/CONNECT.md."""
import argparse
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

from aiohttp import web

from auth import Auth
from store import Store
from relay import Relay, device_key, tools
from wire import MAX_BODY

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / 'static'


def label(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 60 or not value.isprintable():
        raise web.HTTPBadRequest(text='设备名称需为 1 到 60 个可显示字符')
    return value.strip()


async def form(req):
    raw = await req.content.readexactly(req.content_length) if req.content_length and req.content_length <= 4096 else b''
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or any(not isinstance(v, str) and not (k == 'agents' and isinstance(v, list))
                                             for k, v in data.items()):
            raise ValueError()
        return data
    except (ValueError, RecursionError):
        raise web.HTTPBadRequest(text='请求格式错误')


def create(origin, state, demo=False):
    parsed = urlsplit(origin)
    if not re.fullmatch(r'https?://[a-z0-9][a-z0-9.-]*(?::[0-9]+)?', origin) or parsed.port in (0, 443, 80):
        raise ValueError('请使用完整站点地址，不含路径、尾斜杠或默认端口')
    if (demo or parsed.scheme != 'https') and parsed.hostname not in ('127.0.0.1', 'localhost'):
        raise ValueError('测试邮箱或 HTTP 模式仅限本机')
    if not demo and not (os.getenv('WA_SMTP_HOST') and os.getenv('WA_MAIL_FROM')):
        raise ValueError('请配置 WA_SMTP_HOST 和 WA_MAIL_FROM。仅本机测试可使用 --demo')
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    if state.is_symlink() or state.stat().st_uid != os.getuid() or state.stat().st_mode & 0o077:
        raise ValueError('请使用本人所有、权限为 700 的独立数据目录')
    db = Store(state/'connect.sqlite')
    auth = Auth(db, origin, state/'test-mail.txt' if demo else None)
    relay = Relay(auth)
    workspace = (STATIC/'workspace.html').read_text()
    installer = (STATIC/'install.sh').read_bytes()

    @web.middleware
    async def guard(req, handler):
        try:
            if req.headers.getall('Host', []) != [parsed.netloc]:
                raise web.HTTPForbidden(text='站点地址不匹配')
            if req.method not in ('GET', 'POST'):
                raise web.HTTPMethodNotAllowed(req.method, ['GET', 'POST'])
            if req.headers.get('Content-Encoding') or req.headers.get('Transfer-Encoding'):
                raise web.HTTPBadRequest(text='不支持这种请求编码')
            if req.method == 'POST':
                if req.content_type != 'application/json':
                    raise web.HTTPUnsupportedMediaType()
                if req.path != '/link/claim' and req.headers.getall('Origin', []) != [origin]:
                    raise web.HTTPForbidden(text='请求来源不匹配')
            # Only a loopback proxy that overwrites this header is used in production.
            if not demo and req.headers.get('X-Real-IP'):
                req = req.clone(remote=req.headers['X-Real-IP'])
            response = await handler(req)
        except web.HTTPException as error:
            if error.status < 400:
                response = error
            else:
                response = web.json_response({'error': error.text or '请求失败'}, status=error.status)
        return response

    async def headers(req, response):
        response.headers.update({'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
            'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'SAMEORIGIN'})
        scripts = "'self' 'unsafe-inline'" if req.path.startswith('/d/') and '/api/' not in req.path else "'self'"
        response.headers['Content-Security-Policy'] = (
            f"default-src 'self'; script-src {scripts}; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "frame-src 'self' blob:; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")

    auth_pages = ('/login', '/register', '/reset-password')

    async def page(req):
        user = db.browser(auth.token(req))
        if not user and req.path not in auth_pages:
            raise web.HTTPSeeOther('/login')
        if user and req.path in auth_pages:
            raise web.HTTPSeeOther('/')
        if req.match_info.get('device'):
            device = req.match_info['device']
            db.owned(user['id'], device)
            return web.Response(text=workspace.replace('__WA_DEVICE_ID__', device), content_type='text/html')
        return web.FileResponse(STATIC/'index.html')

    async def session(req):
        user = db.browser(auth.token(req))
        return web.json_response(dict(username=user['email'] if user else None, remembered=bool(user),
                                      providers=list(auth.providers), demo=demo))

    async def accounts(req):
        return await auth.handle(req, req.match_info['op'], await form(req))

    async def listing(req):
        user = auth.require(req)
        rows, pending = db.state(user['id'])
        for row in rows:
            row['online'] = row['id'] in relay.peers
        if pending:
            pending['command'] = (f"curl -fsS {origin}/install.sh | bash -s -- --server {origin} "
                                  f"--pair {pending['ticket']} --autostart")
        return web.json_response(dict(devices=rows, pending=pending, now=int(time.time()), email=user['email']))

    async def devices(req):
        data = await form(req)
        uid = auth.require(req)['id']
        op = req.match_info['op']
        auth.limit(('manage', uid), 80)
        if op == 'invite':
            db.invite(uid)
        elif op == 'cancel':
            db.cancel(uid, data.get('ticket', ''))
        elif op == 'confirm':
            device = db.confirm(uid, data.get('ticket', ''), data.get('code', ''))
            return web.json_response({'device': device})
        else:
            device = data.get('device', '')
            db.change(uid, device, label(data.get('label')) if op == 'rename' else None)
            if op == 'revoke':
                await relay.revoke(device)
        return web.json_response({'ok': True})

    async def claim(req):
        if 'Origin' in req.headers:
            raise web.HTTPForbidden()
        auth.limit(('pair', req.remote), 40)
        data = await form(req)
        return web.json_response(db.claim(data.get('ticket', ''), label(data.get('label')), tools(data.get('agents'))))

    async def approval(req):
        auth.limit(('approval', req.remote), 1200)
        current = db.authorize(device_key(req))
        return web.json_response({'approved': bool(current)})

    async def download(req):
        auth.limit(('download', req.remote), 60)
        return web.Response(body=installer, content_type='text/plain')

    async def asset(req):
        return web.FileResponse(STATIC/req.match_info['name'])

    async def manifest(req):
        return web.json_response(dict(name='Work Anywhere', start_url='/', display='standalone'))

    app = web.Application(client_max_size=MAX_BODY+1, middlewares=[guard])
    app.on_response_prepare.append(headers)
    app.on_shutdown.append(relay.close)
    app.add_routes([
        web.get('/', page), *(web.get(path, page) for path in auth_pages),
        web.get('/d/{device:[a-f0-9]{24}}', page),
        web.get('/install.sh', download), web.get('/manifest.webmanifest', manifest),
        web.get('/{name:connect\\.(js|css)}', asset),
        web.get('/api/auth/session', session),
        web.post('/api/auth/{op:login|register|reset|code|logout}', accounts),
        web.get('/oauth/{provider:github|google}', auth.oauth),
        web.get('/oauth/{provider:github|google}/callback', auth.oauth),
        web.get('/api/devices', listing),
        web.post('/api/devices/{op:invite|confirm|cancel|revoke|rename}', devices),
        web.post('/link/claim', claim), web.get('/link/approval', approval), web.get('/link/socket', relay.link),
        web.route('*', '/d/{device:[a-f0-9]{24}}/api/{operation:.*}', relay.proxy),
        web.static('/assets/', STATIC/'assets')
    ])
    return app


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('--origin', default=os.getenv('WA_ORIGIN', ''))
    parser.add_argument('--port', type=int, default=int(os.getenv('WA_PORT', '19770')))
    parser.add_argument('--state', type=Path, default=Path(os.getenv('WA_STATE', '~/.local/share/wa-vps')).expanduser())
    parser.add_argument('--demo', action='store_true', help='only on loopback, write local verification mail to test-mail.txt')
    args = parser.parse_args()
    origin = args.origin or (f'http://127.0.0.1:{args.port}' if args.demo else '')
    if args.demo:
        print('本机测试邮箱文件', args.state/'test-mail.txt', flush=True)
    web.run_app(create(origin, args.state, args.demo), host='127.0.0.1', port=args.port, access_log=None,
                shutdown_timeout=4)
