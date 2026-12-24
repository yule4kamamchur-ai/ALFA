"""OFF research-only M1 controlled three-bar pattern label.
Neither native candidate geometry nor any order is created here.
Production validation/geometry must consume the exact trigger independently.
"""
from types import SimpleNamespace
import json, math, re
M1=60000
VERSION="ST_M1_CONTROLLED_3BAR_PULLBACK_V1"
def _clock(x):return type(x) is int and x>0
def _number(x):return type(x) in (int,float) and math.isfinite(x)
def _canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)
def _result(status,reason,trigger=None):
    return dict(version=VERSION,status=status,reason=reason,trigger=trigger,
                candidate=None,execution=None,pnl=None)
def observe(frame,*,verify_source=None,native_a=None,native_atr=None):
    """Exact, newest M1 confirmation only. Native A pattern, not A gate rejection,
    must be absent on all three native search offsets; no later B selection.
    Authenticated source adapter returns exact same as-of frame by SHA/time.
    """
    try:
        stamp=frame["asof"];sha=frame["source_sha"];s=frame["side"];tick=frame["tick"]
        if not _clock(stamp) or not isinstance(sha,str) or not re.fullmatch("[0-9a-f]{40}",sha):
            return _result("UNKNOWN","SOURCE_CLOCK_UNKNOWN")
        if not callable(verify_source) or _canonical(verify_source(sha,stamp))!=_canonical(frame):
            return _result("UNKNOWN","SOURCE_PROOF_UNKNOWN")
        if type(s) is not int or s not in (-1,1) or not _number(tick) or tick<=0:
            return _result("UNKNOWN","NATIVE_SIDE_TICK_UNKNOWN")
        if not callable(native_a) or not callable(native_atr):
            return _result("UNKNOWN","NATIVE_DETECTOR_UNKNOWN")
        raw=frame["m1"]
        if type(raw) is not list or len(raw)!=26:
            return _result("UNKNOWN","EXACT_26_NATIVE_M1_UNKNOWN")
        end=stamp-stamp%M1
        for i,b in enumerate(raw):
            expected=end-(26-i)*M1
            if not _clock(b["ts"]) or b["ts"]!=expected or not _clock(b["received_ts"]) or not expected+M1<=b["received_ts"]<=stamp:
                return _result("UNKNOWN","M1_CLOCK_OR_GAP_UNKNOWN")
            vals=[b[k] for k in ("open","high","low","close")]
            if not all(_number(v) and v>0 for v in vals) or not vals[2]<=min(vals[0],vals[3])<=max(vals[0],vals[3])<=vals[1]:
                return _result("UNKNOWN","M1_OHLC_UNKNOWN")
        contexts=frame["trend_contexts"]
        # Old aligned context for every native offset and current as-of.
        checks=[end,end-M1,end-2*M1,stamp]
        if type(contexts) is not list or len(contexts)!=4:
            return _result("UNKNOWN","TREND_RECEIPT_UNKNOWN")
        for t,c in zip(checks,contexts):
            if not _clock(c["asof"]) or c["asof"]!=t or any(not _clock(c[k]) or c[k]>t for k in ("h1_received_ts","m15_received_ts")):
                return _result("UNKNOWN","TREND_CLOCK_UNKNOWN")
            if any(type(c[k]) is not int or c[k] not in (-1,0,1) for k in ("h1_side","m15_side")):
                return _result("UNKNOWN","TREND_SIDE_UNKNOWN")
            if c["h1_side"]!=s or c["m15_side"]!=s or c["state"]=="FLAT":
                return _result("SKIP","TREND_NOT_ALIGNED")
            if c["state"] not in ("TREND","TRANSITION"):
                return _result("UNKNOWN","TREND_STATE_UNKNOWN")
        rows=[SimpleNamespace(**{k:b[k] for k in ("ts","open","high","low","close")}) for b in raw]
        for offset in (0,1,2):
            prefix=rows[:-offset] if offset else rows
            atr=native_atr(prefix[:-1])
            if not _number(atr) or atr<=0:return _result("UNKNOWN","NATIVE_ATR_UNKNOWN")
            if native_a(prefix,s,tick,native_atr) is not None:
                return _result("SKIP","NATIVE_A_PATTERN_EXISTS")
        a=max(tick,native_atr(rows[:-1]))
        b,p=rows[-1],rows[-2];pull=rows[-4:-1];leg=rows[-9:-4]
        extremum=max(x.high for x in leg) if s==1 else min(x.low for x in leg)
        anchor=min(x.low for x in pull+[b]) if s==1 else max(x.high for x in pull+[b])
        push=s*(leg[-1].close-leg[0].open)/a
        depth=s*(extremum-anchor)/a
        counter=any(s*(x.close-x.open)<=-.10*a for x in pull)
        recovery=(s*(b.close-b.open)>=.20*a and s*(b.close-p.close)>=.15*a and s*(b.close-(p.high+p.low)/2)>=0)
        if not (push>=.65 and s*(leg[-1].close-leg[-1].open)>=0 and .25<=depth<=2.5 and counter and recovery and s*(b.close-extremum)<=.35*a):
            return _result("SKIP","THREE_BAR_PATTERN_ABSENT")
        t=dict(side=s,anchor=anchor,atr=a,ref=b.close,level=(p.high+p.low)/2,
               known=b.ts+M1,bar_ts=b.ts,tf="M1",pullback_bars=3)
        receipt_cutoff=max([b["received_ts"] for b in raw]+[c[k] for c in contexts for k in ("h1_received_ts","m15_received_ts")])
        return {**_result("PATTERN_ONLY","NATIVE_VALIDATE_GEOMETRY_AND_FUNDING_REQUIRED",t),
                "decision_asof":stamp,"receipt_cutoff":receipt_cutoff}
    except (KeyError,TypeError,ValueError,ArithmeticError,AttributeError,IndexError):
        return _result("UNKNOWN","INPUT_OR_NATIVE_PROOF_UNKNOWN")
