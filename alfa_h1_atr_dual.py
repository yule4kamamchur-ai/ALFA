"""Default-OFF candidate-specific H1 buffer adaptation on one owned JIT observation.

No network call or ledger writes. The native caller independently validates
both candidates; the baseline is the only network nominee. The scanner owns
the single actual commit and retains the baseline on an alternate decline.
"""
from copy import deepcopy
from dataclasses import dataclass

import alfa_jit_depth_refresh as jit
import alfa_limit_tape_absence as absence
import alfa_primary_alt_horizon as alt
import atlas_requote as requote
import alfa_depth_fallback as fallback
import time
import os

MIN_LOCAL_HEADROOM_MS=250
PAIR_FIELDS=('symbol','signal_id','signal_event_key','v167_route','side','order_type',
             'entry','tp','target_kind','primary_target_origin','signal_known_ts','trigger_tf')


@dataclass(frozen=True)
class Pair:
    base: dict
    adjusted: dict
    base_variant: str
    adjusted_variant: str
    cycle: object
    nominal: int
    factor: float | None = None
    atr_pct: float | None = None


def pair(cycle, base, adjusted, *, factor=None, atr_pct=None):
    """Both exact object identities must have independent native preview authority."""
    if (base is adjusted or not cycle._two_phase or not cycle.confirmed(base)
            or not cycle.confirmed(adjusted) or not isinstance(cycle.fetcher,requote.Capture)
            or any(base.get(k)!=adjusted.get(k) for k in PAIR_FIELDS)
            or not alt.jit_eligible(base,cycle.nominal) or not alt.jit_eligible(adjusted,cycle.nominal)):
        return None
    b,a=jit.ordinary.variant_id(base),jit.ordinary.variant_id(adjusted)
    if not b or not a or b==a or base.get('stop')==adjusted.get('stop'):return None
    if not cycle._deals_allowed(base,cycle.nominal,cycle.nominal) or not cycle._deals_allowed(adjusted,cycle.nominal,cycle.nominal):return None
    out=Pair(base,adjusted,b,a,cycle,cycle.nominal,factor,atr_pct)
    records=getattr(cycle,'_atr_pairs',None)
    if records is None:records={};cycle._atr_pairs=records
    if id(base) in records:return None
    records[id(base)]=out
    return out


def _capture(pair,base_result,book,decision):
    """Parse exact owned responses and issue a fresh candidate-specific tape proof."""
    cyc,base,c=pair.cycle,pair.base,pair.adjusted
    snap=base_result.snapshot
    received=snap['depth_received_ts']
    # Reparse the exact owned raw responses; no caller-supplied snapshot.
    wire=cyc.fetcher
    _,raw_depth=wire.raw[jit.URL+c['symbol']+'?limit=10']
    _,raw_deals=wire.raw[jit.DEALS_URL+c['symbol']+'?limit=100']
    depth=jit.micro.parse_depth(raw_depth,received)
    depth['symbol']=c['symbol']
    if not jit._successful_response(raw_depth) or jit._depth_snapshot_hash(c['symbol'],depth)!=jit._depth_snapshot_hash(c['symbol'],snap):
        raise ValueError("ATR_SOURCE")
    note=base_result.row['trade_refresh']
    request,tape_receive=note['request_ms'],note['receive_ts']
    parser={}
    tape=jit._parse_jit_tape(raw_deals,tape_receive,parser)
    depth.update({k:tape.get(k) for k in jit.TRADE_FIELDS})
    if any(depth.get(k)!=snap.get(k) for k in jit.TRADE_FIELDS):raise ValueError("ATR_SOURCE")
    digest=jit._depth_snapshot_hash(c['symbol'],depth)
    sparse=None
    if type(base_result.trade_capture) is absence.Bound:
        initial=base_result.trade_capture.raw
        observed=absence.parse(base,raw_deals,tape,parser,pair.nominal,request,tape_receive)
        if observed!=initial or not cyc.sparse_enabled(c,decision,book) or not absence.resting(c,depth):raise ValueError("ATR_SOURCE")
        sparse=absence.parse(c,raw_deals,tape,parser,pair.nominal,request,tape_receive)
        if sparse is None or sparse.variant!=pair.adjusted_variant or sparse.raw_sha256==initial.raw_sha256 or not sparse.valid_at(c,decision):raise ValueError("ATR_SOURCE")
        capture=absence.Bound(sparse,digest)
    else:
        capture=(*jit._trade_capture(c['symbol'],tape,request),digest)
        if capture!=base_result.trade_capture or not cyc._valid_trade(depth,decision):raise ValueError("ATR_SOURCE")
    return depth,capture,sparse


