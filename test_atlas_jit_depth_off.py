"""Generated PAPER fixtures only, no external network or persisted live state."""
from copy import deepcopy
import http.server as local_http
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
import time
import unittest
from unittest.mock import patch

import alfa_jit_depth_refresh as jit
import alfa_market_diagnostics as md
import alfa_primary_depth_gate as dg
import alfa_primary_liquidation as liq
import alfa_public_market_session as http
import alfa_runtime as runtime
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
import test_alfa_runtime as stock


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.fx=stock.TwoRiskSlotsTests(methodName='runTest');self.fx.setUp()
        self.addCleanup(self.fx.doCleanups);self.now=self.fx.NOW
        flags=patch.dict(os.environ,{"ALFA_PAPER_CAT_A_GUARDS":"false","BZU_QUIET_HOURS_ENABLED":"false"})
        flags.start();self.addCleanup(flags.stop)
        self.calls=[]

    def candidate(self,order='MARKET',symbol='LINK_USDT',side=1):
        c=self.fx.floor_candidate(symbol,order=order,side=side)
        c.update(signal_event_key=f'{symbol}:{side}:EVENT:12345',
                 v167_route='SMC_ORDER_BLOCK',model_schema=p.potential_schema('SMC_ORDER_BLOCK','BASE'),
                 alpha_limit_strict=True,limit_ttl_min=15,signal_known_ts=self.now-60000,
                 trigger_tf='M1',quote_ts=self.now-100,quote_valid=True)
        if order=="MARKET":
            bid,ask=(99.99,100.) if side==1 else (100.,100.01)
        else:
            bid,ask=(100.01,100.02) if side==1 else (99.98,99.99)
        c.update(bid=bid,ask=ask,liquidation_mark=liq.capture_mark(dict(symbol=symbol,timestamp=self.now-100,
                  bid1=bid,ask1=ask,fairPrice=(bid+ask)/2),self.now-100))
        c['primary_target_frozen']=[c[k] for k in p.PRIMARY_TARGET_ID_FIELDS]
        return c

    def old(self,c,age=2500):
        return dict(symbol=c['symbol'],depth_ts=self.now-age,depth_received_ts=self.now-100,
                    best_bid=c['bid'],best_ask=c['ask'],depth_layout=dg.REST_DEPTH_LAYOUT,
                    depth_count_imbalance=0.,depth_qty_imbalance=0.,
                    trade_ts=self.now-100,trade_received_ts=self.now-50,trade_count=10,
                    trade_window_ms=1000,trade_imbalance=0.)

    def payload(self,c,ts=None,bid=None,ask=None):
        b=c['bid'] if bid is None else bid;a=c['ask'] if ask is None else ask
        return {"success":True,"data":{"timestamp":self.now+50 if ts is None else ts,
                "asks":[[round(a+i*.01,2),10,5] for i in range(10)],
                "bids":[[round(b-i*.01,2),10,5] for i in range(10)]}}

    def cycle(self,c,payload=None,clock=None):
        def fetch(url, *, timeout):
            self.calls.append(url)
            if isinstance(payload,Exception):raise payload
            return self.payload(c) if payload is None else payload
        stamps=iter((self.now+100,self.now+200,self.now+250)*8)
        return jit.Cycle(fetch,self.now,clock=clock or (lambda:next(stamps)))

    def invoke(self,c,cycle,old=None,clock=None,confirmed=True,book=None):
        b=deepcopy(self.fx.book) if book is None else book
        if confirmed:
            preview=p.size(c,b)
            self.assertTrue(p._primary_funded_preview_money_ok(c,preview),c.get('alpha_execution_reason'))
            cycle.preview_pass(c)
        diag={c['symbol']:{'entry_routes':{}}};reject={}
        with patch.object(sc.time,'time_ns',return_value=(clock or self.now+300)*1_000_000):
            result=p.admit_ranked(sc,b,[c],self.now,diag,{},None,reject,
                primary_depth_required=True,primary_depth_snapshots={c['symbol']:self.old(c) if old is None else old},
                primary_depth_refresh=cycle)
        return result,b,reject

    def test_real_native_market_limit_recheck_t1_and_exact_risk_receipt(self):
        for order in ('MARKET','LIMIT'):
            for side in (1,-1):
                with self.subTest(order=order,side=side):
                    c=self.candidate(order,side=side);cycle=self.cycle(c);self.calls.clear()
                    selected,b,reject=self.invoke(c,cycle)
                    self.assertEqual(len(self.calls),1)
                    self.assertEqual(len(selected),1,(reject,cycle.report(),c.get('alpha_execution_reason')))
                    a=b[p.slot(c['symbol'])+'_active'];self.assertEqual(a['placed_ts'],self.now+250)
                    self.assertEqual(a['processed_until_ts'],self.now+250)
                    self.assertEqual(a['stop_effective_ts'],self.now+250)
                    self.assertEqual(a['sizing']['primary_leverage_witness']['verified_ts'],a['placed_ts'])
                    self.assertTrue(p._valid_primary_leverage_record(a,a['sizing']))
                    self.assertEqual(b['_v168_asof'],self.now)
                    self.assertEqual(b['consumed_signals'][c['signal_id']],a['placed_ts'])
                    self.assertEqual(a['opened_ts'],a['placed_ts'] if order=='MARKET' else None)
                    if order=='LIMIT':self.assertEqual(a['expires_ts'],a['placed_ts']+900000)
                    self.assertEqual(a['primary_depth_admission']['source_kind'],jit.SOURCE)
                    self.assertEqual(a['primary_depth_admission']['age_ms'],250)
                    self.assertEqual(cycle.report()['jit_fresh_pass'],1)
                    self.assertEqual(cycle.report()['jit_records'][0]['after']['receive_to_target_ms'],100)
                    self.assertLessEqual(p.reservations(b,self.now+300)[0],7.5+1e-8)
                    self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],10.)
                    def receipt(active):
                        obs=md.MarketCycle(self.now)
                        obs.target(1,c,{'reference_money_ok':True,'money_ok':True},'ADMITTED',
                                   [{id(c)}]*6,{},[active])
                        return obs.report()['by_raw_and_target_order'][order]['native_selected_receipts']
                    self.assertEqual(receipt(a),{'MARKET_OPEN_CONFIRMED' if order=='MARKET' else 'LIMIT_PLACED_CONFIRMED':1})
                    for field,value in (('age_ms',2001),('checked_ms',self.now-1),('variant_sha256','0'*64),
                                        ('status','UNKNOWN'),('nominal_ms',self.now+1)):
                        bad=deepcopy(a);bad['primary_depth_admission'][field]=value
                        self.assertEqual(receipt(bad),{'UNKNOWN':1})

    def test_zero_get_when_preview_unconfirmed_duplicate_or_original_fresh(self):
        c=self.candidate();cycle=self.cycle(c)
        result,b,reject=self.invoke(c,cycle,confirmed=False)
        self.assertFalse(result);self.assertEqual(self.calls,[])
        c=self.candidate();cycle=self.cycle(c)
        result,b,reject=self.invoke(c,cycle,old=self.old(c,age=1500))
        self.assertTrue(result);self.assertEqual(self.calls,[])
        self.assertEqual(b[p.slot(c['symbol'])+'_active']['placed_ts'],self.now)
        c=self.candidate();cycle=self.cycle(c);book=deepcopy(self.fx.book)
        book['consumed_signals']={c['signal_id']:self.now-500}
        result,b,reject=self.invoke(c,cycle,book=book)
        self.assertFalse(result);self.assertEqual(self.calls,[])

    def test_invalid_future_stale_changed_bbo_and_creation_age_fail_closed(self):
        for scenario in ("future","stale","changed","bad","late"):
            with self.subTest(scenario=scenario):
                c=self.candidate();self.calls.clear()
                payload=self.payload(c)
                if scenario=="future":payload=self.payload(c,ts=self.now+201)
                elif scenario=="stale":payload=self.payload(c,ts=self.now-1801)
                elif scenario=="changed":payload=self.payload(c,bid=c['bid']-.01)
                elif scenario=="bad":payload['data']['bids']=payload['data']['bids'][:-1]
                cycle=self.cycle(c,payload)
                selected,b,reject=self.invoke(c,cycle,clock=self.now+2051 if scenario=="late" else None)
                self.assertFalse(selected);self.assertFalse(p.positions(b))
                self.assertFalse(b.get('consumed_signals'))
                self.assertEqual(len(self.calls),1)
                self.assertEqual(cycle.report()['jit_fresh_pass'],0)

    def test_exact_2000_inclusive_and_single_attempt_per_symbol(self):
        c=self.candidate();cycle=self.cycle(c)
        selected,b,reject=self.invoke(c,cycle,clock=self.now+2050)
        self.assertTrue(selected)
        self.assertEqual(b[p.slot(c['symbol'])+'_active']['primary_depth_admission']['age_ms'],2000)
        x=self.candidate()
        selected,b,reject=self.invoke(x,cycle)
        self.assertFalse(selected)
        self.assertEqual(len(self.calls),1)

    def test_429_stops_second_and_unknown_original_no_request(self):
        c=self.candidate();cycle=self.cycle(c,http.RateLimited('fixture429'))
        self.assertFalse(self.invoke(c,cycle)[0])
        x=self.candidate(symbol='SOL_USDT')
        self.assertFalse(self.invoke(x,cycle)[0])
        self.assertEqual(len(self.calls),1)
        c=self.candidate();cycle=self.cycle(c)
        self.assertFalse(self.invoke(c,cycle,old={})[0])
        self.assertEqual(len(self.calls),1)

    def test_category_a_rejection_and_expired_signal_zero_get(self):
        c=self.candidate();c['v178_context']={'alt_trend_v1':{'h1_side':0,'m15_side':0}}
        cycle=self.cycle(c)
        with patch.dict(os.environ,{'ALFA_PAPER_CAT_A_GUARDS':'true',
                                   'ALFA_CAT_A_MIN_NET_RR':'disabled','ALFA_CAT_A_RELATIVE_OPPOSED':'false'}):
            selected,b,reject=self.invoke(c,cycle)
        self.assertFalse(selected);self.assertIn('CAT_A_HTF_NEUTRAL_BOTH_ZERO',reject.values())
        self.assertEqual(self.calls,[])
        c=self.candidate();cycle=self.cycle(c,clock=lambda:self.now+60001)
        self.assertFalse(self.invoke(c,cycle)[0])
        self.assertEqual(self.calls,[])

    def test_no_second_nominal_admission_after_t1_order(self):
        c=self.candidate(symbol='LINK_USDT');x=self.candidate(symbol='SOL_USDT',side=-1)
        for z,score in ((c,10),(x,1)):
            z.update(stop=z['entry']-z['side']*5,tp=z['entry']+z['side']*14.5,risk=5.,rr=2.9,
                     v167_expected={'expected_usd':score})
            z['primary_target_frozen']=[z[k] for k in p.PRIMARY_TARGET_ID_FIELDS]
        before=deepcopy(self.fx.book)
        original=[deepcopy(c),deepcopy(x)]
        diag={v['symbol']:{'entry_routes':{}} for v in original}
        with patch.object(sc.time,'time_ns',return_value=(self.now+300)*1_000_000):
            ordinary=p.admit_ranked(sc,before,original,self.now,diag,{},None,{},
                primary_depth_required=True,primary_depth_snapshots={v['symbol']:self.old(v,1500) for v in original})
        self.assertEqual(len(ordinary),2)
        book=deepcopy(self.fx.book);cycle=self.cycle(c)
        for z in (c,x):
            self.assertTrue(p._primary_funded_preview_money_ok(z,p.size(z,book)))
            cycle.preview_pass(z)
        diag={v['symbol']:{'entry_routes':{}} for v in (c,x)}
        with patch.object(sc.time,'time_ns',return_value=(self.now+300)*1_000_000):
            selected=p.admit_ranked(sc,book,[c,x],self.now,diag,{},None,{},
                primary_depth_required=True,primary_depth_snapshots={c['symbol']:self.old(c),x['symbol']:self.old(x,1500)},
                primary_depth_refresh=cycle)
        self.assertEqual(selected,[c]);self.assertEqual(len(p.positions(book)),1)
        self.assertEqual(p.positions(book)[0]['placed_ts'],self.now+250)
        self.assertEqual(len(self.calls),1)

    def test_next_cycle_limit_does_not_fill_from_preplacement_minute(self):
        c=self.candidate('LIMIT');cycle=self.cycle(c);selected,b,_=self.invoke(c,cycle)
        self.assertTrue(selected)
        a=b[p.slot(c['symbol'])+'_active']
        self.assertEqual(a['placed_ts'],self.now+250)
        end=self.now+60000
        item={'symbol':c['symbol'],'cluster':'CRYPTO','tick':.01,'price':101.,
              'bid':100.99,'ask':101.,'quote_valid':False,'quote_ts':end,
              'trend_tick_valid':True,
              'candles_1m':[{'t':self.now//1000,'o':100.1,'h':101.,'l':99.9,'c':100.5}],
              'funding_events':[],'funding_history_incomplete':False}
        sc._advance_single_slot(p.slot(c['symbol']),sc._slot_group('CRYPTO'),{'instruments':[item]},b,
                                now_ms=end,advance_only=True,primary_depth_required=True,primary_depth_snapshot=None)
        self.assertEqual(b[p.slot(c['symbol'])+'_active']['phase'],'PENDING_LIMIT')
        self.assertIsNone(b[p.slot(c['symbol'])+'_active']['opened_ts'])

    def test_explicit_existing_paper_entrypoint_no_candidate_same_gets(self):
        # Exact runtime entrypoint, two isolated copies of the same generated
        # ledger. Fake only the public market HTTP body; no real network.
        import shutil
        with TemporaryDirectory() as d,patch.dict(os.environ,{},clear=True):
            a=Path(d)/'a'/'.alfa-state';b=Path(d)/'b'/'.alfa-state'
            a.parent.mkdir();b.parent.mkdir()
            now=self.now-120000
            with patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1_000_000):
                runtime.run_one(a,bootstrap=True,fetcher=stock.fixture)
            shutil.copytree(a,b,symlinks=True)
            off_calls=[];on_calls=[]
            def off_fetch(url,timeout=7.):
                off_calls.append(url);return stock.fixture(url)
            def on_fetch(session,url,timeout=7.):
                on_calls.append(url);return stock.fixture(url)
            now=self.now
            with patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=now*1_000_000):
                baseline=runtime.run_one(a,fetcher=off_fetch)
                with patch.object(http.MarketSession,'__call__',new=on_fetch):
                    explicit=runtime.run_one(b,keep_alive=True,jit_depth=True)
            self.assertEqual(sorted(off_calls),sorted(on_calls))
            self.assertEqual(explicit['main_summary']['admissions'],baseline['main_summary']['admissions'])
            self.assertEqual(explicit['main_summary']['balance_usdt'],baseline['main_summary']['balance_usdt'])
            self.assertEqual(explicit['main_summary']['primary_depth_final_gate']['jit_attempts'],0)
            self.assertIn('market_transport',explicit['health'])
            self.assertNotIn('market_transport',baseline['health'])

    def test_initial_session_429_and_jit_only_entrypoint_fail_closed(self):
        c=self.candidate()
        class StoppedFetcher:
            def can_request(self):return False
            def __call__(self,*args,**kwargs):raise AssertionError('no GET after initial 429')
        cycle=jit.Cycle(StoppedFetcher(),self.now,clock=lambda:self.now+100)
        self.assertFalse(self.invoke(c,cycle)[0])
        self.assertEqual(cycle.report()['jit_attempts'],0)
        with TemporaryDirectory() as d:
            root=Path(d)/'.alfa-state'
            with self.assertRaisesRegex(ValueError,'shared market transport'):
                runtime.run_one(root,jit_depth=True)
            self.assertFalse(root.exists())
            with self.assertRaisesRegex(ValueError,'owned market session'):
                sc.run_cycle(root/'state.json',root/'mem.json',fetcher=stock.fixture,jit_depth=True)
            self.assertFalse(root.exists())

    def test_off_no_diagnostics_change_and_no_extra_get(self):
        c=self.candidate();before=deepcopy(self.fx.book)
        with patch.object(sc.time,'time_ns',return_value=self.now*1_000_000):
            selected=p.admit_ranked(sc,before,[c],self.now,{c['symbol']:{'entry_routes':{}}},{},
               primary_depth_required=True,primary_depth_snapshots={c['symbol']:self.old(c,age=1900)})
        self.assertTrue(selected)
        summary=dg.report([c],selected)
        self.assertNotIn('jit_attempts',summary)
        a=before[p.slot(c['symbol'])+'_active']
        self.assertEqual(a['placed_ts'],self.now);self.assertEqual(a['primary_depth_admission']['source_kind'],dg.SOURCE)
        self.assertEqual(self.calls,[])


