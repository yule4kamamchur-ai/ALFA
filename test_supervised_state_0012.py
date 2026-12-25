"""Native detached supervision tests; synthetic fixture no external market or writer."""
import unittest
import ast
import hashlib
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import test_alfa_runtime as rt
import mexc_multi_scanner as sc
import mexc_profit_v168 as p
from ops import alfa_supervised_state as micro
import alfa_active_lifecycle_watch as watch
from mexc_dashboard_events_v1717 import event_index

class NativePublicationParity(unittest.TestCase):
    def test_exact_native_publish_inverse(self):
        src=ast.parse(Path(__file__).with_name("mexc_profit_main_v1682.py").read_text())
        find=lambda name:next(x for x in src.body if isinstance(x,ast.FunctionDef) and x.name==name)
        pub=find("publish");nodes=[]
        i=0
        while i<len(pub.body):
            node=pub.body[i]
            if isinstance(node,ast.Assign) and isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Name) and node.value.func.id=="project_primary_groups":
                body=find("project_primary_groups").body[1:-1]
                nodes.extend(body[:3]);nodes.append(pub.body[i+1]);nodes.extend(body[3:]);i+=2;continue
            if isinstance(node,ast.Expr) and isinstance(node.value,ast.Call) and isinstance(node.value.func,ast.Name) and node.value.func.id in ("project_primary_portfolio","project_primary_rows"):
                nodes.extend(find(node.value.func.id).body[1:])
            else:nodes.append(node)
            i+=1
        pub.body=nodes
        self.assertEqual(hashlib.sha256(ast.dump(pub).encode()).hexdigest(),"28eaed476ecd4618edacbb7c86bb85f2b1971e323e1b3622ff89b68df992b6af")


