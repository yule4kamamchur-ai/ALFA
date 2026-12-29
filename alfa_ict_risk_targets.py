"""Pure causal ICT-inspired PAPER annotations and natural target proposals.

OHLC structure proxies, not verified institutional order flow. No admission,
state changes, API calls, or authority to override native proof/economics.
"""
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_CEILING

STEPS = {"M1": 60000, "M5": 300000, "M15": 900000, "H1": 3600000, "H4": 14400000}
VERSION = "ICT_RISK_TARGETS_V1"
MIN_TP = Decimal(".004")


def _d(x):
    if isinstance(x, bool) or not isinstance(x, (int, float, Decimal)):
        raise ValueError("number")
    v = Decimal(str(x))
    if not v.is_finite() or v <= 0:
        raise ValueError("number")
    return v


def _get(row, k):
    return row[k] if isinstance(row, dict) else getattr(row, k)


def _rows(series, tf, now, n=96):
    """Canonical complete contiguous suffix; future bars never affect past."""
    step = STEPS[tf]
    if type(now) is not int or now <= 0 or not isinstance(series, dict):
        return None
    source = series.get(tf)
    if not isinstance(source, (tuple, list)):
        return None
    try:
        out = []
        for b in source:
            ts = _get(b, "ts")
            if type(ts) is not int or ts < 0:
                return None
            if ts + step > now:
                continue
            o, h, l, c = (_d(_get(b, k)) for k in ("open", "high", "low", "close"))
            if ts % step or not l <= min(o, c) <= max(o, c) <= h:
                return None
            out.append((ts, o, h, l, c))
        out = out[-n:]
        if not out or not 0 <= now - out[-1][0] - step < step:
            return None
        if any(y[0] != x[0] + step for x, y in zip(out, out[1:])):
            return None
        return out
    except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation):
        return None


def _side(c):
    s = c["side"]
    if type(s) is not int or s not in (-1, 1):
        raise ValueError("side")
    return s


def _pivots(rows, step, s, depth=2):
    index = 2 if s == 1 else 3
    sign = Decimal(s)
    out = []
    for i in range(depth, len(rows)-depth):
        b = rows[i]
        if all(sign*b[index] > sign*x[index] for x in rows[i-depth:i+depth+1] if x[0] != b[0]):
            out.append((b[0], b[index], b[0]+(depth+1)*step))
    return out


def _scale(rows):
    r=rows[-15:]
    if len(r)<2:return Decimal(0)
    return sum(max(b[2]-b[3],abs(b[2]-a[4]),abs(b[3]-a[4])) for a,b in zip(r,r[1:]))/Decimal(len(r)-1)


def _tag(tag, status, **fields):
    return dict(tag=tag, status=status, **fields)


