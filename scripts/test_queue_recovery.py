"""Recovery is explicit, durable and scoped; no models or real queues."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/bridge'))
from queue_recovery import Recovery, state_controller, version

T='11111111-1111-4111-8111-111111111111'
J='a'*32

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.job={'id':J,'thread_id':T,'status':'waiting','draft_text':'original',
                  'input_text':'private wire prompt','attachments':[],'created_at':1}
        self.state={'threads':{T:{'id':T}},'jobs':{},'excluded_jobs':{J:self.job}}
        self.saved=Mock();self.backup=Mock();self.wake=Mock()
        self.visible=lambda tid:self.state['threads'].get(tid)
        self.controller=Recovery(self.state,threading.RLock(),self.visible,self.saved,backup=self.backup,wake=self.wake)

    def token(self):return self.controller.review(T)[1]['items'][0]['version']
    def confirm(self,token=None):return self.controller.confirm(T,J,{'confirmed':True,'version':token or self.token()})

    def test_read_only_review_preserves_all_states_and_private_wire(self):
        for status in ('waiting','running','completed','failed'):
            self.job['status']=status;before=copy.deepcopy(self.state)
            code,data=self.controller.review(T)
            self.assertEqual(code,200);self.assertEqual(self.state,before)
            self.assertEqual(data['items'][0]['can_restore'],status=='waiting')
            self.assertNotIn('private wire',json.dumps(data))
        self.saved.assert_not_called();self.wake.assert_not_called()

    def test_explicit_versioned_confirm_and_retry_are_single_transition(self):
        token=self.token()
        self.assertEqual(self.controller.confirm(T,J,{'version':token})[0],409)
        self.assertEqual(self.confirm(token)[0],200)
        self.assertNotIn(J,self.state['excluded_jobs'])
        self.assertEqual(self.state['jobs'][J]['input_text'],'private wire prompt')
        self.assertTrue(self.confirm(token)[1]['already_restored'])
        self.saved.assert_called_once();self.backup.assert_called_once();self.wake.assert_called_once_with(T)

    def test_changed_record_and_wrong_thread_never_restore(self):
        token=self.token();self.job['draft_text']='changed'
        self.assertEqual(self.confirm(token)[0],409)
        self.assertEqual(self.controller.confirm('22222222-2222-4222-8222-222222222222',J,{'confirmed':True,'version':token})[0],404)
        self.assertFalse(self.state['jobs'])

    def test_known_execution_or_forwarding_blocks_replay(self):
        for key in ('started_at','finished_at','turn_id','_forward_delivery'):
            self.job[key]='evidence';before=copy.deepcopy(self.state)
            self.assertEqual(self.confirm()[0],409);self.assertEqual(self.state,before)
            self.job.pop(key)

    def test_missing_public_text_and_live_owner_are_not_guessed(self):
        self.job.pop('draft_text');self.assertEqual(self.confirm()[0],409)
        self.assertEqual(self.controller.review(T)[1]['items'][0]['text'],'')
        self.job['draft_text']='safe';self.state['threads'][T]['local_open']=True
        self.assertEqual(self.confirm()[0],409)

    def test_identifier_collision_never_overwrites(self):
        self.state['jobs'][J]=dict(self.job,draft_text='other')
        before=copy.deepcopy(self.state)
        self.assertFalse(self.controller.review(T)[1]['items'][0]['can_restore'])
        self.assertEqual(self.confirm()[0],409);self.assertEqual(self.state,before)

    def test_backup_failure_or_save_failure_rolls_back_and_never_wakes(self):
        for stage in (self.backup,self.saved):
            stage.side_effect=OSError('disk failure');before=copy.deepcopy(self.state)
            with self.assertRaises(OSError):self.confirm()
            self.assertEqual(self.state,before);self.wake.assert_not_called()
            stage.side_effect=None

    def test_concurrent_confirm_is_idempotent(self):
        token=self.token();results=[]
        workers=[threading.Thread(target=lambda:results.append(self.confirm(token))) for _ in range(6)]
        for w in workers:w.start()
        for w in workers:w.join()
        self.assertEqual(len(results),6);self.assertTrue(all(code==200 for code,_ in results))
        self.saved.assert_called_once();self.wake.assert_called_once()

    def test_durable_backup_cold_reload_and_no_replay_on_review(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'state.json';path.write_text(json.dumps(self.state))
            c=state_controller(self.state,threading.RLock(),self.visible,path,lambda:None)
            token=c.review(T)[1]['items'][0]['version']
            self.assertEqual(c.confirm(T,J,{'confirmed':True,'version':token})[0],200)
            backups=list((path.parent/'recovery-backups').glob('*.bak'))
            self.assertEqual(len(backups),1)
            self.assertEqual(json.loads(backups[0].read_text())['excluded_jobs'][J]['status'],'waiting')
            cold=json.loads(path.read_text());save=Mock()
            c=Recovery(cold,threading.RLock(),lambda tid:cold['threads'].get(tid),save)
            self.assertEqual(c.review(T)[1]['items'],[])
            self.assertTrue(c.confirm(T,J,{'version':token})[1]['already_restored'])
            save.assert_not_called()

    def test_attachment_integrity_and_actual_status_override_old_waiting_hint(self):
        from queue_recovery import validate_assets
        import hashlib
        raw=b'only synthetic data'
        self.job['attachments']=[{'id':'asset','sha256':hashlib.sha256(raw).hexdigest(),'size':len(raw)}]
        store=Mock();store.read.return_value=({},raw)
        self.controller.verify=lambda tid,job:validate_assets(store,tid,job)
        self.assertTrue(self.controller.review(T)[1]['items'][0]['can_restore'])
        store.read.return_value=({},b'corrupt')
        self.assertEqual(self.confirm()[0],409)
        self.assertFalse(self.state['jobs'])
        self.job.update(status='running',recovery_original_status='waiting')
        self.assertEqual(self.confirm()[0],409)

    def test_legacy_image_paths_are_retained_without_guessing_asset_binding(self):
        self.job['image_paths'] = ['/private/old-image.png']
        before = copy.deepcopy(self.state)
        row = self.controller.review(T)[1]['items'][0]
        self.assertFalse(row['can_restore'])
        self.assertNotIn('/private/', str(row))
        self.assertEqual(self.controller.confirm(T, J, {'confirmed': True, 'version': row['version']})[0], 409)
        self.assertEqual(self.state, before)

    def test_changed_native_target_requires_review_again(self):
        self.state['threads'][T].update(native_id='original',provider='codex')
        token=self.token()
        self.state['threads'][T]['native_id']='changed'
        self.assertEqual(self.confirm(token)[0],409)
        self.assertFalse(self.state['jobs'])

    def test_global_review_redacts_unmapped_record_and_preserves_it(self):
        other='22222222-2222-4222-8222-222222222222'
        self.state['excluded_jobs']['b'*32]=dict(self.job,id='b'*32,thread_id=other,draft_text='private unknown text')
        before=copy.deepcopy(self.state)
        code,data=self.controller.review_all()
        self.assertEqual(code,200);self.assertEqual(len(data['items']),2)
        row=next(row for row in data['items'] if row['thread_id']==other)
        self.assertFalse(row['can_restore']);self.assertEqual(row['text'],'')
        self.assertNotIn('private unknown text',json.dumps(data));self.assertEqual(self.state,before)

    def test_backup_streams_large_original_and_refuses_bad_existing_copy(self):
        from queue_recovery import backup_file
        import tracemalloc
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)/'state.json'
            with p.open('wb') as stream:
                for _ in range(32):stream.write(b'x'*(256*1024))
            tracemalloc.start();backup_file(p);_,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
            self.assertLess(peak,4*1024*1024)
            backup=next((p.parent/'recovery-backups').glob('*.bak'))
            self.assertEqual(backup.stat().st_size,p.stat().st_size)
            backup.write_bytes(b'bad')
            with self.assertRaises(OSError):backup_file(p)
            self.assertEqual(backup.read_bytes(),b'bad')

if __name__=='__main__':unittest.main()
