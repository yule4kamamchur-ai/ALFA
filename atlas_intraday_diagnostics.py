"""Explicitly scoped, bounded adaptive rejection receipts. Default OFF.

No network, state persistence, trade inputs, prices, or raw candles. The caller
may read report() from its receipt; native run explicitly enables only its guarded scope.
"""
from collections import defaultdict, Counter
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256

VERSION = 'ATLAS_INTRADAY_REJECTION_FUNNEL_V2'
MAX_OBSERVATIONS = 256
MAX_RECORDS = 64
_MAX_DIAGNOSTIC_COUNT = 1000000
_SCOPE = ContextVar('atlas_intraday_diagnostics', default=None)
from atlas_roster import NAMES as RADAR_NAMES
_SYMBOLS = frozenset((*RADAR_NAMES,'APT_USDT','SOL_USDT','ORDI_USDT','SUI_USDT',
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
    'NOMINATION': frozenset(('ACTIVE_POSITION','SYMBOL_BUSY','RISK_SLOTS_UNAVAILABLE','SESSION_ADMISSION_CLOSED','COOLDOWN',
                             'NO_DETECTOR_CANDIDATE','NOMINATED','DETECTOR_ERROR')),
    'H1_CONTEXT': frozenset(('SAME_SIDE','OPPOSITE','NEUTRAL','INVALID')),
    'REVERSAL': frozenset(('UNVERIFIED','CONTEXT_INVALID','H1_BLOCKED','RELATIVE_CONFLICT','M15_BLOCKED','PASS')),
    'COMPACT_STOP': frozenset(('SL_LT_008_TECHNICAL','SL_LT_008_SPREAD_BLOCKED','SL_GE_008_OR_INVALID')),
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
        # Detector/nomination remain one observation per symbol/cycle. Final
        # H1/reversal stages deduplicate each actual event/order independently.
        key=(_digest(symbol,now,stage,event,order)
             if stage in ('REVERSAL','H1_CONTEXT','COMPACT_STOP')
             else _digest(symbol,now,stage))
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

    def public_report(self):
        report=self.report()
        report.pop('records',None)
        report.update(status='OBSERVED',scope='NATIVE_ADAPTIVE_EXCLUSIVE_ONLY',
                      compact_stop_economics='NOT_EVALUATED_CURRENT_POLICY',
                      compact_stop_scope='POST_RECLAIM_PRE_FLOOR_TECHNICAL_ONLY',
                      h1_scope='VERIFIED_FROZEN_OBSERVED_REVERSAL_GATE')
        return report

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
    # A missing observer must never stop execution, even on allocation failure.
    try:
        observer=Observer() if enabled is True else None
    except Exception:
        observer=None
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


def compact_stop(base,now,side,sweep_ts,order,entry,anchor,atr,tick,spec):
    # An observation of pre-floor technical geometry, not a simulated trade.
    # The active detector still enforces 0.8%; no sizing, quote requests or
    # financial eligibility claims are made for this hypothetical compact stop.
    if _SCOPE.get() is None:
        return
    try:
        from mexc_geometry import directional_round
        width=max(side*(entry-anchor)+max(.3*atr,2*tick),
                  1.6*atr,float(spec['min_stop_pct'])*entry)
        stop=directional_round(entry-side*width,tick,-side)
        risk=side*(entry-stop)
        if stop>0 and 0<risk<.008*entry:
            reason=('SL_LT_008_SPREAD_BLOCKED' if float(base['ask'])-float(base['bid'])>.15*risk
                    else 'SL_LT_008_TECHNICAL')
        else:
            reason='SL_GE_008_OR_INVALID'
        observe('COMPACT_STOP',reason,base,now,side=side,sweep_ts=sweep_ts,order=order)
    except Exception:
        pass
