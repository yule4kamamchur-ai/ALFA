"""New targeted OFF economic bridge tests. Actual native source slices for
A2/B3; no new market data, no full old suite, no actual economic/fill claim.
The positive economic bridge test uses the separately labelled #4 synthetic
full-size fixture plus exact pinned pure contract/tier functions.
"""
import copy,hashlib,json,unittest,os,sys
from pathlib import Path
from unittest.mock import patch
import alfa_dna_ordinal3 as dna
import alfa_dna_economic_bridge as bridge
from test_alfa_dna_ordinal3 import fixture,T,NOW
import alfa_native_abcd_prospective as abcd

def pack():
    p=globals().get("PACK_BYTES")
    return p if p is not None else Path(__file__).with_name("alfa_dna_ordinal3_pinned_native_slices.json").read_bytes()

def two_zones():
    q=fixture()
    q["zones"].append(dict(kind="ORDER_BLOCK",side=-1,low=103.9,high=104.,known=T-120000,step=900000,touches=0))
    q["zone_actual_known_ms"].append(T-119000)
    return q

def source(row,q,*,book=None,build=None,env=None):
    c=row["candidate"]
    n=dict(symbol=c["symbol"],event_id=c["signal_event_key"],signal_id=c["signal_id"],
           route=c["v167_route"],schema=c["model_schema"],side=c["side"],order_type=c["order_type"],
           entry=c["entry"],stop=c["stop"],tp=c["tp"],origin=c["primary_target_origin"],
           decision_ts=q["decision_ms"],quote_ts=c["quote_ts"],signal_known_ts=c["signal_known_ts"])
    n["candidate_id"]=abcd.uid(n)
    return dict(build_sha=build or dna.ENGINE_PIN,source_sha=q["runtime_ref"],
            scope="OFF_DNA3_NATURAL",normalized=n,native_candidate=copy.deepcopy(c),
            book=copy.deepcopy(book or {"_v168_asof":NOW}),
            quote={**q["quote"],"size_source":"UNAVAILABLE","available_contracts":None},
            native_env=copy.deepcopy(env or {}),lookup_id=row["candidate_id"],
            derivation=copy.deepcopy(row["derivation"]))

def grants(rows,*extra):
    return frozenset({("DNA_ECONOMIC_SOURCE",dna.digest(r)) for r in rows}|set(extra))

