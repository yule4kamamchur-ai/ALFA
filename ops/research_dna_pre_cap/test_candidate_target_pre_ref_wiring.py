"""Focused source-only tests for the three current target routes.
Native private audit/candidate V2 hooks and market/ALT source observer; fake
existing REF size call only, no real sizing, scanner, network or execution.
"""
import copy,sys,unittest,hashlib,textwrap
from pathlib import Path
SOURCE_ROOT=Path(__file__).resolve().parents[2] if '__file__' in globals() else Path.cwd()
if (SOURCE_ROOT/"ops/segment_economic").is_dir():
    sys.path.insert(0,str(SOURCE_ROOT/"ops/segment_economic"))
    sys.path.insert(0,str(SOURCE_ROOT))
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import alfa_market_receipt_provenance as market
import alfa_alt_target_receipt_provenance as alt
import alfa_candidate_receipts_v2 as v2
import alfa_decision_audit as auditmod
import alfa_target_pre_ref_receipts as target
import alfa_funded_pre_cap_receipt as fund
import candidate_staged_adapter as adapter
import candidate_staged_source as receiver
from test_alfa_dna_pre_cap_receipts import setup,Clock,T,NOW
from test_candidate_dna_pre_cap_wiring import env,IDENT,ROOT,BUILD


# The dedicated CI runs this module from the exact reviewed checkout.  Detached
# fixture execution may inject the same two exact slices explicitly. Never
# silently use a different native source or substitute reconstructed behavior.
def _native_seams():
    if "PRE_REF_SEAM" in globals() and "BIND_SEAM" in globals():
        return PRE_REF_SEAM,BIND_SEAM
    source=(SOURCE_ROOT/"mexc_profit_v168.py").read_bytes()
    if hashlib.sha256(source).hexdigest()!="7af6f0c87f30fc90a650d4f8eb90941867a02a2e5accbf750526e37ade67b585":
        raise AssertionError("exact reviewed target-source profit fixture required")
    src=source.decode("utf-8")
    start="                target_source_ref=None\n"
    end="                option=dict(route=c['v167_route']"
    bind="                audit.target(audit_id,c,option)\n                if private_policy is None:\n                    if target_source_ref is not None:target_pre_ref.bind_target(audit,c,target_source_ref)\n"
    if src.count(start)!=1 or src.count(bind)!=1:raise AssertionError("target source seam not unique")
    p=src.index(start);e=src.index(end,p)
    return (compile(textwrap.dedent(src[p:e]),"<exact pre-reference seam>","exec"),
            compile(textwrap.dedent(bind),"<exact actual target binding>","exec"))

