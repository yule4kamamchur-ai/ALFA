"""Compact, passive LIMIT terminal receipts from validated native PAPER generations.

Call only after alfa_runtime's validate_transition: the private staged/previous
book and publicly matched preceding placement are already verified by the
existing authoritative ledger guard. This is not a remote history reader,
an independent provenance authentication service, a trading input or a
backfill. No prior cancellation reason is inferred from disappearance or TTL.
Only seven public receipt fields leave the module.
"""
import re

PROFILE = 'V168_PROFIT_5_7'
SESSION_KEY = 'v172_financial_session'
SESSION = 'ALFA_PAPER_CLEAN_START_20261223_V2'
from mexc_paper_session_reset import RESET_ID_V3
VERSION = 'ALFA_LIMIT_TERMINAL_RECEIPTS_1'
MAX_SLOTS = 64
NORMAL = frozenset(('LIMIT_EXPIRED', 'LIMIT_MISSED_TARGET'))
ADMIN = frozenset((
    'LIMIT_QUIET_HOURS', 'LIMIT_V168_POLICY_CHANGE', 'LIMIT_INCOMPATIBLE_POLICY',
    'LIMIT_OWNER_CANCEL_NET_TP_LT_10', 'LIMIT_RISK_SLOTS_CAP', 'LIMIT_MANUAL_CANCEL',
    'LIMIT_ALLOCATION_CAP', 'LIMIT_PRICE_MOVED_AWAY', 'LIMIT_REPLACED_BY_MARKET',
))


def _stamp(n):
    return type(n) is int and 1577836800000 <= n < 4102444800000


def _symbol(s):
    return isinstance(s, str) and re.fullmatch(r'[A-Z0-9]{2,18}_USDT', s) is not None


def _key(row):
    if not isinstance(row, dict):
        return None
    key = row.get('trade_id') or row.get('signal_id') or row.get('signal_event_key')
    return key if isinstance(key, str) and 0 < len(key) <= 512 else None


def _view(row):
    # Private key is for matching only, never serialized.
    if not isinstance(row, dict) or not _symbol(row.get('symbol')) or not _key(row):
        raise ValueError('invalid native position identity')
    phase = row.get('phase')
    ts = row.get('placed_ts') if phase == 'PENDING_LIMIT' else row.get('opened_ts')
    if phase not in ('PENDING_LIMIT', 'OPEN') or not _stamp(ts):
        raise ValueError('invalid native position clock')
    return phase, row['symbol'], ts, _key(row)


def _generation(state, memory):
    now = state.get('updated_ts')
    book = memory['parallel_v164']['books'][PROFILE]
    session = book[SESSION_KEY]
    public = state['main_summary']
    if (not _stamp(now) or state.get('main_profile') != PROFILE or state.get('main_status') != 'OK'
            or public.get('asof_ts') != now or memory.get('last_run_ts') != now
            or book.get('last_run_ts') != now or session.get('id') not in (SESSION,RESET_ID_V3)
            or not _stamp(session.get('started_ts')) or session['started_ts'] > now
            or public['financial_session'].get('id') != session.get('id')
            or public['financial_session'].get('started_ts') != session['started_ts']):
        raise ValueError('invalid native generation/session')
    slots = book['_v167_slots']
    if (not isinstance(slots, list) or not 0 < len(slots) <= MAX_SLOTS
            or any(not isinstance(s, str) or not re.fullmatch(r'v168_[a-z0-9]{2,18}_usdt', s) for s in slots)
            or len(set(slots)) != len(slots)):
        raise ValueError('invalid native slots')
    prior = {}
    for slot in slots:
        row = book.get(slot+'_active')
        if row is not None:
            view = _view(row)
            if slot != 'v168_'+view[1].lower():
                raise ValueError('invalid native slot binding')
            prior[slot] = view
    visible = []
    for group in ('oil_slot', 'cm_slot', 'metal_slot'):
        positions = state[group]['active_positions']
        if not isinstance(positions, list) or len(positions)>MAX_SLOTS:
            raise ValueError('invalid public slots')
        visible.extend(_view(r) for r in positions)
    if len(visible) != len(prior) or set(visible) != set(prior.values()):
        raise ValueError('native/public position identity mismatch')
    return now, book, slots, prior