def _propulsion(c, series, now, z):
    tag = "ICT_PROPULSION_BLOCK"
    try:
        s = _side(c); tick = _d(c["tick"])
        if not isinstance(z, dict) or z.get("kind") != "ORDER_BLOCK" or z.get("side") != s:
            return _tag(tag, "UNKNOWN", reason="WORKING_OB_UNAVAILABLE")
        step = z["step"]; known = z["known"]; lo, hi = _d(z["low"]), _d(z["high"])
        if type(step) is not int or type(known) is not int or not 0 < known <= now or lo >= hi:
            return _tag(tag, "UNKNOWN", reason="OB_SOURCE_UNAVAILABLE")
        tf = next((k for k,v in STEPS.items() if v == step), None)
        if tf is None:
            return _tag(tag, "UNKNOWN", reason="OB_SOURCE_UNAVAILABLE")
        rows = _rows(series, tf, now, n=180)
        if rows is None:
            return _tag(tag, "UNKNOWN", reason="OB_SOURCE_GAP")
        i = next((j for j,b in enumerate(rows) if b[0]+step == known), -1)
        if i < 16:
            return _tag(tag, "UNKNOWN", reason="OB_SOURCE_UNAVAILABLE")
        atr=_scale(rows[i-15:i]); pulse=rows[i]; pre=rows[i-6:i]
        edge=max(x[2] for x in pre) if s==1 else min(x[3] for x in pre)
        if not (atr>0 and s*(pulse[4]-edge)>=Decimal(".08")*atr and s*(pulse[4]-pulse[1])>=Decimal(".65")*atr and s*(pulse[4]-(pulse[2]+pulse[3])/2)>=Decimal(".15")*atr):
            return _tag(tag,"UNKNOWN",reason="OB_DISPLACEMENT_NOT_BOUND")
        b = next((x for x in reversed(rows[i-5:i]) if s*(x[4]-x[1]) < 0), None)
        if b is None or (b[3], b[2]) != (lo, hi):
            return _tag(tag, "UNKNOWN", reason="OB_BODY_NOT_BOUND")
        midpoint = (b[1]+b[4])/2
        # Full closed M1 coverage from the proven zone formation. A wick is
        # an adverse penetration proxy, not a filled order or exit command.
        m = _rows(series, "M1", now, n=2880)
        if m is None:
            return _tag(tag, "UNKNOWN", reason="M1_SOURCE_GAP")
        post = [x for x in m if x[0] >= known]
        if not post or post[0][0] != known:
            return _tag(tag, "UNKNOWN", reason="M1_POST_OB_COVERAGE")
        hit = next((x for x in post if s*((x[3] if s==1 else x[2])-midpoint) <= -tick), None)
        return _tag(tag, "WEAKNESS" if hit else "HELD", body_mid=float(midpoint),
                    body_ts=b[0], zone_known=known, breach_known=hit[0]+60000 if hit else None)
    except (KeyError, ValueError, TypeError, InvalidOperation):
        return _tag(tag, "UNKNOWN", reason="INPUT_INVALID")


def _line(p, q, ts):
    return p[1] + (q[1]-p[1])*Decimal(ts-p[0])/Decimal(q[0]-p[0])


def _failed_break(rows, line, s, tick, known, step):
    """Previous closed break and latest closed reclaim, or one wick reclaim."""
    prev, last = rows[-2:]
    if prev[0] < known:
        return False
    a, b = line(prev[0]), line(last[0])
    adverse = last[3] if s==1 else last[2]
    return (s*(last[4]-b) >= tick and
            (s*(prev[4]-a) <= -tick or s*(adverse-b) <= -tick))


def _traps(c, series, now):
    names = ("ICT_FALSE_TRENDLINE", "ICT_FAKE_HS")
    unknown = {n: _tag(n, "UNKNOWN", reason="M5_SOURCE_UNAVAILABLE") for n in names}
    try:
        s = _side(c); tick = _d(c["tick"]); step = STEPS["M5"]
        rows = _rows(series, "M5", now, n=96)
        if rows is None or len(rows) < 24:
            return unknown
        # Freeze structure before the two possible breach/reclaim candles.
        pre = rows[:-2]
        result = dict.fromkeys(names)
        levels = _pivots(pre, step, -s)
        result[names[0]] = _tag(names[0], "NOT_OBSERVED")
        if len(levels) >= 2:
            p, q = levels[-2:]
            if s*(q[1]-p[1]) >= tick and 0 < rows[-1][0]-q[0] <= 12*step:
                if _failed_break(rows, lambda ts: _line(p,q,ts), s, tick, q[2], step):
                    result[names[0]] = _tag(names[0], "OBSERVED", anchors=[p[0],q[0]],
                                          known=rows[-1][0]+step)
        result[names[1]] = _tag(names[1], "NOT_OBSERVED")
        # Long: failed bearish head-and-shoulders neckline. Short: mirror.
        heads = _pivots(pre, step, s)
        if len(heads) >= 3:
            a,b,d = heads[-3:]
            neck1 = [p for p in levels if a[0] < p[0] < b[0]]
            neck2 = [p for p in levels if b[0] < p[0] < d[0]]
            if neck1 and neck2:
                p = min(neck1, key=lambda x:s*x[1]); q = min(neck2, key=lambda x:s*x[1])
                height = s*(b[1]-_line(p,q,b[0]))
                tolerance = max(2*tick,height/10)
                known = max(d[2],p[2],q[2])
                if (height > 2*tick and min(s*(b[1]-a[1]),s*(b[1]-d[1])) >= 2*tick
                    and min(s*(a[1]-p[1]),s*(d[1]-q[1])) >= 2*tick
                    and abs(a[1]-d[1]) <= tolerance
                    and 0 < rows[-1][0]-d[0] <= 12*step
                    and _failed_break(rows, lambda ts: _line(p,q,ts), s,tick,known,step)):
                    result[names[1]] = _tag(names[1], "OBSERVED", head=b[0],
                                           shoulders=[a[0],d[0]], neckline=[p[0],q[0]],
                                           known=rows[-1][0]+step)
        return result
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return unknown


