"""Owner-bounded legacy-only real native allocator fixtures; no exchange I/O."""
from copy import deepcopy
import os
import unittest
from unittest.mock import patch

import alfa_alt_trend_pilot as trend
import alfa_jit_depth_refresh as jit
import alfa_primary_depth_gate as dg
import alfa_public_market_session as http
import alfa_runtime as runtime
import atlas_intraday as pilot
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import test_atlas_jit_depth_off as helpers

NOW=1798304400000
END=pilot.COEXIST_END_MS

class LegacyTargetedDeals(unittest.TestCase):
    def setUp(self):
        self.fx=helpers.RefreshTests(methodName='runTest');self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        self.calls=[]
        flags=patch.dict(os.environ, {'BZU_V176_FLOW':'true','BZU_V176_FLOW_REQUIRED':'false'})
        flags.start();self.addCleanup(flags.stop)

    def candidate(self,order='MARKET',now=NOW):
        from test_alfa_alt_trend_pilot import candidate,frame
        from alfa_alt_trend_research import trend_verdict,STEP
        self.fx.now=self.fx.fx.NOW=now
        self.fx.fx.book['_v168_asof']=now
        c=self.fx.candidate(order)
        f=frame();f['asof']=now//STEP*STEP
        ctx=candidate(sym=c['symbol'],side=c['side'],f=f)['v178_context']
        ctx['residual']['asof']=f['asof']
        ctx['alt_trend_v1']=trend_verdict(f,c['side'],ctx,now)
        c['v178_context']=ctx
        return c,f

    def scope(self,c,now=NOW,**overrides):
        return {'book':{},'issued':{},'coexistence':True,'exclusive':False,'nominal_ms':now,
                'jit_deals_refresh':True,**overrides}

    def cycle(self,c,now=NOW,*,stamp=None,tape=None,depth=None):
        def fetch(url,*,timeout):
            self.calls.append((url,timeout))
            payload=(tape if tape is not None else {'success':True,'data':[dict(t=now+50,T=1,M=2,p=100.,v=1.)]}) if '/deals/' in url else (depth if depth is not None else self.fx.payload(c,ts=now+200))
            if isinstance(payload,Exception):raise payload
            return payload
        stamps=iter(stamp or [now+100,now+110,now+150,now+250,now+300]*3)
        return jit.Cycle(fetch,now,clock=lambda:next(stamps),jit_deals_refresh=True,
                         candidate_authority=pilot.legacy_deals_authorized)

    def execute(self,c,f,cycle,*,now=NOW,missing=True,wall=None,age=2500,confirm=True):
        kept,blocked,_=trend.filter_pool([c],{c['symbol']:f},now,active=True)
        if kept:
            trend.annotate_pass(c,now)
        old=self.fx.old(c,age=age)
        if missing:
            for key in tuple(old):
                if key.startswith('trade_'):old.pop(key)
        before=deepcopy(old)
        selected,book,reject=self.fx.invoke(c,cycle,old=old,clock=now+350 if wall is None else wall,
                                             confirmed=confirm)
        self.assertEqual(old,before)
        return selected,book,reject

    def test_native_legacy_market_limit_one_deals_one_depth(self):
        for order in ('MARKET','LIMIT'):
            for missing in (True,False):
                with self.subTest(order=order,missing=missing):
                    self.calls.clear();c,f=self.candidate(order)
                    token=pilot._SCOPE.set(self.scope(c))
                    try:
                        cycle=self.cycle(c,stamp=None if missing else [NOW+100,NOW+250,NOW+300])
                        selected,book,reject=self.execute(c,f,cycle,missing=missing)
                        self.assertTrue(selected,(reject,cycle.report()))
                        a=p.positions(book)[0]
                        self.assertEqual(a[pilot.ADMISSION_MODEL],pilot.LEGACY_PAPER)
                        self.assertNotIn('atlas_session_end_ms',a)
                        self.assertEqual(sum('/deals/' in url for url,_ in self.calls),int(missing))
                        self.assertEqual(sum('/depth/' in url for url,_ in self.calls),1)
                        self.assertLessEqual(a['sizing']['v168_leverage'],10)
                        self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],10)
                        self.assertLessEqual(a['sizing']['portfolio_reserved_risk_usd'],7.5)
                        self.assertFalse(a['tp1_enabled'])
                        self.assertTrue(p._valid_primary_leverage_record(a,a['sizing']))
                        if missing:
                            self.assertEqual(cycle.report()['jit_deals_final_pass'],1)
                            self.assertIn('trade_refresh',a['primary_depth_admission'])
                        if order=='LIMIT':self.assertEqual(a['expires_ts'],a['placed_ts']+900000)
                    finally:pilot._SCOPE.reset(token)

    def test_zero_deals_when_scope_absent_disabled_or_fresh_depth(self):
        for case in ('none','off','fake_adaptive','fresh','cutoff','no_preview'):
            with self.subTest(case=case):
                self.calls.clear();now=END-500 if case=='cutoff' else NOW
                c,f=self.candidate(now=now)
                if case=='fake_adaptive':c['v171_entry']={'kind':pilot.MODEL}
                scope=None if case=='none' else self.scope(c,now,jit_deals_refresh=case!='off')
                token=pilot._SCOPE.set(scope)
                try:
                    cycle=self.cycle(c,now,stamp=[now+600]*5 if case=='cutoff' else None)
                    self.execute(c,f,cycle,now=now,age=1000 if case=='fresh' else 2500,confirm=case!='no_preview')
                    self.assertEqual(self.calls,[])
                finally:pilot._SCOPE.reset(token)

    def test_scope_lost_after_deals_and_cutoff_before_creation(self):
        for stamp,wall in (([END-400,END-350,END,END,END],END),
                           ([END-400,END-350,END-300,END-250,END-200],END)):
            self.calls.clear();now=END-500;c,f=self.candidate(now=now)
            token=pilot._SCOPE.set(self.scope(c,now))
            try:
                cycle=self.cycle(c,now,stamp=stamp)
                selected,book,_=self.execute(c,f,cycle,now=now,wall=wall)
                self.assertFalse(selected);self.assertFalse(p.positions(book))
                self.assertFalse(book.get('consumed_signals'))
                self.assertEqual(len(self.calls),1 if stamp[2]==END else 2)
                self.assertEqual(cycle.report()['jit_deals_final_pass'],0)
            finally:pilot._SCOPE.reset(token)


