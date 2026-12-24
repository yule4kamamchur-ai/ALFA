"""Only new combined OFF host/linkage tests. Synthetic source and exact native cap.
No production runner, native size, account changes, orders, data calls or P&L.
"""
import copy, unittest
from types import SimpleNamespace
from unittest.mock import patch
import alfa_market_receipt_provenance as market
import alfa_dna_pre_cap_receipts as dna_obs
import alfa_funded_pre_cap_receipt as fund
from alfa_dna_pre_cap_join import link
from alfa_dna_ordinal3 import build_native
from test_alfa_dna_pre_cap_receipts import Clock,setup,T,NOW

def run(enabled,replace=False):
    cl=Clock();calls=[];old_capture=market.capture
    def runner():
        obs=market.current();q,c,series,state,raw,audit=setup(obs,cl)
        c.update(entry_fee_rate=.0002,exit_fee_rate=.0002,entry_slip_rate=.0001,exit_slip_rate=.0001,
            spread_cost_rate=.0001,funding_rate=0.,quote_valid=True,contract_spec=dict(contractSize=.1,volUnit=1,minVol=1,maxVol=1000,maxLeverage=10),
            liquidation_metadata={"received_ts":T+100,"fields":{"symbol":c["symbol"]}},
            liquidation_mark={"exchange_ts":T+100,"received_ts":T+200})
        b={"_v168_asof":NOW,"_v167_slots":["v168_sol_usdt","v168_link_usdt","v168_ltc_usdt","v168_apt_usdt","v168_ordi_usdt","v168_sui_usdt","v168_near_usdt"]}
        cap={k:1. for k in fund.CAP_FIELDS}
        before=copy.deepcopy((c,b,cap,series,q["zones"],state))
        actual=build_native(PACK_BYTES,q["environment"])
        def displaced(*args):
            calls.append(1);return actual.stock(*args)
        ctx=dict(use_dna=True,dna=SimpleNamespace(asset_class=actual.asset_class,displaced=displaced),sym=c["symbol"],
            private_policy=None,dna_pre_cap=dna_obs,funded_pre_cap=fund,audit=audit,audit_id=1,rawc=raw,c=c,
            series=series,smc_zones=q["zones"],unfilled=[],state=state,now=NOW,book=b,candidate_book=copy.deepcopy(b) if replace else b,
            cap=cap,replaceable={"symbol":c["symbol"]} if replace else None)
        exec(COMBINED_SEAM,ctx)
        assert (c,b,cap,series,q["zones"],state)==before
        assert len(calls)==1
        cl.wall=T+1400
        return state,ctx["entry_variants"],ctx["why"]
    def host(runner,args,kwargs,ident,market_witness,**opts):
        state,variants,why=runner()
        return variants,why,market_witness.annotate([(None,state,None,None)],state)
    with patch.object(market,"capture",lambda build,run:old_capture(build,run,clock=cl)):
        result=market.capture_stage(host,runner,(),{},{"build":"a"*40,"run":1},dna_pre_cap_enabled=enabled)
    assert not fund.enabled() and market.current() is None and len(calls)==1
    return result

class Combined(unittest.TestCase):
    def test_host_OFF_ON_one_native_call_and_exact_source_link(self):
        a,why,o=run(False);b,other,p=run(True)
        self.assertEqual((a,why),(b,other));self.assertEqual(len(a),2)
        self.assertNotIn("dna_pre_cap_v1",o);self.assertNotIn("dna_funded_pre_cap_v1",o);self.assertNotIn("dna_pre_cap_join_v1",o)
        j=p["dna_pre_cap_join_v1"];self.assertEqual(j["status"],"BOUND_SOURCE_FIELDS_ONLY",j)
        self.assertEqual((j["structural_rows"],j["funded_rows"],j["unique_structural_events"],j["bound_source_rows"]),(1,1,1,1))
        self.assertIsNone(j["economic_outcomes"]);self.assertIsNone(j["admissions"]);self.assertIsNone(j["execution"]);self.assertIsNone(j["pnl"])
        self.assertIsNone(p["dna_funded_pre_cap_v1"]["rows"][0]["market_size"])

    def test_replacement_or_mismatched_prepared_hash_never_complete(self):
        _,_,p=run(True,replace=True)
        j=p["dna_pre_cap_join_v1"];self.assertEqual(j["status"],"UNKNOWN")
        self.assertEqual(j["bound_source_rows"],0);self.assertIsNone(j["admissions"])
        _,_,p=run(True);f=copy.deepcopy(p["dna_funded_pre_cap_v1"])
        f["rows"][0]["prepared_candidate_sha256"]="b"*64
        j=link(p["dna_pre_cap_v1"],f);self.assertEqual(j["reason"],"SIBLING_KEY_SET_MISMATCH")
        self.assertEqual(j["bound_source_rows"],0)
        self.assertEqual(link(None,f)["status"],"UNKNOWN")

if __name__=="__main__":unittest.main()
