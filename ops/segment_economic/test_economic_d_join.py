"""Offline integration: real native A/B/C/D engines; simulated market, provider and issuer only."""
from copy import deepcopy
from contextlib import redirect_stdout,redirect_stderr
from io import StringIO
import json, unittest
from unittest.mock import patch
import economic_d_bridge as D, economic_source as E, economic_archive as A
from test_receiver import Host,Bootstrap,P,verify,build
from test_economic_source import testsources
from test_alfa_private_segment_first import git_oid,encode
from alfa_target10_d_offline import TickerWitness
from alfa_target10_shadow import advance_ledger

class EconomicDJoin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        original=E.capture_one
        def captured(runner,args,kw,ident,**options):
            witness=TickerWitness(kw['fetcher'])
            return original(runner,args,{**kw,'fetcher':witness},ident,typed_fetch=witness,**options)
        with patch.object(E,'capture_one',captured):
            cls.events=testsources()

    def test_three_native_joins_prior_costs_and_source_readback(self):
        original=Bootstrap.__init__
        genesis_time=json.loads(self.events[0][0])['ts']-120000
        def timed(w):
            original(w);s=json.loads(w.source_state);s['updated_ts']=genesis_time
            w.source_state=encode(s);w.source_oid=git_oid(w.source_state)
        with patch.object(Bootstrap,'__init__',timed):
            host=Host()
        for n,(stage,pub,unc,tok) in enumerate(self.events,1):
            g=host.provider();cp,_,_=P.consistent(g,g.s);ct=g.payloads[cp.head];prior=ct['prior']
            src={**unc,'parent':prior['source']};v=E.source_record(stage,pub,src,tok,audited_build=build,attest=verify)
            full=E.advance_abc(prior,expected_prior_sha256=E.digest(E.encoded(prior)),verified_stage=v,source=src)
            row=E.only_safely(v.sealed_bytes);ft,typed=D.feed(row);self.assertTrue(typed)
            base=deepcopy(prior['abc']);frame=row['frame']
            with E.use_reviewed_profile(),redirect_stdout(StringIO()),redirect_stderr(StringIO()):
                advance_ledger(base,[(ft[0][0],*frame)],full['asof_ts'])
            self.assertEqual(E.encoded(full['abc']),E.encoded(base), 'typed inputs must not change baseline A/B/C')
            dm,dc=D.adapt(g,ct,full,v,src,None)
            self.assertTrue(dm['A_labels_before_tick_only'])
            self.assertEqual((dm['status'],dm['ordinal'],dc['ordinal'],dc['d_opening_usdt']),('D_MODEL_EVALUATED',n,n,100))
            self.assertIsNone(dm['settled_cash']);self.assertFalse(dm['actual_execution']);self.assertIsNone(dc['verified_closed_all_costs_usdt'])
            receipt=A.make_receipt(prior,full,v,src,dm);files,next_ct=A.append(ct['private_journal'],full,receipt,dc)
            oid=g.deliver(cp,files,full,v)
            fresh=host.provider('readonly');checkpoint,ordinal,_=P.consistent(fresh,fresh.s)
            self.assertEqual((checkpoint.head,ordinal,fresh.payloads[oid]),(oid,n+1,next_ct))

    def test_changed_native_types_are_not_same_input(self):
        # JSON false and zero, true and one are not interchangeable even when Python loose equality says otherwise.
        for first,second in [(1,True),(0,False),(False,0),(1,1.0)]:
            row={'frame':[{}, {'SOL_USDT':{'bid':first}},{}],'d_typed_inputs':{'SOL_USDT':{'bid':second,'_v164_d_wire_funding':None}}}
            with self.subTest(first=type(first),second=type(second)),self.assertRaises(E.Hold):D.feed(row)
            self.assertIs(type(row['frame'][1]['SOL_USDT']['bid']),type(first))
    def test_missing_wire_stays_unknown_and_does_not_change_source(self):
        row={'frame':[{}, {'SOL_USDT':{'bid':1}},{}], 'd_typed_inputs':None}
        f,typed=D.feed(row)
        self.assertFalse(typed);self.assertEqual(f[0][2],row['frame'][1])
