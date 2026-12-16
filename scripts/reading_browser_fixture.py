"""Isolated browser/API/token bridge/native-shaped SQLite/read-store fixture."""
import os,tempfile,json,sys,sqlite3
from pathlib import Path
from urllib.parse import urlsplit
with tempfile.TemporaryDirectory() as directory:
 root=Path(directory)
 os.environ['VOICEIDE_PREFERENCES']=str(root/'preferences')
 for env,name in [('VOICEIDE_SESSIONS','sessions'),('VOICEIDE_SUPER_AGENT','agent'),('VOICEIDE_PLANS','plans')]:os.environ[env]=str(root/(name+'.sqlite3'))
 sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'services/api'))
 import test_read_progress_http as lab
 from sidebar_sections import SectionStore
 from thread_pins import PinStore
 from user_preferences import PreferenceStore
 cls=lab.ReadingHTTPTests;cls.setUpClass();case=cls();case.setUp();f=lab.fixture
 previous=f.FakeBridge.do_GET;previous_post=f.FakeBridge.do_POST
 second='22222222-2222-4222-8222-222222222222'
 with sqlite3.connect(cls.dbpath) as db:db.execute('INSERT INTO thread_items VALUES(?,?,?,?,?,?,?)',(second,'turn','x',1,1,json.dumps({'id':'x','type':'agentMessage','text':'Synthetic x'}),'agentMessage'))
 db.close()
 def send(h,data,status=200):
  raw=json.dumps(data).encode();h.send_response(status);h.send_header('Content-Type','application/json');h.send_header('Content-Length',str(len(raw)));h.end_headers();h.wfile.write(raw)
 reading_fault={'offline':False}
 def get(h):
  path=urlsplit(h.path).path
  if reading_fault['offline'] and '/read-progress' in path:return send(h,{'error':'Synthetic reading unavailable'},503)
  if path=='/projects':
   proof=lab.read_watermarks.codex_snapshot(cls.root,lab.THREAD)
   threads=[]
   for tid,title in [(lab.THREAD,'Synthetic reading'),(second,'Second reading')]:
    current=lab.read_watermarks.codex_snapshot(cls.root,tid)
    threads.append({'id':tid,'provider':'codex','title':title,'updated_at':len(current['messages']),'status':{'type':'idle'},'desktop_unread':True,'read_sync_available':True,'read_head':current['head']})
   return send(h,{'provider':'multi','desktop_ui':True,'providers':[{'id':'codex','ready':True}],'projects':[{'id':'reading','name':'Reading','provider':'codex','root':'synthetic','threads':threads}]})
  if path=='/threads/'+second+'/read-progress':
   h.send_json=lambda status,data:send(h,data,status)
   return lab.read_watermarks.handle(h,path,lambda tid,provider,wanted:lab.read_watermarks.codex_snapshot(cls.root,tid,wanted=wanted))
  if path in ['/threads/'+lab.THREAD,'/threads/'+second]:
   proof=lab.read_watermarks.codex_snapshot(cls.root,path.split('/')[2])
   messages=[{'id':m['id'],'role':'assistant','text':'Synthetic '+m['id'].split(':')[-1],'read_marker':m} for m in proof['messages'].values()]
   return send(h,{'messages':messages,'next_cursor':None,'read_sync_available':True,'read_head':proof['head']})
  if path=='/models':return send(h,{'models':[{'id':'default','name':'Default','provider':'codex'}]})
  return previous(h)
 def post(h):
  if reading_fault['offline'] and '/read-progress' in h.path:return send(h,{'error':'Synthetic reading unavailable'},503)
  if urlsplit(h.path).path=='/threads/'+second+'/read-progress':
   h.send_json=lambda status,data:send(h,data,status)
   return lab.read_watermarks.handle(h,urlsplit(h.path).path,lambda tid,provider,wanted:lab.read_watermarks.codex_snapshot(cls.root,tid,wanted=wanted),post=True)
  return previous_post(h)
 f.FakeBridge.do_GET=get;f.FakeBridge.do_POST=post
 try:
  handler=f.app.Handler;handler.preference_store=PreferenceStore(root/'settings');handler.section_store=SectionStore(root/'sections');handler.project_pin_store=PinStore(root/'pins',field='pinned_projects',newest_first=True)
  registry=json.loads(f.app.WORKSPACES.read_text());entry={'machines':[{'id':'alpha','label':'Alpha','bridge_port':f.ApiTests.bridge.server_port,'bridge_token_file':registry['alice']['bridge_token_file']}]};registry['alice']=entry;registry['bob']=entry;f.app.WORKSPACES.write_text(json.dumps(registry))
  origin='http://127.0.0.1:'+str(f.ApiTests.server.server_port);f.app.ALLOWED_ORIGIN=origin;handler.allowed_origin=origin;handler.allowed_sidebar_origin=origin
  print(json.dumps({'origin':origin,'thread':lab.THREAD,'second':second}),flush=True)
  for line in sys.stdin:
   command=json.loads(line);op=command['op']
   if op=='stop':break
   if op=='add':case.add(command['id'],command['seq'])
   if op=='reading_offline':reading_fault['offline']=True
   if op=='reading_online':reading_fault['offline']=False
   with handler.read_progress_store.lock:
    marks=handler.read_progress_store.get('alice')
   print(json.dumps({'marks':marks,'requests':cls.requests}),flush=True)
 finally:cls.tearDownClass()
