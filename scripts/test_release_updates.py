"""Release policy, crash recovery, and real supervisor/worker handoffs."""
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'services/bridge'), str(ROOT/'scripts')]
import release_updates as updates
from release_control import Control
from build_agent_release import bridge_archive
from publish_agent_release import publish

OLD, NEW = '2026.12.20.1', '2026.12.20.2'

WORKER = '''import release_control
release_control.acquire_process_lock()
import os, json, time, threading
from pathlib import Path
from release_updates import read_json, write_json
from release_info import VERSION
if FAIL: raise SystemExit(19)
cfg=read_json(Path(os.environ['WORKANYWHERE_CONFIG']))
path=Path(cfg['state_file'])
state=read_json(path)
lock=threading.Condition(threading.RLock())
control=release_control.Control(path.parent/'updates',lock,state,{})
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_GET(self):
  self.send_response(200);self.end_headers();self.wfile.write(b'{\"online\":true}')
http=ThreadingHTTPServer(('127.0.0.1',cfg['port']),Handler)
threading.Thread(target=http.serve_forever,daemon=True).start()
control.start()
while True:
 with lock:
  for job in state['jobs'].values():
   if job['status']=='running' and (path.parent/'finish').exists():
    job['status']='completed';write_json(path,state)
  if not control.paused():
   for job in state['jobs'].values():
    if job['status']=='waiting' and (path.parent/'allow-queue').exists():
     job.update(status='completed',executed_by=VERSION,executions=job.get('executions',0)+1)
     write_json(path,state)
 time.sleep(.05)
'''


def bundle(version=OLD, *, fail=False, extra=None):
    files = {name:(ROOT/'services/bridge'/name).read_bytes() for name in
             ('release_updates.py','release_control.py','release_supervisor.py')}
    sequence = 2026122000 + int(version.rsplit('.',1)[1])
    files['release_info.py'] = f"VERSION={version!r}\nSEQUENCE={sequence}\nUPDATE_PROTOCOL=1\nDATA_SCHEMA=1\n".encode()
    files['claude_bridge.py'] = WORKER.replace('if FAIL:',f'if {fail}:').encode()
    files.update(extra or {})
    info = dict(schema=1, kind='bridge', channel='stable', version=version, sequence=sequence,
                min_updater=1, data_schema=1, files={n:updates.digest(b) for n,b in files.items()})
    files['release.json'] = json.dumps(info).encode()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream,'w') as archive:
        for n,b in files.items(): archive.writestr(n,b)
    payload=stream.getvalue()
    manifest={k:v for k,v in info.items() if k!='files'}
    manifest.update(platforms=['linux'],notes='修复与更新',rollout=100,size=len(payload),sha256=updates.digest(payload),
                    artifact='v'+version+'-'+updates.digest(payload)[:12]+'.zip')
    return payload,manifest,files


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name);self.program=self.root/'program';self.program.mkdir()
        self.directory=self.root/'updates'
        self.old,self.old_manifest,files=bundle()
        for n,b in files.items():(self.program/n).write_bytes(b)
        self.install=updates.Installation(self.program,'bridge',self.directory)
        self.new,self.manifest,_=bundle(NEW)


