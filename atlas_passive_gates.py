"""Owner-authorized primary PAPER admission observations, never strategy inputs.

Only the guarded ordinary atlas_intraday scope can request relaxation. Evidence
is candidate-object-bound and ephemeral until final native order creation.
"""
from collections import Counter
from copy import deepcopy

KEY='atlas_passive_gate_audit'
VERSION='ATLAS_PAPER_PASSIVE_GATES_V1'
PROBATION='probation'
TREND='legacy_trend'
PROBATION_REASON='V171_PROBATION_NEEDS_EXPANSION'
PASS='WOULD_PASS'
BLOCK='WOULD_BLOCK'
UNKNOWN='UNKNOWN'

def scope(now, book=None):
    from atlas_intraday import _SCOPE
    s=_SCOPE.get()
    if (not s or s.get('nominal_ms')!=now or
            not (s.get('passive_probation') is True or s.get('passive_legacy_trend') is True)
            or (book is not None and s.get('book') is not book)):
        return None
    return s

def enabled(kind, now, book=None):
    s=scope(now,book)
    return bool(s and s.get('passive_'+kind) is True)

def identity(c):
    # BBO recheck may retime/round MARKET entry, but not change its signal,
    # native SL/TP, side or route. Frozen directional proof remains exact.
    return (*tuple(c.get(k) for k in ('symbol','side','signal_id','signal_event_key',
                 'v167_route','order_type','stop','tp','primary_target_origin')),
            c.get('entry') if c.get('order_type')=='LIMIT' else None)

def observe(c,now,kind,classification,reason=None,*,proof=None,bypassed=False):
    s=scope(now)
    if s is None:return
    records=s.setdefault('passive_observations',{})
    record=records.setdefault(id(c),(c,{},{}))
    if record[0] is not c:return
    record[1][kind]=dict(classification=classification,reason=reason,
        bypassed=bypassed is True,mode='PASSIVE' if enabled(kind,now) else 'ACTIVE')
    if proof is not None:record[2][kind]=(identity(c),deepcopy(proof))

def observation(c,now,kind):
    s=scope(now)
    r=(s or {}).get('passive_observations',{}).get(id(c))
    return r[1].get(kind) if r and r[0] is c else None

def overridden(c,now):
    return any((observation(c,now,k) or {}).get('bypassed') is True for k in (PROBATION,TREND))

def trend_authorized(c,now):
    s=scope(now)
    if not enabled(TREND,now):return False
    r=s.get('passive_observations',{}).get(id(c))
    if not r or r[0] is not c:return False
    v=r[1].get(TREND) or {}
    frozen=(c.get('v178_context') or {}).get('alt_trend_v1')
    if not (isinstance(frozen,dict) and frozen.get('status')=='OBSERVED'
            and r[2].get(TREND)==(identity(c),frozen)):
        return False
    if frozen.get('joint_retest')=='PASS':
        return v.get('classification')==PASS and v.get('bypassed') is False
    return (v.get('bypassed') is True and v.get('classification') in (BLOCK,UNKNOWN)
            and frozen.get('joint_retest') in ('SKIP','UNKNOWN'))

def bind_replacement(original,staged,now):
    # Called only by the native transactional MARKET-replacement path.
    s=scope(now)
    if not s or identity(staged)!=identity(original):return
    r=s.get('passive_observations',{}).get(id(original))
    if r and r[0] is original and staged==original:
        s['passive_observations'][id(staged)]=(staged,deepcopy(r[1]),deepcopy(r[2]))
        s.setdefault('passive_alias_ids',set()).add(id(staged))

def isolate_watch(c,watch):
    # Preserve the population and original metadata of a would-be rejected
    # idea for the separate baseline Shadow enrollment. Keep live audit identity.
    for i,row in enumerate(watch):
        if row is c:
            watch[i]=deepcopy(c)
            break

def stamp(c,active,now,book):
    s=scope(now,book)
    if not s:return
    if type(active.get('placed_ts')) is not int:return
    values={}
    for k in (PROBATION,TREND):
        v=observation(c,now,k)
        values[k]=deepcopy(v) if v else dict(classification=UNKNOWN,reason='NOT_EVALUATED',
            bypassed=False,mode='PASSIVE' if enabled(k,now) else 'ACTIVE')
    active[KEY]=dict(version=VERSION,decision_ts=now,placed_ts=active['placed_ts'],**values)

def copy_tag(row):
    v=row.get(KEY)
    return {KEY:deepcopy(v)} if isinstance(v,dict) and v.get('version')==VERSION else {}

def report(book,active,history,unfilled,now):
    # Counts retained rows only; never treat a pending/cancel as a closed trade.
    def counts(rows):
        values={k:Counter() for k in (PROBATION,TREND)}
        n=0
        for r in rows:
            v=r.get(KEY)
            if not isinstance(v,dict) or v.get('version')!=VERSION:continue
            n+=1
            for k in values:values[k][v.get(k,{}).get('classification',UNKNOWN)]+=1
        return dict(count=n,**{k:dict(v) for k,v in values.items()})
    if not scope(now,book) and not any(KEY in r for group in (active,history,unfilled) for r in group):
        return None
    s=scope(now,book)
    observed={k:Counter() for k in (PROBATION,TREND)}
    for key,(_,obs,_) in (s or {}).get('passive_observations',{}).items():
        if key in (s or {}).get('passive_alias_ids',()):continue
        for k,v in obs.items():observed[k][v['classification']]+=1
    return dict(version=VERSION,probation_passive=enabled(PROBATION,now,book),
                legacy_trend_passive=enabled(TREND,now,book),retained_only=True,
                evaluated_variants={k:dict(v) for k,v in observed.items()},
                new_admissions=counts([r for r in active if (r.get(KEY) or {}).get('decision_ts')==now]),
                active=counts(active),closed=counts(history),cancelled=counts(unfilled))
