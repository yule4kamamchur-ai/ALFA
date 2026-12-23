import os
from copy import deepcopy
from datetime import datetime,timezone
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch
from research.st_m15_confirm_observer import *

class TestM1ObserverIntegration(TestCase):
    @patch.dict(os.environ, {}, clear=False)
    def test_two_scenario_groups(self):
        D=int(datetime(2026,12,23,5,30,1,tzinfo=timezone.utc).timestamp()*1000)
        S=(D//MINUTE+1)*MINUTE; E=S+MINUTE
        i="isolated-test-instance"
        p=dict(v167_route="ST_M15_CONTROL",order_type="MARKET",side=1,v178_context={"local_side":-1},
               signal_event_key="APT:1:EVENT:1",signal_id="A1",symbol="APT_USDT",entry=10.,stop=9.,tp=13.,sizing={"contracts":2})
        a=dict(phase="OPEN",opened_ts=D,signal_event_key=p["signal_event_key"],signal_id=p["signal_id"],
               symbol=p["symbol"],side=1,initial_stop=9.,tp=13.,sizing={"contracts":2})
        def cycle(cp,ts,sel,data,receipts=None):
            with capture_private(i,cp,receipts=receipts) as stage:
                observe_after_native_admit({"updated_ts":ts},data,sel,ts)
            return stage
        before=deepcopy((p,a))
        # Test 1: OFF, ON, actual admission, exact first-bar freeze, unavailable inputs UNKNOWN, retry event dedup.
        os.environ.pop(FLAG,None); cp=initial_checkpoint(i); stage=cycle(cp,D,[(p,a)],{})
        assert not stage["hook_seen"] and stage["checkpoint"]==cp
        os.environ[FLAG]="true"
        stage=cycle(cp,D,[(p,a)],{}); assert stage["hook_seen"] and len(stage["checkpoint"]["events"])==1 and cp["events"]=={}
        cp1=stage["checkpoint"]; bar_data={p["symbol"]:(None,None,[SimpleNamespace(ts=S,open=10.,close=10.1)])}
        stage=cycle(cp1,E+10,[],bar_data); row=next(iter(stage["checkpoint"]["events"].values()))
        assert row["bar"]["received_ts"]==E+10 and row["status"]=="PENDING" and row["bar"]["start_ts"]==S
        cp2=stage["checkpoint"];a2=dict(a,opened_ts=E+20)
        stage=cycle(cp2,E+20,[(p,a2)],bar_data)
        row=next(iter(stage["checkpoint"]["events"].values()))
        assert len(stage["checkpoint"]["events"])==1 and row["status"]=="UNKNOWN"
        assert row["result"]["reason"]=="AUTHENTICATED_QUOTE_SIZE_OR_GATE_UNAVAILABLE" and (p,a)==before
        # Test 2: exact same bar and first post-bar authenticated receipt; no actual order/fill/P&L.
        cid=next(iter(cp2["events"].values()))["candidate"]["candidate_id"]
        q=dict(symbol=p["symbol"],venue="MEXC",quote_id="Q",quote_ts=E+11,received_ts=E+12,valid=True,bid=10.,ask=10.1,ask_contracts=3,bid_contracts=3)
        g=dict(candidate_id=cid,quote_id="Q",stop=9.,tp=13.,contracts=2,entry=10.1,checked_ts=E+13,allow_new=True,costs_known=True,native_approved=True,free_slots=1,free_margin=50.,required_margin=10.,planned_net_risk=3.,reserved_risk=5.,net_rr=2.)
        stage=cycle(cp2,E+20,[],bar_data,{cid:dict(complete_prefix=True,through_ts=E+20,quotes=[q],gate=g)})
        row=next(iter(stage["checkpoint"]["events"].values())); assert row["status"]=="MODEL_ELIGIBLE"
        assert not any(k in row["result"] for k in ("fill","pnl","net_profit")) and (p,a)==before
        print("2/2 integration scenario groups PASS (OFF/no mutation, capture/dedup/UNKNOWN, causal MODEL_ELIGIBLE)")

    @patch.dict(os.environ, {FLAG:"true"}, clear=False)
    def test_capture_failure_is_sticky(self):
        now=int(datetime(2026,12,23,5,30,tzinfo=timezone.utc).timestamp()*1000)
        state={"updated_ts":now}
        cp=initial_checkpoint("isolated-test-instance")
        def hook():
            observe_after_native_admit(state,{},[],now)
        def invalid(stage):
            self.assertTrue(stage["capture_failed"])
            self.assertFalse(stage["hook_seen"])
            self.assertIsNone(stage["checkpoint"])
            self.assertEqual(stage["observations"],[])
        with capture_private(cp["instance"],cp) as stage:
            hook()
            self.assertTrue(stage["hook_seen"])
            with self.assertRaises(ValueError):hook()
            invalid(stage)
            with self.assertRaises(ValueError):hook()
            invalid(stage)
        with capture_private(cp["instance"],cp) as stage:
            hook()
            # Even a malformed nested capture invalidates the outer scope.
            with self.assertRaises(ValueError):
                with capture_private("",{}):pass
            invalid(stage)
        with capture_private(cp["instance"],cp) as stage:
            hook()
            # Mirrors an exception caught before observer argument formation.
            invalidate_capture()
            invalid(stage)
        with capture_private(cp["instance"],cp) as stage:
            with self.assertRaises(ValueError):
                observe_after_native_admit({"updated_ts":now+1},{},[],now)
            invalid(stage)

if __name__ == '__main__':
    main()