class Policy(Fixture):
    def test_invalid_manifests_and_downgrades(self):
        current=self.install.current()
        self.assertEqual(updates.manifest(json.dumps(self.manifest),'bridge','linux',current)['version'],NEW)
        for field,value in [('kind','connect'),('min_updater',2),('data_schema',2),('rollout',101),
                            ('artifact','https://elsewhere.test/code.zip'),('artifact','../code.zip'),
                            ('size',updates.MAX_PACKAGE+1),('sha256','bad')]:
            with self.subTest(field=field,value=value),self.assertRaises(updates.UpdateError):
                updates.manifest(json.dumps({**self.manifest,field:value}),'bridge','linux',current)
        with self.assertRaises(updates.UpdateError):
            updates.manifest(json.dumps(self.old_manifest),'bridge','linux',self.manifest)
        with self.assertRaises(updates.UpdateError):
            updates.manifest(json.dumps(self.manifest),'bridge','darwin',current)

    def test_trusted_feed_and_repeatable_rollout(self):
        updates.feed_url('https://example.test/connect/updates/connect/stable.json')
        for url in ['http://example.test/updates/bridge/stable.json','https://a:b@example.test/updates/bridge/stable.json',
                    'https://example.test/updates/bridge/stable.json?source=other','file:///tmp/feed.json']:
            with self.assertRaises(updates.UpdateError):updates.feed_url(url)
        m={**self.manifest,'rollout':10}
        self.assertEqual(updates.selected(m,'device'),updates.selected(m,'device'))
        self.assertFalse(updates.selected({**m,'rollout':0},'device'))
        self.assertTrue(updates.selected({**m,'rollout':100},'device'))

    def test_modified_install_is_not_overwritten(self):
        (self.program/'claude_bridge.py').write_text('# local development')
        with self.assertRaises(updates.UpdateError):self.install.apply(self.new,self.manifest)
        self.assertEqual((self.program/'claude_bridge.py').read_text(),'# local development')

    def test_transaction_recovers_code_without_restoring_state(self):
        state=self.program/'state.json';state.write_text('new conversation')
        self.install.apply(self.new,self.manifest)
        state.write_text('newer conversation')
        self.assertEqual(self.install.current()['version'],NEW)
        recovered=updates.Installation(self.program,'bridge',self.directory).restore()
        self.assertEqual(recovered['version'],NEW)
        self.assertEqual(self.install.current(verify=True)['version'],OLD)
        self.assertEqual(state.read_text(),'newer conversation')

    def test_partial_write_failure_restores_all_code(self):
        original=updates.write;failed=False
        def faulty(path,data,*args,**kwargs):
            nonlocal failed
            if Path(path)==self.program/'release_info.py' and not failed:
                failed=True;raise OSError('disk full')
            return original(path,data,*args,**kwargs)
        with patch.object(updates,'write',side_effect=faulty),self.assertRaises(OSError):
            self.install.apply(self.new,self.manifest)
        self.assertEqual(self.install.current(verify=True)['version'],OLD)

    def test_new_file_collision_and_package_paths(self):
        payload,manifest,_=bundle(NEW,extra={'extra.py':b'VALUE=1\n'})
        (self.program/'extra.py').write_text('unmanaged')
        with self.assertRaises(updates.UpdateError):self.install.apply(payload,manifest)
        for name in ('../state.json','/state.json','safe/../../state.json','state.json','a\\b.py'):
            stream=io.BytesIO()
            with zipfile.ZipFile(stream,'w') as archive:archive.writestr(name,b'x')
            with self.subTest(name=name),self.assertRaises(updates.UpdateError):updates.package(stream.getvalue(),'bridge')

    def test_damaged_backup_does_not_partially_restore(self):
        self.install.apply(self.new,self.manifest)
        transaction=updates.read_json(self.install.journal)
        (self.directory/transaction['backup']/'release_info.py').write_text('damaged')
        with self.assertRaises(updates.UpdateError):self.install.restore()
        self.assertEqual(self.install.current(verify=True)['version'],NEW)

    def test_prepared_transaction_does_not_erase_a_new_local_edit(self):
        self.install.prepare(self.new,self.manifest)
        (self.program/'claude_bridge.py').write_text('# later local edit')
        self.install.restore()
        self.assertEqual((self.program/'claude_bridge.py').read_text(),'# later local edit')

    def test_lack_of_disk_space_keeps_old_program(self):
        from types import SimpleNamespace
        with patch.object(updates.shutil,'disk_usage',return_value=SimpleNamespace(free=0)):
            with self.assertRaises(updates.UpdateError):self.install.apply(self.new,self.manifest)
        self.assertEqual(self.install.current(verify=True)['version'],OLD)

    def test_backup_cleanup_failure_keeps_successful_release(self):
        for digit in ('1','2','3'):
            (self.directory/('backup-'+digit*32)).mkdir()
        self.install.apply(self.new,self.manifest)
        with patch.object(updates.shutil,'rmtree',side_effect=OSError('busy backup')):
            self.install.commit()
        self.assertFalse(self.install.journal.exists())
        self.assertEqual(self.install.current(verify=True)['version'],NEW)
        self.assertEqual(updates.read_json(self.directory/'last-success.json')['version'],NEW)

    def test_rollback_preserves_concurrent_unmanaged_code_change(self):
        self.install.apply(self.new,self.manifest)
        (self.program/'claude_bridge.py').write_text('# administrator changed this')
        with self.assertRaises(updates.UpdateError):self.install.restore()
        self.assertEqual((self.program/'claude_bridge.py').read_text(),'# administrator changed this')

    def test_build_contains_no_customer_state(self):
        data=bridge_archive();info,files=updates.package(data,'bridge')
        self.assertIn('release_supervisor.py',files)
        self.assertNotIn('state.json',files)
        self.assertNotIn('device.json',files)

    def test_publish_packages_before_feed_and_refuse_replacement(self):
        source=self.root/'release';folder=source/'bridge';folder.mkdir(parents=True)
        (folder/self.manifest['artifact']).write_bytes(self.new)
        (folder/'stable.json').write_text(json.dumps(self.manifest))
        target=self.root/'published'
        self.assertEqual(publish(source,target,rollout=10),['bridge'])
        self.assertEqual(updates.read_json(target/'bridge/stable.json')['rollout'],10)
        self.assertEqual(publish(source,target,rollout=100),['bridge'])
        (target/'bridge'/self.manifest['artifact']).write_bytes(b'changed')
        with self.assertRaises(ValueError):publish(source,target)

    def test_writer_and_lease_gates(self):
        self.directory.mkdir(exist_ok=True)
        with patch.dict(os.environ,WORKANYWHERE_UPDATE_INSTANCE='i',WORKANYWHERE_UPDATE_DIR=str(self.directory)):
            control=Control(self.directory,threading.RLock(),{'jobs':{},'threads':{}},{})
        gate=self.directory/'gate.json'
        updates.write_json(gate,{'instance':'i','phase':'drain','until':time.time()+10})
        self.assertTrue(control.paused())
        with control.writer():self.assertEqual(control.writers,1)
        updates.write_json(gate,{'instance':'i','phase':'hold','until':time.time()+10})
        with self.assertRaises(updates.UpdateError):
            with control.writer():pass
        updates.write_json(gate,{'instance':'i','phase':'hold','until':time.time()-1})
        self.assertFalse(control.paused())
        updates.write_json(self.directory/'transaction.json',{'phase':'testing'})
        self.assertTrue(control.paused(),'untested replacements remain paused after a supervisor crash')
        with self.assertRaises(updates.UpdateError):control.change({'feed':'https://elsewhere.test'})
        control.change({'automatic':False})
        self.assertFalse(updates.read_json(self.directory/'preferences.json')['automatic'])