class NewEconomicBridge(unittest.TestCase):
    def test_full_natural_children_exact_A_prefix_and_default_projection(self):
        q=two_zones();before=copy.deepcopy(q)
        h=dna.compare_for_economics(pack(),q)
        self.assertEqual(h["structural"],dna.compare(pack(),q))
        children=h["private_candidate_handoff"]["records"]
        self.assertEqual([r["ordinal"] for r in children],[1,2,3])
        self.assertEqual([(r["candidate"]["entry"],r["candidate"]["tp"]) for r in children],
                         [(99.8,103.9),(99.6,103.9),(99.4,102.8)])
        for child in children:
            self.assertEqual(child["candidate_sha256"],dna.digest(child["candidate"]))
            self.assertEqual(child["candidate_id"],"DNA3:"+dna.digest(child["derivation"]))
            self.assertEqual(child["derivation"]["prepared_scope_sha256"],dna.digest(q))
            self.assertIn("entry_fee_rate",child["candidate"])
        rows=[source(c,q) for c in children];old=copy.deepcopy(rows)
        p=bridge.prepare_native_economics(pack(),q,rows,grants=grants(rows))
        self.assertEqual(p["status"],"PRIVATE_ECONOMIC_HANDOFF_ONLY",p)
        self.assertEqual(len(p["authenticated_sources"]),3)
        self.assertEqual((q,rows),(before,old))
        self.assertIsNone(p["admission"]);self.assertIsNone(p["execution"]);self.assertIsNone(p["pnl"])
        missing=bridge.evaluate(pack(),q,[])
        self.assertEqual([x["status"] for x in missing["economic_rows"]],["UNKNOWN"]*3)
        self.assertIsNone(missing["pnl"]);self.assertEqual(missing["extra_funded_evaluation"],"UNKNOWN")

    def test_clock_alias_missing_source_and_sibling_book_conflict(self):
        q=two_zones();h=dna.compare_for_economics(pack(),q)["private_candidate_handoff"]
        children=h["records"];rows=[source(c,q) for c in children]
        x=copy.deepcopy(rows[2]);x["native_candidate"]["entry_fee_rate"]=0.
        p=bridge.prepare_native_economics(pack(),q,rows[:2]+[x],grants=grants(rows[:2]+[x]))
        self.assertEqual(p["unknown_sources"][x["lookup_id"]],"ECONOMIC_SOURCE_LINEAGE_UNKNOWN")
        x=copy.deepcopy(rows[2]);x["quote"]["received_ts"]+=1
        p=bridge.prepare_native_economics(pack(),q,rows[:2]+[x],grants=grants(rows[:2]+[x]))
        self.assertEqual(p["unknown_sources"][x["lookup_id"]],"FROZEN_QUOTE_OR_BOOK_UNKNOWN")
        x=copy.deepcopy(rows[2]);x["book"]["different_snapshot"]=1
        bad=rows[:2]+[x]
        p=bridge.prepare_native_economics(pack(),q,bad,grants=grants(bad))
        self.assertFalse(p["authenticated_sources"])
        self.assertEqual(set(p["unknown_sources"].values()),{"SIBLING_D0_BOOK_QUOTE_OR_ENV_CONFLICT"})
        p=bridge.prepare_native_economics(pack(),q,rows+[copy.deepcopy(rows[0])],grants=grants(rows))
        self.assertEqual(len(p["authenticated_sources"]),3)
        p=bridge.prepare_native_economics(pack(),q,rows,grants=frozenset())
        self.assertEqual(set(p["unknown_sources"].values()),{"ECONOMIC_SOURCE_NOT_ATTESTED"})

    def test_stage_unsealed_and_engine_mismatch_cannot_export_economics(self):
        q=two_zones();q["population"]="PAPER_RECEIPTS"
        p=bridge.evaluate(pack(),q,[],grants=grants([],("NATIVE_PREPARED_INPUT",dna.digest(q))))
        self.assertEqual(p["reason"],"SEALED_PREPARED_SCOPE_UNKNOWN")
        self.assertIsNone(p["pnl"]);self.assertEqual(p["economic_rows"],[])
        q.update(source_receipt_sha256="1"*64,source_seal_sha256="2"*64,actual_source_build_sha="3"*40)
        g=grants([],("DNA_SEALED_PREPARED_SOURCE",dna.digest(q)),("NATIVE_PREPARED_INPUT",dna.digest(q)))
        p=bridge.evaluate(pack(),q,[],grants=g)
        self.assertEqual(p["reason"],"ACTUAL_BUILD_SLICE_PARITY_UNKNOWN")
        q["actual_source_build_sha"]="0"*40
        g=grants([],("DNA_SEALED_PREPARED_SOURCE",dna.digest(q)),("NATIVE_PREPARED_INPUT",dna.digest(q)))
        self.assertEqual(bridge.evaluate(pack(),q,[],grants=g)["reason"],"ACTUAL_SOURCE_BUILD_UNKNOWN")
        
    def test_malformed_engine_parity_is_explicit_UNKNOWN(self):
        q=two_zones();h=dna.compare_for_economics(pack(),q)["private_candidate_handoff"]
        rows=[source(child,q) for child in h["records"]]
        r=bridge.evaluate(pack(),q,rows,grants=grants(rows),engine_parity={"bad":float("nan")})
        self.assertEqual({x["reason"] for x in r["economic_rows"]},{"NATIVE_ENGINE_PARITY_UNKNOWN"})
        self.assertFalse(r["complete_economic_pair"])
        self.assertIsNone(r["pnl"])

    def test_exact_bridge_wrapper_to_N4_synthetic_size_fixture_only(self):
        # This test uses actual verified-build/dryrun modules. The full native
        # size function is #4's declared fake Engine, not actual ALFA outcome.
        import test_alfa_native_economic_dryrun as efix
        import alfa_native_economic_dryrun as dry
        from alfa_native_authoritative_recompute import PINNED_ENGINE_BLOBS,ENV_KEYS
        q=two_zones()
        env={k:os.getenv(k) for k in ENV_KEYS}
        # _prepare's native DNA fixture must explicitly enable DNA, and the
        # synthetic process config matches that exact source UI setting.
        env["BZU_V171_ASSET_DNA"]="true"
        with patch.object(efix,"NOW",NOW):
            native=efix.source()["native_candidate"]
            for key in ("funding_rate","contract_spec","liquidation_metadata","liquidation_mark"):
                q["prepared"][key]=copy.deepcopy(native[key])
            c=q["prepared"];c["contract_spec"]["contractSize"]=.1
            meta=c["liquidation_metadata"];meta["received_ts"]=NOW-5000
            meta["fields"]["contractSize"]=.1
            mark=c["liquidation_mark"]
            mark.update(symbol=c["symbol"],exchange_ts=q["quote"]["exchange_ts"],
                        received_ts=q["quote"]["received_ts"],fair_price=100.01,bid=100.,ask=100.02)
            with patch.dict(os.environ,{"BZU_V171_ASSET_DNA":"true"}):
                h=dna.compare_for_economics(pack(),q)["private_candidate_handoff"]
                self.assertIsNotNone(h)
                rows=[source(child,q,env=env) for child in h["records"]]
                parity={"scope":"EXACT_NATIVE_DEPENDENCY_CLOSURE","source_build_sha":dna.ENGINE_PIN,
                    "engine_build_sha":dna.ENGINE_PIN,"source_tree_sha":"1"*40,"engine_tree_sha":"1"*40,
                    "source_native_closure_sha256":"2"*64,"engine_native_closure_sha256":"2"*64,
                    "source_direct_blob_manifest":PINNED_ENGINE_BLOBS,
                    "engine_direct_blob_manifest":PINNED_ENGINE_BLOBS}
                g=grants(rows,("DNA_NATIVE_ENGINE_PARITY",dna.digest(parity)))
                engine=efix.Engine();old=copy.deepcopy(rows)
                with patch.dict(sys.modules,{"mexc_profit_v168":engine}),patch.object(dry,"pinned_engine",return_value=True):
                    # Test-only fixture. Never grant the synthetic parity to an
                    # actual input or invoke a real native size in this test.
                    r=bridge.evaluate(pack(),q,rows,grants=g,engine_parity=parity)
                self.assertEqual(r["population"],"SYNTHETIC_ONLY")
                self.assertEqual(len(engine.calls),3,r)
                self.assertEqual([x["ordinal"] for x in r["economic_rows"]],[1,2,3])
                self.assertEqual(rows,old)
                self.assertIsNone(r["admission"]);self.assertIsNone(r["execution"]);self.assertIsNone(r["pnl"])
                # No fake engine invoked without an independent parity grant.
                g0=grants(rows)
                r0=bridge.evaluate(pack(),q,rows,grants=g0,engine_parity=parity)
                self.assertEqual({v["reason"] for v in r0["economic_rows"]},{"NATIVE_ENGINE_PARITY_UNKNOWN"})
                self.assertEqual(len(engine.calls),3)

if __name__=="__main__":unittest.main()
