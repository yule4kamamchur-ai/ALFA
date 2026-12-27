"""Isolated native Shadow A comparison, same frozen market cycle, no network."""
from copy import deepcopy
import json
import logging
from math import isfinite

MODEL = 'ATLAS_INTRADAY_RECLAIM_1'
KINDS = ('MARKET', 'LIMIT')
METRICS = ('orders', 'filled', 'unfilled', 'closed', 'wins', 'fill_pct',
           'win_pct', 'net_usdt', 'net_r', 'profit_factor',
           'avg_win_usdt', 'avg_loss_usdt', 'realized_mdd_usdt')
from atlas_roster import NAMES as RADAR_NAMES
SYMBOLS = frozenset((*RADAR_NAMES,'SOL_USDT','LINK_USDT','LTC_USDT','APT_USDT',
                     'ORDI_USDT','SUI_USDT','NEAR_USDT'))


def _number(value):
    return type(value) in (int,float) and isfinite(value)


def _clock(value):
    return type(value) is int and value > 0


def _unknown():
    return dict(status='UNKNOWN', **dict.fromkeys(METRICS))


def _metrics(records):
    vals = [x for x in records if x[0] == 'CLOSED']
    wins = [x[2] for x in vals if x[2] > 0]
    losses = [x[2] for x in vals if x[2] < 0]
    closed = len(vals)
    orders = len(records)
    filled = sum(x[0] in ('OPEN','CLOSED') for x in records)
    unfilled = sum(x[0] == 'UNFILLED' for x in records)
    # Bundle simultaneous closes. A fabricated order between equal clocks
    # must not produce a false equity excursion. This is realized, not MTM.
    batches = {}
    for _, ts, net, _ in vals:
        batches[ts] = batches.get(ts, 0.) + net
    cumulative = peak = drawdown = 0.
    for ts in sorted(batches):
        cumulative += batches[ts]
        peak = max(peak, cumulative)
        drawdown = max(drawdown, peak - cumulative)
    return dict(status='OBSERVED_RETAINED',orders=orders,filled=filled,
                unfilled=unfilled,closed=closed,wins=len(wins),
                fill_pct=round(100*filled/orders,2) if orders else None,
                win_pct=round(100*len(wins)/closed,2) if closed else None,
                net_usdt=round(sum(x[2] for x in vals),4),
                net_r=round(sum(x[3] for x in vals),4) if all(_number(x[3]) for x in vals) else None,
                profit_factor=round(sum(wins)/-sum(losses),3) if losses else None,
                avg_win_usdt=round(sum(wins)/len(wins),4) if wins else None,
                avg_loss_usdt=round(sum(losses)/len(losses),4) if losses else None,
                realized_mdd_usdt=round(drawdown,4) if closed else None)



def _active_clock(row, placed, asof):
    if placed <= asof:
        return asof
    # The published scanner generation is nominal t0; an accepted JIT order
    # can be created at t1 in that same native transaction. Do not rewrite t1
    # to t0 or accept an arbitrary future timestamp without its exact receipt.
    proof = row.get('primary_depth_admission') or {}
    if not isinstance(proof,dict):
        return asof
    source,receive,checked = (proof.get(k) for k in ('source_ts','receive_ts','checked_ms'))
    # A validated Plan B witness can also explain a t1 placement, but not
    # a fabricated active clock. Reconstruct original candidate from the
    # retained leverage witness, never from the current trailed stop.
    from alfa_depth_fallback import persisted_limit
    retained=(row.get('sizing') or {}).get('primary_leverage_witness',{}).get('candidate') or {}
    mark=retained.get('liquidation_mark') or {}
    candidate={**row,**retained,'quote_ts':mark.get('exchange_ts')}
    limit=persisted_limit(candidate,proof)
    if (proof.get('status') == 'PASS' and proof.get('source_kind') == 'REST_SYSTEM_JIT'
            and proof.get('nominal_ms') == asof and proof.get('jit_decision_ms') == placed
            and all(_clock(v) for v in (source,receive,checked))
            and 0 < source <= receive <= placed <= checked
            and asof <= receive and asof//60000 == checked//60000
            and checked-source == proof.get('age_ms') <= limit):
        return checked
    return asof