def run(enable,changed=False):
    pre_ref_seam,bind_seam=_native_seams()
    cl=Clock();old_capture=market.capture;calls=[];observed=[];all_targets=[];all_receipts=[]
    def runner():
        obs=market.current();q,c0,series,state,raw0,_=setup(obs,cl)
        # Remove setup helper's unrelated synthetic generic raw; keep exact
        # market/zone source witnesses (same actual native observer).
        obs._alfa_alt_receipts["raw"].clear()
        b={"_v168_asof":NOW,"_v167_slots":["v168_sol_usdt","v168_link_usdt","v168_ltc_usdt","v168_apt_usdt","v168_ordi_usdt","v168_sui_usdt","v168_near_usdt"]}
        cap={k:1. for k in fund.CAP_FIELDS}
        before=copy.deepcopy((b,cap,state))
        with auditmod.capture_private(),v2.capture() as vs:
            audit=auditmod.CycleAudit(NOW)
            for i,name in enumerate(target.ROUTES,1):
                c=copy.deepcopy(c0);c.update(v167_route=name,model_schema="TEST_"+name,
                    signal_id=f"fixture_{i}",signal_event_key=f"{c['symbol']}:1:EVENT:{6000000+i}",
                    primary_target_origin="NATIVE_BASE" if i==1 else "ALTERNATIVE_BASE",
                    target_kind="V1684_CONFIRMED_ZONE",entry_fee_rate=.0002,exit_fee_rate=.0002,
                    entry_slip_rate=.0001,exit_slip_rate=.0001,spread_cost_rate=.0001,funding_rate=0.,
                    quote_valid=True,contract_spec=dict(contractSize=.1,volUnit=1,minVol=1,maxVol=1000,maxLeverage=10),
                    liquidation_metadata={"received_ts":T+100,"fields":{"symbol":c["symbol"]}},
                    liquidation_mark={"exchange_ts":T+100,"received_ts":T+200})
                c["primary_target_frozen"]=[c[k] for k in target.FROZEN]
                raw=copy.deepcopy(c);raw_id=audit.candidate(c["symbol"],name,raw)
                cl.wall=T+1250+i*10;alt.raw_signal(raw_id,raw,c["symbol"])
                # Exact existing passive target-level source hook, not a new
                # detector/target generation. Proof is a synthetic zone fixture.
                zone=q["zones"][-1];rr=(c["tp"]-c["entry"],zone["step"],True)
                merged={"distance":rr[0]}
                alt.zone_level(c,rr,zone);alt.representative(merged,rr);alt.target_level(c,merged)
                pre=copy.deepcopy(c)
                def size(x,bk,cp,*,research):
                    calls.append((name,research));assert x is c and research is True
                    x["alpha_execution_reason"]="SYNTHETIC_REF_REJECTION"
                    if changed and i==2:x["entry"]+=.1
                    return None
                # Compile only exact native source statements bracketing the
                # one existing first-reference size and actual audit.target.
                ctx=dict(clean_ref=False,target_source_ref=None,private_policy=None,target_pre_ref=target,audit=audit,audit_id=raw_id,
                    rawc=raw,c=c,book=b,candidate_book=b,cap=cap,replaceable=None,state=state,now=NOW,size=size,
                    option={"fixture":True})
                exec(pre_ref_seam,ctx)
                cl.wall+=1
                exec(bind_seam,ctx)
                observed.append((pre,c["alpha_execution_reason"]))
                actual=v2._row(vs,c);key=f"{NOW}:{c['symbol']}:target:{len(audit.targets)}"
                all_targets.append(dict(id=key,raw_id=audit.raw[raw_id-1]["id"],symbol=c["symbol"],route=name))
                all_receipts.append(dict(target_id=key,**copy.deepcopy(actual)))
        assert (b,cap,state)==before
        cl.wall=T+1500
        return state
    def host(fn,args,kw,ident,market_witness,**opts):
        state=fn(*args,**kw);return market_witness.annotate([(None,state,None,None)],state),state
    with patch.object(market,"capture",lambda build,run:old_capture(build,run,clock=cl)):
        envelope,state=market.capture_stage(host,runner,(),{},{"build":"a"*40,"run":1},target_source_enabled=enable)
    return envelope,state,calls,observed,dict(targets=all_targets,candidate_receipts={"rows":all_receipts})

