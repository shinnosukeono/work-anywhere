"""Exercise two distinct SSH bridge handlers behind the real main API, with test keys only."""
import base64
import hashlib
import http.client
import importlib.util
import json
import os
import pty
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

import build_hosted_e2ee as kit

ROOT = kit.ROOT
INFO = b'Work Anywhere Connect/e2ee/v1'
sys.path[:0] = [str(ROOT/'services/api'),str(ROOT/'services/bridge')]


def load(path, **env):
    with patch.dict(os.environ, env):
        spec = importlib.util.spec_from_file_location('test_'+path.stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


class Hosted(unittest.TestCase):
    def start(self, handler):
        server = ThreadingHTTPServer(('127.0.0.1',0), handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        return server.server_port

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.kit = self.root/'kit'
        kit.build(self.kit)
        sys.path.insert(0,str(self.kit))
        self.addCleanup(sys.path.remove,str(self.kit))
        self.devices, self.keys, self.scopes = {}, {}, {}
        entries = []
        for name in ('217','218'):
            home = self.root/name
            data = home/'.config/workanywhere'
            data.mkdir(parents=True, mode=0o700)
            config = dict(project_root=str(home),project_name='private-'+name,device_name=name,claude='/bin/false',
                          token_file=str(data/'token'),state_file=str(data/'state.json'))
            (data/'token').write_text(secrets.token_urlsafe(32))
            (data/'config.json').write_text(json.dumps(config))
            self.cli(name,'prepare')
            self.keys[name] = json.loads((data/'e2ee/device.json').read_bytes())['key']
            self.scopes[name] = hashlib.sha256(f'wa-ssh:jontyhuang:{name}'.encode()).hexdigest()[:24]
            device = load(ROOT/'services/bridge/claude_bridge.py',WORKANYWHERE_CONFIG=str(data/'config.json'),HOME=str(home))
            device.snapshot = lambda *a, n=name, **k: dict(online=True,device=n,provider='multi',
                providers=[dict(id='claude',ready=True)],projects=[dict(id='12345678-5555-4321-8888-223456789012',
                name='private-'+n,root='/secret-'+n,provider='claude',threads=[])])
            self.devices[name] = device
            entries.append(dict(id=name,label=name,bridge_port=self.start(device.Handler),bridge_token_file=str(data/'token')))
        self.entries=entries
        self.registry = self.root/'workspaces.json'
        self.registry.write_text(json.dumps(dict(jontyhuang=dict(machines=entries),guest=dict(machines=[]))))
        api=load(ROOT/'services/api/app.py',VOICEIDE_WORKSPACES=str(self.registry),VOICEIDE_PREFERENCES=str(self.root/'prefs'))
        class TestProxy(api.Handler):
            def log_message(self,*args):
                pass
            def session_user(self):
                return 'jontyhuang'
            def workspace(self, **kwargs):
                if 'X-WorkAnywhere-User' not in self.headers:
                    self.headers['X-WorkAnywhere-User']='jontyhuang'
                return super().workspace(**kwargs)
        self.port = self.start(TestProxy)
        self.origin = api.ALLOWED_ORIGIN = 'http://127.0.0.1:'+str(self.port)

    def cli(self,name,action):
        return subprocess.run([sys.executable,'-I',str(self.kit/'wa_hosted'),action],
                              env=dict(os.environ,HOME=str(self.root/name)),capture_output=True,check=action=='prepare')

    def activate(self,name):
        (self.root/name/'.config/workanywhere/e2ee/required').write_text('{}')

    def request(self,path,data=None,*,user='jontyhuang',origin=None,expected=200,stream=False):
        conn=http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        headers={'X-WorkAnywhere-User':user, 'Origin':origin or self.origin,'Content-Type':'application/octet-stream'}
        conn.request('GET' if data is None else 'POST',path,data,headers)
        result=conn.getresponse()
        self.assertEqual(result.status,expected)
        if stream:
            self.addCleanup(conn.close)
            self.addCleanup(result.close)
            return result
        try:
            return result.read()
        finally:
            conn.close()

    def api(self,name):
        return '/d/'+self.scopes[name]+'/api/e2ee'

    def seal(self,name,path,payload=None,key=None):
        salt=self.request(self.api(name)+'/challenge',b'')+secrets.token_bytes(32)
        self.assertEqual(len(salt),64)
        raw=base64.urlsafe_b64decode((key or self.keys[name])+'=')
        cipher=AESGCM(HKDF(hashes.SHA256(),32,salt,INFO).derive(raw))
        meta=dict(method='GET' if payload is None else 'POST',target='/api/'+path)
        plain=json.dumps(meta).encode()+b'\n'+(json.dumps(payload).encode() if payload is not None else b'')
        return cipher,salt+cipher.encrypt(bytes(12),plain,INFO+b'/request')

    def get(self,name,path,payload=None,status=200):
        cipher,req=self.seal(name,path,payload)
        data=self.request(self.api(name),req)
        self.assertNotIn(b'private-',data)
        header,body=cipher.decrypt((1).to_bytes(12,'big'),data,INFO+b'/response').split(b'\n',1)
        self.assertEqual(json.loads(header)['status'],status)
        return json.loads(body)

    def test_prepare_and_restrict(self):
        for name in self.keys:
            self.assertNotEqual(self.cli(name,'enable').returncode,0)
            self.assertNotEqual(self.cli(name,'show').returncode,0)
            self.assertFalse(self.get(name,'e2ee/verify')['active'])
            _,data=self.seal(name,'codex/projects')
            self.request(self.api(name),data,expected=502)
            self.assertIn(b'private-',self.request('/api/codex/projects?machine='+name))
            self.activate(name)
            self.assertTrue(self.get(name,'e2ee/verify')['active'])
            self.request('/api/codex/projects?machine='+name,expected=423)
            data=self.get(name,'codex/projects?machine=local')
            self.assertEqual(data['device'],name)
            self.assertEqual(data['projects'][0]['name'],'private-'+name)
            self.get(name,'codex/projects?machine=other',status=404)
            self.get(name,'codex/relays',status=404)
            self.get(name,'codex/forward-deliveries',{},status=404)
            self.assertEqual(self.get(name,'preferences')['user'],name)
            self.assertEqual(self.get(name,'sidebar')['user'],name)
            prefs=self.get(name,'codex/projects/pin',dict(project='xyz',pinned=True,expected_user=name))
            self.assertEqual(prefs['pinned_projects'],['xyz'])
        self.request('/',expected=303)
        self.request('/secure',user='guest',expected=404)
        self.request(self.api('217')+'/challenge',b'',origin='https://invalid.test',expected=403)
        self.request(self.api('217')+'/challenge',b'',user='guest',expected=404)
        self.request(self.api('217')+'?machine=218',b'',expected=404)

    def test_entry_after_activation_and_disconnect(self):
        for path in ('/', '/inbox'):
            self.request(path)
        self.activate('217')
        self.request('/inbox',expected=303)
        self.entries[0]['bridge_token_file']=str(self.root/'unavailable')
        self.registry.write_text(json.dumps(dict(jontyhuang=dict(machines=self.entries),guest=dict(machines=[]))))
        for path in ('/', '/inbox'):
            self.request(path,expected=303)
            self.request(path,user='guest')
        self.assertNotIn('返回普通工作台'.encode(),self.request('/secure'))

    def test_local_activation_and_confidential_turn(self):
        name='217'
        self.assertFalse(self.get(name,'e2ee/verify')['active'])
        master,slave=pty.openpty()
        try:
            process=subprocess.Popen([sys.executable,'-I',str(self.kit/'wa_hosted'),'enable'],
                env=dict(os.environ,HOME=str(self.root/name)),stdin=slave,stdout=slave,stderr=subprocess.PIPE)
            os.write(master,b'217\n')
            _,err=process.communicate(timeout=10)
            self.assertEqual(process.returncode,0,err)
        finally:
            os.close(master)
            os.close(slave)
        self.assertTrue(self.get(name,'e2ee/verify')['active'])
        self.assertFalse(self.get('218','e2ee/verify')['active'])
        tid='1'*36
        path='codex/threads/'+tid+'/'
        bridge=self.devices[name]
        bridge.STATE['threads'][tid]={'id':tid,'cwd':str(self.root/name)}
        received=[]
        def turn(thread_id,payload,project):
            received.append((thread_id,payload))
            return {'id':'b'*32,'text':'sealed-reply'}
        bridge.post_turn=turn
        message={'text':'sealed-question','confirmed':True,'permission':'ask'}
        key,req=self.seal(name,path+'turns?machine=local',message)
        self.assertNotIn(b'sealed-question',req)
        reply=self.request(self.api(name),req)
        self.assertNotIn(b'sealed-reply',reply)
        raw=key.decrypt((1).to_bytes(12,'big'),reply,INFO+b'/response')
        self.assertEqual(json.loads(raw.split(b'\n',1)[0])['status'],202)
        self.assertEqual(json.loads(raw.split(b'\n',1)[1])['text'],'sealed-reply')
        self.request(self.api(name),req,expected=502)
        self.assertEqual(received,[(tid,message)])
        sample=b'%PDF-1.4\nprivate-document\n%%EOF\n'
        (self.root/name/'private.pdf').write_bytes(sample)
        key,req=self.seal(name,path+'pdf?path=private.pdf')
        self.assertNotIn(b'private.pdf',req)
        wire=self.request(self.api(name),req)
        self.assertNotIn(b'private-document',wire)
        raw=key.decrypt((1).to_bytes(12,'big'),wire,INFO+b'/response')
        self.assertEqual(raw.split(b'\n',1)[1],sample)
        # Loss of either activation marker, or of the entire key directory,
        # must never silently open the ordinary bridge.
        root=self.root/name/'.config/workanywhere/e2ee'
        (root/'required').unlink()
        self.request('/api/codex/projects?machine='+name,expected=423)
        self.assertTrue(self.get(name,'e2ee/verify')['active'])
        root.rename(root.with_name('unavailable'))
        self.request('/api/codex/projects?machine='+name,expected=423)
        self.assertNotEqual(self.cli(name,'status').returncode,0)

    def test_legacy_stream_closes_on_activation(self):
        entry=self.entries[0]
        conn=http.client.HTTPConnection('127.0.0.1',entry['bridge_port'],timeout=5)
        self.addCleanup(conn.close)
        conn.request('GET','/events',headers={'X-Voiceide-Bridge-Token':Path(entry['bridge_token_file']).read_text()})
        response=conn.getresponse()
        self.addCleanup(response.close)
        self.assertEqual(response.status,200)
        self.assertEqual(response.read(23),b'event: ready\ndata: {}\n\n')
        self.activate('217')
        self.devices['217'].publish_changes({'private-after-activation':True})
        self.assertEqual(response.read(),b'')

    def test_stream_and_replay(self):
        for name in self.keys:
            self.activate(name)
        target=self.api('218')
        _,wrong=self.seal('218','codex/projects',key=self.keys['217'])
        self.request(target,wrong,expected=502)
        cipher,req=self.seal('218','codex/projects')
        self.request(self.api('217'),req,expected=502)
        reply=self.request(target,req)
        self.request(target,req,expected=502)
        with self.assertRaises(InvalidTag):
            cipher.decrypt((1).to_bytes(12,'big'),reply[:-1]+bytes([reply[-1]^1]),INFO+b'/response')
        cipher,req=self.seal('218','codex/events?thread=')
        response=self.request(target,req,stream=True)
        for i,line in enumerate((b'',b'event: ready\n',b'data: {}\n',b'\n'),1):
            wire=response.read(int.from_bytes(response.read(4),'big'))
            self.assertNotIn(b'event: ready',wire)
            kind=b'/open' if i==1 else b'/line'
            self.assertEqual(cipher.decrypt(i.to_bytes(12,'big'),wire,INFO+kind),line)
        self.assertEqual(self.cli('218','rotate').returncode,0)
        self.devices['218'].publish_changes({'private-after-rotate':True})
        self.assertEqual(response.read(),b'')
        _,stale=self.seal('218','codex/projects')
        self.request(target,stale,expected=502)
        self.assertEqual(self.get('217','codex/projects')['device'],'217')

    @unittest.skipUnless(os.getenv('WA_UI'),'Set WA_UI=1 for real browser checks')
    def test_web(self):
        for name in self.keys:
            self.activate(name)
        subprocess.run(['node',Path(__file__).with_suffix('.cjs'),self.origin],input=json.dumps(self.keys),
                       text=True,timeout=70,check=True)


if __name__=='__main__':
    unittest.main()
