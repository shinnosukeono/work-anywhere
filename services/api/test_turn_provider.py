"""Authenticated turn proxy provider binding, no native/model execution."""
import unittest,json
from unittest.mock import patch
import test_thread_pins as fixture
class TurnProviderTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):fixture.ApiTests.setUpClass()
 @classmethod
 def tearDownClass(cls):fixture.ApiTests.tearDownClass()
 def post(self,path,payload,user='alice'):
  return fixture.ApiTests().request(path,'POST',json.dumps(payload).encode(),user,**{'Content-Type':'application/json'})
 def test_owned_explicit_provider_and_invalid_never_forwarded(self):
  observed=[]
  def bridge(handler,path,payload):observed.append((path,payload));return 202,{'job_id':'synthetic'}
  path='/api/codex/threads/11111111-1111-4111-8111-111111111111/turns'
  with patch.object(fixture.app.Handler,'bridge_request',bridge):
   for provider in ['codex','claude','gemini']:
    code,data=self.post(path,{'text':'synthetic','confirmed':True,'provider':provider,'expected_user':'alice'})
    self.assertEqual(code,202,data);self.assertEqual(observed[-1][1]['provider'],provider);self.assertNotIn('expected_user',observed[-1][1])
   count=len(observed)
   for provider in ['',None,'unknown',{},[]]:
    self.assertEqual(self.post(path,{'text':'synthetic','confirmed':True,'provider':provider})[0],400)
   self.assertEqual(self.post(path,{'text':'synthetic','confirmed':True,'provider':'codex','expected_user':'bob'})[0],409)
   self.assertEqual(len(observed),count)
 def test_rename_preserves_explicit_provider_and_checks_account(self):
  calls=[]
  def bridge(handler,path,payload):calls.append(payload);return 200,{}
  path='/api/codex/threads/11111111-1111-4111-8111-111111111111/rename'
  with patch.object(fixture.app.Handler,'bridge_request',bridge):
   for provider in ['codex','claude','gemini']:
    self.assertEqual(self.post(path,{'title':'synthetic','provider':provider,'expected_user':'alice'})[0],200)
    self.assertEqual(calls[-1].get('provider'),provider)
    self.assertNotIn('expected_user',calls[-1])
   count=len(calls)
   for provider in ['',None,'unknown',{},[]]:
    self.assertEqual(self.post(path,{'title':'synthetic','provider':provider})[0],400)
   self.assertEqual(self.post(path,{'title':'synthetic','provider':'codex','expected_user':'bob'})[0],409)
   self.assertEqual(len(calls),count)
 def test_delete_provider_account_and_invalid_payload(self):
  calls=[]
  def bridge(handler,path,payload):calls.append(payload);return 200,{}
  path='/api/codex/threads/11111111-1111-4111-8111-111111111111/delete'
  with patch.object(fixture.app.Handler,'bridge_request',bridge):
   for provider in ['codex','claude','gemini']:
    self.assertEqual(self.post(path,{'provider':provider,'expected_user':'alice'})[0],200)
    self.assertEqual(calls[-1],{'provider':provider})
   count=len(calls)
   for provider in ['',None,'unknown',{},[]]:self.assertEqual(self.post(path,{'provider':provider})[0],400)
   self.assertEqual(self.post(path,{'provider':'codex','expected_user':'bob'})[0],409)
   self.assertEqual(len(calls),count)
 def test_interrupt_provider_account_and_payload_preserved(self):
  calls=[]
  def bridge(handler,path,payload):calls.append(payload);return 200,{}
  path='/api/codex/threads/11111111-1111-4111-8111-111111111111/interrupt'
  control={'job_id':'a'*32,'turn_id':'synthetic-turn'}
  with patch.object(fixture.app.Handler,'bridge_request',bridge):
   for provider in ['codex','claude','gemini']:
    self.assertEqual(self.post(path,{**control,'provider':provider,'expected_user':'alice'})[0],200)
    self.assertEqual(calls[-1],{**control,'provider':provider})
   count=len(calls)
   for provider in ['',None,'unknown',{},[]]:self.assertEqual(self.post(path,{**control,'provider':provider})[0],400)
   self.assertEqual(self.post(path,{**control,'provider':'codex','expected_user':'bob'})[0],409)
   self.assertEqual(len(calls),count)
 def test_legacy_stop_preserves_source_and_checks_account(self):
  calls=[]
  def bridge(handler,path,payload):calls.append(payload);return 200,{'stopped':True}
  path='/api/codex/threads/11111111-1111-4111-8111-111111111111/stop'
  with patch.object(fixture.app.Handler,'bridge_request',bridge):
   for provider in ['codex','claude','gemini']:
    self.assertEqual(self.post(path,{'provider':provider,'expected_user':'alice'})[0],200)
    self.assertEqual(calls[-1],{'provider':provider})
   count=len(calls)
   for provider in ['',None,'unknown',{},[]]:self.assertEqual(self.post(path,{'provider':provider})[0],400)
   self.assertEqual(self.post(path,{'provider':'codex','expected_user':'bob'})[0],409)
   self.assertEqual(len(calls),count)
 def test_job_status_provider_query_and_shared_source(self):
  calls=[]
  def bridge(handler,path,payload=None):calls.append(path);return 200,{'status':'waiting'}
  jid='b'*32;path='/api/codex/jobs/'+jid
  with patch.object(fixture.app.Handler,'bridge_request',bridge):
   for provider in ['codex','claude','gemini']:
    self.assertEqual(fixture.ApiTests().request(path+'?provider='+provider)[0],200)
    self.assertEqual(calls[-1],'/jobs/'+jid+'?after=0&provider='+provider)
   count=len(calls)
   for query in ['provider=','provider=unknown','provider=codex&provider=claude']:
    self.assertEqual(fixture.ApiTests().request(path+'?'+query)[0],400)
   self.assertEqual(len(calls),count)
   store=fixture.app.Handler.team_store;share=store.upsert_share('alice','alpha','bob',['codex','claude'])
   tid='44444444-4444-4444-8444-444444444444';store.record_thread(tid,share,'claude',guest_user='bob');store.record_job(jid,share,tid,guest_user='bob')
   machine={'id':share['machine_id'],'shared_share':share}
   with patch.object(fixture.app.Handler,'machine_target',return_value=(machine,[machine],None)):
    self.assertEqual(fixture.ApiTests().request(path+'?provider=codex',user='bob')[0],403)
    for query in ['','?provider=claude']:
     self.assertEqual(fixture.ApiTests().request(path+query,user='bob')[0],200)
     self.assertEqual(calls[-1],'/jobs/'+jid+'?after=0&provider=claude')
 def test_edit_provider_query_and_body_are_preserved(self):
  calls=[]
  def bridge(handler,path,payload=None):calls.append((path,payload));return 200,{}
  path='/api/codex/jobs/'+'c'*32+'/edit'
  with patch.object(fixture.app.Handler,'bridge_request',bridge):
   for provider in ['codex','claude','gemini']:
    self.assertEqual(fixture.ApiTests().request(path+'?provider='+provider)[0],200)
    self.assertTrue(calls[-1][0].endswith('/edit?provider='+provider))
    payload={'provider':provider,'expected_user':'alice','text':'synthetic edit','thread_id':'11111111-1111-4111-8111-111111111111','version':0}
    self.assertEqual(self.post(path,payload)[0],200)
    self.assertEqual(calls[-1][1],{key:value for key,value in payload.items() if key!='expected_user'})
   count=len(calls)
   self.assertEqual(self.post(path,{'provider':'codex','expected_user':'bob','text':'edit'})[0],409)
   self.assertEqual(self.post(path,{'provider':'unknown','text':'edit'})[0],400)
   self.assertEqual(len(calls),count)
 def test_queue_actions_provider_and_account_are_preserved(self):
  calls=[]
  def bridge(handler,path,payload=None):calls.append(payload);return 200,{}
  with patch.object(fixture.app.Handler,'bridge_request',bridge):
   for action in ['cancel','run']:
    path='/api/codex/jobs/'+'e'*32+'/'+action
    for provider in ['codex','claude','gemini']:
     self.assertEqual(self.post(path,{'provider':provider,'expected_user':'alice'})[0],200)
     self.assertEqual(calls[-1],{'provider':provider})
    count=len(calls)
    self.assertEqual(self.post(path,{'provider':'unknown'})[0],400)
    self.assertEqual(self.post(path,{'provider':'codex','expected_user':'bob'})[0],409)
    self.assertEqual(len(calls),count)
 def test_shared_fork_records_actual_provider_instead_of_share_first(self):
  store=fixture.app.Handler.team_store;share=store.upsert_share('alice','alpha','bob',['codex','claude'])
  tid='66666666-6666-4666-8666-666666666666';new='77777777-7777-4777-8777-777777777777'
  store.record_thread(tid,share,'claude',guest_user='bob');machine={'id':share['machine_id'],'shared_share':share};calls=[]
  def bridge(handler,path,payload):calls.append(payload);return 200,{'thread_id':new}
  with patch.object(fixture.app.Handler,'machine_target',return_value=(machine,[machine],None)),patch.object(fixture.app.Handler,'bridge_request',bridge):
   path='/api/codex/threads/'+tid+'/fork'
   self.assertEqual(self.post(path,{'title':'Synthetic fork','provider':'codex'},user='bob')[0],403);self.assertEqual(calls,[])
   self.assertEqual(self.post(path,{'title':'Synthetic fork','provider':'claude','expected_user':'bob'},user='bob')[0],200)
   self.assertEqual(calls[-1]['provider'],'claude');self.assertEqual(store.thread_provider('bob',share['id'],new),'claude')
 def test_approval_source_and_account_are_validated_without_executing(self):
  calls=[]
  def bridge(handler,path,payload=None):calls.append(payload);return 200,{'submitted':True}
  path='/api/codex/threads/11111111-1111-4111-8111-111111111111/approvals/synthetic-request'
  with patch.object(fixture.app.Handler,'bridge_request',bridge):
   for provider in ['codex','claude','gemini']:
    self.assertEqual(self.post(path,{'decision':'deny','provider':provider,'expected_user':'alice'})[0],200)
    self.assertEqual(calls[-1],{'decision':'deny','provider':provider})
   count=len(calls)
   self.assertEqual(self.post(path,{'decision':'deny','provider':'unknown'})[0],400)
   self.assertEqual(self.post(path,{'decision':'deny','provider':'claude','expected_user':'bob'})[0],409)
   self.assertEqual(len(calls),count)
 def test_shared_turn_binds_recorded_provider_and_preserves_legacy(self):
  store=fixture.app.Handler.team_store;share=store.upsert_share('alice','alpha','bob',['codex','claude'])
  tid='33333333-3333-4333-8333-333333333333';store.record_thread(tid,share,'claude',guest_user='bob')
  machine={'id':share['machine_id'],'shared_share':share};calls=[]
  def bridge(handler,path,payload):calls.append(payload);return 202,{}
  path='/api/codex/threads/'+tid+'/turns'
  with patch.object(fixture.app.Handler,'machine_target',return_value=(machine,[machine],None)),patch.object(fixture.app.Handler,'bridge_request',bridge):
   self.assertEqual(self.post(path,{'text':'synthetic','confirmed':True,'provider':'codex'},user='bob')[0],403);self.assertEqual(calls,[])
   rename_path='/api/codex/threads/'+tid+'/rename'
   self.assertEqual(self.post(rename_path,{'title':'synthetic','provider':'codex'},user='bob')[0],403)
   self.assertEqual(self.post(rename_path,{'title':'synthetic','provider':'claude'},user='bob')[0],202)
   self.assertEqual(calls[-1]['provider'],'claude')
   stop_path='/api/codex/threads/'+tid+'/stop'
   self.assertEqual(self.post(stop_path,{'provider':'codex'},user='bob')[0],403)
   for payload in ({'provider':'claude'},{}):
    self.assertEqual(self.post(stop_path,payload,user='bob')[0],202)
    self.assertEqual(calls[-1],{'provider':'claude'})
   for extra in ({'provider':'claude'},{}):
    self.assertEqual(self.post(path,{'text':'synthetic','confirmed':True,**extra},user='bob')[0],202)
    self.assertEqual(calls[-1]['provider'],'claude')
if __name__=='__main__':unittest.main()
