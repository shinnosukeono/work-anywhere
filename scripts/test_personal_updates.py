"""An installed zipapp upgrades itself and keeps the browser logged in."""
import hashlib
import http.client
import io
import json
from pathlib import Path
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import zipfile

import test_personal_install as fixture
import build_installer


class PersonalUpdate(unittest.TestCase):
    setUpClass = classmethod(fixture.PersonalInstall.setUpClass.__func__)
    setUp = fixture.PersonalInstall.setUp
    stop = fixture.PersonalInstall.stop
    run_cli = fixture.PersonalInstall.run_cli
    agent = fixture.PersonalInstall.agent
    call = fixture.PersonalInstall.call
    link = fixture.PersonalInstall.link

    def test_installed_update_keeps_login_preferences_and_native_session(self):
        self.agent('claude')
        sid='9f60bc8c-a427-4dc8-9644-8ca3442ea150'
        native=self.home/'.claude/projects/sample'/(sid+'.jsonl')
        native.parent.mkdir(parents=True)
        native.write_text(json.dumps(dict(type='user',uuid='u',entrypoint='cli',sessionId=sid,cwd=str(self.project),
            timestamp='2026-12-10T08:25:00Z',message=dict(role='user',content='保留这条会话')))+'\n')
        original=native.read_bytes()
        with zipfile.ZipFile(io.BytesIO(build_installer.archive())) as archive:
            files={n:archive.read(n) for n in archive.namelist()}
        meta = json.loads(files['release.json'])
        old = meta['version']
        date, revision = old.rsplit('.', 1)
        new = f'{date}.{int(revision) + 1}'
        files['release_info.py']=files['release_info.py'].replace(old.encode(),new.encode()).replace(str(meta['sequence']).encode(),str(meta['sequence']+1).encode())
        # Force the supervisor itself to take over the new code as well.
        files['release_supervisor.py']=files['release_supervisor.py'].replace(b'from release_updates import',
            b"Path(Path.home()/'supervisor-reloaded').touch()\n\nfrom release_updates import",1)
        meta.update(version=new,sequence=meta['sequence']+1)
        meta['files']={n:hashlib.sha256(b).hexdigest() for n,b in files.items() if n!='release.json'}
        files['release.json']=json.dumps(meta).encode()
        output=io.BytesIO()
        with zipfile.ZipFile(output,'w') as archive:
            for n,b in files.items():archive.writestr(n,b,compress_type=zipfile.ZIP_DEFLATED)
        payload=output.getvalue();sha=hashlib.sha256(payload).hexdigest()
        manifest={k:v for k,v in meta.items() if k!='files'}
        manifest.update(artifact='v'+new+'-'+sha[:12]+'.pyz',size=len(payload),sha256=sha,rollout=100,notes='测试更新',platforms=['linux'])
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                data=json.dumps(manifest).encode() if self.path.endswith('stable.json') else payload
                self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        feed=f'http://127.0.0.1:{server.server_port}/updates/personal/stable.json'
        link=self.link(self.run_cli('--port',str(self.port),'--update-feed',feed,command=['bash',self.package]))
        self.call('/login',link.fragment);cookie=self.cookie.split(';')[0]
        profile=self.call('/api/preferences/avatar',Cookie=cookie)
        # Keep an accepted settings write in flight while an update is ready.
        # The supervisor must wait for the body and preserve the acknowledged edit.
        body=json.dumps(dict(expected_user=profile['user'],revision=0,choice='mint')).encode()
        pending=http.client.HTTPConnection('127.0.0.1',self.port,timeout=15)
        self.addCleanup(pending.close)
        pending.putrequest('POST','/api/preferences/avatar')
        for key,value in {'Cookie':cookie,'Origin':f'http://127.0.0.1:{self.port}',
                          'Content-Type':'application/json','Content-Length':str(len(body))}.items():
            pending.putheader(key,value)
        pending.endheaders();pending.send(body[:1])
        path='/api/codex/updates?machine=local'
        self.call(path,{'action':'check'},Cookie=cookie)
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            status=json.loads((self.data/'updates/status.json').read_bytes())
            if status.get('state')=='waiting_idle':break
            self.assertNotIn(status.get('state'),('error','rolled_back'),status)
            time.sleep(.1)
        else:self.fail(str(status))
        time.sleep(.7)
        self.assertEqual(self.call(path,Cookie=cookie)['current_version'],old)
        pending.send(body[1:]);response=pending.getresponse()
        self.assertEqual(response.status,200,response.read().decode())
        pending.close()
        deadline=time.monotonic()+35
        while time.monotonic()<deadline:
            status_path=self.data/'updates/status.json'
            status=json.loads(status_path.read_bytes()) if status_path.exists() else {}
            if status.get('state')=='up_to_date' and (self.home/'supervisor-reloaded').exists() and not (self.data/'updates/supervisor-handoff.json').exists():break
            self.assertNotIn(status.get('state'),('error','rolled_back'),status)
            time.sleep(.1)
        else:self.fail((self.data/'service.log').read_text()+'\n'+str(status))
        data=self.call(path,Cookie=cookie)
        self.assertEqual(data['current_version'],new)
        self.assertEqual(self.call('/api/preferences/avatar',Cookie=cookie)['choice'],'mint')
        projects=self.call('/api/codex/projects',Cookie=cookie)
        self.assertTrue(any(t['id']==sid for p in projects['projects'] for t in p['threads']))
        self.assertEqual(native.read_bytes(),original)
        self.assertEqual(json.loads((self.data/'settings.json').read_bytes())['update_feed'],feed)
        self.stop()
        self.run_cli('start')
        self.call('/api/codex/projects',Cookie=cookie,status=401)


if __name__=='__main__':unittest.main()