class TestTargetPreRef(unittest.TestCase):
    def test_all_three_routes_same_reference_call_and_actual_target_uid_OFF_ON(self):
        off,_,a,_,_=run(False)
        on,state,b,observed,dec=run(True)
        self.assertEqual(a,b);self.assertEqual(a,[(r,True) for r in target.ROUTES])
        self.assertNotIn("target_pre_ref_v1",off);self.assertNotIn("dna_pre_cap_v1",on)
        o=on["target_pre_ref_v1"];self.assertEqual(o["calls_by_route"],dict.fromkeys(target.ROUTES,1))
        self.assertEqual(o["bound_source_fields_count"],3);self.assertEqual(len(o["books"]),1)
        for row,actual,pre in zip(o["rows"].values(),dec["candidate_receipts"]["rows"],observed):
            self.assertEqual(row["actual_binding_status"],"BOUND_ACTUAL_NATIVE_TARGET")
            self.assertEqual((row["actual_target_id"],row["actual_variant_id"]),(actual["target_id"],actual["variant_id"]))
            self.assertEqual(target.materialize(row,o["values"],state["instruments"][0]),pre[0])
            self.assertIsNone(row["recognition_clock"]);self.assertIsNone(row["detector_trigger_receipt_ids"])
            self.assertIsNone(row["actual_final_quantity"]);self.assertIsNone(row["admission"]);self.assertIsNone(row["pnl"])
        receiver.validate_optional_target_source(on,{"build":"a"*40,"run":1},NOW,dec)
        q=copy.deepcopy(on);r=next(iter(q["target_pre_ref_v1"]["rows"].values()))
        r["actual_variant_id"]="b"*64;r["row_sha256"]=market.sha({k:v for k,v in r.items() if k!="row_sha256"})
        with self.assertRaises(ValueError):receiver.validate_optional_target_source(q,{"build":"a"*40,"run":1},NOW,dec)

    def test_changed_native_identity_not_synthetic_binding_and_no_extra_size(self):
        on,_,calls,_,_=run(True,changed=True)
        self.assertEqual(len(calls),3)
        o=on["target_pre_ref_v1"];rows=list(o["rows"].values())
        self.assertEqual(rows[1]["actual_binding_status"],"UNKNOWN")
        self.assertIsNone(rows[1]["actual_target_id"]);self.assertIsNone(rows[1]["actual_variant_id"])
        self.assertEqual(rows[1]["status"],"UNKNOWN")
        self.assertEqual(o["bound_source_fields_count"],2)

    def test_source_byte_cap_never_retries_native_or_exports_partial_complete(self):
        with patch.object(target,"MAX_BYTES",4096):
            on,_,calls,_,_=run(True)
        self.assertEqual(len(calls),3)
        o=on["target_pre_ref_v1"];self.assertEqual(o["status"],"UNKNOWN")
        self.assertEqual(o["rows"],{});self.assertEqual(o["calls_by_route"],dict.fromkeys(target.ROUTES,1))

    def test_separate_target_mode_requires_market_permit_and_exact_build(self):
        for mode,updates,kwargs in (
            ("off",{},{"enabled":True,"dna_pre_cap_enabled":True}),
            ("target_only",{"ALFA_STAGED_TARGET_SOURCE_CAPTURE":"true","ALFA_STAGED_TARGET_SOURCE_APPROVED_BUILD":BUILD,
                             "ALFA_STAGED_DNA_PRE_CAP_CAPTURE":"false"},{"enabled":True,"target_source_enabled":True}),
            ("wrong_target_build",{"ALFA_STAGED_TARGET_SOURCE_CAPTURE":"true","ALFA_STAGED_TARGET_SOURCE_APPROVED_BUILD":"c"*40},
                             {"enabled":True,"dna_pre_cap_enabled":True}),
            ("both",{"ALFA_STAGED_TARGET_SOURCE_CAPTURE":"true","ALFA_STAGED_TARGET_SOURCE_APPROVED_BUILD":BUILD},
                             {"enabled":True,"dna_pre_cap_enabled":True,"target_source_enabled":True}),
            ("no_permit",{"ALFA_STAGED_TARGET_SOURCE_CAPTURE":"true","ALFA_STAGED_TARGET_SOURCE_APPROVED_BUILD":BUILD,
                           "ALFA_STAGED_CAPTURE":"false"},None)):
            with self.subTest(mode=mode):
                e=env();e.update(updates);runner=Mock()
                def call(fn,args,kw,ident,**flags):fn(*args,**kw);return NS(stage=b"fixture")
                m=Mock(side_effect=call);n=Mock(side_effect=call)
                with patch.dict(sys.modules,{"alfa_market_receipt_provenance":NS(capture_native_v2=m)}):
                    adapter.capture_market_or_native(runner,(ROOT,),{},IDENT,e,native_capture=n,native_observer=object())
                runner.assert_called_once_with(ROOT)
                if kwargs is None:m.assert_not_called();n.assert_called_once()
                else:m.assert_called_once();n.assert_not_called();self.assertEqual(m.call_args.kwargs,kwargs)

if __name__=="__main__":unittest.main()