def assess(candidate, series, now, *, working_ob=None):
    """Passive independent tags. Missing inputs stay unknown, never rejection."""
    if not isinstance(candidate, dict):
        candidate = {}
    z = working_ob if working_ob is not None else candidate.get("v1686_zone")
    return {"propulsion": _propulsion(candidate,series,now,z),
            "traps": _traps(candidate,series,now)}


def _freeze_range(series, now, dealing_range):
    # Latest confirmed opposing M15 pivots (H1 fallback). An explicit range
    # must match the same actual causal witnesses; no supplied numeric range
    # can become a source of authority. No fitting to entry/SL/target.
    if dealing_range is not None:
        if not isinstance(dealing_range,dict) or type(dealing_range.get("frozen_at")) is not int or not 0<dealing_range["frozen_at"]<=now:
            return None
        now=dealing_range["frozen_at"]
    for tf in ("M15","H1"):
        if dealing_range is not None and (not isinstance(dealing_range,dict) or dealing_range.get("tf") != tf):
            continue
        step = STEPS[tf]; rows = _rows(series,tf,now)
        if rows is None:
            continue
        hi = _pivots(rows,step,1); lo = _pivots(rows,step,-1)
        if not hi or not lo:
            continue
        h,l = hi[-1],lo[-1]
        if h[1] <= l[1]:
            continue
        result = dict(tf=tf, high=float(h[1]), low=float(l[1]), midpoint=float((h[1]+l[1])/2), high_ts=h[0],
                      low_ts=l[0], known=max(h[2],l[2]), frozen_at=now)
        if dealing_range is not None and any(dealing_range.get(k)!=v for k,v in result.items()):
            return None
        return result
    return None


def _grid(price,tick,s):
    return (price/tick).to_integral_value(rounding=ROUND_FLOOR if s==1 else ROUND_CEILING)*tick


def _eq_levels(rows, step, s, tick):
    piv = _pivots(rows,step,s)
    for a,b in zip(piv,piv[1:]):
        if abs(a[1]-b[1]) > 2*tick:
            continue
        p = min(a[1],b[1]) if s==1 else max(a[1],b[1])
        known=max(a[2],b[2])
        # A crossed level is no longer untaken liquidity. Equal-touch alone
        # is not a breach. Include the first pivot's intervening bars.
        extreme = max(a[1],b[1]) if s==1 else min(a[1],b[1])
        if any(s*((x[2] if s==1 else x[3])-extreme)>=tick for x in rows if x[0]>a[0]):
            continue
        yield p,dict(kind="EQUAL_HIGH" if s==1 else "EQUAL_LOW",step=step,
                     centers=[a[0],b[0]],levels=[float(a[1]),float(b[1])],known=known)


