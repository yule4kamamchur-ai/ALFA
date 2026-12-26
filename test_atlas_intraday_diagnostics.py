import unittest
from unittest.mock import patch
import atlas_intraday as pilot
import mexc_multi_scanner as sc
from test_atlas_intraday import NOW, fixture

class PassiveAdaptiveDiagnostics(unittest.TestCase):
    def test_pass_reject_and_default_off(self):
        import atlas_intraday_diagnostics as diag
        base, series = fixture()
        spec = sc.instrument_spec('SUI_USDT')
        expected = pilot.detect(base,series,NOW,{},spec)
        self.assertEqual(len(expected),1)
        with diag.capture(False) as off:
            self.assertIsNone(off)
            self.assertEqual(pilot.detect(base,series,NOW,{},spec),expected)
        with diag.capture(True) as observer:
            self.assertEqual(pilot.detect(base,series,NOW,{},spec),expected)
            self.assertEqual(pilot.detect(base,series,NOW,{},spec),expected)
            report=observer.report()
            self.assertEqual(report['by_stage']['DETECTION']['DETECTED'],1)
            self.assertEqual(report['unique_candidate_events'],1)
            self.assertEqual(len(report['records']),2)
            self.assertEqual(report['by_stage']['COMPACT_STOP'],{'SL_LT_008_TECHNICAL':1})
            self.assertNotIn('entry',report['records'][0])
            self.assertNotIn('stop',report['records'][0])
        self.assertIsNone(diag.current())
        with diag.capture(True) as observer:
            self.assertEqual(pilot.detect(dict(base,quote_ts=NOW-1),series,NOW,{},spec),[])
            self.assertEqual(observer.report()['by_stage']['DETECTION']['QUOTE_CLOCK_INVALID'],1)
            self.assertEqual(observer.report()['unique_candidate_events'],0)

    def test_cooling_active_and_observer_failure(self):
        import atlas_intraday_diagnostics as diag
        base, series = fixture()
        spec=sc.instrument_spec('SUI_USDT')
        for occupied,expected in ((False,'COOLDOWN'),(True,'ACTIVE_POSITION')):
            book={'_v167_slots':['x'],'x_history':[dict(symbol='SUI_USDT',side=1,placed_ts=NOW-1)]}
            if occupied:book['x_active']={'phase':'OPEN'}
            scope={'book':book,'issued':{},'counts':{'MARKET':0,'LIMIT':0,'errors':0}}
            token=pilot._SCOPE.set(scope)
            try:
                with diag.capture(True) as observer:
                    self.assertEqual(pilot.nominate(base,series,NOW,{},spec),[])
                    self.assertEqual(observer.report()['by_stage']['NOMINATION'][expected],1)
                    self.assertEqual(scope['issued'],{})
            finally:pilot._SCOPE.reset(token)
        expected=pilot.detect(base,series,NOW,{},spec)
        with diag.capture(True),patch.object(diag.Observer,'record',side_effect=ValueError('observer')):
            self.assertEqual(pilot.detect(base,series,NOW,{},spec),expected)

    def test_bounded_conflicts_no_raw_fields_and_scope_reset(self):
        import atlas_intraday_diagnostics as diag
        with self.assertRaises(ValueError):
            with diag.capture(True) as observer:
                for i in range(diag.MAX_OBSERVATIONS+3):
                    diag.observe('DETECTION','QUOTE_CLOCK_INVALID',{'symbol':'SUI_USDT','secret':'raw'},NOW+i)
                diag.observe('DETECTION','ATR_UNAVAILABLE',{'symbol':'SUI_USDT'},NOW)
                report=observer.report()
                self.assertEqual(report['observations'],diag.MAX_OBSERVATIONS)
                self.assertEqual(report['overflow_observations'],3)
                self.assertEqual(report['conflicting_observations'],1)
                self.assertNotIn('secret',repr(report))
                self.assertNotIn('raw',repr(report))
                self.assertLessEqual(len(report['records']),diag.MAX_RECORDS)
                raise ValueError('scope fixture')
        self.assertIsNone(diag.current())

    def test_true_only_and_legacy_nomination_outside_scope(self):
        import atlas_intraday_diagnostics as diag
        base,series=fixture()
        spec=sc.instrument_spec('SUI_USDT')
        with diag.capture('true') as off:
            self.assertIsNone(off)
        with diag.capture(True) as observer:
            self.assertEqual(pilot.nominate(base,series,NOW,{},spec),[])
            self.assertEqual(observer.report()['observations'],0)
            # Prefix extension never changes the diagnostic or signal.
            expected=pilot.detect(base,series,NOW,{},spec)
            before=observer.report()
            series[0].append(sc.Bar(NOW,100.,1000.,10.,20.,10.))
            self.assertEqual(pilot.detect(base,series,NOW,{},spec),expected)
            self.assertEqual(observer.report(),before)

    def test_h1_gate_and_independent_reasons(self):
        import atlas_intraday_diagnostics as diag
        base,series=fixture()
        c=pilot.detect(base,series,NOW,{},sc.instrument_spec('SUI_USDT'))[0]
        c['v167_route']='SMC_SWEEP_MSS'
        token=pilot._SCOPE.set({'issued':{c['signal_id']:(NOW,pilot.identity(c))}})
        try:
            for h1,sign,reason in ((1,'SAME_SIDE','H1_BLOCKED'),(0,'NEUTRAL','H1_BLOCKED'),(-1,'OPPOSITE','PASS'),(None,'INVALID','H1_BLOCKED')):
                with diag.capture(True) as receipt:
                    verdict=dict(status='OBSERVED',h1_side=h1,relative_conflict=False,m15_side=1)
                    self.assertEqual(pilot.reversal(c,verdict,NOW),reason=='PASS')
                    p=receipt.report()['by_stage']
                    self.assertEqual(p['H1_CONTEXT'],{sign:1})
                    self.assertEqual(p['REVERSAL'],{reason:1})
            for changes,reason in ((dict(status='MISSING'),'CONTEXT_INVALID'),
                                   (dict(relative_conflict=True),'RELATIVE_CONFLICT'),
                                   (dict(m15_side=-1),'M15_BLOCKED')):
                with diag.capture(True) as receipt:
                    v=dict(status='OBSERVED',h1_side=-1,relative_conflict=False,m15_side=1)
                    v.update(changes)
                    self.assertFalse(pilot.reversal(c,v,NOW))
                    self.assertEqual(receipt.report()['by_stage']['REVERSAL'],{reason:1})
        finally:
            pilot._SCOPE.reset(token)

    def test_compact_geometry_is_not_financial_evidence(self):
        import atlas_intraday_diagnostics as diag
        base,series=fixture()
        spec=sc.instrument_spec('SUI_USDT')
        with diag.capture(True) as receipt:
            self.assertEqual(len(pilot.detect(base,series,NOW,{},spec)),1)
            report=receipt.public_report()
            self.assertEqual(report['by_stage']['COMPACT_STOP'],{'SL_LT_008_TECHNICAL':1})
            self.assertEqual(report['compact_stop_economics'],'NOT_EVALUATED_CURRENT_POLICY')
            self.assertNotIn('records',report)

    def test_native_on_report_failures_and_isolation(self):
        import os, json
        from copy import deepcopy
        import alfa_runtime as runtime
        import atlas_intraday_diagnostics as diag
        import test_atlas_intraday as baseline
        import mexc_profit_v168 as engine
        orig=pilot.run
        calls=[]
        def wrapped(update,ordinary,scanner,book,state,*args,**kwargs):
            if not ordinary or kwargs.get('jit_depth_fetcher') is None:
                return orig(update,ordinary,scanner,book,state,*args,**kwargs)
            # Test both flags on identical native state/feeds and equivalent clocks.
            a,b=deepcopy(book),deepcopy(book)
            sa,sb=deepcopy(state),deepcopy(state)
            aa,ab=deepcopy(args),deepcopy(args)
            fetch=kwargs['jit_depth_fetcher']
            rosters=[[],[]]
            def logged(i):
                def call(url,**opts):
                    rosters[i].append((str(url),dict(opts)))
                    return fetch(url,**opts)
                return call
            off=orig(update,ordinary,scanner,a,sa,*aa,**dict(kwargs,jit_depth_fetcher=logged(0),passive_diagnostics=False))
            on=orig(update,ordinary,scanner,b,sb,*ab,**dict(kwargs,jit_depth_fetcher=logged(1),passive_diagnostics=True))
            receipt=on['intraday_pilot'].pop('diagnostics')
            self.assertNotIn('diagnostics',off['intraday_pilot'])
            self.assertEqual(receipt['by_stage']['REVERSAL'],{'PASS':1})
            self.assertEqual(receipt['by_stage']['H1_CONTEXT'],{'OPPOSITE':1})
            self.assertEqual(receipt['by_stage']['NOMINATION'],{'NOMINATED':1})
            self.assertNotIn('records',receipt)
            # Summary is also stored by native engine in last_summary.
            self.assertEqual(json.dumps((a,off),sort_keys=True),json.dumps((b,on),sort_keys=True))
            self.assertEqual(rosters[0],rosters[1])
            for method in ('public_report','__init__'):
                trial=deepcopy(book)
                with patch.object(diag.Observer,method,side_effect=ValueError('observer fixture')):
                    result=orig(update,ordinary,scanner,trial,deepcopy(state),*deepcopy(args),**dict(kwargs,passive_diagnostics=True))
                result['intraday_pilot'].pop('diagnostics')
                self.assertEqual(json.dumps((trial,result),sort_keys=True),json.dumps((a,off),sort_keys=True))
            book.clear();book.update(a)
            calls.append(receipt)
            return off
        with patch.object(pilot,'run',side_effect=wrapped):
            baseline.Pilot(methodName='test_native_paper').test_native_paper()
        self.assertEqual(len(calls),2)
        self.assertIsNone(diag.current())

    def test_nonordinary_never_observes(self):
        import atlas_intraday_diagnostics as diag
        from copy import deepcopy
        seen=[]
        def update(scanner,book,state,*args,**kwargs):
            seen.append(diag.current())
            return {}
        out=pilot.run(update,False,sc,{},dict(updated_ts=NOW),passive_diagnostics=True)
        self.assertEqual(out,{})
        self.assertEqual(seen,[None])
        self.assertIsNone(diag.current())


    def test_ordinary_parallel_wiring_and_legacy_replay(self):
        import os,json
        from copy import deepcopy
        import alfa_runtime as runtime
        import atlas_intraday_diagnostics as diag
        import atlas_comparison as compare
        import mexc_parallel_v164 as parallel
        import test_alfa_runtime as stock
        orig_run=pilot.run
        orig_compare=compare.compare
        with patch.dict(os.environ),patch('time.time',return_value=NOW/1000),patch('time.time_ns',return_value=(NOW+100)*1000000):
            runtime._paper_environment()
            os.environ.update(ALFA_PAPER_CAT_A_GUARDS='true',BZU_V171_ASSET_DNA='true',
                ALFA_CAT_A_MIN_NET_RR='disabled',ALFA_CAT_A_RELATIVE_OPPOSED='false',
                ALFA_ATLAS_NATIVE_ALLOWED='true',GITHUB_REPOSITORY='yule4kamamchur-ai/ALFA',
                GITHUB_REF='refs/heads/main',GITHUB_REF_PROTECTED='true',GITHUB_RUN_ATTEMPT='1')
            state=sc.run_scan(fetcher=stock.fixture,now_ms=NOW,memory={},apply_locks=False,primary_profit=True)
            inputs=state.pop('_v164_inputs');flow=state.pop('_v164_flow')
            state['health'].update(source='GITHUB_ACTIONS',microstructure_schedule='DEPTH_LAST')
            seen=[]
            def check_compare(*args,**kwargs):
                self.assertIsNone(diag.current())
                seen.append(True)
                return orig_compare(*args,**kwargs)
            def off_run(*args,**kwargs):
                self.assertIs(kwargs.pop('passive_diagnostics',None),True)
                return orig_run(*args,passive_diagnostics=False,**kwargs)
            rosters=[[],[]]
            def fetch(i):
                def call(url,**opts):
                    rosters[i].append(str(url))
                    return stock.fixture(url)
                return call
            def run(root,index):
                return parallel.update(sc,root,deepcopy(state),deepcopy(inputs),deepcopy(flow),
                    primary_profit=True,allow_new_primary=True,jit_depth_fetcher=fetch(index),opposing_zone=True)
            a,b={},{}
            with patch.object(pilot,'run',side_effect=off_run),patch.object(compare,'compare',side_effect=check_compare):
                off=run(a,0)
            with patch.object(compare,'compare',side_effect=check_compare):
                on=run(b,1)
            summary=on['accounts']['V168_PROFIT_5_7']
            self.assertEqual(summary['strategy_comparison']['status'],'PAIRED')
            d=summary['intraday_pilot'].pop('diagnostics')
            self.assertEqual(d['status'],'OBSERVED')
            self.assertTrue(d['by_stage']['DETECTION'])
            self.assertEqual(seen,[True,True])
            self.assertEqual(rosters[0],rosters[1])
            self.assertEqual(json.dumps((a,off),sort_keys=True),json.dumps((b,on),sort_keys=True))
            self.assertIsNone(diag.current())
