"""Detached H1 observations. No scanner imports, persistence or exchange I/O."""
from dataclasses import asdict, dataclass
from math import isfinite
import os

H = 3600
BTC = 'BTC_USDT'
FLAG = 'H1_FLAG_RELVOL'
A = 'H1_DAILY_VWAP_PULLBACK_A'
B = 'H1_DAILY_VWAP_PULLBACK_B'
BO = 'H1_POSITION_EMA_BO72'
MASTER = 'ALFA_SHADOW_H1'
FLAGS = ('ALFA_SHADOW_' + FLAG, 'ALFA_SHADOW_H1_DAILY_VWAP_PULLBACK',
         'ALFA_SHADOW_' + BO)


def enabled(env):
    if env.get(MASTER) != 'ON':
        return ()
    return tuple(m for key, models in zip(FLAGS, ((FLAG,), (A, B), (BO,)))
                 if env.get(key) == 'ON' for m in models)


@dataclass(frozen=True)
class Bar:
    t: int  # UTC open, seconds
    o: float
    h: float
    l: float
    c: float
    v: float


@dataclass(frozen=True)
class Feature:
    atr: float | None
    vwap: float | None
    e20: float | None
    e50: float | None
    e200: float | None


@dataclass(frozen=True)
class Signal:
    t: int  # decision at close == next H1 open
    symbol: str
    model: str
    side: int
    atr: float
    priority: float = 0.


def number(x):
    if type(x) not in (int, float) or not isfinite(x):
        raise ValueError('finite numeric input required')
    return x


def unpack(raw):
    if isinstance(raw, dict) and 'time' in raw:  # cached MEXC kline data
        fields = ('time', 'open', 'high', 'low', 'close', 'vol')
        for row in zip(*(raw[k] for k in fields), strict=True):
            yield Bar(*row)
    else:
        for b in raw:
            if isinstance(b, dict):  # _potential_series["Min60"], including volume
                yield Bar(*(b[k] for k in 'tohlcv'))
            else:  # already-loaded scanner Bar object
                if type(b.ts) is not int or b.ts % 1000:
                    raise ValueError('millisecond timestamp')
                yield Bar(b.ts//1000, b.open, b.high, b.low, b.close, b.volume)


def load_bars(packet):
    asof = packet['asof']
    if type(asof) is not int or not H <= asof < 10**10:
        raise ValueError('asof must be UTC seconds')
    data = {}
    for symbol, raw in packet['bars'].items():
        rows = []
        for b in unpack(raw):
            if type(b.t) is not int or not 0 <= b.t < 10**10 or b.t % H:
                raise ValueError('unaligned H1 timestamp')
            if b.t + H > asof:
                continue
            for v in (b.o, b.h, b.l, b.c, b.v):
                number(v)
            if not (0 < b.l <= min(b.o, b.c) <= max(b.o, b.c) <= b.h and b.v >= 0):
                raise ValueError('invalid OHLCV')
            if rows and b.t != rows[-1].t + H:
                raise ValueError('gap, duplicate or reversed H1')
            rows.append(b)
        if not rows or rows[-1].t + H != asof//H*H:
            raise ValueError('missing latest closed bar')
        data[symbol] = rows
    if BTC not in data or len(data) < 2:
        raise ValueError('BTC_USDT and at least one pair required')
    return data


def features(rows):
    """Same SMA-seeded EMA and mean of 14 true ranges as the scanner."""
    ema = dict.fromkeys((20, 50, 200))
    tr, result = [], []
    pv = volume = total = 0.
    anchored = False
    for i, b in enumerate(rows):
        if b.t % (24*H) == 0:
            pv = volume = 0.
            anchored = True
        pv += (b.h+b.l+b.c)/3*b.v
        volume += b.v
        total += b.c
        for n, prev in ema.items():
            if i+1 == n:
                ema[n] = total/n
            elif prev is not None:
                ema[n] = prev + 2/(n+1)*(b.c-prev)
        if i:
            c = rows[i-1].c
            tr.append(max(b.h-b.l, abs(b.h-c), abs(b.l-c)))
        result.append(Feature(sum(tr[-14:])/14 if i >= 14 else None,
                              pv/volume if anchored and volume else None,
                              ema[20], ema[50], ema[200]))
    return result


def candidates(sym, rows, f, i, btc, bf, models):
    b, x = rows[i], f[i]
    if x.atr is None:
        return
    t = b.t+H
    for side in (1, -1):
        candle = side*(b.c-b.o) > 0
        btc_trend = bf.e50 is not None and side*(btc.c-bf.e50) > 0
        if FLAG in models and candle and btc_trend and i >= 19:
            pole = side*(rows[i-5].c-rows[i-12].c)
            hi = max(r.h for r in rows[i-5:i])
            lo = min(r.l for r in rows[i-5:i])
            vol = sum(r.v for r in rows[i-19:i+1])/20
            if (vol > 0 and b.v >= 1.5*vol and pole > 0 and pole >= 2.5*x.atr
                    and hi-lo <= 0.7*pole and (b.c > hi if side == 1 else b.c < lo)):
                yield Signal(t, sym, FLAG, side, x.atr)

        prev = f[i-1].vwap
        if (b.t//H % 24 >= 3 and candle and prev and x.vwap and bf.vwap
                and side*(btc.c-bf.vwap) > 0 and side*(rows[i-1].c-prev) > 0
                and side*(b.c-x.vwap) > 0
                and (b.l <= x.vwap*1.002 if side == 1 else b.h >= x.vwap*.998)):
            dist = abs(b.c-x.vwap)/x.vwap
            if A in models:
                yield Signal(t, sym, A, side, x.atr, dist)
            if B in models and bf.e50 is not None and side*(bf.e20-bf.e50) > 0:
                yield Signal(t, sym, B, side, x.atr, dist)

        if (BO in models and btc_trend and bf.e200 is not None and x.e200 is not None
                and side*(bf.e50-bf.e200) > 0 and side*(x.e50-x.e200) > 0
                and side*(b.c-x.e50) > 0):
            channel = rows[i-72:i]
            if (b.c > max(r.h for r in channel) if side == 1
                    else b.c < min(r.l for r in channel)):
                yield Signal(t, sym, BO, side, x.atr)


def signal_stream(data, models):
    btc = data[BTC]
    out = [[] for _ in btc]
    macro = features(btc)
    for sym in sorted(set(data)-{BTC}):
        rows = data[sym]
        f = features(rows)
        for i, b in enumerate(rows):
            j = (b.t-btc[0].t)//H
            if 0 <= j < len(btc):
                out[j].extend(candidates(sym, rows, f, i, btc[j], macro[j], models))
    return [sorted(batch, key=lambda s: ((FLAG, A, B, BO).index(s.model),
                                         s.priority, s.symbol)) for batch in out]


def observe(packet, env=None):
    models = enabled(os.environ if env is None else env)
    if not models:
        return {'status': 'OFF'}
    try:
        data = load_bars(packet)
        n = len(data[BTC])
        return {'status': 'SHADOW', 'models': models, 'btc_hours': n,
                'btc_ema50_ready': n >= 50, 'btc_ema200_ready': n >= 200,
                'signals': [asdict(s) for s in signal_stream(data, models)[-1]]}
    except Exception as exc:
        return {'status': 'INVALID', 'error': type(exc).__name__}
