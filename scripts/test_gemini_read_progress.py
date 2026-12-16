"""Gemini's actual HTTP routes and native-shaped SQL, no agy/model process."""
import http.client
import json
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch
import test_gemini_queue_edit as provider_fixture
import test_gemini_standalone_attachments as standalone_fixture
import gemini_provider


class GeminiReadingTests(unittest.TestCase):
    def setUp(self):
        self.cases=[]
        for fixture,standalone in [(provider_fixture.GeminiQueueEditTests,False),(standalone_fixture.StandaloneAttachments,True)]:
            case=fixture();case.setUp();self.addCleanup(case.doCleanups)
            bridge=case.bridge if standalone else case.provider
            server=case.server if standalone else case.fixture.server
            tid=standalone_fixture.TID if standalone else provider_fixture.fixture.THREAD
            token='synthetic-token' if standalone else 'test-token'
            rows=[{'id':'user:one','role':'user','text':'same'},
                  {'id':'assistant:one','role':'assistant','phase':'final_answer','text':'answer'}]
            bridge.state['threads'][tid]['messages']=rows
            self.cases.append((case,bridge,server,tid,token))

    def call(self,context,suffix='',payload=None,token=None):
        _,_,server,tid,default_token=context
        connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
        try:
            headers={'X-Voiceide-Bridge-Token':token or default_token,'Content-Type':'application/json'}
            connection.request('POST' if payload is not None else 'GET','/threads/'+tid+suffix,
                json.dumps(payload) if payload is not None else None,headers)
            response=connection.getresponse();return response.status,json.loads(response.read())
        finally:connection.close()

    def test_http_history_and_source_proof_match_without_queue_or_model_changes(self):
        for context in self.cases:
            case,bridge,_,tid,_=context
            with self.subTest(provider=type(bridge).__name__):
                before=json.dumps(bridge.state,sort_keys=True)
                with patch('subprocess.Popen',side_effect=AssertionError('No model process')):
                    code,page=self.call(context,'?queue=separate');self.assertEqual(code,200,page)
                    self.assertTrue(page['read_sync_available'])
                    final=next(m for m in page['messages'] if m['id']=='assistant:one')
                    self.assertEqual(final['read_marker'],page['read_head'])
                    code,proof=self.call(context,'/read-progress?provider=gemini');self.assertEqual(code,200,proof)
                    self.assertEqual(proof['head'],page['read_head'])
                    self.assertEqual(self.call(context,'/read-progress?provider=gemini',{'marker':proof['head']})[0],200)
                    self.assertEqual(self.call(context,'/read-progress?provider=gemini',token='wrong')[0],403)
                self.assertEqual(json.dumps(bridge.state,sort_keys=True),before)
                with patch.object(gemini_provider,'is_ready',return_value=True):
                    projects=bridge.projects_snapshot()['projects'] if isinstance(case,standalone_fixture.StandaloneAttachments) else bridge.projects([])
                listed=next(t for p in projects for t in p['threads'] if t['id']==tid)
                self.assertTrue(listed['read_sync_available']);self.assertEqual(listed['read_head'],page['read_head'])

    def test_native_edit_or_append_invalidates_old_generation_and_queue_never_becomes_head(self):
        for context in self.cases:
            _,bridge,_,tid,_=context
            old=self.call(context,'/read-progress?provider=gemini')[1]['head']
            bridge.state['threads'][tid]['messages'].append({'id':'assistant:two','role':'assistant','text':'same'})
            fresh=self.call(context,'/read-progress?provider=gemini')[1]['head']
            self.assertEqual(fresh['id'],'assistant:two');self.assertNotEqual(fresh['stream'],old['stream'])
            self.assertEqual(self.call(context,'/read-progress?provider=gemini',{'marker':old})[0],409)
            bridge.state['threads'][tid]['messages'][-1]['text']='edited'
            self.assertEqual(self.call(context,'/read-progress?provider=gemini',{'marker':fresh})[0],409)
            bridge.state['jobs']['a'*32]={'id':'a'*32,'thread_id':tid,'status':'waiting','created_at':1000,'input_text':'pending'}
            head=self.call(context,'/read-progress?provider=gemini')[1]['head']
            self.assertEqual(head['id'],'assistant:two')
            self.assertEqual(self.call(context,'/read-progress?provider=gemini',{'marker':{**head,'id':'a'*32+':user'}})[0],409)

    def test_catalog_does_not_read_history_and_equal_length_edit_invalidates_head(self):
        for context in self.cases:
            case,bridge,_,tid,_=context
            def catalog():
                with patch.object(gemini_provider,'is_ready',return_value=True):
                    projects=bridge.projects_snapshot()['projects'] if isinstance(case,standalone_fixture.StandaloneAttachments) else bridge.projects([])
                return next(t for p in projects for t in p['threads'] if t['id']==tid)
            bridge._reading_head_cache.clear()
            with patch.object(bridge,'history',side_effect=AssertionError('Catalog cannot read source history')):
                self.assertFalse(catalog()['read_sync_available'])
            self.call(context,'/read-progress?provider=gemini')
            self.assertTrue(catalog()['read_sync_available'])
            bridge.state['threads'][tid]['messages'][-1]['text']='edited'
            with patch.object(bridge,'history',side_effect=AssertionError('Catalog cannot read edited history')):
                self.assertFalse(catalog()['read_sync_available'])

    def test_actual_native_sql_head_and_missing_native_source_do_not_forge_empty_success(self):
        for context in self.cases:
            case,bridge,_,tid,_=context
            root=case.root;native=root/'native-store'/'cascades'/(tid+'.pb');native.parent.mkdir(parents=True)
            native.write_bytes(b'synthetic native trajectory')
            dbpath=native.parent.parent/'conversation_summaries.db'
            with sqlite3.connect(dbpath) as db:
                db.execute('CREATE TABLE conversations_fts(conversation_id,chunk_index,user_body,agent_body,user_step_byte_offsets,agent_step_byte_offsets)')
                db.execute('INSERT INTO conversations_fts VALUES(?,?,?,?,?,?)',(tid,0,'question','native answer','[[1,0]]','[[9,0]]'))
            db.close()
            bridge.state['threads'][tid].update(native_id=tid,native_path=str(native),messages=[])
            code,page=self.call(context,'?queue=separate');self.assertEqual(code,200,page)
            self.assertTrue(page['read_sync_available']);self.assertEqual(page['read_head']['id'],tid+':step:9')
            self.assertEqual(self.call(context,'/read-progress?provider=gemini',{'marker':page['read_head']})[0],200)
            dbpath.unlink()
            self.assertEqual(self.call(context,'/read-progress?provider=gemini')[0],503)
            code,page=self.call(context,'?queue=separate');self.assertEqual(code,200,page);self.assertFalse(page['read_sync_available'])


if __name__=='__main__':unittest.main()