class SupervisedNativeFixture(unittest.TestCase):
    def setUp(self):
        h=rt.TwoRiskSlotsTests();h.setUp();self.addCleanup(h.doCleanups)
        self.now=h.NOW
        b=h.book
        c=h.floor_candidate("LINK_USDT",order="LIMIT")
        c.update(v167_route="SMC_ORDER_BLOCK", model_schema=p.potential_schema("SMC_ORDER_BLOCK","BASE"),
                 signal_id="LINK_SUPERVISION_FIXTURE",signal_event_key="LINK_USDT:1:EVENT:999993",
                 signal_known_ts=self.now-60000,v168_tp_band="BASE",v171_entry={"kind":"OB_DISTAL"},
                 limit_ttl_min=15,alpha_limit_strict=True)
        h.native_target(c);c["primary_target_origin"]="NATIVE_BASE"
        c["sizing"]=p.size(c,b);self.assertIsNotNone(c["sizing"])
        rejected={}
        self.assertEqual(p.admit_ranked(sc,b,[c],self.now,{"LINK_USDT":{"entry_routes":{}}},{},None,rejected),[c],rejected)
        self.slot=p.slot("LINK_USDT");a=b[self.slot+"_active"]
        self.assertEqual(a["phase"],"PENDING_LIMIT")
        self.assertTrue(p._valid_primary_leverage_record(a,a["sizing"]))
        b.update(started_ts=self.now-180000,last_run_ts=self.now,cycles=2)
        from mexc_paper_session_reset import KEY,ARCHIVE_V1,RESET_ID,RESET_ID_V2
        b[KEY]=dict(id=RESET_ID_V2,started_ts=self.now-120000,prior_cycles=0,prior_admissions=0,
                    baseline={"trades":0,"wins":0,"net_usd":0.,"gross_profit":0.,"gross_loss":0.},
                    asset_baseline={},origin_baseline={})
        b[ARCHIVE_V1]={"prior_runtime_sha":"f"*40,"session":{"id":RESET_ID},"closure_registry_path":"closure_events","visible_closure_ids":[]}
        b[p.CAPITAL_KEY]={"starting_balance_usdt":100.,"pre_upgrade_realised_usdt":0.,"effective_ts":self.now-120000}
        b["last_summary"]={"mode":"PAPER_SEPARATE_ACCOUNT","started_ts":b["started_ts"],"asof_ts":self.now,
            "cycles":b["cycles"],"admissions":b["admissions"],"initial_deposit":100,
            "v168":{}, "asset_stats":{}, "close_origin_stats":{}}
        summary=micro._financial_summary(b,self.now);b["last_summary"]=summary
        raw={"main_profile":p.PROFILE,"main_status":"OK","updated_ts":self.now,"last_attempt_ts":self.now,
             "main_policy":{"allocation_mode":"PRIMARY_ADAPTIVE_FUNDED_COLLATERAL_V1","collateral_slots":None},
             "main_summary":deepcopy(summary),
             "parallel_v164":{"accounts":{p.PROFILE:deepcopy(summary),"OTHER":{"untouched":1}}},
             "instruments":[{"symbol":"LINK_USDT","cluster":"CRYPTO"}],
             "health":{"status":"OK","fresh_quotes":7,"fresh_analysis_count":7},
             "manual_control":{"mode":"DISABLED"}}
        self.state=micro._public_projection(sc,raw,b,summary,self.now)
        self.memory={"last_run_ts":self.now,"parallel_v164":{"books":{p.PROFILE:b,"OTHER":{"evidence":[1,2,3]}}},"research_marker":{"protected":True}}
        self.events=event_index(self.state)
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.archive=Path(self.tmp.name)
        micro.validate_supervision_snapshot(self.state,self.memory,self.events,self.archive)

    def batch(self,state,memory,events,now,bid,ask,bars=(),prior="a"*40,authority=True,quote_ts=None):
        row={"symbol":"LINK_USDT","cluster":"CRYPTO","bid":bid,"ask":ask,"price":bid,"tick":.01,
             "quote_ts":now-1 if quote_ts is None else quote_ts,"quote_valid":True,"trend_tick_valid":True,"analysis_fresh":True,
             "candles_1m":list(bars),"funding_events":[],"funding_history_incomplete":False}
        receipt={"symbol":"LINK_USDT","bbo_event_clock_status":"OBSERVED","bbo_event_timestamp_ms":row["quote_ts"],
                 "quote_sha256":watch._hash(["LINK_USDT",float(bid),float(ask),float(bid)]),
                 "receive":[now,1],"parsed":[now,2],"applied":[now,3]}
        return micro.prepare_supervision(sc,state,memory,events,prior_runtime_sha=prior,rows={"LINK_USDT":row},
                 receipts={"LINK_USDT":receipt},now=now,archive_dir=self.archive,
                 verify_fenced_owner=lambda *args:authority,enabled_flag=True)

    def test_native_pending_fill_then_stop_under_distinct_generation(self):
        before=deepcopy((self.state,self.memory,self.events))
        original=micro._book(self.memory);bad=deepcopy(original)
        bad[self.slot+"_active"]["stop"]-=.01
        with self.assertRaisesRegex(ValueError,"SUPERVISION_PENDING_GEOMETRY_OR_TTL_CHANGED"):
            micro._transition_rows(original,bad,self.now+1000)
        self.assertNotEqual(micro._digest({"a":1,"b":2}),micro._digest({"b":2,"a":1}))
        fill=self.batch(self.state,self.memory,self.events,self.now+1000,99.98,99.99)
        self.assertEqual(fill["status"],"PREPARED",fill)
        self.assertEqual((self.state,self.memory,self.events),before)
        s,m,e=fill["state"],fill["memory"],fill["events"]
        b=micro._book(m);a=b[self.slot+"_active"]
        self.assertEqual(a["phase"],"OPEN")
        self.assertEqual(a["opened_ts"],self.now+999)
        self.assertEqual(s["updated_ts"],self.now);self.assertEqual(s["main_summary"]["asof_ts"],self.now)
        self.assertEqual(s["main_summary"]["supervision_asof_ts"],self.now+1000)
        self.assertEqual(s["main_summary"]["cycles"],2);self.assertEqual(s["main_summary"]["admissions"],1)
        self.assertEqual(s["main_summary"]["financial_session"],self.state["main_summary"]["financial_session"])
        self.assertEqual(s["main_summary"]["trades"],0);self.assertEqual(s["main_summary"]["free_slots"],1)
        self.assertEqual(len(e["active"]),1);self.assertEqual(e["revision"],self.now+1000)
        self.assertEqual(b["v168_link_usdt_active"]["sizing"],micro._book(self.memory)[self.slot+"_active"]["sizing"])
        self.assertEqual(m["parallel_v164"]["books"]["OTHER"],self.memory["parallel_v164"]["books"]["OTHER"])
        self.assertEqual(self.batch(s,m,e,self.now+2000,99.98,99.99,prior="b"*40,quote_ts=self.now+999)["status"],"HOLD_DUPLICATE_SOURCE")
        stop=self.batch(s,m,e,self.now+3000,97.98,97.99,prior="b"*40)
        self.assertEqual(stop["status"],"PREPARED",stop)
        ns,nm,ne=stop["state"],stop["memory"],stop["events"]
        nb=micro._book(nm)
        self.assertIsNone(nb[self.slot+"_active"])
        self.assertEqual(len(nb[self.slot+"_history"]),1)
        close=nb[self.slot+"_history"][0];self.assertEqual(close["reason"],"STOP")
        # Terminal witness must bind native original quantity, not only event identity.
        raw_bad=deepcopy(micro._book(m));raw_bad[self.slot+"_active"]=None
        raw_bad[self.slot+"_history"]=[dict(close,contracts=close["contracts"]+1)]
        with self.assertRaisesRegex(ValueError,"SUPERVISION_INVALID_CLOSE"):
            micro._transition_rows(micro._book(m),raw_bad,self.now+3000)
        self.assertEqual(close["trade_id"],a["trade_id"])
        self.assertEqual(ns["main_summary"]["trades"],1);self.assertEqual(ns["main_summary"]["free_slots"],2)
        self.assertAlmostEqual(ns["main_summary"]["balance_usdt"],100+close["net_usd"])
        self.assertEqual(ns["main_summary"]["cycles"],2);self.assertEqual(ns["main_summary"]["admissions"],1)
        self.assertEqual(stop["transition"]["parent_id"],fill["transition"]["id"])
        self.assertEqual(stop["transition"]["sequence"],2)
        self.assertEqual(len(ne["closed"]),1);self.assertEqual(len(ne["active"]),0)
        micro.validate_supervision_snapshot(ns,nm,ne,self.archive)
        with self.assertRaisesRegex(ValueError,"SUPERVISION_PRIOR_FENCE_UNVERIFIED"):
            micro.prior_for_full_validation(ns,nm,ne,archive_dir=self.archive,next_full_ts=self.now+120000,verify_prior_transition=lambda stamp:False)
        vs,vm=micro.prior_for_full_validation(ns,nm,ne,archive_dir=self.archive,next_full_ts=self.now+120000,verify_prior_transition=lambda stamp:True)
        self.assertEqual(vs["updated_ts"],self.now+3000);self.assertEqual(vm["last_run_ts"],self.now+3000)
        self.assertEqual(ns["updated_ts"],self.now);self.assertEqual(nm["last_run_ts"],self.now)
        # Construct a distinct synthetic successor full-cycle generation, and
        # prove the unchanged ordinary transition guard accepts exactly +1
        # while preserving the already native-recorded micro closure.
        from ops.alfa_ledger_guard import validate_transition
        successor=deepcopy(ns); successor_memory=deepcopy(nm)
        successor.pop(micro.KEY);successor_memory.pop(micro.KEY)
        nxt=self.now+120000
        successor.update(updated_ts=nxt,last_attempt_ts=nxt)
        successor_memory["last_run_ts"]=nxt
        sb=micro._book(successor_memory);sb.pop(micro.KEY)
        sb.update(last_run_ts=nxt,cycles=3)
        for summary in (sb["last_summary"],successor["main_summary"]):
            summary.pop("supervision_asof_ts");summary.update(asof_ts=nxt,cycles=3)
        successor["parallel_v164"]["accounts"][p.PROFILE]=deepcopy(successor["main_summary"])
        validate_transition(vs,vm,successor,successor_memory,archive_dir=self.archive)
        self.assertEqual(len(sb[self.slot+"_history"]),1)
        bad=deepcopy(successor_memory);micro._book(bad)["cycles"]=2
        with self.assertRaises(ValueError):
            validate_transition(vs,vm,successor,bad,archive_dir=self.archive)

    def test_terminal_replay_no_duplicate(self):
        fill=self.batch(self.state,self.memory,self.events,self.now+1000,99.98,99.99)
        s,m,e=fill["state"],fill["memory"],fill["events"]
        with self.assertRaisesRegex(ValueError,"SUPERVISION_REPLAY_OR_CLOCK"):
            self.batch(s,m,e,self.now+1000,99.98,99.99,prior="b"*40)
        stop=self.batch(s,m,e,self.now+3000,97.98,97.99,prior="b"*40)
        s,m,e=stop["state"],stop["memory"],stop["events"]
        self.assertEqual(self.batch(s,m,e,self.now+4000,97.98,97.99,prior="c"*40)["status"],"NO_ACTIVE")
        self.assertEqual(len(micro._book(m)[self.slot+"_history"]),1)

    def test_native_ttl_cancel_no_trade(self):
        a=micro._book(self.memory)[self.slot+"_active"];expires=a["expires_ts"]
        bars=[{"t":t//1000,"o":101.,"h":101.1,"l":100.99,"c":101.} for t in range(self.now,expires,60000)]
        out=self.batch(self.state,self.memory,self.events,expires+1000,101.0,101.01,bars)
        self.assertEqual(out["status"],"PREPARED",out)
        b=micro._book(out["memory"])
        self.assertIsNone(b[self.slot+"_active"])
        self.assertEqual(b[self.slot+"_unfilled"][-1]["reason"],"LIMIT_EXPIRED")
        self.assertEqual(out["state"]["main_summary"]["trades"],0)
        self.assertEqual(out["state"]["main_summary"]["free_slots"],2)
        self.assertEqual(out["state"]["main_summary"]["cycles"],2)

    def test_unknown_authority_unchanged_and_tamper_rejected(self):
        frozen=deepcopy((self.state,self.memory,self.events))
        self.assertEqual(self.batch(self.state,self.memory,self.events,self.now+1000,99.98,99.99,authority=False)["status"],"HOLD_AUTHORITY")
        self.assertEqual((self.state,self.memory,self.events),frozen)
        fill=self.batch(self.state,self.memory,self.events,self.now+1000,99.98,99.99)
        bad=deepcopy(fill["memory"]);bad["parallel_v164"]["books"]["OTHER"]["evidence"].append(4)
        with self.assertRaisesRegex(ValueError,"SUPERVISION_MARKER_DIGEST"):
            micro.validate_supervision_snapshot(fill["state"],bad,fill["events"],self.archive)

if __name__=="__main__":unittest.main()
