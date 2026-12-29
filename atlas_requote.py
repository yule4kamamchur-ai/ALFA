"""One bounded quote recheck for protected PAPER finalists with moved JIT BBO."""
from copy import deepcopy
from decimal import Decimal
import math
import time

import alfa_jit_depth_refresh as jit
import alfa_depth_fallback as fallback
import alfa_limit_tape_absence as absence
import alfa_primary_liquidation as liquidation
from mexc_geometry import directional_round
from mexc_opportunity import cost_r

TICKERS = 'https://api.mexc.com/api/v1/contract/ticker'


class Capture:
    """Keep exact responses of this cycle's existing JIT calls. Never persist raw data."""
    def __init__(self, session):
        self.session = session
        self.raw = {}

    def can_request(self):
        return self.session.can_request()

    def _record(self, method, url, **options):
        start = time.monotonic()
        data = method(url, **options)
        self.raw[url] = start, data
        return data

    def fetch_jit(self, url, **options):
        return self._record(self.session.fetch_jit, url, **options)

    def fetch_jit_scoped(self, url, **options):
        return self._record(self.session.fetch_jit_scoped, url, **options)


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _geometry(c, snap, ticker, decision):
    import mexc_profit_v168 as engine
    from mexc_multi_scanner import _validate_live_ticker
    _require(not engine._primary_target_origin_reason(c,required=True),'ORIGIN')
    q = _validate_live_ticker(ticker,decision)
    mark = liquidation.capture_mark(ticker,decision)
    _require(mark and mark['symbol']==c['symbol'] and q==mark['exchange_ts']
             and 0<=decision-q<=2000 and q>=c['quote_ts'],'MARK')
    bid,ask,tick,side = mark['bid'],mark['ask'],c['tick'],c['side']
    _require((bid,ask)==(snap['best_bid'],snap['best_ask']) and 0<bid<ask
             and all(Decimal(str(x))%Decimal(str(tick))==0 for x in (bid,ask)),'BBO')
    import alfa_high_freq_paper as hf
    high_freq=hf.registered(c)
    market = c['order_type']=='MARKET'
    price = ask if side==1 else bid
    entry = directional_round(price,tick,side) if market else c['entry']
    if not market:
        _require(c['order_type']=='LIMIT' and c.get('alpha_limit_strict') is True
                 and (c.get('limit_ttl_min')==15 or (high_freq and c.get('limit_ttl_min')==hf.TTL_MIN)) and not c.get('v177_two_step_limit')
                 and Decimal(str(entry))%Decimal(str(tick))==0
                 and side*(Decimal(str(price))-Decimal(str(entry)))>=Decimal(str(tick)),'PASSIVE_TICK')
    from alfa_clean_profile import structural_scope
    clean_v2=engine._primary_budget_enabled() and structural_scope(c)
    risk = side*(entry-c['stop'])
    _require(risk>0 and side*(c['tp']-price)>0 and side*(price-c['stop'])>0
             and (clean_v2 or not engine._primary_final_gross_reason(entry,c['stop'],c['tp'],side)),'GROSS_RR')
    rr = side*(c['tp']-entry)/risk
    _require(not c.get('v168_tp_band') or (engine.tp_band(rr) or ('BASE' if clean_v2 and rr>=1.70-1e-10 else None))==c['v168_tp_band'],'TARGET_BAND')
    # Never improve costs using a narrower new quote. Charge any spread increase.
    spread = float(c['spread_cost_rate'])+max(0.,(ask-bid)/(2*entry)-(c['ask']-c['bid'])/(2*c['entry']))
    _require(math.isfinite(spread) and spread>=0,'COST')
    fresh = deepcopy(c)
    # A new funding observation may increase the cost stress, never reduce it.
    if 'fundingRate' in ticker:
        funding=float(ticker['fundingRate'])
        if side*funding>side*float(c.get('funding_rate') or 0):
            fresh.update(funding_rate=funding,funding_pct=100*funding)
    fresh.update(bid=bid,ask=ask,entry=entry,price=float(ticker['lastPrice']),reference=price,
                 quote_ts=q,liquidation_mark=mark,risk=risk,rr=rr,spread_cost_rate=spread)
    fresh['net_rr']=fresh['net_rr_estimate']=rr-cost_r(fresh,c['tp'],partial=False)
    if clean_v2:_require(not engine._active_gross_reason(fresh),'GROSS_RR_COST')
    if high_freq:_require(not hf.reason(fresh),'HIGH_FREQ_FRESH_GEOMETRY')
    _require(jit._fresh_quote(fresh,snap,decision),'QUOTE')
    # Only native SL and TP may be carried to a new entry. ALT proofs bind
    # their original quote and cannot be transferred to another price.
    _require(c['primary_target_origin'] in ('NATIVE_BASE','NATIVE_DETECTOR'),'BOUND_ALT')
    fresh[engine.PRIMARY_TARGET_FROZEN]=[fresh[k] for k in engine.PRIMARY_TARGET_ID_FIELDS]
    return fresh


