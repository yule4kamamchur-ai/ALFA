"""Private, passive actual MEXC kline receipt clocks; default OFF.
No network, disk, account state, order calls, or public-state mutation.
Receipt means native fetcher returned decoded payload, not socket arrival.
No theoretical close-time timestamp is ever substituted for known time.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from urllib.parse import urlsplit, parse_qs
import hashlib
import json
import math
import re
import time
from types import SimpleNamespace

VERSION = "ALFA_PRIVATE_MARKET_RECEIPTS_V1"
STEPS = {"Min1": 60000, "Min5": 300000, "Min15": 900000,
         "Min60": 3600000, "Hour4": 14400000}
CAPS = {"Min1": 120, "Min5": 100, "Min15": 100, "Min60": 100, "Hour4": 50}
_SCOPE = ContextVar("alfa_market_receipts", default=None)
MAX_RECORDS = 30000
MAX_BYTES = 6 * 1024 * 1024

def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()

def sha(value):
    return hashlib.sha256(encoded(value)).hexdigest()

def _now():
    return (time.time_ns() // 1000000, time.monotonic_ns())

def _clock(value):
    if (type(value) not in (tuple,list) or len(value) != 2 or
        any(type(x) is not int or x <= 0 for x in value) or
        not 10**12 <= value[0] < 10**13):
        raise ValueError("INVALID_ACTUAL_CLOCK")
    return list(value)

def _ordered(before, after):
    return before[0] <= after[0] and before[1] <= after[1]

def bar_tuple(bar):
    values = [bar.ts, float(bar.open), float(bar.high), float(bar.low),
              float(bar.close), float(bar.volume)]
    if (type(values[0]) is not int or values[0] <= 0 or
        not all(math.isfinite(v) for v in values[1:]) or
        not 0 < values[3] <= min(values[1],values[4]) <= max(values[1],values[4]) <= values[2] or values[5] < 0):
        raise ValueError("INVALID_BAR")
    return values

def _source(url, symbol, tf):
    if not re.fullmatch(r"[A-Z0-9]+_USDT", symbol) or tf not in STEPS:
        raise ValueError("INVALID_SOURCE")
    u = urlsplit(url)
    q = parse_qs(u.query, strict_parsing=True)
    if (u.scheme != "https" or u.netloc != "api.mexc.com" or u.fragment or
        u.path != "/api/v1/contract/kline/" + symbol or
        set(q) != {"interval","start","end"} or any(len(x)!=1 for x in q.values()) or
        q["interval"] != [tf] or not all(x.isascii() and x.isdecimal() for x in (q["start"][0],q["end"][0]))):
        raise ValueError("UNVERIFIED_MEXC_ROUTE")
    start, end = int(q["start"][0]), int(q["end"][0])
    if not 0 < start < end:
        raise ValueError("INVALID_REQUEST_WINDOW")
    return start, end

def _native_timestamp(raw):
    # The public parser truncates floats and accepts booleans. Neither is an
    # unambiguous exchange timestamp; receipt provenance is deliberately stricter.
    if type(raw) is str:
        if not re.fullmatch(r"[1-9][0-9]{0,12}", raw):
            raise ValueError("AMBIGUOUS_RAW_TIMESTAMP")
        raw = int(raw)
    if type(raw) is not int or raw <= 0:
        raise ValueError("AMBIGUOUS_RAW_TIMESTAMP")
    ts = raw * 1000 if raw < 10**10 else raw
    if not 10**12 <= ts < 10**13:
        raise ValueError("AMBIGUOUS_RAW_TIMESTAMP")
    return ts

def _native_number(raw):
    if type(raw) is str:
        if len(raw) > 80 or not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?",raw):
            raise ValueError("AMBIGUOUS_RAW_NUMBER")
    elif type(raw) not in (int,float):
        raise ValueError("AMBIGUOUS_RAW_NUMBER")
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError("AMBIGUOUS_RAW_NUMBER")
    return value

def _bind_raw_rows(payload, tf, cutoff, rows):
    """Prove each consumed parser bar has exactly one valid raw source row.
    This validator only affects private evidence. Do not repair or reinterpret
    native parser input, including its treatment of malformed/duplicate rows.
    """
    data = payload.get("data")
    if type(data) is not dict:
        raise ValueError("RAW_KLINE_SCHEMA")
    arrays = [data.get(k) for k in ("time","open","high","low","close","vol")]
    if any(type(a) is not list for a in arrays):
        raise ValueError("RAW_KLINE_SCHEMA")
    lengths = {len(a) for a in arrays}
    if len(lengths)!=1 or len(arrays[0])>MAX_RECORDS:
        raise ValueError("RAW_KLINE_ARRAY_LENGTH")
    step = STEPS[tf]
    expected = {}
    seen = set()
    for t,o,h,l,c,v in zip(*arrays):
        ts = _native_timestamp(t)
        if ts % step or ts in seen:
            raise ValueError("RAW_KLINE_DUPLICATE_OR_UNALIGNED")
        seen.add(ts)
        o,h,l,c,v = map(_native_number,(o,h,l,c,v))
        if not 0 < l <= min(o,c) <= max(o,c) <= h or v < 0:
            raise ValueError("RAW_KLINE_GEOMETRY_OR_VOLUME")
        if ts+step <= cutoff:
            # Normalize signed zero exactly as the native max(0.0,v), never
            # turn a negative volume or missing raw field into a known zero.
            expected[ts] = [ts,o,h,l,c,max(0.0,v)]
    if [sha(bar_tuple(b)) for b in rows] != [sha(expected[t]) for t in sorted(expected)]:
        raise ValueError("RAW_PARSED_MISMATCH")

def _safe(observer, action, *args):
    if observer is None:
        return None
    try:
        return action(*args)
    except Exception:
        observer.failed = True
        return None

def _quote_safe(observer, action, *args):
    if observer is None:
        return None
    try:
        return action(*args)
    except Exception:
        observer.quote_failed = True
        return None

def quote_stamp(observer):
    if observer is not None:
        return _quote_safe(observer,lambda: _clock(observer.clock()))
    return None

def quote_batch(observer, url, payload, rows, receive, parsed):
    if observer is not None:
        _quote_safe(observer,observer.quote_batch,url,payload,rows,receive,parsed)

def quote_select(observer, tickers, cutoff, applied):
    if observer is not None:
        _quote_safe(observer,observer.quote_select,tickers,cutoff,applied)

def _quote_digest(symbol, bid, ask, last):
    b,a,p = map(_native_number,(bid,ask,last))
    if not (0 < b <= a and p > 0):
        raise ValueError("INVALID_TICKER_BBO")
    return sha([symbol,b,a,p])

def _unknown_quote(symbol, reason):
    return dict(symbol=symbol,status="UNKNOWN",reason=reason,
                batch_id=None,wire_row_sha256=None,wire_fields=None,quote_sha256=None,
                raw_source_timestamp=None,source_timestamp_ms=None,native_quote_ms=None,
                receive=None,parsed=None,applied=None,age_decode_ms=None,age_apply_ms=None,
                applied_clock_semantics="NATIVE_TICKER_VALIDATION_COMPLETE",
                bbo_event_timestamp_ms=None,bbo_event_clock_status="UNKNOWN",
                execution_size=None,execution_size_status="UNKNOWN")

def current():
    return _SCOPE.get()

@contextmanager
def capture(build, run, *, clock=_now):
    obs = Observer(build, run, clock)
    token = _SCOPE.set(obs)
    try:
        yield obs
    finally:
        _SCOPE.reset(token)

def stamp(observer):
    if observer is not None:
        return _safe(observer, lambda: _clock(observer.clock()))
    return None

def batch(observer, symbol, tf, url, cutoff, payload, rows, receive, known):
    if observer is not None:
        _safe(observer, observer.batch, symbol, tf, url, cutoff, payload, rows, receive, known)

def derived(observer, symbol, src, dst, children, rows, known):
    if observer is not None:
        _safe(observer, observer.derived, symbol, src, dst, children, rows, known)

def selected(observer, data):
    if observer is not None:
        _safe(observer, observer.selected, data)

def context_frame(symbol, bars, cutoff, frame):
    obs = current()
    if obs is not None:
        known = stamp(obs)
        _safe(obs, obs.context_frame, symbol, bars, cutoff, frame, known)

def target(audit, candidate):
    obs = current()
    if obs is not None:
        known = stamp(obs)
        _safe(obs, obs.target, audit, candidate, known)

class Observer:
    def __init__(self, build, run, clock):
        if not re.fullmatch(r"[a-f0-9]{40}", build) or type(run) is not int or run <= 0:
            raise ValueError("INVALID_IDENTITY")
        self.build, self.run, self.clock = build, run, clock
        self.capture_started = _clock(clock())
        self.lock = Lock()
        self.failed = False
        self.done = False
        self.batches = {}
        self.records = {}
        self.source_values = {}
        self.refs = {}
        self.selection = None
        self.contexts = {}
        self.context_frames = {}
        self.targets = {}
        self.quote_failed = False
        self.quote_batches = {}
        self.quote_refs = {}
        self.quote_records = None
    def _add(self, symbol, tf, bar, evidence):
        values = bar_tuple(bar)
        if values[0] % STEPS[tf] or len(self.records) >= MAX_RECORDS or id(bar) in self.refs:
            raise ValueError("BAR_IDENTITY")
        item = dict(symbol=symbol, tf=tf, open_ms=values[0], bar_sha256=sha(values), **evidence)
        rid = sha(item)
        self.records[rid] = item
        # Keep the actual immutable normalized tuple at its receipt clock; never
        # reconstruct a replaced child from the later frame or OHLC geometry.
        self.source_values[rid] = values
        self.refs[id(bar)] = (bar, rid)
        return rid
    def batch(self, symbol, tf, url, cutoff, payload, rows, receive, known):
        receive, known = _clock(receive), _clock(known)
        if not (_ordered(self.capture_started, receive) and _ordered(receive, known)):
            raise ValueError("CLOCK_REVERSED")
        start, end = _source(url, symbol, tf)
        if type(cutoff) is not int or cutoff // 1000 != end or cutoff > receive[0] or type(payload) is not dict:
            raise ValueError("REQUEST_BINDING")
        # Successful native decoded payload only; omit nonconforming responses.
        if payload.get("success") is not True or type(payload.get("code")) is not int or payload["code"] != 0:
            return
        _bind_raw_rows(payload,tf,cutoff,rows)
        hashes = [sha(bar_tuple(b)) for b in rows]
        if any(b.ts + STEPS[tf] > cutoff or b.ts < start*1000 or b.ts + STEPS[tf] > receive[0] for b in rows):
            raise ValueError("CLOSED_BAR_BINDING")
        rec = dict(symbol=symbol, tf=tf, venue="MEXC_FUTURES_REST", request_sha256=sha(url),
                   start_sec=start, end_sec=end, native_cutoff_ms=cutoff,
                   decoded_payload_sha256=sha(payload), parsed_bar_hashes_sha256=sha(hashes),
                   parsed_count=len(hashes), receive=receive, known=known)
        bid = sha(rec)
        with self.lock:
            if self.done or bid in self.batches:
                raise ValueError("DUPLICATE_BATCH")
            self.batches[bid] = rec
            for b in rows:
                self._add(symbol, tf, b, dict(batch_id=bid, child_ids=[], known=known))
    def derived(self, symbol, src, dst, children, rows, known):
        known = _clock(known)
        step, span = STEPS[src], STEPS[dst]
        by = {b.ts:b for b in children}
        if len(by) != len(children) or span <= step or span % step:
            raise ValueError("DERIVED_INTERVAL")
        with self.lock:
            for bar in rows:
                parts = [by.get(t) for t in range(bar.ts, bar.ts+span, step)]
                refs = [self.refs.get(id(part)) for part in parts]
                # Unproven children remain UNKNOWN, never gain a derived clock.
                if any(x is None for x in refs):
                    continue
                ids = [x[1] for x in refs]
                recs = [self.records[i] for i in ids]
                if any(r["symbol"] != symbol or r["tf"] != src or not _ordered(r["known"], known)
                       for r in recs):
                    raise ValueError("DERIVED_CLOCK")
                expected = [bar.ts, parts[0].open, max(p.high for p in parts),
                            min(p.low for p in parts), parts[-1].close, sum(p.volume for p in parts)]
                if bar_tuple(bar) != expected or bar.ts + span > known[0]:
                    raise ValueError("DERIVED_GEOMETRY")
                self._add(symbol,dst,bar,dict(batch_id=None,child_ids=ids,known=known))
    def quote_batch(self, url, payload, rows, receive, parsed):
        receive, parsed = _clock(receive), _clock(parsed)
        if (url!="https://api.mexc.com/api/v1/contract/ticker" or type(payload) is not dict or
            payload.get("success") is not True or type(payload.get("code")) is not int or payload["code"]!=0 or
            not (_ordered(self.capture_started,receive) and _ordered(receive,parsed)) or type(rows) is not dict):
            raise ValueError("TICKER_SOURCE_BINDING")
        raw = payload.get("data")
        if type(raw) is not list or len(raw)>16384:
            raise ValueError("TICKER_SOURCE_SCHEMA")
        raw_refs = {}
        for row in raw:
            if type(row) is dict and type(row.get("symbol")) is str:
                raw_refs.setdefault(row["symbol"],[]).append(row)
        batch = dict(venue="MEXC_FUTURES_REST_TICKER",request_sha256=sha(url),
                     decoded_payload_sha256=sha(payload),receive=receive,parsed=parsed,
                     clock_semantics="TICKER_LAST_TRADE_TIME_NOT_BBO_UPDATE")
        bid = sha(batch)
        if bid in self.quote_batches or self.quote_records is not None:
            raise ValueError("DUPLICATE_TICKER_BATCH")
        self.quote_batches[bid] = batch
        for sym,row in rows.items():
            if (type(sym) is not str or not re.fullmatch(r"[A-Z0-9]+_USDT",sym) or type(row) is not dict or
                row.get("symbol")!=sym or "_observed_ts" in row or
                not any(row is original for original in raw_refs.get(sym,[]))):
                continue
            # Native may accept malformed sizes or fallback clocks. Never treat
            # ambiguous source symbol/normalized BBO as proven execution.
            try:
                qhash = _quote_digest(sym,row["bid1"],row["ask1"],row["lastPrice"])
            except (KeyError,ValueError,OverflowError):
                continue
            raw_ts = row.get("timestamp")
            try:
                source_ts = _native_timestamp(raw_ts)
                reason = None
            except (ValueError,TypeError,OverflowError):
                source_ts = None
                reason = "MISSING_SOURCE_CLOCK" if raw_ts is None or raw_ts=="" else "INVALID_SOURCE_CLOCK"
            if len(raw_refs.get(sym,[]))!=1:
                source_ts,reason = None,"DUPLICATE_SOURCE_SYMBOL"
            if id(row) in self.quote_refs:
                raise ValueError("DUPLICATE_TICKER_OBJECT")
            rec = _unknown_quote(sym,reason)
            # Small whitelisted raw scalars only, private. These retain source
            # type for independent row-digest/timestamp verification; the full
            # raw market payload is never persisted.
            wire = {k:row.get(k) for k in ("symbol","timestamp","bid1","ask1","lastPrice")}
            if (raw_ts is not None and not (
                type(raw_ts) is int and 0<=raw_ts<10**13 or
                type(raw_ts) is str and len(raw_ts)<=13 or
                type(raw_ts) is float and math.isfinite(raw_ts) and abs(raw_ts)<10**13)):
                wire = None
            rec.update(batch_id=bid,wire_row_sha256=sha(wire) if wire is not None else None,
                       wire_fields=wire,quote_sha256=qhash,
                       raw_source_timestamp=raw_ts if source_ts is not None else None,
                       source_timestamp_ms=source_ts,receive=receive,parsed=parsed)
            self.quote_refs[id(row)] = (row,rec)
    def quote_select(self, tickers, cutoff, applied):
        applied = _clock(applied)
        if self.quote_records is not None or type(cutoff) is not int:
            raise ValueError("DUPLICATE_TICKER_SELECTION")
        self.quote_records = {}
        for sym,row in tickers.items():
            ref = self.quote_refs.get(id(row))
            if ref is None or type(row.get("_observed_ts")) is not int:
                continue
            rec = dict(ref[1])
            if rec["symbol"]!=sym or rec["quote_sha256"]!=_quote_digest(sym,row["bid1"],row["ask1"],row["lastPrice"]):
                continue
            native = row["_observed_ts"]
            source = rec["source_timestamp_ms"]
            rec.update(native_quote_ms=native,applied=applied)
            if not (_ordered(rec["parsed"],applied) and cutoff<=applied[0]):
                rec["reason"]="QUOTE_CLOCK_REVERSED"
            elif source is not None:
                age_decode = rec["receive"][0]-source
                age_apply = applied[0]-source
                rec.update(age_decode_ms=age_decode,age_apply_ms=age_apply)
                if min(age_decode,age_apply)<0:
                    rec["reason"]="FUTURE_SOURCE_CLOCK"
                elif max(age_decode,age_apply)>2000:
                    rec["reason"]="STALE_SOURCE_CLOCK"
                elif native!=source:
                    rec["reason"]="NATIVE_CLOCK_FALLBACK_OR_CLAMP"
                else:
                    rec.update(status="OBSERVED_TICKER_RESPONSE_WITH_TRADE_CLOCK",reason=None)
            self.quote_records[sym]=rec
    def _seal_quotes(self, state, primary, inputs, finished):
        quotes = {}
        batches = {}
        public = {}
        for row in primary.get("instruments",[]):
            sym=row.get("symbol")
            if sym in public:
                return {r["symbol"]:_unknown_quote(r["symbol"],"AMBIGUOUS_PRIMARY_QUOTE") for r in state["instruments"]},{}
            public[sym]=row
        for row in state["instruments"]:
            sym=row["symbol"]
            rec=(self.quote_records or {}).get(sym)
            quotes[sym]=_unknown_quote(sym,"QUOTE_CAPTURE_UNAVAILABLE" if self.quote_failed else "UNBOUND_NATIVE_QUOTE")
            if self.quote_failed or rec is None or sym not in public or type(inputs) is not dict or sym not in inputs:
                continue
            try:
                # Same exact source identity and normalized BBO in all three
                # already-observed native/private/primary views. No new query.
                native_rows=(row,public[sym],inputs[sym])
                if any(type(x) is not dict or x.get("symbol")!=sym or x.get("quote_valid") is not True or
                       x.get("quote_ts")!=rec["native_quote_ms"] or type(x.get("quote_ts")) is not int or
                       _quote_digest(sym,x.get("bid"),x.get("ask"),x.get("price"))!=rec["quote_sha256"]
                       for x in native_rows):
                    continue
                if not all(_ordered(self.capture_started,c) and _ordered(c,finished)
                           for c in (rec["receive"],rec["parsed"],rec["applied"])):
                    continue
                quotes[sym]=rec
                batches[rec["batch_id"]]=self.quote_batches[rec["batch_id"]]
            except (TypeError,ValueError,KeyError,OverflowError):
                continue
        return quotes,batches
    def selected(self, data):
        # Native final rows after retry/refresh; object binding prevents a refresh
        # from inheriting an older timestamp even if its OHLCV is identical.
        if self.selection is not None:
            raise ValueError("MULTIPLE_NATIVE_SCANS")
        self.selection = {}
        for (sym,tf),rows in data.items():
            if tf not in STEPS:
                continue
            for bar in rows:
                key = (sym,tf,bar.ts,sha(bar_tuple(bar)))
                ref = self.refs.get(id(bar))
                rid = ref[1] if ref is not None else None
                if key in self.selection:
                    raise ValueError("DUPLICATE_SELECTION")
                if rid is not None and (self.records[rid]["symbol"],self.records[rid]["tf"]) != (sym,tf):
                    raise ValueError("SELECTION_SOURCE")
                self.selection[key] = rid
    def _match(self, sym, tf, bar):
        if self.selection is None:
            return None
        return self.selection.get((sym,tf,bar.ts,sha(bar_tuple(bar))))
    def context_frame(self, symbol, bars, cutoff, frame, known):
        known = _clock(known)
        if symbol in self.contexts:
            raise ValueError("DUPLICATE_CONTEXT")
        if type(frame) is not dict or frame.get("status") != "OBSERVED":
            self.contexts[symbol] = dict(status="UNKNOWN", theoretical_asof=None, computed=known, known=None, input_ids=[], frame_sha256=None)
            return
        # Retain the exact native result only for its expected bounded schema.
        # A separately sealed reader must still validate status, clocks and inputs.
        if (set(frame)!={"status","asof","h1_side","m15_side","long_confirmation","short_confirmation"} or
            type(frame["asof"]) is not int or frame["asof"]<=0 or
            any(type(frame[k]) is not int or frame[k] not in (-1,0,1) for k in ("h1_side","m15_side")) or
            any(type(frame[k]) is not str or frame[k] not in ("NONE","BREAK_ONLY","BREAK_RETEST_CONFIRMED")
                for k in ("long_confirmation","short_confirmation"))):
            raise ValueError("NATIVE_CONTEXT_SCHEMA")
        self.context_frames[symbol] = dict(frame)
        # Exact window used by native market_frame (H1 derived from M15).
        step, hour = STEPS["Min15"], STEPS["Min60"]
        end = cutoff // step * step
        anchor = end - 3*step
        start = min(anchor//hour*hour - 4*hour, anchor - 9*step)
        by = {b.ts:b for b in bars if start <= b.ts < end}
        ids = [self._match(symbol,"Min15",by[t]) if t in by else None for t in range(start,end,step)]
        if frame.get("asof") != end or None in ids or any(not _ordered(self.records[r]["known"],known) for r in ids):
            self.contexts[symbol] = dict(status="UNKNOWN", theoretical_asof=frame.get("asof"), computed=known, known=None, input_ids=ids, frame_sha256=sha(frame))
            return
        self.contexts[symbol] = dict(status="OBSERVED", theoretical_asof=end, computed=known, known=known, input_ids=ids, frame_sha256=sha(frame))
    def target(self, audit, candidate, known):
        known = _clock(known)
        if audit.private is None or not audit.targets or audit.targets[-1][1] is not candidate:
            return
        sid = candidate.get("symbol")
        if type(sid) is not str or not re.fullmatch(r"[A-Z0-9]+_USDT",sid):
            raise ValueError("TARGET_IDENTITY")
        tid = f"{audit.now}:{sid}:target:{len(audit.targets)}"
        if tid in self.targets or len(self.targets) >= 10000:
            raise ValueError("DUPLICATE_TARGET")
        # Target assembled before admission, not exchange execution nor final decision time.
        self.targets[tid] = dict(symbol=sid, target_known=known)
    def seal(self, feed, primary_state):
        if self.done:
            return None
        self.done = True
        if (self.failed or self.selection is None or len(feed)!=1 or
            primary_state.get("health",{}).get("run_id")!=str(self.run)):
            return None
        _,state,inputs,_=feed[0]
        finished = _clock(self.clock())
        if (not _ordered(self.capture_started, finished) or
            state["updated_ts"] != primary_state["updated_ts"] or
            state.get("health",{}).get("run_id")!=str(self.run) or
            state.get("health",{}).get("run_attempt")!="1" or
            primary_state.get("health",{}).get("run_attempt")!="1" or
            primary_state.get("alfa_runtime",{}).get("mode")!="PAPER" or
            primary_state.get("alfa_runtime",{}).get("project")!="ALFA"):

            return None
        series, used, frame_index = {}, set(), {}
        # Reuse every exact authenticated private frame tuple; never duplicate
        # an entire already present native series. Distinguish duplicates by
        # timestamp identity even if their normalized values are identical.
        for row in state["instruments"]:
            sym = row["symbol"]
            if sym in series:
                return None
            series[sym] = {}
            potential = row.get("_potential_series") or {}
            for tf,cap in CAPS.items():
                bars = potential.get(tf)
                if type(bars) is not list:
                    continue
                entries = []
                for raw in bars:
                    if type(raw) is not dict or type(raw.get("t")) is not int or not 10**9 <= raw["t"] < 10**10:
                        return None
                    ts = raw["t"]*1000
                    if ts % STEPS[tf]:
                        return None
                    k = (sym,tf,ts)
                    # Unlike native fallback, missing or invalid material cannot
                    # become a known value; no coercing numeric strings or bools.
                    if any(type(raw.get(f)) not in (int,float) for f in ("o","h","l","c","v")):
                        frame_index.setdefault(k,[]).append(None)
                        entries.append(dict(open_ms=ts,bar_sha256=None,receipt_id=None))
                        continue
                    b = SimpleNamespace(ts=ts,open=raw["o"],high=raw["h"],low=raw["l"],close=raw["c"],volume=raw["v"])
                    values = bar_tuple(b)
                    digest = sha(values)
                    frame_index.setdefault(k,[]).append(values)
                    rid = self._match(sym,tf,b)
                    entries.append(dict(open_ms=ts,bar_sha256=digest,receipt_id=rid))
                series[sym][tf] = entries[-cap:]
                used.update(e["receipt_id"] for e in series[sym][tf] if e["receipt_id"])
        for ctx in self.contexts.values():
            used.update(x for x in ctx["input_ids"] if x)
        roots = set(used)
        records = {}
        while used:
            rid = used.pop()
            if rid in records:
                continue
            records[rid] = self.records[rid]
            used.update(records[rid]["child_ids"])
        children = {c for r in records.values() for c in r["child_ids"]}
        retained_tuples = {}
        for rid,r in records.items():
            key = (r["symbol"],r["tf"],r["open_ms"])
            matched = frame_index.get(key,[])
            if len(matched)>1 or (matched and matched[0] is None):
                return None
            if matched and sha(matched[0]) == r["bar_sha256"]:
                continue
            # Sparse exception only for an actual previously captured derived
            # child, not a final selected/root/context row. If the final frame
            # contains a different value, it must be an independently captured
            # final source object, not an unexplained mutated frame.
            if rid not in children or rid in roots:
                return None
            if matched:
                latest_sha = sha(matched[0])
                latest = self.selection.get((*key,latest_sha))
                witness = records.get(latest)
                if (latest == rid or witness is None or
                    (witness["symbol"],witness["tf"],witness["open_ms"],witness["bar_sha256"])!=(*key,latest_sha)):
                    return None
            original = self.source_values.get(rid)
            if original is None or sha(original) != r["bar_sha256"]:
                return None
            retained_tuples[rid] = original
        # Keep receipt and batch records exactly unchanged; additive material
        # is bounded and its integrity is covered by the sealed private stage.
        batches = {r["batch_id"]:self.batches[r["batch_id"]] for r in records.values() if r["batch_id"]}
        clocks = [r["known"] for r in records.values()] + [r["receive"] for r in batches.values()] + [r["computed"] for r in self.contexts.values()] + [r["target_known"] for r in self.targets.values()]
        if any(not (_ordered(self.capture_started,c) and _ordered(c,finished)) for c in clocks):
            return None
        quotes,quote_batches = self._seal_quotes(state,primary_state,inputs,finished)
        obj = dict(version=VERSION,source_build=self.build,source_run=self.run,
                   capture_started=self.capture_started,capture_finished=finished,
                   native_asof=state["updated_ts"],clock_semantics="DECODE_RETURN_AND_PARSE_COMPLETE",
                   series=series,records=records,batches=batches,contexts=self.contexts,targets=self.targets,
                   retained_tuples=retained_tuples,context_frames=self.context_frames,quotes=quotes,quote_batches=quote_batches)
        if len(encoded(obj)) > MAX_BYTES:
            return None
        return obj

class PrivateStageWitness:
    """Optional host adapter: annotate only the existing private stage.
    Preserve the legacy per-symbol ticker entries; new schema explicitly names
    the bar receipt envelope. No private data enters primary state or log.
    """
    def __init__(self, observer, ticker_witness=None, *, funding_scope=None):
        self.observer = observer
        self.ticker_witness = ticker_witness
        self.funding_scope = funding_scope
    def annotate(self, feed, state):
        try:
            ticker = self.ticker_witness.annotate(feed,state) if self.ticker_witness else {}
        except Exception:
            ticker = {}
        receipt = _safe(self.observer,self.observer.seal,feed,state)
        try:
            from alfa_alt_target_receipt_provenance import seal as alt_seal
            alt = alt_seal(self.observer,receipt)
        except Exception:
            alt = None
        try:
            from alfa_dna_pre_cap_receipts import seal as dna_seal
            dna = dna_seal(self.observer,receipt,feed[0][1] if len(feed)==1 else None)
        except Exception:
            dna = None
        funded = linkage = None
        if getattr(self.observer,"dna_pre_cap_enabled",False) is True:
            try:
                from alfa_funded_pre_cap_receipt import seal_funding
                from alfa_dna_pre_cap_join import link
                funded = seal_funding(self.funding_scope)
                linkage = link(dna,funded)
            except Exception:
                linkage = {"version":"ALFA_PRIVATE_DNA_PRE_CAP_LINKAGE_V1","status":"UNKNOWN","reason":"FUNDED_LINKAGE_UNKNOWN"}
        target_source = None
        if getattr(self.observer,"target_source_enabled",False) is True:
            try:
                from alfa_target_pre_ref_receipts import seal as target_seal
                target_source=target_seal(self.observer,receipt,feed[0][1] if len(feed)==1 else None)
            except Exception:
                target_source=None
        depth = None
        if getattr(self.observer,"depth_receipts_enabled",False) is True:
            try:
                from alfa_depth_receipt_provenance import seal as depth_seal
                depth = depth_seal(self.observer,feed,state)
            except Exception:
                depth = None
            if depth is None:
                depth={"version":"ALFA_PRIVATE_MEXC_DEPTH_RECEIPTS_V1","status":"UNKNOWN","reason":"PRIVATE_DEPTH_UNBOUND","source_build":self.observer.build,"source_run":self.observer.run}
        return {**ticker, "bar_receipts_v1":receipt, **({"alt_target_receipts_v1":alt} if alt is not None else {}),
                **({"dna_pre_cap_v1":dna} if dna is not None else {}),
                **({"dna_funded_pre_cap_v1":funded,"dna_pre_cap_join_v1":linkage} if linkage is not None else {}),
                **({"target_pre_ref_v1":target_source} if target_source is not None else {}),
                **({"depth_receipts_v1":depth} if depth is not None else {})}

def capture_stage(capture_one, runner, args, kwargs, ident, *, ticker_witness=None, dna_pre_cap_enabled=False, target_source_enabled=False, depth_receipts_enabled=False, **capture_options):
    """Explicit private integration adapter; not called by default or any scheduler.
    The caller still owns exact source authentication/allowlist and custody.
    Never retry a primary runner if it has been called.
    """
    try:
        ctx = capture(ident["build"], ident["run"])
        obs = ctx.__enter__()
        obs.dna_pre_cap_enabled = dna_pre_cap_enabled is True
        obs.target_source_enabled = target_source_enabled is True
        obs.depth_receipts_enabled = depth_receipts_enabled is True
    except Exception:
        return capture_one(runner,args,kwargs,ident,market_witness=ticker_witness,**capture_options)
    funding_ctx = funding_scope = None
    try:
        if depth_receipts_enabled is True:
            try:
                from alfa_depth_receipt_provenance import enable as enable_depth
                enable_depth(obs)
            except Exception:
                pass
        if dna_pre_cap_enabled is True:
            try:
                from alfa_funded_pre_cap_receipt import capture_funding
                funding_ctx = capture_funding()
                funding_scope = funding_ctx.__enter__()
            except Exception:
                funding_ctx = funding_scope = None
        return capture_one(runner,args,kwargs,ident,market_witness=PrivateStageWitness(obs,ticker_witness,funding_scope=funding_scope),**capture_options)
    finally:
        try:
            if funding_ctx is not None:
                funding_ctx.__exit__(None,None,None)
        except Exception:
            pass
        finally:
            ctx.__exit__(None,None,None)

def capture_native_v2(runner, args, kwargs, ident, *, enabled=False,
                      ticker_witness=None, typed_fetch=None, dna_pre_cap_enabled=False, target_source_enabled=False, depth_receipts_enabled=False):
    """Nonproduction integration callable for the existing native V2 host.
    The audited source host owns permit, profile, private write/readback and
    archive limits; this callable cannot authorize them. No CLI or scheduler.
    Disabled by default, with no change to the normal V2 capture.
    """
    # The existing private source runner supplies ops/segment_economic on its
    # import path. Do not import or initialize that host in the public scanner.
    import economic_source as economic
    from native_observer import observe_one_v2
    opts = dict(observer=observe_one_v2,typed_fetch=typed_fetch)
    if enabled is not True or not economic.legal_identity(ident):
        return economic.capture_one(runner,args,kwargs,ident,market_witness=ticker_witness,**opts)
    return capture_stage(economic.capture_one,runner,args,kwargs,ident,ticker_witness=ticker_witness,dna_pre_cap_enabled=dna_pre_cap_enabled,target_source_enabled=target_source_enabled,depth_receipts_enabled=depth_receipts_enabled,**opts)