def derive_standard(pair, base_result, book, *, size_for_time):
    """Derive an independently bound strict-2000ms receipt on one captured response.

    PR150 uses separate proof derivation below.
    A failure here returns None; callers retain the baseline untouched. Scope-
    bound sparse registration is an ephemeral Cycle field, never a ledger write.
    """
    cyc,base,c=pair.cycle,pair.base,pair.adjusted
    # Exact current baseline result, never a forged sibling or a stale pair.
    if (not base_result.ready or base_result.fallback_receipt is not None
            or base_result.row.get('requote') is not None
            or base_result.variant!=pair.base_variant or base_result.nominal_ms!=pair.nominal
            or not cyc.confirmed(base) or not cyc.confirmed(c)
            or jit.ordinary.variant_id(c)!=pair.adjusted_variant
            or base.get('sizing') is not base_result.sizing
            or any(base.get(k)!=c.get(k) for k in PAIR_FIELDS)):
        return None
    snap=base_result.snapshot
    try:
        decision=cyc.clock()
        ts,received=snap['depth_ts'],snap['depth_received_ts']
        if (not pair.nominal<=base_result.decision_ms<=decision
                or decision<(base_result.row.get('trade_refresh') or {}).get('creation_checked_ms',base_result.decision_ms)
                or decision//60000!=pair.nominal//60000
                or not 0<=decision-ts<=jit.ordinary.MAX_AGE_MS
                or not cyc._deals_allowed(base,pair.nominal,decision)
                or not cyc._deals_allowed(c,pair.nominal,decision)
                or not jit._fresh_quote(c,snap,decision)
                or not cyc.result_tape_valid(base,base_result,decision)):
            return None
        depth,capture,sparse=_capture(pair,base_result,book,decision)
        verdict=jit.gate.check(c,depth,book,decision)
        if not verdict['ok']:return None
        if sparse is not None:cyc._sparse_issued[id(c)]=(c,sparse)
        try:
            sizing=size_for_time(c,decision)
            if sizing is None:return None
        finally:
            if sparse is not None and ('sizing' not in locals() or sizing is None):
                cyc._sparse_issued.pop(id(c),None)
        row=deepcopy(base_result.row)
        row.update(variant_sha256=pair.adjusted_variant,status='READY',reason=None,
                   after=cyc._timing(ts,received,decision))
        # Only actual transport clocks are retained. Final candidate status
        # and sparse identity are independently established below.
        d=row['trade_refresh']
        for key in ('final_status','checked_ms','creation_checked_ms','creation_depth_age_ms','creation_raw_recent_excluded_age_ms','creation_tape_age_ms'):
            d.pop(key,None)
        d['decision_ms']=decision
        if sparse is not None:
            d['raw_response_sha256']=sparse.raw_sha256
            d['raw_recent_excluded_source_ts']=sparse.raw_source
        result=jit.Result(depth,pair.nominal,decision,pair.adjusted_variant,row,sizing,verdict,capture)
        return result
    except (AttributeError,KeyError,TypeError,ValueError,ArithmeticError):
        cyc._sparse_issued.pop(id(c),None)
        return None


