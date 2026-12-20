"""A device owns one outbound WebSocket. No durable queue and no replay after a disconnect."""
import asyncio
from contextlib import suppress
import json
import secrets
import re
from urllib.parse import urlsplit, parse_qs

from aiohttp import web, WSMsgType

from wire import MAX_FRAME, MAX_BODY, EVENTS, SEALED, CHALLENGE, encrypted_route, allowed, pack, unpack
from svg_preview import static_svg, POLICY as SVG_POLICY
from file_preview import PreviewError

TYPES = {'application/json', 'application/octet-stream', 'image/jpeg', 'image/webp', 'image/png', 'image/gif'}
DISCONNECTED = '连接已断开，请先查看原会话确认结果，再决定是否重试'


class Peer:
    def __init__(self, ws):
        self.ws = ws
        self.pending = {}

    def disconnect(self):
        for queue in self.pending.values():
            while not queue.empty():
                queue.get_nowait()
            queue.put_nowait(({}, b''))

    async def receive(self):
        try:
            async for msg in self.ws:
                if msg.type != WSMsgType.BINARY:
                    break
                meta, body = unpack(msg.data)
                pending = self.pending.get(meta['id'])
                if pending is not None:
                    pending.put_nowait((meta, body))
        except (ValueError, TypeError, RecursionError, asyncio.QueueFull):
            await self.ws.close(code=1008)
        finally:
            self.disconnect()


