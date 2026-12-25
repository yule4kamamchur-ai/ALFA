"""Exact detached JIT PB book source; never a REST or BBO-event substitute.

A PB source is admitted only via the existing native fixture-owned t1 path.
Its full known top ten level prices/contracts/order counts are retained by the
verified parser, and the *same* native depth projection and V176 formulas are
used. Live stream acquisition, provider A/B and production remain hard HOLD.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
from hashlib import sha256
import json,time
from ops.alfa_mexc_pb_source_off import Source,BookReceipt
from ops.alfa_mexc_pb_depth_off import Hold as PBHold
from mexc_microstructure_v164 import PB_DEPTH_LAYOUT,depth_projection,_positive
from alfa_jit_depth_off import BASE,MAX_EXTRA as MAX_PRIORITY

SOURCE_KIND='PB_ENGINE_BOOK'
_AUTH=object()
_SCOPE=ContextVar('ALFA_DETACHED_PB_DEPTH_SCOPE',default=None)
_FINAL=ContextVar('ALFA_DETACHED_PB_DEPTH_FINAL_LOCK',default=None)


def _need(ok,reason):
    if not ok:raise ValueError(reason)


def _hash(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def native_spec_digest(candidate):
    spec=candidate.get('contract_spec')
    tick=candidate.get('tick')
    _need(type(spec) is dict and type(candidate.get('symbol')) is str and type(tick) in (int,float)
        and tick>0 and all(type(spec.get(k)) in (int,float) and spec[k]>0 for k in ('contractSize','volUnit','minVol')),
        'PB_NATIVE_SPEC_UNKNOWN')
    # Exact native metadata, not inferred from the live order book.
    return _hash([candidate['symbol'],tick,spec])


def _spec_matches(c,r):
    try:
        return (native_spec_digest(c)==r.spec_source and c['symbol']==r.symbol
            and Decimal(str(c['tick']))==r.tick and Decimal(str(c['contract_spec']['contractSize']))==r.contract_size
            and Decimal(str(c['contract_spec']['volUnit']))==r.volume_step)
    except (ValueError,TypeError,KeyError,ArithmeticError):return False


def _projection(r):
    # Both sides must have all ten known in-range levels. An unknown outer
    # level cannot be invented or replaced by order-count zero.
    def exact(rows,counts):
        _need(type(rows) is tuple and type(counts) is tuple and len(rows)==len(counts) and len(rows)>=10,
            'PB_FULL_TOP10_UNKNOWN')
        _need(tuple(p for p,_ in rows)==tuple(p for p,_ in counts),'PB_COUNT_PRICE_SCOPE')
        out=[]
        for (p,q),(_,n) in zip(rows[:10],counts[:10]):
            _need(type(p) is Decimal and type(q) is Decimal and type(n) is int and p>0 and q>0 and n>0
                and p%r.tick==0 and q%r.volume_step==0,'PB_NATIVE_LEVEL_UNITS')
            out.append((_positive(p),_positive(q),_positive(n)))
        return out
    b=exact(r.bids,r.bid_counts);a=exact(r.asks,r.ask_counts)
    return depth_projection(r.cts_ms,r.receive_ms,a,b,PB_DEPTH_LAYOUT)


def _seed_record(seed,sym,r,actual):
    _need(type(seed) is dict and seed.get('url') in (BASE+sym+'?limit=10',BASE+sym+'?limit=1000')
        and seed.get('redirected') is False and type(seed.get('attempts')) is int and seed['attempts']==1
        and type(seed.get('http_status')) is int and seed['http_status']==200
        and type(seed.get('payload')) is dict and seed.get('decision_ms')==actual,
        'PB_SEED_RECEIPT_SCOPE')
    p=seed['payload'];d=p.get('data') or {}
    times=(seed.get('queue_ms'),seed.get('wire_ms'),seed.get('receive_ms'),r.receive_ms,actual)
    _need(all(type(t) is int and t>0 for t in times) and times==tuple(sorted(times))
        and seed['receive_ms']==r.seed_receive_ms and d.get('version')==r.seed_version
        and _hash(p)==r.seed_sha256 and d.get('symbol',sym)==sym,'PB_SEED_IDENTITY_OR_CLOCK')
    if seed['url'].endswith('?limit=1000'):
        _need(r.receive_ms>r.seed_receive_ms and r.version>r.seed_version and type(d.get('timestamp')) is int
            and 10**12<=d['timestamp']<=r.seed_receive_ms and r.cts_ms>=d['timestamp']
            and 0<=r.receive_ms-r.cts_ms<=2000 and 0<=actual-r.cts_ms<=2000,'PB_INITIALIZER_NOT_ADVANCED')
    return {'kind':PB_DEPTH_LAYOUT,'source_kind':SOURCE_KIND,'symbol':sym,'seed_wire_ms':seed['wire_ms'],
        'seed_receive_ms':seed['receive_ms'],'seed_sha256':r.seed_sha256,'seed_receipt_sha256':_hash(seed),
        'seed_version':r.seed_version,'initializer_only':seed['url'].endswith('?limit=1000'),'generation':r.generation,'version':r.version,'begin':r.begin,
        'frame_sha256':r.frame_sha256,'source_ms':r.cts_ms,'system_ms':r.system_ms,
        'receive_ms':r.receive_ms,'apply_ms':r.apply_ms,'decision_ms':actual}


class Batch:
    def __init__(self,auth,pairs,seeds,candidates,priority,actual,capture=None):
        _need(auth is _AUTH and type(pairs) is dict and type(seeds) is dict and 0<len(pairs)<=MAX_PRIORITY
            and set(pairs)<=set(priority),'PB_PRIORITY_SCOPE')
        self.actual=actual;self.items={};self.capture=capture
        for sym,pair in pairs.items():
            _need(type(pair) is tuple and len(pair)==2 and type(pair[0]) is Source and type(pair[1]) is BookReceipt,
                'PB_EXACT_SOURCE_RECEIPT_REQUIRED')
            source,r=pair;_need(r.symbol==sym and r.decision_ms==actual,'PB_SOURCE_DECISION_BINDING')
            matches=[c for c in candidates if c.get('symbol')==sym]
            _need(matches and all(_spec_matches(c,r) for c in matches),'PB_NATIVE_CONTRACT_CHANGED')
            source.require_current(r,decision_ms=time.time_ns()//1000000)
            project=_projection(r)
            rec=_seed_record(seeds.get(sym),sym,r,actual)
            rec['projection_sha256']=_hash(project)
            self.items[sym]=(source,r,project,rec)

    def project(self,flow,seeds):
        from copy import deepcopy
        _need(set(self.items)<=set(flow)==set(seeds),'PB_FLOW_ROSTER')
        out=deepcopy(flow);receipts=deepcopy(seeds)
        for sym,(_,_,project,rec) in self.items.items():
            existing=flow[sym]
            # Preserve original causal tape; replace only sourced depth
            # projection before native t1 filtering, never candidate geometry.
            tape={k:v for k,v in existing.items() if not k.startswith('depth_') and k not in ('best_bid','best_ask')}
            out[sym]={**tape,**project};receipts[sym]=deepcopy(rec)
        return out,receipts

    def validate(self,sym,record=None,flow=None,*,wall=None):
        try:
            source,r,projection,rec=self.items[sym]
            if self.capture is not None and not self.capture.healthy():return False
            if record is not None and record!=rec:return False
            if flow is not None:
                if {k:v for k,v in flow.items() if k.startswith('depth_') or k in ('best_bid','best_ask')}!=projection:return False
            actual=time.time_ns()//1000000 if wall is None else wall
            return source.require_current(r,decision_ms=actual) is r and _projection(r)==projection
        except (KeyError,ValueError,TypeError,ArithmeticError,PBHold):return False


@contextmanager
def fixture_scope(pairs,seeds,candidates,priority,actual,fixture_transport):
    from alfa_jit_depth_native import FrozenFixtureTransport
    _need(type(fixture_transport) is FrozenFixtureTransport and _SCOPE.get() is None
        and type(actual) is int and actual==time.time_ns()//1000000,'PB_FIXTURE_SCOPE_ONLY')
    _need(type(pairs) is dict and all(type(seeds.get(sym)) is dict and
        seeds[sym].get('payload')==json.loads(fixture_transport._json.get(seeds[sym].get('url'),'null')) for sym in pairs),
        'PB_FROZEN_SEED_CUSTODY')
    batch=Batch(_AUTH,pairs,seeds,candidates,priority,actual)
    token=_SCOPE.set(batch)
    try:yield batch
    finally:_SCOPE.reset(token)


@contextmanager
def live_batch_scope(capture,scope,pairs,seeds,candidates,actual):
    from alfa_jit_live_transport import PBArmCapture
    from alfa_jit_live_adapter import _live_arm_allowed,PB_NATIVE_PAIR_READY
    _need(PB_NATIVE_PAIR_READY and type(capture) is PBArmCapture and capture.scope is scope
        and _live_arm_allowed(scope,scope.nominal_ms) and capture.healthy() and _SCOPE.get() is None
        and type(pairs) is dict and set(pairs)==set(capture.priority)
        and all(pair[0] is capture.streams[sym].source for sym,pair in pairs.items()),'PB_LIVE_CAPTURE_SCOPE')
    from alfa_jit_live_transport import _pb_seed
    _need(all(seeds[sym]==scope.broker.receipt('B',_pb_seed(sym),actual) for sym in pairs),'PB_BROKER_SEED_BINDING')
    batch=Batch(_AUTH,pairs,seeds,candidates,capture.priority,actual,capture=capture)
    token=_SCOPE.set(batch)
    try:yield batch
    finally:_SCOPE.reset(token)


def current_batch():
    return _SCOPE.get()


@contextmanager
def bind_native_context(batch):
    _need(type(batch) is Batch and batch.capture is not None and batch.capture.healthy()
        and _SCOPE.get() in (None,batch)
        and all(batch.validate(sym) for sym in batch.items),'PB_NATIVE_CONTEXT_SOURCE_CHANGED')
    token=_SCOPE.set(batch)
    try:yield
    finally:_SCOPE.reset(token)


def live_seed_matches(scope,record,sym,actual):
    from alfa_jit_live_transport import _pb_seed
    batch=_SCOPE.get()
    try:
        return (type(batch) is Batch and batch.capture is not None and batch.capture.scope is scope
            and batch.actual==actual and batch.validate(sym,record)
            and record['seed_receipt_sha256']==_hash(scope.broker.receipt('B',_pb_seed(sym),actual)))
    except (KeyError,TypeError,ValueError,RuntimeError):return False


def is_pb(record):
    return type(record) is dict and record.get('kind')==PB_DEPTH_LAYOUT


def validate_record(record,flow,sym,actual):
    batch=_SCOPE.get()
    return bool(is_pb(record) and type(batch) is Batch and batch.actual==actual and
        batch.validate(sym,record,flow))


def validate_flow(candidate,snapshot):
    batch=_SCOPE.get()
    sym=candidate.get('symbol')
    return bool(type(batch) is Batch and batch.validate(sym,flow=snapshot)
        and _spec_matches(candidate,batch.items[sym][1]))


def projection_for(record,sym):
    batch=_SCOPE.get()
    _need(type(batch) is Batch and batch.validate(sym,record),'PB_SOURCE_NOT_CURRENT')
    return dict(batch.items[sym][2])


def level_witness(record,sym):
    batch=_SCOPE.get()
    _need(type(batch) is Batch and batch.validate(sym,record),'PB_SOURCE_NOT_CURRENT')
    r=batch.items[sym][1]
    return r.cts_ms,r.bids[0],r.asks[0]


@contextmanager
def final_source_lock(sym,record):
    if not is_pb(record):
        yield;return
    batch=_SCOPE.get()
    _need(type(batch) is Batch and _FINAL.get() is None,'PB_FINAL_SCOPE')
    source,r,_,_=batch.items[sym]
    # Source is locked only for native second sizing/actual insertion, never
    # across the earlier full native t1 gates. Superseded receipt is HOLD.
    with source._lock:
        _need(batch.validate(sym,record),'PB_FINAL_SOURCE_SUPERSEDED')
        token=_FINAL.set((batch,sym))
        try:yield
        finally:_FINAL.reset(token)


def final_gate(candidate,snapshot,nominal,actual,out):
    batch=_SCOPE.get();sym=candidate.get('symbol')
    out['source_kind']='PB_ENGINE_BOOK_UNVERIFIED'
    if type(batch) is not Batch or _FINAL.get()!=(batch,sym) or batch.actual!=nominal or sym not in batch.items:
        return out
    _,r,projection,record=batch.items[sym]
    if not _spec_matches(candidate,r) or {k:v for k,v in snapshot.items() if k.startswith('depth_') or k in ('best_bid','best_ask')}!=projection:
        return out
    # Exact native ticker BBO/geometry must remain unchanged. A new book
    # cannot rewrite candidate price or independent mark evidence.
    try:
        if (Decimal(str(candidate['bid'])),Decimal(str(candidate['ask'])))!=(r.bids[0][0],r.asks[0][0]):
            return out
    except (ValueError,TypeError,KeyError,ArithmeticError):return out
    if not 0<r.cts_ms<=r.receive_ms<=r.apply_ms<=nominal<=actual:return out
    wall=time.time_ns()//1000000
    if not 0<=wall-actual<=2000:return out
    out.update(source_kind=SOURCE_KIND,source_ts=r.cts_ms,receive_ts=r.receive_ms,age_ms=actual-r.cts_ms,
        snapshot_sha256=_hash([sym,record,projection]))
    if actual-r.cts_ms>2000:
        out.update(status='STALE',reason='ALFA_PRIMARY_DEPTH_STALE_2000')
    elif batch.validate(sym,record,snapshot,wall=wall):
        out.update(status='PASS',reason=None)
    return out