def derive_requote(pair,base_result,book,budget):
    """Independent PR150 candidate receipt on the same validated ticker response."""
    cyc,base,c=pair.cycle,pair.base,pair.adjusted
    rec=(getattr(cyc,'_atr_requotes',{}) or {}).get(id(base))
    if (not rec or rec[0] is not pair or rec[1] is not base_result or not base_result.ready
            or not cyc.confirmed(c) or base.get('sizing') is not base_result.sizing
            or base_result.row.get('requote',{}).get('original_variant')!=pair.base_variant
            or any(base.get(k)!=c.get(k) for k in PAIR_FIELDS if k!='entry')):
        return None
    ticker,deadline=rec[2],rec[3]
    old_quote=c['quote_ts'];old_entry=c['entry']
    try:
        actual=cyc.clock()
        if (not pair.nominal<=base_result.decision_ms<=actual
                or actual<(base_result.row.get('trade_refresh') or {}).get('creation_checked_ms',base_result.decision_ms)
                or actual//60000!=pair.nominal//60000 or time.monotonic()>deadline
                or not cyc._deals_allowed(base,pair.nominal,actual)
                or not cyc._deals_allowed(c,pair.nominal,actual)
                or not cyc.result_tape_valid(base,base_result,actual)):
            return None
        ts=base_result.snapshot['depth_ts']
        limit=cyc.authorized_age_limit(base,base_result,actual)
        if not 0<=actual-ts<=limit:return None
        depth,capture,sparse=_capture(pair,base_result,book,actual)
        adjusted=requote._geometry(c,depth,ticker,actual)
        if (adjusted['entry']!=base['entry'] or adjusted['stop']!=c['stop']
                or adjusted['tp']!=base['tp'] or not jit._fresh_quote(adjusted,depth,actual)):
            return None
        if sparse is not None and not (sparse.valid_at(adjusted,actual) and absence.resting(adjusted,depth)):return None
        verdict=jit.gate.check(adjusted,depth,book,actual)
        if not verdict['ok']:return None
        sizing=requote._fund(adjusted,book,budget,actual)
        vid=jit.ordinary.variant_id(adjusted)
        if not vid or time.monotonic()>deadline:return None
        fresh_receipt=None
        if base_result.fallback_receipt is not None:
            if not cyc.needs_fallback(adjusted,actual-ts):return None
            digest=jit._depth_snapshot_hash(adjusted['symbol'],depth)
            fresh_receipt=fallback.Receipt(vid,pair.adjusted_variant,ts,depth['depth_received_ts'],
                actual,adjusted['quote_ts'],digest,jit.ordinary._hash(adjusted['liquidation_mark']))
            if not fallback.receipt_valid(adjusted,fresh_receipt.as_dict(),actual,
                    source=ts,receive=depth['depth_received_ts'],decision=actual,digest=digest):return None
        else:
            if actual-ts>jit.ordinary.MAX_AGE_MS:return None
        row=deepcopy(base_result.row)
        row.update(variant_sha256=vid,status='READY',reason=None,after=cyc._timing(ts,depth['depth_received_ts'],actual),
            requote=dict(original_variant=pair.adjusted_variant,original_entry=old_entry,
                         original_quote_ms=old_quote,decision_ms=actual,entry=adjusted['entry']))
        d=row['trade_refresh']
        for key in ('final_status','checked_ms','creation_checked_ms','creation_depth_age_ms','creation_raw_recent_excluded_age_ms','creation_tape_age_ms'):
            d.pop(key,None)
        d['decision_ms']=actual
        if sparse is not None:
            d['raw_response_sha256']=sparse.raw_sha256
            d['raw_recent_excluded_source_ts']=sparse.raw_source
        # Only commit ephemeral alternate object/tape authorities after all
        # calculations. The baseline object and captured ticker remain intact.
        old=dict(c)
        c.update(adjusted)
        if sparse is not None:cyc._sparse_issued[id(c)]=(c,sparse)
        if fresh_receipt is not None:
            import atlas_intraday as pilot
            if not cyc.register_fallback(c,fresh_receipt,pilot._SCOPE.get()):
                c.clear();c.update(old);discard(pair);return None
        return jit.Result(depth,pair.nominal,actual,vid,row,sizing,verdict,capture,fresh_receipt)
    except (AttributeError,KeyError,TypeError,ValueError,ArithmeticError):
        discard(pair)
        return None


