"""Private independent PAPER A/B/C pilot. Never writes public state or trades live.

A=baseline, B=TARGET10 size experiment, C=baseline collection + Adaptive proposals.
C's adaptive quantities cannot be activated by a descriptive cohort alone.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import fcntl
import gzip
import base64
import json
import os
from pathlib import Path
import stat
from uuid import uuid4
from mexc_storage_v1716 import archival_cycle

VERSION='ALFA_TARGET10_SHADOW_V1'
FILE='target10-shadow.json'
_POLICY=ContextVar('alfa_shadow_policy',default=None)
_FEED=ContextVar('alfa_shadow_feed',default=None)
_HISTORY=ContextVar('alfa_shadow_baseline_history',default=())
MAX_BYTES=128*1024*1024

def current_policy():return _POLICY.get()

@contextmanager
def policy(name,history=()):
    if name not in ('A','B','C','D'):raise ValueError('Unknown private policy')
    t=_POLICY.set(name); h=_HISTORY.set(history)
    try:yield
    finally:_HISTORY.reset(h);_POLICY.reset(t)

def baseline_history():return _HISTORY.get()

@contextmanager
def capture_feed():
    feed=[];t=_FEED.set(feed)
    try:yield feed
    finally:_FEED.reset(t)

def observe_feed(sc,book,state,inputs,flow):
    """Capture only when explicitly called by the trusted local runtime."""
    feed=_FEED.get()
    if feed is not None and current_policy() is None:
        try:feed.append((sc,deepcopy(state),deepcopy(inputs),deepcopy(flow)))
        except Exception:feed.append(None)  # private capture must never stop primary

def new_ledger():
    return dict(version=VERSION,last_ts=None,books={k:{} for k in ('A','B','C')},receipts=[])

def _encode(data):
    raw=json.dumps(data,allow_nan=False,separators=(',',':')).encode()
    if len(raw)>MAX_BYTES:raise ValueError('Private ledger capacity reached; retain and archive before resuming')
    return raw

def _write(fd,data,*,initialize=False):
    raw=_encode(data);tmp='.shadow-'+uuid4().hex
    try:
        f=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
        with os.fdopen(f,'wb') as out:
            out.write(raw);out.flush();os.fsync(out.fileno())
        if initialize:
            os.link(tmp,FILE,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
        else:os.replace(tmp,FILE,src_dir_fd=fd,dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        try:os.unlink(tmp,dir_fd=fd)
        except FileNotFoundError:pass

def initialize(state_root,destination):
    from alfa_private_audit import _directory
    fd=_directory(destination,state_root)
    try:_write(fd,new_ledger(),initialize=True)
    finally:os.close(fd)

def _validate(ledger):
    if (ledger.get('version')!=VERSION or set(ledger.get('books',{}))!={'A','B','C'}
            or not isinstance(ledger.get('receipts'),list)):
        raise ValueError('Unexpected private ledger; never reset')
    receipts=ledger['receipts'];last=ledger.get('last_ts');previous=None
    for r in receipts:
        t=r.get('asof_ts')
        if type(t) is not int or r.get('previous_ts')!=previous or (previous is not None and t<=previous):
            raise ValueError('Private receipt chronology damaged')
        previous=t
    if last!=previous:raise ValueError('Private checkpoint cursor mismatch')
    for b in ledger['books'].values():
        if not isinstance(b,dict):raise ValueError('Invalid private book')
        if not receipts:
            if b:raise ValueError('Unexpected nonempty initial book')
        elif (b.get('cycles')!=len(receipts) or b.get('last_run_ts')!=last
              or b.get('started_ts')!=receipts[0]['asof_ts']
              or b.get('_v168_asof')!=last or not b.get('_v167_slots')):
            raise ValueError('Private book missing or inconsistent; restore, never reset')

def transact(state_root,destination,advance):
    from alfa_private_audit import _directory
    fd=_directory(destination,state_root)
    try:
        lock=os.open('.shadow-lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600,dir_fd=fd)
        with os.fdopen(lock,'a') as lk:
            fcntl.flock(lk,fcntl.LOCK_EX|fcntl.LOCK_NB)
            rf=os.open(FILE,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
            with os.fdopen(rf,'rb') as f:
                st=os.fstat(f.fileno())
                if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)!=0o600 or st.st_size>MAX_BYTES:
                    raise ValueError('Invalid private ledger')
                ledger=json.load(f)
            _validate(ledger)
            result=advance(ledger)
            _validate(ledger)
            _write(fd,ledger)
            return result
    finally:os.close(fd)

def assess(pool,book,bars,now):
    """Cold-start diagnostics, not forecasts. Evaluate before evidence gate."""
    import mexc_profit_v168 as p
    import alfa_target10_adaptive as a
    from collections import Counter
    counts=Counter(); feasible=0;correlations=0;first=[]
    candidates=p.ranked_candidates(pool)[:a.MAX_CANDIDATES]
    for c in candidates:
        ev=a.evidence(c,baseline_history(),now,shadow=True);counts[ev['status']]+=1
        sizes,_=a._choices(c,book,p)
        if sizes:
            feasible+=1
            first.extend((c,z) for z,_,_ in sizes)
            if any(a._risk_score(c,z,book,bars,p,now) is not None for z,_,_ in sizes):correlations+=1
    pair_feasible=pair_known=0
    if p.risk_slots(book,now)['free_slots']>=2:
        for c,z in first:
            trial=a._reserve(book,c,z,p,now)
            for other in candidates:
                if other['symbol']==c['symbol']:continue
                sizes,_=a._choices(other,trial,p)
                if not sizes:continue
                pair_feasible+=1
                if any(a._risk_score(other,q,trial,bars,p,now) is not None for q,_,_ in sizes):pair_known+=1
    return dict(assessed=min(len(pool),a.MAX_CANDIDATES),target10_feasible=feasible,
                pair_scenarios_feasible=pair_feasible,pair_scenarios_correlation_known=pair_known,
                correlation_known=correlations,evidence_status=dict(counts),
                forecast_calibrated=False,adaptive_execution_enabled=False)

@archival_cycle
def advance_ledger(ledger,feed,committed_ts):
    import mexc_profit_v168 as p
    if len(feed)!=1:raise ValueError('Missing or ambiguous private scanner feed')
    sc,state,inputs,flow=feed[0]
    if state.get('updated_ts')!=committed_ts:raise ValueError('Feed timestamp mismatch')
    last=ledger['last_ts']
    if last is not None and committed_ts<=last:raise ValueError('Duplicate or stale private cycle')
    # Freeze only independent A labels known before this cycle. Never primary history.
    history=deepcopy(p.rows(ledger['books']['A'],'_history'))
    from alfa_decision_audit import capture_private
    summaries={};traces={}
    for name,b in ledger['books'].items():
        with policy(name,history),capture_private() as trace:
            summary=p.update(sc,b,deepcopy(state),deepcopy(inputs),allow_new=True,flow=deepcopy(flow))
        if len(trace)!=1 or trace[0].get('asof_ts')!=committed_ts:
            raise ValueError('Private decision trace mismatch')
        # Retain candidate identities, decisions, costs and market coverage, not
        # redundant full candle arrays. This is private compressed storage.
        for row in trace[0]['market'].values():row.pop('closed_bars',None)
        raw=json.dumps(trace[0],allow_nan=False,separators=(',',':')).encode()
        traces[name]=base64.b64encode(gzip.compress(raw,mtime=0)).decode('ascii')
        # Preserve private evicted rows staged by scanner, never hand them to public storage.
        if summary['asof_ts']!=committed_ts:raise ValueError('Private cycle mismatch')
        summaries[name]={k:summary.get(k) for k in ('balance_usdt','equity_usdt','realised_usdt','trades','wins','wr_pct','pf','scan_mdd_usdt','free_slots','free_margin_usdt','reserved_usdt','margin_used_usdt','open_count','admissions','alfa_target10_adaptive')}
    receipt=dict(asof_ts=committed_ts,previous_ts=last,interval_ms=None if last is None else committed_ts-last,
                 mode='INDEPENDENT_PRIVATE_SHADOW',promotion_evidence=False,accounts=summaries,decision_traces_gzip_b64=traces)
    ledger['last_ts']=committed_ts;ledger['receipts'].append(receipt)
    return {k:v for k,v in receipt.items() if k!='decision_traces_gzip_b64'}

def run_shadow_cycle(state_root,destination,**kwargs):
    """Commit primary exactly once, then advance all private books atomically."""
    from alfa_runtime import run_one, STATE
    from alfa_private_audit import _directory
    fd=_directory(destination,state_root);os.close(fd)
    state=None
    def committed_cycle(ledger):
        nonlocal state
        with capture_feed() as feed:
            state=run_one(Path(state_root),**kwargs)
        root=Path(state_root)
        if json.loads((root/'current'/STATE).read_text())!=state:
            raise ValueError('Primary snapshot changed')
        return advance_ledger(ledger,feed,state['updated_ts'])
    try:
        receipt=transact(state_root,destination,committed_cycle)
    except Exception as exc:
        if state is None:raise
        return state,{'status':'PRIMARY_COMMITTED_PRIVATE_FAILED','error_type':type(exc).__name__,'promotion_evidence':False}
    return state,{'status':'PRIMARY_COMMITTED_PRIVATE_SAVED',**receipt}