def _fund(fresh,book,budget,now):
    import mexc_profit_v168 as p
    trial = dict(book,_v168_asof=now)
    for key in ('cat_a_counts','cat_a_cycle','cat_a_rejections'):
        if key in trial:
            trial[key]=deepcopy(trial[key])
    fresh.pop('sizing',None)
    z=p.size(fresh,trial,budget,primary_final=True)
    _require(p._primary_funded_preview_money_ok(fresh,z),'SIZING')
    reserve=z['portfolio_reserved_risk_usd']
    from alfa_clean_profile import structural_scope,EXCEPTION_CAP_USD
    w=z.get('primary_leverage_witness') or {}
    exception=(structural_scope(fresh) and w.get('funded_economics_policy')==p.CLEAN_ECONOMICS_V2_POLICY
               and type(w.get('risk_exception')) is dict and 0<z['risk_usd']<=7.5)
    _require(p.reservations(trial,now)[0]+reserve<=15 and 0<reserve<=(EXCEPTION_CAP_USD if exception else 7.5) and z['v168_net_tp_usd']>=10 and z['v168_net_rr_usd']<=5
             and 1<=z['v168_leverage']<=10 and not p.is_quiet_hours(now),'MONEY')
    fresh['sizing']=z
    _require(p._cat_a_admit_check(trial,fresh,now)[0],'CATEGORY_A')
    meta=fresh.setdefault('v167_expected',{})
    meta.update(net_tp_usd=z['v168_net_tp_usd'],planned_loss_usd=reserve)
    if not fresh.get('v171_runner') and all(type(meta.get(k)) in (float,int) for k in ('p_fill','expected_r')):
        meta['expected_usd']=meta['p_fill']*z['risk_usd']*meta['expected_r']
    return z


