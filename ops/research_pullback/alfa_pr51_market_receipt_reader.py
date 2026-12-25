"""OFF-only PR51 source eligibility reader for authenticated private ALFA receipts.
No trading, sizing, candidate generation, file/network I/O or P&L.  This reader
does not authenticate Git or the provider: grants and an independently reviewed
writer SHA must come from a trusted caller, never the supplied packet itself.
Values are detached exact normalized OHLCV tuples keyed by receipt hash. Missing
child/raw membership/clock, decision lineage, quote size or path proof stays UNKNOWN.
Reuse existing PR51 identity and the exact writer canonical hashing helpers.
"""
from types import SimpleNamespace
from alfa_market_receipt_provenance import VERSION as CAPTURE_VERSION,STEPS,MAX_BYTES,MAX_RECORDS,encoded,sha,bar_tuple
from alfa_native_abcd_prospective import identity,clock,number,IDENTITY

VERSION="ALFA_PR51_CAUSAL_SOURCE_READER_OFF_1"
A_REASONS=("ALFA_PRIMARY_NET_TP_LT_10","ALFA_PRIMARY_NET_RR_LT_1_93")
M1=60000

def need(ok,reason):
    if not ok:raise ValueError(reason)
def h(x,n=64):
    return type(x) is str and len(x)==n and any(c!="0" for c in x) and all(c in "0123456789abcdef" for c in x)
def literal(x):
    return type(x) is str and 0<len(x)<=256
def ordered(a,b):
    return a[0]<=b[0] and a[1]<=b[1]
def clk(x):
    need(type(x) is list and len(x)==2 and clock(x[0]) and x[0]>=10**12 and type(x[1]) is int and x[1]>0,"ACTUAL_CLOCK_UNKNOWN")
    return x
def proof(grants,role,body):
    return type(grants) is frozenset and (role,sha(body)) in grants
def valid_pair(a,b):
    return identity(a) and identity(b) and all(a[k]==b[k] for k in ("symbol","side","event_id","signal_id","route","schema","order_type","stop","tp"))
def result(status,reason,**more):
    return {"version":VERSION,"active":False,"status":status,"reason":reason,"execution":None,"pnl":None,**more}

