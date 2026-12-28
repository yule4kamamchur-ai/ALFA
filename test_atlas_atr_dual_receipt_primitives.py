"""Offline evidence for future single-observation ATR pair. No admission authority.

These prove transport-source re-derivation, not actual alternate order creation.
The native transaction still needs an independently audited integration.
"""
from copy import deepcopy
from unittest import TestCase

import alfa_depth_fallback as fb
import alfa_jit_depth_refresh as jit
import alfa_limit_tape_absence as absence
import atlas_requote as rq
import mexc_profit_v168 as p
import test_atlas_jit_depth_off as fixtures
from test_atlas_limit_sparse_tape import NOW, raw_tape


class DualSourceProof(TestCase):
    def setUp(self):
        self.fx = fixtures.RefreshTests(methodName='runTest')
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.fx.now = self.fx.fx.NOW = NOW

    def pair(self, side, order):
        c = self.fx.candidate(order, side=side)
        a = deepcopy(c)
        # Fixture only; not a live structural alternate candidate.
        a['stop'] = round(c['stop'] - side*.01, 2)
        a['risk'] = abs(a['entry']-a['stop'])
        a['primary_target_frozen'] = [a[k] for k in p.PRIMARY_TARGET_ID_FIELDS]
        return c, a

    def test_same_sparse_raw_independently_parsed_with_distinct_candidate_proofs(self):
        for side in (1,-1):
            c, a = self.pair(side,'LIMIT')
            payload, diagnostic = raw_tape(), {}
            tape = jit._parse_jit_tape(payload,NOW+300,diagnostic)
            base = absence.parse(c,payload,tape,diagnostic,NOW,NOW+1,NOW+300)
            alt = absence.parse(a,payload,tape,diagnostic,NOW,NOW+1,NOW+300)
            self.assertIsNotNone(base)
            self.assertIsNotNone(alt)
            self.assertNotEqual(base.variant,alt.variant)
            self.assertNotEqual(base.raw_sha256,alt.raw_sha256)
            self.assertTrue(base.valid_at(c,NOW+310))
            self.assertTrue(alt.valid_at(a,NOW+310))
            self.assertFalse(base.valid_at(a,NOW+310))
            self.assertFalse(alt.valid_at(c,NOW+310))
            keys=('nominal','requested','received','raw_source','rows','aged','m1')
            self.assertEqual([getattr(base,k) for k in keys],[getattr(alt,k) for k in keys])
        self.assertEqual(self.fx.calls,[])

    def test_same_pr150_source_independently_issues_distinct_fallback_receipts(self):
        for side in (1,-1):
            for order in ('MARKET','LIMIT'):
                c,a = self.pair(side,order)
                decision, source, receive = NOW+300, NOW+300-2500, NOW+200
                snap=jit.micro.parse_depth(self.fx.payload(c,ts=source),receive)
                snap['symbol']=c['symbol']
                ticker=dict(timestamp=NOW+250,symbol=c['symbol'],bid1=c['bid'],ask1=c['ask'],
                            lastPrice=c['bid'],fairPrice=(c['bid']+c['ask'])/2)
                base,alt = rq._geometry(c,snap,ticker,decision),rq._geometry(a,snap,ticker,decision)
                digest=jit._depth_snapshot_hash(c['symbol'],snap)
                def receipt(t0,t1):
                    return fb.Receipt(jit.ordinary.variant_id(t1),jit.ordinary.variant_id(t0),source,
                                      receive,decision,t1['quote_ts'],digest,jit.ordinary._hash(t1['liquidation_mark']))
                x,y=receipt(c,base),receipt(a,alt)
                def valid(candidate,r):
                    return fb.receipt_valid(candidate,r.as_dict(),decision,source=source,
                                            receive=receive,decision=decision,digest=digest)
                self.assertNotEqual(x.variant,y.variant)
                self.assertNotEqual(x.original_variant,y.original_variant)
                self.assertTrue(valid(base,x));self.assertTrue(valid(alt,y))
                self.assertFalse(valid(base,y));self.assertFalse(valid(alt,x))
        self.assertEqual(self.fx.calls,[])


    def test_real_cycle_single_get_pair_reproof_both_tape_types(self):
        from unittest.mock import patch
        import os
        import atlas_intraday as pilot
        import alfa_alt_trend_pilot as trend
        import alfa_h1_atr_dual as dual
        from alfa_alt_trend_research import trend_verdict,STEP
        from test_alfa_alt_trend_pilot import frame,candidate as trend_candidate
        for side in (1,-1):
            for sparse in (False,True):
                c,a=self.pair(side,'LIMIT')
                f=frame(side,side);f['asof']=NOW//STEP*STEP
                ctx=trend_candidate(sym=c['symbol'],side=side,f=f,z60=side,z240=side)['v178_context']
                ctx['residual']['asof']=f['asof']
                ctx['alt_trend_v1']=trend_verdict(f,side,ctx,NOW)
                c['v178_context']=deepcopy(ctx);a['v178_context']=deepcopy(ctx)
                book=deepcopy(self.fx.fx.book);book['_v168_asof']=NOW
                payload=raw_tape() if sparse else {'success':True,'data':[dict(t=NOW+50,T=1 if side==1 else 2,M=2,p=100.,v=1.)]}
                depth=self.fx.payload(c,ts=NOW+50)
                calls=[]
                class Session:
                    def can_request(self):return True
                    def fetch_jit(self,url,**kw):
                        if 'authorize' in kw and not kw['authorize']():raise PermissionError()
                        calls.append(url)
                        return payload if '/deals/' in url else depth
                    fetch_jit_scoped=fetch_jit
                scope=dict(book=book,nominal_ms=NOW,coexistence=True,exclusive=False,
                           issued={},radar=(),two_phase=True,sparse_limit_tape=True)
                token=pilot._SCOPE.set(scope)
                try:
                    with patch.dict(os.environ,{'BZU_V176_FLOW_REQUIRED':'true'}):
                        kept,_,_=trend.filter_pool([c,a],{c['symbol']:f},NOW,active=True)
                        self.assertEqual(kept,[c,a])
                        for x in kept:
                            trend.annotate_pass(x,NOW)
                            x['sizing']=p.size(x,book)
                            self.assertTrue(p._primary_funded_preview_money_ok(x,x['sizing']))
                        cyc=jit.Cycle(rq.Capture(Session()),NOW,clock=lambda:NOW+300,
                                two_phase=True,phase2_authority=pilot.phase_two_authorized)
                        cyc.preview_pass(c);cyc.preview_pass(a)
                        pair=dual.pair(cyc,c,a)
                        self.assertIsNotNone(pair)
                        def resize(x,t):
                            return p.size(deepcopy(x),dict(book,_v168_asof=t),primary_final=True)
                        base=cyc.try_refresh(c,book,{},NOW,size_for_time=resize)
                        self.assertTrue(base.ready,base.row)
                        c['sizing']=base.sizing
                        before=deepcopy((c,base.row,book))
                        self.assertIsNone(dual.derive_standard(pair,base,book,size_for_time=lambda *_:None))
                        self.assertEqual((c,base.row,book),before)
                        alternate=dual.derive_standard(pair,base,book,size_for_time=resize)
                        self.assertIsNotNone(alternate)
                        a['sizing']=alternate.sizing
                        with patch('time.time_ns',return_value=(NOW+310)*1000000):
                            w=cyc.final_check(c,base,None,NOW+310)
                            wa=cyc.final_check(a,alternate,None,NOW+310)
                            self.assertEqual(w['status'],'PASS')
                            self.assertEqual(wa['status'],'PASS')
                            self.assertNotEqual(w['variant_sha256'],wa['variant_sha256'])
                            self.assertEqual(w['snapshot_sha256'],wa['snapshot_sha256'])
                            self.assertIsNone(cyc.creation_recheck(c,base,w,NOW+310))
                            self.assertIsNone(cyc.creation_recheck(a,alternate,wa,NOW+310))
                        self.assertEqual(len(calls),2)
                        self.assertEqual(len(cyc._rows),1)
                        self.assertEqual(book,before[2])
                finally:pilot._SCOPE.reset(token)

    def test_one_native_commit_standard_sparse_and_exact_baseline_fallback(self):
        from unittest.mock import patch
        from contextlib import nullcontext
        import os
        import atlas_intraday as pilot
        import alfa_alt_trend_pilot as trend
        import alfa_h1_atr_dual as dual
        import mexc_multi_scanner as scanner
        from alfa_alt_trend_research import trend_verdict,STEP
        from test_alfa_alt_trend_pilot import frame,candidate as trend_candidate
        def execute(side,sparse,off=False,fail=False,pr150=False,order='LIMIT',moved=False,late=False,low_headroom=False,late_accept=None):
            c,a=self.pair(side,order)
            f=frame(side,side);f['asof']=NOW//STEP*STEP
            ctx=trend_candidate(sym=c['symbol'],side=side,f=f,z60=side,z240=side)['v178_context']
            ctx['residual']['asof']=f['asof']
            ctx['alt_trend_v1']=trend_verdict(f,side,ctx,NOW)
            c['v178_context']=deepcopy(ctx);a['v178_context']=deepcopy(ctx)
            book=deepcopy(self.fx.fx.book);book['_v168_asof']=NOW
            payload=raw_tape() if sparse else {'success':True,'data':[dict(t=NOW+50,T=1 if side==1 else 2,M=2,p=100.,v=1.)]}
            delta=side*.01 if moved else 0.
            bid,ask=round(c['bid']+delta,2),round(c['ask']+delta,2)
            depth=self.fx.payload(c,ts=NOW+310-(1900 if low_headroom else 2700) if (pr150 or low_headroom) else NOW+50,bid=bid,ask=ask)
            ticker=dict(timestamp=NOW+250,symbol=c['symbol'],bid1=bid,ask1=ask,lastPrice=bid,fairPrice=(bid+ask)/2)
            calls=[]
            class Session:
                def can_request(self):return True
                def fetch_jit(self,url,**kw):
                    if 'authorize' in kw and not kw['authorize']():raise PermissionError()
                    calls.append(url)
                    if 'ticker' in url:return {'success':True,'data':[ticker]}
                    return payload if '/deals/' in url else depth
                fetch_jit_scoped=fetch_jit
            scope=dict(book=book,nominal_ms=NOW,coexistence=True,exclusive=False,
                       issued={},radar=(),two_phase=True,sparse_limit_tape=True)
            token=pilot._SCOPE.set(scope)
            try:
                with patch.dict(os.environ,{'BZU_V176_FLOW_REQUIRED':'true'}):
                    self.assertEqual(trend.filter_pool([c,a],{c['symbol']:f},NOW,active=True)[0],[c,a])
                    for x in (c,a):
                        trend.annotate_pass(x,NOW);x['sizing']=p.size(x,book)
                    wall=[NOW+310]
                    cyc=jit.Cycle(rq.Capture(Session()),NOW,clock=lambda:wall[0],
                            two_phase=True,phase2_authority=pilot.phase_two_authorized,depth_fallback=pr150)
                    cyc.preview_pass(c);cyc.preview_pass(a)
                    pair=dual.pair(cyc,c,a)
                    self.assertIsNotNone(pair)
                    diag={c['symbol']:{'entry_routes':{}}};reject={}
                    if late:
                        real=dual.derive
                        def delay(*args,**kw):
                            r=real(*args,**kw)
                            wall[0]=NOW+2051
                            return r
                        hook=patch.object(dual,'derive',side_effect=delay)
                    elif late_accept is not None:
                        real=dual.accept
                        def after_accept(*args,**kw):
                            r=real(*args,**kw)
                            wall[0]=NOW+50+late_accept
                            return r
                        hook=patch.object(dual,'accept',side_effect=after_accept)
                    else:hook=patch.object(dual,'derive',return_value=None) if fail else nullcontext()
                    with patch('time.time_ns',side_effect=lambda:wall[0]*1000000),hook:
                        selected=p.admit_ranked(scanner,book,[c],NOW,diag,{},None,reject,
                            primary_depth_required=True,primary_depth_snapshots={c['symbol']:{}},
                            primary_depth_refresh=cyc,primary_atr_pairs=None if off else {id(c):pair})
                    if late or late_accept==2001:
                        self.assertFalse(selected)
                        self.assertFalse(p.positions(book))
                        self.assertFalse(book.get('consumed_signals'))
                        self.assertEqual(len(calls),2)
                        self.assertIn('ALFA_PRIMARY_DEPTH_STALE_2000',reject.values())
                        return deepcopy(book)
                    self.assertEqual(len(selected),1,(cyc.report(),reject))
                    expected=c if off or fail or low_headroom else a
                    self.assertIs(selected[0],expected)
                    pos,=p.positions(book)
                    self.assertEqual(pos['stop'],expected['stop'])
                    self.assertEqual(pos['primary_depth_admission']['variant_sha256'],jit.ordinary.variant_id(expected))
                    self.assertEqual(pos['sizing']['primary_leverage_witness']['verified_ts'],pos['placed_ts'])
                    self.assertTrue(p._valid_primary_leverage_record(pos,pos['sizing']))
                    self.assertEqual(pos['expires_ts']-pos['placed_ts'],900000)
                    if pr150:
                        self.assertEqual(pos['primary_depth_admission']['depth_policy_tag'],
                            'DEPTH_FALLBACK_LIMIT_3500' if order=='LIMIT' else 'DEPTH_FALLBACK_MARKET_3000')
                    self.assertEqual(book['admissions'],1)
                    self.assertEqual(len(book['consumed_signals']),2)
                    self.assertEqual(len(calls),3 if pr150 else 2)
                    self.assertEqual(len(cyc._rows),1)
                    if sparse:self.assertEqual(pos[absence.KEY]['variant_sha256'],jit.ordinary.variant_id(expected))
                    return deepcopy(book)
            finally:pilot._SCOPE.reset(token)
        for side in (1,-1):
            for sparse in (False,True):
                execute(side,sparse)
                self.assertEqual(execute(side,sparse,off=True),execute(side,sparse,fail=True))
                execute(side,sparse,pr150=True,moved=True)
                self.assertEqual(execute(side,sparse,off=True,pr150=True,moved=True),
                                 execute(side,sparse,fail=True,pr150=True,moved=True))
            execute(side,False,low_headroom=True)
            execute(side,False,late=True)
            execute(side,False,late_accept=2000)
            execute(side,False,late_accept=2001)
            execute(side,True,late_accept=2000)
            execute(side,True,late_accept=2001)
            execute(side,False,pr150=True,order='MARKET',moved=True)
            self.assertEqual(execute(side,False,off=True,pr150=True,order='MARKET',moved=True),
                             execute(side,False,fail=True,pr150=True,order='MARKET',moved=True))
