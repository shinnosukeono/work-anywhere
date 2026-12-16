"""Real authenticated proxy query propagation; synthetic bridge, no models."""
import http.client,json,unittest
from urllib.parse import parse_qs,urlsplit
from unittest.mock import patch
import test_thread_pins as fixture
class HistoryProviderTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):fixture.ApiTests.setUpClass()
 @classmethod
 def tearDownClass(cls):fixture.ApiTests.tearDownClass()
 def test_explicit_provider_survives_history_proxy(self):
  observed=[]
  def get(handler):
   observed.append(handler.path);raw=json.dumps({'query':parse_qs(urlsplit(handler.path).query)}).encode()
   handler.send_response(200);handler.send_header('Content-Type','application/json');handler.send_header('Content-Length',str(len(raw)));handler.end_headers();handler.wfile.write(raw)
  path='/api/codex/threads/11111111-1111-4111-8111-111111111111'
  with patch.object(fixture.FakeBridge,'do_GET',get):
   for provider in ['codex','claude','gemini']:
    code,data=fixture.ApiTests().request(path+'?limit=5&cursor=synthetic&provider='+provider)
    self.assertEqual(code,200,data);self.assertEqual(data['query'].get('provider'),[provider]);self.assertEqual(data['query']['cursor'],['synthetic'])
   count=len(observed)
   for query in ['provider=codex&provider=claude','provider=unknown','provider=']:
    self.assertEqual(fixture.ApiTests().request(path+'?'+query)[0],400)
   self.assertEqual(len(observed),count,'Invalid provider never reaches the bridge')
 def test_history_identity_comes_from_authenticated_proxy_not_bridge(self):
  def get(handler):
   raw=json.dumps({'messages':[],'history_identity':{'user':'forged','machine':'forged','provider':'claude','thread':'forged'}}).encode();handler.send_response(200);handler.send_header('Content-Type','application/json');handler.send_header('Content-Length',str(len(raw)));handler.end_headers();handler.wfile.write(raw)
  tid='11111111-1111-4111-8111-111111111111'
  with patch.object(fixture.FakeBridge,'do_GET',get):
   code,data=fixture.ApiTests().request('/api/codex/threads/'+tid+'?provider=codex')
   self.assertEqual(code,200);self.assertEqual(data['history_identity']['user'],'alice');self.assertEqual(data['history_identity']['provider'],'codex');self.assertEqual(data['history_identity']['thread'],tid);self.assertNotEqual(data['history_identity']['machine'],'forged')
 def test_shared_history_cannot_switch_recorded_provider(self):
  store=fixture.app.Handler.team_store
  share=store.upsert_share('alice','alpha','bob',['codex','claude'])
  tid='33333333-3333-4333-8333-333333333333';store.record_thread(tid,share,'codex',guest_user='bob')
  machine={'id':share['machine_id'],'shared_share':share};calls=[]
  def bridge(handler,path,*args):calls.append(path);return 200,{'messages':[]}
  with patch.object(fixture.app.Handler,'machine_target',return_value=(machine,[machine],None)),patch.object(fixture.app.Handler,'bridge_request',bridge):
   self.assertEqual(fixture.ApiTests().request('/api/codex/threads/'+tid+'?provider=claude',user='bob')[0],403)
   self.assertEqual(calls,[],'Even an allowed tool cannot borrow another tool same-UUID thread')
   self.assertEqual(fixture.ApiTests().request('/api/codex/threads/'+tid+'?provider=codex',user='bob')[0],200)
   self.assertEqual(fixture.ApiTests().request('/api/codex/threads/'+tid,user='bob')[0],200)
   self.assertIn('provider=codex',calls[-1],'Legacy shared reads use their recorded native provider')
if __name__=='__main__':unittest.main()