def _opposing_gaps(rows, step, s, tick, zones):
    # Source must be an actual pre-existing native FVG zone. Reconstruct its
    # exact three-bar boundaries; no invented gap/void from a lone candle.
    for z in zones:
        if not isinstance(z,dict) or z.get("kind") not in ("FVG","VOID") or z.get("side") != -s or z.get("step") != step:
            continue
        try:
            known=z["known"]; lo,hi=_d(z["low"]),_d(z["high"])
            if type(known) is not int or hi-lo < 2*tick:
                continue
            i=next((i for i,x in enumerate(rows) if x[0]+step==known),-1)
            if i<16:
                continue
            x,m,b=rows[i-2:i+1];atr=_scale(rows[i-15:i])
            exact=(b[2],x[3]) if s==1 else (x[2],b[3])
            if (exact!=(lo,hi) or atr<=0 or hi-lo<max(2*tick,Decimal(".12")*atr)
                or -s*(m[4]-m[1])<Decimal(".65")*atr or -s*(b[4]-x[4])<=Decimal(".5")*atr):
                continue
            if any((k[2]>=hi+tick if s==1 else k[3]<=lo-tick) for k in rows[i+1:]):
                continue
            yield (lo if s==1 else hi),dict(kind=z["kind"],step=step,known=known,
                                           low=float(lo),high=float(hi),centers=[x[0],m[0],b[0]])
        except (KeyError,TypeError,ValueError,InvalidOperation):
            continue


BODY_MODELS = ("ICT_REJECTION_BLOCK", "ICT_FALSE_FLAG")


def _body_target(candidate, series, now, body_hint, s, tick):
    """Exact closed prior detector body source; supplied level is a claim to verify."""
    if not isinstance(body_hint,dict):
        return None
    try:
        model = (body_hint.get("model") or body_hint.get("setup") or body_hint.get("detector")
                 or candidate.get("ict_model") or candidate.get("setup") or candidate.get("v167_route"))
        tf=body_hint["setup_tf"]; known=body_hint["target_known_ms"]
        if (model not in BODY_MODELS or body_hint.get("target_type")!="PRIOR_CANDLE_BODY_LIQUIDITY"
                or type(body_hint.get("target_pad_ticks")) is not int or body_hint["target_pad_ticks"]!=1 or tf not in ("M5","M15") or type(known) is not int or not 0<known<now):
            return None
        signal_known=candidate.get("signal_known_ts",body_hint.get("signal_known_ms"))
        if type(signal_known) is not int or not known<signal_known<=now:
            return None
        p=_d(body_hint["target_level"]); step=STEPS[tf]
        rows=_rows(series,tf,now,n=180)
        if rows is None:
            return None
        i=next((i for i,b in enumerate(rows) if b[0]+step==known),-1)
        if i<0:
            return None
        b=rows[i]
        # Prior opposite body, not wick; bullish objective at the upper body
        # edge, bearish objective at its lower body edge.
        if s*(b[4]-b[1])>=0 or p!=(max(b[1],b[4]) if s==1 else min(b[1],b[4])) or p%tick:
            return None
        body_ts=body_hint.get("target_candle_ts")
        if body_ts is not None and (type(body_ts) is not int or body_ts!=b[0]):
            return None
        # A later one-tick penetration consumes this target hypothesis.
        if any(s*((x[2] if s==1 else x[3])-p)>=tick for x in rows[i+1:]):
            return None
        return p,dict(kind="PRIOR_CANDLE_BODY_LIQUIDITY",step=step,known=known,tf=tf,
                      model=model,center=b[0],open=float(b[1]),close=float(b[4]),
                      body_polarity=-s,edge=float(p),signal_known=signal_known)
    except (KeyError,TypeError,ValueError,InvalidOperation,ArithmeticError):
        return None


