"""Read-only native Gemini discovery/history on independent synthetic SQLite stores."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'services/bridge'))
import native_sessions as native
import session_policy

class GeminiStoreIdentityTests(unittest.TestCase):
 def check_stores(self,collision=False):
  with tempfile.TemporaryDirectory() as directory:
   home=Path(directory);project=home/'project';project.mkdir()
   desktop_id='11111111-1111-4111-8111-111111111111'
   cli_id=str(uuid.uuid5(uuid.NAMESPACE_URL,'gemini-desktop:'+desktop_id)) if collision else desktop_id
   originals={}
   for store,ident in [('antigravity',desktop_id),('antigravity-cli',cli_id)]:
    base=home/'.gemini'/store;(base/'conversations').mkdir(parents=True)
    (base/'conversations'/(ident+'.db')).write_bytes(b'')
    with closing(sqlite3.connect(base/'conversation_summaries.db')) as db,db:
     db.execute('CREATE TABLE conversation_summaries(conversation_id,title,workspace_uris,status,last_modified_time,parent_conversation_id,nesting_depth)')
     db.execute('INSERT INTO conversation_summaries VALUES(?,?,?,?,?,?,?)',(ident,'Same title',json.dumps([project.as_uri()]),'CASCADE_RUN_STATUS_IDLE','2026-12-16T01:00:00Z','',0))
     db.execute('CREATE TABLE conversations_fts(conversation_id,chunk_index,user_body,agent_body,user_step_byte_offsets,agent_step_byte_offsets)')
     db.execute('INSERT INTO conversations_fts VALUES(?,?,?,?,?,?)',(ident,0,store+' original question',store+' original answer','[[0,0]]','[[1,0]]'))
    originals[store]=(base/'conversation_summaries.db').read_bytes()
   with patch.object(native,'HOME',home),patch.object(native,'project_root',return_value=str(project)):
    found=native.gemini_discover()
    self.assertEqual(len(found),2,'Independent stores must survive even when display IDs collide')
    by_store={row['native_store']:row for row in found};self.assertEqual(set(by_store),{'desktop','cli'})
    self.assertTrue(by_store['desktop']['desktop_only']);self.assertFalse(by_store['desktop']['resumable']);self.assertTrue(by_store['cli']['resumable'])
    catalog={}
    for row in found:
     ident=session_policy.catalog_id(catalog,row);catalog[ident]=dict(row,id=ident,messages=[])
    self.assertEqual(len(catalog),2);self.assertEqual(len({session_policy.identity_key(row) for row in catalog.values()}),2)
    for row in catalog.values():
     store='antigravity' if row['native_store']=='desktop' else 'antigravity-cli'
     self.assertEqual([m['text'] for m in native.gemini_history(row)],[store+' original question',store+' original answer'])
     self.assertEqual((home/'.gemini'/store/'conversation_summaries.db').read_bytes(),originals[store],'Discovery/history must not mutate native DB')
 def test_same_native_id_in_distinct_stores_remains_independent(self):self.check_stores()
 def test_generated_desktop_id_cannot_hide_independent_cli_id(self):self.check_stores(collision=True)

if __name__=='__main__':unittest.main()