def recover(cycle, result, pick, book, old, budget):
    """Only an original native JIT refusal on changed BBO can enter."""
    import atlas_intraday as pilot
    scope=pilot._SCOPE.get()
    wire=cycle.fetcher
    if (not isinstance(wire,Capture) or not scope or scope.get('book') is not book
            or result is None or result.ready or result.row.get('reason') not in ('JIT_BBO_OR_MARK_CHANGED',fallback.RECHECK_REQUIRED)
            or not cycle.confirmed(pick) or pick.get('primary_target_origin') not in ('NATIVE_DETECTOR','NATIVE_BASE')):
        return result
    nominal=result.nominal_ms
    symbol=pick['symbol']
    row=result.row
    fallback_requested=row.get('reason')==fallback.RECHECK_REQUIRED
    if fallback_requested and not cycle.needs_fallback(pick,(row.get('after') or {}).get('total_age_ms')):
        return result
    def allowed():
        now=cycle.clock()
        if not (nominal<=result.decision_ms<=now and nominal//60000==now//60000
                and 0<=now-pick['signal_known_ts']<jit.trigger_age_limit(pick.get('trigger_tf'))
                and scope.get('nominal_ms')==nominal and wire.can_request()):
            return False
        if sparse is not None and cycle.sparse_raw(pick,now,snap) is not sparse:return False
        if getattr(cycle,'_two_phase',False) and not cycle._deals_allowed(pick,nominal,now):
            return False
        if pilot.coexistence_active():
            return pilot.final_coexistence_model(pick,nominal,now,now) is not None
        return pilot.verified(pick,nominal) and pilot.session_end(now)-now>30*pilot.MINUTE
    try:
        start,depth=wire.raw[jit.URL+symbol+'?limit=10']
        _require(jit._successful_response(depth),'DEPTH')
        received=result.decision_ms-row['after']['receive_to_target_ms']
        snap=jit.micro.parse_depth(depth,received)
        snap['symbol']=symbol
        _require(fallback_requested or (snap['best_bid'],snap['best_ask'])!=(pick['bid'],pick['ask']),'UNCHANGED')
        note=row.get('trade_refresh')
        capture=None
        sparse=None
        if note:
            start,deals=wire.raw[jit.DEALS_URL+symbol+'?limit=100']
            parser={}
            tape=jit._parse_jit_tape(deals,note['receive_ts'],parser)
            if note.get('sparse_reason')==absence.REASON:
                sparse=cycle.replay_sparse(pick,deals,tape,parser,cycle.clock())
                _require(sparse is not None and note.get('raw_response_sha256')==sparse.raw_sha256,'TAPE')
                capture=absence.Bound(sparse,jit._depth_snapshot_hash(symbol,snap))
            else:
                capture=jit._trade_capture(symbol,tape,note['request_ms'])
                _require(capture[-1]==note['snapshot_sha256'],'TAPE')
                capture=(*capture,jit._depth_snapshot_hash(symbol,snap))
        else:
            tape=old
        snap.update({k:tape.get(k) for k in jit.TRADE_FIELDS})
        deadline=start+jit.TIMEOUT_SECONDS
        remaining=deadline-time.monotonic()
        def tape_valid(c,actual):
            if sparse is None:return cycle._valid_trade(snap,actual)
            return cycle.sparse_raw(pick,actual,snap) is sparse and absence.resting(c,snap)
        _require(remaining>0 and allowed() and tape_valid(pick,cycle.clock()),'EXPIRED')
        if fallback_requested:row["fallback_recheck_attempted"]=True
        row["pr150_ticker_fetch_attempted"]=True
        payload=wire.session.fetch_jit_scoped(TICKERS,timeout=remaining,deadline=deadline,authorize=allowed)
        if cycle._depth_fallback and type(payload) is dict and payload.get("code") in (429,"429"):
            cycle._rate_limited=True
            return result
        decision=cycle.clock()
        _require(jit._successful_response(payload) and type(payload.get('data')) is list,'TICKER')
        rows=[x for x in payload['data'] if type(x) is dict and x.get('symbol')==symbol]
        _require(len(rows)==1 and result.decision_ms<=decision and allowed()
                 and 0<=decision-snap['depth_ts']<= (fallback.candidate_cap(pick) if cycle._depth_fallback and (fallback_requested or cycle.needs_fallback(pick,decision-snap['depth_ts'])) else 2000) and tape_valid(pick,decision),'CLOCK')
        candidate=_geometry(pick,snap,rows[0],decision)
        if sparse is not None:_require(tape_valid(candidate,decision) and sparse.valid_at(candidate,decision),'TAPE')
        adaptive=pilot.marked(pick)
        if adaptive:
            # Require the same completed-bar signal to regenerate on the new spread.
            base,series,consumed,spec=scope['sources'][pick['signal_id']]
            updated={**base,**{k:candidate[k] for k in ('bid','ask','quote_ts','price','liquidation_mark')}}
            generated=pilot.detect(updated,series,decision,consumed,spec)
            # Keep the original stop beyond the invalidation level. A changed
            # floor may not silently tighten it or move the target.
            _require(candidate['risk']<=candidate['entry']*min(.016,spec['max_stop_pct'])
                     and any(candidate['risk']>=x['risk'] and
                             pilot.identity(x)==pilot.identity(dict(candidate,stop=x['stop'],risk=x['risk']))
                             for x in generated),'SIGNAL_CHANGED')
        verdict=jit.gate.check(candidate,snap,book,decision)
        _require(verdict['ok'],'FLOW')
        import alfa_high_freq_paper as hf
        with hf.adaptive_requote(pick,candidate,nominal,generated if adaptive else ()):
            z=_fund(candidate,book,budget,decision)
        vid=jit.ordinary.variant_id(candidate)
        _require(vid and allowed() and time.monotonic()<=deadline,'DEADLINE')
        fallback_receipt=None
        if decision-snap['depth_ts']>jit.ordinary.MAX_AGE_MS:
            _require(cycle.needs_fallback(candidate,decision-snap['depth_ts']),'CLOCK')
            fallback_receipt=fallback.Receipt(vid,result.variant,snap['depth_ts'],snap['depth_received_ts'],
                            decision,candidate['quote_ts'],jit._depth_snapshot_hash(symbol,snap),
                            jit.ordinary._hash(candidate['liquidation_mark']))
            _require(fallback.receipt_valid(candidate,fallback_receipt.as_dict(),decision,
                       source=snap['depth_ts'],receive=snap['depth_received_ts'],decision=decision,
                       digest=jit._depth_snapshot_hash(symbol,snap)),'FALLBACK_RECEIPT')
        receipt=dict(original_variant=result.variant,original_entry=pick['entry'],
                     original_quote_ms=pick['quote_ts'],decision_ms=decision,entry=candidate['entry'])
        if adaptive:
            scope['issued'][pick['signal_id']]=(nominal,pilot.identity(candidate))
        if fallback_receipt is not None:
            # Register only the exact in-memory candidate identity carried to
            # native creation, never a candidate-supplied fallback assertion.
            old_candidate=deepcopy(pick)
            pick.update(candidate)
            if not cycle.register_fallback(pick,fallback_receipt,scope):
                pick.clear();pick.update(old_candidate)
                raise ValueError('FALLBACK_SCOPE')
        else:
            pick.update(candidate)
        row.update(requote=receipt,variant_sha256=vid,status='READY',reason=None)
        phase2_record=getattr(cycle,'phase2_record',None)
        if callable(phase2_record):phase2_record(pick,snap,verdict,decision)
        if note:
            note.pop('outcome',None)
            note.update(status='NO_QUALIFYING_RECENT_DEALS_AT_T1' if sparse is not None else 'VALID_AT_T1',decision_ms=decision)
        ready=jit.Result(snap,nominal,decision,vid,row,z,verdict,capture,fallback_receipt)
        # OFF isolated ATR pair capability: capture the actual validated
        # ticker received by this already-authorized PR150 call. Never issue
        # another ticker request or persist the payload.
        pair=(getattr(cycle,'_atr_pairs',{}) or {}).get(id(pick))
        if pair is not None and pair.base is pick and pair.base_variant==result.variant:
            retained=getattr(cycle,'_atr_requotes',None)
            if retained is None:
                retained={};cycle._atr_requotes=retained
            retained[id(pick)]=(pair,ready,rows[0],deadline)
        return ready
    except Exception as exc:
        if cycle._depth_fallback and (getattr(exc,"code",None) in (429,"429")
                or getattr(exc,"status",None) in (429,"429") or type(exc).__name__=="RateLimited"):
            cycle._rate_limited=True
        row['requote_reject']=str(exc) if type(exc) is ValueError and str(exc).isidentifier() and str(exc).isupper() else type(exc).__name__
        return result
