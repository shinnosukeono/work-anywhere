"""Bridge-owned ordered generations; no clocks or inferred text identity."""
from pathlib import Path
import sys
import unittest
import tracemalloc
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'services/bridge'))
from read_watermarks import ordered_snapshot,verify,WatermarkUnavailable


class OrderedReadingTests(unittest.TestCase):
    def setUp(self):
        self.rows=[{'id':'native:step:1','role':'user','text':'same'},
                   {'id':'job:final','role':'assistant','text':'answer','attachments':[{'id':'asset-1','sha256':'a'*64}]}]

    def test_order_and_generation_ignore_client_clock_for_order(self):
        self.rows[0]['timestamp']=99999999;self.rows[1]['timestamp']=1
        snap=ordered_snapshot('gemini:machine:thread',self.rows)
        self.assertEqual(snap['head']['id'],'job:final');self.assertEqual(snap['head']['seq'],1)
        self.assertNotIn('answer',str(snap));self.assertEqual(verify(snap,snap['head']),snap['head'])

    def test_append_edit_reorder_and_image_change_invalidate_old_generation(self):
        old=ordered_snapshot('source',self.rows)['head']
        variants=[self.rows+[{'id':'later','role':'assistant','text':'new'}],list(reversed(self.rows)),
                  [self.rows[0],{**self.rows[1],'text':'edited'}],
                  [self.rows[0],{**self.rows[1],'attachments':[{'id':'asset-2','sha256':'b'*64}]}]]
        for rows in variants:
            with self.subTest(rows=rows):self.assertIsNone(verify(ordered_snapshot('source',rows),old))

    def test_equal_text_different_ids_are_kept_and_sources_isolated(self):
        rows=[{'id':'one','role':'user','text':'same'},{'id':'two','role':'user','text':'same'}]
        snap=ordered_snapshot('alpha:gemini:thread',rows)
        self.assertEqual(set(snap['messages']),{'one','two'})
        self.assertNotEqual(snap['head']['stream'],ordered_snapshot('beta:gemini:thread',rows)['head']['stream'])

    def test_metadata_selection_is_bounded_without_losing_current_head(self):
        rows=[{'id':str(i),'role':'assistant','text':'text'} for i in range(1000)]
        snap=ordered_snapshot('source',rows,wanted={'1','999'})
        self.assertEqual(set(snap['messages']),{'1','999'});self.assertEqual(snap['head']['seq'],999)
        with self.assertRaises(WatermarkUnavailable):ordered_snapshot('source',rows)

    def test_duplicate_identity_and_malformed_source_fail_closed(self):
        with self.assertRaises(WatermarkUnavailable):ordered_snapshot('source',self.rows+[self.rows[0]])
        with self.assertRaises(WatermarkUnavailable):ordered_snapshot('source',[{'id':'bad\nidentity','role':'assistant','text':'x'}])
        with self.assertRaises(WatermarkUnavailable):ordered_snapshot('source',[{'role':'assistant','text':'missing ID'}])
        self.assertIsNone(ordered_snapshot('source',[],wanted=set())['head'])

    def test_long_existing_history_metadata_does_not_copy_whole_content(self):
        rows=[{'id':str(i),'role':'assistant','text':'x'*2048} for i in range(5000)]
        tracemalloc.start()
        try:
            snap=ordered_snapshot('source',rows,wanted={'4999'})
            peak=tracemalloc.get_traced_memory()[1]
        finally:tracemalloc.stop()
        self.assertEqual(snap['head']['seq'],4999)
        self.assertLess(peak,2*1024*1024,'Metadata hashing must not duplicate the 10 MiB existing text history')


if __name__=='__main__':unittest.main()
