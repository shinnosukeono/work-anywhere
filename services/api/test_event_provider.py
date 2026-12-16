"""Finite authenticated SSE proxy fixtures; no native/model events."""
import http.client,json,unittest,uuid,threading
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from unittest.mock import patch
import test_thread_pins as fixture
TID='11111111-1111-4111-8111-111111111111'
class EventProviderTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):fixture.ApiTests.setUpClass()
 @classmethod
 def tearDownClass(cls):fixture.ApiTests.tearDownClass()
 def setUp(self):
  self.team_patch=patch.object(fixture.app.Handler,'team_store',fixture.app.TeamShareStore(Path(fixture.ApiTests.tmp.name)/('events-'+uuid.uuid4().hex+'.sqlite3')))
  self.team_patch.start();self.addCleanup(self.team_patch.stop)
 def get(self,query,user='alice'):
  conn=http.client.HTTPConnection(*fixture.ApiTests.server.server_address,timeout=5)
  try:
   conn.request('GET','/api/codex/events?'+query,headers={'X-WorkAnywhere-User':user})
   response=conn.getresponse()
   if response.status==200:self.assertEqual(response.getheader('Content-Type'),'text/event-stream')
   return response.status,response.read()
  finally:conn.close()
 def responder(self,calls):
  def get(handler):
   calls.append(handler.path);query=parse_qs(urlsplit(handler.path).query)
   body=('event: stream\ndata: '+json.dumps({'thread_id':TID,'source':query.get('provider',['legacy'])[0]})+'\n\n').encode()
   handler.send_response(200);handler.send_header('Content-Type','text/event-stream');handler.send_header('Content-Length',str(len(body)));handler.end_headers();handler.wfile.write(body)
  return get
 def test_provider_is_forwarded_and_invalid_never_connects(self):
  calls=[]
  with patch.object(fixture.FakeBridge,'do_GET',self.responder(calls)):
   for provider in ['codex','claude','gemini']:
    code,body=self.get('thread='+TID+'&provider='+provider);self.assertEqual(code,200,body);self.assertIn(('"source": "'+provider+'"').encode(),body)
   count=len(calls)
   for query in ['thread='+TID+'&provider=','thread='+TID+'&provider=unknown','thread='+TID+'&provider=codex&provider=claude','thread=&provider=codex']:
    self.assertEqual(self.get(query)[0],400)
   self.assertEqual(len(calls),count)
 def test_shared_thread_subscription_binds_recorded_tool(self):
  store=fixture.app.Handler.team_store;share=store.upsert_share('alice','alpha','bob',['codex','claude']);store.record_thread(TID,share,'claude',guest_user='bob')
  machine={'id':share['machine_id'],'base':'http://127.0.0.1:'+str(fixture.ApiTests.bridge.server_port),'token_file':Path(fixture.ApiTests.tmp.name)/'bridge-token','shared_share':share};calls=[]
  with patch.object(fixture.app.Handler,'machine_target',return_value=(machine,[machine],None)),patch.object(fixture.FakeBridge,'do_GET',self.responder(calls)):
   self.assertEqual(self.get('thread='+TID+'&provider=codex',user='bob')[0],403);self.assertEqual(calls,[])
   for extra in ['','&provider=claude']:
    code,body=self.get('thread='+TID+extra,user='bob');self.assertEqual(code,200,body);self.assertIn(b'"source": "claude"',body)
 def test_shared_global_stream_cannot_borrow_an_owned_uuid_for_private_content(self):
  store=fixture.app.Handler.team_store;share=store.upsert_share('alice','alpha','bob',['codex','claude']);store.record_thread(TID,share,'claude',guest_user='bob')
  machine={'id':share['machine_id'],'base':'http://127.0.0.1:'+str(fixture.ApiTests.bridge.server_port),'token_file':Path(fixture.ApiTests.tmp.name)/'bridge-token','shared_share':share}
  def get(handler):
   body=('event: changes\ndata: {"projects":true}\n\nevent: stream\ndata: '+json.dumps({'thread_id':TID,'provider':'codex','delta':'PRIVATE SAME UUID'})+'\n\n').encode()
   handler.send_response(200);handler.send_header('Content-Type','text/event-stream');handler.send_header('Content-Length',str(len(body)));handler.end_headers();handler.wfile.write(body)
  with patch.object(fixture.app.Handler,'machine_target',return_value=(machine,[machine],None)),patch.object(fixture.FakeBridge,'do_GET',get):
   code,body=self.get('thread=',user='bob');self.assertEqual(code,200,body);self.assertNotIn(b'PRIVATE SAME UUID',body);self.assertIn(b'event: changes',body)
 def test_shared_selected_stream_rechecks_scope_and_revocation(self):
  store=fixture.app.Handler.team_store;peer='22222222-2222-4222-8222-222222222222'
  for index,case in enumerate(['other-thread','multiline','revoked','tool-revoked']):
   tid='33333333-3333-4333-8333-'+str(index).zfill(12);peer='44444444-4444-4444-8444-'+str(index).zfill(12)
   with self.subTest(case=case):
    share=store.upsert_share('alice','alpha','bob',['codex','claude']);store.record_thread(tid,share,'claude',guest_user='bob');store.record_thread(peer,share,'claude',guest_user='bob')
    machine={'id':share['machine_id'],'base':'http://127.0.0.1:'+str(fixture.ApiTests.bridge.server_port),'token_file':Path(fixture.ApiTests.tmp.name)/'bridge-token','shared_share':share}
    def event(tid,text):return ('event: stream\ndata: '+json.dumps({'thread_id':tid,'delta':text})+'\n\n').encode()
    def get(handler):
     if case=='revoked':store.revoke_share('alice',share['id'])
     if case=='tool-revoked':store.upsert_share('alice','alpha','bob',['codex'])
     body=b'event: changes\ndata: {"projects":true}\n\n'
     if case=='other-thread':body+=event(peer,'OTHER PRIVATE')
     if case=='multiline':body+=('event: stream\ndata: '+json.dumps({'thread_id':tid})+'\ndata: {"delta":"MULTILINE PRIVATE"}\n\n').encode()
     body+=event(tid,'TARGET CONTENT')
     handler.send_response(200);handler.send_header('Content-Type','text/event-stream');handler.send_header('Content-Length',str(len(body)));handler.end_headers();handler.wfile.write(body)
    with patch.object(fixture.app.Handler,'machine_target',return_value=(machine,[machine],None)),patch.object(fixture.FakeBridge,'do_GET',get):
     code,body=self.get('thread='+tid+'&provider=claude',user='bob');self.assertEqual(code,200,body)
     self.assertNotIn(b'OTHER PRIVATE',body);self.assertNotIn(b'MULTILINE PRIVATE',body)
     if case in ['revoked','tool-revoked']:
      self.assertNotIn(b'TARGET CONTENT',body);self.assertNotIn(b'event: changes',body)
     else:self.assertIn(b'TARGET CONTENT',body);self.assertIn(b'event: changes',body)
 def test_revocation_after_first_forwarded_frame_stops_existing_stream(self):
  store=fixture.app.Handler.team_store;share=store.upsert_share('alice','alpha','bob',['claude']);store.record_thread(TID,share,'claude',guest_user='bob');release=threading.Event()
  machine={'id':share['machine_id'],'base':'http://127.0.0.1:'+str(fixture.ApiTests.bridge.server_port),'token_file':Path(fixture.ApiTests.tmp.name)/'bridge-token','shared_share':share}
  def event(text):return ('event: stream\ndata: '+json.dumps({'thread_id':TID,'delta':text})+'\n\n').encode()
  def get(handler):
   handler.send_response(200);handler.send_header('Content-Type','text/event-stream');handler.end_headers();handler.wfile.write(event('FIRST AUTHORIZED'));handler.wfile.flush()
   if release.wait(3):
    store.revoke_share('alice',share['id']);handler.wfile.write(event('SECOND REVOKED PRIVATE'));handler.wfile.flush()
  with patch.object(fixture.app.Handler,'machine_target',return_value=(machine,[machine],None)),patch.object(fixture.FakeBridge,'do_GET',get):
   conn=http.client.HTTPConnection(*fixture.ApiTests.server.server_address,timeout=5)
   try:
    conn.request('GET','/api/codex/events?thread='+TID+'&provider=claude',headers={'X-WorkAnywhere-User':'bob'});response=conn.getresponse();self.assertEqual(response.status,200)
    first=b''
    for _ in range(12):
     line=response.readline();first+=line
     if b'FIRST AUTHORIZED' in line:break
     if not line:break
    self.assertIn(b'FIRST AUTHORIZED',first);release.set();remaining=response.read();self.assertNotIn(b'SECOND REVOKED PRIVATE',remaining)
   finally:release.set();conn.close()
if __name__=='__main__':unittest.main()
