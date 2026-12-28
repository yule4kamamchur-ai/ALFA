"""Generated PAPER-only fixtures; no external exchange, state, or dispatch."""
from copy import deepcopy
import hashlib
import json
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import alfa_runtime as runtime
import mexc_paper_session_reset as reset
import test_alfa_runtime as stock
from test_alfa_runtime import fixture
from ops import alfa_capital500_guard as v3, alfa_state_branch as transport, alfa_ledger_guard as ledger


class Capital500Tests(unittest.TestCase):
    def test_v3_is_distinct_and_off(self):
        self.assertEqual(reset.SEED_V3, 500.)
        self.assertEqual(reset.STARTING_SEEDS[reset.RESET_ID_V2], 100.)
        self.assertEqual(reset.STARTING_SEEDS[reset.RESET_ID_V3], 500.)
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(reset.requested_v3())
        import mexc_profit_v168 as p
        self.assertEqual(p.INITIAL_BALANCE, 100.)
        self.assertEqual((p.TRADE_RISK, p.PORTFOLIO_RISK, p.PRIMARY_MAX_LEVERAGE, p.MAX_UNPROTECTED),(7.5,15.,10,2))


    def seed_v2(self, root, *, observed_totals=False):
        """Synthetic old history and a matching BOT closure, never live data."""
        root.parent.mkdir(parents=True)
        if observed_totals:
            original=stock.LedgerRecoveryRegressionTests.generation
            def generation(helper,when,cycles,*,close=False):
                state,mem=original(helper,when,cycles,close=close)
                if close:
                    # 20 generated historical closures, prior V2 offset
                    # exactly -29.55 as in the observed public parent.
                    values=[1.,-1.]*9+[0.,-29.55]
                    rows=[dict(symbol='SOL_USDT',side=1,trade_id=f'SYNTHETIC_OLD_{i}',
                        opened_ts=helper.START-170000+i*1000,closed_ts=helper.START-169500+i*1000,
                        net_usd=net) for i,net in enumerate(values)]
                    b=mem['parallel_v164']['books'][helper.PROFILE]
                    b['v168_sol_usdt_history']=rows
                    state['closed_history']=list(reversed(rows))
                    for summary in (state['main_summary'],b['last_summary']):
                        summary.update(balance_usdt=70.45,equity_usdt=70.45,realised_usdt=-29.55,
                            trades=20,wins=9)
                return state,mem
            with patch.object(stock.LedgerRecoveryRegressionTests,'generation',generation):
                old=stock.LedgerRecoveryRegressionTests().seed(root)
        else:
            old=stock.LedgerRecoveryRegressionTests().seed(root)
        owner=json.loads((root/'identity.json').read_text())['instance']
        self.addCleanup(patch.stopall)
        patch.object(reset,'RESET_INSTANCE',owner).start()
        runtime.run_one(root,fetcher=fixture)
        os.environ.update(ALFA_RESET_PRIOR_RUNTIME_SHA='a'*40,ALFA_OWNER_SESSION_RESET_V2_APPROVED='true')
        state=runtime.run_one(root,fetcher=fixture)
        prev=(root/'current').resolve()
        mem=json.loads((prev/runtime.MEMORY).read_text())
        book=mem['parallel_v164']['books']['V168_PROFIT_5_7']
        # Three synthetic V2 closures after the session start when
        # reproducing the exact observed aggregate and counters.
        opened=state['updated_ts']+(7 if observed_totals else 1);closed=opened+1;when=closed+1
        row=dict(symbol='AVAX_USDT',side=1,trade_id='SYNTHETIC_AVAX',signal_event_key='SYNTHETIC_EVENT',
                 opened_ts=opened,placed_ts=opened-1,closed_ts=closed,entry=5.621,initial_stop=5.576,
                 final_stop=5.576,tp=5.722,exit=5.576,reason='STOP',close_origin='BOT',net_usd=-6.74,net_r=-1.1227,
                 quality='OBSERVED_M1')
        patch.object(reset,'V3_AVAX', {k:v for k,v in row.items() if k!='quality'}).start()
        slot='v168_avax_usdt'
        if slot not in book['_v167_slots']:book['_v167_slots'].append(slot)
        book[slot+'_history']=[row]
        summary=state['main_summary']
        summary.update(asof_ts=when,balance_usdt=93.26,equity_usdt=93.26,free_margin_usdt=93.26,
                       trades=1,wins=0,realised_usdt=-6.74,policy_realised_usdt=-6.74,wr_pct=0.,pf=0.)
        if observed_totals:
            self.assertEqual(book['v172_capital']['pre_upgrade_realised_usdt'],-29.55)
            other=[]
            for j,(symbol,net,origin) in enumerate((('SUI_USDT',-1.75,'MANUAL'),('APT_USDT',-7.14,'BOT'))):
                h=dict(row,symbol=symbol,trade_id=f'SYNTHETIC_V2_{symbol}',
                    signal_event_key=f'SYNTHETIC_EVENT_{symbol}',opened_ts=opened-6+j*3,
                    placed_ts=opened-6+j*3-1,closed_ts=opened-5+j*3,net_usd=net,
                    close_origin=origin,reason='MANUAL_CLOSE' if origin=='MANUAL' else 'STOP')
                key='v168_'+symbol.lower()
                if key not in book['_v167_slots']:book['_v167_slots'].append(key)
                book[key+'_history']=[h];other.append(h)
            book['cycles']=book[reset.KEY]['prior_cycles']+3225
            book['admissions']=book[reset.KEY]['prior_admissions']+26
            book['peak']=100.63;book['mdd']=16.26
            summary.update(balance_usdt=84.37,equity_usdt=84.37,free_margin_usdt=84.37,
                        trades=3,wins=0,realised_usdt=-15.63,policy_realised_usdt=-15.63,
                        cycles=3225,admissions=26,scan_mdd_usdt=16.26)
            state.update(updated_ts=when,closed_history=[row,*reversed(other)])
        else:
            state.update(updated_ts=when,closed_history=[row])
        from atlas_roster import NAMES
        # Production retains the previous 12-pair roster even in the flat
        # administrative cycle where no ordinary finalist can be admitted.
        state.setdefault('universe',{})['active_symbols']=[*stock.SYMBOLS[1:],*NAMES]
        patch.object(stock,'SYMBOLS',(*stock.SYMBOLS,*NAMES)).start()
        mem['last_run_ts']=book['last_run_ts']=when
        book['last_summary'].update(deepcopy(summary))
        book['last_summary']['open_positions']=[]
        from mexc_dashboard_events_v1717 import event_index
        for name,value in ((runtime.STATE,state),(runtime.MEMORY,mem),(runtime.EVENTS,event_index(state))):
            (prev/name).write_text(json.dumps(value))
        runtime._reconcile_closures(root,state)
        raw=(root/'closure_events'/f'{reset._close_id(row)}.json').read_bytes()
        patch.object(reset,'V3_AVAX_REGISTRY_SHA256',hashlib.sha256(raw).hexdigest()).start()
        ledger.validate_pair(state,mem)
        return state,mem,book,prev

    def owner_env(self, top, parent):
        env=dict(GITHUB_ACTIONS='true',GITHUB_REPOSITORY=v3.REPO,GITHUB_REPOSITORY_ID=str(v3.REPO_ID),
                 GITHUB_ACTOR=v3.OWNER,GITHUB_ACTOR_ID=str(v3.OWNER_ID),GITHUB_TRIGGERING_ACTOR=v3.OWNER,
                 GITHUB_REF='refs/heads/main',GITHUB_REF_PROTECTED='true',GITHUB_EVENT_NAME='workflow_dispatch',
                 GITHUB_RUN_ATTEMPT='1',GITHUB_WORKFLOW_REF=v3.WORKFLOW,ALFA_NEW_LEDGER='false',
                 GITHUB_SHA='b'*40,GITHUB_WORKFLOW_SHA='b'*40,GITHUB_RUN_ID='10001',
                 RUNNER_TEMP=str(top),ALFA_RESET_PRIOR_RUNTIME_SHA=parent,
                 ALFA_ATLAS_NATIVE_ALLOWED='false',ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE='false',
                 ALFA_OWNER_SESSION_RESET_V3_PARENT=parent)
        event=top/'event.json';event.write_text(json.dumps(dict(repository=dict(id=v3.REPO_ID,
             full_name=v3.REPO,private=False),sender=dict(id=v3.OWNER_ID,login=v3.OWNER),ref='main',
             inputs=dict(persist='true',bootstrap='false',reset_session_v2='false',
                         reset_session_v3_parent=parent,candidate_only_v2='false'))))
        env['GITHUB_EVENT_PATH']=str(event);return env

    def fixture_context(self, root):
        return root.parent.parent

    def test_native_flat_cutover_export_idempotent_and_risk(self):
        import subprocess
        import mexc_profit_v168 as p
        with TemporaryDirectory() as d,patch.dict(os.environ,{},clear=True):
            top=Path(d);root=top/'alfa-private'/'.alfa-state'
            before,oldmem,oldbook,prev=self.seed_v2(root)
            tr=top/'transport';tr.mkdir()
            transport.export(root,tr)
            subprocess.run(['git','init','-q',str(tr)],check=True)
            subprocess.run(['git','-C',str(tr),'add','.'],check=True)
            subprocess.run(['git','-C',str(tr),'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                            'commit','-qm','fixture'],check=True)
            parent=subprocess.check_output(['git','-C',str(tr),'rev-parse','HEAD'],text=True).strip()
            env=self.owner_env(top,parent);os.environ.update(env)
            original={x.name:x.read_bytes() for x in (root/'closure_events').iterdir()}
            old_snapshot={k:(prev/k).read_bytes() for k in (runtime.STATE,runtime.MEMORY,runtime.EVENTS)}
            # Same frozen ordinary market cycle in a separate synthetic
            # checkout; only native primary capital/session may differ.
            twin=top/'twin'/'.alfa-state';twin.parent.mkdir();shutil.copytree(root,twin,symlinks=True)
            now=(before['updated_ts']+120000)/1000
            with patch('time.time',return_value=now):
                with patch.dict(os.environ,{reset.V3_PARENT_ENV:''}):
                    runtime.run_one(twin,fetcher=fixture)
                cut=runtime.run_one(root,fetcher=fixture)
            summary=cut['main_summary']
            self.assertEqual(summary['financial_session']['id'],reset.RESET_ID_V3)
            self.assertEqual(tuple(summary[k] for k in ('initial_deposit','balance_usdt','equity_usdt','trades',
                'wins','cycles','admissions','open_count','free_slots','margin_used_usdt','reserved_usdt','scan_mdd_usdt')),
                (500,500,500,0,0,0,0,0,2,0,0,0))
            self.assertFalse(summary['allow_new'])
            self.assertEqual(len(cut['universe']['active_symbols']),12)
            self.assertEqual(cut['closed_history'],[])
            newmem=json.loads((root/'current'/runtime.MEMORY).read_text())
            book=newmem['parallel_v164']['books']['V168_PROFIT_5_7']
            twinmem=json.loads((twin/'current'/runtime.MEMORY).read_text())
            other=lambda m:{k:v for k,v in m['parallel_v164']['books'].items() if k!='V168_PROFIT_5_7'}
            self.assertTrue(other(newmem))
            self.assertEqual(other(newmem),other(twinmem))
            self.assertEqual(book[reset.ARCHIVE_V1],oldbook[reset.ARCHIVE_V1])
            self.assertEqual(book[reset.ARCHIVE_V2],reset.archive_v2(oldbook,parent,v3.registry_snapshot(root/'closure_events',oldbook)))
            self.assertEqual(book[reset.ARCHIVE_V2]['summary']['realised_usdt'],-6.74)
            self.assertEqual(book['v168_avax_usdt_history'],oldbook['v168_avax_usdt_history'])
            self.assertEqual(book['v168_sol_usdt_history'],oldbook['v168_sol_usdt_history'])
            self.assertEqual(original,{x.name:x.read_bytes() for x in (root/'closure_events').iterdir()})
            self.assertEqual(old_snapshot,{k:(prev/k).read_bytes() for k in old_snapshot})
            cap=p.budget(book)
            self.assertEqual((cap['deposit_usdt'],cap['risk_usd'],cap['max_trade_risk_usdt'],cap['max_leverage'],
                              cap['position_margin_usdt'],cap['notional_usd']),(500,15,7.5,10,100,5000))
            self.assertEqual(p.risk_slots(book,summary['asof_ts'])['free_slots'],2)
            with self.assertRaises(ValueError):
                ledger.validate_transition(before,oldmem,cut,newmem,prior_runtime_sha=parent,closure_dir=root/'closure_events')
            ledger.validate_transition(before,oldmem,cut,newmem,prior_runtime_sha=parent,closure_dir=root/'closure_events',allow_v3=True)
            # Exact archival evidence and capital policy may not be forged.
            for change in ('seed','archive','row'):
                bad=deepcopy(newmem);b=bad['parallel_v164']['books']['V168_PROFIT_5_7']
                if change=='seed':b[p.CAPITAL_KEY]['starting_balance_usdt']=501
                elif change=='archive':b[reset.ARCHIVE_V2]['prior_runtime_sha']='f'*40
                else:b['v168_sol_usdt_history'][0]['quality']='FORGED'
                with self.assertRaises(ValueError):
                    ledger.validate_transition(before,oldmem,cut,bad,prior_runtime_sha=parent,closure_dir=root/'closure_events',allow_v3=True)
            # Provider-bound export rechecks independently, using exact Git HEAD.
            transport.export(root,tr)
            self.assertEqual(original,{x.name:x.read_bytes() for x in (tr/'closure_events').iterdir()})
            self.assertEqual(json.loads((tr/'state'/runtime.STATE).read_text())['main_summary']['initial_deposit'],500)
            ptr=(root/'current').resolve()
            with self.assertRaisesRegex(ValueError,'confirmed flat V2'):
                runtime.run_one(root,fetcher=fixture)
            self.assertEqual((root/'current').resolve(),ptr)
            # Exact old outbox receipt cannot disappear or change after V3.
            path=root/'closure_events'/f"{book[reset.ARCHIVE_V2]['natural_avax_event_id']}.json"
            raw=path.read_bytes();path.write_bytes(raw+b' ')
            os.environ.pop(reset.V3_PARENT_ENV)
            with self.assertRaises(ValueError):
                runtime.run_one(root,fetcher=lambda _:self.fail('market called on corrupt archive'))
            self.assertEqual((root/'current').resolve(),ptr);path.write_bytes(raw)
            # Restore committed 500-USDT archive to a separate root with
            # byte-identical same historical receipts, then ordinary advance.
            restored=top/'restored'/'.alfa-state'
            transport.restore(tr,restored)
            self.assertEqual(original,{x.name:x.read_bytes() for x in (restored/'closure_events').iterdir()})
            with patch('time.time',return_value=now+120):
                again=runtime.run_one(root,fetcher=fixture)
            self.assertEqual(again['main_summary']['financial_session'],summary['financial_session'])
            self.assertEqual(again['main_summary']['cycles'],1)
            self.assertEqual(again['main_summary']['balance_usdt'],500)
            self.assertEqual(original,{x.name:x.read_bytes() for x in (root/'closure_events').iterdir()})

    def test_v3_cash_deltas_before_seed_preserve_real_pnl_and_v2_math(self):
        import mexc_profit_v168 as p
        slot='v168_sol_usdt'
        b={reset.KEY:{'id':reset.RESET_ID_V3},
           p.CAPITAL_KEY:{'starting_balance_usdt':500.,'pre_upgrade_realised_usdt':-45.18},
           '_v167_slots':[slot],'archived':{'net':-29.55},
           slot+'_history':[{'net_usd':x} for x in (-1.75,-7.14,-6.74)]}
        self.assertEqual(p.account_equity(b),(500.,500.))
        b[slot+'_active']={'pnl_usd':-.5}
        self.assertEqual(p.account_equity(b),(500.,499.5))
        b[slot+'_history'].append({'net_usd':1.25})
        self.assertEqual(p.account_equity(b),(501.25,500.75))
        # A real one-cent ledger difference is not rounded or clamped away.
        b[p.CAPITAL_KEY]['pre_upgrade_realised_usdt']=-45.17
        self.assertAlmostEqual(p.account_equity(b)[0],501.24,places=8)
        b[reset.KEY]['id']=reset.RESET_ID_V2
        b[p.CAPITAL_KEY]['starting_balance_usdt']=100.
        self.assertEqual(p.account_equity(b),p.equity(b,initial=100.-b[p.CAPITAL_KEY]['pre_upgrade_realised_usdt']))

    def test_actual_public_v2_totals_native_cutover_exact_zero_mdd(self):
        import mexc_profit_v168 as p
        with TemporaryDirectory() as d,patch.dict(os.environ,{},clear=True):
            top=Path(d);root=top/'alfa-private'/'.alfa-state'
            before,oldmem,oldbook,prev=self.seed_v2(root,observed_totals=True)
            self.assertEqual(reset._totals(oldbook,p.rows(oldbook,'_history'))['net_usd'],-45.18)
            self.assertEqual(before['main_summary']['cycles'],3225)
            self.assertEqual(before['main_summary']['admissions'],26)
            self.assertEqual(len(list((root/'closure_events').iterdir())),23)
            original={x.name:x.read_bytes() for x in (root/'closure_events').iterdir()}
            os.environ.update(self.owner_env(top,'a'*40))
            real=runtime.validate_transition;observed={}
            def capture(*args,**kwargs):
                candidate=args[2]['main_summary']
                observed.update({k:candidate.get(k) for k in ('initial_deposit','balance_usdt','equity_usdt',
                    'scan_mdd_usdt','admissions','trades','wins','wr_pct','pf','open_count','free_slots')})
                return real(*args,**kwargs)
            with patch.object(runtime,'validate_transition',side_effect=capture):
                try:state=runtime.run_one(root,fetcher=fixture)
                except ValueError:
                    print('ACTUAL_TOTALS_GENERATED_RED',observed)
                    self.assertEqual((root/'current').resolve(),prev)
                    self.assertEqual(original,{x.name:x.read_bytes() for x in (root/'closure_events').iterdir()})
                    raise
            summary=state['main_summary']
            self.assertEqual(tuple(summary[k] for k in ('initial_deposit','balance_usdt','equity_usdt','trades',
                'wins','cycles','admissions','open_count','free_slots','margin_used_usdt','reserved_usdt','scan_mdd_usdt')),
                (500,500,500,0,0,0,0,0,2,0,0,0))
            self.assertIsNone(summary['wr_pct']);self.assertIsNone(summary['pf'])
            self.assertEqual(original,{x.name:x.read_bytes() for x in (root/'closure_events').iterdir()})
            mem=json.loads((root/'current'/runtime.MEMORY).read_text())
            book=mem['parallel_v164']['books']['V168_PROFIT_5_7']
            self.assertEqual(book[reset.ARCHIVE_V2]['summary']['realised_usdt'],-15.63)
            self.assertEqual(len(book[reset.ARCHIVE_V2]['closure_registry_manifest']),23)
            self.assertEqual(book[p.CAPITAL_KEY]['pre_upgrade_realised_usdt'],-45.18)

    def test_v3_terminal_projection_only_within_same_session(self):
        from test_limit_diagnostics import LimitTerminalProjectionTests
        t=LimitTerminalProjectionTests();t.setUp()
        t._expire()
        self.assertEqual(t._project()['status'],'OBSERVED')
        for state,book in ((t.old_state,t.old_book),(t.state,t.new_book)):
            state['main_summary']['financial_session']['id']=reset.RESET_ID_V3
            book[reset.KEY]['id']=reset.RESET_ID_V3
        self.assertEqual(t._project()['status'],'OBSERVED')
        t.old_state['main_summary']['financial_session']['id']=reset.RESET_ID_V2
        t.old_book[reset.KEY]['id']=reset.RESET_ID_V2
        self.assertNotEqual(t._project()['status'],'OBSERVED')

    def test_bad_scope_flat_and_registry_fail_closed_before_market(self):
        with TemporaryDirectory() as d,patch.dict(os.environ,{},clear=True):
            top=Path(d);root=top/'alfa-private'/'.alfa-state'
            state,mem,book,prev=self.seed_v2(root)
            parent='a'*40;env=self.owner_env(top,parent)
            self.assertEqual(v3.authorize(env,root),parent)
            for k,value in [('GITHUB_ACTOR_ID','1'),('GITHUB_RUN_ATTEMPT','2'),
                            ('GITHUB_REF_PROTECTED','false'),('ALFA_RESET_PRIOR_RUNTIME_SHA','f'*40),
                            ('ALFA_ATLAS_NATIVE_ALLOWED','true'),('ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE','true')]:
                with self.subTest(k=k),self.assertRaises(ValueError):
                    v3.authorize({**env,k:value},root)
            for phase in ('OPEN','PENDING_LIMIT'):
                bad=deepcopy(book);bad['v168_sol_usdt_active']={'phase':phase}
                self.assertFalse(reset.flat_v3(bad,bad['last_summary'],state['updated_ts']))
            for k,value in [('free_slots',1),('reserved_usdt',1.),('margin_used_usdt',None)]:
                bad=deepcopy(book);bad['last_summary'][k]=value
                self.assertFalse(reset.flat_v3(bad,bad['last_summary'],state['updated_ts']))
            bad=deepcopy(book);bad['v168_avax_usdt_history'][0]['close_origin']='MANUAL'
            with self.assertRaises(ValueError):v3.registry_snapshot(root/'closure_events',bad)
            os.environ.update(env);os.environ['ALFA_RESET_PRIOR_RUNTIME_SHA']='f'*40
            with patch('test_alfa_v3_capital500.fixture',side_effect=AssertionError('market must not be called')) as blocked:
                with self.assertRaisesRegex(ValueError,'unauthorized or stale parent'):
                    runtime.run_one(root,fetcher=blocked)
                blocked.assert_not_called()
            self.assertEqual((root/'current').resolve(),prev)
            # Modified immutable old registry proof must never pass the native gate.
            os.environ.update(env)
            key=reset._close_id(book['v168_avax_usdt_history'][0])
            path=root/'closure_events'/f'{key}.json'
            row=json.loads(path.read_text());row['net_usd']=999;path.write_text(json.dumps(row))
            with self.assertRaises(ValueError):runtime.run_one(root,fetcher=lambda _:self.fail('market called'))
            self.assertEqual((root/'current').resolve(),prev)

if __name__=='__main__':unittest.main()
