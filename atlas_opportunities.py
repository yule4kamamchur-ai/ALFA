"""Bounded Actions radar. Research only. Never writes orders or overrides marks."""
import math
from mexc_direction import contiguous, scale
from mexc_geometry import directional_round
from mexc_opportunity import rates

M = 60000
# A USDT suffix also covers equities, indices and commodities. Only known
# crypto underlyings may enter this research roster. Never grant trade rights.
CRYPTO = frozenset(asset+'_USDT' for asset in """
BTC ETH SOL XRP BNB DOGE ADA LINK LTC NEAR AVAX APT SUI ORDI ZEC TAO PEPE
SKYAI MOVE HYPE STRK ENA WLD AAVE BCH DOT TRX ETC XLM TON XMR ARB OP FIL
INJ ICP RENDER UNI SHIB BONK WIF BOME SEI POL FET ONDO PENDLE JUP TIA PYTH
HBAR CRV AERO ALGO STX FARTCOIN TRUMP PENGU LDO AR AXS DASH EOS DYDX SAND
IMX VET EIGEN ZK ZRO MEGA ASTER BERA IO JTO JASMY GALA GRASS KAITO PUMP
""".split())


def shortlist(tickers, specs, now):
    rows = []
    for symbol, r in tickers.items():
        if symbol not in specs or symbol not in CRYPTO:
            continue
        try:
            bid, ask, amount = (float(r[k]) for k in ('bid1','ask1','amount24'))
            if not (0 < bid < ask and 0 < amount < math.inf and
                    0 <= now-int(r['timestamp']) <= 10000):
                continue
            spread = 10000*(ask-bid)/bid
            if spread <= 5:
                rows.append((-amount, spread, symbol))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return [s for _, _, s in sorted(rows)[:25]]


def targets(rows, side, latest):
    def far(b):
        return b.high if side == 1 else b.low
    # Two closed bars to confirm. Discard already revisited liquidity.
    for i in range(2,len(rows)-2):
        p = far(rows[i])
        if (all(side*(p-far(b)) > 0 for b in rows[i-2:i]+rows[i+1:]) and
                all(side*(p-far(b)) > 0 for b in latest)):
            yield p


