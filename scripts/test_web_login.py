"""Exercise the production Nginx auth routes with disposable credentials.

Requires Docker, openssl and Python 3.10+. Set PLAYWRIGHT_MODULE to also run
mobile/desktop browser checks. Only temporary files and a disposable local
Nginx container are used; no cloud service or real credentials are accessed.
"""
import base64
import http.client
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'services/api'))
from web_sessions import COOKIE_NAME, SessionStore


def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def main():
    with tempfile.TemporaryDirectory(prefix='workanywhere-auth-test-') as directory:
        fixture = Path(directory)
        fixture.chmod(0o755)
        os.environ['VOICEIDE_PREFERENCES'] = str(fixture/'preferences')
        os.environ['VOICEIDE_TEAM_SHARES'] = str(fixture/'team.sqlite')
        os.environ['VOICEIDE_SUPER_AGENT'] = str(fixture/'super-agent.sqlite')
        os.environ['VOICEIDE_PLANS'] = str(fixture/'plans.sqlite')
        import app

        class TestHandler(app.Handler):
            update_headers = None

            def do_GET(self):
                if self.path.startswith('/updates/'):
                    type(self).update_headers = dict(self.headers)
                super().do_GET()

            def log_message(self, *args):
                pass

            def handle(self):
                try:
                    super().handle()
                except ConnectionError:
                    pass  # Browser close/reload cancels in-flight reads.

        tls_port, http_port = port(), port()
        origin = f'https://localhost:{tls_port}'
        workspaces = fixture / 'workspaces.json'
        workspaces.write_text(json.dumps({'alice': {'bridge_port': port(), 'bridge_token_file': str(fixture / 'token')},
                                         'bob': {}, app.OWNER_USER: {}, '测试': {}}))
        (fixture / 'token').write_text('synthetic-test-token')
        app.WORKSPACES = workspaces
        app.REGISTRY = fixture / 'registry.json'
        app.REGISTRY.write_text('{}')
        app.Handler.session_store = SessionStore(fixture / 'sessions.sqlite3')
        app.Handler.allowed_origin = origin
        app.Handler.allowed_sidebar_origin = origin
        app.ALLOWED_ORIGIN = origin
        releases = fixture/'releases/personal'
        releases.mkdir(parents=True)
        package = 'v2026.12.20.1-0123456789ab.pyz'
        payload = b'isolated package fixture'
        (releases/package).write_bytes(payload)
        (releases/'stable.json').write_text(json.dumps({'version':'2026.12.20.1'}))
        os.environ['VOICEIDE_UPDATE_RELEASES'] = str(releases.parent)
        server = app.ApiHTTPServer(('127.0.0.1', 0), TestHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        password = 'test-only-password'
        hashed = subprocess.check_output(['openssl', 'passwd', '-apr1', '-stdin'],
                                         input=(password + '\n').encode()).decode().strip()
        (fixture / 'htpasswd').write_text(''.join(f'{name}:{hashed}\n' for name in ['alice', 'bob', app.OWNER_USER, '测试']))
        (fixture / 'htpasswd').chmod(0o644)
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                        '-subj', '/CN=localhost', '-keyout', str(fixture / 'key.pem'),
                        '-out', str(fixture / 'cert.pem')], check=True, capture_output=True)
        site = (ROOT / 'deploy/996.nginx').read_text()
        for old, new in [('listen 80;', f'listen 127.0.0.1:{http_port};'),
                         ('listen [::]:80;', ''), ('listen 443 ssl;', f'listen 127.0.0.1:{tls_port} ssl;'),
                         ('listen [::]:443 ssl;', ''),
                         ('/etc/letsencrypt/live/996.oridock.com/fullchain.pem', '/fixture/cert.pem'),
                         ('/etc/letsencrypt/live/996.oridock.com/privkey.pem', '/fixture/key.pem'),
                         ('/etc/nginx/voiceide.htpasswd', '/fixture/htpasswd'),
                         ('127.0.0.1:18996', f'127.0.0.1:{server.server_port}'),
                         ('rate=10r/m', 'rate=1000r/s')]:
            site = site.replace(old, new)
        (fixture / 'site.conf').write_text(site)
        (fixture / 'nginx.conf').write_text('events {}\nhttp { access_log off; include /fixture/site.conf; }\n')
        container = 'workanywhere-auth-test-' + uuid.uuid4().hex[:8]
        def request(path, method='GET', payload=None, headers=None):
            conn = http.client.HTTPSConnection('localhost', tls_port, timeout=10,
                                               context=ssl._create_unverified_context())
            conn.request(method, path, json.dumps(payload) if payload is not None else None, headers or {})
            res = conn.getresponse()
            result = res.status, dict(res.getheaders()), res.read()
            conn.close()
            return result
        def basic(user, secret=password):
            return 'Basic ' + base64.b64encode(f'{user}:{secret}'.encode()).decode()
        def login(user, remember=True, secret=password):
            return request('/api/auth/login', 'POST', {'remember': remember},
                           {'Origin': origin, 'Content-Type': 'application/json', 'Authorization': basic(user, secret)})
        try:
            subprocess.run(['docker', 'run', '--rm', '-d', '--name', container, '--network', 'host',
                            '--memory', '128m', '--cpus', '1', '-v', f'{fixture}:/fixture:ro',
                            'nginx:stable-alpine', 'nginx', '-c', '/fixture/nginx.conf', '-g', 'daemon off;'],
                           check=True, capture_output=True)
            for _ in range(50):
                try:
                    request('/login')
                    break
                except OSError:
                    time.sleep(.1)
            else:
                raise AssertionError('Nginx did not start')
            subprocess.run(['docker', 'exec', container, 'nginx', '-t', '-c', '/fixture/nginx.conf'], check=True)
            assert request('/')[0] == 302
            assert request('/api/health', headers={'X-WorkAnywhere-User': app.OWNER_USER})[0] == 401
            for path in ('/api/auth/verify', '/_wa_verify'):
                assert request(path)[0] == 404
            # The production template exposes only the API's release allowlist.
            status, headers, body = request('/updates/personal/stable.json', headers={
                'Cookie':'private=test', 'Authorization':basic('alice'),
                'X-WorkAnywhere-User':app.OWNER_USER,'X-WorkAnywhere-Login':'1'})
            assert status == 200 and json.loads(body)['version'] == '2026.12.20.1'
            for name in ('Cookie','Authorization','X-WorkAnywhere-User','X-WorkAnywhere-Login'):
                assert not TestHandler.update_headers.get(name), name
            assert request('/updates/personal/'+package)[2] == payload
            for path in ('/updates/personal/.env','/updates/unknown/stable.json',
                         '/updates/personal/missing.pyz','/updates/personal/nested/stable.json'):
                assert request(path)[0] == 404, path
            assert request('/updates/personal/stable.json','POST',{})[0] == 403
            status, headers, _ = login('alice', secret='wrong')
            assert status == 403, status
            status, headers, _ = login('alice')
            assert status == 200 and 'Max-Age=2592000' in headers['Set-Cookie']
            alice_cookie = headers['Set-Cookie'].split(';')[0]
            assert request('/api/health', headers={'Cookie': alice_cookie})[0] == 200
            # Cookie identity wins over supplied Basic credentials and user headers.
            assert request('/api/projects', headers={'Cookie': alice_cookie,
                'Authorization': basic(app.OWNER_USER), 'X-WorkAnywhere-User': app.OWNER_USER})[0] == 403
            assert request('/api/health', headers={'Cookie': alice_cookie, 'Authorization': basic('bob', 'wrong')})[0] == 200
            status, headers, _ = login('bob', remember=False)
            assert status == 200 and 'Max-Age=' not in headers['Set-Cookie']
            bob_cookie = headers['Set-Cookie'].split(';')[0]
            assert 'bob 的工作区' in request('/', headers={'Cookie': bob_cookie})[2].decode()
            status, headers, _ = login('测试')
            assert status == 200
            assert '测试 的工作区' in request('/', headers={'Cookie': headers['Set-Cookie'].split(';')[0]})[2].decode()
            # The current template accepts Basic credentials only at the login endpoint.
            assert request('/api/health', headers={'Authorization': basic('alice')})[0] == 401
            assert request('/api/health', headers={'Authorization': basic('alice', 'wrong')})[0] == 401
            assert request('/api/codex/projects/11111111-1111-1111-1111-111111111111/threads',
                'POST', {'confirmed': True, 'text': 'synthetic test'},
                {'Content-Type': 'application/json', 'Origin':origin,'Cookie':bob_cookie})[0] == 503
            # The old cached Basic password must not undo a browser logout.
            browser_cookie = '__Host-workanywhere-browser=1'
            assert request('/api/health', headers={'Cookie': browser_cookie, 'Authorization': basic('alice')})[0] == 401
            status, _, _ = request('/api/auth/logout', 'POST', {}, {'Cookie': alice_cookie,
                'Origin': origin, 'Content-Type': 'application/json'})
            assert status == 200
            assert request('/api/health', headers={'Cookie': alice_cookie})[0] == 401
            print('Nginx integration: public update allowlist, cookie login, identity isolation, Unicode accounts and logout passed', flush=True)
            if os.environ.get('PLAYWRIGHT_MODULE'):
                subprocess.run(['node', str(ROOT / 'scripts/test_web_login.cjs')], check=True, cwd=ROOT,
                               env={**os.environ, 'LOGIN_TEST_ORIGIN': origin, 'LOGIN_TEST_PASSWORD': password})
        except Exception:
            subprocess.run(['docker', 'logs', '--tail', '20', container])
            raise
        finally:
            subprocess.run(['docker', 'rm', '-f', container], capture_output=True)
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    main()
