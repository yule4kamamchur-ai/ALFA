"""Detached PB exact count/freshness/native decision fixtures; no network."""
import unittest
from copy import deepcopy
from decimal import Decimal
from unittest.mock import patch
import os

from ops.alfa_mexc_pb_source_off import Source
from alfa_jit_pb_bridge import native_spec_digest
import alfa_jit_pb_bridge as bridge
import alfa_jit_depth_native as native
import mexc_microstructure_v164 as micro
import mexc_signal_gate_v176 as gate
import alfa_primary_depth_gate as final
from test_mexc_pb_source_off import field


def levels(bid,ask,tick,n=10):
    t=Decimal(str(tick));b=Decimal(str(bid));a=Decimal(str(ask))
    return [[str(b-i*t),10000,80+i] for i in range(n)],[[str(a+i*t),10000,80+i] for i in range(n)]


def seed_payload(sym,bid,ask,tick,stamp,n=10):
    b,a=levels(bid,ask,tick,n)
    return {'success':True,'code':0,'data':{'symbol':sym,'timestamp':stamp,'version':1,'bids':b,'asks':a}}


def _item(p,q,n):return field(1,str(p))+field(2,str(q))+field(3,n)


def pb_frame(sym,version,cts,bids=(),asks=(),end=None):
    payload=b''.join(field(1,_item(*x)) for x in asks)+b''.join(field(2,_item(*x)) for x in bids)
    payload+=field(3,version)+field(4,version if end is None else end)+field(6,cts)
    return field(1,sym)+field(2,'push.depth')+field(3,cts+1)+field(2016,payload)


def source_pair(c,seed,actual,*,change_count=81,cts=None):
    sym=c['symbol'];p=seed['payload'];spec=c['contract_spec'];recv=seed['receive_ms']
    s=Source(symbol=sym,generation='fixture-'+sym,tick=str(c['tick']),
        contract_size=str(spec['contractSize']),volume_step=str(spec['volUnit']),
        spec_source=native_spec_digest(c),seed_payload=p,seed_receive_ms=recv)
    stamp=actual-30 if cts is None else cts
    bid=p['data']['bids'][0]
    s.apply_frame(pb_frame(sym,2,stamp,bids=((bid[0],bid[1],change_count),)),
        receive_ms=stamp+10,apply_ms=stamp+11)
    return s,s.observe(decision_ms=actual)