class BoundedProduction(unittest.TestCase):
    def test_guarded_ordinary_scope_no_finalists_persisted_parity(self):
        import json,shutil
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from threading import Lock
        from test_alfa_runtime import fixture
        with TemporaryDirectory() as tmp,patch.dict(os.environ,{},clear=True):
            roots=[Path(tmp)/tag/'alfa-private'/'.alfa-state' for tag in ('base','targeted')]
            for root in roots:root.parent.mkdir(parents=True)
            first=NOW-120000
            with patch('time.time',return_value=first/1000),patch('time.time_ns',return_value=first*1000000):
                runtime.run_one(roots[0],bootstrap=True,fetcher=fixture)
            shutil.copytree(roots[0],roots[1],symlinks=True)
            snapshots=[];rosters=[]
            for i,root in enumerate(roots):
                env={'RUNNER_TEMP':str(root.parent.parent),'ALFA_ATLAS_NATIVE_ALLOWED':'true','GITHUB_ACTIONS':'true',
                     'GITHUB_REPOSITORY':'yule4kamamchur-ai/ALFA','GITHUB_REPOSITORY_ID':'1503999681',
                     'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
                     'GITHUB_RUN_ATTEMPT':'1','ALFA_NEW_LEDGER':'false','ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE':'false',
                     'ALFA_RESET_PRIOR_RUNTIME_SHA':'a'*40,'ALFA_PRIMARY_DEPTH_LAST':'true','GITHUB_RUN_ID':'1234',
                     'ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':'disabled','ALFA_CAT_A_RELATIVE_OPPOSED':'false'}
                calls=[];lock=Lock()
                def collect(session,url,timeout=7.):
                    with lock:calls.append(url)
                    return fixture(url)
                with patch.dict(os.environ,env,clear=True),patch('time.time',return_value=NOW/1000),patch('time.time_ns',return_value=NOW*1000000),patch('time.monotonic',return_value=1.),patch.object(http.MarketSession,'__call__',new=collect),patch.object(http.MarketSession,'fetch_jit_scoped',side_effect=AssertionError("unexpected JIT wire")):
                    options=runtime._ordinary_atlas_cli(root,False)
                    if i:options['jit_deals_refresh']=True
                    state=runtime.run_one(root,**options)
                self.assertFalse(state['main_summary']['intraday_pilot']['exclusive'])
                self.assertEqual(state['main_summary']['intraday_pilot']['diagnostics']['scope'],'NATIVE_ADAPTIVE_COEXISTENCE_ONLY')
                self.assertEqual(state['main_summary']['strategy_comparison']['status'],'PAIRED')
                self.assertIn('legacy_paper',state['main_summary']['strategy_comparison'])
                report=state['main_summary']['primary_depth_final_gate']
                self.assertEqual(report['jit_attempts'],0)
                if i:
                    self.assertEqual(report['jit_deals_attempts'],0)
                    self.assertEqual(report['jit_depth_fetch_calls'],0)
                else:self.assertNotIn('jit_deals_attempts',report)
                rosters.append(sorted(calls))
                mem=json.loads((root/'current'/runtime.MEMORY).read_text())
                def clean(obj):
                    if type(obj) is dict:
                        return {k:clean(v) for k,v in obj.items() if k not in ('jit_deals_attempts','jit_deals_valid_at_t1','jit_deals_final_pass','jit_depth_fetch_calls')}
                    if type(obj) is list:return [clean(v) for v in obj]
                    return obj
                snapshots.append(clean(mem))
            self.assertEqual(rosters[0],rosters[1])
            self.assertEqual(sum('/deals/' in u for u in rosters[0]),7)
            self.assertEqual(snapshots[0],snapshots[1])

    def test_scoped_transport_pre_wire_cutoff_budget_and_429(self):
        from threading import Lock
        import time
        wire=[]
        class Socket:
            def settimeout(self,t):pass
        class Response:
            status=200;length=0;will_close=True
            def read(self,size):return b'{"success":true,"code":429}'
        class Connection:
            def __init__(self,t):self.sock=None;self.timeout=t;self.tcp_ms=self.tls_ms=0.
            def connect(self):self.sock=Socket()
            def request(self,*a,**kw):wire.append(a)
            def getresponse(self):return Response()
            def close(self):self.sock=None
        def session(next_time):
            n=[next_time]
            return http.MarketSession(runtime._market_url,Lock(),lambda:n[0],lambda v:n.__setitem__(0,v),connection_factory=Connection)
        url=jit.DEALS_URL+'LINK_USDT?limit=100'
        with session(time.monotonic()) as sess:
            scope=iter((True,True,False))
            with self.assertRaises(PermissionError):
                sess.fetch_jit_scoped(url,timeout=2.,deadline=time.monotonic()+2.,authorize=lambda:next(scope))
            self.assertEqual(wire,[])
            self.assertEqual(sess.report()['totals']['JIT']['wire_sent'],0)
        with session(time.monotonic()+5.) as sess:
            with self.assertRaises(TimeoutError):
                sess.fetch_jit_scoped(url,timeout=2.,deadline=time.monotonic()+2.,authorize=lambda:True)
            self.assertEqual(wire,[])
            self.assertEqual(sess.report()['totals']['JIT']['timeout'],1)
        with session(time.monotonic()) as sess:
            with self.assertRaises(http.RateLimited):
                sess.fetch_jit_scoped(url,timeout=2.,deadline=time.monotonic()+2.,authorize=lambda:True)
            self.assertFalse(sess.can_request())
            with self.assertRaises(http.RateLimited):
                sess.fetch_jit_scoped(jit.URL+'LINK_USDT?limit=10',timeout=2.,deadline=time.monotonic()+2.,authorize=lambda:True)
            self.assertEqual(len(wire),1)
            totals=sess.report()['totals']['JIT']
            self.assertEqual(totals['api_429'],1)
            self.assertEqual(totals['wire_sent'],1)
            self.assertEqual(totals['cooldown_no_wire'],1)

    def test_explicit_production_cli_passes_new_flag_only_on_native(self):
        import sys
        from pathlib import Path
        with patch.object(runtime,'_ordinary_atlas_cli',return_value=dict(keep_alive=True,jit_depth=True,opposing_zone=True,trade_flow_diagnostics=True)),patch.object(runtime,'run_one',return_value={'updated_ts':NOW,'health':{'status':'OK','fresh_quotes':7}}) as run:
            for native in (False,True):
                with patch.object(sys,'argv',['alfa_runtime.py']+(['--atlas-native'] if native else [])):
                    self.assertEqual(runtime.main(),0)
                self.assertEqual(run.call_args.kwargs.get('jit_deals_refresh',False),native)

