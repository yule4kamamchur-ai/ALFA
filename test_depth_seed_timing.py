"""Frozen source-bound parity, no live MEXC calls or state writes."""
import copy
import inspect
import json
import os
import unittest
from collections import Counter
from threading import Lock
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import test_alfa_runtime as stock


def encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()


class ParallelDepthSeedTests(unittest.TestCase):
    NOW=stock.DepthLastScheduleTests.NOW

    def setUp(self):
        import mexc_multi_scanner as sc
        import mexc_parallel_v164 as par
        import mexc_profit_v168 as p
        self.sc,self.par,self.p=sc,par,p
        for item in (patch.dict(os.environ),patch('time.time',return_value=self.NOW/1000),
                     patch('time.time_ns',return_value=(self.NOW-1)*1000000)):
            item.start()
            self.addCleanup(item.stop)
        stock.a._paper_environment()
        os.environ.pop('GITHUB_RUN_ID',None)
        os.environ.pop('ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE',None)
        os.environ['ALFA_PAPER_CAT_A_GUARDS']='true'
        self.profiles=('CONTROL','RETEST_SWING','ALPHA_CROSS_PRIOR','REGIME_ADAPTIVE','REGIME_FLOW',
                       'ST_M15_CONTROL','ST_M15_ADAPTIVE','ST_M15_HYBRID',p.PROFILE)
        helper=stock.TwoRiskSlotsTests()
        helper.p=p
        helper.NOW=self.NOW-60000
        helper.book={'_v168_asof':helper.NOW,'_v167_slots':[p.slot(s) for s in p.universe.ACTIVE_SYMBOLS],
                     'last_run_ts':helper.NOW}
        c=helper.candidate('SOL_USDT',side=1,order='LIMIT')
        c.update(entry=98.,stop=96.,tp=103.8,risk=2.,rr=2.9,spread_cost_rate=0.,price=100.)
        helper.native_target(c)
        helper.put(c,'PENDING_LIMIT')['alpha_limit_strict']=True
        books={name:{'started_ts':self.NOW-120000,'last_run_ts':self.NOW-120000,'cycles':1}
               for name in self.profiles}
        books[p.PROFILE]=helper.book
        self.mem={par.KEY:{'books':books,'last_oi':{'SOL_USDT':[self.NOW-120000,1000]},
                           'latency':{'last_start':self.NOW-120000,'intervals':[120.]},
                           'samples':[],'foreign_metadata':{'keep':[1,2,3]}}}
        self.before=encoded(self.mem[par.KEY])

    def scan(self, engine, prepare=None, *, late=True, fault=None):
        now=self.NOW
        calls=[]
        lock=Lock()
        def fetch(url):
            with lock:
                calls.append(url)
            if '/funding_rate/history' in url:
                sym=parse_qs(urlsplit(url).query)['symbol'][0]
                if fault=='funding' and sym=='LINK_USDT':
                    raise TimeoutError()
                return {'data':{'totalCount':40,'resultList':[
                    {'symbol':sym,'settleTime':now-14400000,'fundingRate':.001},
                    {'symbol':sym,'settleTime':now,'fundingRate':.002},
                    {'symbol':sym,'settleTime':now+1,'fundingRate':.004}]}}
            if fault=='depth' and '/depth/LINK_USDT' in url:
                raise TimeoutError()
            return stock.fixture(url)
        positions=[{'symbol':s,'phase':'OPEN','opened_ts':now-120000,'placed_ts':now-120000,
                    'processed_until_ts':now-60000} for s in stock.SYMBOLS if s!='BTC_USDT']
        kwargs={}
        if prepare is not None:
            def before(key):
                self.assertEqual(key,self.par.KEY)
                self.assertEqual(sum('/funding_rate/history' in v for v in calls),7)
                self.assertFalse(any('/depth/' in v for v in calls))
                calls.append('PREPARE')
                prepare(key)
            kwargs['_before_late_depth']=before
        os.environ['ALFA_PRIMARY_DEPTH_LAST']='true' if late else 'false'
        with patch.object(self.par,'positions',return_value=positions):
            state=engine(fetcher=fetch,now_ms=now,memory=self.mem,apply_locks=False,
                         primary_profit=True,**kwargs)
        return state,calls

    def seed(self):
        return self.sc._ParallelBookSeed(self.mem)

    def test_exact_nine_book_parity_and_request_roster(self):
        from mexc_storage_v17181 import pack_memory
        source=inspect.getsource(self.sc.run_scan)
        signature=', _before_late_depth=None'
        hook='        if _before_late_depth is not None:_before_late_depth(parallel.KEY)\n'
        self.assertEqual(source.count(signature),1)
        self.assertEqual(source.count(hook),1)
        ns=dict(vars(self.sc))
        exec(compile(source.replace(signature,'',1).replace(hook,'',1),
                     '<exact baseline depth seed seam>','exec'),ns)
        old,calls0=self.scan(ns['run_scan'])
        seed=self.seed()
        new,calls1=self.scan(self.sc.run_scan,seed.prepare)
        self.assertEqual(calls1.count('PREPARE'),1)
        self.assertEqual(Counter(calls0),Counter(x for x in calls1 if x!='PREPARE'))
        self.assertEqual(sum('/depth/' in x for x in calls0),7)
        self.assertEqual(encoded(seed.take(self.par.KEY)),self.before)
        for state in (old,new):
            state['health']['timings']={}
        self.assertEqual(encoded(old),encoded(new))
        results=[]
        for state,book in ((old,copy.deepcopy(self.mem[self.par.KEY])),(new,seed.take(self.par.KEY))):
            result=self.par.update(self.sc,book,state,state.pop('_v164_inputs'),state.pop('_v164_flow'),
                                   allow_new=True,primary_profit=True,allow_new_primary=True)
            self.assertEqual(set(result['accounts']),set(self.profiles))
            self.assertTrue(all(v.get('mode')=='PAPER_SEPARATE_ACCOUNT' for v in result['accounts'].values()))
            self.assertIn('admissions',result['accounts'][self.p.PROFILE])
            self.assertGreater(book['books'][self.p.PROFILE]['cycles'],0)
            results.append((encoded(pack_memory({self.par.KEY:book})),encoded(result),encoded(state)))
        self.assertEqual(results[0],results[1])
        self.assertEqual(encoded(self.mem[self.par.KEY]),self.before)

    def test_request_and_collector_failures_preserve_seed(self):
        import mexc_microstructure_v164 as micro
        for fault in ('funding','depth'):
            with self.subTest(fault=fault):
                seed=self.seed()
                state,calls=self.scan(self.sc.run_scan,seed.prepare,fault=fault)
                self.assertEqual(calls.count('PREPARE'),1)
                self.assertEqual(encoded(seed.take(self.par.KEY)),self.before)
                if fault=='funding':
                    self.assertEqual(state['_v164_inputs']['LINK_USDT']['_v164_funding_fields'],
                                     {'funding_data_status':'UNAVAILABLE'})
                else:
                    self.assertEqual(state['_v164_flow']['LINK_USDT']['depth_error'],'TimeoutError')
        actual=micro.collect
        for phase in ('deals','depth'):
            with self.subTest(phase=phase):
                def fail(*args,**kwargs):
                    if kwargs.get('kinds')==(phase,):
                        raise RuntimeError('generated collector failure')
                    return actual(*args,**kwargs)
                seed=self.seed()
                with patch.object(micro,'collect',side_effect=fail):
                    self.scan(self.sc.run_scan,seed.prepare)
                self.assertEqual(seed.attempted,phase=='depth')
                self.assertEqual(encoded(seed.take(self.par.KEY)),self.before)
        self.assertEqual(encoded(self.mem[self.par.KEY]),self.before)

    def test_original_schedule_fallback_and_rollback_independence(self):
        seed=self.seed()
        self.scan(self.sc.run_scan,seed.prepare,late=False)
        self.assertFalse(seed.attempted)
        self.assertEqual(encoded(seed.take(self.par.KEY)),self.before)
        seed=self.seed()
        seed.prepare(self.par.KEY)
        seed.take(self.par.KEY)['foreign_metadata']['keep'].append(4)
        self.assertEqual(encoded(self.mem[self.par.KEY]),self.before)
        # No second copy if prepare already ran; return the same owned copy.
        owned=seed.take(self.par.KEY)
        seed.prepare(self.par.KEY)
        self.assertIs(seed.take(self.par.KEY),owned)

    def test_copy_failure_is_deferred_to_transaction_boundary(self):
        class Bad:
            def __deepcopy__(self,memo):
                raise ValueError('generated copy failure')
        seed=self.sc._ParallelBookSeed({'bad':Bad()})
        seed.prepare('bad')
        self.assertTrue(seed.attempted)
        with self.assertRaisesRegex(ValueError,'generated copy failure'):
            seed.take('bad')
        # Without pre-collector hook, the old late-copy behavior is retained.
        seed=self.sc._ParallelBookSeed({'bad':Bad()})
        with self.assertRaisesRegex(ValueError,'generated copy failure'):
            seed.take('bad')


    def test_advancing_clock_preserves_preexpiry_quote_and_quiet_cutoff(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from hashlib import sha256
        import mexc_lifecycle as lc
        import mexc_lifecycle_v172_carry as carry
        import test_limit_expiry_boundary as boundary
        from mexc_pending_priority import diagnostics_scope
        from alfa_primary_depth_gate import check,STALE
        midnight=int(datetime(2027,1,15,tzinfo=ZoneInfo('Europe/Kyiv')).timestamp()*1000)
        wall=[midnight-100]
        os.environ['ALFA_PRIMARY_DEPTH_LAST']='true'
        seed=self.seed()
        def advance_copy(key):
            seed.prepare(key)
            # Generated wall-time passage across actual Kyiv midnight after
            # ticker collection and before final depth. No now_ms override.
            wall[0]+=250
        with patch('time.time',side_effect=lambda:wall[0]/1000),\
             patch('time.time_ns',side_effect=lambda:wall[0]*1000000),\
             patch.object(self.par,'positions',return_value=[]):
            state=self.sc.run_scan(fetcher=stock.fixture,memory=self.mem,
                                   apply_locks=False,primary_profit=True,
                                   _before_late_depth=advance_copy)
        row=next(r for r in state['instruments'] if r['symbol']=='APT_USDT')
        self.assertEqual(row['quote_ts'],midnight-100)
        self.assertEqual(state['updated_ts'],midnight+150)
        self.assertFalse(self.p.is_quiet_hours(row['quote_ts']))
        self.assertTrue(self.p.is_quiet_hours(state['updated_ts']))
        self.assertEqual(self.p.admit_ranked(self.sc,{},[{'symbol':'APT_USDT'}],
                                            state['updated_ts'],{},{}),[])
        self.assertEqual(encoded(seed.take(self.par.KEY)),self.before)
        snapshot=state['_v164_flow']['APT_USDT']
        candidate=dict(symbol='APT_USDT',signal_event_key='GENERATED_EVENT',signal_id='GENERATED_ID',
                       v167_route='GENERATED',model_schema='GENERATED',side=1,order_type='LIMIT',
                       entry=100.011,stop=98.,tp=106.05)
        self.assertEqual(check(candidate,snapshot,state['updated_ts'],state['updated_ts'])['status'],'PASS')
        self.assertEqual(check(candidate,snapshot,state['updated_ts'],state['updated_ts']+2001)['reason'],STALE)
        # Actual scanner quote timestamp, bid and ask from the generated ticker,
        # no invented M1 range or timestamp. The pre-expiry tick may fill under
        # PR90 despite later processing, while the identical post-expiry quote
        # cannot. Both existing native lifecycle engines keep their cursor.
        for fn in (lc._advance_v1712,carry.advance):
            for post in (False,True):
                order=boundary._order()
                order.update(entry=100.011,stop=98.,initial_stop=98.,tp=106.05,risk=2.011,
                             tick=.001,placed_ts=midnight-900001,processed_until_ts=midnight-60000,
                             expires_ts=midnight-1)
                w=order['sizing']['primary_leverage_witness']
                w.update(verified_ts=order['placed_ts'],candidate={k:order[k] for k in
                         ('symbol','side','order_type','signal_id','signal_event_key','entry','stop','tp')})
                order['sizing']['primary_leverage_witness_sha256']=sha256(json.dumps(
                    w,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
                quote={k:row[k] for k in ('symbol','tick','trend_tick_valid','quote_valid','quote_ts','price','ask','bid')}
                quote['candles_1m']=[]
                if post:
                    quote['quote_ts']=state['updated_ts']
                with diagnostics_scope(False):
                    result=fn(order,quote,state['updated_ts'],round_price=self.sc.round_price)
                if post:
                    self.assertEqual(result['reason'],'LIMIT_EXPIRED')
                    self.assertEqual(result['closed_ts'],midnight-1)
                    self.assertEqual(order['phase'],'PENDING_LIMIT')
                else:
                    self.assertIsNone(result)
                    self.assertEqual(order['phase'],'OPEN')
                    self.assertEqual(order['opened_ts'],row['quote_ts'])
                    self.assertEqual(order['processed_until_ts'],row['quote_ts'])

if __name__=='__main__':
    unittest.main()