def report(book, start, asof, *, adaptive, routes=False):
    """Retained placements from one book; no account or trade state writes.

    The native active/terminal trade id is the original signal id. A placement
    timestamp scopes it to a distinct admission. Missing identity, inconsistent
    type/clock/model or conflicting records fail closed instead of double-count.
    A pre-switch placement is excluded even when it closes after the switch.
    """
    groups = {kind: {} for kind in KINDS}
    invalid = set()
    owners = {}
    route_owners = {}
    def reject(kind):
        invalid.update((kind,) if kind in KINDS else KINDS)
    if not (_clock(start) and _clock(asof) and start <= asof
            and isinstance(book.get('_v167_slots'), (list,tuple))):
        return {k:_unknown() for k in KINDS}
    for slot in sorted(set(book['_v167_slots'])):
        for suffix in ('_history','_active','_unfilled'):
            source = book.get(slot+suffix)
            if suffix == '_active':
                source = [source] if source else []
            elif source is None:
                source = []
            if not isinstance(source, (list,tuple)):
                reject(None)
                continue
            for row in source:
                if not isinstance(row,dict):
                    reject(None)
                    continue
                kind = row.get('route' if suffix == '_history' else 'order_type')
                placed = row.get('placed_ts')
                if not _clock(placed) and kind == 'MARKET':
                    placed = row.get('opened_ts')
                if _clock(placed) and placed < start:
                    continue
                # A definitely pre-window terminal/open clock also proves
                # exclusion, even when an older retained row lacks placed_ts.
                if not _clock(placed) and any(_clock(row.get(k)) and row[k] < start
                                              for k in ('opened_ts','closed_ts','ts')):
                    continue
                row_asof = (_active_clock(row,placed,asof) if suffix == '_active' and _clock(placed) else asof)
                if kind not in KINDS or not _clock(placed) or placed > row_asof:
                    reject(kind)
                    continue
                symbol, side = row.get('symbol'), row.get('side')
                signal, trade = row.get('signal_id'), row.get('trade_id')
                ident = trade or signal
                if (symbol not in SYMBOLS or type(side) is not int or side not in (-1,1)
                        or not isinstance(ident,str) or not ident
                        or signal and trade and signal != trade):
                    reject(kind)
                    continue
                entry = row.get('v171_entry') or {}
                marked = isinstance(entry,dict) and entry.get('kind') == MODEL
                encoded = ident.startswith(f'{symbol}:{side}:{MODEL}:')
                if adaptive != (marked or encoded):
                    reject(kind)
                    continue
                key = (symbol,side,ident,placed)
                if suffix == '_history':
                    close = row.get('closed_ts')
                    opened = row.get('opened_ts')
                    net, net_r = row.get('net_usd'),row.get('net_r')
                    if (not _clock(close) or not _clock(opened) or
                            not placed <= opened <= close <= asof or not _number(net)):
                        reject(kind)
                        continue
                    record = ('CLOSED',close,net,net_r if _number(net_r) else None)
                elif suffix == '_unfilled':
                    stamp = row.get('ts')
                    if kind != 'LIMIT' or not _clock(stamp) or not placed <= stamp <= asof:
                        reject(kind)
                        continue
                    record = ('UNFILLED',stamp,None,None)
                else:
                    phase = row.get('phase')
                    opened = row.get('opened_ts')
                    if (phase == 'OPEN' and _clock(opened) and placed <= opened <= row_asof):
                        record = ('OPEN',opened,None,None)
                    elif phase == 'PENDING_LIMIT' and kind == 'LIMIT' and opened is None:
                        record = ('PENDING_LIMIT',placed,None,None)
                    else:
                        reject(kind)
                        continue
                if key in owners and owners[key] != kind:
                    reject(owners[key]); reject(kind)
                    continue
                owners[key] = kind
                if routes:
                    from mexc_profit_v168 import ALL_ROUTES
                    route=row.get('v167_route')
                    route=route if isinstance(route,str) and route in ALL_ROUTES else 'UNKNOWN'
                    if key in route_owners and route_owners[key] != route:
                        reject(kind)
                        continue
                    route_owners[key]=route
                if key in groups[kind] and groups[kind][key] != record:
                    reject(kind)
                    continue
                groups[kind][key] = record
    output={kind:_unknown() if kind in invalid else _metrics(list(groups[kind].values()))
            for kind in KINDS}
    if routes:
        for kind in KINDS:
            if kind not in invalid:
                by={}
                for key,record in groups[kind].items():
                    by.setdefault(route_owners[key],[]).append(record)
                output[kind]['by_route']={route:_metrics(by[route]) for route in sorted(by)}
    return output


