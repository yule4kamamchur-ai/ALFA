"""Bounded native PAPER LIMIT contender receipts, passive A/B prerequisite.

No replay, market request, new order, ledger mutation or private observer. This
is only native baseline evidence in existing immutable runtime snapshots. The
alternative and aggregate paired outcomes remain NOT_EVALUATED until an exact
detached branch evaluation and terminal joins exist.
"""
from __future__ import annotations
import hashlib
import json
import math
import re

VERSION = 'ALFA_NATIVE_DNA_AB_RECEIPTS_V1'
MAX_ROWS = 24
MAX_SELECTED = 2
MAX_EXAMINED = 64
PAIR_REPORT_THRESHOLD = 30
ORIGINS = ('NATIVE_BASE', 'ALTERNATIVE_BASE')
UNKNOWN = 'UNKNOWN'
NOT_EVALUATED = 'NOT_EVALUATED'

def _hash(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def _text(v):
    return v if type(v) is str and 0 < len(v) <= 220 else None

def _number(v):
    return type(v) in (int,float) and math.isfinite(v)

def _positive(v):
    return _number(v) and v > 0

def _scalar(v):
    return v if _number(v) or type(v) is bool or _text(v) else None

def _fields(row, keys):
    row=row if isinstance(row,dict) else {}
    return {k:_scalar(row.get(k)) for k in keys.split()}

def _event(c,session):
    symbol,side,ev=c.get('symbol'),c.get('side'),c.get('signal_event_key')
    if not (_text(session) and _text(symbol) and _text(ev) and type(side) is int
            and side in (-1,1) and re.fullmatch(r'[A-Z0-9]{1,24}_USDT',symbol)
            and re.fullmatch(re.escape(symbol)+':'+str(side)+r':EVENT:[0-9]+',ev)):
        return None
    return _hash([session,symbol,side,ev])

def _variant(c,session,now):
    ev=_event(c,session)
    signal,route,model=(_text(c.get(k)) for k in ('signal_id','v167_route','model_schema'))
    entry,stop,tp,tick=(c.get(k) for k in ('entry','stop','tp','tick'))
    known=c.get('signal_known_ts')
    origin=c.get('primary_target_origin')
    frozen=c.get('primary_target_frozen')
    exact=[c.get(k) for k in ('symbol','signal_event_key','signal_id','side','entry','stop','tp','order_type')]
    if not (ev and signal and route and model and all(_positive(x) for x in (entry,stop,tp,tick))
            and c['side']*(entry-stop)>0 and c['side']*(tp-entry)>0
            and type(known) is int and 0 < known <= now
            and c.get('order_type')=='LIMIT' and origin in ORIGINS
            and isinstance(frozen,list) and frozen==exact):
        return None
    frozen_sha=_hash(frozen)
    ttl=c.get('limit_ttl_min')
    nominal=ttl if _positive(ttl) else None
    return dict(event_sha256=ev,variant_sha256=_hash([ev,signal,route,model,origin,frozen_sha,tick,nominal]),
        signal_sha256=_hash(signal),frozen_sha256=frozen_sha,signal_known_ts=known,
        symbol=c['symbol'],side=c['side'],route=route,model_schema=model,order_type='LIMIT',
        entry=entry,stop=stop,tp=tp,tick=tick,origin=origin,native_nominal_ttl_min=nominal)

def _sizing_matches(c,a):
    z,w=c.get('sizing'),a.get('sizing')
    if not isinstance(z,dict) or not isinstance(w,dict):
        return False
    d=z.get('primary_leverage_witness_sha256')
    keys=('contracts','contract_size','contract_step','v168_reserved_margin_usd',
          'portfolio_reserved_risk_usd','v168_net_rr_usd','v168_net_tp_usd','v168_leverage')
    return (type(d) is str and re.fullmatch('[a-f0-9]{64}',d) is not None
        and d==w.get('primary_leverage_witness_sha256')
        and all(_positive(z.get(k)) and _positive(w.get(k)) and z[k]==w[k] for k in keys))

def _active_receipt(c,variant,active,now):
    exact=[a for a in active if isinstance(a,dict)
        and a.get('primary_target_frozen')==c.get('primary_target_frozen')
        and a.get('signal_event_key')==c.get('signal_event_key')
        and a.get('signal_id')==c.get('signal_id')
        and a.get('symbol')==c.get('symbol') and a.get('side')==c.get('side')
        and a.get('entry')==c.get('entry') and a.get('initial_stop')==c.get('stop')
        and a.get('tp')==c.get('tp') and a.get('order_type')=='LIMIT'
        and a.get('v167_route')==c.get('v167_route') and a.get('model_schema')==c.get('model_schema')]
    if len(exact)!=1:
        return dict(status=UNKNOWN)
    a=exact[0]
    placed,expires=a.get('placed_ts'),a.get('expires_ts')
    if not (type(placed) is int and placed==now and type(expires) is int and expires>=placed
            and a.get('phase')=='PENDING_LIMIT' and a.get('opened_ts') is None
            and _sizing_matches(c,a)):
        return dict(status=UNKNOWN)
    trade=_text(a.get('trade_id'))
    return dict(status='NATIVE_LIMIT_PLACED',placed_ts=placed,expires_ts=expires,actual_ttl_ms=expires-placed,
        trade_sha256=_hash(trade) if trade else None,
        order_join_sha256=_hash([variant['event_sha256'],variant['signal_sha256'],placed]),
        terminal_status='PENDING')

class NativeABReceipts:
    def __init__(self,now,session,build_sha=None):
        self.now=now
        self.session=_text(session)
        self.build_sha=build_sha if type(build_sha) is str and re.fullmatch('[a-f0-9]{40}',build_sha) else None
        self.rows=[]
        self.selected_rows=[]
        self.seen=set()
        self.eligible=0
        self.examined=0
        self.unknown_identity=0
        self.omitted=0
        self.duplicate=0
        self.errors=0

    def record(self,c,o,reason,pools,final_rejections,native_active):
        # Only the real post-target candidate pool, not raw DNA variants or
        # reference sizing. Explicitly distinguish no final evaluation.
        try:
            ident=id(c)
            if (ident not in pools[0] or o.get('research_only') is True
                or c.get('order_type')!='LIMIT' or c.get('v168_tp_band')!='BASE'
                or c.get('primary_target_origin') not in ORIGINS
                or not isinstance(c.get('v171_entry'),dict)):
                return
            self.eligible+=1
            selected=ident in pools[5]
            rows=self.selected_rows if selected else self.rows
            cap=MAX_SELECTED if selected else MAX_ROWS-MAX_SELECTED
            if len(rows)>=cap or (not selected and self.examined>=MAX_EXAMINED):
                self.omitted+=1
                return
            self.examined+=1
            v=_variant(c,self.session,self.now)
            if v is None:
                self.unknown_identity+=1
                return
            if v['variant_sha256'] in self.seen:
                # Even a native collision is ambiguous, not a second event
                # or a reason to overwrite the prior receipt.
                self.duplicate+=1
            else:
                self.seen.add(v['variant_sha256'])
            final_rejected=ident in (final_rejections or {})
            stage='NATIVE_SELECTED' if selected else ('FINAL_REJECTED' if final_rejected else
                'FINAL_NOT_SELECTED' if ident in pools[4] else
                'POST_PRESSURE_FILTER' if ident in pools[3] else
                'BTC_PRESSURE_FILTER' if ident in pools[2] else
                'SIGNAL_GATE_FILTER' if ident in pools[1] else 'ADMISSION_UNAVAILABLE')
            execution=_active_receipt(c,v,native_active,self.now) if selected else {'status':NOT_EVALUATED}
            baseline=dict(stage=stage,outcome=_text(reason) or UNKNOWN,
                pool=True,available=ident in pools[1],signal_gate_pass=ident in pools[2],
                btc_pressure_pass=ident in pools[3],post_pilot_weak_pass=ident in pools[4],
                final_gate_status='SELECTED_NOT_EXECUTION' if selected else ('REJECTED' if final_rejected else NOT_EVALUATED),
                sizing_status='NATIVE_SELECTED_SIZING' if execution['status']=='NATIVE_LIMIT_PLACED' else 'UNVERIFIED_FINAL_OR_PREVIEW',
                sizing=_fields(c.get('sizing'),'contracts contract_size contract_step v168_reserved_margin_usd v168_margin_usd portfolio_reserved_risk_usd v168_net_rr_usd v168_net_tp_usd v168_leverage v168_planned_loss_cost_usd v168_planned_tp_cost_usd v168_funding_reserve_rate primary_leverage_witness_sha256'),
                costs=_fields(c,'entry_fee_rate exit_fee_rate entry_slip_rate exit_slip_rate funding_rate spread_cost_rate'),
                execution=execution)
            v.update(session_id=self.session,asof_ts=self.now,source_build_sha=self.build_sha,
                decision_state_sha256=None,prepared_input_sha256=None,
                baseline=baseline,alternative={'status':NOT_EVALUATED,'reason':'EXACT_DETACHED_NATIVE_REPLAY_NOT_AVAILABLE'})
            v['observation_sha256']=_hash(v)
            rows.append(v)
        except Exception:
            self.errors+=1

    def report(self):
        records=self.selected_rows+self.rows
        return dict(version=VERSION,mode='PASSIVE_NATIVE_BASELINE_RECEIPTS_ONLY',asof_ts=self.now,
            session_id=self.session,source_build_sha=self.build_sha,
            status='INCOMPLETE' if self.errors or self.omitted or self.unknown_identity or self.duplicate else 'OBSERVED',
            eligible_observations=self.eligible,examined=self.examined,recorded=len(records),omitted=self.omitted,
            truncated=bool(self.omitted),unknown_identity=self.unknown_identity,
            duplicate_variant_observations=self.duplicate,known_unique_events=len({r['event_sha256'] for r in records}),
            known_unique_variants=len(self.seen),max_records=MAX_ROWS,observer_errors=self.errors,
            paired_complete=0,pair_report_threshold=PAIR_REPORT_THRESHOLD,
            paired_status=NOT_EVALUATED,terminal_financial_source='EXISTING_PRIMARY_LEDGER_ONLY',
            immutable_runtime_snapshot_required=True,records=records)