def _terminal(row, active, now):
    """Validate native clocks and terminal sequence, return no private fields."""
    symbol, placed, signal = active['symbol'], active['placed_ts'], active.get('signal_id')
    ts, reason = row.get('ts'), row.get('reason')
    if (not isinstance(signal, str) or not 0 < len(signal) <= 512
            or row.get('signal_id') != signal or row.get('symbol') != symbol
            or row.get('placed_ts') != placed or row.get('order_type') != 'LIMIT'
            or row.get('source') not in (None, 'PAPER') or row.get('opened_ts') is not None
            or not _stamp(ts) or not placed <= ts <= now or row.get('cancel_reason') != reason
            or not isinstance(reason, str)):
        return None
    # Bind the native event key as well as the private signal ID whenever a
    # key was recorded. An absent key on both old legacy records is allowed;
    # mismatched, missing or malformed explicit keys are not.
    prior_event, receipt_event = active.get('signal_event_key'), row.get('signal_event_key')
    if prior_event is not None or receipt_event is not None:
        if (not isinstance(prior_event,str) or not 0<len(prior_event)<=512
                or receipt_event!=prior_event):
            return None
    if reason in NORMAL:
        if row.get('quality') not in ('OBSERVED_M1', 'PARTIAL_ENTRY_BAR', 'DATA_GAP'):
            return None
    elif reason not in ADMIN or row.get('quality') != 'ADMIN_CANCEL':
        return None
    advance = ('ADVANCE_EXPIRED' if reason in ('LIMIT_EXPIRED','LIMIT_QUIET_HOURS')
               else 'ADVANCE_MISSED_TARGET' if reason == 'LIMIT_MISSED_TARGET' else None)
    steps = ['PLACED'] + ([advance] if advance else []) + ['CANCEL:'+reason]
    events = row.get('eval_events')
    old_events = active.get('eval_events')
    # Verify this is the exact preceding placement, not a guessed receipt or
    # a capped/corrupted evaluation prefix. Only PLACED is valid while pending.
    if (not isinstance(events,list) or len(events)!=len(steps)
            or not isinstance(old_events,list) or len(old_events)!=1
            or old_events[0]!=events[0]):
        return None
    observed = placed
    for event, step in zip(events, steps):
        if (not isinstance(event,dict) or event.get('step')!=step
                or not _stamp(event.get('ts')) or not _stamp(event.get('observed_at_ms'))
                or not placed <= event['ts'] <= event['observed_at_ms'] <= now
                or event['observed_at_ms'] < observed):
            return None
        observed = event['observed_at_ms']
    if events[0]['ts'] != placed or events[0]['observed_at_ms'] != placed:
        return None
    # Native advance and administrative cancel use the current scan's now,
    # not the snapshot's publication time. Never reconstruct from expiry.
    if events[-1]['ts']!=now or events[-1]['observed_at_ms']!=now:
        return None
    if advance:
        if events[1]['ts']!=ts or events[1]['observed_at_ms']!=now:
            return None
        # Mirror the native v176 pending-expiry policy: a retained, funded HF
        # LIMIT has a verified persisted 60-minute placement witness. Do not
        # manufacture this exemption from a profile tag, an environment flag,
        # or the receipt itself; reuse the native validator on the prior row.
        # All other placements retain the ordinary 15-minute cap. Quiet cutoff
        # and terminal chronology still require the exact preceding record.
        expiry=active.get('expires_ts')
        if not _stamp(expiry) or expiry<placed:
            return None
        import alfa_high_freq_paper as hf
        effective=expiry if hf.retained_limit(active) else min(expiry,placed+900000)
        quiet=active.get('alfa_night_expiry_ts')
        if reason=='LIMIT_QUIET_HOURS':
            if quiet!=expiry or ts!=expiry or expiry>effective:
                return None
        elif reason=='LIMIT_EXPIRED':
            if ts!=effective or quiet==effective:
                return None
        else:
            # Native ADVANCE_MISSED_TARGET comes only from a completed M1
            # before or at the frozen effective expiry, never a later quote.
            if not placed<ts<=effective or ts%60000!=0:
                return None
        if type(row.get('ttl_seconds')) is not int or row['ttl_seconds']!=int(round((effective-placed)/1000.0)):
            return None
    elif ts!=now:
        return None
    return dict(status='OBSERVED', symbol=symbol, placed_ts=placed,
                terminal_effective_ts=ts, cancel_processed_ts=now,
                reason=reason, processing_delay_ms=now-ts)


