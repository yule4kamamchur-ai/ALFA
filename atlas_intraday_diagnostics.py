"""Explicitly scoped, bounded adaptive rejection receipts. Default OFF.

No network, state persistence, trade inputs, prices, or raw candles. The caller
may read report() from its receipt; nothing enables this observer automatically.
"""
from collections import defaultdict, Counter
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256

VERSION = 'ATLAS_INTRADAY_REJECTION_FUNNEL_V1'
MAX_OBSERVATIONS = 256
MAX_RECORDS = 64
_MAX_DIAGNOSTIC_COUNT = 1000000
_SCOPE = ContextVar('atlas_intraday_diagnostics', default=None)
_SYMBOLS = frozenset(('APT_USDT','SOL_USDT','ORDI_USDT','SUI_USDT',
                      'NEAR_USDT','LINK_USDT','LTC_USDT'))
_REASONS = {
    'DETECTION': frozenset((
        'M1_GAP_OR_SHORT','M5_GAP_OR_SHORT','QUIET_HOURS',
        'QUOTE_CLOCK_INVALID','M1_STALE','M5_STALE','SESSION_END',
        'QUOTE_INVALID','ATR_UNAVAILABLE','PRIOR_M5_UNAVAILABLE',
        'NO_SWEEP','NO_RETEST','NO_MICRO_BREAK','NO_RECLAIM',
        'RECLAIM_DISTANCE','CHASE','BODY_TOO_SMALL','LIMIT_NOT_PASSIVE',
        'LIMIT_UNREACHABLE','STOP_OUTSIDE_SPEC','SPREAD_TOO_WIDE',
        'NO_CONFIRMED_TARGET','TARGET_RR','TARGET_NOT_AHEAD','CONSUMED',
        'DETECTED')),
    'NOMINATION': frozenset(('ACTIVE_POSITION','COOLDOWN',
                             'NO_DETECTOR_CANDIDATE','NOMINATED','DETECTOR_ERROR')),
}


def _digest(*parts):
    return sha256('|'.join(map(str,parts)).encode()).hexdigest()


class Observer:
    def __init__(self):
        self._rows = {}
        self._overflow = 0
        self._conflicts = 0

    def record(self,stage,reason,base,now,*,side=None,sweep_ts=None,order=None):
        if stage not in _REASONS or reason not in _REASONS[stage] or type(now) is not int or now<=0:
            return
        symbol=base.get('symbol')
        symbol=symbol if isinstance(symbol,str) and symbol in _SYMBOLS else 'UNKNOWN'
        side=side if type(side) is int and side in (1,-1) else None
        order=order if order in ('MARKET','LIMIT') else None
        event=(_digest(symbol,side,sweep_ts)
               if symbol!='UNKNOWN' and side is not None and type(sweep_ts) is int
               and 0<sweep_ts<now else None)
        key=_digest(symbol,now,stage)
        row=dict(observation_sha256=key,candidate_event_sha256=event,
                 symbol=symbol,decision_ts=now,stage=stage,reason=reason,
                 order_type=order)
        if key in self._rows:
            if self._rows[key]!=row:
                self._conflicts=min(_MAX_DIAGNOSTIC_COUNT,self._conflicts+1)
            return
        if len(self._rows)>=MAX_OBSERVATIONS:
            self._overflow=min(_MAX_DIAGNOSTIC_COUNT,self._overflow+1)
            return
        self._rows[key]=row

    def report(self):
        grouped=defaultdict(Counter)
        by_order=defaultdict(Counter)
        events=set()
        for row in self._rows.values():
            grouped[row['stage']][row['reason']]+=1
            by_order[row['order_type'] or 'UNDETERMINED'][row['stage']+'_'+row['reason']]+=1
            if row['candidate_event_sha256'] is not None:
                events.add(row['candidate_event_sha256'])
        return dict(version=VERSION,mode='PASSIVE_RECEIPT',
            observations=len(self._rows),unique_candidate_events=len(events),
            by_stage={k:dict(v) for k,v in grouped.items()},
            by_order_type={k:dict(v) for k,v in by_order.items()},
            records=[dict(x) for _,x in sorted(self._rows.items())[:MAX_RECORDS]],
            omitted_records=max(0,len(self._rows)-MAX_RECORDS),
            conflicting_observations=self._conflicts,overflow_observations=self._overflow,
            first_failure_only=True,nomination_not_admission=True)


def current():
    return _SCOPE.get()


@contextmanager
def capture(enabled=False):
    observer=Observer() if enabled is True else None
    token=_SCOPE.set(observer)
    try:
        yield observer
    finally:
        _SCOPE.reset(token)


def observe(stage,reason,base,now,**kwargs):
    receipt=_SCOPE.get()
    if receipt is not None:
        try:
            receipt.record(stage,reason,base,now,**kwargs)
        except Exception:
            # Observer faults never change signal generation.
            pass


def observe_candidate(stage,reason,base,now,candidate):
    receipt=_SCOPE.get()
    if receipt is not None:
        try:
            receipt.record(stage,reason,base,now,side=candidate.get('side'),
                sweep_ts=(candidate.get('v171_entry') or {}).get('sweep_ts'),
                order=candidate.get('order_type'))
        except Exception:
            pass
