"""Actual authenticated Claude HTTP, synthetic native file; no model process."""
import http.client
import json
from pathlib import Path
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_claude_bridge as fixture

THREAD='11111111-1111-4111-8111-111111111111'


class ClaudeReadingHTTPTests(unittest.TestCase):
    def setUp(self):
        case=fixture.BridgeTests();case.setUp();self.addCleanup(case.doCleanups)
        self.bridge=case.bridge;self.path=Path(case.tmp.name)/'native.jsonl'
        self.row={'uuid':'native-answer','type':'assistant','message':{'content':[{'type':'text','text':'Synthetic reply'}],'stop_reason':'end_turn'}}
        self.path.write_text(json.dumps(self.row)+'\n',encoding='utf-8')
        self.bridge.STATE['threads'][THREAD]={'id':THREAD,'provider':'claude','title':'Synthetic','cwd':case.tmp.name,
            'updated_at':1,'model':'default','messages':[],'native_path':str(self.path),'native_id':THREAD}
        self.addCleanup(self.bridge.native_sessions.forget,self.path)
        server=ThreadingHTTPServer(('127.0.0.1',0),self.bridge.Handler)
        self.server=server;threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)

    def call(self,path,payload=None,token='test-token'):
        conn=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        try:
            headers={'X-Voiceide-Bridge-Token':token}
            if payload is not None:headers['Content-Type']='application/json'
            conn.request('POST' if payload is not None else 'GET',path,json.dumps(payload) if payload is not None else None,headers)
            response=conn.getresponse();return response.status,json.loads(response.read())
        finally:conn.close()

    def test_history_catalog_and_verified_post_share_native_proof_without_task_writes(self):
        route='/threads/'+THREAD
        before=json.dumps(self.bridge.STATE,sort_keys=True)
        with patch.object(self.bridge.subprocess,'Popen',side_effect=AssertionError('No model launch')):
            code,page=self.call(route+'?queue=separate');self.assertEqual(code,200,page)
            self.assertTrue(page['read_sync_available']);self.assertEqual(page['messages'][-1]['read_marker'],page['read_head'])
            code,catalog=self.call('/projects');self.assertEqual(code,200,catalog)
            thread=next(t for p in catalog['projects'] for t in p['threads'] if t['id']==THREAD)
            self.assertEqual(thread['read_head'],page['read_head'])
            code,proof=self.call(route+'/read-progress?provider=claude');self.assertEqual(code,200,proof)
            self.assertEqual(proof['head'],page['read_head'])
            code,_=self.call(route+'/read-progress?provider=claude',{'marker':proof['head']});self.assertEqual(code,200)
        self.assertEqual(json.dumps(self.bridge.STATE,sort_keys=True),before)

    def test_auth_provider_forged_and_changed_native_proof_rejected(self):
        route='/threads/'+THREAD+'/read-progress?provider=claude'
        self.assertEqual(self.call(route,token='wrong')[0],403)
        self.assertEqual(self.call('/threads/'+THREAD+'/read-progress?provider=codex')[0],404)
        code,data=self.call(route);self.assertEqual(code,200,data)
        self.assertEqual(self.call(route,{'marker':{**data['head'],'seq':999999}})[0],409)
        edited={**self.row,'message':{'content':[{'type':'text','text':'Updated reply'}],'stop_reason':'end_turn'}}
        with self.path.open('a',encoding='utf-8') as stream:stream.write(json.dumps(edited)+'\n')
        self.assertEqual(self.call(route,{'marker':data['head']})[0],409)

    def test_provisional_append_keeps_body_and_disables_shared_read_head(self):
        with self.path.open('a',encoding='utf-8') as stream:stream.write(json.dumps({**self.row,'uuid':'uncommitted','parentUuid':'native-answer'}))
        code,page=self.call('/threads/'+THREAD+'?queue=separate');self.assertEqual(code,200,page)
        self.assertFalse(page['read_sync_available']);self.assertTrue(page['messages'])
        self.assertEqual(self.call('/threads/'+THREAD+'/read-progress?provider=claude')[0],503)

    def test_busy_native_parser_does_not_block_catalog_or_drop_thread(self):
        proof=self.call('/threads/'+THREAD+'/read-progress?provider=claude')[1]
        native=self.bridge.native_sessions;key=('claude',THREAD,str(self.path));state=native.CLAUDE_STATES[key]
        state.lock.acquire()
        try:
            start=time.monotonic();code,data=self.call('/projects');elapsed=time.monotonic()-start
            self.assertEqual(code,200,data);self.assertLess(elapsed,2)
            thread=next(t for p in data['projects'] for t in p['threads'] if t['id']==THREAD)
            self.assertTrue(thread['read_sync_available'])
            self.assertEqual(thread['read_head'],proof['head'],'An unchanged validated cache needs no parser lock')
        finally:state.lock.release()

    def test_uncertifiable_native_identity_preserves_readable_body(self):
        self.path.write_text(json.dumps({**self.row,'uuid':'x'*513})+'\n',encoding='utf-8')
        code,page=self.call('/threads/'+THREAD+'?queue=separate')
        self.assertEqual(code,200,page);self.assertFalse(page['read_sync_available'])
        self.assertEqual(page['messages'][0]['text'],'Synthetic reply')
        self.assertEqual(self.call('/threads/'+THREAD+'/read-progress?provider=claude')[0],503)

    def test_catalog_never_parses_native_body_and_invalidates_changed_cached_head(self):
        with patch.object(self.bridge.native_sessions,'claude_reading',side_effect=AssertionError('Catalog cannot parse native history')):
            code,catalog=self.call('/projects');self.assertEqual(code,200,catalog)
        thread=next(t for p in catalog['projects'] for t in p['threads'] if t['id']==THREAD)
        self.assertFalse(thread['read_sync_available'])
        self.call('/threads/'+THREAD+'/read-progress?provider=claude')
        with self.path.open('a',encoding='utf-8') as stream:
            stream.write(json.dumps({**self.row,'uuid':'new','parentUuid':'native-answer'})+'\n')
        with patch.object(self.bridge.native_sessions,'claude_reading',side_effect=AssertionError('Catalog cannot parse changed history')):
            code,catalog=self.call('/projects');self.assertEqual(code,200,catalog)
        thread=next(t for p in catalog['projects'] for t in p['threads'] if t['id']==THREAD)
        self.assertFalse(thread['read_sync_available'])

    def test_real_api_to_real_claude_bridge_persists_only_account_metadata(self):
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'services/api'))
        import test_thread_pins as api_fixture
        from read_progress import ProgressStore
        api_fixture.ApiTests.setUpClass();self.addCleanup(api_fixture.ApiTests.tearDownClass)
        app=api_fixture.app;root=Path(self.path.parent)
        token=root/'api-bridge-token';token.write_text('test-token',encoding='ascii')
        target={'bridge_port':self.server.server_port,'bridge_token_file':str(token)}
        app.WORKSPACES.write_text(json.dumps({'alice':target,'bob':target}),encoding='utf-8')
        store=ProgressStore(root/'read-progress')
        changed=patch.object(app.Handler,'read_progress_store',store);changed.start();self.addCleanup(changed.stop)
        marker=self.call('/threads/'+THREAD+'/read-progress?provider=claude')[1]['head']
        client=api_fixture.ApiTests()
        code,saved=client.request('/api/codex/threads/'+THREAD+'/read-progress?provider=claude','POST',
            json.dumps({'expected_user':'alice','marker':marker}),**{'Content-Type':'application/json'})
        self.assertEqual(code,200,saved);self.assertEqual(saved['marker'],marker)
        self.bridge.READING_HEAD_CACHE.clear()
        before=store.get('alice')
        code,head=client.request('/api/codex/threads/'+THREAD+'/read-progress?provider=claude')
        self.assertEqual(code,200,head);self.assertEqual(head['read_head'],marker)
        self.assertEqual(store.get('alice'),before,'Cold-source observation never marks a message read')
        code,baseline=client.request('/api/codex/read-progress');self.assertEqual(code,200,baseline)
        self.assertEqual(baseline['marks'][0]['provider'],'claude');self.assertEqual(baseline['marks'][0]['marker'],marker)
        self.assertEqual(client.request('/api/codex/read-progress',user='bob')[1]['marks'],[])
        self.assertNotIn('Synthetic reply',''.join(p.read_text() for p in (root/'read-progress').glob('*.json')))
        replacement=self.path.with_suffix('.new')
        user={'uuid':'older-row','type':'user','message':{'content':'older question'}}
        answer={**self.row,'parentUuid':'older-row'}
        replacement.write_text(json.dumps(user)+'\n'+json.dumps(answer)+'\n',encoding='utf-8')
        self.bridge.native_sessions.forget(self.path);replacement.replace(self.path)
        page=self.call('/threads/'+THREAD+'?queue=separate')[1]
        older=next(m['read_marker'] for m in page['messages'] if m['id']=='older-row')
        self.assertNotEqual(older['stream'],marker['stream'])
        def save(current):
            return client.request('/api/codex/threads/'+THREAD+'/read-progress?provider=claude','POST',
                json.dumps({'expected_user':'alice','marker':current}),**{'Content-Type':'application/json'})
        self.assertEqual(save(older)[0],409,'An old page cannot enter a changed native generation')
        self.assertEqual(client.request('/api/codex/read-progress')[1]['marks'][0]['marker'],marker)
        self.assertEqual(save(page['read_head'])[0],200)
        self.bridge.STATE['threads'].clear()
        self.assertEqual(client.request('/api/codex/read-progress')[1]['marks'],[])
        with patch.object(self.bridge.native_sessions,'claude_reading',side_effect=AssertionError('Revoked thread cannot be read')):
            self.assertEqual(client.request('/api/codex/threads/'+THREAD+'/read-progress?provider=claude')[0],403)
        self.assertTrue(store.get('alice'),'Revocation hides metadata; does not destroy saved progress')

    def test_multi_bridge_gemini_uses_its_own_ordered_source_and_rejects_old_generation(self):
        item=self.bridge.STATE['threads'][THREAD]
        item.pop('native_path');item['provider']='gemini'
        item['messages']=[{'id':'one','role':'user','text':'same'},
                          {'id':'two','role':'user','text':'same'},
                          {'id':'three','role':'assistant','text':'answer','phase':'final_answer'}]
        code,page=self.call('/threads/'+THREAD+'?queue=separate');self.assertEqual(code,200,page)
        self.assertEqual([m['id'] for m in page['messages']],['one','two','three'])
        self.assertTrue(page['read_sync_available'])
        route='/threads/'+THREAD+'/read-progress?provider=gemini'
        code,proof=self.call(route);self.assertEqual(code,200,proof)
        self.assertEqual(proof['head'],page['read_head'])
        self.assertEqual(self.call(route,{'marker':proof['head']})[0],200)
        self.assertEqual(self.call('/threads/'+THREAD+'/read-progress?provider=claude')[0],404)
        item['messages'][-1]['text']='new answer'
        self.assertEqual(self.call(route,{'marker':proof['head']})[0],409)


if __name__=='__main__':unittest.main()
