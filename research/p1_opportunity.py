"""Paired Shadow attribution from reviewed native executions, never an order API.

One original plus at most one replacement. Cash stays idle after each branch
finishes, through the common horizon. No automatic winner selection.
"""
from math import isfinite, isclose

HOUR = 3600000
TTL = 900000


class Pending(Exception):
    pass


def check(test, why):
    if not test:
        raise ValueError(why)


def amount(x, positive=True):
    check(type(x) in (int, float) and isfinite(x) and (not positive or x > 0), 'BAD_AMOUNT')
    return x


def at(t, end):
    check(type(t) is int and t > 0, 'CLOCK')
    if t > end:
        raise Pending
    return t


def review(obs):
    if obs.get('blocked_reason') or (obs.get('clock') or {}).get('status') != 'OBSERVED':
        return 'UNKNOWN'
    state = obs['thesis']['state']
    if state == 'INVALIDATED':
        return 'STRUCTURAL_REVIEW'
    if (state in ('AT_RISK', 'WEAKENING') and obs['clock']['status'] == 'OBSERVED'
            and obs['clock']['review'] is True):
        return 'STALLED_REVIEW'
    return 'UNKNOWN' if state == 'DATA_UNKNOWN' else 'HOLD'


def _net(p, qty, close, start, end):
    if close is None:
        raise Pending
    ts = at(close['ts'], end)
    check(ts > start and close['source'] in ('SHADOW', 'PAPER_BOT')
          and close.get('close_origin', 'BOT') == 'BOT' and not close.get('manual_request_id')
          and close['funding_complete'] is True, 'UNSETTLED_OR_MANUAL')
    check(all(close[k] == p[k] for k in ('symbol', 'signal_id'))
          and isclose(amount(close['qty']), qty, rel_tol=1e-10), 'TRADE_OR_QUANTITY')
    check(type(p['side']) is int and p['side'] in (-1, 1), 'SIDE')
    gross = p['side'] * (amount(close['price']) - amount(p['entry'])) * qty
    fees = [amount(close[k], False) for k in ('entry_fee', 'exit_fee')]
    check(min(fees) >= 0, 'BAD_FEES')
    # Fill VWAP embeds spread/slippage. A funding debit is positive.
    return ts, gross - sum(fees) - amount(close['funding'], False)


def _sizing(a):
    # Cross-check an independently reviewed native receipt, including unfilled LIMITs.
    z = a['sizing']
    entry, qty, lev = amount(a['entry']), amount(a['qty']), a['leverage']
    check(type(lev) is int and 1 <= lev <= 10 and type(a['side']) is int
          and a['side'] in (-1,1), 'LEVERAGE_OR_SIDE')
    margin = amount(a['margin_usdt'])
    check(entry*qty/lev <= margin+1e-8, 'INSUFFICIENT_COLLATERAL')
    loss = a['side']*(entry - amount(a['initial_stop']))
    gain = a['side']*(amount(a['tp']) - entry)
    check(loss > 0 and gain > 0 and isclose(gain/loss, a['gross_rr'], abs_tol=1e-8)
          and loss*qty <= a['risk_usdt']+1e-8 and gain*qty+1e-8 >= a['net_tp_usdt'],
          'REPLACEMENT_GEOMETRY')
    for actual, expected in (
        (amount(z['contracts'])*amount(z['contract_size']), qty),
        (z['position_usdt'], entry*qty), (z['v168_leverage'], lev),
        (z['portfolio_reserved_risk_usd'], a['risk_usdt']),
        (z['v168_net_tp_usd'], a['net_tp_usdt']),
        (z['v168_reserved_margin_usd'], margin)):
        check(isclose(amount(actual), amount(expected), rel_tol=1e-9, abs_tol=1e-8),
              'SIZING_MISMATCH')


ORIGINS = ('NATIVE_BASE', 'NATIVE_DETECTOR', 'ALTERNATIVE_BASE')


