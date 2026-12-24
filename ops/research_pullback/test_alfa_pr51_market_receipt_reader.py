"""New reader-clock checks only, using exact V3 writer methods on synthetic inputs.
No market fetch, scanner run, native PR51 economics or prior regression suites.
"""
import unittest
from copy import deepcopy
from types import SimpleNamespace as NS
from alfa_market_receipt_provenance import Observer,STEPS,bar_tuple,sha
from alfa_native_abcd_prospective import IDENTITY,uid
from alfa_pr51_market_receipt_reader import read_pr51_source

WRITER="c4a3947dc0d04930fdfa7d8a4837775bc5597dd1776c6217ea079d127c82f470" # exact V3, synthetic qualification only
BUILD="1"*40
SYMBOL="SOL_USDT"
T=1800000010000
FIRST=T//60000*60000+60000
END=FIRST+60000
ASOF=END+1200

def c(t):
    return [t,1000000000000+(t-(T-20000000))*1000000]
def bar(ts,o=100.,h=100.5,l=99.5,cl=100.2,v=1.):
    return NS(ts=ts,open=o,high=h,low=l,close=cl,volume=v)
def batch(obs,tf,rows,cutoff,recv,known):
    data={k:[f(b) for b in rows] for k,f in (("time",lambda b:b.ts//1000),("open",lambda b:b.open),
           ("high",lambda b:b.high),("low",lambda b:b.low),("close",lambda b:b.close),("vol",lambda b:b.volume))}
    url=f"https://api.mexc.com/api/v1/contract/kline/{SYMBOL}?interval={tf}&start={rows[0].ts//1000}&end={cutoff//1000}"
    obs.batch(SYMBOL,tf,url,cutoff,{"success":True,"code":0,"data":data},rows,c(recv),c(known))
def public_rows(rows):
    return [{"t":b.ts//1000,"o":b.open,"h":b.high,"l":b.low,"c":b.close,"v":b.volume} for b in rows]
def candidate(entry,decision,qt,known):
    x=dict(symbol=SYMBOL,event_id=SYMBOL+":1:EVENT:5001",signal_id="synthetic_raw_1",route="MEMORY_RETEST",schema="test-only",side=1,
           order_type="MARKET",entry=entry,stop=98.,tp=103.,decision_ts=decision,quote_ts=qt,signal_known_ts=known,
           origin="NATIVE_BASE",funded={"qty":1.,"contracts":2,"contract_size":.5,"step":1,"tick":.1})
    x["candidate_id"]=uid(x);x["frozen"]=[x[k] for k in IDENTITY]
    return x
def quote(t,rx,bid,ask):
    return dict(symbol=SYMBOL,exchange_ts=t,received_ts=rx,bid=bid,ask=ask,available_contracts=5,size_source="NATIVE_EXECUTABLE_CONTRACTS")
def seal(obs,run,cutoff,series,frames):
    state={"updated_ts":cutoff,"health":{"run_id":str(run),"run_attempt":"1"},"alfa_runtime":{"mode":"PAPER","project":"ALFA"},
           "instruments":[{"symbol":SYMBOL,"_potential_series":{tf:public_rows(b) for tf,b in series.items()}}]}
    envelope=obs.seal([(None,state,None,None)],state)
    if envelope is None:raise AssertionError("exact synthetic writer unable to seal")
    values={rid:bar_tuple(b) for b,rid in obs.refs.values() if rid in envelope["records"]}
    return dict(manifest={"schema":"ALFA_PR51_CAPTURE_ANCHOR_1","project":"ALFA","mode":"PAPER","population":"SYNTHETIC_ONLY","instance":"test",
        "writer_sha256":WRITER,"source_build":BUILD,"source_run":run,"attempt":1,"runtime_ref":("2" if run==1 else "5")*40,
        "state_blob":("3" if run==1 else "6")*40,"stage_blob":("4" if run==1 else "7")*40,
        "native_asof":cutoff,"persisted_ms":envelope["capture_finished"][0]+100,"raw_membership":"INDEPENDENTLY_VERIFIED_EXACT_WRITER",
        "envelope_sha256":sha(envelope),"bar_values_sha256":sha(values),"context_frames_sha256":sha(frames)},
        envelope=envelope,values=values,context_frames=frames)

def fixture():
    a=candidate(100.,T,T-2500,T-3000)
    initial={"candidate":a,"native_expiry_ts":T+300000,"native_final_reason":"ALFA_PRIMARY_NET_TP_LT_10","all_nonmonetary_gates_verified":True}
    # Real exact writer derived context graph, with raw Min5 source arrays.
    cutoff=T-5500;step=900000;end=cutoff//step*step;anchor=end-3*step;start=min(anchor//3600000*3600000-4*3600000,anchor-9*step)
    base=[bar(ts) for ts in range(start,end,300000)]
    derived=[bar(ts,v=3.) for ts in range(start,end,900000)]
    times=iter([c(T-6000),c(T+100)]);o=Observer(BUILD,1,lambda:next(times))
    batch(o,"Min5",base,cutoff,T-5000,T-4900)
    o.derived(SYMBOL,"Min5","Min15",base,derived,c(T-4800))
    o.selected({(SYMBOL,"Min5"):base,(SYMBOL,"Min15"):derived})
    fr={"status":"OBSERVED","asof":end}
    o.context_frame(SYMBOL,derived,cutoff,fr,c(T-4000))
    o.target(NS(private={"ok":True},targets=[("unused",a)],now=cutoff),a,c(T-2000))
    p=seal(o,1,cutoff,{"Min5":base,"Min15":derived},{SYMBOL:fr})
    tid=next(iter(p["envelope"]["targets"]))
    l0=dict(schema="PR51_D0_NATIVE_LINEAGE_1",anchor_sha256=sha(p["manifest"]),initial_sha256=sha(initial),
            candidate_id=a["candidate_id"],event_id=a["event_id"],signal_id=a["signal_id"],target_id=tid,
            native_final_receipt_id="synthetic-final-refusal",signal_receipt_id="synthetic-signal",quote_receipt_id="synthetic-A-quote",
            signal_clock=c(T-3000),decision_clock=c(T),quote=quote(T-2500,T-2400,99.9,100.),
            context_frame_sha256=sha(fr))
    # One exact completed post-D0 M1, observed after close at physical parse time.
    b=candidate(99.,END+300,END+200,T-3000);m=bar(FIRST,99.1,99.9,98.9,99.6,1.)
    times2=iter([c(END+10),c(END+400)]);qobs=Observer(BUILD,2,lambda:next(times2))
    batch(qobs,"Min1",[m],END+50,END+100,END+150)
    qobs.selected({(SYMBOL,"Min1"):[m]})
    q=seal(qobs,2,END+50,{"Min1":[m]}, {})
    rid=q["envelope"]["series"][SYMBOL]["Min1"][0]["receipt_id"]
    followup=dict(asof=END+300,bars=[dict(ts=FIRST,known_ts=END+150,open=m.open,high=m.high,low=m.low,close=m.close)],
        quote=quote(END+200,END+220,98.9,99.),reprice_candidate=b,coverage="COMPLETE_RECEIPTS",
        first_quote_after_confirmation={"status":"FIRST_USABLE_QUOTE","after_ts":END+150},
        invalidation={"from_ts":T,"through_ts":END+220,"status":"NO_TOUCH"})
    l1=dict(schema="PR51_FOLLOWUP_NATIVE_LINEAGE_1",anchor_sha256=sha(q["manifest"]),D0_lineage_sha256=sha(l0),followup_sha256=sha(followup),
            parent_candidate_id=a["candidate_id"],candidate_id=b["candidate_id"],event_id=a["event_id"],
            quote_receipt_id="synthetic-B-quote",path_receipt_id="synthetic-path",first_quote_proof_id="synthetic-first",
            m1_receipt_id=rid,decision_clock=c(END+300))
    return [initial,followup,p,q,l0,l1]

def rebind(z):
    initial,followup,p,q,l0,l1=z
    # Explicit synthetic authority to exercise full semantic checks, not merely
    # digest rejection. Actual grants require independently authenticated packets.
    for a in (p,q):
        a["manifest"].update(envelope_sha256=sha(a["envelope"]),bar_values_sha256=sha(a["values"]),context_frames_sha256=sha(a["context_frames"]))
    l0.update(anchor_sha256=sha(p["manifest"]),initial_sha256=sha(initial))
    l1.update(anchor_sha256=sha(q["manifest"]),D0_lineage_sha256=sha(l0),followup_sha256=sha(followup))
    return frozenset((role,sha(body)) for role,body in (("CAPTURE_ANCHOR",p["manifest"]),("CAPTURE_ANCHOR",q["manifest"]),
                                                 ("D0_NATIVE_RECEIPT",l0),("FOLLOWUP_NATIVE_PATH",l1)))
def run(z,asof=ASOF,remove=None,writer=WRITER):
    g=rebind(z)
    if remove:g=frozenset(x for x in g if x[0]!=remove)
    return read_pr51_source(*z,approved_writer_sha=writer,asof=asof,grants=g)

class ReaderClock(unittest.TestCase):
    def test_exact_writer_capture_and_actual_known_clocks_source_only(self):
        z=fixture();r=run(z)
        self.assertEqual(r["status"],"SOURCE_READY_ONLY")
        self.assertEqual(r["population"],"SYNTHETIC_ONLY");self.assertIsNone(r["execution"]);self.assertIsNone(r["pnl"])
        self.assertEqual(r["D0"],T);self.assertEqual(r["first_M1_open_ms"],FIRST)
        self.assertEqual(r["first_M1_known_ms"],END+150)
        self.assertGreater(r["D0"],z[2]["envelope"]["native_asof"])
        self.assertEqual(r["context_known_ms"],T-4000)
        # Early WAIT only for already authenticated D0, not a missing identity.
        q=deepcopy(z);q[1]=None
        # Rebind only A side for WAIT; B is deliberately absent.
        g=rebind(z)
        p=read_pr51_source(q[0],None,q[2],None,q[4],None,approved_writer_sha=WRITER,asof=T+1000,grants=g)
        self.assertEqual(p["status"],"WAIT")

    def test_missing_native_lineage_or_conflicting_actual_clocks_never_eligible(self):
        for name,mutate,reason in (
            ("nominal D0",lambda z:z[4].update(decision_clock=c(z[2]["envelope"]["native_asof"])),"D0_ACTUAL_DECISION_CLOCK_UNKNOWN"),
            ("target assembly not decision",lambda z:z[4].update(decision_clock=c(T-2000)),"D0_ACTUAL_DECISION_CLOCK_UNKNOWN"),
            ("missing signal receipt",lambda z:z[4].update(signal_receipt_id=None),"D0_NATIVE_LINEAGE_UNKNOWN"),
            ("missing context known",lambda z:z[2]["envelope"]["contexts"][SYMBOL].update(known=None),"ACTUAL_CLOCK_UNKNOWN"),
            ("wrong B event",lambda z:z[5].update(event_id="other"),"FOLLOWUP_PATH_AUTHENTICATION_UNKNOWN"),
        ):
            with self.subTest(name=name):
                z=fixture();mutate(z);r=run(z);self.assertEqual(r["status"],"UNKNOWN");self.assertEqual(r["reason"],reason)
        self.assertEqual(run(fixture(),remove="CAPTURE_ANCHOR")["reason"],"CAPTURE_AUTHENTICATION_UNKNOWN")
        self.assertEqual(run(fixture(),writer="9"*64)["reason"],"WRITER_NOT_INDEPENDENTLY_APPROVED")

    def test_derived_child_hash_and_quote_timing_fail_closed(self):
        z=fixture()
        context=z[2]["envelope"]["contexts"][SYMBOL]["input_ids"][0]
        child=z[2]["envelope"]["records"][context]["child_ids"][0]
        z[2]["values"][child][4]+=0.05
        self.assertEqual(run(z)["reason"],"BAR_HASH_MISMATCH")
        z=fixture()
        z[1]["quote"].update(exchange_ts=END+150,received_ts=END+170)
        z[1]["reprice_candidate"]["quote_ts"]=END+150
        z[1]["invalidation"]["through_ts"]=END+170
        self.assertEqual(run(z)["reason"],"EXECUTABLE_QUOTE_OR_CLOCK_UNKNOWN")
        z=fixture();z[1]["bars"][0]["known_ts"]=END # theoretical close isn't receipt.
        self.assertEqual(run(z)["reason"],"FIRST_M1_HASHED_VALUES_MISMATCH")
        z=fixture();z[1]["quote"]["available_contracts"]=0
        self.assertEqual(run(z)["reason"],"EXECUTABLE_QUOTE_OR_CLOCK_UNKNOWN")
        z=fixture();z[5]["first_quote_proof_id"]=None
        self.assertEqual(run(z)["reason"],"FOLLOWUP_PATH_AUTHENTICATION_UNKNOWN")

if __name__=="__main__":unittest.main(verbosity=2)