class NativeUpdateTests(unittest.TestCase):
    @staticmethod
    def bars(rows):
        return [dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=b.volume) for b in rows]

    @staticmethod
    def old(now,bid,ask):
        return dict(depth_ts=now-2500,depth_received_ts=now-100,best_bid=bid,best_ask=ask,
                    depth_layout=dg.REST_DEPTH_LAYOUT,depth_count_imbalance=0.,depth_qty_imbalance=0.,
                    trade_ts=now-100,trade_received_ts=now-50,trade_count=10,
                    trade_window_ms=1000,trade_imbalance=0.)

    def run_model(self,order,allowed):
        if order=='LIMIT':
            from test_detector_continuation_retest_off import generated_series,synthetic_base,NOW
            now=NOW;series=generated_series();base=synthetic_base();bid,ask=base['bid'],base['ask'];step=.0001
        else:
            from test_market_break_retest import fixture,b,T
            base,m,f,m15,h,now=fixture()
            f[-1]=b(T-300000,99.85,100.55,99.8,100.39,200.)
            m[-3]=b(T-60000,100.1,100.55,99.9,100.39,200.)
            m[-2]=b(T,100.39,100.4,99.99,100.02)
            m[-1]=b(T+60000,100.02,100.16,100.,100.12)
            for i in range(65,80):
                x=h[i];level=97.5+(i-65)*.13
                h[i]=b(x.ts,level,level+.20,level-.1,level+.1)
            h[-7]=b(h[-7].ts,98.5,98.8,97.9,98.55)
            m15[45]=b(m15[45].ts,m15[45].open,105.1,m15[45].low,m15[45].close,100)
            series=(m,f,m15,h)
            bid,ask,step=100.09,100.1,.01
        calls=[];pairs=[];probes=[]
        def fetch(url,*,timeout):
            calls.append((url,timeout))
            return {'data':{'timestamp':now+50,'asks':[[round(ask+i*step,7),10,5] for i in range(10)],
                            'bids':[[round(bid-i*step,7),10,5] for i in range(10)]}}
        with patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=(now+100)*1_000_000):
            runtime._paper_environment()
            os.environ.update(ALFA_PAPER_CAT_A_GUARDS='true',ALFA_MARKET_BREAK_RETEST_ENABLED='true',
                ALFA_LIMIT_CONTINUATION_NATIVE_RETEST_ENABLED='true',BZU_V171_ASSET_DNA='true',
                ALFA_CAT_A_MIN_NET_RR='disabled',ALFA_CAT_A_RELATIVE_OPPOSED='false')
            state=sc.run_scan(fetcher=stock.fixture,now_ms=now,memory={},apply_locks=False,primary_profit=True)
            row=next(x for x in state['instruments'] if x['symbol']=='SUI_USDT')
            inputs=state.pop('_v164_inputs');flow=state.pop('_v164_flow')
            if order=='LIMIT':
                row.update(base)
            row.update(quote_valid=True,analysis_fresh=True,trend_tick_valid=True,quote_ts=now,bid=bid,ask=ask,price=ask,tick=step)
            for key,tf,bars in zip(('candles_1m','candles_5m','candles_15m','_trend_h1','_trend_h4'),('Min1','Min5','Min15','Min60','Hour4'),series):
                rs=self.bars(bars)
                row[key]=rs;row.setdefault('_potential_series',{})[tf]=rs
            if order=='MARKET':
                fx=stock.TwoRiskSlotsTests(methodName='runTest');fx.NOW=now;fx.setUp()
                witness=fx.candidate('SUI_USDT');witness.update(entry=100.1);fx.liquidation_fixture(witness);fx.doCleanups()
                witness['liquidation_mark'].update(bid=bid,ask=ask)
                row.update({k:witness[k] for k in ('contract_spec','liquidation_metadata','liquidation_mark')})
                inputs['SUI_USDT'].update(tick=step,price=ask);inputs['SUI_USDT']['_alpha_candidates']=[]
            else:
                inputs['SUI_USDT']={**deepcopy(row),'_alpha_candidates':[]}
            if allowed:
                row['v178_relative']={'asof':now//900000*900000,'z30':.3,'z60':.4,'z240':.6,'turn':.1}
                if order=='MARKET':
                    state['btc_macro']={'state':'BULLISH','pressure':{'level':1,'pressure_side':1,'z_15m':1.2,'asof_ts':now}}
                    row['relative_alpha']={'available':True,'label':'LEADER'}
            state['instruments']=[row]
            state['health'].update(source='GITHUB_ACTIONS',microstructure_schedule='DEPTH_LAST')
            flow['SUI_USDT']=self.old(now,bid,ask)
            prior_state={'updated_ts':now-120000,'instruments':[],'health':{'status':'OK'}}
            prior_book={}
            prior_summary=p.update(sc,prior_book,prior_state,{},allow_new=False)
            from mexc_profit_main_v1682 import publish
            from ops.alfa_ledger_guard import validate_transition
            prior_memory={'last_run_ts':now-120000,'parallel_v164':{'books':{p.PROFILE:prior_book}}}
            prior_state['parallel_v164']={'accounts':{p.PROFILE:prior_summary}}
            publish(sc,prior_state,prior_memory)
            book=deepcopy(prior_book)
            old_pair=p.paired.register_candidates;old_probe=p.probe_start
            def pair_spy(b,selected,candidates,t):
                candidates=list(candidates);pairs.extend([*selected,*candidates])
                return old_pair(b,selected,iter(candidates),t)
            def probe_spy(b,c,t):
                probes.append(c);return old_probe(b,c,t)
            with patch.object(p.paired,'register_candidates',side_effect=pair_spy),patch.object(p,'probe_start',side_effect=probe_spy):
                out=p.update(sc,book,state,inputs,allow_new=True,flow=flow,jit_depth_fetcher=fetch)
            # Real native public/ledger guard validates the later-dated order
            # without relabeling the nominal generation or account state.
            state['parallel_v164']={'accounts':{p.PROFILE:out}}
            memory={'last_run_ts':now,'parallel_v164':{'books':{p.PROFILE:book}}}
            publish(sc,state,memory)
            validate_transition(prior_state,prior_memory,state,memory)
        if allowed:
            self.assertEqual(calls,[('https://api.mexc.com/api/v1/contract/depth/SUI_USDT?limit=10',2.)],out['decision_audit'])
            self.assertEqual(len(p.positions(book)),1)
            a=p.positions(book)[0];self.assertEqual(a['placed_ts'],now+100);self.assertEqual(a['order_type'],order)
            self.assertEqual(a['primary_depth_admission']['source_kind'],jit.SOURCE)
            self.assertTrue(p._valid_primary_leverage_record(a,a['sizing']))
            self.assertEqual(out['primary_depth_final_gate']['jit_fresh_pass'],1)
            f=out['decision_audit']['market_limit_funnel']['by_raw_and_target_order'][order]
            self.assertGreater(f['funded_preview']['FUNDED_PREVIEW_PASS'],0)
            self.assertEqual(f['native_selected_receipts'],
                             {'MARKET_OPEN_CONFIRMED' if order=='MARKET' else 'LIMIT_PLACED_CONFIRMED':1})
            self.assertFalse(any(jit.refreshed_pass(c) for c in pairs+probes))
            self.assertNotIn(p.adaptive.COHORT,a);self.assertNotIn(p.target10_audit.OBS,a)
        else:
            self.assertEqual(calls,[])
            self.assertEqual(out['primary_depth_final_gate']['jit_attempts'],0)
            self.assertFalse(p.positions(book))
        return out

    def test_full_native_market_and_limit_preview_pressure_category_a_and_final(self):
        for order in ('MARKET','LIMIT'):
            with self.subTest(order=order):
                self.run_model(order,True)
                self.run_model(order,False)


class TransportTests(unittest.TestCase):
    URL="https://api.mexc.com/api/v1/contract/depth/LINK_USDT?limit=10"

    def session(self,factory):
        lock=Lock();n=[0.]
        return http.MarketSession(runtime._market_url,lock,lambda:n[0],lambda v:n.__setitem__(0,v),
                                  connection_factory=factory)

    def test_actual_tls_socket_reuse_and_rate_limit_loopback(self):
        # A new short-lived fixture-only cert, checked by the client. The
        # real HTTPSConnection sends two GETs through one actual TLS socket;
        # api.mexc.com is never contacted. Only route socket creation locally.
        seen=[]
        class Handler(local_http.BaseHTTPRequestHandler):
            protocol_version="HTTP/1.1"
            def do_GET(self):
                seen.append((self.client_address,time.monotonic(),self.path))
                body=json.dumps({"success":True,"data":{"timestamp":time.time_ns()//1_000_000}}).encode()
                self.send_response(200);self.send_header("Content-Length",str(len(body)));self.end_headers()
                self.wfile.write(body)
            def log_message(self,*args):pass
        with TemporaryDirectory() as d:
            cert=Path(d)/"cert.pem";key=Path(d)/"key.pem"
            subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","2",
                "-subj","/CN=api.mexc.com","-addext","subjectAltName=DNS:api.mexc.com",
                "-keyout",str(key),"-out",str(cert)],check=True,capture_output=True)
            server=local_http.ThreadingHTTPServer(("127.0.0.1",0),Handler)
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key)
            server.socket=ctx.wrap_socket(server.socket,server_side=True)
            thread=Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                def factory(timeout):
                    c=http.TimedConnection(timeout)
                    c._context=ssl.create_default_context(cafile=str(cert))
                    c._create_connection=lambda address,timeout,source:socket.create_connection(server.server_address,timeout,source)
                    return c
                with self.session(factory) as s:
                    self.assertTrue(s(self.URL)['success']);self.assertTrue(s(self.URL)['success'])
                    self.assertEqual(len(seen),2)
                    self.assertEqual(seen[0][0],seen[1][0])  # same TCP client port
                    self.assertGreaterEqual(seen[1][1]-seen[0][1],.13)
                    self.assertEqual(s.report()['reused'],1)
                    self.assertTrue(s.report()['rows'][0]['tls_ms']>=0)
                    with self.assertRaises(ValueError):
                        s("https://evil.invalid/api/v1/contract/depth/LINK_USDT?limit=10")
            finally:
                server.shutdown();server.server_close();thread.join()

    def test_429_observed_while_second_worker_waits_in_limiter(self):
        first_sent=Event();second_sleeping=Event();wire=[];errors=[]
        class Sock:
            def settimeout(self,t):pass
        class Connection:
            def __init__(self,t):
                self.sock=None;self.timeout=t;self.tcp_ms=self.tls_ms=1.
            def connect(self):self.sock=Sock()
            def request(self,*a,**kw):wire.append(a);first_sent.set()
            def getresponse(self):
                if not second_sleeping.wait(3):raise RuntimeError('test synchronization')
                return type("Response",(),{"status":429})()
            def close(self):self.sock=None
        with self.session(Connection) as s:
            import threading
            original_sleep=time.sleep
            def sleep(delay):
                if threading.current_thread().name=='queued':
                    second_sleeping.set()
                    # First thread publishes 429 while this thread owns
                    # the shared limiter lock. The queued GET must abort.
                    if not s._stopped.wait(3):raise RuntimeError('429 event not published')
                else:original_sleep(delay)
            def call():
                try:s(self.URL)
                except Exception as exc:errors.append(exc)
            with patch.object(http.time,'sleep',side_effect=sleep):
                a=Thread(target=call,name='first')
                a.start();self.assertTrue(first_sent.wait(3))
                b=Thread(target=call,name='queued')
                b.start();a.join(5);b.join(5)
            self.assertFalse(a.is_alive());self.assertFalse(b.is_alive())
            self.assertEqual(len(wire),1)
            self.assertEqual(len(errors),2)
            self.assertTrue(all(isinstance(e,http.RateLimited) for e in errors))

    def test_targeted_deals_api_429_shared_session_blocks_depth_wire(self):
        wire=[]
        class Sock:
            def settimeout(self,t):pass
        class Response:
            status=200
            length=0
            def read(self,size):return b'{"success":false,"code":429}'
        class Connection:
            def __init__(self,t):self.sock=None;self.timeout=t;self.tcp_ms=self.tls_ms=1.
            def connect(self):self.sock=Sock()
            def request(self,*a,**kw):wire.append(a)
            def getresponse(self):return Response()
            def close(self):self.sock=None
        with self.session(Connection) as session:
            with self.assertRaises(http.RateLimited):
                session.fetch_jit(jit.DEALS_URL+'NEAR_USDT?limit=100',timeout=2.)
            self.assertFalse(session.can_request())
            with self.assertRaises(http.RateLimited):
                session.fetch_jit(jit.URL+'NEAR_USDT?limit=10',timeout=1.)
            report=session.report()
            self.assertEqual(len(wire),1)
            self.assertEqual(report['totals']['JIT']['api_429'],1)
            self.assertEqual(report['totals']['JIT']['wire_sent'],1)
            self.assertEqual(report['totals']['JIT']['cooldown_no_wire'],1)
            self.assertEqual((report['rows'][0]['kind'],report['rows'][0]['symbol']),('deals','NEAR_USDT'))

    def test_http_429_no_retry_or_extra_wire_request(self):
        class Sock:
            def settimeout(self,t):pass
        class Connection:
            def __init__(self,t):
                self.sock=None;self.timeout=t;self.tcp_ms=self.tls_ms=1.
            def connect(self):self.sock=Sock()
            def request(self,*a,**kw):wire.append(a)
            def getresponse(self):
                return type("Response",(),{"status":429})()
            def close(self):self.sock=None
        wire=[]
        with self.session(Connection) as s:
            with self.assertRaises(http.RateLimited):s(self.URL)
            with self.assertRaises(http.RateLimited):s(self.URL)
            self.assertEqual(len(wire),1)
            self.assertEqual(s.report()['rows'][0]['status'],429)
            with self.assertRaises(http.RateLimited):s.fetch_jit(self.URL,timeout=2.)
            r=s.report()
            self.assertEqual(r['totals']['INITIAL']['http_429'],1)
            self.assertEqual(r['totals']['INITIAL']['cooldown_no_wire'],1)
            self.assertEqual(r['totals']['JIT']['cooldown_no_wire'],1)
            self.assertEqual(r['totals']['INITIAL']['wire_sent'],1)
            self.assertEqual(r['totals']['JIT']['wire_sent'],0)
            self.assertEqual(r['observed'],3)


class TradeFlowDiagnosticTests(unittest.TestCase):
    NOW=1800000000000

    def test_collector_classifies_empty_filtered_stale_and_errors_without_raw_rows(self):
        from collections import Counter
        import mexc_microstructure_v164 as m
        symbols=('ORDI_USDT','NEAR_USDT','SOL_USDT','LTC_USDT','LINK_USDT','APT_USDT','SUI_USDT')
        def row(offset,side=1,maker=2,price=12345.6789):
            return dict(t=self.NOW+offset,T=side,M=maker,p=price,v=98765.4321)
        responses={
            'ORDI_USDT':[row(-30001),row(1),row(-100,3),row(-100,maker=1)],
            'NEAR_USDT':[row(-22000)],'SOL_USDT':[row(-100)],
            'LTC_USDT':[row(-100,price='DO_NOT_PUBLISH_RAW')],
            'APT_USDT':[row(-30000)],'SUI_USDT':[],
        }
        def run(sink=None):
            calls=[];lock=Lock()
            def fetch(url):
                with lock:calls.append(url)
                sym=url.split('/')[-1].split('?')[0]
                if sym=='LINK_USDT':raise TimeoutError('DO_NOT_PUBLISH_RAW')
                return {'data':responses[sym]}
            result=m.collect(symbols,'https://fixture.invalid',fetch,clock=lambda:self.NOW,kinds=('deals',),
                             **({'deals_diagnostics':sink} if sink is not None else {}))
            return result,Counter(calls)
        off,calls_off=run();diag={};on,calls_on=run(diag)
        self.assertEqual(off,on); self.assertEqual(calls_off,calls_on);self.assertEqual(sum(calls_on.values()),7)
        report=m.trade_flow_diagnostic_report(symbols,diag,on,self.NOW+9000)
        self.assertEqual(len(report['records']),7)
        records={r['symbol']:r for r in report['records']}
        ord=records['ORDI_USDT'];near=records['NEAR_USDT']
        self.assertEqual(ord['parse_status'],'NO_QUALIFYING_TRADES')
        self.assertEqual((ord['rows_total'],ord['accepted'],ord['filtered_age'],ord['filtered_future'],ord['filtered_side'],ord['filtered_m1']), (4,0,1,1,1,1))
        self.assertEqual(ord['nominal_status'],'NO_QUALIFYING_TRADES')
        self.assertEqual(near['parse_status'],'PARSED');self.assertEqual(near['nominal_status'],'SOURCE_STALE')
        self.assertEqual((near['trade_ts'],near['trade_received_ts'],near['trade_count'],near['trade_window_ms']), (self.NOW-22000,self.NOW,1,0))
        self.assertEqual(records['SOL_USDT']['nominal_status'],'RETAINED')
        self.assertEqual(records['APT_USDT']['accepted'],1);self.assertEqual(records['APT_USDT']['nominal_status'],'SOURCE_STALE')
        self.assertEqual(records['LTC_USDT']['parse_status'],'PARSE_ERROR')
        self.assertEqual(records['LINK_USDT']['parse_status'],'FETCH_ERROR')
        self.assertEqual(records['SUI_USDT']['parse_status'],'NO_QUALIFYING_TRADES')
        serial=json.dumps(report,allow_nan=False)
        for bad in ('12345.6789','98765.4321','DO_NOT_PUBLISH_RAW','trade_imbalance'):
            self.assertNotIn(bad,serial)
        self.assertNotIn('trade_ts',m.fresh(on['NEAR_USDT'],self.NOW+9000))
        # A later collector failure can erase native flow, but must not erase
        # the evidence already obtained (nor recover tape for admission).
        gone=m.trade_flow_diagnostic_report(symbols,diag,{},self.NOW+9000)
        self.assertEqual(gone['records'][1]['nominal_status'],'MISSING_FIELDS')
        self.assertEqual(gone['records'][1]['trade_ts'],self.NOW-22000)

    def test_native_scan_opt_in_only_and_identical_input_rows_requests(self):
        from collections import Counter
        now=self.NOW
        def run(flag):
            calls=[];lock=Lock()
            def fetch(url):
                with lock:calls.append(url)
                return stock.fixture(url)
            with patch.dict(os.environ),patch('time.time',return_value=now/1000),patch('time.time_ns',return_value=(now-1)*1000000):
                runtime._paper_environment();os.environ['ALFA_PRIMARY_DEPTH_LAST']='true'
                kw={} if flag is None else {'trade_flow_diagnostics':flag}
                state=sc.run_scan(fetcher=fetch,now_ms=now,primary_profit=True,apply_locks=False,**kw)
            state['health']['timings']={}
            report=state['health'].pop('trade_flow_diagnostics',None)
            return state,Counter(calls),report
        off,calls,none=run(None)
        for flag in (False,'true',True):
            with self.subTest(flag=flag):
                st,c,report=run(flag)
                self.assertEqual(st,off);self.assertEqual(c,calls)
                if flag is True:
                    self.assertEqual(len(report['records']),7)
                    self.assertTrue(all(r['nominal_status']=='RETAINED' for r in report['records']))
                else:self.assertIsNone(report)
        self.assertIsNone(none)

    def test_jit_invalid_tape_never_requests_and_exact_reason_only_opt_in(self):
        fx=RefreshTests(methodName='runTest');fx.setUp();self.addCleanup(fx.doCleanups)
        reports=[];books=[];rejects=[]
        for flag in (False,True):
            c=fx.candidate('LIMIT',symbol='NEAR_USDT',side=-1);old=fx.old(c)
            for k in list(old):
                if k.startswith('trade_'):del old[k]
            legacy=fx.cycle(c);cy=jit.Cycle(legacy.fetcher,fx.now,clock=legacy.clock,trade_flow_diagnostics=flag)
            selected,b,reject=fx.invoke(c,cy,old=old)
            self.assertFalse(selected);self.assertEqual(fx.calls,[]);self.assertFalse(p.positions(b))
            report=cy.report();self.assertEqual(report['jit_skip_counts'],{'TRADE_FLOW_INVALID':1})
            rec=report['jit_skip_records'][0];detail=rec.pop('trade_flow_preflight',None)
            if flag:
                self.assertEqual(detail['status'],'MISSING_FIELDS')
                self.assertEqual(detail['checked_ms'],fx.now+100)
            else:self.assertIsNone(detail)
            reports.append(report);books.append(b);rejects.append(reject)
        self.assertEqual(reports[0],reports[1]);self.assertEqual(books[0],books[1]);self.assertEqual(sorted(rejects[0].values()),sorted(rejects[1].values()))

    def test_trade_preflight_clock_predicate_boundary_is_not_changed(self):
        import mexc_microstructure_v164 as m
        good=dict(trade_ts=self.NOW-30000,trade_received_ts=self.NOW-100,trade_count=1,trade_window_ms=0,trade_imbalance=.25)
        for change,reason in (({},'VALID'),({'trade_ts':self.NOW-30001},'SOURCE_STALE'),
                ({'trade_received_ts':self.NOW+1},'FUTURE_CLOCK'),({'trade_ts':self.NOW},'CLOCK_ORDER_INVALID'),
                ({'trade_count':0},'COUNT_INVALID'),({'trade_count':True},'COUNT_INVALID'),
                ({'trade_imbalance':float('nan')},'IMBALANCE_INVALID'),({'trade_imbalance':2},'IMBALANCE_INVALID')):
            with self.subTest(reason=reason,change=change):
                snap={**good,**change};detail=m.trade_flow_preflight_diagnostic(snap,self.NOW)
                self.assertEqual(detail['status'],reason)
                self.assertEqual(jit.Cycle._valid_trade(snap,self.NOW),reason=='VALID')
                self.assertNotIn('trade_imbalance',detail)


class TargetedJITDealsTests(unittest.TestCase):
    def setUp(self):
        self.fx=RefreshTests(methodName='runTest');self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        self.now=self.fx.now;self.calls=[]
        flags=patch.dict(os.environ,{'BZU_V176_FLOW':'true','BZU_V176_FLOW_REQUIRED':'false'})
        flags.start();self.addCleanup(flags.stop)

    def tape(self,c,ts=None,side=None,count=1):
        return {'success':True,'data':[dict(t=self.now+150 if ts is None else ts,
            T=(1 if c['side']==1 else 2) if side is None else side,M=2,p=100.,v=1.) for _ in range(count)]}

    def old(self,c,missing=True):
        old=self.fx.old(c)
        if missing:
            for k in list(old):
                if k.startswith('trade_'):old.pop(k)
        return old

    def cycle(self,c,*,enabled=True,tape=None,depth=None,stamps=None,elapsed=None):
        def fetch(url,*,timeout):
            self.calls.append((url,timeout))
            is_tape='/deals/' in url
            if elapsed is not None:elapsed[0]+=elapsed[1] if is_tape else elapsed[2]
            result=(self.tape(c) if tape is None else tape) if is_tape else (self.fx.payload(c,ts=self.now+250) if depth is None else depth)
            if isinstance(result,Exception):raise result
            return result
        clocks=iter(stamps or [self.now+100,self.now+110,self.now+200,self.now+300,self.now+350]*4)
        return jit.Cycle(fetch,self.now,clock=lambda:next(clocks),jit_deals_refresh=enabled,trade_flow_diagnostics=True)

    def test_exact_finalist_refresh_tape_then_depth_and_immutable_receipt(self):
        for order in ('MARKET','LIMIT'):
            for side in (-1,1):
                with self.subTest(order=order,side=side):
                    self.calls.clear();c=self.fx.candidate(order,side=side);old=self.old(c);before=deepcopy(old)
                    off=self.cycle(c,enabled=False)
                    selected,book,rejections=self.fx.invoke(c,off,old=old)
                    self.assertFalse(selected);self.assertEqual(self.calls,[])
                    self.assertEqual(off.report()['jit_skip_counts'],{'TRADE_FLOW_INVALID':1})
                    c=self.fx.candidate(order,side=side);cycle=self.cycle(c)
                    selected,book,rejections=self.fx.invoke(c,cycle,old=old,clock=self.now+400)
                    self.assertEqual(selected,[c],cycle.report())
                    self.assertEqual(old,before)
                    self.assertEqual([url for url,_ in self.calls],
                        [f'https://api.mexc.com/api/v1/contract/deals/{c["symbol"]}?limit=100',
                         f'https://api.mexc.com/api/v1/contract/depth/{c["symbol"]}?limit=10'])
                    self.assertEqual(len(self.calls),2)
                    a=book[p.slot(c['symbol'])+'_active'];w=a['primary_depth_admission'];tape=w['trade_refresh']
                    self.assertEqual(a['placed_ts'],self.now+350)
                    self.assertEqual((tape['source_ts'],tape['receive_ts'],tape['decision_ms'],tape['checked_ms']),
                                     (self.now+150,self.now+200,self.now+350,self.now+400))
                    self.assertEqual(tape['age_ms'],250)
                    self.assertEqual(tape['request_ms'],self.now+110)
                    self.assertEqual(tape['trade_count'],1);self.assertEqual(tape['trade_window_ms'],0)
                    self.assertNotIn('trade_imbalance',json.dumps(tape))
                    self.assertLessEqual(w['age_ms'],2000)
                    self.assertEqual(len(tape['snapshot_sha256']),64)
                    self.assertTrue(p._valid_primary_leverage_record(a,a['sizing']))
                    if order=='LIMIT':self.assertEqual(a['expires_ts'],a['placed_ts']+900000)
                    self.assertLessEqual(p.reservations(book,self.now+400)[0],7.5+1e-8)
                    self.assertGreaterEqual(a['sizing']['v168_net_tp_usd'],10.)
                    self.assertEqual(cycle.report()['jit_deals_attempts'],1)

    def test_valid_existing_tape_no_extra_get_and_no_new_witness(self):
        c=self.fx.candidate();cycle=self.cycle(c,stamps=[self.now+100,self.now+300,self.now+350])
        selected,book,_=self.fx.invoke(c,cycle,old=self.old(c,missing=False),clock=self.now+400)
        self.assertEqual(selected,[c]);self.assertEqual(len(self.calls),1)
        self.assertIn('/depth/',self.calls[0][0])
        self.assertEqual(cycle.report()['jit_deals_attempts'],0)
        self.assertNotIn('trade_refresh',book[p.slot(c['symbol'])+'_active']['primary_depth_admission'])

    def test_nonfinal_original_fresh_bad_quote_and_existing_flow_block_zero_requests(self):
        for case in ('unconfirmed','original_fresh','bad_quote','adverse_old_depth','unsupported'):
            self.calls.clear();c=self.fx.candidate();old=self.old(c);cycle=self.cycle(c)
            confirmed=case!='unconfirmed'
            if case=='original_fresh':old['depth_ts']=self.now-1000
            elif case=='bad_quote':c['quote_ts']=self.now-60001
            elif case=='adverse_old_depth':old['depth_count_imbalance']=-1.
            elif case=='unsupported':c['primary_target_origin']='ALTERNATIVE_EXT'
            if case=='unsupported':
                cycle.preview_pass(c)
                self.assertIsNone(cycle.try_refresh(c,deepcopy(self.fx.fx.book),old,self.now,size_for_time=lambda *a:None))
            else:
                selected,book,_=self.fx.invoke(c,cycle,old=old,confirmed=confirmed)
                if case!='original_fresh':self.assertFalse(selected)
            self.assertEqual(self.calls,[],case)

    def test_deals_failures_no_depth_and_one_symbol_attempt(self):
        c=self.fx.candidate();wrong=self.tape(c);wrong['data'][0]['p']=False
        for tape in ({'success':True,'data':[]},{'data':{}},self.tape(c,ts=self.now-30001),
                     self.tape(c,ts=self.now+1000),wrong,
                     {'success':True,'code':1234,'data':self.tape(c)['data']},
                     {'success':'true','code':0,'data':self.tape(c)['data']},
                     self.tape(c,side=2,count=8),TimeoutError()):
            with self.subTest(tape=tape):
                self.calls.clear();c=self.fx.candidate();cycle=self.cycle(c,tape=tape)
                selected,book,_=self.fx.invoke(c,cycle,old=self.old(c),clock=self.now+400)
                self.assertFalse(selected);self.assertFalse(p.positions(book));self.assertEqual(len(self.calls),1)
                self.assertIn('/deals/',self.calls[0][0])
                again=self.fx.candidate();self.assertFalse(self.fx.invoke(again,cycle,old=self.old(again))[0])
                self.assertEqual(len(self.calls),1)

    def test_429_on_either_leg_and_max_two_candidate_cap(self):
        c=self.fx.candidate()
        for tape,depth in ((http.RateLimited('fixture'),None),({'success':False,'code':429},None),
                            (None,http.RateLimited('fixture'))):
            self.calls.clear();c=self.fx.candidate();cycle=self.cycle(c,tape=tape,depth=depth)
            self.assertFalse(self.fx.invoke(c,cycle,old=self.old(c))[0])
            n=len(self.calls);self.assertEqual(n,2 if depth else 1)
            x=self.fx.candidate(symbol='SOL_USDT');self.assertFalse(self.fx.invoke(x,cycle,old=self.old(x))[0])
            self.assertEqual(len(self.calls),n)
        # A returned API 429 MUST latch even when it arrives after the total
        # timeout. This covers malformed successful envelopes as well as the
        # ordinary transport's typed immediate RateLimited exception.
        self.calls.clear();c=self.fx.candidate();elapsed=[0.,.6,1.5]
        cycle=self.cycle(c,depth={'success':True,'code':'429'},elapsed=elapsed)
        with patch.object(jit.time,'monotonic',side_effect=lambda:elapsed[0]):
            self.assertFalse(self.fx.invoke(c,cycle,old=self.old(c))[0])
            x=self.fx.candidate(symbol='SOL_USDT')
            self.assertFalse(self.fx.invoke(x,cycle,old=self.old(x))[0])
        self.assertEqual(len(self.calls),2)
        self.calls.clear();cycle=self.cycle(c,tape={'success':True,'data':[]})
        for symbol in ('LINK_USDT','SOL_USDT','NEAR_USDT'):
            x=self.fx.candidate(symbol=symbol);self.assertFalse(self.fx.invoke(x,cycle,old=self.old(x))[0])
        self.assertEqual(len(self.calls),2)
        self.assertEqual(cycle.report()['jit_deals_attempts'],2)

    def test_both_gets_share_budget_and_expired_receipts_cannot_create(self):
        for tape_elapsed,depth_elapsed,expected_calls,pass_expected in ((.6,.5,2,True),(2.001,0,1,False),(1.2,.9,2,False)):
            self.calls.clear();c=self.fx.candidate();elapsed=[0.,tape_elapsed,depth_elapsed]
            cycle=self.cycle(c,elapsed=elapsed)
            with patch.object(jit.time,'monotonic',side_effect=lambda:elapsed[0]):
                selected,book,_=self.fx.invoke(c,cycle,old=self.old(c),clock=self.now+400)
            self.assertEqual(bool(selected),pass_expected);self.assertEqual(len(self.calls),expected_calls)
            self.assertEqual(self.calls[0][1],2.)
            if expected_calls==2:self.assertAlmostEqual(self.calls[1][1],2.-tape_elapsed)
        for tape_stamp,final_clock in ((self.now-29649,self.now+400),(self.now+150,self.now+2251)):
            self.calls.clear();c=self.fx.candidate();cycle=self.cycle(c,tape=self.tape(c,ts=tape_stamp))
            selected,book,_=self.fx.invoke(c,cycle,old=self.old(c),clock=final_clock)
            self.assertFalse(selected);self.assertFalse(p.positions(book))

    def test_tape_digest_tamper_and_changed_bbo_fail_closed(self):
        c=self.fx.candidate();cycle=self.cycle(c)
        actual_check=cycle.final_check
        def tamper(c,result,old,actual):
            result.snapshot["trade_imbalance"]=.25
            return actual_check(c,result,old,actual)
        with patch.object(cycle,'final_check',side_effect=tamper):
            selected,book,_=self.fx.invoke(c,cycle,old=self.old(c),clock=self.now+400)
        self.assertFalse(selected);self.assertFalse(p.positions(book));self.assertEqual(len(self.calls),2)
        self.calls.clear();c=self.fx.candidate();cycle=self.cycle(c)
        actual_check=cycle.final_check
        def tamper_depth(c,result,old,actual):
            result.snapshot["depth_count_imbalance"]=-1.
            return actual_check(c,result,old,actual)
        with patch.object(cycle,'final_check',side_effect=tamper_depth):
            selected,book,_=self.fx.invoke(c,cycle,old=self.old(c),clock=self.now+400)
        self.assertFalse(selected);self.assertFalse(p.positions(book));self.assertEqual(len(self.calls),2)
        self.calls.clear();c=self.fx.candidate()
        cycle=self.cycle(c,depth=self.fx.payload(c,ts=self.now+250,bid=c["bid"]-.01))
        selected,book,_=self.fx.invoke(c,cycle,old=self.old(c),clock=self.now+400)
        self.assertFalse(selected);self.assertFalse(p.positions(book));self.assertEqual(len(self.calls),2)
        self.calls.clear();c=self.fx.candidate();depth=self.fx.payload(c,ts=self.now+250);depth.update(code=1234)
        cycle=self.cycle(c,depth=depth)
        selected,book,_=self.fx.invoke(c,cycle,old=self.old(c),clock=self.now+400)
        self.assertFalse(selected);self.assertFalse(p.positions(book));self.assertEqual(len(self.calls),2)
        self.assertEqual(cycle.report()['jit_records'][0]['reason'],'JIT_INVALID_RESPONSE')

    def test_post_hash_actual_creation_recheck_tape_and_depth_ages(self):
        for source,last,expected in ((self.now-29599,self.now+402,'JIT_TRADE_FLOW_STALE'),
                                     (self.now+150,self.now+2251,'ALFA_PRIMARY_DEPTH_STALE_2000')):
            with self.subTest(reason=expected):
                self.calls.clear();c=self.fx.candidate('LIMIT');cycle=self.cycle(c,tape=self.tape(c,ts=source))
                book=deepcopy(self.fx.fx.book);old=self.old(c)
                self.assertTrue(p._primary_funded_preview_money_ok(c,p.size(c,book)))
                cycle.preview_pass(c)
                walls=iter([self.now+400,self.now+400,last])
                with patch.object(sc.time,'time_ns',side_effect=lambda:next(walls,last)*1000000):
                    selected=p.admit_ranked(sc,book,[c],self.now,{c['symbol']:{'entry_routes':{}}},{},None,{},
                        primary_depth_required=True,primary_depth_snapshots={c['symbol']:old},primary_depth_refresh=cycle)
                self.assertFalse(selected);self.assertFalse(p.positions(book));self.assertFalse(book.get('consumed_signals'))
                self.assertEqual(len(self.calls),2)
                rep=cycle.report();record=rep['jit_records'][0]
                self.assertEqual(record['reason'],expected)
                self.assertEqual(record['trade_refresh']['creation_checked_ms'],last)
                self.assertNotEqual(record['trade_refresh']['final_status'],'PASS')
                self.assertEqual(rep['jit_deals_final_pass'],0)

    def test_clock_cross_before_depth_blocks_and_generic_defaults_off(self):
        c=self.fx.candidate();cycle=self.cycle(c,stamps=[self.now+100,self.now+110,self.now+60001])
        selected,book,_=self.fx.invoke(c,cycle,old=self.old(c))
        self.assertFalse(selected);self.assertEqual(len(self.calls),1)
        cycle=jit.Cycle(lambda *a,**k:None,self.now)
        self.assertNotIn('jit_deals_attempts',cycle.report())

if __name__=='__main__':unittest.main()
