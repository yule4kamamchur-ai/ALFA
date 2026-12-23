"""Optional private, passive ST_M15_MARKET_COUNTER_CONFIRM_V1 capture.

No filesystem/network/orders or primary book mutations. Caller must verify
committed native state and persist returned checkpoint privately, atomically.
Do not extend the existing ALFA_DECISION_COVERAGE_1 strict transport schema.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from hashlib import sha256
import json
import os
from research.st_m15_counter_confirm import evaluate, stamp, MINUTE, number, night

FLAG = "ALFA_M1_COUNTER_CONFIRM_OBSERVER"
VERSION = "ALFA_M1_COUNTER_CONFIRM_PRIVATE_OBSERVER_V1"
_CAPTURE = ContextVar("alfa_m1_confirmation_private", default=None)

def enabled():
    return os.getenv(FLAG, "").strip().lower() == "true"

def _canonical(row):
    return json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()

@contextmanager
def capture_private(instance, checkpoint, *, receipts=None):
    """Authenticated private owner supplies verified checkpoint and optional
    complete quote/gate receipt batches. This scope does NOT write anything.
    Only publish after ordinary PAPER committed snapshot/run identity verifies.
    """
    if _CAPTURE.get() is not None:
        invalidate_capture()
        raise ValueError("nested private capture")
    if not isinstance(instance,str) or not instance:
        raise ValueError("instance required")
    if (not isinstance(checkpoint,dict) or checkpoint.get("version")!=VERSION
        or checkpoint.get("instance")!=instance):
        raise ValueError("explicit initialized private checkpoint required")
    stage=dict(checkpoint=deepcopy(checkpoint),receipts=deepcopy(receipts or {}),observations=[],hook_seen=False,capture_failed=False)
    token=_CAPTURE.set(stage)
    try:
        yield stage
    except BaseException:
        invalidate_capture()
        raise
    finally:
        _CAPTURE.reset(token)

def invalidate_capture():
    """Sticky invalidation: no stage from a failed/duplicate native hook."""
    stage=_CAPTURE.get()
    if stage is not None:
        stage.update(capture_failed=True,hook_seen=False,checkpoint=None,observations=[])

def initial_checkpoint(instance):
    """Only for a new separate observer namespace, not an existing book."""
    return dict(version=VERSION,instance=instance,last_ts=None,events={},source_gap=False)

def _bar(data,symbol,start,now):
    row=data.get(symbol)
    if row is None:return None
    found=[b for b in row[2] if getattr(b,"ts",None)==start]
    if len(found)!=1:return None
    b=found[0]
    return dict(symbol=symbol,venue="MEXC",start_ts=start,end_ts=start+MINUTE,
                received_ts=now,closed=True,open=b.open,close=b.close)

def _candidate(p,active,now,instance):
    if p.get("v167_route")!="ST_M15_CONTROL" or p.get("order_type")!="MARKET":return None
    side=p.get("side");ctx=p.get("v178_context") or {};local=ctx.get("local_side")
    if type(side) is not int or type(local) is not int or side not in (-1,1) or local!=-side:return None
    event=p.get("signal_event_key");sig=p.get("signal_id");symbol=p.get("symbol")
    if not all(isinstance(x,str) and x for x in (event,sig,symbol)):return None
    if (not isinstance(active,dict) or active.get("phase")!="OPEN" or active.get("opened_ts")!=now
        or active.get("signal_event_key")!=event or active.get("signal_id")!=sig
        or active.get("symbol")!=symbol or active.get("side")!=side):return None
    z=active.get("sizing") or {}
    fields=dict(stop=active.get("initial_stop"),tp=active.get("tp"),contracts=z.get("contracts"))
    if fields["stop"]!=p.get("stop") or fields["tp"]!=p.get("tp") or fields["contracts"]!=(p.get("sizing") or {}).get("contracts"):return None
    if not all(number(x) and x>0 for x in fields.values()):return None
    # Same economic event remains one cohort even if raw geometry variant changes.
    event_key=sha256(_canonical([instance,symbol,event])).hexdigest()
    identity=sha256(_canonical([event_key,sig,now,p.get("entry"),fields])).hexdigest()
    return event_key,dict(candidate_id=identity,symbol=symbol,signal_event_key=event,signal_id=sig,
        route="ST_M15_CONTROL",order_type="MARKET",side=side,local_side=local,
        decision_ts=now,native_admitted=True,native_admission_ts=now,**fields)

def observe_after_native_admit(state,data,selected_with_active,now):
    """Only call after admit_ranked returns in the ordinary native PAPER path."""
    stage=_CAPTURE.get()
    if not enabled() or stage is None:return
    if stage["capture_failed"]:raise ValueError("invalidated capture")
    try:
        _observe(stage,state,data,selected_with_active,now)
    except BaseException:
        invalidate_capture()
        raise

def _observe(stage,state,data,selected_with_active,now):
    if stage["hook_seen"]:raise ValueError("duplicate hook")
    if not stamp(now) or state.get("updated_ts")!=now:raise ValueError("native cycle timestamp mismatch")
    work=deepcopy(stage["checkpoint"]);prev=work["last_ts"];events=work["events"]
    if prev is not None and (not stamp(prev) or prev>=now):raise ValueError("nonmonotonic observer receipt")
    gap=prev is not None and now-prev>180000
    if gap:work["source_gap"]=True
    out=[]
    # Materialize first post-decision complete M1 exactly once, retaining its
    # first observed availability clock. Never backdate the scanner receipt.
    for key,row in events.items():
        if row["status"]!="PENDING":continue
        c=row["candidate"];first=(c["decision_ts"]//MINUTE+1)*MINUTE
        if now<first+MINUTE:continue
        if gap:
            res=dict(state="UNKNOWN",reason="SOURCE_CYCLE_GAP",candidate_id=c["candidate_id"])
        elif row["bar"] is None:
            bar=_bar(data,c["symbol"],first,now)
            if bar is not None:
                row["bar"]=bar
                out.append(dict(candidate_id=c["candidate_id"],state="PENDING",reason="AWAIT_POST_BAR_QUOTE"))
                continue
            res=dict(state="UNKNOWN",reason="FIRST_BAR_UNAVAILABLE",candidate_id=c["candidate_id"])
        else:
            # Current public scan has no provider-proven executable size or
            # exchange quote receipt clock. Never synthesize either from price.
            batch=stage["receipts"].get(c["candidate_id"],{})
            if (batch.get("complete_prefix") is True
                and batch.get("through_ts")==now):
                res=evaluate(c,[row["bar"]],batch.get("quotes",[]),batch.get("gate"),now)
            else:
                res=dict(state="UNKNOWN",reason="AUTHENTICATED_QUOTE_SIZE_OR_GATE_UNAVAILABLE",candidate_id=c["candidate_id"])
        # No P&L/fill here; only a prospective eligibility/rejection observation.
        row["status"]=res["state"];row["result"]=res;out.append(res)
    if not night(now):
        for p,active in selected_with_active:
            pair=_candidate(p,active,now,work["instance"])
            if pair is None:continue
            key,c=pair
            if key not in events:
                events[key]=dict(candidate=c,status="PENDING",bar=None,result=None)
                out.append(dict(candidate_id=c["candidate_id"],state="PENDING",reason="NATIVE_MARKET_ADMITTED"))
    work["last_ts"]=now
    stage.update(checkpoint=work,observations=out,hook_seen=True)