def derive(pair,base_result,book,*,size_for_time,budget):
    # Never spend scarce final-age headroom on an optional calculation.
    # This changes only adaptation; the baseline retains all native gates.
    try:
        cyc=pair.cycle;now=cyc.clock()
        left=cyc.authorized_age_limit(pair.base,base_result,now)-(now-base_result.snapshot['depth_ts'])
        minute_left=60000-now%60000
        if min(left,minute_left)<MIN_LOCAL_HEADROOM_MS:return None
        if base_result.row.get('requote') is not None:return derive_requote(pair,base_result,book,budget)
        return derive_standard(pair,base_result,book,size_for_time=size_for_time)
    except Exception:
        discard(pair)
        return None


def discard(pair):
    """Remove uncommitted alternate-only ephemeral sparse authority."""
    pair.cycle._sparse_issued.pop(id(pair.adjusted),None)
    pair.cycle._fallback_issued.pop(id(pair.adjusted),None)


def accept(pair,base_result,chosen):
    """Publish exactly one final source row/decision after native creation proof.

    This does not write the PAPER ledger. The scanner owns the actual commit.
    """
    cyc=pair.cycle
    original=(chosen.row.get('requote') or {}).get('original_variant',chosen.variant)
    if (original!=pair.adjusted_variant or chosen.variant!=jit.ordinary.variant_id(pair.adjusted)
            or chosen.row.get('status')!='PASS'
            or pair.adjusted.get('sizing') is not chosen.sizing
            or not any(row is base_result.row for row in cyc._rows)):
        return False
    for i,row in enumerate(cyc._rows):
        if row is base_result.row:
            observations=dict(cyc._phase2_observations)
            verdicts=dict(cyc._phase2_verdicts)
            try:
                cyc.phase2_record(pair.adjusted,chosen.snapshot,chosen.verdict,chosen.decision_ms)
            except Exception:
                # phase2_record only replaces entries. Restore both real
                # native maps even if it failed after a partial write.
                cyc._phase2_observations.clear()
                cyc._phase2_observations.update(observations)
                cyc._phase2_verdicts.clear()
                cyc._phase2_verdicts.update(verdicts)
                return False
            cyc._rows[i]=chosen.row
            return True
    return False


def enabled(cycle,book,now,audit):
    # Only guarded ordinary protected native clean Phase2 and context feature
    # authorization can reach this new admission adaptation. Default OFF.
    import atlas_intraday as pilot
    import alfa_clean_profile as clean
    import alfa_rank_modifiers as rank
    import alfa_market_receipt_provenance as captures
    scope=pilot._SCOPE.get()
    return bool(os.getenv('ALFA_CONTEXT_ATR_BUFFER_ENABLED')=='true'
        and clean.enabled() and not clean.draining() and rank.flags()[2]
        and cycle is not None and cycle._two_phase and cycle._phase2_authority is pilot.phase_two_authorized
        and type(cycle.fetcher) is requote.Capture and scope is not None
        and scope.get('book') is book and scope.get('nominal_ms')==now
        and scope.get('two_phase') is True and audit.private is None and captures.current() is None)


