"""Bounded detached Shadow collector. Never import this from the PAPER scanner.

The caller verifies immutable runtime first-parent ancestry and successful
ordinary run metadata using the GitHub connector. This CLI independently
checks exact Git blob SHA, manifest identity, native run/build receipts, window,
deduplication and chronological order. Only the fixed public GitHub raw
snapshot path may be read. Output is aggregate; private checkpoint stays local.
"""
import argparse
import fcntl
from collections import Counter
from copy import deepcopy
from hashlib import sha1, sha256
from math import isfinite
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.request import Request, build_opener, HTTPRedirectHandler

from research.p0_capital import capital
from research.p0_passage import passage, forward
from research.p1_thesis import thesis
from research.p1_clock import clock
from research.p1_opportunity import review
from research.p1_shadow import _frozen, _update
from research.structural_shadow163 import _levels

REPO = 'yule4kamamchur-ai/ALFA'
BASE = '4ad02599f23eb3aa4773a3f555b538e91d494042'
WORKFLOW_ID = 461041859
WORKFLOW_NAME = 'ALFA PAPER market cycle'
# Pre-start context may come from audited ancestor builds only. Never score it.
CONTEXT_BUILDS = frozenset((BASE, '58a2c5c58124406d2d863fd4a263769e3f69cf4c',
    '431bceadc03caf784e22024e60cfff6dbb441737', '803b998e81b99225b5fe97e546f38ac39f62c6e7',
    '33ecc0c87f8967d2c1f0d52833bf6caf10d61615', '0dc72ce0adc95c180549c689add5bb198daf4fa4'))
DURATION = 72 * 3600 * 1000
MAX_BATCH = 90
MAX_BYTES = 8 * 1024 * 1024
SCHEMA = 'ATLAS_DETACHED_SHADOW72_V1'
PRS = ('pr167', 'pr168', 'pr163')
HORIZONS = ('60', '240', '720')
METRICS = ('Net_R', 'PF', 'MFE_Capture', 'Margin_x_Hours', 'Saved_Loss_R', 'Missed_Profit_R')
SHA = re.compile(r'^[0-9a-f]{40}$')
UNKNOWN = 'UNKNOWN'


def require(ok, code):
    if not ok:
        raise ValueError(code)


def issha(value):
    return isinstance(value, str) and SHA.fullmatch(value) is not None


def integer(x):
    return type(x) is int


def num(x):
    return type(x) in (int, float) and isfinite(x)