def detect(base, series, now, consumed, spec):
    from atlas_intraday import session_end
    left = session_end(now)-now
    if not 30*M < left <= 1005*M:
        return []
    windows = []
    for bars, step, count in zip(series,(1,5,15,60),(15,30,96,48)):
        closed = [b for b in bars if b.ts+step*M <= now][-count:]
        if (not contiguous(closed,step*M,count) or closed[-1].ts% (step*M)
                or now-closed[-1].ts >= 2*step*M):
            return []
        windows.append(closed)
    m,f,q,h = windows
    tick,bid,ask = (float(base[k]) for k in ('tick','bid','ask'))
    if not (0 < bid < ask < math.inf and 0 < tick < math.inf
            and m[-1].ts+M <= base['quote_ts'] <= now):
        return []
    side = 1 if m[-1].close > m[-1].open else -1
    def edge(b):
        return b.low if side == 1 else b.high
    def far(b):
        return b.high if side == 1 else b.low
    px = ask if side == 1 else bid
    a = scale(f)
    if (a <= 0 or side*(m[-1].close-far(m[-2])) < .5*tick
            or abs(px-m[-1].close) > .5*a):
        return []
    trend = side*(h[-1].close-h[-5].close)/max(scale(h),tick)
    setups = []
    if trend >= 1 and side*(q[-1].close-q[-4].close)>0:
        setups.append(('H1_PULLBACK',sum(b.close for b in f[-9:-1])/8,f[-1].ts))
    level = max(map(far,q[-9:-1]),key=lambda p:side*p)
    if trend >= 0 and side*(q[-1].close-level)>=tick and side*(q[-1].open-level)<=0:
        setups.append(('M15_BREAK_RETEST',level,q[-1].ts+15*M))
    result = []
    for model,level,start in setups:
        recent = [b for b in m[-6:-1] if b.ts>=start]
        if not recent:
            continue
        anchor = min(map(edge,recent+[m[-1]]), key=lambda p:side*p)
        distance = side*(px-level)
        if not (-.45*a <= side*(anchor-level) <= .15*a and 0<distance<=a
                and side*(m[-1].close-level)>0):
            continue
        order = 'MARKET' if distance<=.45*a else 'LIMIT'
        limit = order=='LIMIT'
        e = directional_round(level if limit else px,tick,-side if limit else side)
        if limit:
            reach = sorted(max(side*(f[i].open-edge(b)) for b in f[i:i+3])
                           for i in range(28))[20]
            gap = side*(px-e)
            if not (4.999*tick<=gap<=12.001*tick and gap+tick<=reach
                    and gap-(ask-bid)>=.999*tick):
                continue
        width = max(side*(e-anchor)+max(2*tick,.3*a),.85*a,spec['min_stop_pct']*e)
        stop = directional_round(e-side*width,tick,-side)
        risk = side*(e-stop)
        if not (0<stop and 0<risk<=spec['max_stop_pct']*e
                and ask-bid<=.15*risk):
            continue
        levels = list(targets(q,side,m))+list(targets(h,side,q[-4:]+m))
        valid = []
        for price in levels:
            tp = directional_round(price,tick,-side)
            if 2<=side*(tp-e)/risk<=5 and side*(tp-px)>tick:
                valid.append(tp)
        if not valid:
            continue
        tp = min(valid,key=lambda p:side*p)
        # A fresh natural level still needs a plausible intraday path.
        # Use only complete past blocks, scaled to the remaining session.
        horizon = min(16, left//(15*M))
        moves = sorted(max(side*(far(b)-q[i].open) for b in q[i:i+horizon])
                       for i in range(len(q)-horizon+1))
        reachable = side*(tp-e) <= moves[math.ceil(.75*len(moves))-1]
        event = f"{base['symbol']}:{side}:{model}:{start}"
        if event in consumed:
            continue
        result.append(dict(base,**rates(base['symbol'],order),model=model,reachable=reachable,side=side,
                           order_type=order,entry=e,stop=stop,tp=tp,risk=risk,rr=side*(tp-e)/risk,
                           signal_id=event,signal_event_key=event,partial_pct=0.,tp1_enabled=False,
                           limit_ttl_min=15,alpha_limit_strict=True,spread_cost_rate=.0004+(ask-bid)/(2*e)))
    return result


def depth_queue(symbols, flow, rows, now):
    """Spend the last (freshest) slots on instruments with usable tape."""
    by_symbol = {r['symbol']: r for r in rows}

    def priority(symbol):
        row = by_symbol.get(symbol, {})
        snap = flow.get(symbol, {})
        ts = snap.get('trade_ts')
        received = snap.get('trade_received_ts')
        usable = (type(ts) is int and type(received) is int
                  and 0 < ts <= received <= now and now-ts <= 30000
                  and row.get('analysis_fresh') and row.get('quote_valid'))
        return (bool(usable), bool(usable and row.get('status') == 'READY'))
    return sorted(symbols,key=priority)


def observe(tickers, specs, rows, data, flow, instruments, now):
    """Only aggregate evidence. No route into sizing, reservation or execution."""
    from alfa_alt_trend_research import market_frame
    report = dict(mode='SHADOW', shortlist=shortlist(tickers,specs,now),
                  MARKET=[], LIMIT=[], errors=0, inputs={})
    profiles = {s['symbol']:s for s in instruments}
    for row in rows:
        symbol = row['symbol']
        if symbol not in profiles:
            continue
        try:
            snap = flow.get(symbol,{})
            def age(key):
                ts = snap.get(key)
                return now-ts if type(ts) is int and 0<ts<=now else None
            mark = row.get('liquidation_mark') or {}
            quote = row.get('bid'),row.get('ask')
            depth = snap.get('best_bid'),snap.get('best_ask')
            status = ('MISSING' if None in depth or not mark else
                      'MARK_MISMATCH' if quote!=(mark.get('bid'),mark.get('ask')) else
                      'BBO_MOVED' if quote!=depth else 'MATCH')
            report['inputs'][symbol] = dict(depth_ms=age('depth_ts'),tape_ms=age('trade_ts'),
                                            bbo=status)
            if not row.get('quote_valid') or not row.get('analysis_fresh') or not row.get('trend_tick_valid'):
                continue
            series = [data.get((symbol,k),[]) for k in ('Min1','Min5','Min15','Min60')]
            for c in detect(row,series,now,(),profiles[symbol]):
                frame = market_frame(series[2],now)
                aligned = (frame.get('status')=='OBSERVED' and frame['h1_side']==c['side']
                           and frame['m15_side']!=-c['side'])
                report[c['order_type']].append(dict(
                    symbol=symbol,model=c['model'],side=c['side'],event=c['signal_id'],
                    entry=c['entry'],stop=c['stop'],tp=c['tp'],gross_rr=c['rr'],
                    reachable=c['reachable'],aligned=aligned))
        except (KeyError,TypeError,ValueError,ArithmeticError,IndexError):
            report['errors'] += 1
    return report
