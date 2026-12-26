"""First bounded crypto cohort. Single-process, serialized PAPER cycle only."""
from contextlib import contextmanager

NAMES = {'ETH_USDT':'Ethereum', 'XRP_USDT':'XRP', 'DOGE_USDT':'Dogecoin',
         'BNB_USDT':'BNB', 'AVAX_USDT':'Avalanche'}


def ranked(state):
    report = ((state or {}).get('health') or {}).get('atlas_radar') or {}
    symbols = report.get('shortlist')
    if not isinstance(symbols,list) or len(symbols)>25:
        return ()
    return tuple(dict.fromkeys(s for s in symbols if isinstance(s,str) and s in NAMES))


@contextmanager
def cycle(previous, enabled):
    # Keep tracking previously enrolled pairs through a radar dropout, quiet
    # hours, manual operation or kill switch. Admission also needs current rank.
    tracked = ((previous or {}).get('universe') or {}).get('active_symbols') or ()
    add = tuple(s for s in NAMES if s in tracked or (enabled and s in ranked(previous)))
    if not add:
        yield
        return
    import mexc_multi_scanner as sc
    import mexc_universe_v1718 as universe
    old_specs, old_symbols = sc.INSTRUMENTS, universe.ACTIVE_SYMBOLS
    try:
        universe.ACTIVE_SYMBOLS = tuple(dict.fromkeys((*old_symbols,*add)))
        sc.INSTRUMENTS = old_specs + tuple(sc.instrument_spec(s) for s in add if s not in old_symbols)
        yield
    finally:
        sc.INSTRUMENTS, universe.ACTIVE_SYMBOLS = old_specs, old_symbols