def _matching(rows, active, cap):
    if not isinstance(rows, list) or len(rows)>cap or any(not isinstance(r,dict) for r in rows):
        raise ValueError('invalid bounded native rows')
    # Include conflicting same-public-key rows and same-private-signal
    # mismatches. Do not silently filter a contradictory duplicate.
    return [r for r in rows if r.get('placed_ts')==active['placed_ts']
            or (isinstance(active.get('signal_id'),str) and r.get('signal_id')==active['signal_id'])
            or (isinstance(active.get('signal_event_key'),str)
                and r.get('signal_event_key')==active['signal_event_key'])]


def _filled(book, slot, active, now):
    # A filled pending order is not a cancellation. If it closes in the same
    # cycle, native closure identity/placement is the independent witness.
    live = book.get(slot+'_active')
    if (isinstance(live, dict) and live.get('phase')=='OPEN'
            and live.get('symbol')==active['symbol'] and _key(live)==_key(active)
            and live.get('placed_ts')==active['placed_ts']
            and _stamp(live.get('opened_ts')) and active['placed_ts']<=live['opened_ts']<=now):
        return True
    history = book.get(slot+'_history', [])
    if not isinstance(history,list) or len(history)>180:
        raise ValueError('invalid native history bound')
    return any(isinstance(h,dict) and h.get('symbol')==active['symbol']
               and _key(h)==_key(active) and h.get('placed_ts')==active['placed_ts']
               and h.get('route')=='LIMIT' and _stamp(h.get('opened_ts'))
               and _stamp(h.get('closed_ts')) and active['placed_ts']<=h['opened_ts']<=h['closed_ts']<=now
               for h in history)


def build(previous_state, previous_memory, state, memory, *, enabled=False):
    """Read-only, bounded display projection. Requires validated native caller."""
    if enabled is not True:
        return {'version':VERSION,'status':'OFF','rows':[]}
    unknown_payload = {'version':VERSION,'status':'UNKNOWN','rows':[]}
    try:
        before, old, old_slots, old_active = _generation(previous_state, previous_memory)
        now, book, slots, active = _generation(state, memory)
        identity = previous_state.get('alfa_runtime')
        if (not before < now or not isinstance(identity,dict) or not identity
                or state.get('alfa_runtime')!=identity or old[SESSION_KEY]!=book[SESSION_KEY]
                or not set(old_slots)<=set(slots)):
            return unknown_payload
        rows=[]; unknown=0; duplicates=0; pending=0
        for slot, old_view in old_active.items():
            if old_view[0]!='PENDING_LIMIT':
                continue
            pending += 1
            order=old[slot+'_active']
            # Previous state may have been published after its nominal t0
            # decision; JIT placement t1 can be later than before.
            if (order.get('order_type')!='LIMIT' or order.get('opened_ts') is not None
                    or order.get('alpha_profile')!=PROFILE
                    or not old[SESSION_KEY]['started_ts']<=order['placed_ts']<=now):
                unknown += 1
                continue
            previous_receipts=_matching(old.get(slot+'_unfilled',[]),order,240)
            receipts=_matching(book.get(slot+'_unfilled',[]),order,240)
            still_pending=active.get(slot)==old_view
            filled=_filled(book,slot,order,now)
            if previous_receipts:
                unknown += 1
                continue
            if not receipts:
                if not (still_pending or filled):
                    unknown += 1
                continue
            if still_pending or filled:
                unknown += 1
                continue
            results=[_terminal(r,order,now) for r in receipts]
            if results[0] is None or any(r!=results[0] for r in results):
                unknown += 1
                continue
            duplicates += len(results)-1
            rows.append(results[0])
        rows.sort(key=lambda r:(r['placed_ts'],r['symbol']))
        return dict(version=VERSION,status='INCOMPLETE' if unknown else 'OBSERVED' if rows else 'EMPTY',
                    asof_ms=now,previous_pending_n=pending,observed_n=len(rows),
                    unknown_n=unknown,duplicate_n=duplicates,rows=rows)
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError):
        return unknown_payload