if __name__=='__main__':unittest.main()


class ExpandedRoster(unittest.TestCase):
    def test_protected_transition_and_rank_dropout(self):
        import test_alfa_runtime as stock
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from atlas_roster import NAMES
        from mexc_geometry import PROFILES
        specs = sc.INSTRUMENTS
        def fixture(url):
            value=stock.fixture(url)
            if url.endswith('/ticker'):
                for r in value['data']:
                    r.update(amount24=1000000)
            return value
        with TemporaryDirectory() as tmp,patch.dict(os.environ,{},clear=True), \
                patch.object(stock,'SYMBOLS',(*stock.SYMBOLS,*NAMES)):
            root=Path(tmp)/'alfa-private'/'.alfa-state'
            root.parent.mkdir()
            with patch('time.time',return_value=(NOW-120000)/1000):
                runtime.run_one(root,bootstrap=True,fetcher=fixture)
            env={'RUNNER_TEMP':tmp,'ALFA_ATLAS_NATIVE_ALLOWED':'true','GITHUB_ACTIONS':'true',
                 'GITHUB_REPOSITORY':'yule4kamamchur-ai/ALFA','GITHUB_REPOSITORY_ID':'1503999681',
                 'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
                 'GITHUB_RUN_ATTEMPT':'1','ALFA_NEW_LEDGER':'false','ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE':'false',
                 'ALFA_RESET_PRIOR_RUNTIME_SHA':'a'*40,'ALFA_PRIMARY_DEPTH_LAST':'true','GITHUB_RUN_ID':'1234',
                 'ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':'disabled','ALFA_CAT_A_RELATIVE_OPPOSED':'false'}
            with patch.dict(os.environ,env),patch('time.time',return_value=NOW/1000), \
                    patch('time.time_ns',return_value=NOW*1000000), \
                    patch.object(http.MarketSession,'__call__',new=lambda session,url,timeout=7.:fixture(url)):
                state=runtime.run_one(root,**runtime._ordinary_atlas_cli(root,False),jit_deals_refresh=True)
            self.assertEqual(state['health']['fresh_quotes'],12)
            self.assertEqual(state['health']['status'],'OK')
            self.assertEqual(len(state['health']['trade_flow_diagnostics']['records']),12)
            self.assertTrue(set(NAMES)<=set(state['universe']['active_symbols']))
            self.assertTrue(set(NAMES)<=set(PROFILES))
            self.assertEqual(state['main_summary']['strategy_comparison']['status'],'PAIRED')
            self.assertIs(sc.INSTRUMENTS,specs)
            with patch('time.time',return_value=(NOW+120000)/1000):
                fallback=runtime.run_one(root,fetcher=stock.fixture)
            self.assertEqual(fallback['health']['fresh_quotes'],12)
            self.assertEqual(fallback['health']['atlas_radar']['shortlist'],[])
            self.assertIs(sc.INSTRUMENTS,specs)
        token=pilot._SCOPE.set({'radar':(),'nominal_ms':NOW})
        try:
            c={'symbol':'ETH_USDT','side':1}
            kept,blocked,_=trend.filter_pool([c],{},NOW,active=True)
            self.assertFalse(kept)
            self.assertEqual(blocked[id(c)],'ATLAS_OUTSIDE_LIQUID_RADAR')
        finally:
            pilot._SCOPE.reset(token)
