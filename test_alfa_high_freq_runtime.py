"""Generated native run_one transport regression; no live account/API."""
from copy import deepcopy
import json,os,unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from shutil import copytree
from unittest.mock import patch

import alfa_runtime as runtime
import alfa_public_market_session as market
import alfa_clean_profile as clean
import alfa_high_freq_paper as hf
import alfa_evaluation_epoch as epoch
import mexc_multi_scanner as scanner
import mexc_asset_dna_v171 as dna
import test_alfa_runtime as stock
import test_alfa_clean_cutover_transport as transport_fixtures
from test_atlas_persistent_coexistence import ts
from test_alfa_clean_structural import candidate
from test_dna_limit_reachability import bar
import atlas_roster

class ReachedScanner(Exception):pass

def m15_probe():
    # Existing real causal geometry entrypoint with generated M15-only bars.
    # H1 unavailable deliberately; no market IO and no order admission.
    now=1800000000000;c=candidate(1)
    c.update(status='READY',rejection_codes=[],entry=100.,stop=99.5,
             structural_stop=99.5,ask=100.,bid=99.99,signal_id='hf-probe',
             signal_event_key='hf-probe-event')
    five=[bar(now-(20-i)*300000,100.,100.1,99.9,100.) for i in range(20)]
    m15=[bar(now-(20-i)*900000,100.,100.1,99.3 if i==10 else 99.9,100.) for i in range(20)]
    row,why=dna.market_variant_reason(c,([],five,m15,[],[]),now,clean_primary=True,
        **({'high_freq':True} if hf.active() else {}))
    return dict(geometry=row[hf.KEY] if row is not None else None,reason=why,
                registered=hf.registered(row) if row is not None else False)

