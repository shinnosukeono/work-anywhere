"""Structured assets: persistent identity, exact bytes and authorized bindings; no models."""
import base64
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'services/bridge'))
from attachment_store import AttachmentStore,AttachmentError
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l9sAAAAASUVORK5CYII=')
AID='a'*32

def image(raw=PNG,aid=AID):return {'id':aid,'name':'截图.png','data':'data:image/png;base64,'+base64.b64encode(raw).decode()}

class AttachmentStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'assets # 中文';self.store=AttachmentStore(self.root)

    def test_provider_binding_survives_actual_thread_and_cannot_be_overridden(self):
        bundle=self.store.prepare('synthetic',[image()]);self.store.bind(bundle['attachments'],'thread-a','job-a','native-a',provider='codex')
        self.assertEqual(self.store.read('thread-a',AID,provider='codex')[1],PNG)
        with self.assertRaises(AttachmentError) as caught:self.store.read('thread-a',AID,provider='gemini',resolve_job=lambda *args:'gemini')
        self.assertEqual(caught.exception.status,404,'Later job metadata cannot override explicit native binding proof')
        self.store.bind_message('job-a','actual-thread','actual-message')
        self.assertEqual(self.store.read('actual-thread',AID,provider='codex')[1],PNG)
        self.assertEqual(self.store.read('thread-a',AID)[1],PNG,'Original binding and bytes stay intact')

    def test_old_registry_source_read_is_readonly_and_never_guesses(self):
        bundle=self.store.prepare('synthetic',[image()]);self.store.bind(bundle['attachments'],'thread-a','old-job','native-a')
        with sqlite3.connect(self.store.database) as db:db.execute('DROP TABLE binding_sources')
        with self.assertRaises(AttachmentError) as caught:self.store.read('thread-a',AID,provider='gemini')
        self.assertEqual(caught.exception.status,409)
        self.assertEqual(self.store.read('thread-a',AID,provider='codex',resolve_job=lambda tid,jid:'codex' if (tid,jid)==('thread-a','old-job') else None)[1],PNG)
        self.assertEqual(self.store.read('thread-a',AID)[1],PNG)
        with sqlite3.connect(self.store.database) as db:self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='binding_sources'").fetchone(),'Read must not migrate or rewrite old registry')

    def test_history_metadata_and_text_are_scoped_even_when_ids_collide(self):
        for provider, aid, text in [('codex', 'b'*32, 'Codex original'), ('gemini', 'c'*32, 'Gemini original')]:
            bundle=self.store.prepare(text,[image(aid=aid)])
            self.store.bind(bundle['attachments'],'same-thread',provider+'-job','same-message',text=text,provider=provider)
        for provider, aid, text in [('codex', 'b'*32, 'Codex original'), ('gemini', 'c'*32, 'Gemini original')]:
            rows=self.store.enrich('same-thread',[{'id':'same-message','text':'native body'}],provider=provider)
            self.assertEqual([a['id'] for a in rows[0]['attachments']],[aid])
            self.assertEqual(rows[0]['text'],text)
            self.assertEqual([a['id'] for a in self.store.for_message('same-thread','same-message',provider=provider)],[aid])
        self.assertEqual(len(self.store.for_message('same-thread','same-message')),2,'Legacy records remain intact')

    def test_delivery_match_requires_one_job_of_the_requested_source(self):
        for provider, aid in [('codex','f'*32),('gemini','1'*32)]:
            bundle=self.store.prepare(provider+' public',[image(aid=aid)])
            self.store.bind(bundle['attachments'],'same-thread',provider+'-job',provider+'-message',text=provider+' public',provider=provider)
            self.store.register_delivery('same-thread',provider+'-job','same wire prompt')
        for provider, aid in [('codex','f'*32),('gemini','1'*32)]:
            native={'id':provider+'-native','text':'same wire prompt','_bridge_delivery':True}
            row=self.store.enrich_delivery('same-thread',[native],provider=provider)[0]
            self.assertEqual(row['text'],provider+' public')
            self.assertEqual([a['id'] for a in row['attachments']],[aid])
        with self.assertRaises(AttachmentError) as caught:
            self.store.enrich_delivery('same-thread',[{'id':'unknown','text':'same wire prompt','_bridge_delivery':True}],provider='claude')
        self.assertEqual(caught.exception.status,409)
        self.assertEqual(self.store.for_message('same-thread','unknown'),[],'Rejected receipt must not create a binding')

    def test_actual_message_rebind_keeps_each_source_body(self):
        for provider, aid in [('codex','d'*32),('gemini','e'*32)]:
            bundle=self.store.prepare(provider+' body',[image(aid=aid)])
            self.store.bind(bundle['attachments'],'original',provider+'-job','same-message',text=provider+' body',provider=provider)
            self.store.bind_message(provider+'-job','actual','actual-message')
        for provider, aid in [('codex','d'*32),('gemini','e'*32)]:
            row=self.store.enrich('actual',[{'id':'actual-message','text':'native'}],provider=provider)[0]
            self.assertEqual(row['text'],provider+' body')
            self.assertEqual([asset['id'] for asset in row['attachments']],[aid])
        # An asset shared by two messages does not confer the other message's provenance.
        same=self.store.for_message('actual','actual-message',provider='codex')
        self.store.bind(same,'actual','other-job','foreign-message',provider='gemini')
        self.assertEqual(self.store.for_message('actual','foreign-message',provider='codex'),[])
        self.assertEqual(len(self.store.for_message('actual','foreign-message',provider='gemini')),1)

    def test_scoped_history_unknown_source_keeps_native_body_and_hides_metadata(self):
        bundle=self.store.prepare('legacy secret',[image()])
        self.store.bind(bundle['attachments'],'thread-a','unknown-job','native-a',text='legacy secret')
        original={'id':'native-a','text':'authoritative native body'}
        self.assertEqual(self.store.enrich('thread-a',[original],provider='codex'),[original])
        self.assertEqual(self.store.for_message('thread-a','native-a',provider='codex'),[])
        self.assertEqual(self.store.enrich('thread-a',[original])[0]['text'],'legacy secret')

    def test_duplicate_identity_in_one_message_is_rejected(self):
        with self.assertRaises(AttachmentError) as error:
            self.store.prepare('',[image(),image()])
        self.assertEqual(error.exception.status,400)
        self.assertEqual(self.store.for_message('thread-a','native-a'),[])
        self.assertFalse(self.root.exists(), 'invalid identities must be rejected before creating files')

    def test_user_text_separate_from_persistent_image_identity(self):
        text='  看图\n原话  '
        bundle=self.store.prepare(text,[image()])
        self.assertEqual(bundle['text'],text);self.assertEqual(bundle['input_text'],text)
        self.assertEqual(bundle['attachments'][0]['id'],AID);self.assertNotIn('path',bundle['attachments'][0])
        self.assertEqual(Path(bundle['image_paths'][0]).read_bytes(),PNG)
        self.store.bind(bundle['attachments'],'thread-a','job-a','native-a')
        reopened=AttachmentStore(self.root)
        self.assertEqual(reopened.for_message('thread-a','native-a'),bundle['attachments'])
        metadata,raw=reopened.read('thread-a',AID);self.assertEqual(raw,PNG)
        self.assertEqual(metadata['name'],'截图.png');self.assertEqual(metadata['mime_type'],'image/png')

    def test_attachments_have_no_read_access_until_bound_to_target(self):
        bundle=self.store.prepare('',[image()])
        for thread in ['thread-a','thread-b']:
            with self.assertRaises(AttachmentError) as error:self.store.read(thread,AID)
            self.assertEqual(error.exception.status,404)
        self.store.bind(bundle['attachments'],'thread-a','job-a')
        self.assertEqual(self.store.read('thread-a',AID)[1],PNG)
        with self.assertRaises(AttachmentError) as error:self.store.read('thread-b',AID)
        self.assertEqual(error.exception.status,404)
        self.store.bind_message('job-a','thread-a','native-a')
        self.assertEqual(self.store.for_message('thread-a','native-a')[0]['id'],AID)

    def test_same_id_retry_is_stable_but_changed_bytes_cannot_overwrite(self):
        first=self.store.prepare('first',[image()]);second=self.store.prepare('retry',[image()])
        self.assertEqual(first['attachments'],second['attachments']);self.assertEqual(first['image_paths'],second['image_paths'])
        with self.assertRaises(AttachmentError) as error:self.store.prepare('changed',[image(PNG+b'x')])
        self.assertEqual(error.exception.status,409)
        self.assertEqual(Path(first['image_paths'][0]).read_bytes(),PNG)

    def test_retry_rejects_corrupted_original_without_overwriting_it(self):
        bundle=self.store.prepare('',[image()])
        self.store.bind(bundle['attachments'],'thread-a','job-a','native-a')
        path=Path(bundle['image_paths'][0])
        damaged=bytes([PNG[0]^1])+PNG[1:]
        path.write_bytes(damaged)
        with self.assertRaises(AttachmentError) as error:
            AttachmentStore(self.root).prepare('retry',[image()])
        self.assertEqual(error.exception.status,409)
        self.assertEqual(path.read_bytes(),damaged,'retry must not silently replace an existing original')
        self.assertEqual(self.store.for_message('thread-a','native-a'),bundle['attachments'])
        path.write_bytes(PNG)
        recovered=AttachmentStore(self.root).prepare('retry',[image()])
        self.assertEqual(recovered['attachments'],bundle['attachments'])
        self.assertEqual(self.store.read('thread-a',AID)[1],PNG)

    def test_ordinary_files_are_metadata_not_message_body(self):
        raw=b'\x00binary'
        bundle=self.store.prepare('user words',files=[{'id':'b'*32,'name':'普通 文档.bin','type':'application/octet-stream','data':'data:application/octet-stream;base64,'+base64.b64encode(raw).decode()}])
        self.assertEqual(bundle['text'],'user words');self.assertIn('普通 文档.bin',bundle['input_text']);self.assertEqual(bundle['image_paths'],[])
        self.store.bind(bundle['attachments'],'thread-a','job-a')
        self.assertEqual(self.store.read('thread-a','b'*32)[1],raw)

    def test_native_claude_input_carries_image_bytes_in_an_image_block(self):
        bundle=self.store.prepare('look',[image()]);self.store.bind(bundle['attachments'],'thread-a','job-a')
        content=self.store.claude_content('look','thread-a',bundle['attachments'])
        self.assertEqual(content[0],{'type':'text','text':'look'});self.assertEqual(content[1]['type'],'image')
        self.assertEqual(content[1]['source']['media_type'],'image/png');self.assertEqual(base64.b64decode(content[1]['source']['data']),PNG)
        self.assertNotIn('path',json.dumps(content))

    def test_unknown_traversal_and_modified_assets_rejected(self):
        bundle=self.store.prepare('',[image()]);self.store.bind(bundle['attachments'],'thread-a','job-a')
        for invalid in ['../secret','a'*31,'','file:///private']:
            with self.assertRaises(AttachmentError):self.store.read('thread-a',invalid)
        Path(bundle['image_paths'][0]).write_bytes(PNG+b'changed')
        with self.assertRaises(AttachmentError) as error:self.store.read('thread-a',AID)
        self.assertEqual(error.exception.status,409)

    def test_asset_symlink_cannot_escape_store_even_with_identical_bytes(self):
        bundle=self.store.prepare('',[image()]);self.store.bind(bundle['attachments'],'thread-a','job-a')
        path=Path(bundle['image_paths'][0]);outside=self.root.parent/'outside.png';outside.write_bytes(PNG)
        path.unlink()
        try:path.symlink_to(outside)
        except OSError as error:self.skipTest('This host cannot create test symlinks: '+str(error))
        with self.assertRaises(AttachmentError) as error:self.store.read('thread-a',AID)
        self.assertEqual(error.exception.status,403)

    def test_bindings_keep_order_and_repeated_bind_is_idempotent(self):
        bundle=self.store.prepare('look',[image(aid='c'*32),image(aid=AID)])
        for _ in range(2):self.store.bind(bundle['attachments'],'thread-a','job-a','native-a')
        self.assertEqual([a['id'] for a in self.store.for_message('thread-a','native-a')],['c'*32,AID])

if __name__=='__main__':unittest.main()