def select_candidate(p, shortlist, t):
    """Use only a complete upstream decision receipt. Rank 1 is best."""
    s = shortlist
    check(s['audited'] is True and s['complete'] is True
          and type(s['decision_ms']) is int and s['decision_ms'] == t, 'SHORTLIST_PROOF')
    free, used = amount(s['free_margin_usdt'], False), s['unprotected_before']
    check(free >= 0 and type(used) is int and 0 <= used <= 2
          and type(s['releases_slot']) is bool and used >= int(s['releases_slot']), 'CAPACITY')
    released = amount(p['sizing']['v168_reserved_margin_usd'])
    rows = s['candidates']
    check(type(rows) is list, 'SHORTLIST')
    ids, ranks, eligible = set(), set(), []
    for c in rows:
        rank, signal = c['native_rank'], c['signal_id']
        check(type(rank) is int and 1 <= rank <= len(rows) and rank not in ranks
              and type(signal) is str and signal and signal not in ids
              and type(c['known_ms']) is int and 0 < c['known_ms'] <= t,
              'SHORTLIST_ID_OR_TIME')
        ranks.add(rank)
        ids.add(signal)
        blockers = c['blockers']
        check(type(blockers) is list and all(type(b) is str and b for b in blockers)
              and type(c['other_gates_pass']) is bool, 'GATE_PROOF')
        if not c['other_gates_pass'] or blockers not in (['SLOT'], ['MARGIN']):
            continue
        if c['symbol'] == p['symbol'] or signal == p['signal_id']:
            continue
        check(type(c['symbol']) is str and c['symbol'] and type(c['side']) is int
              and c['side'] in (-1, 1) and c['origin'] in ORIGINS
              and type(c['route']) is str and c['route'] and c['route'] != 'MEMORY_RETEST'
              and c['order_type'] in ('LIMIT', 'MARKET'), 'NATIVE_CANDIDATE')
        need = amount(c['margin_usdt'])
        actual = (['SLOT'] if used == 2 else []) + (['MARGIN'] if need > free else [])
        check(actual == blockers and c.get('sole_blocker', blockers[0]) == blockers[0],
              'NOT_CAPACITY_ONLY')
        if used - int(s['releases_slot']) < 2 and need <= free + released:
            eligible.append(dict(c, sole_blocker=blockers[0]))
    return min(eligible, key=lambda c: c['native_rank'], default=None)


def _substitute(p, evidence, t, exited, closed, end):
    c, a = evidence['candidate'], evidence.get('replacement')
    check(at(c['known_ms'], t) <= t and c['symbol'] != p['symbol']
          and c['signal_id'] != p['signal_id'] and c['other_gates_pass'] is True
          and c['sole_blocker'] in ('MARGIN', 'SLOT'), 'NOT_CAPACITY_ONLY')
    if a is None:
        raise Pending
    check(all(c[k] == a[k] for k in ('signal_id','symbol','side')), 'REPLACEMENT_ID')
    if 'shortlist' in evidence:
        check(a['native_recheck'] is True and
              all(a[k] == c[k] for k in ('origin','route','order_type')), 'NATIVE_RECHECK')
    if a['status'] == 'RECHECK_FAILED':
        stamp = at(a['checked_ms'], end)
        check(exited < stamp < closed and 'filled_ms' not in a and 'close' not in a, 'RECHECK_ORDER')
        return stamp, 0., 0.
    start = at(a['placed_ms'], end)
    check(exited < start < closed and a['native_recheck'] is True
          and a['origin'] in ORIGINS
          and a['route'] != 'MEMORY_RETEST', 'NATIVE_RECHECK')
    _sizing(a)
    risk, tp = amount(a['risk_usdt']), amount(a['net_tp_usdt'])
    margin = amount(a['margin_usdt'])
    check(risk <= 7.50 and risk <= amount(a['total_risk_usdt']) <= 15
          and 10 <= tp <= 5*risk and amount(a['gross_rr']) >= 2
          and margin <= amount(a['free_margin_usdt']) and 1 <= amount(a['leverage']) <= 10
          and type(a['unprotected_after']) is int and 1 <= a['unprotected_after'] <= 2, 'CAPS')
    kind = a['order_type']
    if a['status'] == 'EXPIRED':
        expiry = at(a['expired_ms'], end)
        check(kind == 'LIMIT' and a['expiry_verified'] is True and expiry == start+TTL
              and 'filled_ms' not in a and 'close' not in a, 'EXPIRY')
        return expiry, 0., margin*TTL/HOUR
    if a['status'] in ('OPEN','PENDING_LIMIT'):
        raise Pending
    fill = at(a['filled_ms'], end)
    check(a['status'] == 'CLOSED' and ((kind == 'LIMIT' and start < fill < start+TTL
          and a.get('one_tick_confirmed') is True) or (kind == 'MARKET' and fill == start)),
          'FILL')
    closed, net = _net(a, amount(a['qty']), a['close'], fill, end)
    return closed, net, margin*(closed-start)/HOUR


