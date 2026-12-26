"""Generated counterfactual TTL checks: no market I/O or production state."""
from copy import deepcopy
from types import SimpleNamespace
import os
import unittest
from unittest.mock import patch

import mexc_alpha_audit_v160 as audit
import mexc_execution_shadow_v162 as shadow
import mexc_paired_entry_v178 as paired

M=60000
NOW=1800000000000


def candidate(order='LIMIT',side=1,ttl=45):
    return dict(symbol='LINK_USDT',side=side,order_type=order,entry=100.,
        stop=100.-2.*side,tp=100.+4.*side,risk=2.,tick=1.,
        family='BREAKOUT_RETEST',trigger_tf='M5',regime='TREND',
        status='READY',valid=True,rejection_codes=[],signal_id='fixture-signal',
        signal_event_key='fixture-event',signal_known_ts=NOW-300000,
        decision_ts=NOW,rank_score=10.,fee_rate=0.,slippage_rate=0.,spread_cost_rate=0.,
        limit_ttl_min=ttl,v167_route='SMC_ORDER_BLOCK',v178_origin={'level':100.,'tf':'M5'},
        v178_context={'htf_state':'TREND','relative':'ALIGNED'},
        _v178_pair_sizing={'contracts':1,'contract_size':1.})


def bars(side):
    def row(i,o,h,l,c):
        if side==-1:o,h,l,c=200-o,200-l,200-h,200-c
        return SimpleNamespace(ts=NOW+i*M,open=o,high=h,low=l,close=c)
    return [row(i,100.2,101.,100.1,100.5) for i in range(15)]+[
        row(15,100.2,100.6,98.9,99.6),row(16,100.2,104.1,100.1,103.)]


