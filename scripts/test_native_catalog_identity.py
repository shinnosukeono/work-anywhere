"""Actual bridge catalog reconciliation and JSON persistence; synthetic authorized scans only."""
import copy
import json
import unittest
from unittest.mock import patch
import test_claude_bridge
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'services/bridge'))
import session_policy

class CatalogIdentityTests(unittest.TestCase):
    def setUp(self):
        self.fx=test_claude_bridge.BridgeTests();self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        self.b=self.fx.bridge

    def test_scoped_same_native_id_survives_rescan_short_scan_and_disk_reload(self):
        b=self.b;tid='11111111-1111-4111-8111-111111111111'
        base={'id':tid,'native_id':tid,'provider':'codex','title':'Same title','native_path':str(b.ROOT/'synthetic.jsonl'),'cwd':str(b.ROOT),'updated_at':1,'archived':False,'external_active':False,'session_origin':'desktop','local_open':False}
        sources=[base,dict(base,provider='claude',session_origin='plugin'),dict(base,account_id='other-account'),dict(base,machine_id='other-machine'),dict(base,id='22222222-2222-4222-8222-222222222222',native_id='22222222-2222-4222-8222-222222222222')]
        original=dict(base,messages=[{'id':'existing','role':'user','text':'Original body'}],imported=False)
        b.STATE['threads'][tid]=original;b.STATE['source_retention_version']=1
        jobs={state:{'id':state,'thread_id':tid,'status':state,'input_text':'Keep '+state,'attachments':[{'id':'asset-'+state}]} for state in ('waiting','running','completed','failed')}
        b.STATE['jobs'].update(copy.deepcopy(jobs))
        with patch.object(b,'MULTI',True),patch.object(b,'ENABLED',{'codex','claude'}),patch.object(b,'GEMINI',None),patch.object(b.native_sessions,'discover',return_value=sources),patch.object(b.native_sessions,'codex_terminal_writers',return_value=set()),patch.object(b,'thread_gone',return_value=False):
            b.refresh_native()
            before={session_policy.identity_key(row):row['id'] for row in b.STATE['threads'].values()}
            self.assertEqual(len(before),len(sources));self.assertEqual(b.STATE['threads'][tid]['messages'],original['messages']);self.assertEqual(b.STATE['jobs'],jobs)
            b.refresh_native();self.assertEqual({session_policy.identity_key(row):row['id'] for row in b.STATE['threads'].values()},before)
            with patch.object(b.native_sessions,'discover',return_value=[]):b.refresh_native()
            self.assertEqual(len(b.STATE['threads']),len(sources));self.assertEqual(b.STATE['jobs'],jobs)
        disk=json.loads(b.STATE_FILE.read_text(encoding='utf-8'))
        self.assertEqual({session_policy.identity_key(row):row['id'] for row in disk['threads'].values()},before)
        self.assertEqual(disk['jobs'],jobs)

    def test_alias_http_history_and_queued_native_command_keep_original_identity(self):
        import http.client
        import threading
        from http.server import ThreadingHTTPServer
        b=self.b;tid='11111111-1111-4111-8111-111111111111'
        path=b.ROOT/'.claude/projects/synthetic'/ (tid+'.jsonl');path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'uuid':'native-user','type':'user','message':{'content':'Only Claude native body'}})+'\n',encoding='utf-8')
        original={'id':tid,'native_id':tid,'provider':'codex','title':'Same title','cwd':str(b.ROOT),'updated_at':1,'messages':[{'id':'codex-user','role':'user','text':'Only Codex original body'}]}
        source={'id':tid,'native_id':tid,'provider':'claude','title':'Same title','cwd':str(b.ROOT),'updated_at':1,'native_path':str(path),'session_origin':'plugin','archived':False,'external_active':False,'resumable':True}
        alias=session_policy.catalog_id({tid:original},source)
        b.STATE['threads'].update({tid:original,alias:dict(source,id=alias,messages=[])});b.STATE['source_retention_version']=1
        server=ThreadingHTTPServer(('127.0.0.1',0),b.Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
        def call(route,payload=None):
            connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            try:
                connection.request('POST' if payload is not None else 'GET',route,body=json.dumps(payload).encode() if payload is not None else None,headers={'X-Voiceide-Bridge-Token':'test-token','Content-Type':'application/json'})
                response=connection.getresponse();return response.status,json.loads(response.read())
            finally:connection.close()
        try:
            with patch.object(b.native_sessions,'HOME',b.ROOT):
                code,history=call('/threads/'+alias+'?provider=claude');self.assertEqual(code,200,history)
                self.assertIn('Only Claude native body',[m['text'] for m in history['messages']]);self.assertNotIn('Only Codex original body',[m['text'] for m in history['messages']])
                self.assertEqual(call('/threads/'+alias+'?provider=codex')[0],404)
                with patch.object(b,'stop_thread',return_value={'stopped':True}) as stop:
                    self.assertEqual(call('/threads/'+alias+'/stop',{'provider':'codex'})[0],404);stop.assert_not_called()
                    self.assertEqual(call('/threads/'+alias+'/stop',{'provider':'claude'})[0],200);stop.assert_called_once_with(alias)
                code,accepted=call('/threads/'+alias+'/turns',{'provider':'claude','text':'Synthetic alias request','confirmed':True})
                self.assertEqual(code,202,accepted);job=b.STATE['jobs'][accepted['job_id']];self.assertEqual(job['thread_id'],alias)
                process,_=self.fx.command_process([{'type':'result','result':'Synthetic completed'}])
                with patch.object(b.subprocess,'Popen',return_value=process) as launch:
                    b.execute(job)
                command=launch.call_args.args[0];self.assertIn('--resume',command);self.assertEqual(command[command.index('--resume')+1],tid);self.assertNotIn(alias,command)
                self.assertEqual(b.STATE['threads'][tid],original)
        finally:server.shutdown();server.server_close()

if __name__=='__main__':unittest.main()