def digest(x):
    return sha256(json.dumps(x, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def git_blob(data):
    return sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()


def counters(obj, key, amount=1):
    obj[key] = obj.get(key, 0) + amount


def config_validate(config):
    require(config.get('schema') == SCHEMA and config.get('base_sha') == BASE, 'CONFIG_VERSION')
    require(type(config.get('enabled')) is bool and set(config.get('flags', {})) == set(PRS)
            and all(type(v) is bool for v in config['flags'].values()), 'CONFIG_FLAGS')
    require(integer(config.get('start_ms')) and config['start_ms'] > 0
            and config.get('deadline_ms') == config['start_ms'] + DURATION, 'CONFIG_WINDOW')
    require(issha(config.get('anchor_ref')), 'CONFIG_ANCHOR')
    require(isinstance(config.get('epoch_id'), str) and re.fullmatch('[A-Za-z0-9_-]{1,64}', config['epoch_id']),
            'CONFIG_EPOCH')
    return config


def identity(config):
    return {k: config[k] for k in ('schema', 'base_sha', 'epoch_id', 'start_ms', 'deadline_ms', 'anchor_ref')}


def initial(config):
    return dict(identity=identity(config), cursor=config['anchor_ref'], last_ts=0, seen={}, seen_runs={},context_seen={},context_runs={},
                flags_latched=dict(config['flags']),stopped=False,
                errors={p:0 for p in PRS}, scans=0, context_scans=0, initial_unclean=0, first_source_ms=None, positions={},
                pr167=dict(capital_status={}, capital_frozen={}, exposure_observations={},
                           variant_keys={}, events={}, history_counts={h:{} for h in HORIZONS},
                           paired_history_counts={h:{} for h in HORIZONS},
                           history_status={h:{} for h in HORIZONS}, omitted=0,
                           passage_cycles={}, funded_unavailable_variants=0),
                pr168=dict(obs=0, position_keys={}, thesis={}, clock={}, clock_observed=0, clock_sum=0., clock_max=None, reviews={}, first={}),
                pr163=dict(triggers={}, probe_status={}, observed=0, preexisting_unattributed=0))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_source(entry, local_dir=None):
    ref = entry['ref']
    require(issha(ref) and issha(entry.get('blob')), 'SOURCE_REF')
    if local_dir is None:
        # No arbitrary URL or authorization header, no venue network.
        url = f'https://raw.githubusercontent.com/{REPO}/{ref}/state/multi_scanner_state.json'
        with build_opener(NoRedirect()).open(Request(url, headers={'User-Agent':'ALFA-Shadow72/1'}), timeout=15) as r:
            require(r.geturl() == url, 'SOURCE_REDIRECT')
            data = r.read(MAX_BYTES+1)
    else:
        require(isinstance(local_dir, Path), 'LOCAL_DIR')
        data = (local_dir / (ref + '.json')).read_bytes()
    require(len(data) <= MAX_BYTES and git_blob(data) == entry['blob'], 'SOURCE_BLOB')
    return json.loads(data)


def verified(entry, state, context=False):
    meta = entry.get('run') or {}
    build=meta.get('query_build')
    require((build in CONTEXT_BUILDS if context else build==BASE) and meta.get('query_event') == 'workflow_dispatch'
            and meta.get('workflow_id') == WORKFLOW_ID and meta.get('name') == WORKFLOW_NAME
            and meta.get('status') == 'completed' and meta.get('conclusion') == 'success', 'WORKFLOW')
    h=state.get('health') or {}
    a=(state.get('main_summary') or {}).get('decision_audit') or {}
    w=a.get('native_dna_ab_receipts') or {}
    run=str(h.get('run_id'))
    require(run.isdecimal() and str(meta.get('id')) == run and str(h.get('run_attempt')) == '1'
            and h.get('source') == 'GITHUB_ACTIONS' and w.get('source_build_sha') == build, 'NATIVE_SOURCE')
    require(integer(state.get('updated_ts')) and state['updated_ts'] > 0, 'SOURCE_CLOCK')
    require(w.get('mode')=='PASSIVE_NATIVE_BASELINE_RECEIPTS_ONLY' and
            w.get('session_id')=='ALFA_PAPER_CLEAN_START_20261223_V2' and
            w.get('asof_ts')==state['updated_ts'],'NATIVE_RECEIPT_SCOPE')
    require(isinstance(state.get('instruments'), list), 'SOURCE_SCHEMA')
    return run


def clean_source(state):
    h=state.get('health') or {}; totals=(h.get('market_transport') or {}).get('totals') or {}
    return h.get('status')=='OK' and integer(h.get('errors')) and h['errors']==0 and all(
        (totals.get(phase) or {}).get(k)==0 for phase in ('INITIAL','JIT') for k in ('http_429','api_429'))


def position_key(row):
    if (type(row.get('symbol')) is str and row['symbol'] and type(row.get('signal_id')) is str
            and row['signal_id'] and integer(row.get('opened_ts')) and row['opened_ts'] > 0):
        return digest([row['symbol'], row['signal_id'], row['opened_ts']])
    return None


def frozen_position(row):
    keys=('symbol','signal_id','opened_ts','placed_ts','phase','entry','initial_stop','tp','tick','side',
          'v167_route','v171_entry','v1686_zone','v171_runner','order_type','signal_event_key',
          'tp1_enabled','sizing')
    return {k:deepcopy(row[k]) for k in keys if k in row}


def capture_positions(cp, state, config, score):
    active=[]
    t=state['updated_ts']
    rows=[r for r in state['instruments'] if isinstance(r,dict) and r.get('phase')=='OPEN']
    for row in rows:
        k=position_key(row)
        if k is None or row['opened_ts'] > t or sum(x.get('symbol')==row.get('symbol') for x in rows)!=1:
            continue
        p=cp['positions'].setdefault(k,dict(frozen=frozen_position(row), m1={}, conflict=False,
                    forward={}, first_seen_ms=t, last_peak=None, thresholds={}, preexisting=row['opened_ts']<config['start_ms']))
        if _frozen(p['frozen']) != _frozen(row):
            p['conflict']=True
        # JSON checkpoints store integer seconds as strings; _update expects ints.
        series={int(k):v for k,v in p['m1'].items()}
        try:
            _update(series, row,t)
        except (ValueError, KeyError, TypeError):
            p['conflict']=True
        p['m1']={str(k):v for k,v in series.items() if k*1000 >= row['opened_ts']-60_000}
        if score:
            active.append((k,p,row))
        else:
            if num(row.get('peak_r')):
                p['last_peak']=row['peak_r']
                for threshold in (1.0,1.5):
                    if row['peak_r']>=threshold:
                        p['thresholds'][str(threshold)]='BEFORE_START'
    return active


def observe167(cp, state, active, config):
    out=cp['pr167']
    a=state.get('main_summary',{}).get('decision_audit',{})
    target=a.get('target_outcomes') or {}
    funded=target.get('ALFA_PRIMARY_FUNDED_FULL_RISK_UNAVAILABLE',0)
    if integer(funded) and funded>=0:
        out['funded_unavailable_variants'] += funded
    # Native witness trial once per observed entry receipt, not each tick.
    cap_rows=[r for r in state['instruments'] if isinstance(r,dict) and r.get('phase') in ('OPEN','PENDING_LIMIT')]
    if len(cap_rows)==1:
        row=cap_rows[0]
        wit=(row.get('sizing') or {}).get('primary_leverage_witness') or {}
        capkey=digest([row.get('symbol'),row.get('signal_id'),wit.get('verified_ts'),row.get('order_type')])
        if capkey not in out['capital_frozen']:
            c=capital(state)
            counters(out['capital_status'],c.get('status',UNKNOWN))
            trial={str(r['leverage']): {k:r.get(k) for k in ('funded','margin_usdt','cushion_usdt','liquidation')}
                   for r in c.get('rows',[]) if r.get('leverage') in (4,8)}
            old,new=trial.get('4'),trial.get('8')
            relief=old['margin_usdt']-new['margin_usdt'] if old and new else None
            # Private state stores only numeric hypotheses, not raw witness.
            out['capital_frozen'][capkey]=dict(status=c.get('status',UNKNOWN), trial=trial,
                freed_margin_usdt=relief, baseline_leverage=c.get('baseline_leverage'),
                side_heat=c.get('side_heat'), preexisting=not integer(row.get('opened_ts'))
                or row['opened_ts']<config['start_ms'])
    else:
        counters(out['exposure_observations'],'NO_SINGLE_FIRST_SLOT_RECEIPT')
    # Conditional historical windows on each first-seen retained geometry.
    x=passage(state)
    counters(out['passage_cycles'],x.get('status',UNKNOWN))
    omitted=x.get('omitted')
    if integer(omitted) and omitted>=0: out['omitted']+=omitted
    for group in x.get('events',[]):
        for v in group.get('variants',[]):
            k=digest([group['signal_event_key'],v.get('signal_id_sha256'),v.get('side'),
                      v.get('entry'),v.get('stop'),v.get('tp'),v.get('order_type')])
            if k in out['variant_keys']: continue
            out['variant_keys'][k]=True
            out['events'][digest(group['signal_event_key'])]=True
            for h in HORIZONS:
                hist=v['history'][h]
                counters(out['history_status'][h],hist.get('status',UNKNOWN))
                for label,n in (hist.get('counts') or {}).items():
                    counters(out['history_counts'][h],label,n)
            for paired in v['history'].get('paired',[]):
                for h,label in paired.get('outcomes',{}).items():
                    counters(out['paired_history_counts'][h],label)
    for k,p,row in active:
        if p['preexisting'] or p['conflict']: continue
        q=p['frozen']
        decision=(q.get('sizing') or {}).get('primary_leverage_witness',{}).get('verified_ts')
        # The exported current signal_known_ts can belong to another live
        # scanner signal; use only known original v171 entry clock and a
        # validated original witness time, or refuse forward labels.
        known=(q.get('v171_entry') or {}).get('known')
        bars=[[int(ts)*1000,b['o'],b['h'],b['l'],b['c']] for ts,b in p['m1'].items() if b]
        if integer(decision) and integer(known) and known<=decision<=q['opened_ts']:
            frozen={**q,'stop':q['initial_stop'],'signal_known_ts':known,'asof_ts':decision}
            p['forward']=forward(frozen,q['opened_ts'],bars,state['updated_ts'])
        else:
            p['forward']={h:{'status':'UNKNOWN_ORIGINAL_DECISION'} for h in HORIZONS}


def observe168(cp, state, active):
    out=cp['pr168'];t=state['updated_ts']
    for k,p,row in active:
        q=p['frozen'];out['obs']+=1;out['position_keys'][k]=True
        if p['conflict']:
            th=dict(state='DATA_UNKNOWN',reason='ENTRY_CHANGED')
            vc=dict(status='DATA_UNKNOWN',reason='ENTRY_CHANGED',review=False)
        else:
            th=thesis(q,row.get('candles_5m'),row.get('candles_15m'),t)
            vc=clock(q,[b for b in p['m1'].values() if b],t)
        obs=dict(thesis=th,clock=vc,asof_ms=t)
        r=review(obs)
        counters(out['thesis'],th['state'])
        counters(out['clock'],vc.get('reason',UNKNOWN))
        if vc.get('status')=='OBSERVED' and num(vc.get('volatility_clock')):
            out['clock_observed']+=1;out['clock_sum']+=vc['volatility_clock']
            out['clock_max']=max(out['clock_max'] or 0,vc['volatility_clock'])
        counters(out['reviews'],r)
        if r in ('STRUCTURAL_REVIEW','STALLED_REVIEW') and k not in out['first']:
            # No reviewed full-depth exit or paired replacement witness is in
            # the native snapshot. Freeze first review but never fabricate it.
            out['first'][k]={'asof_ms':t,'review':r,'status':'NO_EVIDENCE'}


def structural_probe(p,row,t):
    if p['conflict']:return 'ENTRY_CHANGED'
    if row.get('be_armed') is not True:return 'BE_NOT_ARMED'
    if row.get('data_gap') is not False:return 'DATA_GAP_UNKNOWN'
    if row.get('v171_runner') is not True or row.get('tp1_enabled') is not False:
        return 'NATIVE_INELIGIBLE'
    side=row.get('side');stop=row.get('stop');price=row.get('price');tick=row.get('tick');entry=row.get('entry')
    if side not in (-1,1) or not all(num(v) for v in (stop,price,tick,entry)) or tick<=0 or side*(stop-entry)<=0:
        return 'NATIVE_STOP_UNPROVEN'
    if not integer(row.get('stop_effective_ts')) or row['stop_effective_ts']>t:return 'STOP_CLOCK_UNKNOWN'
    choices=[]
    for minutes in (5,15):
        choices.extend(x for x in _levels(row.get(f'candles_{minutes}m') or [],minutes,t,row['opened_ts'],side,tick)
                       if x['stop']>0 and side*(x['stop']-stop)>tick*.5 and side*(price-x['level'])>0)
    # Candidate existence only. No actual trigger time/executable change/exit.
    return 'STRUCTURAL_CANDIDATE_OBSERVED' if choices else 'NO_STRUCTURAL_CANDIDATE'


def observe163(cp,state,active):
    out=cp['pr163'];t=state['updated_ts']
    for k,p,row in active:
        peak=row.get('peak_r')
        if not num(peak):continue
        prior=p['last_peak']
        for threshold in (1.0,1.5):
            h=str(threshold)
            if peak<threshold or h in p['thresholds']:continue
            if prior is None and p['preexisting']:
                p['thresholds'][h]='PRE_START_OR_UNKNOWN'
                out['preexisting_unattributed']+=1
                continue
            p['thresholds'][h]='OBSERVED_AT_SNAPSHOT'
            # Exact crossing timestamp and event ordering not known from peak_r.
            # This is a detection, not matched native execution/SL evidence.
            out['observed']+=1
            counters(out['triggers'],h)
            counters(out['probe_status'],structural_probe(p,row,t))
        p['last_peak']=peak


def summary(cp, config, now, status):
    q=cp['pr167'];r=cp['pr168'];s=cp['pr163']
    fwd={h:{} for h in HORIZONS}
    for p in cp['positions'].values():
        for h,v in p.get('forward',{}).items():
            counters(fwd[h],v.get('status',UNKNOWN))
    caps=[c for c in q['capital_frozen'].values() if c['trial']]
    relief=[c['freed_margin_usdt'] for c in caps if num(c['freed_margin_usdt'])]
    pair_caps=[c for c in caps if '4' in c['trial'] and '8' in c['trial']]
    trial_summary={}
    for lev in ('4','8'):
        values=[c['trial'][lev] for c in pair_caps]
        cushions=[v['cushion_usdt'] for v in values if num(v.get('cushion_usdt'))]
        margins=[v['margin_usdt'] for v in values if num(v.get('margin_usdt'))]
        trial_summary[lev]=dict(n=len(values),funded_n=sum(v.get('funded') is True for v in values),
             minimum_stressed_cushion_usdt=min(cushions) if cushions else None,
             mean_margin_usdt=sum(margins)/len(margins) if margins else None)
    static_heat=sum(bool((c.get('side_heat') or {}).get('conflict')) for c in q['capital_frozen'].values())
    def row(**values):
        return {**values, **{m:None for m in METRICS}, 'paired_n':0}
    return dict(schema=SCHEMA, epoch_id=config['epoch_id'],status=status, start_ms=config['start_ms'],
      deadline_ms=config['deadline_ms'],cutoff_ms=min(now,config['deadline_ms']), flags=config['flags'],
      master_enabled=config['enabled'],latched_flags=cp['flags_latched'],stopped=cp['stopped'],
      scans=cp['scans'],context_scans=cp['context_scans'],initial_unclean=cp['initial_unclean'],first_source_ms=cp['first_source_ms'],cursor=cp['cursor'], last_source_ms=cp['last_ts'],
      errors=cp['errors'], market_gets=0, source='DETACHED_NATIVE_SNAPSHOTS_ONLY',
      pr167=row(n=len(q['events']),variant_n=len(q['variant_keys']),historical_scope='OVERLAPPING_CONDITIONAL_WINDOWS_NOT_TRADES',
          history_counts=q['history_counts'],paired_history_counts=q['paired_history_counts'],
          history_status=q['history_status'],passage_cycles=q['passage_cycles'],omitted_observations=q['omitted'],
          forward_labels=fwd,capital_receipt_n=len(caps),capital_status=q['capital_status'],
          leverage_4_vs_8_freed_margin_total=sum(relief) if relief else None,
          leverage_4_vs_8_n=len(relief), leverage_trials=trial_summary,
          sideheat_static_conflict_receipt_n=static_heat,sideheat_joint_n=0,sideheat_missed=None,
          funded_unavailable_variants=q['funded_unavailable_variants'],
          router_paired_n=0,markout_n={h:0 for h in ('30','60','180','300')},
          execution_reason='NO_VERIFIED_CONTINUOUS_BBO_OR_NATIVE_PASS_PAIR'),
      pr168=row(n=len(r['position_keys']),observation_n=r['obs'],thesis=r['thesis'],clock=r['clock'],
          reviews=r['reviews'],clock_observed_n=r['clock_observed'],clock_mean=r['clock_sum']/r['clock_observed'] if r['clock_observed'] else None,
          clock_max=r['clock_max'],first_review_n=len(r['first']),opportunity_pairs_n=0,exit_regret_pairs_n=0,
          opportunity_reason='NO_REVIEWED_EXECUTABLE_EXIT_OR_REPLACEMENT'),
      pr163=row(n=s['observed'],threshold_observations=s['triggers'],probe_status=s['probe_status'],
          preexisting_unattributed=s['preexisting_unattributed'],
          comparison_reason='EXACT_TRIGGER_ORDER_AND_EXECUTION_UNPROVEN'))


def run(config,manifest,checkpoint=None,*,now,loader=read_source):
    config_validate(config)
    require(integer(now) and now>0,'NOW')
    cp=initial(config) if checkpoint is None else deepcopy(checkpoint)
    require(cp['identity']==identity(config),'CHECKPOINT_EPOCH_CHANGED')
    if now>=config['deadline_ms']:
        return cp,summary(cp,config,now,'EXPIRED'),False
    if not config['enabled'] or not any(config['flags'].values()):
        if checkpoint is not None and not cp['stopped']:
            # Latch rollback metadata only; no new source records.
            cp['stopped']=True;cp['flags_latched']={p:False for p in PRS}
            return cp,summary(cp,config,now,'OFF'),True
        return cp,summary(cp,config,now,'OFF'),False
    if now<config['start_ms']:
        return cp,summary(cp,config,now,'NOT_STARTED'),False
    require(not cp['stopped'] and all(not config['flags'][p] or cp['flags_latched'][p] for p in PRS),
            'FLAG_REACTIVATION')
    flags_changed=cp['flags_latched']!=config['flags']
    cp['flags_latched']=dict(config['flags'])
    contexts=manifest.get('context',[])
    records=manifest.get('records',[])
    require(isinstance(records,list) and isinstance(contexts,list) and len(records)+len(contexts)<=MAX_BATCH,'BATCH')
    require(not contexts or cp['scans']==0 and cp['context_scans']==0,'CONTEXT_AFTER_START')
    # Optional pre-window history is only used for frozen position/M1 context.
    # It cannot contribute any event counts or outcome labels.
    prev=0
    for e in contexts:
        require(issha(e.get('ref')) and issha(e.get('blob')) and
                e.get('verified_ancestor_of')==config['anchor_ref'] and e['ref'] not in cp['context_seen'],
                'CONTEXT_ANCESTRY')
        state=loader(e);rid=verified(e,state,context=True)
        t=state['updated_ts']
        require(prev<t<config['start_ms'] and t<=now and rid not in cp['context_runs'],'CONTEXT_CLOCK')
        cp['context_seen'][e['ref']]=e['blob'];cp['context_runs'][rid]=True
        prev=t
        capture_positions(cp,state,config,False)
        cp['context_scans']+=1
    changed=bool(contexts) or flags_changed
    for e in records:
        require(issha(e.get('ref')) and issha(e.get('parent_ref')) and issha(e.get('blob')),'COMMIT_REF')
        ref=e['ref']
        if ref in cp['seen']:
            require(cp['seen'][ref]['blob']==e['blob'] and cp['seen'][ref]['run']==str((e.get('run') or {}).get('id')),'CONFLICTING_REF')
            continue
        require(e['parent_ref']==cp['cursor'],'NONCONTIGUOUS_RUNTIME')
        state=loader(e);t=state.get('updated_ts');rid=verified(e,state,context=integer(t) and t<config['start_ms'])
        require(rid not in cp['seen_runs'] and rid not in cp['context_runs'] and cp['last_ts']<t<=now,'DUPLICATE_OR_CLOCK')
        require(t<config['deadline_ms'],'OUTSIDE_DEADLINE')
        cp['cursor']=ref;cp['last_ts']=t
        cp['seen'][ref]={'run':rid,'blob':e['blob']};cp['seen_runs'][rid]=True
        changed=True
        if t<config['start_ms']:
            capture_positions(cp,state,config,False)
            cp['context_scans']+=1
            continue
        if cp['scans']==0 and not clean_source(state):
            cp['initial_unclean']+=1
            continue
        cp['scans']+=1
        if cp['first_source_ms'] is None: cp['first_source_ms']=t
        capture_ok=True; old_positions=deepcopy(cp['positions'])
        try:
            active=capture_positions(cp,state,config,True)
        except Exception:
            cp['positions']=old_positions; active=[];capture_ok=False
        for label,method in (('pr167',observe167),('pr168',observe168),('pr163',observe163)):
            if not config['flags'][label]:continue
            if not capture_ok:
                cp['errors'][label]+=1;continue
            # Failure cannot mutate shared data or another arm's receipts.
            before=deepcopy(cp[label]);pos=deepcopy(cp['positions'])
            try:
                if label=='pr167':method(cp,state,active,config)
                else:method(cp,state,active)
            except Exception:
                cp[label]=before;cp['positions']=pos;cp['errors'][label]+=1
                active=[(k,cp['positions'][k],row) for k,p,row in active]
    return cp, summary(cp,config,now,'ON' if cp['scans'] else 'AWAIT_FIRST_SOURCE'),changed


def read_json(path):
    return json.loads(path.read_bytes())


def write_private(path,obj):
    require(path.parent.is_dir(),'CHECKPOINT_DIR')
    fd,name=tempfile.mkstemp(prefix='.shadow72-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            os.fchmod(f.fileno(),0o600)
            json.dump(obj,f,sort_keys=True,separators=(',',':'),allow_nan=False)
            f.flush();os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--config',required=True,type=Path)
    p.add_argument('--manifest',required=True,type=Path)
    p.add_argument('--checkpoint',required=True,type=Path)
    p.add_argument('--local-snapshot-directory',type=Path,
                   help='Offline exact SHA.json fixture directory. No network.')
    a=p.parse_args()
    try:
        parent=a.checkpoint.parent.resolve()
        source_root=Path(__file__).resolve().parents[1]
        require(parent.is_dir() and not parent.is_relative_to(source_root)
                and parent.stat().st_mode & 0o077 == 0,'PRIVATE_CHECKPOINT_DIR')
        lock=a.checkpoint.with_name(a.checkpoint.name+'.lock')
        fd=os.open(lock,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w') as handle:
            fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            c=read_json(a.config);m=read_json(a.manifest)
            cp=read_json(a.checkpoint) if a.checkpoint.exists() else None
            now=time.time_ns()//1_000_000
            def source(e):
                require(time.time_ns()//1_000_000<c['deadline_ms'],'WALL_EXPIRED')
                return read_source(e,a.local_snapshot_directory)
            report_cp,report,changed=run(c,m,cp,now=now,loader=source)
            # Real wall deadline is checked again before a durable write.
            if changed:
                if time.time_ns()//1_000_000>=c['deadline_ms']:
                    print(json.dumps(summary(cp or initial(c),c,c['deadline_ms'],'EXPIRED'),allow_nan=False))
                    return
                write_private(a.checkpoint,report_cp)
            print(json.dumps(report,allow_nan=False,sort_keys=True))
    except Exception as e:
        # No raw snapshot, paths, identifiers or exception payload in stdout.
        print(json.dumps({'schema':SCHEMA,'status':'HOLD_INVALID_BATCH','error_type':type(e).__name__}))
        raise SystemExit(2)


if __name__=='__main__':
    main()