def prior_block_range(series, side, tags, known, quote, now):
    """Freeze the latest pre-pattern M15 dealing range, H1 fallback only
    if unavailable. Reject if original bounds do not contain the pattern
    and complete candle path through this decision. No risk/target inputs.
    Intended for ICT_BREAKER_BLOCK / ICT_MITIGATION_BLOCK only.

    Reuses this module's _rows, _pivots, _freeze_range, _d, STEPS.
    """
    try:
        if type(side) is not int or side not in (-1,1) or type(now) is not int:
            return None
        f=tags["first"];m=tags["intermediate"];l=tags["second"]
        centers=[x["center_ms"] for x in (f,m,l)]
        step=STEPS["M15"]
        if any(type(v) is not int or v<=0 or v%step for v in centers):
            return None
        if not centers[0]<centers[1]<centers[2] or type(known) is not int or not centers[2]+3*step<=known<=now:
            return None
        if any(type(x["known_ms"]) is not int or x["known_ms"]!=x["center_ms"]+3*step for x in (f,m,l)):
            return None
        rows=_rows(series,"M15",now,n=180)
        if rows is None:return None
        for p,polarity in ((f,-side),(m,side),(l,-side)):
            exact=(p["center_ms"],_d(p["price"]),p["known_ms"])
            if exact not in _pivots(rows,step,polarity):return None
        cutoff=centers[0]   # first internal pivot's OPEN, no part of that bar
        pre=_rows(series,"M15",cutoff)
        prior_hi=_pivots(pre,step,1) if pre is not None else []
        prior_lo=_pivots(pre,step,-1) if pre is not None else []
        # An available M15 pair is authoritative even if invalid; never
        # search H1 because its geometry happens to fit better.
        if prior_hi and prior_lo and prior_hi[-1][1]<=prior_lo[-1][1]:return None
        rng=_freeze_range(series,cutoff,None)
        if rng is None or not rng["known"]<=cutoff==rng["frozen_at"]<known or (prior_hi and prior_lo and rng['tf']!='M15'):
            return None
        lo,hi=_d(rng["low"]),_d(rng["high"])
        bid,ask=_d(quote["bid"]),_d(quote["ask"])
        if not lo<=bid<=ask<=hi:return None
        # Each boundary must survive from ITS OWN confirmation, not only
        # from the later opposing pivot. Complete M15 path from earliest.
        source_step=STEPS[rng['tf']]
        high_known=rng['high_ts']+3*source_step;low_known=rng['low_ts']+3*source_step
        if max(high_known,low_known)!=rng['known']:return None
        from_ms=min(high_known,low_known)
        post=[b for b in rows if b[0]>=from_ms]
        if not post or post[0][0]!=from_ms:return None
        high_path=[b for b in post if b[0]>=high_known]
        low_path=[b for b in post if b[0]>=low_known]
        if not high_path or not low_path or any(b[2]>hi for b in high_path) or any(b[3]<lo for b in low_path):return None
        latest=rows[-1][0]+step;tail_end=now-now%STEPS["M1"]
        suffix=[]
        if tail_end>latest:
            mins=_rows(series,"M1",now,n=96)
            if mins is None:return None
            suffix=[b for b in mins if b[0]>=latest]
            if [b[0] for b in suffix]!=list(range(latest,tail_end,STEPS["M1"])):
                return None
            if any(b[3]<lo or b[2]>hi for b in suffix):
                return None
        # Retained compact causal path proof. No price series is persisted.
        # The frozen range itself is re-created by select_target at cutoff.
        rng["_block_path"]={"version":"ICT_PREPATTERN_RANGE_V1",
            "first_center_ms":cutoff,"from_ms":from_ms,"high_known_ms":high_known,"low_known_ms":low_known,
            "m15_through_ms":latest,"through_ms":tail_end,"m15_count":len(post),"m1_count":len(suffix),
            "path_low":float(min(b[3] for b in low_path+suffix)),"path_high":float(max(b[2] for b in high_path+suffix)),
            "bid":float(bid),"ask":float(ask)}
        return rng
    except (KeyError,TypeError,ValueError,InvalidOperation,ArithmeticError):
        return None


