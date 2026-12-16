"""Real authenticated HTTP recovery through temporary API/relay/bridge; no models."""
import copy
import json
import urllib.request
import urllib.error
import unittest
from unittest.mock import patch
import test_desktop_queue as desktop_fixture
import test_attachment_http as attachment_fixture

class DesktopRecoveryHTTPTests(unittest.TestCase):
    def setUp(self):
        self.fx=desktop_fixture.QueueTests();self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        self.b=desktop_fixture.bridge;self.t=desktop_fixture.THREAD;self.j=desktop_fixture.JOB
        self.job=self.b.JOBS[self.j]
        self.job.update(status='recovery_pending',recovery_original_status='waiting',draft_text='original review',started_at=1)
        (self.b.QUEUE_DIR/(self.j+'.json')).write_text(json.dumps(self.job))
        for item in (patch.object(self.b,'visible_thread',side_effect=lambda tid:{'cwd':str(self.fx.root)} if tid==self.t else None),patch.object(self.b,'queue_worker')):
            item.start();self.addCleanup(item.stop)

    def call(self,payload=None,token='test-token'):
        path='/threads/'+self.t+'/recovery'+('/'+self.j if payload is not None else '')
        req=urllib.request.Request('http://127.0.0.1:'+str(self.fx.server.server_port)+path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={'Content-Type':'application/json','X-Voiceide-Bridge-Token':token})
        try:r=urllib.request.urlopen(req,timeout=5)
        except urllib.error.HTTPError as e:r=e
        with r:return r.status,json.load(r)

    def test_review_confirm_cold_reload_and_retry_keep_bytes(self):
        original=(self.b.QUEUE_DIR/(self.j+'.json')).read_bytes()
        code,data=self.call();self.assertEqual(code,200);row=data['items'][0]
        self.assertTrue(row['can_restore']);self.assertEqual(row['text'],'original review')
        payload={'confirmed':True,'version':row['version']}
        self.assertEqual(self.call(payload)[0],200)
        saved=json.loads((self.b.QUEUE_DIR/(self.j+'.json')).read_text())
        self.assertEqual(saved['status'],'waiting');self.assertEqual(saved['input_text'],self.job['input_text'])
        backup=list((self.b.QUEUE_DIR/'recovery-backups').glob('*.bak'))
        self.assertEqual(len(backup),1);self.assertEqual(backup[0].read_bytes(),original)
        self.b.JOBS[self.j]=saved
        self.assertTrue(self.call(payload)[1]['already_restored'])
        self.assertEqual(self.call()[1]['items'],[])

    def test_auth_version_and_persistence_failure_never_dispatch(self):
        self.assertEqual(self.call(token='wrong')[0],403)
        token=self.call()[1]['items'][0]['version']
        before=copy.deepcopy(self.b.JOBS)
        self.assertEqual(self.call({'confirmed':True,'version':'stale'})[0],409)
        with patch.object(self.b.queue_recovery,'atomic_json',side_effect=OSError('disk error')):
            self.assertEqual(self.call({'confirmed':True,'version':token})[0],503)
        self.assertEqual(self.b.JOBS,before)

class CloudRecoveryHTTPTests(unittest.TestCase):
    def setUp(self):
        self.fx=attachment_fixture.AttachmentHTTPTests();self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        self.b=self.fx.b;self.t=self.fx.thread;self.j='e'*32
        self.b.STATE['jobs'].clear()
        self.b.STATE['excluded_jobs']={self.j:{'id':self.j,'thread_id':self.t,'status':'waiting','draft_text':'synthetic only','input_text':'synthetic only','attachments':[],'created_at':1}}

    def test_cloud_routes_original_target_and_requires_confirmation(self):
        path=self.fx.base+'/recovery?machine=host/device'
        code,raw,_=self.fx.call(path);self.assertEqual(code,200,raw)
        token=json.loads(raw)['items'][0]['version']
        post=self.fx.base+'/recovery/'+self.j+'?machine=host/device'
        self.assertEqual(self.fx.call(post,{'version':token})[0],409)
        code,raw,_=self.fx.call(post,{'confirmed':True,'version':token});self.assertEqual(code,200,raw)
        self.assertEqual(self.b.STATE['jobs'][self.j]['status'],'waiting')
        self.assertNotIn(self.j,self.b.STATE['excluded_jobs'])
        self.assertTrue(json.loads(self.fx.call(post,{'confirmed':True,'version':token})[1])['already_restored'])
        code,raw,_=self.fx.call(path,user='bob')
        self.assertEqual(code,503);self.assertNotIn(b'synthetic only',raw)
        self.assertEqual(self.fx.call(self.fx.base+'/recovery?machine=wrong')[0],404)

    def test_shared_machine_cannot_review_or_restore_owner_retained_jobs(self):
        target=({'shared_share':{'id':'synthetic-share'}},[],None)
        with patch.object(self.fx.api_module.Handler,'machine_target',return_value=target):
            self.assertEqual(self.fx.call(self.fx.base+'/recovery')[0],403)
            self.assertEqual(self.fx.call(self.fx.base+'/recovery/'+self.j,{'confirmed':True,'version':'x'})[0],403)
        self.assertIn(self.j,self.b.STATE['excluded_jobs'])
        self.assertNotIn(self.j,self.b.STATE['jobs'])

    def test_device_inventory_and_host_guest_privacy_boundary(self):
        code,raw,_=self.fx.call('/api/codex/recovery?machine=host/device')
        self.assertEqual(code,200,raw);self.assertEqual(json.loads(raw)['items'][0]['thread_id'],self.t)
        with patch.object(self.fx.api_module.Handler.team_store,'host_hidden_thread_ids',return_value={self.t}):
            self.assertEqual(json.loads(self.fx.call('/api/codex/recovery?machine=host/device')[1])['items'],[])
            self.assertEqual(self.fx.call(self.fx.base+'/recovery?machine=host/device')[0],404)
            self.assertEqual(self.fx.call(self.fx.base+'/recovery/'+self.j+'?machine=host/device',{'confirmed':True,'version':'x'})[0],404)
        self.assertIn(self.j,self.b.STATE['excluded_jobs'])

if __name__=='__main__':unittest.main()