class NativePBBridgeTests(unittest.TestCase):
    def fixture(self,n=10):
        import test_alfa_runtime as fx
        import mexc_profit_v168 as p
        import alfa_primary_liquidation as liq
        import alfa_primary_alt_horizon as h
        from test_native_jit_depth import NOW
        nominal=NOW;actual=NOW+500
        helper=fx.TwoRiskSlotsTests();helper.NOW=nominal;helper.p=p
        book={'_v168_asof':nominal,'_v167_slots':[p.slot(sym) for sym in p.universe.ACTIVE_SYMBOLS]}
        helper.book=book
        candidates=[helper.floor_candidate('LINK_USDT',score=10),helper.second_floor_candidate('SOL_USDT',-1,order='LIMIT',score=8)]
        second=candidates[1];second['contract_spec']['maxLeverage']=10
        fields=second['liquidation_metadata']['fields'];fields['maxLeverage']=10;fields['riskLimitCustom'][0]['maxLeverage']=10
        seeds={};funds={}
        for c in candidates:
            sym=c['symbol']
            c.update(bid=99.99,ask=100.,quote_ts=nominal,signal_known_ts=nominal-1000,
                signal_event_key=sym+':'+str(c['side'])+':PB_MECHANICS:1',funding_rate=0.,
                model_schema=p.schema_for(c['v167_route'],'BASE'),
                liquidation_mark=liq.capture_mark({'symbol':sym,'timestamp':nominal,'bid1':99.99,
                    'ask1':100.,'fairPrice':100.},nominal))
            c['primary_target_frozen']=[c.get(k) for k in h.FIELDS]
            durl=native.ORIGIN+'/api/v1/contract/depth/'+sym+'?limit=10'
            furl=native.ORIGIN+'/api/v1/contract/funding_rate/'+sym
            seeds[sym]={'url':durl,'redirected':False,'attempts':1,'http_status':200,
                'queue_ms':nominal+110,'wire_ms':nominal+120,'receive_ms':nominal+200,'decision_ms':actual,
                'payload':seed_payload(sym,c['bid'],c['ask'],c['tick'],nominal+150,n)}
            funds[sym]={'url':furl,'redirected':False,'attempts':1,'http_status':200,
                'queue_ms':nominal+10,'wire_ms':nominal+20,'receive_ms':nominal+100,
                'payload':{'success':True,'code':0,'data':{'symbol':sym,'fundingRate':0.,
                    'fairPrice':100.,'collectCycle':8,'nextSettleTime':nominal+4*3600000,'timestamp':nominal+50}}}
        transport=native.FrozenFixtureTransport({r['url']:r['payload'] for r in [*seeds.values(),*funds.values()]})
        flow={sym:micro.parse_depth(x['payload'],x['receive_ms']) for sym,x in seeds.items()}
        with patch('time.time_ns',return_value=actual*1000000):
            pairs={c['symbol']:source_pair(c,seeds[c['symbol']],actual) for c in candidates}
        return nominal,actual,book,candidates,seeds,funds,transport,flow,pairs

    def test_exact_counts_and_native_v176_same_formula_distinct_proof(self):
        nominal,actual,book,c,seeds,funds,transport,flow,pairs=self.fixture()
        sym=c[0]['symbol'];source,r=pairs[sym]
        self.assertEqual(r.bid_counts[0],(Decimal(str(c[0]['bid'])),81))
        self.assertEqual(r.bids[0][1],Decimal(10000))
        with patch('time.time_ns',return_value=actual*1000000):
            with bridge.fixture_scope(pairs,seeds,c,tuple(pairs),actual,transport) as scope:
                mixed,raw=scope.project(flow,seeds)
                equivalent=deepcopy(seeds[sym]['payload']);equivalent['data']['timestamp']=r.cts_ms
                equivalent['data']['bids'][0][2]=81
                rest=micro.parse_depth(equivalent,r.receive_ms)
                self.assertEqual({k:v for k,v in mixed[sym].items() if k!='depth_layout'},
                                 {k:v for k,v in rest.items() if k!='depth_layout'})
                self.assertEqual(mixed[sym]['depth_layout'],micro.PB_DEPTH_LAYOUT)
                rb=gate.flow_check(c[0],rest,book);pb=gate.flow_check(c[0],mixed[sym],book)
                self.assertEqual({k:v for k,v in rb.items() if k!='depth_layout'},
                                 {k:v for k,v in pb.items() if k!='depth_layout'})
                self.assertTrue(native._native_depth_flow_receipt_matches(raw[sym],mixed[sym],sym,actual))
                bad=deepcopy(mixed[sym]);bad['depth_qty_imbalance']=.99
                self.assertFalse(native._native_depth_flow_receipt_matches(raw[sym],bad,sym,actual))
                self.assertFalse(gate.flow_check(c[0],bad,book)['ok'])
                self.assertEqual(final.check(c[0],mixed[sym],actual,actual)['status'],'UNKNOWN')
                with bridge.final_source_lock(sym,raw[sym]):
                    witness=final.check(c[0],mixed[sym],actual,actual)
                    self.assertEqual((witness['status'],witness['source_kind'],witness['age_ms']),('PASS','PB_ENGINE_BOOK',30))
                    changed=deepcopy(c[0]);changed['bid']-=changed['tick']
                    self.assertEqual(final.check(changed,mixed[sym],actual,actual)['status'],'UNKNOWN')
                source.apply_frame(pb_frame(sym,3,actual+1),receive_ms=actual+2,apply_ms=actual+3)
                self.assertFalse(native._native_depth_flow_receipt_matches(raw[sym],mixed[sym],sym,actual))
            self.assertFalse(gate.flow_check(c[0],mixed[sym],book)['ok'])
        self.assertEqual(transport.calls,[])

    def test_unknown_full_top10_and_seed_tamper_fail_closed(self):
        _,actual,book,c,seeds,funds,transport,flow,pairs=self.fixture(n=9)
        with patch('time.time_ns',return_value=actual*1000000):
            with self.assertRaisesRegex(ValueError,'PB_FULL_TOP10_UNKNOWN'):
                with bridge.fixture_scope(pairs,seeds,c,tuple(pairs),actual,transport):pass
        _,actual,book,c,seeds,funds,transport,flow,pairs=self.fixture()
        bad=deepcopy(seeds);sym=c[0]['symbol'];bad[sym]['payload']['data']['bids'][0][2]+=1
        with patch('time.time_ns',return_value=actual*1000000):
            with self.assertRaisesRegex(ValueError,'PB_FROZEN_SEED_CUSTODY'):
                with bridge.fixture_scope(pairs,bad,c,tuple(pairs),actual,transport):pass
            cc=deepcopy(c);cc[0]['contract_spec']['volUnit']*=2
            with self.assertRaisesRegex(ValueError,'PB_NATIVE_CONTRACT_CHANGED'):
                with bridge.fixture_scope(pairs,seeds,cc,tuple(pairs),actual,transport):pass

    def test_native_sequential_funded_creation_uses_pb_actual_guard_no_real_admission(self):
        import mexc_profit_v168 as p
        nominal,actual,book,c,seeds,funds,transport,flow,pairs=self.fixture()
        with patch.dict(os.environ,{'BZU_SIDE_HEAT':'true','BZU_SIDE_HEAT_STEPS':'1,0.5'}), \
             patch('time.time_ns',return_value=actual*1000000),patch('time.time',return_value=actual/1000):
            for x in c:x['sizing']=p.size(x,book)
            before=deepcopy((book,c,seeds,funds,flow))
            out=native.run_t1_native_financial_mechanics_fixture(book,c,flow,seeds,funds,actual,
                fixture_transport=transport,pb_sources=pairs)
            self.assertEqual((book,c,seeds,funds,flow),before)
            self.assertEqual(out['status'],'SYNTHETIC_FINANCIAL_MECHANICS_ONLY')
            self.assertIsNone(out['native_admission'])
            self.assertEqual([x['symbol'] for x in out['selected']],['LINK_USDT','SOL_USDT'])
            self.assertEqual(out['receipts'][1]['reservations_before'],out['receipts'][0]['reservations_after'])
            for r in out['receipts']:
                self.assertTrue(r['would_reserve'])
                self.assertEqual(r['native_final_depth_receipt']['source_kind'],'PB_ENGINE_BOOK')
                self.assertEqual(r['native_final_depth_receipt']['checked_ms'],actual)
                self.assertEqual(r['native_final_depth_receipt']['age_ms'],30)
                self.assertEqual(r['boundary']['status'],'DETACHED_NATIVE_WOULD_CREATE')
            self.assertLessEqual(p.reservations(out['book'],actual)[0],15.)
            self.assertLessEqual(p.reservations(out['book'],actual)[2],100.)
            self.assertEqual(transport.calls,[])
            print('NATIVE_PB_T1_SEQUENTIAL_FIXTURE',{'native_clone_would_reserve':len(out['selected']),
                'actual_book_age_ms':30,'source_kind':'PB_ENGINE_BOOK','native_admission':None,
                'actual_market_eligibility':'NOT_EVALUATED','network_requests':0})


