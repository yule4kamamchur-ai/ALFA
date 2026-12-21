import json,time,unittest
from dataclasses import asdict,replace
from unittest.mock import patch
import packet
import sidecar as s

def pin(n): return f"{n:040x}"
NOW=1797834067242
RUN="50742148334"
INST="9"*32

def make_event(g=NOW,rid=RUN,k=1):
    state={"exchange":"MEXC","updated_ts":g,"main_status":"OK","main_profile":"V168_PROFIT_5_7",
        "alfa_runtime":{"project":"ALFA","schema":1,"mode":"PAPER","instance":INST},
        "health":{"status":"OK","source":"GITHUB_ACTIONS","run_id":rid,"run_attempt":"1"},
        "manual_control":{"mode":"DISABLED"},
        "main_summary":{"asof_ts":g,"mode":"PAPER_SEPARATE_ACCOUNT",
            "decision_audit":{"asof_ts":g,"status":"OBSERVED","version":"ALFA_DECISION_COVERAGE_1",
                              "observer_errors":0,"symbols":0,"raw_candidates":1,"target_count":0}}}
    data=(packet.canonical(state),b'{"synthetic_memory_never_publish":true}',b'{"synthetic_events_never_publish":true}')
    trace=[{"version":"ALFA_DECISION_COVERAGE_1","asof_ts":g,"market":{},"route_results":{},
            "raw_candidates":[{"id":"SYNTHETIC_PRIVATE_PAYLOAD_DO_NOT_LOG"}],"targets":[]}]
    ctx=packet.FixtureContext(s.SRC_REPO_ID,"refs/heads/main",s.SRC_WORKFLOW,s.SRC_RELEASE,rid,1,INST,True,False)
    w=packet.FixtureReadback(s.SRC_REPO_ID,s.SRC_RUNTIME,pin(k+100),rid,1,"VERIFIED_POST_PUSH_READBACK",
                             g,*map(packet.digest,data))
    pi=packet.prepare(ctx,w,*data,trace)
    source=s.VerifiedSource("DETACHED_VERIFIED_PERSIST_FIXTURE",s.SRC_REPO_ID,s.SRC_WORKFLOW,s.SRC_RELEASE,
        s.SRC_RUNTIME,rid,1,g,INST,pin(k+100),pin(k+99),pin(k+600),*map(packet.digest,data),"8"*32,pi.sha256,"VERIFIED_POST_PUSH_READBACK")
    return source,pi

class Journal:
    def __init__(self):
        self.head=pin(1);self.rows={};self.change={};self.counter=1
        self.posts=0;self.preflights=0;self.readbacks=0
class Writer:
    role="DETACHED_APPEND_FIXTURE"
    def __init__(self,j):
        self.j=j;self.fail=None
    def append(self,r,old,p,budget):
        j=self.j;j.posts+=1
        assert 0<budget<=6 and r==s.Receiver()
        assert set(j.rows).isdisjoint({p.path})
        if self.fail=="cas_race":j.head=pin(88)
        if self.fail=="405":raise OSError("SYNTHETIC_PRIVATE_PROVIDER_ERROR_SHOULD_NOT_LEAK")
        if self.fail=="program":raise RuntimeError("SYNTHETIC_PRIVATE_PROVIDER_ERROR_SHOULD_NOT_LEAK")
        if j.head!=old:return s.AppendAck(r,"CONFLICT",j.head)
        j.counter+=1;new=pin(j.counter)
        j.rows[p.path]=(p.body,new)
        j.change[new]=(old,p.path)
        j.head=new
        if self.fail=="lost_ack":raise TimeoutError("SYNTHETIC_PRIVATE_PROVIDER_ERROR_SHOULD_NOT_LEAK")
        ack=s.AppendAck(r,"CREATED",new)
        return replace(ack,commit=old) if self.fail=="old_ack" else ack
