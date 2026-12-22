import copy,os,unittest
from unittest.mock import patch
from market_wire import Witness,TICKER,SYMS,ranking_lineage
T=1800000000000
def setup(src='A'):
    rows=[dict(symbol=sy,timestamp=T-2,bid1='99',ask1='101',fundingRate='0') for sy in sorted(SYMS)]
    if src=='variants':
        for x in rows:
            if x['symbol']=='LINK_USDT':x.pop('timestamp');x.pop('fundingRate')
            elif x['symbol']=='SOL_USDT':x['timestamp']=T+3002
    return dict(success=True,code=0,data=rows)
def market(resp,**kw):
    cutoff=T+3;inputs={};frame=dict(updated_ts=T+8,scan_started_ts=T-100,health={'run_id':'711','run_attempt':'1','source':'GITHUB_ACTIONS'},instruments=[])
    for x in resp['data']:
        sy=x['symbol']
        stamp=min(x.get('timestamp') or cutoff,cutoff)
        x['_observed_ts']=stamp  # operation performed by the pinned native scanner on THE RETURNED row
        if sy in inputs:continue
        b=dict(symbol=sy,quote_ts=stamp,bid=99.,ask=101.,quote_valid=True)
        frame['instruments'].append(dict(b));inputs[sy]=dict(b,_v164_funding=0. if 'fundingRate' in x else None)
    p=copy.deepcopy(frame);p['alfa_runtime']=dict(mode='PAPER',project='ALFA')
    return [(object(),frame,inputs,{})],p
def trace():
    def row(i,k,sy='LINK_USDT'):
        return dict(id=f'{T+8}:{sy}:{k}:{i}',symbol=sy)
    a=row(1,'raw');b=row(2,'raw','SOL_USDT');c=dict(row(1,'target'),raw_id=a['id'],outcome='ADMITTED')
    d=dict(row(2,'target','SOL_USDT'),raw_id=b['id'],outcome='NOT_SELECTED')
    return dict(asof_ts=T+8,ordinary_run=711,raw_candidates=[a,b],targets=[c,d])
def bound(resp,**kw):
    calls=[]
    def original(url,*a,**kwargs):calls.append(url);return resp
    with patch.dict(os.environ,{'GITHUB_RUN_ID':'711'}):
        w=Witness(original,enabled=True,clock_ms=lambda:T,**kw)
    out=w(TICKER);assert out is resp
    f,p=market(out)
    return w,f,p,calls