class BoundedPBAcquisitionTests(unittest.TestCase):
    def test_initial_minute_margin_and_safe_failure_phase(self):
        import alfa_jit_live_adapter as live
        now=1800000000000
        live.require_initial_minute_slack(now,now+10000)
        with self.assertRaisesRegex(live.Hold,'INSUFFICIENT_INITIAL_MINUTE_SLACK'):
            live.require_initial_minute_slack(now,now+10001)
        with self.assertRaisesRegex(live.Hold,'COMMON_BOUNDARY_ALREADY_MOVED'):
            live.require_initial_minute_slack(now,now+60000)
        calls=[]
        with self.assertRaises(live.ProofFailure) as caught:
            with live.measurement_phase('PREFLIGHT'):
                live.require_initial_minute_slack(now,now+10001)
                calls.append('market')
        self.assertEqual(calls,[])
        self.assertEqual((caught.exception.phase,str(caught.exception)),('PREFLIGHT','INSUFFICIENT_INITIAL_MINUTE_SLACK'))
        with self.assertRaises(live.ProofFailure) as caught:
            with live.measurement_phase('COMMON'):
                raise ValueError('Sealed live common frame crossed closed-bar boundary')
        self.assertEqual((caught.exception.phase,str(caught.exception)),('COMMON','COMMON_CLOSED_BAR_BOUNDARY'))
        with self.assertRaises(live.ProofFailure) as caught:
            with live.measurement_phase('B_PREFLOW'):
                with live.measurement_phase('PB_BOOTSTRAP'):
                    raise ValueError('PRIVATE_PAYLOAD_DATA')
        self.assertEqual((caught.exception.phase,str(caught.exception)),('PB_BOOTSTRAP','UNCLASSIFIED_VALUE_ERROR'))
        self.assertNotIn('PRIVATE_PAYLOAD',str(caught.exception))

    def test_first_common_wire_margin_latches_no_market_after_crossing(self):
        import alfa_jit_live_adapter as live
        import alfa_jit_live_transport as tr
        from test_jit_live_transport_funding import COMMON,Fake
        from types import SimpleNamespace
        now=1800000000000
        for initial,after_pace in ((now+10001,now+10001),(now+10000,now+10001)):
            clock=[initial];f=Fake();pace=[]
            b=tr.Broker._fixture_only([COMMON],lambda:(pace.append(1),clock.__setitem__(0,after_pace)),
                f,lambda:10.,lambda:clock[0])
            # Private deterministic fake only; no live Broker constructor.
            b.fixture_only=False
            policy=SimpleNamespace(checkpoint_ms=now)
            scope=live.CommonScope(policy,SimpleNamespace(cut_ms=now),b,b.bind('COMMON'))
            pt=live._POLICY_SCOPE.set(policy);ct=live._COMMON_SCOPE.set(scope)
            try:
                with patch.object(live,'_verified',return_value=True),patch('time.time_ns',side_effect=lambda:clock[0]*1000000):
                    with self.assertRaisesRegex(tr.Hold,'INSUFFICIENT_INITIAL_MINUTE_SLACK'):
                        b.fetch('COMMON',COMMON)
                    with self.assertRaisesRegex(tr.Hold,'STOPPED_INSUFFICIENT_INITIAL_MINUTE_SLACK'):
                        b.fetch('COMMON',COMMON)
            finally:
                live._COMMON_SCOPE.reset(ct);live._POLICY_SCOPE.reset(pt)
            self.assertEqual(f.calls,[])
            self.assertEqual(len(pace),0 if initial>now+10000 else 1)

    def test_subscribe_buffer_before_one_seed_preserves_actual_receive(self):
        from alfa_jit_live_transport import _BufferedPBStream
        from test_native_jit_depth import NOW
        nominal=NOW;actual=NOW+500;sym='SOL_USDT'
        c={'symbol':sym,'tick':.01,'contract_spec':{'contractSize':1.,'volUnit':1.,'minVol':1.}}
        seed={'payload':seed_payload(sym,99.99,100.,.01,nominal+150),'wire_ms':nominal+120,'receive_ms':nominal+200}
        seed['payload']['data']['version']=2
        stream=_BufferedPBStream(sym,c,100.)
        # Actual buffered frames arrived before HTTP seed completion; only
        # complete old version is discarded, later exact version retained.
        stream._consume(pb_frame(sym,2,nominal+151),nominal+160)
        stream._consume(pb_frame(sym,3,nominal+161,bids=(('99.99','10000',82),)),nominal+170)
        with patch('alfa_jit_live_transport._wall',return_value=nominal+210):
            stream.attach(seed)
        self.assertEqual(stream.source._book.version,3)
        self.assertEqual(stream.source._book.last.receive_ms,nominal+170)
        self.assertEqual(stream.source._book.bid_counts[Decimal('99.99')],82)
        with patch('alfa_jit_live_transport._wall',return_value=nominal+230):
            stream._consume(pb_frame(sym,4,nominal+220,bids=(('99.99','10000',83),)),nominal+225)
        r=stream.source.observe(decision_ms=actual)
        self.assertEqual((r.seed_version,r.seed_receive_ms,r.version,r.receive_ms,r.bid_counts[0][1]),
            (2,nominal+200,4,nominal+225,83))
        self.assertEqual(stream.buffer_bytes,0)
        with patch('alfa_jit_live_transport._wall',return_value=actual+1):
            with self.assertRaisesRegex(ValueError,'SYSTEM_CLOCK_REGRESSION'):
                stream._consume(pb_frame(sym,5,nominal+190),nominal+195)
        self.assertTrue(stream.source._book.dead)

    def test_stale_full_initializer_requires_new_exact_engine_book(self):
        from alfa_jit_live_transport import _BufferedPBStream,_pb_seed,_depth
        from test_native_jit_depth import NOW
        sym='SOL_USDT';c={'symbol':sym,'tick':.01,'contract_spec':{'contractSize':1.,'volUnit':1.,'minVol':1.}}
        seed={'url':_pb_seed(sym),'payload':seed_payload(sym,99.99,100.,.01,NOW-3500,n=1000),
            'wire_ms':NOW+120,'receive_ms':NOW+200}
        seed['payload']['data']['version']=2
        # The original small REST seed cannot relax its freshness threshold.
        small=deepcopy(seed);small['url']=_depth(sym)
        with patch('alfa_jit_live_transport._wall',return_value=NOW+210):
            with self.assertRaisesRegex(ValueError,'SEED_CLOCK'):_BufferedPBStream(sym,c,100.).attach(small)
        stream=_BufferedPBStream(sym,c,100.)
        stream._consume(pb_frame(sym,2,NOW-3400),NOW+160)
        stream._consume(pb_frame(sym,3,NOW+161,bids=(('99.99','10000',82),)),NOW+170)
        with patch('alfa_jit_live_transport._wall',return_value=NOW+210):stream.attach(seed)
        with self.assertRaisesRegex(ValueError,'NO_POSTSEED_ENGINE_BOOK'):
            stream.source.observe(decision_ms=NOW+211)
        with patch('alfa_jit_live_transport._wall',return_value=NOW+230):
            stream._consume(pb_frame(sym,4,NOW+220,bids=(('99.99','10000',83),)),NOW+225)
        r=stream.source.observe(decision_ms=NOW+240)
        self.assertEqual((r.seed_version,r.version,r.receive_ms,r.cts_ms),(2,4,NOW+225,NOW+220))
        self.assertEqual(len(r.bids),1000)
        self.assertEqual(r.bid_counts[0][1],83)
        with self.assertRaisesRegex(ValueError,'RECEIPT_NOT_CURRENT'):
            stream.source.require_current(r,decision_ms=NOW+2221)
        # No missing version, malformed lattice/count, or unknown top ten.
        for reason,mutate in (
            ('SEED_FULL_TOP10_UNKNOWN',lambda p:p['data'].__setitem__('asks',p['data']['asks'][:9])),
            ('BAD_LEVEL',lambda p:p['data']['bids'][0].__setitem__(2,0)),
            ('SEED_CLOCK',lambda p:p['data'].__setitem__('timestamp',NOW+201))):
            bad=deepcopy(seed);mutate(bad['payload'])
            with patch('alfa_jit_live_transport._wall',return_value=NOW+210):
                with self.assertRaisesRegex(ValueError,reason):_BufferedPBStream(sym,c,100.).attach(bad)
        gap=_BufferedPBStream(sym,c,100.);gap._consume(pb_frame(sym,4,NOW+161),NOW+170)
        with patch('alfa_jit_live_transport._wall',return_value=NOW+210):
            with self.assertRaisesRegex(ValueError,'VERSION_GAP_OR_CLOCK'):gap.attach(seed)
        self.assertIsNone(gap.source)
        stale=_BufferedPBStream(sym,c,100.)
        with patch('alfa_jit_live_transport._wall',return_value=NOW+210):stale.attach(seed)
        with patch('alfa_jit_live_transport._wall',return_value=NOW+230):
            stale._consume(pb_frame(sym,3,NOW-3000),NOW+225)
        with self.assertRaisesRegex(ValueError,'STALE'):stale.source.observe(decision_ms=NOW+240)
        unknown=_BufferedPBStream(sym,c,100.)
        with patch('alfa_jit_live_transport._wall',return_value=NOW+210):unknown.attach(seed)
        # Missing CTS, no invented engine clock.
        missing=field(1,sym)+field(2,'push.depth')+field(3,NOW+221)+field(2016,field(3,3)+field(4,3))
        with patch('alfa_jit_live_transport._wall',return_value=NOW+230):
            with self.assertRaisesRegex(ValueError,'CLOCK_VERSION'):unknown._consume(missing,NOW+225)
        self.assertTrue(unknown.source._book.dead)

    def test_overlap_or_duplicate_after_seed_fails_no_rebase(self):
        from alfa_jit_live_transport import _BufferedPBStream,Hold
        from test_native_jit_depth import NOW
        sym='SOL_USDT';c={'symbol':sym,'tick':.01,'contract_spec':{'contractSize':1.,'volUnit':1.,'minVol':1.}}
        seed={'payload':seed_payload(sym,99.99,100.,.01,NOW+150),'wire_ms':NOW+120,'receive_ms':NOW+200}
        seed['payload']['data']['version']=2
        for frames in ((pb_frame(sym,2,NOW+160,end=3),),
                       (pb_frame(sym,3,NOW+160),pb_frame(sym,3,NOW+161))):
            stream=_BufferedPBStream(sym,c,100.)
            for i,frame in enumerate(frames):stream._consume(frame,NOW+170+i)
            with patch('alfa_jit_live_transport._wall',return_value=NOW+210):
                with self.assertRaisesRegex(Hold,'PB_SEED_OVERLAP_OR_DUPLICATE'):stream.attach(seed)
            self.assertIsNone(stream.source)

    def test_sealed_broker_seed_guard_before_and_after_existing_limiter(self):
        import alfa_jit_live_transport as tr
        from test_jit_live_transport_funding import TransportTests,T,LTC,SOL
        from types import SimpleNamespace
        case=TransportTests()
        def ready():
            b,f,pace=case.setup_broker()
            for sym in sorted(tr.SYMBOLS-{LTC,SOL}):b.fetch('B',tr._depth(sym))
            for sym in (LTC,SOL):b.fetch('B',tr._funding(sym))
            cap=object.__new__(tr.PBArmCapture);cap.broker=b;cap.priority=(LTC,SOL);cap.closed=False;cap.failure=None;cap.started={LTC,SOL};cap.send_latch=tr._AtomicSendLatch()
            cap.scope=SimpleNamespace(nominal_ms=T);cap.deadline=11.
            cap.streams={sym:SimpleNamespace(error=None,closing=False,source=None,
                thread=SimpleNamespace(is_alive=lambda:True)) for sym in cap.priority}
            return b,f,cap
        b,f,cap=ready();before=len(f.calls)
        f.override[tr._pb_seed(LTC)]=seed_payload(LTC,42,43,.01,T-3500,n=1000)
        with patch('alfa_jit_live_transport._wall',return_value=T),patch('time.monotonic',return_value=10.):
            b.fetch('B',tr._pb_seed(LTC),pb_guard=cap)
            with self.assertRaisesRegex(tr.Hold,'DUPLICATE_ATTEMPT'):b.fetch('B',tr._pb_seed(LTC),pb_guard=cap)
        self.assertEqual(len(f.calls),before+1)
        self.assertEqual(b.receipt('B',tr._pb_seed(LTC))['source_ms'],T-3500)
        with self.assertRaisesRegex(tr.Hold,'DUPLICATE_ATTEMPT'):b.fetch('B',tr._depth(LTC))
        b,f,cap=ready()
        with self.assertRaisesRegex(tr.Hold,'PB_INITIALIZER_GUARD_SCOPE'):b.fetch('B',tr._pb_seed(LTC))
        with self.assertRaisesRegex(tr.Hold,'OUT_OF_SCOPE'):b.fetch('A',tr._pb_seed(LTC))
        f.override[tr._pb_seed(LTC)]={'success':False,'code':429}
        with patch('alfa_jit_live_transport._wall',return_value=T),patch('time.monotonic',return_value=10.):
            with self.assertRaisesRegex(tr.Hold,'API_429'):b.fetch('B',tr._pb_seed(LTC),pb_guard=cap)
            with self.assertRaisesRegex(tr.Hold,'STOPPED_API_429'):b.fetch('B',tr._pb_seed(SOL),pb_guard=cap)
        self.assertGreaterEqual(b.cooldown_until,25.)
        b,f,cap=ready();before=len(f.calls);clock=[10.]
        b.pace=lambda:clock.__setitem__(0,12.)
        with patch('alfa_jit_live_transport._wall',return_value=T),patch('time.monotonic',side_effect=lambda:clock[0]):
            with self.assertRaisesRegex(tr.Hold,'PB_GLOBAL_SOURCE_STOP'):b.fetch('B',tr._pb_seed(LTC),pb_guard=cap)
        self.assertEqual(len(f.calls),before)
        self.assertNotIn(('B',tr._pb_seed(LTC)),b.ledger)
        # An error on the first stream must stop even the other symbol's
        # otherwise valid seed before existing limiter or physical wire.
        b,f,cap=ready();before=len(f.calls);cap.streams[LTC].error='WS_CLOSED'
        with patch('alfa_jit_live_transport._wall',return_value=T),patch('time.monotonic',return_value=10.):
            with self.assertRaisesRegex(tr.Hold,'PB_GLOBAL_SOURCE_STOP'):b.fetch('B',tr._pb_seed(SOL),pb_guard=cap)
        self.assertEqual(len(f.calls),before)
        self.assertNotIn(('B',tr._pb_seed(SOL)),b.ledger)

    def test_actual_send_latch_race_no_queued_send_after_failure(self):
        from alfa_jit_live_transport import _AtomicSendLatch,Hold
        from threading import Thread,Event
        latch=_AtomicSendLatch();entered=Event();release=Event();reported=Event();latched=Event()
        sent=Event();response=Event();trace=[];errors=[]
        def check():
            if reported.is_set():raise Hold('SOURCE_FAILED_BEFORE_SEND')
        def first_write():
            trace.append('wire1');entered.set()
            if not release.wait(2):raise RuntimeError('fixture send timeout')
        def first():
            latch.invoke(check,first_write);sent.set()
            # Simulated in-flight response outside the atomic send lock.
            response.wait(2)
        def failure():
            reported.set();latch.stop('WS_FAILED');latched.set()
        def queued():
            try:latch.invoke(check,lambda:trace.append('wire2'))
            except Hold as exc:errors.append(str(exc))
        one=Thread(target=first);one.start();self.assertTrue(entered.wait(2))
        fail=Thread(target=failure);fail.start();self.assertTrue(reported.wait(2))
        two=Thread(target=queued);two.start()
        self.assertFalse(latched.wait(.05))
        release.set();self.assertTrue(sent.wait(2));self.assertTrue(latched.wait(2))
        # The already-authorized first response remains in flight, not under
        # the latch; the second actual application send never occurs.
        two.join(2);self.assertFalse(two.is_alive());self.assertTrue(one.is_alive())
        self.assertEqual(trace,['wire1']);self.assertEqual(len(errors),1)
        response.set();one.join(2);fail.join(2)
        self.assertFalse(one.is_alive());self.assertFalse(fail.is_alive())
        with self.assertRaisesRegex(Hold,'PB_ATOMIC_SEND_STOP'):
            latch.invoke(lambda:None,lambda:trace.append('wire3'))
        self.assertEqual(trace,['wire1'])

    def test_process_deadline_alarm_fences_and_restores(self):
        import signal
        from alfa_jit_live_transport import _pb_process_alarm,Hold
        old=object()
        with patch('signal.getitimer',return_value=(0.0,0.0)),patch('signal.signal',return_value=old) as handler, \
             patch('signal.setitimer') as timer,patch('time.monotonic',return_value=10.):
            with self.assertRaisesRegex(Hold,'PB_PROCESS_DEADLINE'):
                with _pb_process_alarm(13.) as disarm:
                    handler.call_args_list[0].args[1](None,None)
            self.assertEqual(timer.call_args_list[0].args,(signal.ITIMER_REAL,3.))
            self.assertEqual(timer.call_args_list[-1].args,(signal.ITIMER_REAL,0))
            self.assertEqual(handler.call_args_list[-1].args,(signal.SIGALRM,old))
        with patch('signal.getitimer',return_value=(1.0,0.0)):
            with self.assertRaisesRegex(Hold,'PB_PROCESS_DEADLINE_SCOPE'):
                with _pb_process_alarm(13.):pass

    def test_seed_budget_order_and_hard_live_release_off(self):
        from alfa_jit_live_transport import PBArmCapture,capture_pb_priority_arm,Hold
        from types import SimpleNamespace
        # Explicit fixture only: exercise actual bounded orchestration, never
        # instantiate a real socket or live broker.
        calls=[];priority=('LINK_USDT','SOL_USDT')
        class Stream:
            def __init__(self,sym):
                self.sym=sym;self.error=None;self.closing=False;self.thread=SimpleNamespace(is_alive=lambda:True)
            def start(self):calls.append(('subscribe',self.sym))
            def attach(self,seed):calls.append(('attach',self.sym))
            def wait_ready(self):calls.append(('ready',self.sym))
        class Broker:
            stop=None
            def fetch(self,arm,url,timeout,**kwargs):calls.append(('seed',url.split('/')[-1].split('?')[0]))
            def receipt(self,arm,url):return {}
        cap=object.__new__(PBArmCapture);cap.priority=priority;cap.scope=SimpleNamespace(nominal_ms=1800000000000)
        cap.broker=Broker();cap.streams={sym:Stream(sym) for sym in priority};cap.seed_count=0;cap.deadline=10.
        cap.closed=False;cap.failure=None;cap.started=set();
        from alfa_jit_live_transport import _AtomicSendLatch
        cap.send_latch=_AtomicSendLatch()
        with patch('alfa_jit_live_transport._wall',return_value=1800000000100),patch('time.monotonic',return_value=0.):
            cap.collect()
        self.assertEqual(calls,[('subscribe','LINK_USDT'),('subscribe','SOL_USDT'),
            ('seed','LINK_USDT'),('attach','LINK_USDT'),('seed','SOL_USDT'),('attach','SOL_USDT'),
            ('ready','LINK_USDT'),('ready','SOL_USDT')])
        self.assertEqual(cap.seed_count,2)
        calls.clear();cap.started=set();cap.seed_count=0
        class FailedStream(Stream):
            def start(self):
                super().start();self.error='WS_CLOSED'
        cap.streams={priority[0]:FailedStream(priority[0]),priority[1]:Stream(priority[1])}
        with patch('alfa_jit_live_transport._wall',return_value=1800000000100),patch('time.monotonic',return_value=0.):
            with self.assertRaisesRegex(Hold,'PB_GLOBAL_SOURCE_STOP'):cap.collect()
        self.assertEqual(calls,[('subscribe','LINK_USDT')])
        self.assertEqual(cap.seed_count,0)
        with self.assertRaisesRegex(Hold,'PB_LIVE_SOURCE_RELEASE_MISSING'):
            with capture_pb_priority_arm(None,None,None,()):pass

if __name__=='__main__':unittest.main()