def primary_reports(book,start,asof):
    """Partition one actual primary book, never conflate it with Shadow A.

    Only native authenticated coexistence provenance is Legacy PAPER. An old
    adaptive placement retains canonical model identity (unfilled receipts
    historically lack v171_entry). A row with an ambiguous or contradictory
    identity cannot silently disappear into the other cohort.
    """
    from atlas_intraday import ADMISSION_MODEL, LEGACY_PAPER, MODEL, historical_legacy_window
    names=('adaptive_paper','legacy_paper')
    invalid={name:set() for name in names}
    def reject(kind):
        for name in names:invalid[name].update((kind,) if kind in KINDS else KINDS)
    slots=book.get('_v167_slots')
    if not (_clock(start) and _clock(asof) and start<=asof and isinstance(slots,(list,tuple))
            and all(isinstance(slot,str) for slot in slots)):
        return {name:{k:_unknown() for k in KINDS} for name in names}
    cohort={name:{'_v167_slots':slots} for name in names}
    owners={}
    for slot in sorted(set(slots)):
        for suffix in ('_history','_active','_unfilled'):
            source=book.get(slot+suffix)
            if suffix=='_active':source=[source] if source else []
            elif source is None:source=[]
            if not isinstance(source,(list,tuple)):
                reject(None);continue
            for row in source:
                if not isinstance(row,dict):
                    reject(None);continue
                kind=row.get('route' if suffix=='_history' else 'order_type')
                placed=row.get('placed_ts')
                if not _clock(placed) and kind=='MARKET':placed=row.get('opened_ts')
                if _clock(placed) and placed<start:continue
                if not _clock(placed) and any(_clock(row.get(k)) and row[k]<start
                    for k in ('opened_ts','closed_ts','ts')):continue
                symbol,side=row.get('symbol'),row.get('side')
                ident=row.get('trade_id') or row.get('signal_id')
                if (kind not in KINDS or not _clock(placed) or symbol not in SYMBOLS
                        or type(side) is not int or side not in (-1,1)
                        or not isinstance(ident,str) or not ident):
                    reject(kind);continue
                entry=row.get('v171_entry')
                ctx=row.get('v178_context')
                marked=isinstance(entry,dict) and entry.get('kind')==MODEL
                encoded=ident.startswith(f'{symbol}:{side}:{MODEL}:')
                imarked=isinstance(ctx,dict) and ctx.get('intraday_filter')==MODEL
                model=row.get(ADMISSION_MODEL)
                legacy_ctx=ctx.get('alt_trend_paper_pilot') if isinstance(ctx,dict) else None
                if ((marked and not encoded) or (encoded and isinstance(entry,dict) and not marked)
                        or (encoded and isinstance(legacy_ctx,dict) and legacy_ctx.get('status')=='PASSED_ADMISSION_FILTER')):
                    reject(kind);continue
                if encoded and model in (None,MODEL):
                    name='adaptive_paper'
                elif (not encoded and not marked and not imarked and model==LEGACY_PAPER
                        and historical_legacy_window(placed,row)):
                    # The native final creation marker survives both expiry
                    # and cancellation. Historical legacy rows without it
                    # never prove membership in this actual PAPER cohort.
                    name='legacy_paper'
                else:
                    reject(kind);continue
                key=(symbol,side,ident,placed)
                owner=(name,kind,row.get('v167_route'))
                if key in owners and owners[key]!=owner:
                    old_name,old_kind,_=owners[key]
                    invalid[old_name].add(old_kind)
                    invalid[name].add(kind)
                    continue
                owners[key]=owner
                if suffix=='_active':cohort[name][slot+suffix]=row
                else:cohort[name].setdefault(slot+suffix,[]).append(row)
    out={}
    for name in names:
        out[name]=report(cohort[name],start,asof,adaptive=name=='adaptive_paper',routes=True)
        for kind in invalid[name]:out[name][kind]=_unknown()
    return out


def _retention_limited(book,start):
    return (book.get('archived_last_closed_ts',0) >= start
            or any(len(book.get(slot+s) or []) >= cap
                   for slot in book.get('_v167_slots',())
                   for s,cap in (('_history',180),('_unfilled',240))))

def compare(root,sc,state,inputs,flow,book,summary):
    import mexc_profit_v168 as engine
    from alfa_target10_shadow import policy
    from alfa_decision_audit import capture_private
    from mexc_storage_v1716 import STAGE
    now=state['updated_ts']
    key='atlas_legacy_comparison_v1'
    try:
        old=root.get(key,{})
        start=old.get('start',now)
        b=deepcopy(old.get('shadow',{}))
        if now<=old.get('last',0):
            raise ValueError('duplicate comparison')
        deferred=(state.get('health') or {}).get('microstructure_schedule')=='TWO_PHASE'
        with policy('A'),capture_private():
            other=engine.update(sc,b,deepcopy(state),deepcopy(inputs),allow_new=not deferred,flow=deepcopy(flow))
        if other['asof_ts']!=now or summary['asof_ts']!=now:
            raise ValueError('cycle skew')
        # Keep independent simulation state only. Never publish raw feed or trace.
        b.pop('last_summary',None)
        b.pop(STAGE,None)
        for k in ('v168_probe_history','v168_probe_unfilled'):
            if k in b:b[k]=b[k][-60:]
        snapshot=dict(start=start,last=now,shadow=b,cycles=old.get('cycles',0)+1)
        if deferred:snapshot['cycles']=old.get('cycles',0)
        output=dict(status='UNPAIRED_PHASE2_FLOW_UNAVAILABLE' if deferred else 'PAIRED',since_ms=start,asof_ms=now,paired_cycles=snapshot['cycles'],
                    window='RETAINED_SINCE_SWITCH',shadow_policy='A',same_feed=not deferred,
                    stats_version=2,drawdown_basis='REALIZED_CLOSED_TIMESTAMP_BATCH',
                    adaptive_paper_retention_limited=_retention_limited(book,start),
                    legacy_shadow_retention_limited=_retention_limited(b,start),
                    legacy_paper_retention_limited=_retention_limited(book,start),
                    **primary_reports(book,start,now),
                    legacy_shadow=report(b,start,now,adaptive=False,routes=True))
        json.dumps((snapshot,output),allow_nan=False)
        root[key]=snapshot
        summary['strategy_comparison']=output
    except Exception as exc:
        logging.exception('Isolated legacy comparison failed')
        summary['strategy_comparison']=dict(status='UNPAIRED',asof_ms=now,error=type(exc).__name__)