class Capture:
    """Validate only the relevant attested receipt graph, not a second parser.
    The grant authenticates the immutable anchor and reviewed writer execution,
    including raw-to-parsed membership; a digest by itself is not this grant.
    """
    def __init__(self,pack,approved_writer_sha,asof,grants):
        self.m=pack["manifest"];self.e=pack["envelope"];self.v=pack["values"];self.frames=pack["context_frames"];self.memo={}
        m,e,v,fr=self.m,self.e,self.v,self.frames
        need(type(m) is dict and type(e) is dict and type(v) is dict and type(fr) is dict,"CAPTURE_SCHEMA_UNKNOWN")
        need(h(approved_writer_sha) and m.get("writer_sha256")==approved_writer_sha,"WRITER_NOT_INDEPENDENTLY_APPROVED")
        need(m.get("schema")=="ALFA_PR51_CAPTURE_ANCHOR_1" and m.get("project")=="ALFA" and m.get("mode")=="PAPER"
             and m.get("population") in ("PAPER_RECEIPTS","DETACHED_REPLAY","SYNTHETIC_ONLY")
             and literal(m.get("instance")) and all(h(m.get(k),40) for k in ("source_build","runtime_ref","state_blob","stage_blob"))
             and type(m.get("source_run")) is int and m["source_run"]>0 and type(m.get("attempt")) is int and m["attempt"]==1,"CAPTURE_SCOPE_UNKNOWN")
        need(e.get("version")==CAPTURE_VERSION and e.get("clock_semantics")=="DECODE_RETURN_AND_PARSE_COMPLETE"
             and e.get("source_build")==m["source_build"] and type(e.get("source_run")) is int and e["source_run"]==m["source_run"]
             and e.get("native_asof")==m.get("native_asof"),"CAPTURE_RUN_MISMATCH")
        need(type(e.get("records")) is dict and type(e.get("batches")) is dict and type(e.get("series")) is dict
             and type(e.get("contexts")) is dict and type(e.get("targets")) is dict
             and len(e["records"])<=MAX_RECORDS and len(v)<=MAX_RECORDS and len(e["targets"])<=10000
             and len(encoded(e))<=MAX_BYTES and len(encoded(v))<=MAX_BYTES and len(encoded(fr))<=MAX_BYTES
             and all(h(m.get(k)) for k in ("envelope_sha256","bar_values_sha256","context_frames_sha256"))
             and m["envelope_sha256"]==sha(e) and m["bar_values_sha256"]==sha(v) and m["context_frames_sha256"]==sha(fr),
             "CAPTURE_BODY_MISMATCH")
        need(m.get("raw_membership")=="INDEPENDENTLY_VERIFIED_EXACT_WRITER" and proof(grants,"CAPTURE_ANCHOR",m),"CAPTURE_AUTHENTICATION_UNKNOWN")
        self.start,self.finish=clk(e["capture_started"]),clk(e["capture_finished"])
        need(clock(e.get("native_asof")) and clock(m.get("persisted_ms")) and clock(asof)
             and ordered(self.start,self.finish) and self.finish[0]<=m["persisted_ms"]<=asof,"CAPTURE_CLOCK_UNKNOWN")
    def within(self,x):
        x=clk(x);need(ordered(self.start,x) and ordered(x,self.finish),"CLOCK_OUTSIDE_CAPTURE");return x
    def record(self,rid,visiting=frozenset()):
        if rid in self.memo:return self.memo[rid]
        need(h(rid) and rid not in visiting,"RECEIPT_GRAPH_INVALID")
        r=self.e["records"].get(rid);q=self.v.get(rid)
        need(type(r) is dict and sha(r)==rid and type(q) is list and len(q)==6,"RECEIPT_OR_BAR_VALUES_UNKNOWN")
        need(type(r.get("symbol")) is str and r.get("tf") in STEPS and type(r.get("open_ms")) is int,"RECEIPT_SCOPE_UNKNOWN")
        ts=r["open_ms"];step=STEPS[r["tf"]];known=self.within(r["known"])
        need(ts>0 and ts%step==0 and ts+step<=known[0] and type(q[0]) is int and q[0]==ts
             and all(number(x) for x in q[1:]),"BAR_CLOCK_OR_GEOMETRY_UNKNOWN")
        values=bar_tuple(SimpleNamespace(ts=q[0],open=q[1],high=q[2],low=q[3],close=q[4],volume=q[5]))
        need(sha(values)==r["bar_sha256"],"BAR_HASH_MISMATCH")
        children=r.get("child_ids");bid=r.get("batch_id")
        need(type(children) is list and len(children)<=240,"RECEIPT_GRAPH_INVALID")
        if bid is not None:
            b=self.e["batches"].get(bid)
            need(not children and h(bid) and type(b) is dict and sha(b)==bid and b.get("venue")=="MEXC_FUTURES_REST"
                 and b.get("symbol")==r["symbol"] and b.get("tf")==r["tf"]
                 and h(b.get("request_sha256")) and h(b.get("decoded_payload_sha256")) and h(b.get("parsed_bar_hashes_sha256"))
                 and type(b.get("parsed_count")) is int and b["parsed_count"]>0,"DIRECT_BATCH_UNKNOWN")
            received=self.within(b["receive"]);parsed=self.within(b["known"])
            need(parsed==known and ordered(received,parsed) and type(b.get("start_sec")) is int and type(b.get("end_sec")) is int
                 and type(b.get("native_cutoff_ms")) is int and 0<b["start_sec"]<b["end_sec"]==b["native_cutoff_ms"]//1000
                 and b["start_sec"]*1000<=ts and ts+step<=b["native_cutoff_ms"] and ts+step<=received[0],"DIRECT_RECEIVE_OR_CUTOFF_UNKNOWN")
        else:
            need(children and len(set(children))==len(children),"DERIVED_CHILDREN_UNKNOWN")
            seq=[self.record(cid,visiting|{rid}) for cid in children]
            src=seq[0][0]["tf"];span=STEPS[src]
            need(span<step and step%span==0 and len(seq)==step//span and all(c["symbol"]==r["symbol"] and c["tf"]==src
                 and c["open_ms"]==ts+i*span and ordered(c["known"],known) for i,(c,_) in enumerate(seq)),"DERIVED_CLOCK_OR_GRID_UNKNOWN")
            x=[v for _,v in seq];expected=[ts,x[0][1],max(a[2] for a in x),min(a[3] for a in x),x[-1][4],sum(a[5] for a in x)]
            need(values==expected,"DERIVED_GEOMETRY_MISMATCH")
        self.memo[rid]=(r,values)
        return self.memo[rid]
    def selected(self,symbol,tf,open_ms,rid):
        rows=self.e["series"].get(symbol,{}).get(tf)
        need(type(rows) is list,"SELECTED_SERIES_UNKNOWN")
        hits=[x for x in rows if type(x) is dict and x.get("open_ms")==open_ms]
        need(len(hits)==1 and hits[0].get("receipt_id")==rid,"SELECTED_RECEIPT_MISSING_OR_DUPLICATE")
        r,v=self.record(rid)
        need(r["symbol"]==symbol and r["tf"]==tf and r["open_ms"]==open_ms and hits[0].get("bar_sha256")==r["bar_sha256"],"SELECTED_HASH_MISMATCH")
        return r,v
    def context(self,sym,before):
        c=self.e["contexts"].get(sym);f=self.frames.get(sym)
        need(type(c) is dict and c.get("status")=="OBSERVED" and type(f) is dict and f.get("status")=="OBSERVED"
             and c.get("frame_sha256")==sha(f),"CONTEXT_SOURCE_UNKNOWN")
        known=self.within(c["known"]);computed=self.within(c["computed"])
        step,hour=STEPS["Min15"],STEPS["Min60"];end=c.get("theoretical_asof")
        need(clock(end) and end%step==0 and end<=self.e["native_asof"],"CONTEXT_THEORETICAL_CUTOFF_UNKNOWN")
        anchor=end-3*step;start=min(anchor//hour*hour-4*hour,anchor-9*step)
        ids=c.get("input_ids");times=list(range(start,end,step))
        need(known==computed and ordered(known,before) and f.get("asof")==end==c.get("theoretical_asof")
             and type(ids) is list and len(ids)==len(times) and len(set(ids))==len(ids),"CONTEXT_CLOCK_OR_WINDOW_UNKNOWN")
        for t,rid in zip(times,ids):
            r,_=self.record(rid)
            need(r["symbol"]==sym and r["tf"]=="Min15" and r["open_ms"]==t and ordered(r["known"],known),"CONTEXT_LINEAGE_UNKNOWN")
        return known

def quote(q,symbol,decision,after):
    need(type(q) is dict and q.get("symbol")==symbol and q.get("size_source")=="NATIVE_EXECUTABLE_CONTRACTS"
         and all(number(q.get(k)) and q[k]>0 for k in ("bid","ask","available_contracts")) and q["bid"]<=q["ask"]
         and clock(q.get("exchange_ts")) and clock(q.get("received_ts")) and after<q["exchange_ts"]<=q["received_ts"]<=decision
         and decision-q["exchange_ts"]<=M1,"EXECUTABLE_QUOTE_OR_CLOCK_UNKNOWN")

def read_pr51_source(initial,followup,initial_pack,followup_pack,lineage0,lineage1,*,approved_writer_sha,asof,grants=frozenset()):
    """A/B decision inputs only. UNKNOWN and WAIT never become rejects or trades.
    Trusted separate grant D0_NATIVE_RECEIPT authenticates actual native final
    refusal, source target→native UID, actual signal/decision clocks and funded
    A quote. FOLLOWUP_NATIVE_PATH authenticates exact first executable quote,
    invalidation/path and real B decision clock; it is not just OHLC hindsight.
    This does not replace PR51 source/funded/native L1–10 callbacks.
    """
    try:
        need(clock(asof),"CUTOFF_UNKNOWN")
        need(type(initial) is dict and set(initial)=={"candidate","native_expiry_ts","native_final_reason","all_nonmonetary_gates_verified"},"D0_INPUT_SCHEMA_UNKNOWN")
        a=initial["candidate"];t=a["decision_ts"];sym=a["symbol"]
        need(identity(a) and a["order_type"]=="MARKET" and a.get("origin") in ("NATIVE_DETECTOR","NATIVE_BASE")
             and a.get("frozen")==[a[k] for k in IDENTITY] and clock(t) and clock(initial["native_expiry_ts"])
             and t<initial["native_expiry_ts"] and initial["native_final_reason"] in A_REASONS
             and initial["all_nonmonetary_gates_verified"] is True,"D0_NATIVE_FINAL_RECEIPT_UNKNOWN")
        c=Capture(initial_pack,approved_writer_sha,asof,grants);l=lineage0
        need(type(l) is dict and l.get("schema")=="PR51_D0_NATIVE_LINEAGE_1" and l.get("anchor_sha256")==sha(c.m)
             and l.get("initial_sha256")==sha(initial) and l.get("candidate_id")==a["candidate_id"]
             and l.get("event_id")==a["event_id"] and l.get("signal_id")==a["signal_id"] and literal(l.get("target_id"))
             and literal(l.get("native_final_receipt_id")) and literal(l.get("signal_receipt_id")) and literal(l.get("quote_receipt_id"))
             and proof(grants,"D0_NATIVE_RECEIPT",l),"D0_NATIVE_LINEAGE_UNKNOWN")
        signal=c.within(l["signal_clock"]);decision=c.within(l["decision_clock"])
        target=c.e["targets"].get(l["target_id"])
        need(type(target) is dict and target.get("symbol")==sym,"D0_TARGET_LINEAGE_UNKNOWN")
        target_known=c.within(target["target_known"])
        need(ordered(signal,target_known) and ordered(target_known,decision) and a.get("signal_known_ts")==signal[0] and t==decision[0]
             and t<=asof,"D0_ACTUAL_DECISION_CLOCK_UNKNOWN")
        context_known=c.context(sym,target_known)
        need(l.get("context_frame_sha256")==c.e["contexts"][sym]["frame_sha256"],"D0_CONTEXT_LINEAGE_UNKNOWN")
        qa=l["quote"];quote(qa,sym,t,signal[0]-1)
        need(all(number(a.get("funded",{}).get(k)) and a["funded"][k]>0 for k in ("qty","contracts","contract_size","step","tick"))
             and qa["exchange_ts"]==a["quote_ts"] and qa["available_contracts"]>=a["funded"]["contracts"],"D0_EXECUTABLE_SIZE_UNKNOWN")
        first=t//M1*M1+M1;end=first+M1
        if followup is None:
            return result("WAIT","FIRST_FULL_M1_NOT_CLOSED") if asof<end else result("UNKNOWN","FOLLOWUP_RECEIPT_UNKNOWN")
        need(type(followup) is dict and set(followup)=={"asof","bars","quote","reprice_candidate","coverage","first_quote_after_confirmation","invalidation"},"FOLLOWUP_INPUT_SCHEMA_UNKNOWN")
        d=Capture(followup_pack,approved_writer_sha,asof,grants);b=followup["reprice_candidate"];now=followup["asof"];k=lineage1
        need(c.m["instance"]==d.m["instance"] and c.m["source_build"]==d.m["source_build"] and c.m["population"]==d.m["population"] and d.e["source_run"]!=c.e["source_run"]
             and valid_pair(a,b) and b.get("decision_ts")==now and clock(now) and t<now<=min(initial["native_expiry_ts"],t+5*M1)
             and b.get("signal_known_ts")==a["signal_known_ts"] and b.get("origin")==a["origin"] and b.get("frozen")==[b[j] for j in IDENTITY]
             and all(number(b.get("funded",{}).get(j)) and b["funded"][j]==a["funded"][j] for j in ("qty","contracts","contract_size","step","tick")),"FOLLOWUP_EVENT_OR_DEADLINE_UNKNOWN")
        need(type(k) is dict and k.get("schema")=="PR51_FOLLOWUP_NATIVE_LINEAGE_1" and k.get("anchor_sha256")==sha(d.m)
             and k.get("D0_lineage_sha256")==sha(l) and k.get("followup_sha256")==sha(followup)
             and k.get("parent_candidate_id")==a["candidate_id"] and k.get("candidate_id")==b["candidate_id"]
             and k.get("event_id")==a["event_id"] and literal(k.get("quote_receipt_id")) and literal(k.get("path_receipt_id"))
             and literal(k.get("first_quote_proof_id")) and h(k.get("m1_receipt_id"))
             and proof(grants,"FOLLOWUP_NATIVE_PATH",k),"FOLLOWUP_PATH_AUTHENTICATION_UNKNOWN")
        bd=d.within(k["decision_clock"])
        need(bd[0]==now and d.start[0]>=t and now<=asof,"FOLLOWUP_ACTUAL_DECISION_CLOCK_UNKNOWN")
        r,v=d.selected(sym,"Min1",first,k["m1_receipt_id"]);known=r["known"]
        need(end<=known[0] and ordered(known,bd),"FIRST_M1_RECEIPT_CLOCK_UNKNOWN")
        rows=followup.get("bars")
        need(type(rows) is list and len(rows)==1,"FIRST_M1_SOURCE_NOT_EXACT")
        bar=rows[0]
        need(type(bar) is dict and bar.get("ts")==first and bar.get("known_ts")==known[0]
             and all(number(bar.get(x)) and bar[x]==v[i] for i,x in enumerate(("open","high","low","close"),1)),"FIRST_M1_HASHED_VALUES_MISMATCH")
        qb=followup["quote"];quote(qb,sym,now,known[0])
        need(qb["exchange_ts"]==b["quote_ts"] and qb["available_contracts"]>=a["funded"]["contracts"] and qb["available_contracts"]>=b["funded"]["contracts"]
             and followup.get("coverage")=="COMPLETE_RECEIPTS"
             and followup.get("first_quote_after_confirmation")=={"status":"FIRST_USABLE_QUOTE","after_ts":known[0]}
             and (type(followup.get("invalidation")) is dict and followup["invalidation"].get("from_ts")==t
                  and followup["invalidation"].get("through_ts")==qb["received_ts"] and followup["invalidation"].get("status") in ("TOUCH","NO_TOUCH")),"FOLLOWUP_EXECUTABLE_PATH_UNKNOWN")
        return result("SOURCE_READY_ONLY","CALL_EXISTING_PR51_WITH_INDEPENDENT_FUNDED_VERIFIERS",
                      population=c.m["population"],event_id=a["event_id"],A_candidate_id=a["candidate_id"],
                      B_candidate_id=b["candidate_id"],D0=t,D1=now,context_known_ms=context_known[0],
                      first_M1_open_ms=first,first_M1_known_ms=known[0],initial_sha256=sha(initial),
                      followup_sha256=sha(followup))
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RecursionError,OverflowError) as e:
        return result("UNKNOWN",str(e)[:160] if type(e) is ValueError else "MALFORMED_OR_MISSING_RECEIPT")
