"""Read-only P0 collateral experiment on frozen native admission receipts.

A proxy reserves half the entry-time funded balance. A pair needs two
independently sized, same-clock receipts on the same empty initial book.
Only capacity is compared. Neither a fill nor an admission is inferred.
"""
import mexc_profit_v168 as engine


def _receipt(row, asof):
    z = row['sizing']
    w = z['primary_leverage_witness']
    c = w['candidate']
    t = w['verified_ts']
    ad = w['admission']
    if (type(asof) is not int or type(t) is not int or not 0 < t <= asof
            or row.get('placed_ts', t) != t or row['phase'] not in ('OPEN', 'PENDING_LIMIT')
            or row.get('v167_route') == 'MEMORY_RETEST' or c['order_type'] not in ('MARKET', 'LIMIT')
            or (row['phase'] == 'PENDING_LIMIT' and c['order_type'] != 'LIMIT')
            or c['primary_target_origin'] not in ('NATIVE_BASE', 'NATIVE_DETECTOR')
            or w['funded_economics_policy'] != engine.PRIMARY_FUNDED_ECONOMICS_POLICY
            or ad['side_heat_mult'] != 1
            or any(ad[k] != 0 for k in ('used_margin', 'used_risk', 'used_notional'))):
        raise ValueError('Not a supported first-slot receipt')
    if row['phase'] == 'OPEN':
        opened = row['opened_ts']
        if (type(opened) is not int or not t <= opened <= asof
                or (c['order_type'] == 'MARKET' and opened != t)):
            raise ValueError('Opening clock mismatch')
    # Scanner exports omit some immutable receipt fields (including placed_ts).
    # Match exported identifiers, then replay the original receipt costs
    # and geometry, never the current trailing stop, mark, PnL or changed TP.
    for k in ('symbol', 'side', 'signal_id', 'order_type', 'entry', 'v171_runner'):
        if row[k] != c[k]:
            raise ValueError('Instrument mismatch')
    if (type(row['side']) is not int or type(row['v171_runner']) is not bool
            or not isinstance(c['signal_id'], str) or not c['signal_id']):
        raise ValueError('Invalid identifier')
    if row.get('signal_event_key', c.get('signal_event_key')) != c.get('signal_event_key'):
        raise ValueError('Event mismatch')
    original = dict(c, placed_ts=t, initial_stop=row['initial_stop'])
    if not engine._valid_primary_leverage_record(original, z):
        raise ValueError('Inconsistent historical receipt')
    return w


def _trials(w):
    c, q, ad = w['candidate'], w['quantity'], w['admission']
    n, f = q['notional'], w['funding_reserve_rate']
    loss = engine.price_cost(c, c['stop'], f)
    costs = max(q['qty'], n / c['entry']) * loss
    rows = []
    for lev in range(1, 11):
        reason, proof = engine.liquidation.verify(
            c, q, lev, w['verified_ts'], engine.price_cost, f, primary_leverage_cap=10)
        margin = n / lev + costs
        eligible = (not reason and proof and proof['cushion_usdt'] > 0
                    and lev <= float(c['contract_spec']['maxLeverage'])
                    and margin <= ad['allocation'] + 1e-8)
        rows.append(dict(leverage=lev, margin_usdt=margin,
                         remaining_usdt=ad['available'] - margin,
                         liquidation=reason or proof['status'],
                         stressed_mark=(proof or {}).get('stressed_mark'),
                         cushion_usdt=(proof or {}).get('cushion_usdt'),
                         funded=bool(eligible)))
    return rows


def _side_heat():
    # Probe the native function with one hypothetical same-side reservation.
    key = engine.slot('LINK_USDT')
    book = {key + '_active': dict(symbol='LINK_USDT', phase='PENDING_LIMIT', side=1),
            '_v167_slots': [key]}
    count, mult = engine.side_heat(dict(symbol='SOL_USDT', side=1), book)
    if (count, mult) != (1, .5):
        raise ValueError('Non-baseline SideHeat configuration')
    floor = engine.dna.RISK_TARGET
    bound = engine.TRADE_RISK * mult
    return dict(scope='SECOND_SAME_SIDE_FUNDED_ALT_RUNNER', multiplier=mult,
                risk_ceiling_usdt=bound, floor_usdt=floor, conflict=bound < floor - 1e-8)


def capital(state, second=None):
    """Compare frozen contract quantities, independent of current equity."""
    out = dict(selected_leverage=None, rows=[], reserve_mode=(
        'ENTRY_HALF_PROXY' if second is None else 'INDEPENDENT_SAME_CLOCK_PAIR'))
    try:
        out['side_heat'] = _side_heat()
        active = [r for r in state['instruments'] if r.get('phase') in ('OPEN', 'PENDING_LIMIT')]
        if len(active) != 1:
            return dict(out, status='NEED_ONE_PRIMARY_RECEIPT')
        w = _receipt(active[0], state['updated_ts'])
        q, ad = w['quantity'], w['admission']
        out.update(symbol=w['candidate']['symbol'], decision_ms=w['verified_ts'],
                   baseline_leverage=w['selected_leverage'], contracts=q['contracts'],
                   risk_usdt=q['reserve_usd'], funded_usdt=ad['funded'], rows=_trials(w))
        ok = [r for r in out['rows'] if r['funded']]
        if second is None:
            target = ad['funded'] / 2
            choice = next((r for r in ok if r['remaining_usdt'] >= target), None)
            return dict(out, status='RESERVE_PROXY_ONLY' if choice else 'RESERVE_UNAVAILABLE',
                        reserve_usdt=target, selected_leverage=choice['leverage'] if choice else None)

        other = _receipt(second, state['updated_ts'])
        if (other['verified_ts'] != w['verified_ts']
                or any(other['admission'][k] != ad[k] for k in ('funded', 'notional_cap', 'risk_cap'))):
            return dict(out, status='UNPAIRED_CLOCK_OR_BUDGET')
        if other['candidate']['symbol'] == out['symbol']:
            return dict(out, status='SYMBOL_BUSY')
        if other['candidate']['side'] == w['candidate']['side']:
            # No re-sizing or SideHeat bypass even if a non-runner has no risk floor.
            reason = ('SIDE_HEAT_CONFLICT' if other['min_funded_risk'] > out['side_heat']['risk_ceiling_usdt']
                      else 'SIDE_HEAT_RESIZE_REQUIRED')
            return dict(out, status=reason)
        risk = q['reserve_usd'] + other['quantity']['reserve_usd']
        if (risk > ad['risk_cap'] + 1e-8
                or q['notional'] + other['quantity']['notional'] > ad['notional_cap'] + 1e-8):
            return dict(out, status='PAIR_CAP_EXCEEDED')
        out.update(second_rows=_trials(other), pair_risk_usdt=risk)
        # Minimize peak leverage first, then total leverage, then first-slot leverage.
        pairs = [(max(a['leverage'], b['leverage']), a['leverage'] + b['leverage'],
                  a['leverage'], b['leverage'], a['margin_usdt'] + b['margin_usdt'])
                 for a in ok for b in out['second_rows'] if b['funded']
                 and a['margin_usdt'] + b['margin_usdt'] <= ad['available'] + 1e-8]
        if not pairs:
            return dict(out, status='PAIR_UNFUNDED')
        _, _, first, second_lev, margin = min(pairs)
        return dict(out, status='PAIR_CAPACITY_ONLY', selected_leverage=first,
                    second_leverage=second_lev, pair_margin_usdt=margin)
    except (KeyError, AttributeError, TypeError, ValueError, ArithmeticError):
        return dict(out, status='UNKNOWN_OR_INCONSISTENT_INPUT')