class Test(unittest.TestCase):
    def test_1_same_object_scope_no_extra_calls_and_default_off(self):
        body=setup();calls=[];w=Witness(lambda u:(calls.append(u),body)[1])
        self.assertIs(w(TICKER),body);self.assertEqual(set(v['clock_reason'] for v in w.annotate(None,None).values()),{'OFF'})
        self.assertEqual(calls,[TICKER])
        w,f,p,c=bound(setup());before=copy.deepcopy((f[0][1:],p));r=w.annotate(f,p)
        self.assertEqual((f[0][1:],p),before);self.assertEqual(c,[TICKER]);self.assertEqual(len(r),7)
        self.assertTrue(all(x['clock']=='EXCHANGE_CLOCK' and x['funding']=='OBSERVED_TICKER_RATE_ONLY' and x['observed_ticker_rate']==0 and x['settlement']=='UNKNOWN' for x in r.values()))
        self.assertEqual(set(v['clock_reason'] for v in w.annotate(f,p).values()),{'ALREADY_USED'})
    def test_2_missing_and_clamped_wire_clocks_and_missing_funding_not_zero(self):
        w,f,p,c=bound(setup('variants'));r=w.annotate(f,p)
        self.assertEqual(r['LINK_USDT']['clock_reason'],'SCANNER_FALLBACK_NO_EXCHANGE_CLOCK')
        self.assertEqual(r['LINK_USDT']['clock'],'SCANNER_FALLBACK');self.assertEqual(r['LINK_USDT']['funding'],'UNKNOWN')
        self.assertIsNone(r['LINK_USDT']['observed_ticker_rate']);self.assertEqual(r['SOL_USDT']['clock_reason'],'FUTURE_EXCHANGE_CLAMPED');self.assertEqual(r['SOL_USDT']['clock'],'SCANNER_FALLBACK')
        self.assertTrue(all(x['settlement']=='UNKNOWN' and x['execution_size']=='UNKNOWN' for x in r.values()))
    def test_3_identity_bound_no_retries_or_wrong_source(self):
        for change in ['repeat','supplied','bad_price','bad_time','bad_run','duplicate_symbol','wrong_primary']:
            with self.subTest(change=change):
                r=setup()
                if change=='duplicate_symbol':r['data'].append(copy.deepcopy(next(z for z in r['data'] if z['symbol']=='LINK_USDT')))
                if change=='supplied':next(z for z in r['data'] if z['symbol']=='LINK_USDT')['_observed_ts']=T
                w,f,p,c=bound(r)
                if change=='repeat':w(TICKER)
                if change=='bad_price':f[0][2]['LINK_USDT']['bid']=98
                if change=='bad_time':p['scan_started_ts']=T+1
                if change=='bad_run':p['health']['run_id']='712'
                if change=='wrong_primary':p['alfa_runtime']['mode']='REAL'
                a=w.annotate(f,p);self.assertEqual(a['LINK_USDT']['clock'],'UNKNOWN');self.assertEqual(a['LINK_USDT']['funding'],'UNKNOWN')
                self.assertEqual(len(c),2 if change=='repeat' else 1)
    def test_4_exact_join_not_heuristic_never_rejects_native_trade(self):
        d=trace();w,f,p,_=bound(setup('variants'));ann=w.annotate(f,p)
        out=ranking_lineage(d,ann,enabled=True);self.assertIsNone(ranking_lineage(d,ann))
        self.assertEqual(out['unlinked_count'],0);self.assertEqual([x['outcome'] for x in out['pairs']],['ADMITTED','NOT_SELECTED'])
        self.assertTrue(all(x['clock']=='SCANNER_FALLBACK' for x in out['pairs']))
        for rid in (None,d['raw_candidates'][1]['id'],'missing'):
            t=copy.deepcopy(d);t['targets'][0]['raw_id']=rid;b=copy.deepcopy(t)
            o=ranking_lineage(t,ann,enabled=True);self.assertEqual(t,b);self.assertEqual(o['unlinked_count'],1);self.assertEqual(o['pairs'][0]['outcome'],'ADMITTED');self.assertFalse(o['pairs'][0]['raw_final_pair_eligible'])
        other=copy.deepcopy(d);other['ordinary_run']=713
        self.assertEqual(ranking_lineage(other,ann,enabled=True)['pairs'][0]['clock'],'UNKNOWN')
    def test_5_ambiguous_ids_censored_not_empty(self):
        t=trace();t['raw_candidates'].append(t['raw_candidates'][0].copy());self.assertEqual(ranking_lineage(t,{},enabled=True)['unlinked_count'],1)
        t=trace();t['targets'].append(t['targets'][1].copy());self.assertEqual(ranking_lineage(t,{},enabled=True)['unlinked_count'],2)
        self.assertIsNone(ranking_lineage({'asof_ts':T}, {},enabled=True)['pairs']);self.assertEqual(ranking_lineage({'asof_ts':T,'raw_candidates':[],'targets':[]},{},enabled=True)['pairs'],[])
    def test_6_errors_and_forwarding(self):
        class Fail(Exception):pass
        with patch.dict(os.environ,{'GITHUB_RUN_ID':'711'}):
            def fail(url,*a,**kw):raise Fail
            w=Witness(fail,enabled=True)
            with self.assertRaises(Fail):w(TICKER)
        body={'data':'ignored'};args=[]
        w=Witness(lambda *a,**k:(args.append((a,k)),body)[1],enabled=True)
        self.assertIs(w('https://invalid.test/fixture-not-requested',1,limit=3),body)
        self.assertEqual(args,[(('https://invalid.test/fixture-not-requested',1),{'limit':3})]);self.assertEqual(w.calls,0)
if __name__=='__main__':unittest.main()