class HighFreqRuntime(unittest.TestCase):
    def cutover(self,top):
        # Actual generated native manual cutover: existing ledger and immutable
        # closure events, not a forged epoch marker or production data.
        fx=transport_fixtures.CleanTransport(methodName='runTest');self.addCleanup(fx.doCleanups)
        root=top/'alfa-private'/'.alfa-state'
        before,_,positions=fx.seed(root)
        env=fx.env(top,'a'*40,positions)
        env.update(HIGH_FREQ_PAPER='true',ALFA_CLEAN_ECONOMICS_V2='true')
        now=before['updated_ts']+120000
        original=scanner.run_cycle;seen=[]
        def observe(*args,**kwargs):
            seen.append(hf.active());return original(*args,**kwargs)
        with patch.dict(os.environ,env,clear=True),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),patch.object(scanner,'run_cycle',new=observe):
            state=runtime.run_one(root,fetcher=stock.fixture)
        self.assertEqual(seen,[False])
        self.assertEqual(state['manual_control']['mode'],'WORKFLOW_DISPATCH')
        self.assertEqual(state['main_summary']['evaluation_epoch']['trades'],0)
        self.assertFalse(hf.active())
        env.update(ALFA_CLEAN_PROFILE_CUTOVER='',ALFA_CLEAN_PROFILE_OWNER_APPROVED='false',
            ALFA_CLEAN_PROFILE_EXPORT_APPROVED='false',ALFA_ATLAS_NATIVE_ALLOWED='true',
            ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE='false',ALFA_PRIMARY_DEPTH_LAST='true',
            ALFA_PAPER_CAT_A_GUARDS='true',ALFA_CAT_A_MIN_NET_RR='disabled',ALFA_CAT_A_RELATIVE_OPPOSED='false',
            ALFA_ATLAS_PERSISTENT_COEXISTENCE_ENABLED='true',ALFA_ATLAS_24H_ENTRY_ENABLED='true')
        return root,env,max(now+120000,ts(28,12))

    def combined(self,root,env,now,flag,*,fallback=True):
        arm={**env,'RUNNER_TEMP':str(root.parent.parent),'HIGH_FREQ_PAPER':flag}
        original=scanner.run_cycle;seen=[];calls=[];lock=Lock()
        def collect(session,url,timeout=7.):
            with lock:calls.append(url)
            return stock.fixture(url)
        def observe(*args,**kwargs):
            seen.append(dict(clean=clean.enabled(),hf=hf.active(),probe=m15_probe()))
            return original(*args,**kwargs)
        with patch.dict(os.environ,arm,clear=True),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1000000),patch('time.monotonic',return_value=1.),patch.object(market.MarketSession,'__call__',new=collect),patch.object(market.MarketSession,'fetch_jit_scoped',side_effect=AssertionError('unexpected finalist')),patch.object(market.MarketSession,'fetch_jit',side_effect=AssertionError('unexpected live request')),patch.object(scanner,'run_cycle',new=observe):
            state=runtime.run_one(root,**runtime._ordinary_atlas_cli(root,False),jit_deals_refresh=True,two_phase=True,depth_fallback=fallback)
        self.assertFalse(hf.active())
        self.assertEqual(state['manual_control']['mode'],'DISABLED')
        self.assertEqual(len(seen),1)
        self.assertTrue(state['main_summary']['two_phase_scan']['stage2_enabled'])
        self.assertEqual(state['main_summary']['two_phase_scan']['stage2']['attempts'],0)
        self.assertFalse(any('/deals/' in u or '/depth/' in u for u in calls))
        return state,seen[0],sorted(calls)

    def test_native_combined_protected_hf_on_off_and_planb_rollback(self):
        with TemporaryDirectory() as d,patch.dict(os.environ,{},clear=True),patch.object(stock,'SYMBOLS',stock.SYMBOLS+tuple(atlas_roster.NAMES)):
            root,env,now=self.cutover(Path(d)/'base')
            results=[]
            for name,flag,fallback in (('off','false',True),('on','true',True),('strict','true',False)):
                dest=Path(d)/name/'alfa-private'/'.alfa-state'
                copytree(root,dest,symlinks=True) # generated fixture only
                state,seen,calls=self.combined(dest,env,now,flag,fallback=fallback)
                self.assertTrue(seen['clean'])
                self.assertEqual(seen['hf'],flag=='true')
                if flag=='true':
                    self.assertEqual(seen['probe']['geometry']['anchor_tf'],'M15')
                    self.assertTrue(seen['probe']['registered'])
                else:self.assertIsNone(seen['probe']['geometry'])
                results.append((state,calls))
            a,b,c=results
            self.assertEqual(a[1],b[1]);self.assertEqual(b[1],c[1])
            for other in (b,c):
                for k in ('balance_usdt','equity_usdt','admissions','trades','open_count','cycles','evaluation_epoch'):
                    self.assertEqual(a[0]['main_summary'][k],other[0]['main_summary'][k])

    def test_denied_scope_custom_partial_drain_and_guarded_replay(self):
        with TemporaryDirectory() as d,patch.dict(os.environ,{},clear=True),patch.object(stock,'SYMBOLS',stock.SYMBOLS+tuple(atlas_roster.NAMES)):
            root,env,now=self.cutover(Path(d)/'base')
            saved=(root/'current').resolve()
            def observe(*args,**kwargs):
                self.assertFalse(hf.active())
                raise ReachedScanner()
            combined=dict(keep_alive=True,jit_depth=True,opposing_zone=True,trade_flow_diagnostics=True,jit_deals_refresh=True,two_phase=True,depth_fallback=True)
            for change,options in (({},dict(fetcher=stock.fixture)),({},dict(run=observe,fetcher=stock.fixture)),
                                   ({},dict(keep_alive=True,jit_depth=True)),
                                   ({'ALFA_CLEAN_PROFILE_NATIVE_ALLOWED':'false'},combined),
                                   ({'ALFA_CLEAN_PROFILE_ENABLED':'false'},combined),
                                   ({'ALFA_PAPER_CAT_A_GUARDS':'false'},combined),
                                   ({'ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE':'true'},dict(fetcher=stock.fixture))):
                with self.subTest(change=change,options=repr(options)),patch.dict(os.environ,{**env,**change},clear=True),patch.object(scanner,'run_cycle',new=observe):
                    with self.assertRaises(ReachedScanner):runtime.run_one(root,**options)
                self.assertEqual((root/'current').resolve(),saved)
                self.assertFalse(hf.active())
            with patch.dict(os.environ,env,clear=True),patch.object(scanner,'run_cycle',side_effect=AssertionError('bootstrap reached scanner')):
                with self.assertRaises(ValueError):runtime.run_one(root,bootstrap=True,**combined)
            refused=({'GITHUB_RUN_ATTEMPT':'2'},{'GITHUB_REF_PROTECTED':'false'},{'ALFA_SHADOW_PREPARE':'success'},
                     {'ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE':'true'},{'ALFA_OWNER_SESSION_RESET_V2_APPROVED':'true'},
                     {'ALFA_CANDIDATE_ONLY_REQUESTED':'true'},{'ALFA_CLEAN_PROFILE_CUTOVER':'{}'})
            for change in refused:
                with self.subTest(change=change),patch.dict(os.environ,{**env,**change},clear=True),patch.object(scanner,'run_cycle',side_effect=AssertionError('denied run reached scanner')):
                    with self.assertRaises(ValueError):runtime.run_one(root,**combined)
                self.assertEqual((root/'current').resolve(),saved)
                self.assertFalse(hf.active())

if __name__=='__main__':unittest.main()