def prepare_pair(cycle,baseline,source,book,cap,now,*,btc_macro,trend_frames,flow,history,unfilled,atr_function):
    """The exact baseline already reached the full nominal native queue.
    Rebuild the child on the same causal inputs and independently replay all
    earlier structural/economic/trend gates before it gains a preview witness.
    No alternative is appended to the main ranking or probe population.
    """
    import mexc_profit_v168 as p
    import alfa_context_adaptive as context
    import atlas_passive_gates as passive
    from alfa_h1_atr_variant import build_alternate
    try:
        frozen,entry,raw,series,zones,base,htf_ctx,local=source
        features=context.context_features(frozen,series,now)
        factor=features['atr_buffer_multiplier'];pct=features['atr_pct']
        if factor==1.:return None,'ATR_FACTOR_NEUTRAL'
        c,reason=build_alternate(frozen,series,zones,now,factor,
            original_entry_variant=entry,original_detector_candidate=raw)
        if c is None:return None,reason
        relevant=[{**h,'model_schema':c['model_schema']} for h in unfilled if h.get('v167_route')==c['v167_route']]
        if not p.prev.recover_ok(c,relevant,now,series[0],atr_function,base['ask'] if c['side']==1 else base['bid']):
            return None,'ATR_RETRY_GATE'
        ref=p._size_at_leverage(c,{'_v168_asof':now,'_v167_slots':[]},cap,research=True,clean_reference=True)
        if ref is None:return None,'ATR_REFERENCE_SIZING'
        c['v1685_features']=p.potential.features(c,series,now)
        cache=p.dna.EvidenceCache(history,now)
        def admission(**extra):
            return p.dna.admission(c,ref,history,now,htf_ctx,local,evidence_cache=cache,
                btc_pressure=(btc_macro or {}).get('pressure'),rel_alpha=base.get('relative_alpha'),btc_macro=btc_macro,**extra)
        meta=admission();c['v167_expected']=meta
        actual=p.size(c,book,cap)
        if not p._primary_funded_preview_money_ok(c,actual):return None,'ATR_FUNDED_PREVIEW'
        passive_scope=passive.scope(now,book)
        if passive_scope:
            # A trial has its own identity-bound native proof, but it is
            # the same ranked opportunity and not a new observed variant.
            passive_scope.setdefault('passive_alias_ids',set()).add(id(c))
            blocked=meta['status']==passive.PROBATION_REASON
            bypass=blocked and passive.enabled(passive.PROBATION,now,book)
            passive.observe(c,now,passive.PROBATION,passive.BLOCK if blocked else
                passive.PASS if meta['eligible'] else passive.UNKNOWN,
                meta['status'] if not meta['eligible'] else None,bypassed=bypass)
            if bypass:meta=admission(passive_probation=True);c['v167_expected']=meta
        if not meta['eligible']:return None,'ATR_DNA_GATE'
        c['sizing']=actual;meta.update(net_tp_usd=actual['v168_net_tp_usd'],
            planned_loss_usd=actual['portfolio_reserved_risk_usd'])
        c['rank_score']=meta['v171_rank']
        if p.gate.enabled():
            verdict=p.gate.check(c,flow.get(c['symbol']) or {},book,now,defer_flow=True)
            if not verdict['ok']:return None,'ATR_SIGNAL_FLOW_GATE'
            c['v176_gate']=verdict
        # The native BTC filter writes bounded hysteresis/counters. For an
        # alternative, replay those exact predicates on private tiny state;
        # never duplicate the real baseline observation/counter.
        tiny={k:deepcopy(book[k]) for k in ('v175_pressure_state','v175_pressure_stats') if k in book}
        if not p.v175.filter_pool([c],btc_macro,tiny,now)[0]:return None,'ATR_BTC_GATE'
        if not p.alt_trend_pilot.filter_pool([c],trend_frames,now,active=p.alt_trend_pilot.enabled())[0]:
            return None,'ATR_TREND_GATE'
        if p.alt_trend_pilot.enabled():p.alt_trend_pilot.annotate_pass(c,now)
        if not p.weak_route_paper_pool([c],private_policy=None)[0]:return None,'ATR_WEAK_ROUTE'
        cycle.preview_pass(c)
        candidate_pair=pair(cycle,baseline,c,factor=factor,atr_pct=pct)
        return (candidate_pair,'ATR_PAIR_READY') if candidate_pair is not None else (None,'ATR_PAIR_AUTHORITY')
    except Exception:
        return None,'ATR_PREPARATION_UNKNOWN'