class ResearchTTL15Off(unittest.TestCase):
    def test_static_label_cap_expiry_before_late_tick_penetration(self):
        for side in (1,-1):
            with self.subTest(side=side):
                c=candidate(side=side);before=deepcopy(c);rows=bars(side)
                ordinary=audit.label(c,rows,0,NOW+17*M)
                self.assertEqual(ordinary,audit.label(c,rows,0,NOW+17*M,max_ttl_min=None))
                self.assertEqual(ordinary['opened_ts'],NOW+16*M)
                self.assertEqual(ordinary['reason'],'TARGET')
                cap=audit.label(c,rows,0,NOW+17*M,max_ttl_min=15)
                self.assertEqual((cap['filled'],cap['reason'],cap['closed_ts'],cap['net_r']),
                    (False,'UNFILLED',NOW+15*M,0.))
                self.assertEqual(cap['effective_limit_ttl_min'],15)
                self.assertEqual(c,before)

    def test_shadow_arm_cap_no_extension_and_market_unchanged(self):
        for side in (1,-1):
            with self.subTest(side=side):
                c=candidate(side=side);before=deepcopy(c)
                ordinary=shadow.arm(c,c['symbol'],NOW)
                self.assertEqual(ordinary,shadow.arm(c,c['symbol'],NOW,max_ttl_min=None))
                self.assertEqual(ordinary['expires_ts'],NOW+45*M)
                cap=shadow.arm(c,c['symbol'],NOW,max_ttl_min=15)
                self.assertEqual((cap['expires_ts'],cap['limit_ttl_min']), (NOW+15*M,15))
                data=[(b.ts,b.open,b.high,b.low,b.close) for b in bars(side)]
                result=shadow.advance_arm(cap,data,NOW+17*M)
                self.assertEqual((result['filled'],result['reason'],result['closed_ts']),
                                 (False,'UNFILLED',NOW+15*M))
                self.assertEqual(c,before)
                short_ttl=candidate(side=side,ttl=8)
                self.assertEqual(shadow.arm(short_ttl,c['symbol'],NOW,max_ttl_min=15)['expires_ts'],NOW+8*M)
                self.assertEqual(audit.label(short_ttl,bars(side),0,NOW+17*M,max_ttl_min=15)['closed_ts'],NOW+8*M)
                market=candidate('MARKET',side)
                self.assertEqual(shadow.arm(market,c['symbol'],NOW),shadow.arm(market,c['symbol'],NOW,max_ttl_min=15))
                self.assertEqual(audit.label(market,bars(side),0,NOW+17*M),audit.label(market,bars(side),0,NOW+17*M,max_ttl_min=15))

    def test_pair_cap_only_detached_limit_arms_and_no_geometry_change(self):
        for order in ('MARKET','LIMIT'):
            for side in (1,-1):
                with self.subTest(order=order,side=side),patch.dict(os.environ,{'BZU_V179_SETUP_OPTIMIZER':'true'}):
                    c=candidate(order,side);before=deepcopy(c);ordinary={};off={};cap={}
                    self.assertTrue(paired.register(ordinary,c,NOW))
                    self.assertTrue(paired.register(off,c,NOW,max_ttl_min=None))
                    self.assertEqual(ordinary,off)
                    self.assertTrue(paired.register(cap,c,NOW,max_ttl_min=15))
                    self.assertEqual(cap[paired.DETACHED_TTL_KEY],15)
                    p0=next(iter(ordinary[paired.KEY]['active'].values()))
                    p1=next(iter(cap[paired.KEY]['active'].values()))
                    self.assertEqual(p1['research_ttl_cap_min'],15)
                    self.assertEqual(set(p0['arms']),{'A','B','C'})
                    for key in p0['arms']:
                        a0,a1=p0['arms'][key],p1['arms'][key]
                        self.assertEqual(a0['expires_ts'],NOW+45*M)
                        expected=NOW+(45 if (key=='A' and order=='MARKET') else 15)*M
                        self.assertEqual(a1['expires_ts'],expected)
                        self.assertEqual({k:v for k,v in a0.items() if k!='expires_ts'},
                                         {k:v for k,v in a1.items() if k!='expires_ts'})
                    self.assertEqual(c,before)
                    with self.assertRaises(ValueError):paired.register(cap,c,NOW,max_ttl_min=None)
                    with self.assertRaises(ValueError):paired.register(ordinary,c,NOW,max_ttl_min=15)
                    self.assertEqual(ordinary,off)

    def test_pair_wait_arms_expire_before_sixteenth_minute(self):
        for side in (1,-1):
            with self.subTest(side=side),patch.dict(os.environ,{'BZU_V179_SETUP_OPTIMIZER':'true'}):
                c=candidate(side=side);ordinary={};cap={}
                self.assertTrue(paired.register(ordinary,c,NOW))
                self.assertTrue(paired.register(cap,c,NOW,max_ttl_min=15))
                p0=next(iter(ordinary[paired.KEY]['active'].values()))
                p1=next(iter(cap[paired.KEY]['active'].values()))
                item={'candles_1m':[{'t':b.ts//1000,'o':b.open,'h':b.high,'l':b.low,'c':b.close}
                                    for b in bars(side)],'quote_valid':False}
                for p in (p0,p1):
                    paired._wait(p['arms']['B'],item,NOW+16*M)
                    paired.opt.advance_wait(p['arms']['C'],item,NOW+16*M)
                for key in ('B','C'):
                    arm=p1['arms'][key]
                    self.assertEqual((arm.get('status'),arm.get('end_ts'),arm['opened_ts']),
                                     ('expired',NOW+15*M,None))
                    self.assertNotEqual(p0['arms'][key].get('end_ts'),NOW+15*M)

    def test_pair_refuses_selected_active_or_primary_book_without_writes(self):
        c=candidate();active={'symbol':'LINK_USDT','phase':'PENDING_LIMIT','expires_ts':NOW+900000}
        for book,source,arg in [({},'SELECTED',None),({},'INDEPENDENT',active),
                                ({'_v168_asof':NOW},'INDEPENDENT',None)]:
            before=deepcopy((book,active,c))
            with self.assertRaises(ValueError):
                paired.register(book,c,NOW,source,active=arg,max_ttl_min=15)
            self.assertEqual((book,active,c),before)

    def test_cap_strict_type_and_exact_15(self):
        c=candidate()
        for invalid in (True,False,15.,'15',14,16,0):
            with self.subTest(invalid=invalid):
                book={}
                with self.assertRaises(ValueError):audit.label(c,bars(1),0,NOW+17*M,max_ttl_min=invalid)
                with self.assertRaises(ValueError):shadow.arm(c,c['symbol'],NOW,max_ttl_min=invalid)
                with self.assertRaises(ValueError):paired.register(book,c,NOW,max_ttl_min=invalid)
                self.assertEqual(book,{})

    def test_restored_marker_cannot_relabel_legacy_active_or_results(self):
        c=candidate();next_c=dict(c,signal_event_key='fixture-next',symbol='APT_USDT')
        ordinary={};capped={}
        with patch.dict(os.environ,{'BZU_V179_SETUP_OPTIMIZER':'true'}):
            self.assertTrue(paired.register(ordinary,c,NOW))
            self.assertTrue(paired.register(capped,c,NOW,max_ttl_min=15))
        legacy=next(iter(ordinary[paired.KEY]['active'].values()))
        valid=next(iter(capped[paired.KEY]['active'].values()))
        def completed(p):
            result=deepcopy(p)
            result.update(end_ts=NOW+15*M)
            result['arms']={k:dict(status='expired',net_r=0.,end_ts=NOW+15*M)
                            for k in p['arms']}
            return result
        cases=[]
        legacy_active=deepcopy(ordinary);legacy_active[paired.DETACHED_TTL_KEY]=15
        cases.append(legacy_active)
        wrong_expiry=deepcopy(capped);next(iter(wrong_expiry[paired.KEY]['active'].values()))['arms']['B']['expires_ts']=NOW+45*M
        cases.append(wrong_expiry)
        for row in (completed(legacy),dict(completed(valid),research_ttl_cap_min=15.),
                    dict(completed(valid),source='SELECTED')):
            restored=deepcopy(capped);restored[paired.KEY]['active'].clear()
            restored[paired.KEY]['results'].append(row);cases.append(restored)
        for book in cases:
            before=deepcopy(book)
            with self.assertRaises(ValueError):paired.register(book,next_c,NOW+20*M,max_ttl_min=15)
            with self.assertRaises(ValueError):paired.advance(None,book,{},NOW+20*M)
            with self.assertRaises(ValueError):paired.summary(book)
            with self.assertRaises(ValueError):paired.positions(book)
            with self.assertRaises(ValueError):paired.register_candidates(book,[],[],NOW+20*M)
            self.assertEqual(book,before)
        restored=deepcopy(capped);restored[paired.KEY]['active'].clear()
        restored[paired.KEY]['results'].append(completed(valid))
        self.assertEqual(paired.summary(restored)['window_pairs'],1)
        self.assertTrue(paired.register(restored,next_c,NOW+20*M,max_ttl_min=15))
        pair=next(iter(restored[paired.KEY]['active'].values()))
        self.assertEqual(pair['recommendation']['n'],1)