def compare(position, observation, evidence, asof_ms):
    """Attribute a preselected decision after outcomes mature, never infer a replacement."""
    out = {}
    try:
        p, o, e = position, observation, evidence
        check(type(asof_ms) is int and asof_ms > 0, 'ASOF')
        t, start = at(o['asof_ms'], asof_ms), at(p['opened_ts'], asof_ms)
        check(p['phase'] == 'OPEN' and start <= t, 'ENTRY')
        out.update(key=[p['symbol'], p['signal_id'], start], decision_ms=t, trigger=review(o))
        if out['trigger'] in ('HOLD','UNKNOWN'):
            return dict(out, status=out['trigger'])
        if not e:
            return dict(out, status='NO_EVIDENCE')
        check(e['decision_ms'] == t and e['opened_ts'] == start, 'EPISODE')
        z = p['sizing']
        qty = amount(z['contracts'])*amount(z['contract_size'])
        risk = amount(z['portfolio_reserved_risk_usd'])
        margin = amount(z['v168_reserved_margin_usd'])
        early, original = e['early'], e.get('baseline')
        exited, alt = _net(p, qty, early, t, asof_ms)
        quote = at(early['quote_ts'], asof_ms)
        check(t < quote <= exited <= t+2000 and early['full_depth'] is True
              and early['first_executable'] is True
              and early['source'] == 'SHADOW' and amount(early['bid']) < amount(early['ask'])
              and (early['price'] <= early['bid'] if p['side']==1 else early['price'] >= early['ask']),
              'EARLY_EXECUTION')
        closed, hold = _net(p, qty, original, start, asof_ms)
        check(closed > exited and original['entry_fee'] == early['entry_fee'], 'BASELINE_ORDER')
        hold_mh, early_mh = (closed-start)*margin/HOUR, (exited-start)*margin/HOUR
        out.update(hold_net_usdt=hold, early_net_usdt=alt, hold_margin_hours=hold_mh,
                   early_margin_hours=early_mh, saved_loss_r=max(0.,alt-hold)/risk,
                   missed_profit_r=max(0.,hold-alt)/risk, exit_advantage_r=(alt-hold)/risk)
        out.update(exit_end_ms=closed, exit_delta_usdt=alt-hold,
                   switch_proof='UNVERIFIED_SHORTLIST')
        if 'shortlist' in e:
            selected = select_candidate(p, e['shortlist'], t)
            if e.get('candidate') is not None:
                check(selected and all(selected[k] == e['candidate'][k]
                      for k in ('symbol','side','signal_id','known_ms','sole_blocker')),
                      'RANK_MISMATCH')
            e = dict(e, candidate=selected)
            if selected is not None:
                out.update(selected_rank=selected['native_rank'], selected_id=selected['signal_id'])
        if e.get('candidate') is None:
            check(e.get('replacement') is None, 'UNPAIRED')
            return dict(out, status='EXIT_ONLY', replacement_net_usdt=None, end_ms=closed)
        check(type(e['candidate']['known_ms']) is int and 0 < e['candidate']['known_ms'] <= t,
              'FUTURE_CANDIDATE')
        finish, net, extra = _substitute(p,e,t,exited,closed,asof_ms)
        if 'shortlist' in e:
            out['switch_proof'] = 'RANKED'
        return dict(out, status='PAIRED', end_ms=max(closed,finish),
                    replacement_status=e['replacement']['status'], replacement_net_usdt=net,
                    switch_net_usdt=alt+net, delta_usdt=alt+net-hold,
                    switch_margin_hours=early_mh+extra)
    except Pending:
        return dict(out,status='PENDING')
    except (KeyError, ArithmeticError, ValueError, TypeError, AttributeError) as error:
        return dict(out, status='INCOMPLETE', reason=str(error))


def aggregate(rows):
    """Keep one preregistered branch per trade. Avoid overlapping capital claims."""
    unique = {}
    for r in rows:
        if 'key' not in r:
            continue
        k = tuple(r['key'])
        if k not in unique:
            unique[k] = r
        elif unique[k] != r:
            unique[k] = None
    settled = [r for r in unique.values() if r]
    paired = [r for r in settled if r['status'] == 'PAIRED']
    ranked = [r for r in paired if r.get('switch_proof') == 'RANKED']
    exits = [r for r in settled if 'exit_end_ms' in r]
    # Retain legacy diagnostic counts only. Never pool unranked PnL with audited switches.
    counts = _summary(paired, 'switch', 'end_ms', 'delta_usdt')
    verified = _summary(ranked, 'switch', 'end_ms', 'delta_usdt')
    return dict(pairs=counts['pairs'], overlaps=counts['overlaps'],
                conflicts=sum(r is None for r in unique.values()),
                unverified_pairs=len(paired)-len(ranked), ranked_switch=verified,
                delta_usdt=verified['delta_usdt'],
                exit_only=_summary(exits, 'early', 'exit_end_ms', 'exit_delta_usdt'))


def _summary(rows, arm, end_key, delta_key):
    chosen, end = [], 0
    for row in sorted(rows, key=lambda r: (r['decision_ms'], r['key'])):
        if row['key'][2] >= end:
            chosen.append(row)
            end = row[end_key]
    out = dict(pairs=len(chosen), overlaps=len(rows)-len(chosen), delta_usdt=None)
    if chosen:
        out['delta_usdt'] = sum(r[delta_key] for r in chosen)
        for name in ('hold', arm):
            net = sum(r[name+'_net_usdt'] for r in chosen)
            hours = sum(r[name+'_margin_hours'] for r in chosen)
            out[name] = dict(net_usdt=net, margin_hours=hours, usdt_per_margin_hour=net/hours)
    return out
