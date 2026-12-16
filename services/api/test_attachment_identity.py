"""Authenticated viewer/capability metadata and last-moment sender binding."""
import json
import unittest
import test_thread_pins as fixture

THREAD='11111111-1111-4111-8111-111111111111'


class AttachmentIdentityHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.old_get=fixture.FakeBridge.do_GET
        cls.old_post=getattr(fixture.FakeBridge,'do_POST',None)
        cls.requests=[]
        cls.catalog={'provider':'codex','viewer_user':'not-the-authenticated-viewer','image_paste':True,'file_attachments':False,
                     'projects':[{'id':'p','provider':'codex','threads':[{'id':THREAD,'provider':'codex'}]}]}
        def send(handler,code,value):
            body=json.dumps(value).encode();handler.send_response(code);handler.send_header('Content-Type','application/json')
            handler.send_header('Content-Length',str(len(body)));handler.end_headers();handler.wfile.write(body)
        def get(handler):
            if handler.path=='/projects':return send(handler,200,cls.catalog)
            return send(handler,404,{'error':'Not found'})
        def post(handler):
            body=json.loads(handler.rfile.read(int(handler.headers['Content-Length'])))
            cls.requests.append((handler.path,body))
            send(handler,202,{'job_id':'a'*32,'thread_id':THREAD,'status':'waiting'})
        fixture.FakeBridge.do_GET=get;fixture.FakeBridge.do_POST=post
        fixture.ApiTests.setUpClass()

    @classmethod
    def tearDownClass(cls):
        fixture.ApiTests.tearDownClass();fixture.FakeBridge.do_GET=cls.old_get
        if cls.old_post is None:del fixture.FakeBridge.do_POST
        else:fixture.FakeBridge.do_POST=cls.old_post

    def setUp(self):type(self).requests.clear()

    def call(self,path,body,user='alice'):
        return fixture.ApiTests().request(path,'POST',json.dumps(body),user=user,**{'Content-Type':'application/json'})

    def test_actual_viewer_is_authenticated_account_and_single_backend_flags_stay_scoped(self):
        code,data=fixture.ApiTests().request('/api/codex/projects')
        self.assertEqual(code,200,data);self.assertEqual(data['viewer_user'],'alice')
        codex=next(p for p in data['providers'] if p['id']=='codex')
        self.assertTrue(codex['image_paste']);self.assertFalse(codex['file_attachments'])
        for other in [p for p in data['providers'] if p['id']!='codex']:
            self.assertNotIn('image_paste',other,'One backend cannot lend its capability to another')

    def test_changed_authenticated_account_rejects_before_any_native_submission(self):
        for path,body in [('/api/codex/threads/'+THREAD+'/turns',{'confirmed':True,'text':'synthetic'}),
                          ('/api/codex/quick-chat',{'confirmed':True,'text':'synthetic','provider':'codex'}),
                          ('/api/codex/projects/'+THREAD+'/threads',{'title':'Synthetic empty thread'})]:
            with self.subTest(path=path):
                code,data=self.call(path,{**body,'expected_user':'bob'})
                self.assertEqual(code,409,data);self.assertFalse(data['submitted']);self.assertEqual(self.requests,[])

    def test_matching_identity_is_stripped_before_native_bridge_and_legacy_client_remains_supported(self):
        path='/api/codex/threads/'+THREAD+'/turns';body={'confirmed':True,'text':'synthetic','expected_user':'alice'}
        self.assertEqual(self.call(path,body)[0],202)
        self.assertNotIn('expected_user',self.requests[-1][1])
        self.assertEqual(self.call(path,{'confirmed':True,'text':'legacy synthetic'})[0],202)
        self.assertEqual(len(self.requests),2)


if __name__=='__main__':unittest.main()