class Reader:
    role="DETACHED_READONLY_FIXTURE"
    def __init__(self,j):
        self.j=j;self.pre={};self.after={}
    def preflight(self,r,path,budget):
        j=self.j;j.preflights+=1
        assert r==s.Receiver() and 0<budget<=6
        have=j.rows.get(path)
        d=None if have is None else s.ObservedLeaf("100644",packet.digest(have[0]),have[1])
        return replace(s.Snapshot(r,True,j.head,d,have is None),**self.pre)
    def readback(self,r,version,path,budget):
        j=self.j;j.readbacks+=1
        assert r==s.Receiver() and 0<budget<=6
        old,seen=j.change[version]
        assert seen==path and j.rows[path][1]==version
        return replace(s.IndependentReadback(r,True,"DETACHED_INDEPENDENT_FIXTURE",version,(old,),
            (path,),True,True,"100644",packet.digest(j.rows[path][0])),**self.after)

class Cases(unittest.TestCase):
    def setUp(self):
        self.j=Journal();self.writer=Writer(self.j);self.reader=Reader(self.j)
        self.source,self.body=make_event()
    def deliver(self,**kw):
        p={"paper_exit":0,"source":self.source,"packet":self.body,"receiver":s.Receiver(),"writer":self.writer,
           "reader":self.reader,"now_ms":NOW,"deadline":time.monotonic()+2.}
        return s.deliver(**{**p,**kw})
    def test_oversized_native_numeric_stays_typed_missing_with_no_unbounded_conversion(self):
        sym="SOL_USDT"
        raw=json.loads(self.body.body);trace=raw["trace"]
        trace["market"]={sym:{"quote_fresh":True,"quote":{"quote_ts":NOW-1,"quote_valid":True,"bid":10**400,"ask":12}}}
        raw["trace_sha256"]=packet.digest(packet.canonical(trace))
        data=packet.canonical(raw)
        out=self.deliver(source=replace(self.source,sealed_packet_sha256=packet.digest(data)),
                         packet=replace(self.body,sha256=packet.digest(data),body=data))
        self.assertEqual((out.paper_exit,out.public_status),(0,"CREATED_FIXTURE_ONLY"))
        stored=json.loads(self.j.rows[out.private_receipt.receiver_path][0])
        m=stored["market"][sym]
        self.assertEqual(m["quote_status"],"UNKNOWN_OR_STALE")
        self.assertIsNone(m["quote"]["bid"]);self.assertIsNone(m["spread"])
        self.assertNotIn("0"*100,str(stored))

    def test_pretransport_projection_exceptions_do_not_change_exit_or_call_authorities(self):
        for exc in (OverflowError("PRIVATE_MEMORY_MARKER"),RuntimeError("PRIVATE_MEMORY_MARKER")):
            with self.subTest(exception=type(exc)),patch.object(s,"project",side_effect=exc):
                out=self.deliver()
                self.assertEqual((out.paper_exit,out.public_status),(0,"PAPER_ONLY_SOURCE_OR_SCOPE_UNVERIFIED"))
                self.assertNotIn("PRIVATE_MEMORY_MARKER",repr(out));self.assertIsNone(out.private_receipt)
                self.assertEqual((self.j.preflights,self.j.posts,self.j.readbacks),(0,0,0))

    def test_created_only_after_distinct_authority_private_readback(self):
        r=self.deliver()
        self.assertEqual((r.paper_exit,r.public_status),(0,"CREATED_FIXTURE_ONLY"))
        self.assertEqual((self.j.preflights,self.j.posts,self.j.readbacks),(1,1,1))
        self.assertNotIn("receiver_path",repr(r))
        self.assertNotIn("SYNTHETIC_PRIVATE_PAYLOAD",repr(r))
        self.assertIsNotNone(r.private_receipt)
        i=r.private_receipt
        self.assertEqual((i.source_runtime_commit,i.source_run_id,i.source_generation_ms),
                         (self.source.runtime_commit,self.source.run_id,NOW))
        stored=self.j.rows[i.receiver_path][0]
        self.assertEqual(i.payload_sha256,packet.digest(stored))
        self.assertNotEqual(i.payload_sha256,self.body.sha256)
        self.assertNotIn(b"SYNTHETIC_PRIVATE_PAYLOAD_DO_NOT_LOG",stored)
        self.assertEqual(i.coverage,"MODEL_CAPTURE_ONLY_EVENTS_MISSING")
        self.assertEqual(i.receiver_path,f"{s.PATH_PREFIX}/{INST}/{NOW}.json")
    def test_exact_duplicate_readonly_and_different_attempt_same_generation_conflict(self):
        a=self.deliver(); b=self.deliver()
        self.assertEqual((a.public_status,b.public_status),("CREATED_FIXTURE_ONLY","DEDUP_PRIOR_FIXTURE_ONLY"))
        self.assertEqual((self.j.preflights,self.j.posts,self.j.readbacks),(2,1,2))
        self.assertEqual(a.private_receipt.receiver_commit,b.private_receipt.receiver_commit)
        src,body=make_event(NOW,"50800000001",2)
        c=self.deliver(source=src,packet=body)
        self.assertEqual(c.public_status,"PAPER_ONLY_GENERATION_CONFLICT")
        self.assertEqual(self.j.posts,1);self.assertIsNone(c.private_receipt)
    def test_three_chronological_fixture_generations_are_distinct_readback_receipts(self):
        got=[]
        for i in range(3):
            ts=NOW+i*120000
            src,body=make_event(ts,str(int(RUN)+i),i+1)
            r=self.deliver(source=src,packet=body,now_ms=ts+20000)
            self.assertEqual(r.public_status,"CREATED_FIXTURE_ONLY")
            got.append(r.private_receipt)
        self.assertEqual((self.j.preflights,self.j.posts,self.j.readbacks),(3,3,3))
        self.assertEqual(len({r.receiver_path for r in got}),3)
        self.assertEqual(len({r.source_runtime_commit for r in got}),3)
    def test_absent_not_proved_private_identity_and_unsafe_existing_no_post(self):
        negatives=({"exact_leaf_absent":False},{"private":False},{"head":"not-oid"},
                   {"receiver":s.Receiver(rid=9021001)},
                   {"leaf":s.ObservedLeaf("120000",self.body.sha256,pin(99)),"exact_leaf_absent":False},
                   {"leaf":s.ObservedLeaf("100644",self.body.sha256,pin(99)),"exact_leaf_absent":True})
        for kw in negatives:
            with self.subTest(kw=kw):
                self.reader.pre=kw
                self.assertEqual(self.deliver().public_status,"PAPER_ONLY_PRIVATE_COVERAGE_GAP")
        self.assertEqual(self.j.posts,0)
    def test_public_side_only_has_status_when_405_stale_CAS_program_error_or_ack_mismatch(self):
        for mode in ("405","cas_race","program","old_ack"):
            with self.subTest(mode=mode):
                self.setUp(); self.writer.fail=mode
                r=self.deliver()
                self.assertEqual((r.paper_exit,r.public_status),(0,"PAPER_ONLY_PRIVATE_COVERAGE_GAP"))
                self.assertIsNone(r.private_receipt)
                self.assertNotIn("PRIVATE_PROVIDER_ERROR",repr(r));self.assertEqual(self.j.posts,1)
                self.assertEqual(self.j.readbacks,0)
    def test_ambiguous_actual_fixture_write_no_retry_later_can_only_dedup(self):
        self.writer.fail="lost_ack";first=self.deliver()
        self.assertEqual(first.public_status,"PAPER_ONLY_PRIVATE_COVERAGE_GAP")
        self.assertEqual((self.j.posts,len(self.j.rows),self.j.readbacks),(1,1,0))
        second=self.deliver()
        self.assertEqual(second.public_status,"DEDUP_PRIOR_FIXTURE_ONLY")
        self.assertEqual(self.j.posts,1)
    def test_readback_wrong_actor_scope_commit_parent_tree_or_leaf_never_positive(self):
        for after in ({"private":False},{"source_mode":"UNVERIFIED"},{"receiver":s.Receiver(rid=9021001)},
          {"commit":pin(27)},{"parents":(pin(999),)},{"changed_paths":("alternate",)},
          {"leaf_mode":"120000"},{"leaf_sha256":"7"*64},{"head_contains_commit":False},
          {"parent_leaf_absent":False}):
            with self.subTest(change=after):
                self.setUp();self.reader.after=after
                r=self.deliver()
                self.assertEqual(r.public_status,"PAPER_ONLY_PRIVATE_COVERAGE_GAP")
                self.assertEqual(self.j.posts,1);self.assertEqual(self.j.readbacks,1)
    def test_duplicate_also_requires_verified_original_single_append(self):
        self.deliver()
        self.reader.after={"parent_leaf_absent":False}
        r=self.deliver()
        self.assertEqual(r.public_status,"PAPER_ONLY_PRIVATE_COVERAGE_GAP")
        self.assertEqual(self.j.posts,1)
    def test_unverified_paper_persist_release_code_scope_or_stale_clock_cannot_use_sink(self):
        for src in (replace(self.source,commit_status="LOCAL_ONLY"),replace(self.source,run_attempt=True),
                    replace(self.source,runtime_commit=pin(55)),replace(self.source,repo_id=9021001),
                    replace(self.source,release=pin(88)),replace(self.source,producer_mode="PRODUCTION"),
                    replace(self.source,state_sha256="9"*64),replace(self.source,parent=pin(101))):
            with self.subTest(src=src.producer_mode):
                self.assertEqual(self.deliver(source=src).public_status,"PAPER_ONLY_SOURCE_OR_SCOPE_UNVERIFIED")
        self.assertEqual(self.deliver(now_ms=NOW+120001).public_status,"PAPER_ONLY_SOURCE_OR_SCOPE_UNVERIFIED")
        f=self.deliver(paper_exit=17)
        self.assertEqual((f.paper_exit,f.public_status),(17,"PAPER_ONLY_SOURCE_UNVERIFIED"))
        self.assertEqual((self.j.posts,self.j.preflights),(0,0))
    def test_body_target_provenance_and_public_mirror_cannot_enter_journal(self):
        d=json.loads(self.body.body)
        d["trace_sha256"]="0"*64
        invalid=packet.canonical(d)
        for v in (replace(self.body,body=invalid,sha256=packet.digest(invalid)),
                  replace(self.body,destination_path="public/feed.json"),
                  replace(self.body,destination_ref="refs/heads/main"),
                  replace(self.body,body=b'{"scope":"PUBLIC_SCAN_HEALTH_MIRROR_ONLY"}',
                          sha256=packet.digest(b'{"scope":"PUBLIC_SCAN_HEALTH_MIRROR_ONLY"}'))):
            with self.subTest(scope=v.destination_ref):
                self.assertEqual(self.deliver(packet=v).public_status,"PAPER_ONLY_SOURCE_OR_SCOPE_UNVERIFIED")
        self.assertEqual(self.deliver(receiver=s.Receiver(rid=9021001,repo="fixture-owner/synthetic-shadow-journal")).public_status,
                         "PAPER_ONLY_SOURCE_OR_SCOPE_UNVERIFIED")
        self.assertEqual((self.j.posts,self.j.preflights),(0,0))
    def test_resealed_coherent_private_payload_cannot_replace_same_runner_capture_seal(self):
        d=json.loads(self.body.body)
        d["trace"]["raw_candidates"]=[{"id":"different valid candidate"}]
        d["trace_sha256"]=packet.digest(packet.canonical(d["trace"]))
        raw=packet.canonical(d)
        altered=replace(self.body,body=raw,sha256=packet.digest(raw))
        r=self.deliver(packet=altered)
        self.assertEqual(r.public_status,"PAPER_ONLY_SOURCE_OR_SCOPE_UNVERIFIED")
        self.assertEqual((self.j.posts,self.j.preflights),(0,0))

    def test_no_authority_or_total_budget_exhaustion_isolated_and_never_retried(self):
        self.assertEqual(self.deliver(reader=self.writer).public_status,"PAPER_ONLY_NO_PRIVATE_AUTHORITY")
        clocks=iter((10.,10.5,16.01))
        r=self.deliver(deadline=99.,clock=lambda:next(clocks))
        self.assertEqual(r.public_status,"PAPER_ONLY_PRIVATE_COVERAGE_GAP")
        self.assertEqual(self.j.preflights,1);self.assertEqual(self.j.posts,0)
        clocks=iter((10.,9.9))
        self.assertEqual(self.deliver(deadline=12.,clock=lambda:next(clocks)).public_status,"PAPER_ONLY_PRIVATE_COVERAGE_GAP")
        self.assertEqual(self.j.preflights,1);self.assertEqual(self.j.posts,0)

if __name__=="__main__":unittest.main()
