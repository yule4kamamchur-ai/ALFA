"""Bounded native PAPER JIT depth refresh, explicit cycle capability only.

This is NOT a replacement for the ordinary frozen source gate. A later
observation must produce a separately typed receipt and later placement
clock. Native targets and verified BASE-only H4 swing/opposing-zone proofs.
Resting-order replacement remains outside this GET.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import os
import re
import time

import alfa_primary_depth_gate as ordinary
import alfa_depth_fallback as fallback
import alfa_limit_tape_absence as absence
import alfa_primary_alt_horizon as alt
import mexc_microstructure_v164 as micro
import mexc_signal_gate_v176 as gate
from mexc_geometry import directional_round
from mexc_direction import trigger_age_limit

VERSION = "ALFA_PRIMARY_FINAL_DEPTH_JIT_V1"
SOURCE = "REST_SYSTEM_JIT"
MAX_REFRESHES = 2
TIMEOUT_SECONDS = 2.
URL = "https://api.mexc.com/api/v1/contract/depth/"
DEALS_URL = "https://api.mexc.com/api/v1/contract/deals/"
DEALS_LIMIT=100
TRADE_REFRESH_VERSION="ALFA_TARGETED_JIT_TRADE_TAPE_V1"
TRADE_FIELDS=("trade_received_ts","trade_ts","trade_count","trade_window_ms","trade_imbalance")


def _clock():
    return time.time_ns() // 1_000_000


def _number(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _fresh_quote(c, snap, now):
    """A depth-only refresh cannot authenticate a different ticker/mark."""
    try:
        bid, ask = snap["best_bid"], snap["best_ask"]
        mark = c["liquidation_mark"]
        if (not all(_number(v) for v in (bid, ask, c["entry"], c["tick"], c["risk"]))
                or not bid < ask or bid != c["bid"] or ask != c["ask"]
                or bid != mark["bid"] or ask != mark["ask"]
                or type(c["quote_ts"]) is not int or not 0 <= now-c["quote_ts"] <= 60000
                or type(mark["exchange_ts"]) is not int or type(mark["received_ts"]) is not int
                or not 0 < mark["exchange_ts"] <= mark["received_ts"] <= now
                or now-mark["exchange_ts"] > 60000):
            return False
        if c["order_type"] == "MARKET":
            px = ask if c["side"] == 1 else bid
            return directional_round(px, c["tick"], c["side"]) == c["entry"]
        px = ask if c["side"] == 1 else bid
        distance = c["side"] * (px-c["entry"])
        # Same native frozen quote and a genuinely resting LIMIT; not a
        # converted/touched order. Native sizing verifies remaining geometry.
        return distance >= c["tick"] * (1-1e-9)
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


def _successful_response(payload):
    if type(payload) is not dict:return False
    code=payload.get("code")
    return (("success" not in payload or payload["success"] is True)
            and ("code" not in payload or (type(code) is int and code==0) or (type(code) is str and code=="0")))


def _parse_jit_tape(payload,received,diagnostic):
    # Strict response shape; use the existing native deals parser, including
    # its 30-second clock, side and M filters. Never use unreceived/future rows.
    rows=payload.get("data") if type(payload) is dict else None
    if (not _successful_response(payload)
            or type(rows) is not list or not 0<len(rows)<=DEALS_LIMIT
            or any(type(r) is not dict or type(r.get("t")) is not int or r["t"]<=0
                   or type(r.get("T")) is not int or type(r.get("M",2)) is not int
                   or any(type(r.get(k)) not in (int,float,str) for k in ("p","v"))
                   for r in rows)):
        raise ValueError("invalid JIT deals response")
    return micro.parse_deals(payload,received,diagnostic=diagnostic)


def _trade_snapshot_hash(symbol,snap):
    return ordinary._hash([TRADE_REFRESH_VERSION,symbol,*[snap[k] for k in TRADE_FIELDS]])


def _trade_capture(symbol,snap,requested):
    # Frozen scalar witness; the mutable depth/tape dict cannot substitute a
    # different valid observation between t1 sizing and actual creation.
    return (requested,snap["trade_ts"],snap["trade_received_ts"],snap["trade_count"],
            snap["trade_window_ms"],_trade_snapshot_hash(symbol,snap))


def _depth_snapshot_hash(symbol,snap):
    return ordinary._hash([symbol,snap["depth_ts"],snap["depth_received_ts"],snap["best_bid"],snap["best_ask"],
                           snap["depth_layout"],snap["depth_count_imbalance"],snap["depth_qty_imbalance"]])


def _bound_trade_capture(c,result,actual):
    if result.trade_capture is None:return None if "trade_refresh" in result.row else {}
    try:
        requested,source,receive,count,window,digest,depth_digest=result.trade_capture
        snap=result.snapshot
        known=c.get("signal_known_ts")
        if not (all(type(x) is int for x in (requested,source,receive,count,window,actual))
                and 0<source-window<=source<=receive
                and result.nominal_ms<=requested<=receive<=snap["depth_received_ts"]<=result.decision_ms<=actual
                and result.nominal_ms//60000==requested//60000==receive//60000==actual//60000
                and 0<count<=DEALS_LIMIT and 0<=window<=micro.MAX_AGE_MS
                and receive-(source-window)<=micro.MAX_AGE_MS and actual-source<=micro.MAX_AGE_MS
                and type(known) is int and 0<=actual-known<trigger_age_limit(c.get("trigger_tf"))
                and (not gate.freshness_enabled() or gate.freshness(c,actual)["ok"])
                and _trade_capture(c["symbol"],snap,requested)==result.trade_capture[:-1]
                and _depth_snapshot_hash(c["symbol"],snap)==depth_digest):
            return None
        return dict(version=TRADE_REFRESH_VERSION,source_kind="REST_DEALS_JIT",request_ms=requested,
                    source_ts=source,receive_ts=receive,trade_count=count,trade_window_ms=window,
                    decision_ms=result.decision_ms,checked_ms=actual,age_ms=actual-source,
                    snapshot_sha256=digest)
    except (KeyError,TypeError,ValueError,OverflowError):
        return None


@dataclass(frozen=True)
class Result:
    snapshot: dict | None
    nominal_ms: int
    decision_ms: int
    variant: str
    row: dict
    sizing: dict | None
    verdict: dict | None
    trade_capture: tuple | absence.Bound | None = None
    fallback_receipt: fallback.Receipt | None = None

    @property
    def ready(self):
        return self.snapshot is not None and self.sizing is not None and self.verdict is not None


def refreshed_pass(c):
    proof=c.get("primary_depth_admission") or {}
    return (proof.get("version")==VERSION and proof.get("source_kind")==SOURCE
            and proof.get("status")=="PASS" and proof.get("variant_sha256")==ordinary.variant_id(c))


class Cycle:
    def __init__(self, fetcher, nominal_ms, *, clock=_clock, trade_flow_diagnostics=False, jit_deals_refresh=False, candidate_authority=None, depth_fallback=False, two_phase=False, phase2_authority=None):
        self.fetcher = fetcher
        self.nominal = nominal_ms
        self.clock = clock
        self._preview = {}
        self._attempted = set()
        self._rows = []
        self._rate_limited = False
        self._skip_counts={}
        self._skips=[]
        self._trade_flow_diagnostics=trade_flow_diagnostics is True
        self._jit_deals_refresh=jit_deals_refresh is True
        self._candidate_authority=candidate_authority
        self._depth_fallback=depth_fallback is True
        self._fallback_issued={}
        self._two_phase=two_phase is True
        self._phase2_authority=phase2_authority
        self._phase2_observations={}
        self._phase2_verdicts={}
        self._sparse_scope=None
        self._sparse_issued={}
        if self._two_phase:
            import atlas_intraday as pilot
            scope=pilot._SCOPE.get()
            if (scope and scope.get('nominal_ms')==nominal_ms and scope.get('two_phase') is True
                    and scope.get('sparse_limit_tape') is True
                    and phase2_authority is pilot.phase_two_authorized
                    and callable(getattr(fetcher,'fetch_jit_scoped',None))):
                self._sparse_scope=scope

    def sparse_enabled(self,c,actual,book=None):
        import atlas_intraday as pilot
        s=self._sparse_scope
        return (s is not None and pilot._SCOPE.get() is s
                and s.get('sparse_limit_tape') is True and s.get('two_phase') is True
                and (book is None or s.get('book') is book)
                and self._deals_allowed(c,self.nominal,actual))

    def sparse_raw(self,c,actual,snap=None):
        rec=self._sparse_issued.get(id(c))
        if (not rec or rec[0] is not c or not self.sparse_enabled(c,actual)
                or not rec[1].valid_at(c,actual)):
            return None
        raw=rec[1]
        if snap is not None and not (absence.native_empty(snap,raw.received) and absence.resting(c,snap)):
            return None
        return raw

    def replay_sparse(self,c,payload,tape,parser,now):
        # PR150 may only reuse the exact captured raw public response, not
        # reclassify a failed/missing tape or use a new request.
        raw=self.sparse_raw(c,now)
        if raw is None:return None
        replay=absence.parse(c,payload,tape,parser,raw.nominal,raw.requested,raw.received)
        return raw if replay==raw else None

    def bound_sparse(self,c,result,actual):
        try:
            cap=result.trade_capture
            snap=result.snapshot
            if (type(cap) is not absence.Bound
                    or self.sparse_raw(c,actual,snap) is not cap.raw
                    or cap.depth_digest!=_depth_snapshot_hash(c['symbol'],snap)
                    or result.nominal_ms!=cap.raw.nominal
                    or result.variant!=cap.raw.variant
                    or not cap.raw.received<=snap['depth_received_ts']<=result.decision_ms<=actual):
                return None
            return cap.raw.public(result.decision_ms,actual,cap.depth_digest)
        except (AttributeError,KeyError,TypeError,ValueError,OverflowError):
            return None

    def result_tape_valid(self,c,result,actual):
        if type(result.trade_capture) is absence.Bound:
            return self.bound_sparse(c,result,actual) is not None
        return self._valid_trade(result.snapshot,actual)

    def last_sparse_wall(self,c,result,actual,ts,limit,known,*,fallback_quote=None):
        # All immutable hashes and native candidate authority have already
        # passed. Only local clocks and inexpensive scalar freshness checks
        # remain, sampled after the last potentially expensive proof work.
        wall=time.time_ns()//1000000
        raw=result.trade_capture.raw
        if not (type(actual) is int and actual<=wall and wall//60000==actual//60000==raw.nominal//60000):
            return wall,ordinary.UNKNOWN
        if wall-ts>limit:return wall,ordinary.STALE
        if not 0<=wall-raw.raw_source<=micro.MAX_AGE_MS:return wall,"JIT_TRADE_FLOW_STALE"
        if (fallback_quote is not None and not 0<=wall-fallback_quote<=ordinary.MAX_AGE_MS
                or not 0<=wall-known<trigger_age_limit(c.get("trigger_tf"))
                or c.get("quote_valid") is not True
                or not _fresh_quote(c,result.snapshot,wall)
                or gate.freshness_enabled() and not gate.freshness(c,wall)["ok"]):
            return wall,ordinary.UNKNOWN
        return wall,None

    def needs_fallback(self,c,age):
        # A stale-but-bounded observation may only proceed to actual PR150.
        return (self._depth_fallback and type(age) is int and
                ordinary.MAX_AGE_MS<age<=fallback.candidate_cap(c))

    def register_fallback(self,c,receipt,scope):
        # Called only after authentic native PR150 recovery and atomic
        # candidate replacement. No externally supplied candidate flag.
        import atlas_intraday as pilot
        if (self._depth_fallback and type(receipt) is fallback.Receipt
                and pilot._SCOPE.get() is scope and scope.get("nominal_ms")==self.nominal
                and receipt.variant==ordinary.variant_id(c)):
            self._fallback_issued[id(c)]=(c,receipt,scope)
            return True
        return False

    def authorized_age_limit(self,c,result,actual):
        import atlas_intraday as pilot
        if self._depth_fallback and result is not None and type(result.fallback_receipt) is fallback.Receipt:
            rec=result.fallback_receipt
            issued=self._fallback_issued.get(id(c))
            snap=result.snapshot
            row=result.row.get("requote") or {}
            if (issued is not None and issued[0] is c and issued[1] is rec
                    and issued[2] is pilot._SCOPE.get()
                    and issued[2].get("nominal_ms")==self.nominal==result.nominal_ms
                    and result.variant==rec.variant==result.row.get("variant_sha256")
                    and row.get("original_variant")==rec.original_variant
                    and row.get("decision_ms")==rec.decision==result.decision_ms
                    and isinstance(snap,dict) and fallback.receipt_valid(c,rec.as_dict(),actual,
                        source=snap["depth_ts"],receive=snap["depth_received_ts"],decision=result.decision_ms,
                        digest=_depth_snapshot_hash(c["symbol"],snap))):
                return fallback.candidate_cap(c)
        return ordinary.MAX_AGE_MS

    def creation_fallback_check(self,c,result,witness,actual):
        # Authenticate the same PR150 receipt after the prior native gates.
        # Sample the last cheap wall AFTER digest/authority calculations.
        if result.fallback_receipt is None:
            return None
        limit=self.authorized_age_limit(c,result,actual)
        ts=witness.get("source_ts")
        checked=witness.get("checked_ms")
        known=c.get("signal_known_ts")
        valid=(limit>ordinary.MAX_AGE_MS and witness.get("status")=="PASS"
               and witness.get("fresh_bbo_recheck")==result.fallback_receipt.as_dict()
               and all(type(v) is int for v in (ts,checked,actual,known))
               and 0<ts<=checked<=actual and _fresh_quote(c,result.snapshot,actual)
               and self.result_tape_valid(c,result,actual)
               and (not gate.freshness_enabled() or gate.freshness(c,actual)["ok"])
               and 0<=actual-known<trigger_age_limit(c.get("trigger_tf"))
               and c.get("quote_valid") is True
               and c.get("sizing") is result.sizing
               and (result.trade_capture is None or self._deals_allowed(c,result.nominal_ms,actual))
               and (type(result.trade_capture) is not absence.Bound or witness.get("trade_refresh")==
                    self.bound_sparse(c,result,(witness.get("trade_refresh") or {}).get("checked_ms"))))
        wall=time.time_ns()//1000000
        # No hash/authority work remains after this cheap creation check.
        if valid:
            valid=(actual<=wall and wall//60000==actual//60000
                   and 0<=wall-result.fallback_receipt.quote<=ordinary.MAX_AGE_MS
                   and _fresh_quote(c,result.snapshot,wall) and self.result_tape_valid(c,result,wall)
                   and 0<=wall-known<trigger_age_limit(c.get("trigger_tf"))
                   and (not gate.freshness_enabled() or gate.freshness(c,wall)["ok"]))
        reason=None if valid and wall-ts<=limit else ordinary.STALE if valid else ordinary.UNKNOWN
        if reason is None and type(result.trade_capture) is absence.Bound:
            wall,reason=self.last_sparse_wall(c,result,wall,ts,limit,known,
                                              fallback_quote=result.fallback_receipt.quote)
        status="PASS" if reason is None else "STALE" if reason==ordinary.STALE else "UNKNOWN"
        result.row.update(status=status,reason=reason,after=self._timing(ts,witness.get("receive_ts"),wall))
        if result.trade_capture is not None:
            sparse=type(result.trade_capture) is absence.Bound
            tape_source=result.trade_capture.raw.raw_source if sparse else result.trade_capture[1]
            result.row["trade_refresh"].update(final_status=status,creation_checked_ms=wall,
                    creation_depth_age_ms=wall-ts if type(ts) is int else None,
                    **{("creation_raw_recent_excluded_age_ms" if sparse else "creation_tape_age_ms"):wall-tape_source})
        if reason is not None:witness.update(status=status,reason=reason)
        else:witness.update(checked_ms=wall,age_ms=wall-ts)
        return reason

    def phase2_record(self,c,snap,verdict,decision):
        # No account writes from the network boundary. Authentic observations
        # and evaluated verdicts are transferred to the native book afterward.
        if not self._two_phase:return
        sym=c.get('symbol')
        if type(snap) is dict and self._timing(snap.get('depth_ts'),snap.get('depth_received_ts'),decision) is not None:
            self._phase2_observations[sym]=dict(snap)
        if type(verdict) is dict and type(verdict.get('ok')) is bool:
            self._phase2_verdicts[sym]=(c,dict(verdict),decision)

    def finish_phase2(self,book):
        if not self._two_phase:return
        if self._phase2_observations:
            # These BBOs were received after t0; record their real receive
            # clock, not the nominal scan clock. No missing-flow sample.
            received=max(s['depth_received_ts'] for s in self._phase2_observations.values())
            gate.observe(book,self._phase2_observations,received)
        for c,verdict,decision in self._phase2_verdicts.values():
            gate.record_phase2(book,c,verdict,decision)

    def phase2_report(self,selected=()):
        rows=self._rows
        timings=[r['after'] for r in rows if type(r.get('after')) is dict]
        receive=[t['source_to_receive_ms'] for t in timings]
        ages=[t['total_age_ms'] for t in timings]
        def span(values):
            v=sorted(values)
            return {'n':len(v),'median':v[(len(v)-1)//2] if v else None,
                    'p95':v[max(0,math.ceil(.95*len(v))-1)] if v else None,'max':v[-1] if v else None}
        report=dict(status='OBSERVED' if rows else 'NO_FINALIST_REQUEST',
                    attempted_symbols=sorted(self._attempted),attempts=len(rows),selected=len(selected),
                    standard_pass=sum(r.get('status')=='PASS' and r.get('depth_policy_tag') in (None,fallback.STANDARD) for r in rows),
                    fallback_market_pass=sum(r.get('status')=='PASS' and r.get('depth_policy_tag')==fallback.MARKET for r in rows),
                    fallback_limit_pass=sum(r.get('status')=='PASS' and r.get('depth_policy_tag')==fallback.LIMIT for r in rows),
                    deals_fetch_attempts=sum('trade_refresh' in r for r in rows),
                    depth_fetch_attempts=sum(r.get('depth_fetch_attempted') is True for r in rows),
                    ticker_recheck_attempts=sum(r.get('pr150_ticker_fetch_attempted') is True for r in rows),
                    valid_depth_observations=len(timings),unmeasured_depth=sum(r.get('depth_fetch_attempted') is True for r in rows)-len(timings),
                    source_to_receive_ms=span(receive),total_age_ms=span(ages),age_boundary='FINAL_CREATION_OR_REFUSAL',
                    received_le_2000=sum(a<=2000 for a in receive),decided_le_2000=sum(a<=2000 for a in ages),
                    decided_market_le_3000=sum(r.get('order_type')=='MARKET' and r['after']['total_age_ms']<=3000 for r in rows if type(r.get('after')) is dict),
                    decided_limit_le_3500=sum(r.get('order_type')=='LIMIT' and r['after']['total_age_ms']<=3500 for r in rows if type(r.get('after')) is dict),
                    rate_limited=self._rate_limited)
        # Read-only attribution from already-public bounded JIT receipts. An
        # unrequested Depth is not a failed Depth fetch. Preserve all existing
        # rejection codes, network budgets and account/lifecycle decisions.
        if self._two_phase and os.getenv('ALFA_PHASE2_DEPTH_ATTRIBUTION_ENABLED','false').strip().lower()=='true':
            report['depth_not_requested']=[]
            for r in rows:
                tape=r.get('trade_refresh')
                parser=tape.get('parser') if type(tape) is dict else None
                symbol,variant=r.get('symbol'),r.get('variant_sha256')
                if (r.get('order_type')!='MARKET'
                        or r.get('depth_fetch_attempted') is True
                        or r.get('pr150_ticker_fetch_attempted') is True
                        or 'after' not in r or r['after'] is not None
                        or type(symbol) is not str or not symbol or symbol not in self._attempted
                        or type(variant) is not str or re.fullmatch('[0-9a-f]{64}',variant) is None
                        or type(tape) is not dict or tape.get('outcome')!='JIT_DEALS_TRADE_FLOW_INVALID'
                        or type(tape.get('trade_count')) is not int or tape['trade_count']!=0
                        or type(parser) is not dict or parser.get('parse_status')!='NO_QUALIFYING_TRADES'
                        or type(parser.get('accepted')) is not int or parser['accepted']!=0):
                    continue
                report['depth_not_requested'].append(dict(symbol=symbol,variant_sha256=variant,
                    order_type='MARKET',reason='NOT_REQUESTED_TRADE_FLOW_INVALID'))
        return report

    def _deals_allowed(self,c,nominal,wall):
        if self._two_phase:
            try:return callable(self._phase2_authority) and self._phase2_authority(c,nominal,wall) is True
            except Exception:return False
        if not self._jit_deals_refresh:return False
        if self._candidate_authority is None:return True # explicit detached fixture
        try:return self._candidate_authority(c,nominal,wall) is True
        except Exception:return False

    def preview_pass(self, c):
        vid = ordinary.variant_id(c)
        if vid:
            # The exact in-memory nominee, not a passed sibling or a supplied
            # candidate flag. No field is added to the candidate or ledger.
            self._preview[id(c)] = (c, vid)

    def confirmed(self, c):
        ref = self._preview.get(id(c))
        return bool(ref and ref[0] is c and ref[1] == ordinary.variant_id(c))

    def try_refresh(self, c, book, old, nominal, *, size_for_time):
        """Call only after native candidate filters and second funded sizing.

        Nothing here writes the book. Valid refresh attempts never retry and
        a failed attempt cannot subsequently be reused by a sibling.
        """
        def identity():
            p=c.get(alt.PROOF) or {};source=p.get("source") or {};zone=source.get("zone") or {}
            step=zone.get("step",source.get("step"))
            return dict(variant_sha256=ordinary.variant_id(c),symbol=c.get("symbol"),side=c.get("side"),
                        order_type=c.get("order_type"),event_sha256=ordinary._hash(c.get("signal_event_key")),
                        target_origin=c.get("primary_target_origin"),source_type=source.get("source_type") or ("SWING" if step else None),
                        source_tf=alt._SOURCE_DIAG_TF.get(step),zone_kind=zone.get("kind"))
        def skip(reason,detail=None):
            self._skip_counts[reason]=self._skip_counts.get(reason,0)+1
            if len(self._skips)<64:
                row=dict(identity(),reason=reason)
                if detail is not None:row['trade_flow_preflight']=detail
                self._skips.append(row)
            return None
        if nominal != self.nominal or not self.confirmed(c):
            return skip("PREVIEW_OR_NOMINAL_UNKNOWN")
        allowed=getattr(self.fetcher,"can_request",None)
        if callable(allowed) and not allowed():
            return skip("COOLDOWN")
        if not alt.jit_eligible(c,nominal):
            return skip("TARGET_PROOF_UNSUPPORTED")
        if self._rate_limited or len(self._attempted) >= MAX_REFRESHES or c.get("symbol") in self._attempted:
            return skip("REFRESH_CAP_OR_DUPLICATE")
        before_clock = self.clock()
        known=c.get("signal_known_ts")
        if (type(before_clock) is not int or before_clock//60000!=nominal//60000
                or not nominal<=before_clock or type(known) is not int
                or not 0<=before_clock-known<trigger_age_limit(c.get("trigger_tf"))
                or c.get("quote_valid") is not True):
            return skip("CLOCK_OR_QUOTE_EXPIRED")
        before = ordinary.check(c, old, nominal, before_clock)
        # UNKNOWN is not proof of a formerly valid native observation.
        if self._two_phase:
            # The absent original snapshot is deliberate, not a fabricated
            # stale book. All new flow comes from actual phase2 public GETs.
            if before['status']!='UNKNOWN' or old:return skip('PHASE2_UNEXPECTED_BASELINE')
            old={}
        elif before["status"] != "STALE":
            return skip("BASELINE_NOT_STALE")
        # Never start a GET without a fresh frozen native quote/mark.
        # A missing/invalid retained tape is still a hard rejection unless
        # the explicit targeted deals capability obtains a fresh observation.
        vid = ordinary.variant_id(c)
        symbol = c.get("symbol")
        if type(symbol) is not str or re.fullmatch(r"[A-Z0-9]{1,24}_USDT",symbol) is None:
            return skip("SYMBOL_UNKNOWN")
        if not _fresh_quote(c, {"best_bid": c.get("bid"), "best_ask": c.get("ask")}, before_clock):
            return skip("BBO_OR_MARK_INVALID")
        needs_tape=self._two_phase or not self._valid_trade(old,before_clock)
        targeted=self._deals_allowed(c,nominal,before_clock)
        detail=None
        if needs_tape:
            if self._two_phase:
                detail={'status':'DEFERRED_PHASE2'}
            elif self._trade_flow_diagnostics or self._jit_deals_refresh:
                try:detail=micro.trade_flow_preflight_diagnostic(old,before_clock)
                except Exception:detail={'status':'OBSERVER_ERROR'}
            if not targeted:return skip("TRADE_FLOW_INVALID",detail)
        # The unchanged gate also protects signal age & existing spread/flow.
        if not gate.check(c,old,book,before_clock,**({'defer_flow':True} if self._two_phase else {}))["ok"]:
            return skip("FLOW_GATE_REJECTED")
        if callable(allowed) and not allowed():
            return skip("COOLDOWN")
        request_clock=before_clock
        if needs_tape:
            # Exact local fetch-call boundary (wire send is separately measured
            # by the owned transport). Refuse a newly expired prefix before I/O.
            request_clock=self.clock()
            if (type(request_clock) is not int or request_clock<before_clock or request_clock//60000!=nominal//60000
                    or not 0<=request_clock-known<trigger_age_limit(c.get("trigger_tf"))
                    or not _fresh_quote(c,{"best_bid":c.get("bid"),"best_ask":c.get("ask")},request_clock)):
                return skip("JIT_DEALS_CLOCK_OR_QUOTE_CHANGED",detail)
            if not self._deals_allowed(c,nominal,request_clock):return skip("JIT_DEALS_SCOPE_EXPIRED",detail)
            if not gate.check(c,old,book,request_clock,**({'defer_flow':True} if self._two_phase else {}))["ok"]:return skip("FLOW_GATE_REJECTED",detail)
            if callable(allowed) and not allowed():return skip("COOLDOWN")
        self._attempted.add(symbol)
        row = dict(identity(), status="ERROR", reason="JIT_ERROR",
                   before=self._timing(before["source_ts"], before["receive_ts"], before_clock),
                   after=None)
        self._rows.append(row)
        tape_note=None
        if needs_tape:
            # The symbol budget was consumed BEFORE the first GET. There is
            # no retry, even when the tape leg never produces usable data.
            tape_note=dict(version=TRADE_REFRESH_VERSION,status="ATTEMPTED",
                           source_kind="REST_DEALS_JIT",request_ms=request_clock,
                           before=detail,receive_ts=None,source_ts=None)
            row["trade_refresh"]=tape_note
        def failed(reason, decision, status="ERROR", snap=None):
            row["reason"], row["status"] = reason, status
            if tape_note is not None:tape_note["outcome"]=reason
            if snap is not None:
                row["after"] = self._timing(snap["depth_ts"], snap["depth_received_ts"], decision)
            return Result(None, nominal, decision, vid, row, None, None)
        trade=old;capture=None;sparse=None;depth_start_clock=before_clock;leg="DEPTH"
        try:
            begun=time.monotonic()
            timeout=TIMEOUT_SECONDS
            def fetch_leg(url,timeout):
                # The real owned MarketSession refuses a new wire send after
                # the shared monotonic budget or owner cutoff, including pool
                # and limiter waits. Detached test fetchers remain callable.
                scoped=getattr(self.fetcher,"fetch_jit_scoped",None)
                if needs_tape and (self._candidate_authority is not None or self._two_phase) and callable(scoped):
                    def authorize():
                        wall=self.clock()
                        return (type(wall) is int and nominal<=wall and wall//60000==nominal//60000
                                and 0<=wall-known<trigger_age_limit(c.get("trigger_tf"))
                                and _fresh_quote(c,{"best_bid":c.get("bid"),"best_ask":c.get("ask")},wall)
                                and self._deals_allowed(c,nominal,wall)
                                and (sparse is None or self.sparse_raw(c,wall) is sparse))
                    return scoped(url,timeout=timeout,deadline=begun+TIMEOUT_SECONDS,authorize=authorize)
                return getattr(self.fetcher,"fetch_jit",self.fetcher)(url,timeout=timeout)
            if needs_tape:
                leg="DEALS"
                payload=fetch_leg(DEALS_URL+symbol+"?limit=100",timeout)
                tape_rcv=self.clock()
                tape_note["receive_ts"]=tape_rcv if type(tape_rcv) is int else None
                if type(payload) is dict and payload.get("code") in (429,"429"):
                    self._rate_limited=True
                    return failed("JIT_DEALS_RATE_LIMITED",tape_rcv)
                tape_elapsed=time.monotonic()-begun
                tape_note["deals_elapsed_ms"]=round(tape_elapsed*1000,3)
                if not 0<=tape_elapsed<=TIMEOUT_SECONDS:
                    return failed("JIT_DEALS_TOTAL_TIMEOUT",tape_rcv)
                if (type(tape_rcv) is not int or tape_rcv<request_clock or tape_rcv//60000!=nominal//60000
                        or not _fresh_quote(c,{"best_bid":c.get("bid"),"best_ask":c.get("ask")},tape_rcv)):
                    return failed("JIT_DEALS_CLOCK_OR_QUOTE_CHANGED",tape_rcv)
                if not self._deals_allowed(c,nominal,tape_rcv):
                    return failed("JIT_DEALS_SCOPE_EXPIRED",tape_rcv)
                parser={}
                try:new_tape=_parse_jit_tape(payload,tape_rcv,parser)
                except (KeyError,TypeError,ValueError,OverflowError,AttributeError):
                    return failed("JIT_DEALS_INVALID_RESPONSE",tape_rcv)
                tape_note.update(parser={k:parser.get(k) for k in ("parse_status","rows_total","accepted",
                    "filtered_age","filtered_future","filtered_side","filtered_m1")},
                    source_ts=new_tape["trade_ts"],trade_count=new_tape["trade_count"],
                    trade_window_ms=new_tape["trade_window_ms"])
                if not self._valid_trade(new_tape,tape_rcv):
                    if (self.sparse_enabled(c,tape_rcv,book)
                            and absence.resting(c,{"best_bid":c.get("bid"),"best_ask":c.get("ask")})):
                        sparse=absence.parse(c,payload,new_tape,parser,nominal,request_clock,tape_rcv)
                    if sparse is None:return failed("JIT_DEALS_TRADE_FLOW_INVALID",tape_rcv)
                    self._sparse_issued[id(c)]=(c,sparse)
                    tape_note.update(status="NO_QUALIFYING_RECENT_DEALS_AT_RECEIVE",
                        sparse_reason=absence.REASON,raw_recent_excluded_source_ts=sparse.raw_source,
                        raw_response_sha256=sparse.raw_sha256)
                # Never merge a stale/missing tape with a later partial one.
                # Native prior depth/spread/flow gates already passed; repeat
                # with the exact refreshed tape BEFORE a depth GET.
                trade={**old,**new_tape}
                verdict=gate.check(c,trade,book,tape_rcv,**({"defer_flow":True} if sparse is not None else {}))
                if not verdict["ok"]:
                    self.phase2_record(c,None,verdict,tape_rcv)
                    return failed(verdict.get("reason") or "JIT_DEALS_FLOW_BLOCKED",tape_rcv)
                if callable(allowed) and not allowed():
                    self._rate_limited=True
                    return failed("JIT_DEALS_COOLDOWN",tape_rcv)
                if sparse is None:
                    capture=_trade_capture(symbol,new_tape,request_clock)
                    tape_note.update(status="VALID_AT_RECEIVE",snapshot_sha256=capture[-1])
                depth_start_clock=tape_rcv
                elapsed=time.monotonic()-begun
                timeout=TIMEOUT_SECONDS-elapsed
                if not 0<timeout<=TIMEOUT_SECONDS:
                    return failed("JIT_DEALS_TOTAL_TIMEOUT",tape_rcv)
                tape_note["depth_timeout_ms"]=round(timeout*1000,3)
            leg="DEPTH"
            if targeted:row["depth_fetch_attempted"]=True
            payload = fetch_leg(URL+symbol+"?limit=10",timeout)
            elapsed=time.monotonic()-begun
            if tape_note is not None:tape_note["both_get_elapsed_ms"]=round(elapsed*1000,3)
            if targeted and type(payload) is dict and payload.get("code") in (429,"429"):
                self._rate_limited=True
                return failed("JIT_DEPTH_RATE_LIMITED",self.clock())
            if elapsed>TIMEOUT_SECONDS or (needs_tape and elapsed<0):
                return failed("JIT_TOTAL_TIMEOUT",self.clock())
            rcv = self.clock()
            if (type(payload) is not dict or payload.get("success") is False or type(payload.get("data")) is not dict
                    or needs_tape and not _successful_response(payload)):
                return failed("JIT_INVALID_RESPONSE", rcv)
            d = payload["data"]
            ts = d.get("timestamp")
            if type(ts) is not int or not 0 < ts <= rcv or rcv < depth_start_clock or (before["source_ts"] is not None and ts < before["source_ts"]) or (c.get("primary_target_origin")=="ALTERNATIVE_BASE" and ts<nominal):
                return failed("JIT_INVALID_SOURCE_CLOCK", rcv)
            for side in ("asks", "bids"):
                # Actual REST contracts/order counts; reject malformed, duplicate,
                # partial or boolean levels rather than silently parsing a prefix.
                levels = d.get(side)
                if (type(levels) is not list or len(levels) != 10
                        or any(type(r) is not list or len(r) != 3 or not all(_number(x) for x in r)
                               for r in levels)
                        or len({r[0] for r in levels}) != len(levels)):
                    return failed("JIT_INCOMPLETE_DEPTH", rcv)
            if rcv-ts > ordinary.MAX_AGE_MS and not self.needs_fallback(c,rcv-ts):
                snap = dict(depth_ts=ts, depth_received_ts=rcv)
                return failed(ordinary.STALE, rcv, "STALE", snap)
            snap = micro.parse_depth(payload, rcv)
            snap.update({k:trade.get(k) for k in TRADE_FIELDS})
            snap["symbol"] = symbol
            decision = self.clock()
            if decision < rcv or decision <= nominal or decision//60000 != nominal//60000:
                return failed("JIT_DECISION_PREFIX_CHANGED", decision, snap=snap)
            if needs_tape and not self._deals_allowed(c,nominal,decision):
                return failed("JIT_DEALS_SCOPE_EXPIRED",decision,snap=snap)
            if decision-ts > ordinary.MAX_AGE_MS:
                if self.needs_fallback(c,decision-ts):
                    # Return the parsed observation only as a failed attempt,
                    # never as a ready Result. PR150 owns authentic recheck.
                    return failed(fallback.RECHECK_REQUIRED,decision,snap=snap)
                return failed(ordinary.STALE, decision, "STALE", snap)
            if self._two_phase:self.phase2_record(c,snap,None,decision)
            if not _fresh_quote(c, snap, decision):
                return failed("JIT_BBO_OR_MARK_CHANGED", decision, snap=snap)
            if sparse is None:
                tape_ok=self._valid_trade(snap,decision)
            else:
                tape_ok=self.sparse_raw(c,decision,snap) is sparse
            if not tape_ok:return failed("JIT_TRADE_FLOW_STALE", decision, snap=snap)
            verdict = gate.check(c, snap, book, decision)
            self.phase2_record(c,snap,verdict,decision)
            if not verdict["ok"]:
                return failed(verdict.get("reason") or "JIT_FLOW_BLOCKED", decision, snap=snap)
            if sparse is not None:capture=absence.Bound(sparse,_depth_snapshot_hash(symbol,snap))
            elif capture is not None:capture=(*capture,_depth_snapshot_hash(symbol,snap))
            sizing = size_for_time(c, decision)
            if sizing is None:
                return failed("JIT_FINAL_RECHECK_FAILED", decision, snap=snap)
            row.update(status="READY", reason=None, after=self._timing(ts, rcv, decision))
            if tape_note is not None:tape_note.update(status="NO_QUALIFYING_RECENT_DEALS_AT_T1" if sparse is not None else "VALID_AT_T1",decision_ms=decision)
            return Result(snap, nominal, decision, vid, row, sizing, verdict,capture)
        except Exception as exc:
            # A shared transport exposes HTTP 429 as status/code or its own
            # typed RateLimited. Do not issue the second bounded refresh.
            if (getattr(exc, "code", None) == 429 or getattr(exc, "status", None) == 429
                    or type(exc).__name__ == "RateLimited"
                    or targeted and (getattr(exc,"code",None)=="429" or getattr(exc,"status",None)=="429")):
                self._rate_limited = True
            return failed(("JIT_DEALS_ERROR_" if leg=="DEALS" else "JIT_ERROR_")+type(exc).__name__, before_clock)

    @staticmethod
    def _valid_trade(snap, now):
        try:
            a, b = snap["trade_ts"], snap["trade_received_ts"]
            v = snap["trade_imbalance"]
            return bool(type(a) is int and type(b) is int and 0 < a <= b <= now
                        and now-a <= micro.MAX_AGE_MS and type(snap["trade_count"]) is int
                        and snap["trade_count"] > 0 and type(v) in (int, float)
                        and math.isfinite(v) and -1 <= v <= 1)
        except (KeyError, TypeError, ValueError):
            return False

    @staticmethod
    def _timing(ts, rcv, actual):
        if all(type(x) is int for x in (ts, rcv, actual)) and 0 < ts <= rcv <= actual:
            return dict(source_to_receive_ms=rcv-ts, receive_to_target_ms=actual-rcv,
                        total_age_ms=actual-ts)
        return None

    def final_check(self, c, result, old, actual):
        """Actual scanner creation-boundary proof; do not relax t0's check."""
        if not result.ready:
            w = ordinary.check(c, old, result.nominal_ms, actual)
            if w["status"] == "PASS":  # wall clock rollback must never rescue
                w.update(status="UNKNOWN", reason=ordinary.UNKNOWN)
            return w
        snap = result.snapshot
        ts, rcv = snap["depth_ts"], snap["depth_received_ts"]
        proof = dict(version=VERSION, source_kind=SOURCE, variant_sha256=result.variant,
                     status="UNKNOWN", reason=ordinary.UNKNOWN, source_ts=ts,
                     receive_ts=rcv, checked_ms=actual, age_ms=None, snapshot_sha256=None,
                     nominal_ms=result.nominal_ms, jit_decision_ms=result.decision_ms)
        result.row["after"] = self._timing(ts, rcv, actual)
        alt_pair=alt.jit_receipt_pair(c,(result.sizing.get("primary_leverage_witness") or {}).get("candidate",{}),
                                      result.nominal_ms,result.decision_ms)
        # Replay of an ALT proof may itself take time. Last wall sample
        # is taken AFTER that work, not before it.
        final_wall=time.time_ns()//1000000
        if final_wall<actual:alt_pair=None
        actual=max(actual,final_wall)
        proof['checked_ms']=actual
        result.row["after"]=self._timing(ts,rcv,actual)
        tape_proof=self.bound_sparse(c,result,actual) if type(result.trade_capture) is absence.Bound else _bound_trade_capture(c,result,actual)
        if (tape_proof is not None and (result.trade_capture is None or self._deals_allowed(c,result.nominal_ms,actual))
                and alt_pair is not None and ordinary.variant_id(c) == result.variant and type(actual) is int
                and 0 < ts <= rcv <= result.decision_ms <= actual
                and result.nominal_ms <= rcv and actual//60000 == result.decision_ms//60000
                and snap.get("depth_layout") == micro.REST_DEPTH_LAYOUT
                and _fresh_quote(c, snap, actual) and self.result_tape_valid(c,result,actual)
                and c.get("sizing") is result.sizing):
            proof.update(alt_pair)
            if tape_proof:proof["trade_refresh"]=tape_proof
            if alt_pair:proof['alt_snapshot']=[c['symbol'],ts,rcv,snap['best_bid'],snap['best_ask'],micro.REST_DEPTH_LAYOUT,snap['depth_count_imbalance'],snap['depth_qty_imbalance']]
            proof.update(age_ms=actual-ts, snapshot_sha256=ordinary._hash(
                [c["symbol"], ts, rcv, snap["best_bid"], snap["best_ask"], micro.REST_DEPTH_LAYOUT,
                 snap["depth_count_imbalance"], snap["depth_qty_imbalance"]]))
            limit=self.authorized_age_limit(c,result,actual)
            if proof["age_ms"]<=limit and (result.fallback_receipt is None or limit>ordinary.MAX_AGE_MS):
                proof.update(status="PASS",reason=None)
                if self._depth_fallback or getattr(self,"_two_phase",False):
                    proof["depth_policy_tag"]=fallback.STANDARD
                    if limit>ordinary.MAX_AGE_MS:
                        proof.update(depth_policy_tag=fallback.tag(c),fresh_bbo_recheck=result.fallback_receipt.as_dict())
                    result.row["depth_policy_tag"]=proof["depth_policy_tag"]
            else:proof.update(status="STALE",reason=ordinary.STALE)
        result.row.update(status=proof["status"], reason=proof["reason"])
        if result.trade_capture is not None:
            result.row["trade_refresh"].update(final_status="PRE_CREATION_PASS" if proof["status"]=="PASS" else proof["status"],
                                               checked_ms=actual)
        return proof

    def creation_recheck(self,c,result,witness,actual,*,minimum_wall=None):
        """Last cheap wall-clock gate AFTER all tape/Depth and ALT hashes.

        No rehash or source substitution here: the immutable checked receipt
        already binds the exact observations. The scanner records this later
        actual boundary separately and rejects before any reservation/write.
        """
        reason=None
        checked=witness.get("checked_ms")
        ts=witness.get("source_ts")
        tape=witness.get("trade_refresh") or {}
        sparse=type(result.trade_capture) is absence.Bound
        if sparse:
            expected=self.bound_sparse(c,result,checked)
            raw=result.trade_capture.raw
            tape_source=tape.get("raw_recent_excluded_source_ts")
            # Re-sample the final wall AFTER receipt/digest verification.
            wall=time.time_ns()//1000000
            if (expected is None or tape!=expected or type(actual) is not int
                    or wall<actual or (minimum_wall is not None and wall<minimum_wall)):
                reason=ordinary.UNKNOWN
            else:actual=wall
            expected_source,expected_receive,expected_digest=raw.raw_source,raw.received,raw.raw_sha256
            got_digest=tape.get("raw_response_sha256")
        else:
            tape_source=tape.get("source_ts")
            expected_source=result.trade_capture[1] if result.trade_capture is not None else None
            expected_receive=result.trade_capture[2] if result.trade_capture is not None else None
            expected_digest=result.trade_capture[-2] if result.trade_capture is not None else None
            got_digest=tape.get("snapshot_sha256")
        known=c.get("signal_known_ts")
        snap=result.snapshot
        if reason is not None or not (result.trade_capture is not None and witness.get("status")=="PASS"
                and all(type(x) is int for x in (actual,checked,ts,tape_source,known))
                and 0<ts<=checked<=actual and 0<tape_source<=checked
                and (minimum_wall is None or type(minimum_wall) is int and minimum_wall<=actual)
                and actual//60000==checked//60000==result.decision_ms//60000
                and tape_source==expected_source and tape.get("receive_ts")==expected_receive
                and got_digest==expected_digest):
            reason=ordinary.UNKNOWN
        elif not self._deals_allowed(c,result.nominal_ms,actual):reason="JIT_DEALS_SCOPE_EXPIRED"
        elif actual-ts>self.authorized_age_limit(c,result,actual):reason=ordinary.STALE
        elif actual-tape_source>micro.MAX_AGE_MS:reason="JIT_TRADE_FLOW_STALE"
        elif (not 0<=actual-known<trigger_age_limit(c.get("trigger_tf"))
              or c.get("quote_valid") is not True or not _fresh_quote(c,snap,actual)
              or not self.result_tape_valid(c,result,actual)
              or gate.freshness_enabled() and not gate.freshness(c,actual)["ok"]):
            reason=ordinary.UNKNOWN
        if reason is None and sparse:
            limit=self.authorized_age_limit(c,result,actual)
            actual,reason=self.last_sparse_wall(c,result,actual,ts,limit,known,
                fallback_quote=c.get("quote_ts") if result.row.get("requote") else None)
        status="PASS" if reason is None else ("STALE" if reason==ordinary.STALE else "UNKNOWN")
        result.row["trade_refresh"].update(final_status=status,creation_checked_ms=actual,
            creation_depth_age_ms=actual-ts if type(actual) is int and type(ts) is int else None,
            **{("creation_raw_recent_excluded_age_ms" if sparse else "creation_tape_age_ms"):
               actual-tape_source if type(actual) is int and type(tape_source) is int else None})
        result.row.update(status=status,reason=reason,after=self._timing(ts,witness.get("receive_ts"),actual))
        if reason is not None:witness.update(status=status,reason=reason)
        return reason

    def report(self,selected=()):
        out=dict(jit_source_kind=SOURCE,jit_attempts=len(self._rows),
                    jit_fresh_pass=sum(r["status"] == "PASS" for r in self._rows),
                    jit_still_stale=sum(r["status"] == "STALE" for r in self._rows),
                    jit_error=sum(r["status"] not in ("PASS", "STALE") for r in self._rows),
                    jit_skip_counts=dict(self._skip_counts),jit_skip_records=list(self._skips),
                    jit_skip_omitted=max(0,sum(self._skip_counts.values())-len(self._skips)),
                    jit_records=[dict(r,selected=r["variant_sha256"] in {ordinary.variant_id(c) for c in selected}) for r in self._rows])
        if self._depth_fallback or getattr(self,"_two_phase",False):
            out.update(depth_fallback_enabled=self._depth_fallback,
                       depth_policy_pass_counts={t:sum(r.get("depth_policy_tag")==t and r.get("status")=="PASS"
                            for r in self._rows) for t in (fallback.STANDARD,fallback.MARKET,fallback.LIMIT)},
                       depth_fallback_recheck_attempts=sum(r.get("fallback_recheck_attempted") is True for r in self._rows))
        if self._jit_deals_refresh or self._two_phase:
            tapes=[r["trade_refresh"] for r in self._rows if "trade_refresh" in r]
            out.update(jit_deals_attempts=len(tapes),
                       jit_depth_fetch_calls=sum(r.get("depth_fetch_attempted") is True for r in self._rows),
                       jit_deals_valid_at_t1=sum(t["status"]=="VALID_AT_T1" for t in tapes),
                       jit_deals_final_pass=sum(t.get("final_status")=="PASS" and t.get("sparse_reason")!=absence.REASON for t in tapes))
            if self._sparse_scope is not None:
                out.update(limit_sparse_tape_enabled=True,
                    jit_no_qualifying_recent_deals=sum(t.get("sparse_reason")==absence.REASON for t in tapes),
                    jit_no_qualifying_limit_final_pass=sum(t.get("sparse_reason")==absence.REASON and t.get("final_status")=="PASS" for t in tapes))
        return out