class SupervisorTests(Fixture):
    def setUp(self):
        super().setUp()
        fixture=self
        self.routes={}
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                if self.path=='/redirect':
                    self.send_response(302);self.send_header('Location','/payload');self.end_headers();return
                data=fixture.routes.get(self.path)
                if data is None:self.send_error(404);return
                self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        self.http=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        threading.Thread(target=self.http.serve_forever,daemon=True).start()
        self.addCleanup(self.http.server_close);self.addCleanup(self.http.shutdown)
        self.feed=f'http://127.0.0.1:{self.http.server_port}/updates/bridge/stable.json'
        self.state=self.root/'state.json'
        updates.write_json(self.state,{'threads':{'a':{},'b':{}},'jobs':{
            'active':{'status':'running'},'queued':{'status':'waiting'}}})
        import socket
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        (self.root/'token').write_text('test')
        updates.write_json(self.root/'bridge.json',{'state_file':str(self.state),'port':port,'token_file':str(self.root/'token')})
        self.config=self.root/'supervisor.json'
        updates.write_json(self.config,{'kind':'bridge','program':str(self.program),'bridge_config':str(self.root/'bridge.json'),
                                      'directory':str(self.directory),'feed':self.feed})
        self.proc=None
        self.addCleanup(self.stop)

    def wait(self,predicate,timeout=15):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            result=predicate()
            if result:return result
            if self.proc and self.proc.poll() is not None:self.fail((self.root/'supervisor.log').read_text())
            time.sleep(.05)
        self.fail('timeout: '+json.dumps(updates.read_json(self.directory/'status.json',{}))+'\n'+(self.root/'supervisor.log').read_text())

    def start(self,payload=None,manifest=None,automatic=True):
        payload,manifest=payload or self.new,manifest or self.manifest
        self.routes['/updates/bridge/stable.json']=json.dumps(manifest).encode()
        self.routes['/updates/bridge/'+manifest['artifact']]=payload
        updates.write_json(self.directory/'preferences.json',{'automatic':automatic,'action':'check','request_id':'initial'})
        self.launch()

    def launch(self):
        with (self.root/'supervisor.log').open('ab') as log:
            self.proc=subprocess.Popen([sys.executable,'-B',str(self.program/'release_supervisor.py'),'--config',str(self.config)],
                                       stdout=log,stderr=subprocess.STDOUT)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait(timeout=5)

    def status(self):return updates.read_json(self.directory/'status.json',{})

    def test_real_busy_worker_then_queue_survives_upgrade(self):
        self.start()
        self.wait(lambda:self.status().get('state')=='waiting_idle')
        before=self.wait(lambda:updates.read_json(self.directory/'worker.json'))
        time.sleep(.7)
        self.assertEqual(updates.read_json(self.state)['jobs']['active']['status'],'running')
        self.assertEqual(updates.read_json(self.directory/'worker.json')['pid'],before['pid'])
        self.assertEqual(self.install.current()['version'],OLD)
        (self.root/'finish').touch()
        self.wait(lambda:self.status().get('state')=='up_to_date',25)
        self.assertEqual(self.install.current(verify=True)['version'],NEW)
        self.assertEqual(updates.read_json(self.state)['jobs']['queued']['status'],'waiting')
        (self.root/'allow-queue').touch()
        state=self.wait(lambda:(s if (s:=updates.read_json(self.state))['jobs']['queued']['status']=='completed' else None))
        self.assertEqual(state['jobs']['queued']['executed_by'],NEW)
        self.assertEqual(state['jobs']['queued']['executions'],1)
        self.assertEqual(set(state['threads']),{'a','b'})

    def test_failed_release_rolls_back_and_preserves_latest_state(self):
        payload,manifest,_=bundle(NEW,fail=True)
        self.start(payload,manifest);self.wait(lambda:self.status().get('state')=='waiting_idle')
        (self.root/'finish').touch()
        self.wait(lambda:self.status().get('state')=='rolled_back',25)
        self.assertEqual(self.install.current(verify=True)['version'],OLD)
        state=updates.read_json(self.state)
        self.assertEqual(state['jobs']['active']['status'],'completed')
        self.assertEqual(state['jobs']['queued']['status'],'waiting')
        (self.root/'allow-queue').touch()
        state=self.wait(lambda:(s if (s:=updates.read_json(self.state))['jobs']['queued']['status']=='completed' else None))
        self.assertEqual(state['jobs']['queued']['executed_by'],OLD)

    def test_disable_automatic_and_explicit_idle_install(self):
        self.start(automatic=False)
        self.wait(lambda:self.status().get('state')=='available')
        (self.root/'finish').touch();time.sleep(.7)
        self.assertEqual(self.install.current()['version'],OLD)
        updates.write_json(self.directory/'preferences.json',{'automatic':False,'action':'install','request_id':'manual'})
        self.wait(lambda:self.status().get('state')=='up_to_date',25)
        self.assertEqual(self.install.current()['version'],NEW)

    def test_recover_orphan_without_interrupting_its_running_task(self):
        self.start(automatic=False)
        self.wait(lambda:self.status().get('state')=='available')
        self.wait(lambda:updates.read_json(self.directory/'worker.json',{}).get('ready'))
        self.proc.kill();self.proc.wait()
        self.launch()
        self.wait(lambda:self.status().get('state')=='waiting_idle')
        self.assertEqual(updates.read_json(self.state)['jobs']['active']['status'],'running')
        (self.root/'finish').touch()
        self.wait(lambda:self.status().get('state')=='idle',25)
        self.wait(lambda:updates.read_json(self.directory/'worker.json',{}).get('phase')=='')
        self.assertEqual(updates.read_json(self.state)['jobs']['queued']['status'],'waiting')

    def test_download_failure_and_redirect_leave_program_unchanged(self):
        self.start(payload=b'truncated')
        self.wait(lambda:self.status().get('state')=='error')
        self.assertEqual(self.install.current()['version'],OLD)
        with self.assertRaises(updates.UpdateError):updates.fetch(f'http://127.0.0.1:{self.http.server_port}/redirect',1024)

    def test_withdrawn_rollout_is_rechecked_before_installation(self):
        self.start()
        self.wait(lambda:self.status().get('state')=='waiting_idle')
        self.routes['/updates/bridge/stable.json']=json.dumps({**self.manifest,'rollout':0}).encode()
        (self.root/'finish').touch()
        self.wait(lambda:self.status().get('state')=='rollout_wait')
        self.assertEqual(self.install.current()['version'],OLD)

    def test_disable_automatic_releases_a_waiting_update(self):
        self.start()
        self.wait(lambda:self.status().get('state')=='waiting_idle')
        updates.write_json(self.directory/'preferences.json',{'automatic':False,'request_id':'disable'})
        self.wait(lambda:self.status().get('state')=='available')
        (self.root/'finish').touch();(self.root/'allow-queue').touch()
        state=self.wait(lambda:(s if (s:=updates.read_json(self.state))['jobs']['queued']['status']=='completed' else None))
        self.assertEqual(state['jobs']['queued']['executed_by'],OLD)
        self.assertEqual(self.install.current()['version'],OLD)

    def test_supervisor_recovers_uncommitted_program_before_starting_worker(self):
        self.install.apply(self.new,self.manifest)
        self.start(automatic=False)
        self.wait(lambda:self.status().get('state')=='rolled_back')
        worker=self.wait(lambda:updates.read_json(self.directory/'worker.json',{}).get('version'))
        self.assertEqual(worker,OLD)
        self.assertEqual(self.install.current(verify=True)['version'],OLD)
        self.assertEqual(updates.read_json(self.state)['jobs']['queued']['status'],'waiting')


if __name__=='__main__':unittest.main()
