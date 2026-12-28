"""Actual generated local Git transport: export/restore after native manual cutover.

No real account, network, provider push, or duplicate running state.
"""
from copy import deepcopy
import hashlib,json,os,subprocess,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import alfa_runtime as runtime
import alfa_clean_profile as clean
import alfa_evaluation_epoch as epoch
import mexc_profit_v168 as p
import test_alfa_runtime as stock
from mexc_dashboard_events_v1717 import event_index
from ops import alfa_state_branch as transport,alfa_ledger_guard as ledger,alfa_clean_cutover_guard as guard
from ops import alfa_capital500_guard as owner

class CleanTransport(unittest.TestCase):
    def git_commit(self,tr):
        subprocess.run(['git','-C',str(tr),'add','.'],check=True)
        tree=subprocess.check_output(['git','-C',str(tr),'write-tree'],text=True).strip()
        transport.verify_tree(tr,tree)
        subprocess.run(['git','-C',str(tr),'-c','user.name=Generated Fixture','-c','user.email=fixture@example.invalid','commit','-qm','generated fixture only'],check=True)
        return subprocess.check_output(['git','-C',str(tr),'rev-parse','HEAD'],text=True).strip()
    def seed(self,root):
        """Old close and two exact native OPEN identities, generated only."""
        root.parent.mkdir(parents=True)
        prior=stock.LedgerRecoveryRegressionTests().seed(root)
        state=json.loads((prior/runtime.STATE).read_text())
        memory=json.loads((prior/runtime.MEMORY).read_text())
        book=memory['parallel_v164']['books'][p.PROFILE]
        fx=stock.TwoRiskSlotsTests(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        when=state['updated_ts'];positions=[]
        for sym,side in (('LINK_USDT',1),('APT_USDT',-1)):
            c=fx.candidate(sym,side)
            a=fx.put(c,'OPEN')
            a.update(opened_ts=when-60000,placed_ts=when-60000,processed_until_ts=when,
                     stop_effective_ts=when-60000,pnl_usd=0.)
            k=p.slot(sym)
            if k not in book['_v167_slots']:book['_v167_slots'].append(k)
            book[k+'_active']=a
            positions.append(deepcopy(a))
        state['cm_slot']['active_positions']=positions
        for s in (state['main_summary'],book['last_summary']):
            s.update(open_count=2,free_slots=0)
        from atlas_roster import NAMES
        state['universe']={'active_symbols':[*stock.SYMBOLS[1:],*NAMES]}
        for name,x in ((runtime.STATE,state),(runtime.MEMORY,memory),(runtime.EVENTS,event_index(state))):
            (prior/name).write_text(json.dumps(x))
        ledger.validate_pair(state,memory)
        return state,memory,positions
    def env(self,top,parent,positions):
        ids=[dict(symbol=a['symbol'],opened_ts=a['opened_ts'],trade_id=a.get('trade_id') or a.get('signal_id')) for a in positions]
        raw=json.dumps(dict(prior_runtime_sha=parent,positions=ids))
        event=top/'event.json';event.write_text(json.dumps(dict(repository=dict(id=owner.REPO_ID,full_name=owner.REPO,private=False),
            sender=dict(id=owner.OWNER_ID,login=owner.OWNER),ref='main',inputs=dict(persist='true',bootstrap='false',clean_profile_cutover=raw))))
        return dict(GITHUB_ACTIONS='true',GITHUB_REPOSITORY=owner.REPO,GITHUB_REPOSITORY_ID=str(owner.REPO_ID),
            GITHUB_ACTOR=owner.OWNER,GITHUB_ACTOR_ID=str(owner.OWNER_ID),GITHUB_TRIGGERING_ACTOR=owner.OWNER,
            GITHUB_REF='refs/heads/main',GITHUB_REF_PROTECTED='true',GITHUB_EVENT_NAME='workflow_dispatch',
            GITHUB_RUN_ATTEMPT='1',GITHUB_WORKFLOW_REF=owner.WORKFLOW,ALFA_NEW_LEDGER='false',
            GITHUB_SHA='b'*40,GITHUB_WORKFLOW_SHA='b'*40,GITHUB_RUN_ID='10001',GITHUB_EVENT_PATH=str(event),
            RUNNER_TEMP=str(top),ALFA_RESET_PRIOR_RUNTIME_SHA=parent,ALFA_CLEAN_PROFILE_NATIVE_ALLOWED='true',
            ALFA_CLEAN_PROFILE_OWNER_APPROVED='true',ALFA_CLEAN_PROFILE_EXPORT_APPROVED='true',
            ALFA_CLEAN_PROFILE_ENABLED='true',ALFA_CLEAN_PROFILE_CUTOVER=raw,ALFA_PERSIST='true')
    def test_real_native_manual_export_and_restore_next_generation(self):
        import atlas_roster
        with TemporaryDirectory() as d,patch.dict(os.environ,{},clear=True),patch.object(stock,'SYMBOLS',stock.SYMBOLS+tuple(atlas_roster.NAMES)):
            top=Path(d);root=top/'alfa-private'/'.alfa-state'
            before,oldmem,positions=self.seed(root)
            tr=top/'transport';tr.mkdir()
            transport.export(root,tr);subprocess.run(['git','init','-q',str(tr)],check=True)
            parent=self.git_commit(tr)
            # Immutable historical source/outbox bytes, checked after every refusal.
            def snapshot():
                return {str(f.relative_to(tr)):f.read_bytes() for f in tr.rglob('*') if f.is_file() and '.git' not in f.relative_to(tr).parts}
            original=snapshot()
            env=self.env(top,parent,positions);now=before['updated_ts']+120000;calls=[]
            def fetch(url):
                calls.append(url);return stock.fixture(url)
            with patch.dict(os.environ,env,clear=True),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000):
                cut=runtime.run_one(root,fetcher=fetch)
            self.assertEqual(cut['manual_control']['mode'],'WORKFLOW_DISPATCH')
            self.assertEqual(cut['main_summary']['evaluation_epoch']['trades'],0)
            self.assertEqual(cut['main_summary']['open_count'],0)
            self.assertEqual(cut['main_summary']['trades'],3)
            self.assertTrue(all(r['status']=='EXECUTED' for r in cut['manual_control']['results']))
            self.assertEqual(cut['main_summary'][guard.RECEIPT]['prior_runtime_sha'],parent)
            self.assertFalse(any('/deals/' in u or '/depth/' in u for u in calls))
            current=(root/'current').resolve()
            # Generic manual mode without the exact tied receipt is rejected.
            current_state=json.loads((current/runtime.STATE).read_text())
            current_memory=json.loads((current/runtime.MEMORY).read_text())
            b=current_memory['parallel_v164']['books'][p.PROFILE]
            bad=deepcopy(current_state);bad['main_summary'].pop(guard.RECEIPT)
            with self.assertRaisesRegex(ValueError,'unverified manual generation'):
                guard.inspect_generation(bad,b,root/'closure_events')
            bad=deepcopy(b);bad['last_summary'][guard.RECEIPT]['prior_runtime_sha']='c'*40
            with self.assertRaises(ValueError):guard.inspect_generation(current_state,bad,root/'closure_events')
            for changed in ({'ALFA_CLEAN_PROFILE_EXPORT_APPROVED':'false'},
                            {'ALFA_RESET_PRIOR_RUNTIME_SHA':'c'*40},
                            {'GITHUB_RUN_ATTEMPT':'2'},
                            {'GITHUB_RUN_ID':'10002'},
                            {'GITHUB_ACTOR_ID':'999'},
                            {'ALFA_CLEAN_PROFILE_CUTOVER':'{}'}):
                with patch.dict(os.environ,{**env,**changed},clear=True):
                    with self.assertRaises(ValueError):transport.export(root,tr)
                self.assertEqual(snapshot(),original)
            # Corrupt immutable closure registry proof -> fail before writes.
            row=next(h for h in cut['closed_history'] if h.get('close_origin')=='MANUAL')
            from mexc_paper_session_reset import _close_id
            event=root/'closure_events'/(_close_id(row)+'.json');raw=event.read_bytes()
            e=json.loads(raw);e['net_usd']+=1;event.write_text(json.dumps(e))
            with patch.dict(os.environ,env,clear=True):
                with self.assertRaises(ValueError):transport.export(root,tr)
            event.write_bytes(raw);self.assertEqual(snapshot(),original)
            # Exact owner event must itself still agree, independent of env flag.
            evpath=Path(env['GITHUB_EVENT_PATH']);raw_event=evpath.read_bytes()
            e=json.loads(raw_event);e['sender']['id']=999;evpath.write_text(json.dumps(e))
            with patch.dict(os.environ,env,clear=True):
                with self.assertRaises(ValueError):transport.export(root,tr)
            evpath.write_bytes(raw_event);self.assertEqual(snapshot(),original)
            # This is the actual native transport boundary which failed run 6150.
            with patch.dict(os.environ,env,clear=True):
                self.assertEqual(transport.export(root,tr),now)
            self.assertEqual(json.loads((tr/'state'/runtime.STATE).read_text())['manual_control']['mode'],'WORKFLOW_DISPATCH')
            second_parent=self.git_commit(tr)
            self.assertNotEqual(second_parent,parent)
            for name,value in original.items():
                if name.startswith('closure_events/'):self.assertEqual((tr/name).read_bytes(),value)
            # Restore legitimate historical manual generation without owner env;
            # next ordinary commit is DISABLED, same evaluation epoch, same history.
            restored_top=top/'restored';restored=restored_top/'alfa-private'/'.alfa-state'
            with patch.dict(os.environ,{},clear=True):transport.restore(tr,restored)
            env2={**env,'RUNNER_TEMP':str(restored_top),'ALFA_RESET_PRIOR_RUNTIME_SHA':second_parent,
                  'ALFA_CLEAN_PROFILE_CUTOVER':'','ALFA_CLEAN_PROFILE_EXPORT_APPROVED':'false',
                  'ALFA_CLEAN_PROFILE_OWNER_APPROVED':'false','GITHUB_RUN_ID':'10002'}
            next_ts=now+120000
            with patch.dict(os.environ,env2,clear=True),patch('time.time',return_value=next_ts/1000),patch('time.time_ns',return_value=next_ts*1000000):
                again=runtime.run_one(restored,fetcher=stock.fixture)
                self.assertEqual(again['manual_control']['mode'],'DISABLED')
                self.assertEqual(again['main_summary']['clean_profile']['version'],clean.PROFILE)
                self.assertEqual(again['main_summary']['evaluation_epoch']['id'],cut['main_summary']['evaluation_epoch']['id'])
                self.assertEqual(again['main_summary']['balance_usdt'],cut['main_summary']['balance_usdt'])
                self.assertEqual(transport.export(restored,tr),next_ts)
            self.git_commit(tr)
            self.assertEqual(json.loads((tr/'state'/runtime.STATE).read_text())['manual_control']['mode'],'DISABLED')
            self.assertEqual(len(list((tr/'closure_events').glob('*.json'))),3)

if __name__=='__main__':unittest.main()
