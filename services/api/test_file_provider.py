"""Provider propagation for file transports; no native/model execution."""
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit
import test_thread_pins as fixture
class FileProviderTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):fixture.ApiTests.setUpClass()
 @classmethod
 def tearDownClass(cls):fixture.ApiTests.tearDownClass()
 def test_all_file_transports_keep_provider_and_reject_bad_queries(self):
  calls=[]
  def text(handler,path,*args):calls.append(path);return 200,{'query':parse_qs(urlsplit(path).query)}
  def binary(handler,machine,path,**kwargs):calls.append(path);return handler.send_json(200,{'query':parse_qs(urlsplit(path).query)})
  with patch.object(fixture.app.Handler,'bridge_request',text),patch.object(fixture.app.Handler,'_serve_bridge_attachment',binary):
   for endpoint in ['file','image','vector','pdf','download']:
    path='/api/codex/threads/11111111-1111-4111-8111-111111111111/'+endpoint+'?path=notes.md'
    for provider in ['codex','claude','gemini']:
     code,data=fixture.ApiTests().request(path+'&provider='+provider)
     self.assertEqual(code,200,data);self.assertEqual(data['query']['provider'],[provider]);self.assertEqual(data['query']['path'],['notes.md'])
    count=len(calls)
    for query in ['provider=unknown','provider=','provider=codex&provider=claude']:
     self.assertEqual(fixture.ApiTests().request(path+'&'+query)[0],400)
    self.assertEqual(len(calls),count)
 def test_shared_images_cannot_borrow_other_tool_and_raw_paths_stay_denied(self):
  store=fixture.app.Handler.team_store;share=store.upsert_share('alice','alpha','bob',['codex','claude'])
  tid='33333333-3333-4333-8333-333333333333';store.record_thread(tid,share,'claude',guest_user='bob')
  machine={'id':share['machine_id'],'shared_share':share};calls=[]
  def shared(handler,*args):calls.append(args);return handler.send_json(200,{'bound':True})
  with patch.object(fixture.app.Handler,'machine_target',return_value=(machine,[machine],None)),patch.object(fixture.app.Handler,'_serve_shared_image',shared):
   path='/api/codex/threads/'+tid+'/image?message_id=message&image_href=photo.png'
   self.assertEqual(fixture.ApiTests().request(path+'&provider=codex',user='bob')[0],403);self.assertEqual(calls,[])
   self.assertEqual(fixture.ApiTests().request(path+'&provider=claude',user='bob')[0],200)
   self.assertEqual(fixture.ApiTests().request('/api/codex/threads/'+tid+'/image?path=photo.png&provider=claude',user='bob')[0],403)
   for endpoint in ['file','vector','pdf','download']:
    self.assertEqual(fixture.ApiTests().request('/api/codex/threads/'+tid+'/'+endpoint+'?path=notes.md&provider=claude',user='bob')[0],403)
 def test_attachment_proxy_preserves_provider_inline_and_download(self):
  calls=[]
  def binary(handler,machine,path,**kwargs):calls.append((path,kwargs));return handler.send_json(200,{'query':parse_qs(urlsplit(path).query)})
  path='/api/codex/threads/11111111-1111-4111-8111-111111111111/attachments/'+'a'*32
  with patch.object(fixture.app.Handler,'_serve_bridge_attachment',binary):
   for provider in ['codex','claude','gemini']:
    for suffix in ['', '&inline=1']:
     code,data=fixture.ApiTests().request(path+'?provider='+provider+suffix)
     self.assertEqual(code,200,data);self.assertEqual(data['query']['provider'],[provider])
     self.assertEqual(calls[-1][1].get('inline_pdf',False),bool(suffix))
   count=len(calls)
   for query in ['provider=','provider=unknown','provider=codex&provider=claude']:
    self.assertEqual(fixture.ApiTests().request(path+'?'+query)[0],400)
   self.assertEqual(len(calls),count)
if __name__=='__main__':unittest.main()
