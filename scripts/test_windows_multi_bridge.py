"""Real loopback HTTP for the Windows adapter; synthetic state, no workers/models."""
import base64
import hashlib
import http.client
import importlib.util
import json
import os
from pathlib import Path
import sys
import sqlite3
from types import SimpleNamespace
import threading
import time
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import test_claude_bridge

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'services/bridge'),str(ROOT/'services/api')]
import desktop_bridge as desktop
import native_sessions
from image_attachments import MAX_REQUEST_BYTES
CODEX='11111111-1111-1111-1111-111111111111'

class WindowsAdapterTests(unittest.TestCase):
    def test_read_progress_same_uuid_uses_explicit_native_provider(self):
        native=self.root/'read-native';native.mkdir()
        item={'id':'native-item','type':'agentMessage','text':'Synthetic Codex read'}
        with sqlite3.connect(native/'thread_history_1.sqlite') as db:
            db.execute('CREATE TABLE thread_items(thread_id,turn_id,item_id,rollout_ordinal,updated_at_ordinal,item_json,item_type)')
            db.execute('INSERT INTO thread_items VALUES(?,?,?,?,?,?,?)',(CODEX,'turn','native-item',1,1,json.dumps(item),'agentMessage'))
        self.claude.STATE['threads'][CODEX]={'id':CODEX,'provider':'claude','cwd':str(self.root)}
        def get(provider,token='test-token'):
            connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
            self.addCleanup(connection.close)
            connection.request('GET','/threads/'+CODEX+'/read-progress?provider='+provider,headers={'X-Voiceide-Bridge-Token':token})
            response=connection.getresponse();return response.status,json.loads(response.read())
        with patch.object(desktop,'CODEX_HOME',native),patch.object(desktop,'visible_thread',return_value={'id':CODEX,'cwd':str(self.root)}),patch.object(desktop,'rpc',side_effect=AssertionError('No model RPC for reading')):
            self.assertEqual(get('codex',token='wrong')[0],403)
            code,data=get('codex');self.assertEqual(code,200,data)
            self.assertEqual(data['head']['id'],'turn:native-item')
            self.assertEqual(self.post('/threads/'+CODEX+'/read-progress?provider=codex',{'marker':data['head']})[0],200)
            # An existing Claude thread without a native transcript must be
            # unavailable, never borrow the same UUID's Codex native proof.
            self.assertEqual(get('claude')[0],503)
            transcript=self.root/'claude-reading.jsonl'
            transcript.write_text(json.dumps({'uuid':'native-claude','type':'assistant',
                'message':{'content':[{'type':'text','text':'Synthetic Claude read'}],'stop_reason':'end_turn'}})+'\n',encoding='utf-8')
            self.addCleanup(self.claude.native_sessions.forget,transcript)
            self.claude.STATE['threads'][CODEX].update(native_path=str(transcript),native_id=CODEX)
            code,claude_read=get('claude');self.assertEqual(code,200,claude_read)
            self.assertEqual(claude_read['head']['id'],'native-claude')
            self.assertEqual(self.post('/threads/'+CODEX+'/read-progress?provider=claude',{'marker':claude_read['head']})[0],200)
            self.assertEqual(self.post('/threads/'+CODEX+'/read-progress?provider=codex',{'marker':claude_read['head']})[0],409)
            self.assertEqual(self.post('/threads/'+CODEX+'/read-progress?provider=claude',{'marker':data['head']})[0],409)
            self.assertEqual(get('codex')[1]['head'],data['head'])

    def test_history_same_uuid_respects_explicit_provider(self):
        self.claude.STATE['threads'][CODEX]={'id':CODEX,'provider':'claude','cwd':str(self.root)}
        def get(query,token='test-token'):
            connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
            self.addCleanup(connection.close)
            connection.request('GET','/threads/'+CODEX+'?'+query,headers={'X-Voiceide-Bridge-Token':token})
            response=connection.getresponse();return response.status,json.loads(response.read())
        with patch.object(desktop.Handler,'do_GET',lambda h:h.send_json(200,{'source':'codex'})), \
                patch.object(self.claude.Handler,'do_GET',lambda h:h.send_json(200,{'source':'claude'})):
            self.assertEqual(get('provider=codex'),(200,{'source':'codex'}))
            self.assertEqual(get('provider=claude'),(200,{'source':'claude'}))
            self.assertEqual(get('limit=5'),(200,{'source':'claude'}),'Legacy no-provider route remains compatible')
            self.assertEqual(get('provider=codex&provider=claude')[0],400)
            self.assertEqual(get('provider=unknown')[0],400)
            self.assertEqual(get('provider=codex',token='wrong')[0],403)

    def test_history_codex_and_gemini_same_uuid_do_not_cross(self):
        def get(provider):
            connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
            self.addCleanup(connection.close)
            connection.request('GET','/threads/'+CODEX+'?provider='+provider,headers={'X-Voiceide-Bridge-Token':'test-token'})
            response=connection.getresponse();return response.status,json.loads(response.read())
        with patch.object(desktop,'visible_thread',return_value={'id':CODEX,'cwd':str(self.root)}), \
                patch.object(desktop.GEMINI,'has_thread',return_value=True), \
                patch.object(desktop.GEMINI,'history',return_value={'messages':[{'text':'Gemini history'}]}), \
                patch.object(desktop,'history',return_value={'messages':[{'text':'Codex history'}]}):
            code,data=get('codex');self.assertEqual(code,200,data);self.assertEqual(data['messages'][0]['text'],'Codex history')
            code,data=get('gemini');self.assertEqual(code,200,data);self.assertEqual(data['messages'][0]['text'],'Gemini history')

    def test_event_subscription_same_uuid_respects_explicit_provider(self):
        self.claude.STATE['threads'][CODEX]={'id':CODEX,'provider':'claude','cwd':str(self.root)}
        def get(provider):
            connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10);self.addCleanup(connection.close)
            connection.request('GET','/events?thread='+CODEX+'&provider='+provider,headers={'X-Voiceide-Bridge-Token':'test-token'})
            response=connection.getresponse();return response.status,json.loads(response.read())
        with patch.object(desktop.Handler,'do_GET',lambda h:h.send_json(200,{'source':'codex'})),patch.object(self.claude.Handler,'do_GET',lambda h:h.send_json(200,{'source':'claude'})):
            self.assertEqual(get('codex'),(200,{'source':'codex'}));self.assertEqual(get('claude'),(200,{'source':'claude'}))
            self.assertEqual(get('unknown')[0],400)

    def test_approval_same_uuid_respects_explicit_provider(self):
        self.claude.STATE['threads'][CODEX]={'id':CODEX,'provider':'claude','cwd':str(self.root)}
        def accept(source):
            def post(handler):
                payload=json.loads(handler.rfile.read(int(handler.headers['Content-Length'])))
                handler.send_json(200,{'source':source,'payload':payload})
            return post
        with patch.object(desktop.Handler,'do_POST',accept('codex')),patch.object(self.claude.Handler,'do_POST',accept('claude')):
            for provider,source in [('codex','codex'),('claude','claude'),('gemini','codex')]:
                code,data=self.post('/threads/'+CODEX+'/approvals/synthetic-request',{'provider':provider,'decision':'deny'})
                self.assertEqual(code,200,data);self.assertEqual(data['source'],source)

    def test_legacy_stop_same_uuid_uses_requested_source(self):
        self.claude.STATE['threads'][CODEX]={'id':CODEX,'provider':'claude','cwd':str(self.root)}
        def accept(source):
            def post(handler):
                payload=json.loads(handler.rfile.read(int(handler.headers['Content-Length'])))
                handler.send_json(200,{'source':source,'payload':payload})
            return post
        with patch.object(desktop.Handler,'do_POST',accept('codex')),patch.object(self.claude.Handler,'do_POST',accept('claude')):
            for provider,source in [('codex','codex'),('claude','claude'),('gemini','codex')]:
                code,data=self.post('/threads/'+CODEX+'/stop',{'provider':provider})
                self.assertEqual(code,200,data);self.assertEqual(data['source'],source)
                self.assertEqual(data['payload'],{'provider':provider})

    def test_legacy_stop_native_source_guards_before_side_effect(self):
        with patch.object(desktop,'visible_thread',return_value=False),patch.object(desktop.GEMINI,'has_thread',return_value=True),patch.object(desktop.GEMINI,'stop_thread',return_value=True) as stop:
            code,data=self.post('/threads/'+CODEX+'/stop',{'provider':'codex'})
            self.assertEqual(code,404,data);stop.assert_not_called()
            code,data=self.post('/threads/'+CODEX+'/stop',{'provider':'gemini'})
            self.assertEqual(code,200,data);stop.assert_called_once_with(CODEX)
        self.claude.STATE['threads'][CODEX]={'id':CODEX,'provider':'claude','cwd':str(self.root)}
        with patch.object(self.claude,'stop_thread',return_value={'stopped':True}) as stop:
            # Reach the CLI adapter directly, bypassing aggregate routing only in the fixture.
            with patch.object(self.adapter.Handler,'is_claude',return_value=True):
                self.assertEqual(self.post('/threads/'+CODEX+'/stop',{})[0],200)
            stop.assert_called_once_with(CODEX)

    def test_queue_actions_same_id_do_not_call_other_source(self):
        jid='e'*32;desktop.JOBS[jid]={'id':jid,'thread_id':CODEX,'status':'waiting','draft_text':'Codex queue','input_text':'Codex queue','cwd':str(self.root),'events':[]}
        with patch.object(desktop.GEMINI,'has_job',return_value=True),patch.object(desktop.GEMINI,'queue_action',return_value={'job_id':jid,'status':'cancelled'}) as gemini,patch.object(desktop,'cancel_waiting_job',return_value=(200,{'job_id':jid,'status':'cancelled'})) as cancel,patch.object(desktop,'claim_queued_job',return_value=True) as claim:
            code,data=self.post('/jobs/'+jid+'/cancel',{'provider':'codex'})
            self.assertEqual(code,200,data);cancel.assert_called_once_with(jid);gemini.assert_not_called()
            code,data=self.post('/jobs/'+jid+'/run',{'provider':'codex'})
            self.assertEqual(code,200,data);claim.assert_called_once_with(jid,'run');gemini.assert_not_called()
            code,data=self.post('/jobs/'+jid+'/cancel',{'provider':'gemini'})
            self.assertEqual(code,200,data);gemini.assert_called_once_with(jid,'cancel')

    def test_edit_snapshot_codex_gemini_same_id_is_scoped(self):
        jid='c'*32
        desktop.JOBS[jid]={'id':jid,'thread_id':CODEX,'status':'waiting','draft_text':'Codex original','input_text':'Codex original','events':[],'attachments':[]}
        def get(provider):
            connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10);self.addCleanup(connection.close)
            connection.request('GET','/jobs/'+jid+'/edit?provider='+provider,headers={'X-Voiceide-Bridge-Token':'test-token'})
            response=connection.getresponse();return response.status,json.loads(response.read())
        with patch.object(desktop.GEMINI,'has_job',return_value=True),patch.object(desktop.GEMINI,'edit_waiting_job',return_value={'text':'Gemini original'}) as gemini:
            code,data=get('codex');self.assertEqual(code,200,data);self.assertEqual(data['text'],'Codex original');gemini.assert_not_called()
            code,data=get('gemini');self.assertEqual(code,200,data);self.assertEqual(data['text'],'Gemini original')

            desktop.QUEUE_DIR.mkdir(parents=True,exist_ok=True)
            target=desktop.QUEUE_DIR/(jid+'.json');target.write_text(json.dumps(desktop.JOBS[jid]))
            code,data=self.post('/jobs/'+jid+'/edit',{'provider':'codex','thread_id':CODEX,'version':0,'text':'Codex edited'})
            self.assertEqual(code,200,data);self.assertEqual(data['text'],'Codex edited')
            self.assertEqual(json.loads(target.read_text())['draft_text'],'Codex edited')
            self.assertEqual(gemini.call_count,1,'Codex save must not call same-ID Gemini editor')


    def test_job_status_same_id_respects_explicit_source(self):
        jid='b'*32
        desktop.JOBS[jid]={'id':jid,'thread_id':CODEX,'status':'waiting','draft_text':'Codex private','events':[]}
        self.claude.STATE['threads'][CODEX]={'id':CODEX,'provider':'claude','cwd':str(self.root)}
        self.claude.STATE['jobs'][jid]={'id':jid,'thread_id':CODEX,'provider':'claude','status':'waiting','input_text':'Claude private'}
        def get(provider):
            connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10);self.addCleanup(connection.close)
            connection.request('GET','/jobs/'+jid+'?provider='+provider,headers={'X-Voiceide-Bridge-Token':'test-token'})
            response=connection.getresponse();return response.status,json.loads(response.read())
        with patch.object(desktop.GEMINI,'get_job',return_value={'id':jid,'thread_id':CODEX,'input_text':'Gemini private'}):
            for provider,text in [('codex','Codex private'),('claude','Claude private'),('gemini','Gemini private')]:
                code,data=get(provider);self.assertEqual(code,200,data);self.assertEqual(data['input_text'],text)
            for provider in ['','unknown','codex&provider=claude']:self.assertEqual(get(provider)[0],400)

    def test_interrupt_codex_gemini_collision_does_not_signal_other_source(self):
        payload={'job_id':'a'*32,'turn_id':'synthetic-turn','provider':'codex'}
        with patch.object(desktop,'visible_thread',return_value={'id':CODEX,'cwd':str(self.root)}),patch.object(desktop.GEMINI,'has_thread',return_value=True),patch.object(desktop.GEMINI,'interrupt_current_turn',return_value={'queue_preserved':True}) as gemini:
            code,data=self.post('/threads/'+CODEX+'/interrupt',payload)
            self.assertEqual(code,501,data);gemini.assert_not_called()
            code,data=self.post('/threads/'+CODEX+'/interrupt',{**payload,'provider':'gemini'})
            self.assertEqual(code,200,data);gemini.assert_called_once()

    def test_delete_codex_gemini_collision_never_deletes_other_source(self):
        with patch.object(desktop,'visible_thread',return_value={'id':CODEX,'cwd':str(self.root)}),patch.object(desktop.GEMINI,'has_thread',return_value=True),patch.object(desktop.GEMINI,'delete_thread',return_value={'deleted':True}) as gemini,patch.object(desktop,'rpc',return_value={}) as codex:
            code,data=self.post('/threads/'+CODEX+'/delete',{'provider':'codex'})
            self.assertEqual(code,200,data);codex.assert_called_once_with('thread/archive',{'threadId':CODEX});gemini.assert_not_called()
            code,data=self.post('/threads/'+CODEX+'/delete',{'provider':'gemini'})
            self.assertEqual(code,200,data);gemini.assert_called_once_with(CODEX);self.assertEqual(codex.call_count,1)

    def test_fork_codex_gemini_collision_uses_requested_native_source(self):
        response=SimpleNamespace(returncode=0,stdout=json.dumps({'thread_id':CODEX,'title':'synthetic'}).encode())
        with patch.object(desktop,'visible_thread',return_value={'id':CODEX,'cwd':str(self.root)}),patch.object(desktop.GEMINI,'has_thread',return_value=True),patch.object(desktop.GEMINI,'fork_thread',return_value={'thread_id':CODEX,'title':'Gemini fork'}) as gemini,patch.object(desktop.subprocess,'run',return_value=response) as codex:
            code,data=self.post('/threads/'+CODEX+'/fork',{'provider':'codex','title':'synthetic'})
            self.assertEqual(code,201,data);self.assertEqual(codex.call_count,1);gemini.assert_not_called()
            code,data=self.post('/threads/'+CODEX+'/fork',{'provider':'gemini','title':'Gemini fork'})
            self.assertEqual(code,201,data);self.assertEqual(codex.call_count,1);gemini.assert_called_once_with(CODEX,'Gemini fork')

    def test_rename_codex_gemini_collision_does_not_change_other_source(self):
        response=SimpleNamespace(returncode=0,stdout=json.dumps({'thread_id':CODEX,'title':'synthetic','renamed':True}).encode())
        with patch.object(desktop,'visible_thread',return_value={'id':CODEX,'cwd':str(self.root)}),patch.object(desktop.GEMINI,'has_thread',return_value=True),patch.object(desktop.GEMINI,'rename_thread',return_value={'thread_id':CODEX,'title':'Gemini title'}) as gemini,patch.object(desktop.subprocess,'run',return_value=response) as codex:
            code,data=self.post('/threads/'+CODEX+'/rename',{'provider':'codex','title':'synthetic'})
            self.assertEqual(code,200,data);self.assertEqual(codex.call_count,1);gemini.assert_not_called()
            code,data=self.post('/threads/'+CODEX+'/rename',{'provider':'gemini','title':'Gemini title'})
            self.assertEqual(code,200,data);self.assertEqual(codex.call_count,1);gemini.assert_called_once_with(CODEX,'Gemini title')
        with patch.object(desktop.GEMINI,'has_thread',return_value=False),patch.object(desktop.subprocess,'run') as codex:
            self.assertEqual(self.post('/threads/'+CODEX+'/rename',{'provider':'gemini','title':'missing'})[0],404)
            codex.assert_not_called()

    def test_rename_same_uuid_uses_requested_source(self):
        self.claude.STATE['threads'][CODEX]={'id':CODEX,'provider':'claude','cwd':str(self.root)}
        def accept(source):
            def post(handler):
                body=json.loads(handler.rfile.read(int(handler.headers['Content-Length'])))
                handler.send_json(200,{'source':source,'payload':body})
            return post
        with patch.object(desktop.Handler,'do_POST',accept('codex')),patch.object(self.claude.Handler,'do_POST',accept('claude')):
            for provider,source in [('codex','codex'),('claude','claude'),('gemini','codex')]:
                code,data=self.post('/threads/'+CODEX+'/rename',{'provider':provider,'title':'synthetic'})
                self.assertEqual(code,200,data);self.assertEqual(data['source'],source)
            for provider in ('unknown','',None,[],{}):
                self.assertEqual(self.post('/threads/'+CODEX+'/rename',{'provider':provider,'title':'synthetic'})[0],400)

    def test_turn_same_uuid_respects_explicit_provider(self):
        self.claude.STATE['threads'][CODEX]={'id':CODEX,'provider':'claude','cwd':str(self.root)}
        def accept(source):
            def post(handler):
                body=json.loads(handler.rfile.read(int(handler.headers['Content-Length'])))
                handler.send_json(202,{'source':source,'payload':body})
            return post
        with patch.object(desktop.Handler,'do_POST',accept('codex')), patch.object(self.claude.Handler,'do_POST',accept('claude')):
            for provider,source in [('codex','codex'),('claude','claude'),('gemini','codex')]:
                code,data=self.post('/threads/'+CODEX+'/turns',{'provider':provider,'text':'synthetic','confirmed':True})
                self.assertEqual(code,202,data);self.assertEqual(data['source'],source)
                self.assertEqual(data['payload']['provider'],provider)
            for provider in ('unknown','',None,[],{}):
                self.assertEqual(self.post('/threads/'+CODEX+'/turns',{'provider':provider,'text':'synthetic','confirmed':True})[0],400)
            self.assertEqual(self.post('/threads/'+CODEX+'/turns',{'text':'legacy','confirmed':True})[1]['source'],'claude')

    def test_desktop_turn_codex_gemini_collision_is_scoped(self):
        payload={'text':'synthetic','confirmed':True,'mode':'queue'}
        with patch.object(desktop.GEMINI,'has_thread',return_value=True), patch.object(desktop.GEMINI,'submit',return_value={'job_id':'gemini-job'}) as gemini, patch.object(desktop,'visible_thread',return_value={'id':CODEX,'cwd':str(self.root)}), patch.object(desktop,'queue_codex_task',return_value=(202,{'job_id':'codex-job'})) as codex_submit:
            code,data=self.post('/threads/'+CODEX+'/turns',{**payload,'provider':'codex'})
            self.assertEqual(code,202,data);self.assertEqual(data['job_id'],'codex-job');gemini.assert_not_called()
            code,data=self.post('/threads/'+CODEX+'/turns',{**payload,'provider':'gemini'})
            self.assertEqual(code,202,data);self.assertEqual(data['job_id'],'gemini-job');self.assertEqual(codex_submit.call_count,1)
        with patch.object(desktop.GEMINI,'has_thread',return_value=False), patch.object(desktop,'queue_codex_task',side_effect=AssertionError('No fallback')):
            self.assertEqual(self.post('/threads/'+CODEX+'/turns',{**payload,'provider':'gemini'})[0],404)

    def test_file_same_uuid_uses_explicit_source_cwd(self):
        from urllib.parse import urlencode
        codex_root=self.root/'codex-files';claude_root=self.root/'claude-files'
        codex_root.mkdir();claude_root.mkdir()
        (codex_root/'notes.md').write_text('Codex file bytes',encoding='utf-8')
        (claude_root/'notes.md').write_text('Claude file bytes',encoding='utf-8')
        self.claude.STATE['threads'][CODEX]={'id':CODEX,'provider':'claude','cwd':str(claude_root)}
        def get(provider):
            conn=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10);self.addCleanup(conn.close)
            conn.request('GET','/threads/'+CODEX+'/file?'+urlencode({'path':'notes.md','provider':provider}),headers={'X-Voiceide-Bridge-Token':'test-token'})
            r=conn.getresponse();return r.status,json.loads(r.read())
        with patch.object(desktop,'visible_thread',return_value={'id':CODEX,'cwd':str(codex_root)}),patch.object(desktop,'project_roots',return_value=[{'id':'codex-p','root':str(codex_root)}]):
            code,data=get('codex');self.assertEqual(code,200,data);self.assertEqual(data['text'],'Codex file bytes')
            code,data=get('claude');self.assertEqual(code,200,data);self.assertEqual(data['text'],'Claude file bytes')
            self.assertEqual(get('unknown')[0],400);self.assertEqual(get('')[0],400)

    def test_file_codex_gemini_collision_has_no_cwd_fallback(self):
        from urllib.parse import urlencode
        codex_root=self.root/'codex-file';gemini_root=self.root/'gemini-file'
        codex_root.mkdir();gemini_root.mkdir()
        (codex_root/'notes.md').write_text('Codex local',encoding='utf-8');(gemini_root/'notes.md').write_text('Gemini local',encoding='utf-8')
        def get(provider,endpoint='file'):
            conn=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10);self.addCleanup(conn.close)
            conn.request('GET','/threads/'+CODEX+'/'+endpoint+'?'+urlencode({'path':'notes.md','provider':provider}),headers={'X-Voiceide-Bridge-Token':'test-token'})
            r=conn.getresponse();raw=r.read();return r.status,raw
        with patch.object(desktop,'visible_thread',return_value={'id':CODEX,'cwd':str(codex_root)}),patch.object(desktop,'project_roots',return_value=[{'id':'codex-p','root':str(codex_root)}]),patch.object(desktop.GEMINI,'has_thread',return_value=True),patch.object(desktop.GEMINI,'get_thread',return_value={'id':CODEX,'cwd':str(gemini_root)}):
            for provider,expected in [('codex','Codex local'),('gemini','Gemini local')]:
                code,raw=get(provider);self.assertEqual(code,200,raw);self.assertEqual(json.loads(raw)['text'],expected)
                code,raw=get(provider,'download');self.assertEqual(code,200,raw);self.assertEqual(raw,expected.encode())
        with patch.object(desktop.GEMINI,'has_thread',return_value=False):
            self.assertEqual(get('gemini')[0],404)

    def test_attachment_id_same_uuid_routes_original_store(self):
        self.claude.STATE['threads'][CODEX]={'id':CODEX,'provider':'claude','cwd':str(self.root)}
        rows=[]
        for provider,store in [('codex',desktop.asset_store()),('claude',self.claude.asset_store())]:
            raw=(provider+' original attachment').encode()
            bundle=store.prepare_tool_input('synthetic',files=[{'name':'notes.txt','type':'text/plain','data':'data:text/plain;base64,'+base64.b64encode(raw).decode()}])
            store.bind(bundle['attachments'],CODEX,provider+'-job','message',provider=provider)
            rows.append((provider,bundle['attachments'][0]['id'],raw))
        def get(provider,aid):
            conn=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10);self.addCleanup(conn.close)
            conn.request('GET','/threads/'+CODEX+'/attachments/'+aid+'?provider='+provider,headers={'X-Voiceide-Bridge-Token':'test-token'})
            r=conn.getresponse();return r.status,r.read()
        for provider,aid,raw in rows:
            code,actual=get(provider,aid);self.assertEqual(code,200,actual);self.assertEqual(actual,raw)
            self.assertEqual(get('claude' if provider=='codex' else 'codex',aid)[0],404)
        self.assertEqual(get('unknown',rows[0][1])[0],400)

    def test_same_store_attachment_requires_provider_proof(self):
        store=desktop.asset_store();assets=[]
        for provider in ['codex','gemini',None]:
            raw=(str(provider)+' synthetic bytes').encode();bundle=store.prepare_tool_input('synthetic',files=[{'name':'source.txt','data':'data:text/plain;base64,'+base64.b64encode(raw).decode()}])
            store.bind(bundle['attachments'],CODEX,str(provider)+'-job','message',provider=provider)
            assets.append((provider,bundle['attachments'][0]['id'],raw))
        def get(provider,aid):
            c=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10);self.addCleanup(c.close)
            c.request('GET','/threads/'+CODEX+'/attachments/'+aid+'?provider='+provider,headers={'X-Voiceide-Bridge-Token':'test-token'});r=c.getresponse();return r.status,r.read()
        with patch.object(desktop.GEMINI,'has_thread',return_value=True):
            for provider,aid,raw in assets[:2]:
                self.assertEqual(get(provider,aid),(200,raw));self.assertEqual(get('gemini' if provider=='codex' else 'codex',aid)[0],404)
            unknown=assets[2];self.assertEqual(get('codex',unknown[1])[0],409);self.assertEqual(get('gemini',unknown[1])[0],409)
            self.assertEqual(store.read(CODEX,unknown[1])[1],unknown[2],'Unknown legacy bytes stay intact')
            desktop.JOBS['None-job']={'thread_id':CODEX}
            self.assertEqual(get('codex',unknown[1]),(200,unknown[2]));self.assertEqual(get('gemini',unknown[1])[0],404)

    def setUp(self):
        self.fixture=test_claude_bridge.BridgeTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.root=Path(self.fixture.tmp.name);self.claude=self.fixture.bridge
        self.addCleanup(patch.stopall)
        patch.object(native_sessions,'CONFIGURED_PROJECT_ROOTS',list(native_sessions.CONFIGURED_PROJECT_ROOTS)).start()
        patch.object(desktop,'PORT',desktop.PORT).start()
        patch.object(desktop,'THREAD_METADATA_READER',desktop.THREAD_METADATA_READER).start()
        with patch.dict(os.environ,WORKANYWHERE_CONFIG=str(self.root/'config.json')),patch.dict(sys.modules,claude_bridge=self.claude):
            spec=importlib.util.spec_from_file_location('windows_adapter_test',ROOT/'services/bridge/windows_multi_bridge.py')
            self.adapter=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.adapter)
        for name,value in [('HOME',self.root),('TOKEN_FILE',self.root/'token'),('CHAT_ROOT',self.root/'quick'),('QUEUE_DIR',self.root/'pending'),('JOBS',{}),('QUEUE_WORKERS',set()),('THREAD_CACHE',{CODEX:{'id':CODEX,'cwd':str(self.root)}}),('THREAD_CACHE_AT',time.monotonic())]:
            patch.object(desktop,name,value).start()
        patch.object(desktop,'run_turn',lambda *args:None).start()
        patch.object(desktop,'queue_worker',lambda *args:None).start()
        self.server=ThreadingHTTPServer(('127.0.0.1',0),self.adapter.Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)

    def post(self,path,payload,token='test-token',length=None):
        conn=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=20)
        self.addCleanup(conn.close)
        body=json.dumps(payload,ensure_ascii=False).encode()
        headers={'Content-Type':'application/json','X-Voiceide-Bridge-Token':token}
        if length is not None:headers['Content-Length']=str(length)
        conn.request('POST',path,body=body,headers=headers);response=conn.getresponse()
        return response.status,json.loads(response.read())

    def test_original_downloads_route_to_codex_and_claude(self):
        from urllib.parse import urlencode
        other='22222222-2222-4222-8222-222222222222'
        self.claude.STATE['threads'][other]={'id':other,'provider':'claude','cwd':str(self.root)}
        target=self.root/'产物 original.docx';raw=bytes(range(256))*100;target.write_bytes(raw)
        with patch.object(desktop,'project_roots',return_value=[{'id':'p','root':str(self.root)}]):
            for tid in (CODEX,other):
                connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10);self.addCleanup(connection.close)
                connection.request('GET','/threads/'+tid+'/download?'+urlencode({'path':str(target)}),headers={'X-Voiceide-Bridge-Token':'test-token'})
                response=connection.getresponse();self.assertEqual(response.status,200);self.assertEqual(response.read(),raw)
                self.assertTrue(response.getheader('Content-Disposition').startswith('attachment; filename*='))

    def test_static_svg_routes_to_codex_and_claude_without_active_markup(self):
        from urllib.parse import urlencode
        other='22222222-2222-4222-8222-222222222222'
        self.claude.STATE['threads'][other]={'id':other,'provider':'claude','cwd':str(self.root)}
        target=self.root/'diagram.svg'
        target.write_text('<svg xmlns="http://www.w3.org/2000/svg"><text>adapter fixture</text><script>alert(1)</script></svg>')
        with patch.object(desktop,'project_roots',return_value=[{'id':'p','root':str(self.root)}]):
            for tid in (CODEX,other):
                connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10);self.addCleanup(connection.close)
                connection.request('GET','/threads/'+tid+'/vector?'+urlencode({'path':str(target)}),headers={'X-Voiceide-Bridge-Token':'test-token'})
                response=connection.getresponse();self.assertEqual(response.status,200)
                raw=response.read();self.assertIn(b'adapter fixture',raw);self.assertNotIn(b'<script',raw)
                self.assertEqual(response.getheader('Content-Type'),'image/svg+xml')
                self.assertIn('sandbox',response.getheader('Content-Security-Policy'))

    def test_recovery_inventory_and_same_id_provider_routing_are_explicit(self):
        import queue_recovery
        jid = 'd' * 32
        original = {'id': jid, 'thread_id': CODEX, 'status': 'recovery_pending',
                    'recovery_original_status': 'waiting', 'draft_text': 'retained body',
                    'input_text': 'private transport', 'attachments': []}
        desktop.JOBS[jid] = dict(original)
        desktop.QUEUE_DIR.mkdir(exist_ok=True)
        (desktop.QUEUE_DIR / (jid + '.json')).write_text(json.dumps(original))
        self.claude.STATE['threads'][CODEX] = {'id': CODEX, 'provider': 'claude', 'cwd': str(self.root)}
        self.claude.STATE['jobs'][jid] = dict(original)
        with self.claude.LOCK:
            self.claude.save({})
        def get(path, token='test-token'):
            conn=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
            self.addCleanup(conn.close)
            conn.request('GET',path,headers={'X-Voiceide-Bridge-Token':token})
            response=conn.getresponse()
            return response.status,json.loads(response.read())
        with patch.object(desktop, 'visible_thread', side_effect=lambda tid: {'id':tid,'provider':'codex','cwd':str(self.root)} if tid==CODEX else None):
            self.assertEqual(get('/recovery', token='wrong')[0],403)
            code,data=get('/recovery')
            self.assertEqual(code,200,data)
            rows={row['provider']:row for row in data['items'] if row['id']==jid}
            self.assertEqual(set(rows),{'codex','claude'})
            self.assertEqual(self.post('/threads/'+CODEX+'/recovery/'+jid,{'confirmed':True,'version':rows['codex']['version']})[0],400)
            for provider in ('codex','claude'):
                row=rows[provider]
                code,result=self.post('/threads/'+CODEX+'/recovery/'+jid+'?provider='+provider,{'confirmed':True,'version':row['version']})
                self.assertEqual(code,200,result)
                self.assertEqual(result['status'],'waiting')
            self.assertEqual(desktop.JOBS[jid]['status'],'waiting')
            self.assertEqual(self.claude.STATE['jobs'][jid]['status'],'waiting')
            self.assertEqual(get('/recovery')[1]['items'],[])

    def attachment(self,raw,name='文件 notes.bin'):
        return {'name':name,'type':'application/octet-stream','data':'data:application/octet-stream;base64,'+base64.b64encode(raw).decode()}

    def test_forward_export_routes_to_the_selected_provider_without_starting_turns(self):
        accepted = self.fixture.submit(text='Claude original')
        path = '/threads/' + accepted['thread_id'] + '/forward'
        code, packet = self.post(path, {'message_ids': ['local:' + accepted['job_id']]})
        self.assertEqual(code, 200, packet)
        self.assertEqual(packet['package']['messages'][0]['text'], 'Claude original')
        with patch.object(desktop, 'history', return_value={'messages': [
                {'id': 'native', 'role': 'assistant', 'text': 'Codex original'}]}), \
                patch.object(desktop.GEMINI, 'has_thread', return_value=False), \
                patch.object(desktop, 'project_roots', return_value=[{'root': str(self.root)}]):
            code, packet = self.post('/threads/' + CODEX + '/forward', {'message_ids': ['native']})
        self.assertEqual(code, 200, packet)
        self.assertEqual(packet['package']['messages'][0]['text'], 'Codex original')
        self.assertEqual(self.post(path, {'message_ids': ['local:' + accepted['job_id']]}, token='wrong')[0], 403)

    def test_delivery_journal_routes_claude_and_codex_and_rejects_changed_target(self):
        import uuid
        thread = self.fixture.submit()['thread_id']
        first, second = uuid.uuid4().hex, uuid.uuid4().hex
        file = {'id': 'c' * 32, **self.attachment(b'exact target bytes')}
        packet = {'version': 1, 'target': {'kind': 'thread', 'thread_id': thread},
                  'turn': {'text': 'forwarded body', 'files': [file]}}
        code, accepted = self.post('/forward-deliveries/' + first, packet)
        self.assertEqual(code, 202, accepted); self.assertIn(first, self.claude.STATE['jobs'])
        self.assertNotIn(first, desktop.JOBS)
        packet['target']['thread_id'] = CODEX
        with patch.object(desktop.GEMINI, 'has_thread', return_value=False):
            code, accepted = self.post('/forward-deliveries/' + second, packet)
            self.assertEqual(code, 202, accepted); self.assertIn(second, desktop.JOBS)
            self.assertEqual(self.post('/forward-deliveries/' + second, packet)[0], 202)
        self.assertEqual(desktop.asset_store().read(CODEX, 'c' * 32)[1], b'exact target bytes')
        self.assertEqual(self.claude.asset_store().read(thread, 'c' * 32)[1], b'exact target bytes')
        self.assertEqual(self.post('/forward-deliveries/' + first, packet)[0], 409)
        self.assertEqual(self.post('/forward-deliveries/' + second, packet, token='wrong')[0], 403)

    def test_quick_claude_twenty_mib_saved_without_model_or_old_proxy_limit(self):
        raw=bytes(range(256))*(20*1024*1024//256)
        from test_api_machines import MachineRoutingTests
        cloud=MachineRoutingTests();cloud.setUp();self.addCleanup(cloud.tearDown)
        cloud.use({'jontyhuang':{'machines':[{'id':'217','label':'Windows test','bridge_port':self.server.server_port,'bridge_token_file':str(self.root/'token')}]}})
        code,result=cloud.call_json('/api/codex/quick-chat?machine=217',{'provider':'claude','text':'','confirmed':True,'mode':'queue','files':[self.attachment(raw)]})
        self.assertEqual(code,202,result);self.assertEqual(result['status'],'waiting')
        job=self.claude.STATE['jobs'][result['job_id']]
        metadata=next(json.loads(line) for line in job['input_text'].splitlines() if line.startswith('{'))
        target=Path(metadata['path']);self.assertTrue(target.is_relative_to(self.root))
        self.assertEqual(hashlib.sha256(target.read_bytes()).digest(),hashlib.sha256(raw).digest())
        self.assertEqual(metadata['name'],'文件 notes.bin')

    def test_codex_quick_and_existing_queue_preserve_files(self):
        for path in ['/quick-chat','/threads/'+CODEX+'/turns']:
            raw=b'codex attachment '*4000
            code,result=self.post(path,{'provider':'codex','text':'inspect','confirmed':True,'mode':'queue','files':[self.attachment(raw)]})
            self.assertEqual(code,202,result)
            job=desktop.JOBS[result['job_id']]
            metadata=next(json.loads(line) for line in job['input_text'].splitlines() if line.startswith('{'))
            self.assertEqual(Path(metadata['path']).read_bytes(),raw)
            if path!='/quick-chat':
                record=json.loads((desktop.QUEUE_DIR/(result['job_id']+'.json')).read_text(encoding='utf-8'))
                self.assertEqual(record['thread_id'],CODEX)

    def test_provider_validation_authorization_and_wire_limit(self):
        for value in [[],{'provider':'unknown'}]:self.assertEqual(self.post('/quick-chat',value)[0],400)
        self.assertEqual(self.post('/quick-chat',{},token='wrong')[0],403)
        self.assertEqual(self.post('/quick-chat',{},length=MAX_REQUEST_BYTES+1)[0],413)
        self.assertFalse(self.claude.STATE['jobs']);self.assertFalse(desktop.JOBS)

    def test_project_merge_does_not_mutate_cache_or_relabel_gemini(self):
        cached={'projects':[{'id':'g','provider':'gemini','threads':[]}],'providers':[{'id':'codex','ready':True},{'id':'gemini','ready':True}], 'image_paste':True,'file_attachments':True}
        with patch.object(desktop,'get_projects_snapshot',return_value=cached):
            one=self.adapter.projects();two=self.adapter.projects()
        self.assertEqual(len(cached['projects']),1)
        self.assertEqual(one['projects'][0]['provider'],'gemini')
        self.assertEqual(len(one['projects']),len(two['projects']))
        self.assertTrue(one['image_paste']);self.assertTrue(one['file_attachments'])
        self.assertEqual(one.get('shared_project_exports'),1)
        self.assertEqual(one.get('message_image_exports'),1)
        self.assertEqual(desktop.PORT,19000)

    def test_explicit_external_project_grant_preserves_resolved_boundary(self):
        home=self.root/'home';extra=self.root/'extra';outside=self.root/'denied'
        for path in (home,extra,outside):path.mkdir()
        with patch.object(native_sessions,'HOME',home),patch.object(native_sessions,'CONFIGURED_PROJECT_ROOTS',[str(extra)]):
            self.assertEqual(native_sessions.allowed_root(str((extra/'child').resolve())),str((extra/'child').resolve()))
            self.assertEqual(native_sessions.allowed_root(str((home/'child').resolve())),str((home/'child').resolve()))
            self.assertIsNone(native_sessions.allowed_root(str(outside)))
            try:(extra/'escape').symlink_to(outside,target_is_directory=True)
            except OSError:pass
            else:self.assertIsNone(native_sessions.allowed_root(str(extra/'escape')))
        with patch.object(native_sessions,'HOME',home),patch.object(native_sessions,'CONFIGURED_PROJECT_ROOTS',['relative']):
            self.assertIsNone(native_sessions.allowed_root(str(extra)))

    def test_sqlite_account_filter_is_not_bypassed_by_supplemental_index(self):
        home=self.root/'codex-home# space';home.mkdir()
        (home/'auth.json').write_text(json.dumps({'tokens':{'account_id':'account-a'}}))
        with sqlite3.connect(home/'state_5.sqlite') as db:
            db.execute('CREATE TABLE threads(id,cwd,name,preview,title,updated_at,model,archived,creator_account_id,source)')
            db.executemany('INSERT INTO threads VALUES(?,?,?,?,?,?,?,?,?,?)',[
                ('mine',str(self.root),'Mine','','Old',100,'default',0,'account-a','cli'),
                ('other',str(self.root),'Other','','Other',100,'default',0,'account-b','cli'),
                ('legacy',str(self.root),'Legacy','','Legacy',100,'default',0,None,'cli'),
                ('archived',str(self.root),'Archived','','Archived',100,'default',1,'account-a','cli')])
            db.execute('ALTER TABLE threads ADD COLUMN originator')
            db.executemany('INSERT INTO threads VALUES(?,?,?,?,?,?,?,?,?,?,?)', [
                (name,str(self.root),name,'','',100,'default',0,'account-a','vscode',client)
                for name,client in [('extension','codex_vscode'),('unknown',None),('desktop','Codex Desktop')]])
        with patch.object(desktop,'CODEX_HOME',home),patch.object(desktop,'project_roots',return_value=[{'id':'p','name':'P','root':str(self.root)}]),patch.object(desktop,'gemini_ready',return_value=False),patch.object(desktop,'rpc',side_effect=AssertionError('metadata must not hydrate app-server')),patch.object(desktop.subprocess,'run',return_value=SimpleNamespace(stdout=b'{"threads":[]}')):
            result=desktop.threads_snapshot()
            self.assertEqual({t['id'] for p in result['projects'] for t in p['threads']},{'mine','legacy','extension','desktop','unknown'})
            self.assertNotIn('other', desktop.THREAD_CACHE, 'other-account rows remain excluded')
            with patch.object(desktop, 'THREAD_METADATA_READER', None), patch.object(desktop, 'rpc', return_value={
                    'data': [{'id': name, 'cwd': str(self.root), 'source': 'vscode'}
                             for name in ('extension', 'desktop', 'unknown')]}):
                listing = desktop.threads_snapshot()
                self.assertEqual({t['id'] for p in listing['projects'] for t in p['threads']},
                                 {'mine','other','legacy','extension','desktop','unknown'})
                self.assertIsNotNone(desktop.visible_thread('extension'))
            (home/'auth.json').write_text('{}')
            with self.assertRaises(RuntimeError):self.adapter.cached_account_threads()

    def test_registered_quick_chat_roots_keep_existing_project_identity(self):
        home=self.root/'profile';home.mkdir();index=home/'codex';index.mkdir()
        quick=self.root/'old quick chats';quick.mkdir();registry=home/'.config/voice-ide/quick-chat-roots.json';registry.parent.mkdir(parents=True)
        registry.write_text(json.dumps([str(quick),str(quick),'relative',str(self.root/'missing')]))
        with sqlite3.connect(index/'state_5.sqlite') as db:
            db.execute('CREATE TABLE projects(id,name,position)');db.execute('CREATE TABLE project_roots(project_id,path,position)')
        with patch.object(desktop,'HOME',home),patch.object(desktop,'CODEX_HOME',index),patch.object(desktop,'CHAT_ROOT',home/'default-chat'),patch.object(desktop,'CUSTOM_PROJECTS_FILE',home/'none.json'):
            roots=desktop.project_roots()
            self.assertEqual(len(roots),1);self.assertEqual(Path(roots[0]['root']),quick.resolve())
            self.assertTrue(roots[0]['plain_chat'])
            self.assertEqual(roots[0]['id'],str(desktop.uuid.uuid5(desktop.uuid.NAMESPACE_URL,'workanywhere-chat:'+str(home/'default-chat').lower())))

if __name__=='__main__':unittest.main()