class Relay:
    def __init__(self, auth):
        self.auth = auth
        self.peers = {}

    async def revoke(self, device):
        peer = self.peers.pop(device, None)
        if peer:
            peer.disconnect()
            await peer.ws.close(code=4003, message=b'revoked')

    async def close(self, app):
        for peer in list(self.peers.values()):
            peer.disconnect()
            await peer.ws.close(code=1001)

    async def link(self, req):
        if 'Origin' in req.headers:
            raise web.HTTPForbidden()
        self.auth.limit(('connect', req.remote), 120, 60)
        key = device_key(req)
        info = self.auth.db.authorize(key)
        if not info:
            raise web.HTTPForbidden()
        device = info['id']
        agents = tools(req.headers.get('X-Agents', '').split(','))
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=MAX_FRAME, compress=False)
        await ws.prepare(req)
        # Approval could have been revoked while the upgrade response was in flight.
        try:
            if self.auth.db.authorize(key) != info:
                raise web.HTTPUnauthorized()
        except web.HTTPUnauthorized:
            await ws.close(code=4003)
            return ws
        old, peer = self.peers.get(device), Peer(ws)
        peer.encrypted = req.headers.get('X-WA-E2EE') == '1'
        if self.auth.db.encrypted(device, enable=peer.encrypted) != peer.encrypted:
            await ws.close(code=4003)
            return ws
        platform = req.headers.get('X-WA-Platform')
        version = req.headers.get('X-WA-Version', '')
        peer.platform = platform if platform in ('Linux', 'macOS', 'Windows') else ''
        peer.version = version if re.fullmatch(r'[0-9]{4}(?:[.][0-9]{1,3}){3}', version) else ''
        self.peers[device] = peer
        self.auth.db.touch(device, agents)
        try:
            if old:
                old.disconnect()
                await old.ws.close(code=4001)
            await peer.receive()
        finally:
            if self.peers.get(device) is peer:
                self.peers.pop(device, None)
                self.auth.db.touch(device)
        return ws

    async def proxy(self, req):
        uid = self.auth.require(req)['id']
        device = req.match_info['device']
        target = '/api/' + req.match_info['operation']
        if req.query_string:
            target += '?' + req.rel_url.raw_query_string
        sealed = encrypted_route(req.method, target)
        if not sealed and not allowed(req.method, target):
            raise web.HTTPNotFound(text='不支持此操作')
        payload = await req.read() if req.method == 'POST' else b''
        if sealed:
            if req.content_type != 'application/octet-stream' or (target == CHALLENGE and payload):
                raise web.HTTPBadRequest()
        elif len(payload) > MAX_BODY:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_BODY, actual_size=len(payload))
        # Check both session and ownership after reading potentially slow uploads.
        if self.auth.require(req)['id'] != uid:
            raise web.HTTPForbidden()
        label = self.auth.db.owned(uid, device)
        peer = self.peers.get(device)
        if not peer or peer.ws.closed:
            raise web.HTTPServiceUnavailable(text='设备离线，请检查客户端连接')
        if sealed != peer.encrypted:
            raise web.HTTPForbidden(text='设备加密设置已变更，请重新打开工作台')
        if len(peer.pending) >= 24:
            raise web.HTTPTooManyRequests(text='设备繁忙，请稍后重试')
        identity = secrets.token_hex(16)
        queue = peer.pending[identity] = asyncio.Queue(maxsize=128)
        stream = None
        try:
            await asyncio.wait_for(peer.ws.send_bytes(pack(identity, 'request', payload,
                                           method=req.method, target=target)), 15)
            meta, body = await asyncio.wait_for(queue.get(), 35)
            if self.peers.get(device) is not peer or self.auth.require(req)['id'] != uid:
                raise web.HTTPForbidden()
            if meta.get('kind') == 'response':
                mime, status = meta.get('mime'), meta.get('status')
                if type(status) != int or not (200 <= status <= 299 or 400 <= status <= 599):
                    raise web.HTTPBadGateway(text='设备返回异常')
                if sealed:
                    if status != 200 or mime != 'application/octet-stream':
                        raise web.HTTPBadGateway()
                    return web.Response(body=body, content_type=mime)
                # Reconstruct disposition only for authorized binary reads. The device
                # cannot supply response headers or serve active content on the web origin.
                resource = urlsplit(target)
                if status == 200 and req.method == 'GET':
                    if resource.path.endswith('/vector'):
                        if mime != 'image/svg+xml':
                            raise web.HTTPBadGateway(text='设备未返回有效的 SVG 图片')
                        try:
                            safe = static_svg(body)
                        except PreviewError:
                            raise web.HTTPBadGateway(text='设备返回的 SVG 无法安全预览，请下载原文件') from None
                        return web.Response(body=safe, content_type=mime, headers={
                            'Content-Disposition':'inline', 'Content-Security-Policy':SVG_POLICY,
                            'Cross-Origin-Resource-Policy':'same-origin', 'X-Frame-Options':'DENY'})
                    pdf = resource.path.endswith('/pdf')
                    download = resource.path.endswith('/download')
                    attachment = '/attachments/' in resource.path and mime == 'application/octet-stream'
                    if pdf or download or attachment:
                        if pdf:
                            if mime != 'application/pdf' or not body.startswith(b'%PDF-'):
                                raise web.HTTPBadGateway(text='设备未返回有效的 PDF')
                        elif mime != 'application/octet-stream':
                            raise web.HTTPBadGateway(text='设备未返回原文件')
                        inline = pdf and parse_qs(resource.query).get('download', ['0'])[0] != '1'
                        return web.Response(body=body, content_type=mime,
                                            headers={'Content-Disposition': 'inline' if inline else 'attachment'})
                if mime not in TYPES:
                    raise web.HTTPBadGateway(text='设备返回异常')
                if status == 200 and req.method == 'GET' and urlsplit(target).path == '/api/codex/projects':
                    try:
                        projects = json.loads(body)
                        if not isinstance(projects, dict):
                            raise ValueError()
                        projects.update(device=label, machine='local', machines=[{'id':'local','label':label}])
                        return web.json_response(projects)
                    except (ValueError, RecursionError):
                        raise web.HTTPBadGateway(text='无法读取设备项目')
                return web.Response(status=status, body=body, content_type=mime)
            if meta.get('kind') != 'stream' or urlsplit(target).path not in (EVENTS, SEALED):
                raise web.HTTPBadGateway(text=DISCONNECTED)
            mime = 'application/octet-stream' if sealed else 'text/event-stream'
            stream = web.StreamResponse(headers={'Content-Type': mime, 'X-Accel-Buffering': 'no'})
            await stream.prepare(req)
            if sealed:
                await stream.write(body)
            while self.peers.get(device) is peer:
                msg, chunk = await asyncio.wait_for(queue.get(), 35)
                if msg.get('kind') != 'chunk' or not self.auth.db.browser(self.auth.token(req)):
                    break
                await stream.write(chunk)
            return stream
        except (OSError, asyncio.TimeoutError):
            if stream is not None:
                return stream
            raise web.HTTPBadGateway(text=DISCONNECTED)
        finally:
            peer.pending.pop(identity, None)
            if stream is not None and not peer.ws.closed:
                with suppress(OSError, asyncio.TimeoutError):
                    await asyncio.wait_for(peer.ws.send_bytes(pack(identity, 'cancel')), 2)


def device_key(req):
    header = req.headers.get('Authorization', '')
    if not header.startswith('Bearer ') or len(header) != 50:
        raise web.HTTPUnauthorized()
    return header[7:]


def tools(names):
    if not isinstance(names, list) or not 1 <= len(names) <= 3 or any(n not in ('codex', 'claude', 'gemini') for n in names):
        raise web.HTTPBadRequest(text='工具列表无效')
    return sorted(set(names))
