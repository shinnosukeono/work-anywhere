"""Source scans retain catalog and jobs; all fixtures are in-memory synthetic data."""
import copy
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'services/bridge'))
import session_policy

class RetentionTests(unittest.TestCase):
    def test_scan_keeps_every_origin_and_active_job_state(self):
        for origin in ('cli', 'desktop', 'plugin', 'jetbrains', None):
            with self.subTest(origin=origin):
                item = {'id': 't', 'native_id': 'n', 'provider': 'claude', 'imported': True, 'session_origin': origin}
                jobs = {status: {'id': status, 'thread_id': 't', 'status': status, 'input_text': 'original', 'attachments': [{'id': 'asset'}]}
                        for status in ('waiting', 'running', 'completed', 'failed')}
                state = {'threads': {'t': item}, 'jobs': jobs}
                before = copy.deepcopy(state)
                accepted, _ = session_policy.select_native(state, [dict(item)])
                self.assertEqual(state, before)
                self.assertEqual(accepted, [item])

    def test_matching_authorized_scan_restores_catalog_but_never_replays_held_jobs(self):
        item = {'id': 'alias', 'native_id': 'native', 'provider': 'codex', 'imported': True, 'session_origin': 'desktop'}
        held = {status: {'id': status, 'thread_id': 'alias', 'status': status, 'input_text': 'keep', 'attachments': [{'id': 'asset'}]}
                for status in ('waiting', 'running', 'completed', 'failed')}
        state = {'threads': {}, 'jobs': {}, 'excluded_threads': {'alias': item}, 'excluded_jobs': held}
        before = copy.deepcopy(held)
        source = dict(item, id='native')
        accepted, changed = session_policy.select_native(state, [source])
        self.assertIn('alias', state['threads'])
        self.assertIn('alias', changed)
        self.assertEqual(state['jobs'], {})
        self.assertEqual(state['excluded_jobs'], before)
        self.assertEqual(accepted, [source])
        again = copy.deepcopy(state)
        session_policy.select_native(state, [source])
        self.assertEqual(state, again)

    def test_unknown_or_conflicting_mapping_stays_retained(self):
        hidden = {'id': 'same', 'native_id': 'old', 'provider': 'claude'}
        active = dict(hidden, native_id='new')
        state = {'threads': {'same': active}, 'jobs': {}, 'excluded_threads': {'same': hidden},
                 'excluded_jobs': {'j': {'id': 'j', 'thread_id': 'same', 'status': 'waiting'}}}
        before = copy.deepcopy(state)
        session_policy.select_native(state, [hidden])
        self.assertEqual(state, before)

    def test_deleted_web_id_stays_reserved_without_hiding_other_sources(self):
        item = {'id': 'old', 'native_id': 'n', 'provider': 'gemini', 'account_id': 'a',
                'machine_id': 'm', 'native_store': 'cli'}
        for field, value in (('account_id', 'b'), ('machine_id', 'other'), ('provider', 'claude'),
                             ('native_store', 'desktop')):
            with self.subTest(field=field):
                other = dict(item, **{field: value})
                state = {'threads': {'old': item}, 'jobs': {}, 'excluded_threads': {'old': other}}
                session_policy.delete_session(state, 'old', persist=lambda data: None)
                found, changed = session_policy.select_native(state, [dict(item, id='n'), other])
                self.assertEqual(found, [other])
                self.assertEqual(changed, set())
                self.assertEqual(state['threads'], {})
                self.assertEqual(state['excluded_threads'], {'old': other})
                new_id = session_policy.catalog_id({}, other, reserved=state['deleted_sessions'])
                self.assertNotEqual(new_id, 'old')

    def test_source_identity_never_matches_other_account_machine_or_provider(self):
        base = {'id': 'alias', 'native_id': 'n', 'provider': 'codex', 'account_id': 'a', 'machine_id': 'm'}
        for field, value in (('account_id', 'b'), ('machine_id', 'other'), ('provider', 'claude')):
            state = {'threads': {}, 'jobs': {}, 'excluded_threads': {'alias': dict(base)}}
            session_policy.select_native(state, [dict(base, id='n', **{field: value})])
            self.assertEqual(state['threads'], {})
            self.assertIn('alias', state['excluded_threads'])

    def test_catalog_restore_holds_old_waiting_but_preserves_running_and_rollback(self):
        item={'id':'t','native_id':'n','provider':'codex','session_origin':'desktop'}
        state={'threads':{},'jobs':{status:{'id':status,'thread_id':'t','status':status,'draft_text':'keep'}
                                    for status in ('waiting','running','completed','failed')},
               'excluded_threads':{'t':item}}
        before=copy.deepcopy(state)
        def fail(value):raise OSError('disk failed')
        with self.assertRaises(OSError):session_policy.select_native(state,[item],persist=fail)
        self.assertEqual(state,before)
        writes=[];session_policy.select_native(state,[item],persist=lambda value:writes.append(copy.deepcopy(value)))
        self.assertEqual(state['jobs']['waiting']['status'],'recovery_pending')
        for status in ('running','completed','failed'):self.assertEqual(state['jobs'][status],before['jobs'][status])
        self.assertEqual(writes[0]['jobs'],state['jobs'])
        self.assertEqual(len(state['recovery_migrations']),1)
        session_policy.select_native(state,[item],persist=lambda value:writes.append(value))
        self.assertEqual(len(writes),1)

    def test_collision_assigns_stable_distinct_catalog_identity(self):
        row={'id':'same','native_id':'native','provider':'codex','account_id':'a','machine_id':'m'}
        other=dict(row,account_id='b')
        threads={'same':row}
        alias=session_policy.catalog_id(threads,other)
        self.assertNotEqual(alias,'same')
        self.assertEqual(alias,session_policy.catalog_id(threads,other))
        self.assertEqual(session_policy.catalog_id(threads,row),'same')

    def test_first_load_holds_old_unsupported_pending_once_and_never_changes_running(self):
        item={'id':'t','native_id':'n','provider':'gemini','imported':True,'gemini_origin':'plugin'}
        state={'threads':{'t':item},'jobs':{status:{'id':status,'thread_id':'t','status':status,'draft_text':'safe'}
                                         for status in ('waiting','running','completed','failed')}}
        before=copy.deepcopy(state);writes=[]
        session_policy.select_native(state,persist=lambda value:writes.append(copy.deepcopy(value)))
        self.assertEqual(state['jobs']['waiting']['status'],'recovery_pending')
        for status in ('running','completed','failed'):self.assertEqual(state['jobs'][status],before['jobs'][status])
        self.assertEqual(writes[0]['jobs'],state['jobs'])
        state['jobs']['waiting']['status']='waiting' # explicit later user recovery
        session_policy.select_native(state)
        self.assertEqual(state['jobs']['waiting']['status'],'waiting')

if __name__ == '__main__':
    unittest.main()