def select_target(candidate, series, now, *, zones=(), dealing_range=None, body_hint=None):
    """Nearest unconsumed structure >=0.4% with one native tick front-run.

    For new ICT hypotheses only. Never skip a meaningful nearest level for RR
    or money. No claim of native target authority; caller must reissue/verify
    native proof, all financial constraints and current quote before admission.
    """
    try:
        s=_side(candidate); e,tick,bid,ask=(_d(candidate[k]) for k in ("entry","tick","bid","ask"))
        if bid>=ask or e%tick or not isinstance(zones,(tuple,list)):
            return None
        side_quote=ask if s==1 else bid
        rng=_freeze_range(series,now,dealing_range)
        if rng is None:
            return None
        lo,hi=_d(rng["low"]),_d(rng["high"]);mid=(lo+hi)/2
        if not lo <= e <= hi or s*(mid-e)<=0:
            return None
        model=candidate.get("ict_model") or candidate.get("setup") or candidate.get("v167_route")
        hint_model=(body_hint.get("model") or body_hint.get("setup") or body_hint.get("detector")) if isinstance(body_hint,dict) else None
        if model in BODY_MODELS and hint_model is not None and model!=hint_model:
            return None
        model=model if model in BODY_MODELS else hint_model
        body=_body_target(candidate,series,now,body_hint,s,tick)
        if (body_hint is not None or model=="ICT_REJECTION_BLOCK") and body is None:
            return None
        found=[]
        def add(p,src):
            if p%tick:
                return
            tp=p-s*tick
            if s*(tp-e)<MIN_TP*e or s*(tp-side_quote)<tick:
                return
            found.append((s*(tp-e),src["known"],src["step"],tp,p,src))
        if body is not None:
            p,src=body
            if not lo<=p<=hi:
                return None
            add(p,src)
            if model=="ICT_REJECTION_BLOCK" and not found:
                return None
        for tf in ("M5","M15","H1","H4"):
            step=STEPS[tf]; rows=_rows(series,tf,now,n=180)
            if rows is None:
                continue
            for p,src in (*_eq_levels(rows,step,s,tick), *_opposing_gaps(rows,step,s,tick,zones)):
                add(p,dict(src,tf=tf))
        if not found:
            return None
        _,known,_,tp,p,src=min(found,key=lambda x:(x[0],0 if x[5]["kind"]=="PRIOR_CANDLE_BODY_LIQUIDITY" else 1,-x[1],-x[2],str(x[5]["kind"])))
        # PD is a model constraint, not a license to skip a nearer barrier.
        # Decide the nearest meaningful source FIRST. Its actual one-tick
        # front-run must be strictly in the opposite half of the frozen range.
        # Decimal midpoint comparison is exact, with no epsilon or rounding;
        # on-grid price can be closer than one tick to a half-grid midpoint.
        if not (lo<=p<=hi and lo<=tp<=hi) or s*(tp-mid)<=0:
            return None
        # A Rejection Block needs its exact body objective. A nearer eligible
        # source means no proposal, never jump across a barrier or silently
        # convert the model into a generic free-target variant.
        if model=="ICT_REJECTION_BLOCK" and src["kind"]!="PRIOR_CANDLE_BODY_LIQUIDITY":
            return None
        return dict(version=VERSION,tp=float(tp),unoffset_level=float(p),
                    front_run_ticks=1,source=src,range=rng,known=known,
                    target_kind=("CONFIRMED_LIQUIDITY" if src["kind"]=="PRIOR_CANDLE_BODY_LIQUIDITY" else
                                 "V168_CONFIRMED_SWING" if src["kind"].startswith("EQUAL_") else "V1684_CONFIRMED_ZONE"),
                    target_authority="UNPROVEN_NATIVE_REISSUE_REQUIRED")
    except (KeyError, TypeError, ValueError, InvalidOperation, ArithmeticError):
        return None
