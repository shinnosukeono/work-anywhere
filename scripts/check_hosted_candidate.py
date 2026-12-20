"""Probe a staged copy of this machine's bridge on a temporary loopback port.

No live config, keys, history or tasks are used. The only input from the
installed agent is its Python module directory. Nothing is activated here.
"""
import base64
import hashlib
import http.client
import importlib.util
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer


def check(stage):
    agent = Path.home()/'.local/share/workanywhere'
    candidate = stage/'candidate/claude_bridge.py'
    record = json.loads((stage/'candidate/manifest.json').read_bytes())
    name = record['machine']
    for key, directory in (('expected',agent), ('sha256',candidate.parent)):
        for module in record['files']:
            path = directory/module
            digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
            if digest!=record[key][module]:
                raise RuntimeError('Bridge or staged file changed: '+module)
    sys.path[:0]=[str(candidate.parent),str(agent)]
    sys.path.append(str(stage/'wa_hosted_v2/deps'))
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    with tempfile.TemporaryDirectory() as tmp:
        home=Path(tmp)
        os.environ['HOME']=tmp
        os.chdir(tmp)
        data=home/'.config/workanywhere'
        data.mkdir(mode=0o700,parents=True)
        token=secrets.token_urlsafe(32)
        (data/'token').write_text(token)
        config=data/'config.json'
        config.write_text(json.dumps(dict(project_root=tmp,project_name='fixture',device_name=name,
            state_file=str(data/'state.json'),token_file=str(data/'token'),claude='/bin/false')))
        os.environ['WORKANYWHERE_CONFIG']=str(config)
        subprocess.run([sys.executable,'-I',str(stage/'wa_hosted_v2'),'prepare'],stdout=subprocess.DEVNULL,check=True)
        spec=importlib.util.spec_from_file_location('probe_bridge',candidate)
        bridge=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bridge)
        bridge.snapshot=lambda **kwargs: dict(online=True,device=name,projects=[{'name':'temporary-fixture'}])
        server=ThreadingHTTPServer(('127.0.0.1',0),bridge.Handler)
        threading.Thread(target=server.serve_forever,daemon=True).start()

        def request(path,body=None,auth=True,expected=200):
            client=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            try:
                headers={'Content-Type':'application/octet-stream'}
                if auth:
                    headers['X-Voiceide-Bridge-Token']=token
                client.request('GET' if body is None else 'POST',path,body,headers)
                result=client.getresponse()
                if result.status!=expected:
                    raise RuntimeError(f'Unexpected response {result.status} for {path}')
                return result.read()
            finally:
                client.close()

        secret=json.loads((data/'e2ee/device.json').read_bytes())['key']
        info=b'Work Anywhere Connect/e2ee/v1'

        def encrypted(target,body=None):
            salt=request('/e2ee/challenge',b'')+secrets.token_bytes(32)
            raw=base64.urlsafe_b64decode(secret+'=')
            cipher=AESGCM(HKDF(hashes.SHA256(),32,salt,info).derive(raw))
            plain=json.dumps(dict(target=target,method='GET' if body is None else 'POST')).encode()+b'\n'+(body or b'')
            packet=salt+cipher.encrypt(bytes(12),plain,info+b'/request')
            reply=request('/e2ee',packet)
            if b'temporary-fixture' in reply:
                raise RuntimeError('Unsealed response')
            request('/e2ee',packet,expected=400)
            result=cipher.decrypt((1).to_bytes(12,'big'),reply,info+b'/response')
            meta,content=result.split(b'\n',1)
            if json.loads(meta)['status']!=200:
                raise RuntimeError('Inner request failed')
            return json.loads(content)

        try:
            request('/e2ee',auth=False,expected=403)
            assert json.loads(request('/projects'))['device']==name
            assert not encrypted('/api/e2ee/verify')['active']
            (data/'e2ee/required').write_text('{}')
            request('/projects',expected=423)
            request('/account-login',b'{}',expected=423)
            assert encrypted('/api/e2ee/verify')['active']
            assert encrypted('/api/codex/projects')['projects'][0]['name']=='temporary-fixture'
            assert encrypted('/api/codex/pin',b'{"thread":"test","pinned":true}')['pinned_threads']==['test']
            assert not encrypted('/api/codex/private-notices?machine=local')['enabled']
            assert encrypted('/api/codex/private-notices',b'{"enabled":true}')['enabled']
            assert set(json.loads(request('/e2ee/notice')))=={'session','change'}
            tid = '12345678-5555-4321-8888-223456789012'
            bridge.STATE['threads'][tid] = dict(id=tid,provider='claude',title='temporary-fixture',cwd=tmp)
            assert encrypted('/api/codex/threads/'+tid+'/delete?machine=local',b'{}')==dict(deleted=True,thread_id=tid)
            print(name, 'isolated bridge candidate OK: pairing, projects, pins, notices, deletion, replay, plaintext rejection')
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run without optimization')
    check(Path(__file__).resolve().parent)
