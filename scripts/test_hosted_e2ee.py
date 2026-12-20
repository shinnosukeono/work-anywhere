"""Exercise three distinct SSH bridge handlers behind the real main API, with test keys only."""
import base64
import hashlib
import http.client
import importlib.util
import io
import shutil
import urllib.error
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
import deploy_bridge_patch_when_idle as deploy

ROOT = kit.ROOT
INFO = b'Work Anywhere Connect/e2ee/v1'
sys.path[:0] = [str(ROOT/'services/api'),str(ROOT/'services/bridge')]


def load(path, **env):
    with patch.dict(os.environ, env):
        spec = importlib.util.spec_from_file_location('test_'+path.stem, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


class HostedInstall(unittest.TestCase):
    def test_idle_upgrade_checks_and_restores_the_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            live = home/'.local/share/workanywhere'
            data = home/'.config/workanywhere'
            data.mkdir(parents=True)
            (data/'token').write_text('fixture')
            (data/'state.json').write_text('{"jobs":{}}')
            (data/'config.json').write_text(json.dumps(dict(
                device_name='130', state_file=str(data/'state.json'), token_file=str(data/'token'))))
            (data/'e2ee-required').touch()
            (live/'wa_hosted_v2').mkdir(parents=True)
            shutil.copyfile(ROOT/'services/bridge/claude_bridge.py',live/'claude_bridge.py')
            route = live/'wa_hosted_v2/workspace_routes.py'
            route.write_bytes(b'# old version')
            package = home/'kit'
            kit.build(package)
            kit.stage(package, '130', live)
            candidate = package/'candidate'
            def answer(req, timeout):
                if req.full_url.endswith('/projects'):
                    raise urllib.error.HTTPError(req.full_url,423,'Locked',{},None)
                self.assertTrue(req.full_url.endswith('/e2ee'))
                return io.BytesIO(b'{"active":true,"device":"130"}')
            with patch.dict(os.environ,HOME=tmp), patch.object(deploy.time,'sleep'), \
                    patch.object(deploy.subprocess,'run') as restart, \
                    patch.object(deploy.urllib.request,'urlopen',side_effect=answer):
                with self.assertRaisesRegex(RuntimeError,'idle restart'):
                    deploy.main(candidate,'hot')
                route.write_bytes(b'# other version')
                with self.assertRaisesRegex(RuntimeError,'Live code changed'):
                    deploy.main(candidate)
                restart.assert_not_called()
                route.write_bytes(b'# old version')
                restart.side_effect = [RuntimeError('restart failed'), None]
                with self.assertRaisesRegex(RuntimeError,'restart failed'):
                    deploy.main(candidate)
                self.assertEqual(route.read_bytes(),b'# old version')
                self.assertFalse((live/'wa_hosted_v2/__main__.py').exists())
                self.assertTrue((data/'e2ee-required').exists())
                restart.side_effect = None
                deploy.main(candidate)
                self.assertEqual(restart.call_args.args[0],['/bin/bash', str(live/'restart-bridge.sh')])
                receipt = json.loads((candidate/'result.json').read_bytes())
                self.assertTrue(receipt['encrypted'])
                self.assertEqual(receipt['sha256'],json.loads((candidate/'manifest.json').read_bytes())['sha256'])
                self.assertEqual(route.read_bytes(),(ROOT/'services/personal/workspace_routes.py').read_bytes())
                self.assertEqual((Path(receipt['backup'])/'wa_hosted_v2/workspace_routes.py').read_bytes(),b'# old version')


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
        for name in ('217','218','130'):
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
        self.lost_receipts = 0
        self.simulate_lost_ack = False
        class TestProxy(api.Handler):
            def send_json(proxy, status, value, *args, **kwargs):
                if (self.simulate_lost_ack and proxy.command=='POST' and proxy.path=='/api/inbox/sealed'
                        and status==200 and value.get('replayed') is False):
                    self.lost_receipts += 1
                    return super().send_json(503, {'error': 'acknowledgement unavailable'})
                return super().send_json(status, value, *args, **kwargs)

            def log_message(self,*args):
                pass
            def session_user(self):
                return 'jontyhuang'
            def workspace(self, **kwargs):
                if 'X-WorkAnywhere-User' not in self.headers:
                    self.headers['X-WorkAnywhere-User']='jontyhuang'
                return super().workspace(**kwargs)
        self.port = self.start(TestProxy)
        self.origin = api.ALLOWED_ORIGIN = TestProxy.allowed_origin = 'http://127.0.0.1:'+str(self.port)
        import inbox
        for attr, value in [('WORKSPACES_FILE', self.registry), ('INBOX_DIR', self.root/'inbox')]:
            override = patch.object(inbox, attr, value)
            override.start()
            self.addCleanup(override.stop)

    def cli(self,name,action):
        return subprocess.run([sys.executable,'-I',str(self.kit/'wa_hosted_v2'),action],
                              env=dict(os.environ,HOME=str(self.root/name)),capture_output=True,check=action=='prepare')

    def activate(self,name):
        (self.root/name/'.config/workanywhere/e2ee/required').write_text('{}')

    def request(self,path,data=None,*,user='jontyhuang',origin=None,expected=200,stream=False,mime='application/octet-stream'):
        conn=http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        headers={'X-WorkAnywhere-User':user, 'Origin':origin or self.origin,'Content-Type':mime}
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

    def via_217(self):
        entry=self.entries.pop()
        self.assertEqual(entry['id'],'130')
        self.devices['217'].RELAYS.items['130']=dict(id='130',label='130',local_port=entry['bridge_port'],
                                                    token=Path(entry['bridge_token_file']).read_text())
        self.registry.write_text(json.dumps(dict(jontyhuang=dict(machines=self.entries),guest=dict(machines=[]))))

    def test_encrypted_relay_through_locked_host(self):
        self.via_217()
        self.assertFalse(self.get('130','e2ee/verify')['active'])
        self.activate('217')
        self.assertFalse(self.get('130','e2ee/verify')['active'])
        # The host is locked while the target still has a readable catalog.
        self.request('/api/codex/projects?machine=217/130',expected=423)
        self.request(self.api('130')+'/challenge',b'',user='guest',expected=404)
        self.activate('130')
        self.assertEqual(self.get('130','codex/projects')['device'],'130')
        self.assertTrue(self.get('130','codex/private-notices',dict(enabled=True))['enabled'])
        host=self.entries[0]
        client=http.client.HTTPConnection('127.0.0.1',host['bridge_port'],timeout=5)
        try:
            client.request('GET','/relay/130/e2ee/notice',headers={
                'X-Voiceide-Bridge-Token':Path(host['bridge_token_file']).read_text()})
            self.assertEqual(set(json.load(client.getresponse())),{'session','change'})
        finally:
            client.close()
        self.devices['217'].RELAYS.items.clear()
        self.request(self.api('130')+'/challenge',b'',expected=502)
        self.assertEqual(self.get('217','codex/projects')['device'],'217')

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
            process=subprocess.Popen([sys.executable,'-I',str(self.kit/'wa_hosted_v2'),'enable'],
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

    def test_encrypted_single_session_deletion_and_busy_protection(self):
        tid = '12345678-5555-4321-8888-223456789012'
        for n,b in self.devices.items():
            self.activate(n)
            b.STATE['threads'][tid] = dict(id=tid,provider='claude',title='private-'+n,cwd=str(self.root/n))
        path = 'codex/threads/'+tid+'/delete'
        b = self.devices['130']
        b.STATE['jobs']['active'] = dict(thread_id=tid,status='waiting')
        self.get('130',path,{},status=409)
        self.assertIn(tid,b.STATE['threads'])
        b.STATE['jobs']['active']['status'] = 'completed'
        self.get('130',path,{'all':True},status=400)
        self.assertEqual(self.get('130',path+'?machine=local',{}),dict(thread_id=tid,deleted=True))
        self.get('130',path,{},status=404)
        self.assertNotIn(tid,b.STATE['threads'])
        self.assertIn(tid,self.devices['217'].STATE['threads'])
        self.assertIn(tid,self.devices['218'].STATE['threads'])
        self.request('/api/codex/threads/'+tid+'?machine=130',expected=423)

    def test_sealed_inbox_is_recipient_only_and_retries_are_idempotent(self):
        path = '/api/inbox/sealed'
        def post(packet, expected=200, *, url=path, user='jontyhuang'):
            return json.loads(self.request(url,json.dumps(packet).encode(),mime='application/json',
                                           user=user,expected=expected))
        envelope = dict(to='guest',request_id=secrets.token_hex(16),sealed=secrets.token_urlsafe(64))
        for extra in (dict(to='jontyhuang'),dict(to='unknown'),dict(text='private-plaintext'),
                      dict(note='private-note'),dict(sealed='bad'),dict(sealed='A'*41),dict(request_id=None)):
            post({**envelope,**extra},400)
        first = post(envelope)
        self.assertFalse(first['replayed'])
        self.assertEqual(post(envelope),{**first,'replayed':True})
        post({**envelope,'sealed':secrets.token_urlsafe(64)},409)
        self.assertEqual(json.loads(self.request(path))['messages'],[])
        def inbox():
            return json.loads(self.request(path,user='guest'))
        message, = inbox()['messages']
        self.assertEqual(message['sealed'],envelope['sealed'])
        self.assertEqual(message['text'],'加密消息')
        self.assertEqual(message['sealed_to'],'guest')
        self.assertTrue(message['human_notice'])
        self.assertEqual(inbox()['unread'],1)
        summary = json.loads(self.request(path+'/summary',user='guest'))
        self.assertEqual(summary['unread'],1)
        self.assertNotIn('messages',summary)
        url = '/api/inbox/'+first['id']
        post({},404,url=url+'/delete')
        post({},user='guest',url=url+'/read')
        self.assertEqual(inbox()['unread'],0)
        post({},user='guest',url=url+'/delete')
        self.assertEqual(inbox()['messages'],[])
        self.assertTrue(post(envelope)['deleted'])
        self.assertEqual(inbox()['messages'],[])

    def test_generic_activity_requires_local_consent_and_no_workspace_metadata(self):
        n = '130'
        self.activate(n)
        b = self.devices[n]
        def signal():
            conn=http.client.HTTPConnection('127.0.0.1',self.entries[2]['bridge_port'],timeout=5)
            try:
                conn.request('GET','/e2ee/notice',headers={'X-Voiceide-Bridge-Token':Path(self.entries[2]['bridge_token_file']).read_text()})
                res=conn.getresponse()
                self.assertEqual(res.status,200)
                return json.load(res)
            finally:
                conn.close()
        self.assertEqual(signal(),{})
        path='codex/private-notices'
        self.assertFalse(self.get(n,path)['enabled'])
        self.get(n,path,{'enabled':'yes'},status=400)
        self.assertTrue(self.get(n,path,{'enabled':True})['enabled'])
        start=signal()
        self.assertEqual(set(start),{'session','change'})
        b.STATE['jobs']['secret-job']=dict(status='running',thread_id='private-thread')
        self.assertEqual(signal(),start)
        b.STATE['jobs']['secret-job']['approvals']=[dict(status='pending',id='private-approval',created_at=123)]
        approval=signal()
        self.assertNotEqual(approval['change'],start['change'])
        self.assertEqual(signal(),approval)
        b.STATE['jobs']['secret-job']['status']='completed'
        end=signal()
        self.assertNotEqual(end['change'],approval['change'])
        self.assertNotIn('private',json.dumps(end))
        self.assertEqual(signal(),end)
        self.get(n,path,{'enabled':False})
        self.assertEqual(signal(),{})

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
        self.via_217()
        self.simulate_lost_ack = True
        for rank,name in enumerate(self.keys):
            self.activate(name)
            b=self.devices[name]
            tid='11111111-2222-4333-8444-555555555555'
            item=dict(id=tid,title='Identical title',provider='claude',model='default',
                      cwd=str(self.root/name),updated_at=100-rank,last_message_at=10+rank,
                      status={'type':'idle'},messages=[dict(id='sample',role='user',text='private-message-'+name)])
            b.STATE['threads'][tid]=item
            def listing(*args, original=b.snapshot, item=item, b=b, **kwargs):
                result=original()
                if item['id'] in b.STATE['threads']:
                    row=dict(item,can_delete=True)
                    row.pop('messages')
                    result['projects'][0]['threads']=[row]
                return result
            b.snapshot=listing
        subprocess.run(['node',Path(__file__).with_suffix('.cjs'),self.origin],input=json.dumps(self.keys),
                       text=True,timeout=115,check=True)
        self.assertEqual(self.lost_receipts,2)


if __name__=='__main__':
    unittest.main()
