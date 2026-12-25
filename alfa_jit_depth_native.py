"""Native Depth research coordinator (explicit detached fixture trial only).

This is an incremental OFF scheduler seam, NOT a final JIT admission adapter.
The original native preliminary candidate list is merely a precursor; it does
not prove final rank or gate passes. This module makes no direct network calls.
Native scanner supplies its existing fetcher and native collect; no extra GET.
"""
import math
import json
import hashlib
import threading
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from copy import deepcopy
import time
from mexc_direction import signal_event_key
from alfa_jit_depth_off import _book

ORIGIN='https://api.mexc.com'
COOLDOWN_NS=15_000_000_000
MAX_AGE_MS=2000
MAX_PRIORITY=2


class FrozenFixtureTransport:
    """No callable/network fallback: replay only exact JSON payloads from arm A."""
    def __init__(self,payloads):
        if type(payloads) is not dict or not all(type(k) is str and type(v) is dict for k,v in payloads.items()):
            raise ValueError('Expected explicit frozen JSON response map')
        self._json={k:json.dumps(v,allow_nan=False,separators=(',',':')) for k,v in payloads.items()}
        self._calls=[]
        self._lock=threading.Lock()

    def __call__(self,url):
        with self._lock:
            self._calls.append(url)
            if url not in self._json:raise ValueError('Missing frozen fixture URL')
            return json.loads(self._json[url])

    @property
    def calls(self):
        with self._lock:return list(self._calls)


class _ProcessLedger:
    def __init__(self):
        self.lock=threading.Lock()
        self.active=None
        self.last_cycle=-1
        self.cooldown_until_ns=0


_GLOBAL=_ProcessLedger()


def _candidate_rank(c,symbol,now):
    if type(c) is not dict or c.get('symbol')!=symbol or c.get('status')!='READY' or c.get('order_type') not in ('LIMIT','MARKET'):
        return None
    side=c.get('side');known=c.get('signal_known_ts')
    if type(side) is not int or side not in (-1,1) or type(known) is not int or not 0<known<=now:
        return None
    if c.get('signal_event_key')!=signal_event_key(symbol,side,known):return None
    score=c.get('rank_score',c.get('score'))
    if type(score) not in (int,float) or not math.isfinite(score):return None
    return score


def precursor_plan(raw_inputs,symbols,now):
    """Existing detector READY rank only; no financial or admission inference."""
    by={}
    for sym in symbols:
        raw=(raw_inputs.get(sym) or {}).get('_alpha_candidates') or []
        for c in raw:
            rank=_candidate_rank(c,sym,now)
            if rank is not None:by[sym]=max(rank,by.get(sym,rank))
    priority=sorted(by,key=lambda s:(-by[s],s))[:MAX_PRIORITY]
    return {'status':'PRECURSOR_ONLY_NOT_FINAL_RANK' if priority else 'NOT_EVALUATED_NO_PRECURSOR',
            'priority_symbols':priority,'eligible_final_count':None,'precursor_symbols':len(by)}


def _rate_limited(exc):
    return getattr(exc,'code',None)==429 or getattr(exc,'status',None)==429 or str(exc)=='MEXC API code 429'


class DepthCycle:
    """One process scope per nominal cycle. Hold lock through dispatch/receipt."""
    def __init__(self,cycle_ms,symbols,fetcher):
        if type(cycle_ms) is not int or cycle_ms<=0 or type(symbols) not in (tuple,list) or len(symbols)!=len(set(symbols)):
            raise ValueError('Invalid native depth trial scope')
        if not symbols or len(symbols)>7 or any(type(s) is not str or not s.endswith('_USDT') or not s[:-5].isascii() or not s[:-5].isalnum() or s!=s.upper() for s in symbols):
            raise ValueError('Invalid native depth trial roster')
        self.cycle_ms=cycle_ms;self.symbols=tuple(symbols);self.fetcher=fetcher
        self.attempted=set();self.status={};self.closed=False;self.ledger=_GLOBAL
        with self.ledger.lock:
            if self.ledger.active is not None or cycle_ms<=self.ledger.last_cycle:
                raise ValueError('Native depth cycle already active or consumed')
            self.ledger.active=self
            self.ledger.last_cycle=cycle_ms

    def fetch(self,url):
        prefix=ORIGIN+'/api/v1/contract/depth/'
        sym=next((s for s in self.symbols if url==prefix+s+'?limit=10'),None)
        if sym is None:raise ValueError('Invalid native depth trial URL')
        # A single atomic process-wide check/send/response/429 update. Not a
        # replacement limiter: the supplied native urllib fetcher paces 140ms.
        with self.ledger.lock:
            if self.closed or self.ledger.active is not self or sym in self.attempted:
                raise ValueError('Duplicate native depth trial request')
            if time.monotonic_ns()<self.ledger.cooldown_until_ns:
                self.status[sym]='HTTP_429_COOLDOWN';raise ValueError('Native depth cooldown')
            self.attempted.add(sym)
            try:
                payload=self.fetcher(url)
                if type(payload) is dict and type(payload.get('code')) is int and payload['code']==429:
                    self.ledger.cooldown_until_ns=max(self.ledger.cooldown_until_ns,time.monotonic_ns()+COOLDOWN_NS)
                    self.status[sym]='HTTP_429';raise ValueError('Native depth API 429')
                stamp,_,_=_book(payload,sym)
                rx=time.time_ns()//1_000_000
                if stamp>rx:
                    self.status[sym]='FUTURE_AT_RECEIPT';raise ValueError('Native depth future receipt')
                # Preserve the native flow parser/evidence on valid >=2s rows;
                # such rows are NEVER JIT-fresh. Native parser applies its own
                # 30s policy, unchanged. No admission and no second request.
                self.status[sym]='RECEIPT_VALID_2S' if rx-stamp<=MAX_AGE_MS else 'JIT_STALE_AT_RECEIPT'
                return payload
            except Exception as exc:
                if _rate_limited(exc):
                    self.ledger.cooldown_until_ns=max(self.ledger.cooldown_until_ns,time.monotonic_ns()+COOLDOWN_NS)
                    self.status[sym]='HTTP_429'
                elif sym not in self.status:self.status[sym]='UNKNOWN_ERROR'
                raise

    def close(self):
        with self.ledger.lock:
            self.closed=True
            if self.ledger.active is self:self.ledger.active=None

    def report(self):
        return {'cycle_ms':self.cycle_ms,'requested_symbols':len(self.symbols),
                'fixture_fetch_attempts':len(self.attempted),'max_per_symbol':1,
                'receipt_status':dict(self.status),'final_decision_age':'NOT_EVALUATED',
                'full_native_revalidation':'HOLD','actual_performance':'NOT_EVALUATED'}


def collect_trial(collect,raw_inputs,symbols,cycle_ms,quote_ts,fetcher,base):
    """Existing native parser/collector, same roster; no external activation."""
    if base.rstrip('/')!=ORIGIN or type(fetcher) is not FrozenFixtureTransport:
        raise ValueError('Native trial requires exact MEXC origin and frozen fixture transport')
    plan=precursor_plan(raw_inputs,symbols,quote_ts)
    priority=plan['priority_symbols'];early=[s for s in symbols if s not in priority]
    cycle=DepthCycle(cycle_ms,symbols,fetcher)
    out={}
    try:
        for group in (early,priority):
            if group:
                out.update(collect(group,base,cycle.fetch,kinds=('depth',)))
        return out,{**plan,**cycle.report()}
    finally:
        cycle.close()


class NativePreDepthFrame:
    """Immutable, detached in-memory checkpoint; NOT an ordinary native state.

    The native final updated_ts is not known before Depth. No private
    persistence, output file, public summary or candidate admission is allowed.
    """
    __slots__=('_wire','sha256')

    def __init__(self,payload):
        raw=json.dumps(payload,allow_nan=False,separators=(',',':')).encode()
        if json.loads(raw)!=payload:
            raise ValueError('Native pre-depth checkpoint is not exact JSON data')
        object.__setattr__(self,'_wire',raw)
        object.__setattr__(self,'sha256',hashlib.sha256(raw).hexdigest())

    def __setattr__(self,*unused):
        raise AttributeError('Native pre-depth checkpoint is immutable')

    def checkout(self):
        if hashlib.sha256(self._wire).hexdigest()!=self.sha256:
            raise ValueError('Native pre-depth checkpoint integrity')
        return json.loads(self._wire)

    def __repr__(self):
        return '<NativePreDepthFrame sha256='+self.sha256+'>'


def freeze_predepth(*,scan_started_ms,quote_received_ms,captured_wall_ms,symbols,tickers,
                    potential_data,prior_ledger,native_seed):
    """Called once by the native run_scan at the exact boundary before Depth."""
    if not all(type(x) is int and x>0 for x in (scan_started_ms,quote_received_ms,captured_wall_ms)) or not scan_started_ms<=quote_received_ms<=captured_wall_ms:
        raise ValueError('Native pre-depth source clocks unavailable')
    if 'updated_ts' in native_seed:
        raise ValueError('Nominal decision time must not be invented pre-depth')
    flow=native_seed.get('_v164_flow')
    if type(flow) is not dict or any(type(s) is not dict or any(k.startswith('depth_') or k in ('best_bid','best_ask') for k in s) for s in flow.values()):
        raise ValueError('Pre-depth checkpoint must not contain a Depth observation')
    if set(flow)!=set(symbols):
        raise ValueError('Incomplete native pre-depth deals roster')
    # Exact already-acquired closed bars, including BTC, not new market data.
    bars={};steps={'Min1':60000,'Min5':300000,'Min15':900000,'Min60':3600000,'Hour4':14400000}
    for (symbol,tf),rows in potential_data.items():
        step=steps.get(tf)
        if step is None or any(type(b.ts) is not int or b.ts+step>captured_wall_ms for b in rows):
            raise ValueError('Future or invalid native closed-bar clock in checkpoint')
        bars.setdefault(symbol,{})[tf]=[{'ts':b.ts,'open':b.open,'high':b.high,'low':b.low,'close':b.close,'volume':b.volume} for b in rows]
    payload={'version':'ALFA_NATIVE_PRE_DEPTH_FRAME_V1','stage':'BEFORE_DEPTH',
             'source_clocks':{'scan_started_ms':scan_started_ms,'quote_received_ms':quote_received_ms,
                              'captured_wall_ms':captured_wall_ms,'nominal_decision_ms':None},
             'depth_roster':list(symbols),'tickers':tickers,'closed_bar_sources':bars,
             'prior_ledger':prior_ledger,'native_state_seed':native_seed,
             'deals_source':'NATIVE_PARSED_SNAPSHOTS_RAW_TAPE_NOT_RETAINED',
             'native_full_preflow':'NOT_EVALUATED','actual_performance':'NOT_EVALUATED'}
    return NativePreDepthFrame(payload)


def inspect_predepth(frame):
    """Conservative actual native-preflow readiness inspection, no replay.

    The existing full primary candidate preparation needs same-cycle active
    management/closed evidence and ST_M15_CONTROL transfer rows, and flow
    observations precede it. Do not claim a final priority from raw candidates.
    This checkout allows the future detached continuation to own the real
    native preflow stage without re-reading or refetching the common inputs.
    """
    if type(frame) is not NativePreDepthFrame:raise TypeError('Native checkpoint required')
    f=frame.checkout()
    seed=f['native_state_seed'];book=(f['prior_ledger'].get('parallel_v164') or {}).get('books',{}).get('V168_PROFIT_5_7',{})
    active=[k for k,v in book.items() if k.endswith('_active') and v]
    probes=book.get('v168_probes') or {}
    pairs=(book.get('v178_pairs') or {}).get('active') or {}
    raw=precursor_plan(seed.get('_v164_inputs') or {},f['depth_roster'],f['source_clocks']['quote_received_ms'])
    blockers=['NATIVE_CONTROL_TRANSFER_CLOSURES_BEFORE_PRIMARY','NATIVE_V176_FLOW_OBSERVE_BEFORE_MANAGEMENT',
              'NOMINAL_DECISION_CLOCK_NOT_ASSIGNED','FULL_NATIVE_PREPARE_RANK_CONTINUATION_REQUIRED']
    if active or probes or pairs:blockers.append('ACTIVE_OR_RESEARCH_LIFECYCLE_MUST_ADVANCE_ONCE')
    return {'status':'HOLD_NATIVE_PREFLOW_CONTINUATION','frame_sha256':frame.sha256,
            'raw_precursor':raw,'priority_symbols':[],'final_eligible':None,'blockers':blockers,
            'active_slots':len(active),'active_probes':len(probes),'active_pairs':len(pairs)}



def native_rank_receipt(ranked):
    """Canonical exact native rank/economic source receipt, no trade result."""
    import mexc_profit_v168 as p
    import alfa_primary_alt_horizon as h
    report={}
    keys=('symbol','signal_event_key','signal_id','side','entry','stop','tp','order_type','v167_route','model_schema')
    report['native_postflow_ranked_sha256']=_book_digest([[c.get(k) for k in keys] for c in ranked])
    report['native_rank_economics_sha256']=_book_digest([{
        'identity':[c.get(k) for k in keys],'rank':list(p.quality_rank(c)),
        'expected':c.get('v167_expected'),'funded_preview':{k:(c.get('sizing') or {}).get(k) for k in (
            'contracts','portfolio_reserved_risk_usd','v168_net_tp_usd','v168_net_rr_usd','v168_leverage','v168_reserved_margin_usd')},
        'origin':c.get('primary_target_origin'),'frozen':c.get('primary_target_frozen'),
        'ALT_source':(c.get(h.PROOF) or {}).get('source'),
        'cost_fields':{k:c.get(k) for k in ('fee_rate','slippage_rate','entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','spread_cost_rate','funding_rate')},
        'liquidation_mark':c.get('liquidation_mark'),'liquidation_metadata':c.get('liquidation_metadata')}
        for c in ranked])
    report['native_full_preview_proof_sha256']=[_book_digest(c.get('sizing')) for c in ranked]
    report['native_t1_ALT_proof_sha256']=[c.get(h.DIGEST) for c in ranked if c.get('primary_target_origin')=='ALTERNATIVE_BASE']
    return report


def _native_tape_fields(snapshot):
    return {k:v for k,v in snapshot.items() if not k.startswith('depth_') and k not in ('best_bid','best_ask')}


def _native_depth_flow_receipt_matches(receipt,flow,symbol,actual_ms):
    """Actual native parser, exact complete depth projection and receipt clocks."""
    import mexc_microstructure_v164 as micro
    from alfa_jit_pb_bridge import is_pb,validate_record
    if is_pb(receipt):return validate_record(receipt,flow,symbol,actual_ms)
    try:
        if (type(receipt) is not dict or type(flow) is not dict
            or receipt.get('url')!=ORIGIN+'/api/v1/contract/depth/'+symbol+'?limit=10'
            or receipt.get('decision_ms')!=actual_ms or type(receipt.get('receive_ms')) is not int):
            return False
        stamp,_,_=_book(receipt['payload'],symbol)
        receive=receipt['receive_ms']
        if not 0<stamp<=receive<=actual_ms:return False
        parsed=micro.parse_depth(receipt['payload'],receive)
        projection={k:v for k,v in flow.items() if k.startswith('depth_') or k in ('best_bid','best_ask')}
        return parsed==projection
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,ArithmeticError):return False


def _native_funding_witness(candidate,receipt,depth_receipt,nominal_ms,actual_ms):
    """Only the official current funding endpoint supplies the pair interval.

    No inferred fixed 8h schedule, no fallback to historical settlement
    frequency or current ticker rate alone. A parity receipt is not a
    live trade/fill release; the caller still needs actual source custody.
    """
    from decimal import Decimal,InvalidOperation
    out={'status':'FUNDING_SOURCE_UNKNOWN','collect_cycle_hours':None,'next_settle_ms':None}
    try:
        sym=candidate['symbol']
        if (type(receipt) is not dict or type(depth_receipt) is not dict
            or receipt.get('url')!=ORIGIN+'/api/v1/contract/funding_rate/'+sym
            or receipt.get('redirected') is not False or type(receipt.get('attempts')) is not int or receipt['attempts']!=1
            or type(receipt.get('http_status')) is not int or receipt['http_status']!=200):
            return out
        p=receipt['payload'];d=p['data']
        if (type(p) is not dict or p.get('success') is not True or type(p.get('code')) is not int or p['code']!=0
            or type(d) is not dict or d.get('symbol')!=sym):return out
        source=d['timestamp'];recv=receipt['receive_ms'];wire=receipt['wire_ms'];queue=receipt['queue_ms']
        next_ts=d['nextSettleTime'];cycle=d['collectCycle']
        from alfa_jit_pb_bridge import is_pb,validate_record
        if is_pb(depth_receipt):
            if not validate_record(depth_receipt,None,sym,depth_receipt.get('decision_ms')):return out
            depth_wire=depth_receipt['seed_wire_ms']
        else:depth_wire=depth_receipt['wire_ms']
        if (not all(type(x) is int and x>0 for x in (source,recv,wire,queue,next_ts,cycle,depth_wire,nominal_ms,actual_ms))
            or not 1<=cycle<=24 or not queue<=wire<=recv<=depth_wire<=actual_ms
            or not 0<source<=recv or actual_ms-source>60000 or not nominal_ms<actual_ms):return out
        out.update(collect_cycle_hours=cycle,next_settle_ms=next_ts)
        previous=next_ts-cycle*3600000
        # MEXC documents a settlement batching window up to 15 seconds.
        if not previous+15000<min(nominal_ms,source) or not actual_ms<next_ts-15000:
            out.update(status='FUNDING_SETTLEMENT_BOUNDARY_HOLD');return out
        def number(x):
            if type(x) not in (int,float,str):raise ValueError('Invalid funding number')
            n=Decimal(str(x))
            if not n.is_finite():raise ValueError('Nonfinite funding number')
            return n
        rate=number(d['fundingRate']);fair=number(d['fairPrice'])
        mark=candidate.get('liquidation_mark') or {}
        import alfa_primary_liquidation as liq
        mark_source=mark.get('exchange_ts');mark_receive=mark.get('received_ts')
        if (fair<=0 or mark.get('source')!=liq.MARK_SOURCE or mark.get('symbol')!=sym
            or type(mark_source) is not int or type(mark_receive) is not int
            or not 0<mark_source<=mark_receive<=nominal_ms or actual_ms-mark_source>60000
            or (number(mark['bid']),number(mark['ask']))!=(number(candidate['bid']),number(candidate['ask']))):return out
        if rate!=number(candidate['funding_rate']) or fair!=number(mark['fair_price']):
            out.update(status='FUNDING_OR_MARK_REBUILD_REQUIRED');return out
        out.update(status='FUNDING_SOURCE_PARITY_ONLY',source_ms=source,receive_ms=recv)
        return out
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,ArithmeticError,InvalidOperation):return out


_PREPARED_T1_AUTH=object()
_PREPARED_T1_OWNER=ContextVar('alfa_prepared_t1_owned_packet',default=None)


class _PreparedT1Continuation:
    """One owned no-admit native gate result; not a caller-supplied verdict."""
    def __init__(self,*,nominal,actual,source_book,source_candidates,owned,diag,flow,flow_snaps,
                 after_gate,after_pressure,pilot_active,pilot_reasons,pilot_report,weak_report,report,live_scope,candidate_observations,eligible_indexes=(),selected_indexes=(),final_rejections=None,candidate_snapshots=None,batch_receipts=None):
        self.auth=_PREPARED_T1_AUTH;self.nominal=nominal;self.actual=actual;self.live_scope=live_scope
        self.book_sha=_book_digest(source_book)
        self.candidates_sha=_book_digest([_identity_digest(c) for c in source_candidates])
        self.owned=deepcopy(owned);self.diag=deepcopy(diag);self.flow=deepcopy(flow);self.flow_snaps=deepcopy(flow_snaps)
        self.after_gate=tuple(after_gate);self.after_pressure=tuple(after_pressure)
        self.pilot_active=pilot_active;self.pilot_reasons=deepcopy(pilot_reasons);self.pilot_report=deepcopy(pilot_report)
        self.weak_report=deepcopy(weak_report);self.report=deepcopy(report);self.consumed=False
        self.candidate_observations=deepcopy(candidate_observations)
        self.eligible_indexes=tuple(eligible_indexes);self.selected_indexes=tuple(selected_indexes)
        self.final_rejections=deepcopy(final_rejections or {})
        self.candidate_snapshots=deepcopy(candidate_snapshots)
        self.batch_receipts=deepcopy(batch_receipts)

    def output_digest(self):
        return _book_digest({k:getattr(self,k) for k in (
            'nominal','actual','book_sha','candidates_sha','owned','diag','flow','flow_snaps',
            'after_gate','after_pressure','pilot_active','pilot_reasons','pilot_report',
            'weak_report','report','candidate_observations','eligible_indexes','selected_indexes',
            'final_rejections','candidate_snapshots','batch_receipts')})


def consume_prepared_t1(packet,book,eligible,nominal):
    """Bind detached prepared no-admit result to the actual paused body."""
    owner=_PREPARED_T1_OWNER.get()
    if (type(owner) is not tuple or len(owner)!=2 or owner[0] is not packet
        or type(packet) is not _PreparedT1Continuation or packet.output_digest()!=owner[1]
        or packet.auth is not _PREPARED_T1_AUTH or packet.consumed
        or packet.nominal!=nominal or _PRIMARY_FIXTURE_SCOPE.get()!=nominal
        or _PRIMARY_LIVE_SCOPE.get() is not packet.live_scope
        or packet.book_sha!=_book_digest(book) or packet.candidates_sha!=_book_digest([_identity_digest(c) for c in eligible])
        or packet.report.get('native_postflow_ranked_count')!=len(packet.eligible_indexes)
        or packet.report.get('native_admission') is not None
        or (packet.eligible_indexes and (packet.live_scope is None or packet.batch_receipts is None))):
        raise ValueError('Prepared native t1 no-admit scope changed')
    now=time.time_ns()//1000000
    if packet.live_scope is None:
        if packet.actual!=now:raise ValueError('Prepared t1 fixture wall clock moved')
    else:
        from alfa_jit_live_adapter import _live_arm_allowed
        if not _live_arm_allowed(packet.live_scope,nominal) or not 0<=now-packet.actual<=2000:
            raise ValueError('Prepared live t1 native wall clock moved')
    if any(type(i) is not int or not 0<=i<len(eligible) for i in packet.after_gate+packet.after_pressure+tuple(packet.pilot_reasons)+packet.eligible_indexes+packet.selected_indexes):
        raise ValueError('Prepared t1 candidate identity missing')
    if (len(packet.candidate_observations)!=len(eligible)
        or not set(packet.selected_indexes)<=set(packet.eligible_indexes)
        or len(set(packet.selected_indexes))!=len(packet.selected_indexes)):
        raise ValueError('Prepared t1 observer identity missing')
    if packet.eligible_indexes:
        import alfa_primary_alt_horizon as h
        if type(packet.candidate_snapshots) is not list or len(packet.candidate_snapshots)!=len(eligible):
            raise ValueError('Prepared t1 actual candidate snapshots missing')
        identity_fields=tuple(h.FIELDS)+('primary_target_frozen','primary_target_origin','signal_id',
            'signal_event_key','signal_known_ts','model_schema','v167_route','quote_ts','tick','bid','ask','order_type')
        for original,actual in zip(eligible,packet.candidate_snapshots):
            if any(original.get(k)!=actual.get(k) for k in identity_fields):
                raise ValueError('Prepared t1 native candidate identity moved')
        # Exact actual-rank selection only on the owned book. Keep t0 proof
        # associated with the old audit object; actual t1 proof remains on
        # the native detached reservation and full immutable sibling packet.
        if len(packet.selected_indexes)!=sum(bool(r.get('would_reserve')) for r in packet.batch_receipts):
            raise ValueError('Prepared t1 batch reservation count changed')
    packet.consumed=True
    # Only actual native gate annotations on the original owned candidate
    # references. Keep frozen geometry and original t0 target proof intact.
    for c,obs in zip(eligible,packet.candidate_observations):
        for key in ('v176_gate','v178_context'):
            if key in obs:c[key]=deepcopy(obs[key])
    if packet.eligible_indexes:
        for c,actual in zip(eligible,packet.candidate_snapshots):
            for key in ('sizing','v167_expected','v176_gate','v178_context','alpha_execution_reason',
                        'rejection_codes','status_ua','reason_ua','primary_depth_admission'):
                if key in actual:c[key]=deepcopy(actual[key])
    # Exact owned management clone; the gate.observe/native filters already
    # ran once. The paused body must never recompute them a second time.
    book.clear();book.update(deepcopy(packet.owned));book['_v168_asof']=packet.actual
    return {'now':packet.actual,'diag':deepcopy(packet.diag),'flow':deepcopy(packet.flow),
        'flow_snaps':deepcopy(packet.flow_snaps),'after_gate':[eligible[i] for i in packet.after_gate],
        'after_pressure':[eligible[i] for i in packet.after_pressure],
        'pilot_active':packet.pilot_active,'pilot_reasons':{id(eligible[i]):reason for i,reason in packet.pilot_reasons.items()},
        'pilot_report':deepcopy(packet.pilot_report),'weak_report':deepcopy(packet.weak_report),
        'eligible':[eligible[i] for i in packet.eligible_indexes],
        'selected':[eligible[i] for i in packet.selected_indexes],
        'final_rejections':{id(eligible[i]):reason for i,reason in packet.final_rejections.items()},
        'report':deepcopy(packet.report)}

_PRIMARY_FIXTURE_SCOPE=ContextVar('alfa_native_primary_fixture_stage',default=None)
_PRIMARY_LIVE_SCOPE=ContextVar('alfa_native_primary_live_stage',default=None)


def _staged_fixture_allowed(nominal_ms):
    if _PRIMARY_FIXTURE_SCOPE.get()!=nominal_ms or type(nominal_ms) is not int:return False
    live=_PRIMARY_LIVE_SCOPE.get()
    if live is None:return time.time_ns()//1000000==nominal_ms
    from alfa_jit_live_adapter import _live_arm_allowed
    return _live_arm_allowed(live,nominal_ms)


class FixturePrimaryContinuation:
    """One suspended actual native primary body on an owned detached clone."""
    def __init__(self,runner,book,state,checkpoint,context,preflow,fixture_transport,t0_deals,live_scope=None):
        self._runner=runner
        self._context=context
        self._book=book
        self._state=state
        self._checkpoint=deepcopy(checkpoint)
        self._preflow=deepcopy(preflow)
        self._fixture_transport=fixture_transport
        self._t0_deals=deepcopy(t0_deals)
        self._live_scope=live_scope
        self._preview_done=False
        self._prepared_t1=None
        self._prepared_t1_sha=None
        self._t1_control_proof=None
        self._done=False

    def checkpoint(self):
        return deepcopy(self._checkpoint)

    def evaluate_priority_batch_v2(self,flow,actual_ms,*,depth_receipts=None,funding_receipts=None,pb_sources=None):
        """Re-evaluate actual native V171, postflow and funded gates on a t1 clone.

        Cannot resume or create an order at t1: independent native funding,
        V171 ancestry and actual portfolio lifecycle remain unverified.
        The normal t0 continuation remains untouched.
        """
        if pb_sources is None:
            return self._context.run(self._preview_t1,flow,actual_ms,depth_receipts,funding_receipts)
        return self._context.run(self._preview_pb_t1,flow,actual_ms,depth_receipts,funding_receipts,pb_sources)

    def _preview_pb_t1(self,flow,actual_ms,depth_receipts,funding_receipts,pb_sources):
        from alfa_jit_pb_bridge import fixture_scope,bind_native_context,Batch
        if self._live_scope is not None:
            if type(pb_sources) is not Batch or pb_sources.capture is None or pb_sources.capture.scope is not self._live_scope:
                raise ValueError('PB actual native capture scope missing')
            with bind_native_context(pb_sources):
                report=self._preview_t1(flow,actual_ms,depth_receipts,funding_receipts)
                return {**report,'pb_engine_priority_count':len(pb_sources.items),
                    'actual_market_source':'OBSERVED_PB_ENGINE_BOOK_ONLY'}
        with fixture_scope(pb_sources,depth_receipts,self._preflow[1],self._checkpoint['priority_symbols'],
            actual_ms,self._fixture_transport) as pb:
            mixed,receipts=pb.project(flow,depth_receipts)
            try:
                report=self._preview_t1(mixed,actual_ms,receipts,funding_receipts)
                return {**report,'pb_engine_priority_count':len(pb.items),'pb_source_only_fixture':True,
                    'actual_market_source':'NOT_EVALUATED_LIVE_PB'}
            finally:
                # A detached PB preview cannot later resume outside the exact
                # source scope or reuse a superseded receipt. Full paired live
                # lifecycle remains a separate release requirement.
                self._prepared_t1=None;self._prepared_t1_sha=None

    def preview_t1(self,flow,actual_ms):
        return self.evaluate_priority_batch_v2(flow,actual_ms)

    def _preview_t1(self,flow,actual_ms,depth_receipts=None,funding_receipts=None):
        import mexc_profit_v168 as p
        import alfa_primary_alt_horizon as h
        nominal=self._checkpoint['nominal_ms']
        live=self._live_scope
        now=time.time_ns()//1000000
        if live is None:
            allowed=type(self._fixture_transport) is FrozenFixtureTransport and actual_ms==now
        else:
            from alfa_jit_live_adapter import _live_arm_allowed,_bind_live_receipts
            allowed=(_live_arm_allowed(live,nominal) and 0<=now-actual_ms<=2000
                and _bind_live_receipts(live,depth_receipts,funding_receipts,actual_ms)) if type(actual_ms) is int else False
        if (self._done or self._preview_done or _PRIMARY_FIXTURE_SCOPE.get()!=nominal
            or not allowed or type(actual_ms) is not int
            or not nominal<actual_ms or actual_ms//60000!=nominal//60000
            or p.is_quiet_hours(nominal) or p.is_quiet_hours(actual_ms)):
            raise ValueError('Native detached t1 preview scope or clock unavailable')
        self._preview_done=True
        b,eligible,diag,macro,frames,policy,evidence_history,ancestor_rows=deepcopy(self._preflow)
        report={'status':'HOLD_T1_NATIVE_FILTERS_ONLY','management_asof_ms':nominal,
            'decision_asof_ms':actual_ms,'native_admission':None,'native_final_eligible':None,
            'stage_counts':None,'V171_recheck':None,'native_funded_check':None,
            'unverified':['actual_funding_boundary','actual_mark_and_cost_witness',
                'fresh_V171_market_context_at_t1','actual_portfolio_lifecycle','actual_executable_volume','actual_final_creation_clock']}
        if policy is not None:raise ValueError('Native t1 preview cannot use private policy')
        if not eligible:report.update(status='NOT_EVALUATED_NO_PREFLOW_CANDIDATE')
        symbols={r.get('symbol') for r in self._state.get('instruments',())}
        if type(flow) is not dict or set(flow)!=symbols:
            raise ValueError('Native t1 preview requires exact flow roster')
        priority=set(self._checkpoint['priority_symbols'])
        # Every consumed depth field must be the actual native parser output
        # from its exact receipt, including both imbalance fields and layout.
        # Non-depth tape is the already-acquired causal frozen source.
        if type(depth_receipts) is not dict or set(depth_receipts)!=symbols:
            report.update(status='HOLD_T1_DEPTH_PROVENANCE_UNKNOWN');return report
        depth_receipts=deepcopy(depth_receipts)
        if type(self._t0_deals) is not dict or set(self._t0_deals)!=symbols:
            report.update(status='HOLD_T1_TAPE_ANTECEDENT_UNKNOWN');return report
        if funding_receipts is not None:
            if type(funding_receipts) is not dict or not set(funding_receipts)<=priority:
                report.update(status='HOLD_T1_FUNDING_RECEIPT_SCOPE_UNKNOWN');return report
            funding_receipts=deepcopy(funding_receipts)
        for sym,snap in flow.items():
            if type(snap) is not dict:
                report.update(status='HOLD_T1_INVALID_FLOW');return report
            stamp=snap.get('depth_ts');receive=snap.get('depth_received_ts')
            if type(stamp) is not int or type(receive) is not int or not 0<stamp<=receive<=actual_ms:
                report.update(status='HOLD_T1_DEPTH_CLOCK_UNKNOWN');return report
            if actual_ms-stamp>(2000 if sym in priority else 30000):
                report.update(status='HOLD_T1_DEPTH_STALE');return report
            if not _native_depth_flow_receipt_matches(depth_receipts[sym],snap,sym,actual_ms):
                report.update(status='HOLD_T1_DEPTH_FLOW_IDENTITY_UNKNOWN');return report
            if _native_tape_fields(snap)!=self._t0_deals[sym]:
                report.update(status='HOLD_T1_TAPE_ANCESTOR_CHANGED');return report
        report['native_depth_parse_bound_count']=len(symbols)
        report['frozen_tape_bound_count']=len(symbols)
        report['funding_source_checks']=[]
        for c in eligible:
            snap=flow[c['symbol']]
            # No ticker/order geometry rewrite. A change calls for a new
            # native causal nomination, never a late reprice of this one.
            if (not isinstance(c.get('bid'),(int,float)) or not isinstance(c.get('ask'),(int,float))
                or not 0<c['bid']<c['ask']
                or (c['bid'],c['ask'])!=(snap.get('best_bid'),snap.get('best_ask'))):
                report.update(status='HOLD_T1_BBO_REBUILD_REQUIRED');return report
            quote=c.get('quote_ts');known=c.get('signal_known_ts')
            if (type(quote) is not int or type(known) is not int or not 0<quote<=nominal
                or actual_ms-quote>60000 or not 0<known<=nominal):
                report.update(status='HOLD_T1_QUOTE_SIGNAL_CLOCK_UNKNOWN');return report
            if c.get('primary_target_frozen')!=[c.get(k) for k in h.FIELDS]:
                report.update(status='HOLD_T1_FROZEN_TARGET_UNKNOWN');return report
            if c['symbol'] in priority and funding_receipts is not None:
                source=_native_funding_witness(c,funding_receipts.get(c['symbol']),depth_receipts[c['symbol']],nominal,actual_ms)
                report['funding_source_checks'].append({'symbol':c['symbol'],**source})
                if source['status']!='FUNDING_SOURCE_PARITY_ONLY':
                    report.update(status='HOLD_T1_FUNDING_SOURCE_UNKNOWN_OR_CHANGED');return report
        # Every actual V171 pool member must have its exact native source
        # antecedent, not only a caller-supplied gate verdict. Other paths are
        # NOT_EVALUATED until their original estimator inputs can be replayed.
        ancestors={id(row[0]):row for row in ancestor_rows}
        if any(id(c) not in ancestors for c in eligible):
            report.update(status='HOLD_T1_NATIVE_ANTECEDENT_UNKNOWN');return report
        cache=p.dna.EvidenceCache(evidence_history,actual_ms)
        def recheck_v171(candidates,owned,originals):
            checks=[];approved=[]
            for c,original in zip(candidates,originals):
                _,z,m5,m15,h1,htf0,local0,relative=ancestors[id(original)]
                htf=p.st.context(m15,h1,actual_ms)
                local=p.early.local_context(m5,m15,h1,actual_ms)
                if htf!=htf0 or local!=local0:
                    report.update(status='HOLD_T1_NATIVE_CONTEXT_CHANGED');return None
                ref=p.size(c,{'_v168_asof':actual_ms,'_v167_slots':[]},p.budget(owned),research=True)
                if ref is None or ref!=z:
                    report.update(status='HOLD_T1_REFERENCE_ECONOMICS_CHANGED');return None
                meta=p.dna.admission(c,ref,evidence_history,actual_ms,htf,local,
                    evidence_cache=cache,btc_pressure=(macro or {}).get('pressure'),rel_alpha=relative,btc_macro=macro)
                previous=original.get('v167_expected') or {}
                checks.append({'status':meta['status'],'eligible':meta['eligible'],
                    'same_t0_status':meta['status']==previous.get('status'),
                    'same_t0_rank':meta['v171_rank']==previous.get('v171_rank'),
                    'same_t0_evidence':meta['v171_evidence']==previous.get('v171_evidence'),
                    # Native t0 metadata was updated with the funded preview;
                    # compare every remaining field the downstream path uses.
                    'same_t0_native_metadata':{k:v for k,v in meta.items() if k not in ('net_tp_usd','planned_loss_usd')}==
                        {k:v for k,v in previous.items() if k not in ('net_tp_usd','planned_loss_usd')}})
                # Changing rank/context is a new causal candidate, not a
                # license to reorder the original late-request priority.
                if not all(checks[-1][k] for k in ('same_t0_status','same_t0_rank','same_t0_evidence','same_t0_native_metadata')):
                    report.update(status='HOLD_T1_V171_EVIDENCE_OR_RANK_CHANGED',V171_recheck=checks);return None
                if meta['eligible']:approved.append(c)
            report['V171_recheck']=checks
            return approved

        def filters(candidates,owned,originals):
            accepted=recheck_v171(candidates,owned,originals)
            if accepted is None:return report
            snaps={sym:p.flow_fresh(snap,actual_ms) for sym,snap in flow.items()}
            p.gate.observe(owned,snaps,actual_ms)
            final,after_flow,after_pressure,pilot_active,reasons,pilot,weak=p._native_postflow_filters(
                accepted,snaps,owned,actual_ms,diag,macro,frames,None)
            ranked=p.ranked_candidates(final)
            report['stage_counts']={'preflow':len(candidates),'after_V171':len(accepted),'after_V176':len(after_flow),
                'after_BTC':len(after_pressure),'after_pilot_weak':len(final)}
            report['native_postflow_ranked_count']=len(ranked)
            report.update(native_rank_receipt(ranked))
            if not ranked:
                # Original native candidate indexes bind cloned t1 gate subsets
                # back to the paused t0 audit objects without new gate calls.
                indexes={id(c):i for i,c in enumerate(candidates)}
                self._prepared_t1=_PreparedT1Continuation(nominal=nominal,actual=actual_ms,
                    source_book=self._preflow[0],source_candidates=self._preflow[1],owned=owned,
                    diag=diag,flow=flow,flow_snaps=snaps,after_gate=[indexes[id(c)] for c in after_flow],
                    after_pressure=[indexes[id(c)] for c in after_pressure],pilot_active=pilot_active,
                    pilot_reasons={indexes[k]:v for k,v in reasons.items()},pilot_report=pilot,weak_report=weak,
                    report=report,live_scope=live,
                    candidate_observations=[{k:c[k] for k in ('v176_gate','v178_context') if k in c} for c in candidates])
                self._prepared_t1_sha=self._prepared_t1.output_digest()
                return report
            if ranked[0]['symbol'] not in priority:
                report.update(status='HOLD_T1_FINAL_PRIORITY_CHANGED');return report
            if live is not None:
                # Both actual ST control transfer and all prior native gates
                # were verified. One original native rank loop consumes one
                # owned book; the second funded cap is after the first
                # actual clone-local native reservation, never independent.
                try:
                    selected,rejects,batch_receipts=_run_owned_t1_native_batch(self,owned,final,flow,depth_receipts,funding_receipts,actual_ms,diag,native_snapshots=snaps)
                except _NativePrimaryDepthBatchHold as exc:
                    report.update(status='HOLD_T1_NATIVE_PRIMARY_FINAL_DEPTH',native_primary_depth_rejection=exc.receipt);return report
                except (ValueError,TypeError,RuntimeError,KeyError,ArithmeticError):
                    report.update(status='HOLD_T1_NATIVE_SEQUENTIAL_SCOPE_OR_CREATION_UNKNOWN');return report
                indexes={id(c):i for i,c in enumerate(candidates)}
                fields=('contracts','portfolio_reserved_risk_usd','v168_net_tp_usd','v168_net_rr_usd','v168_leverage','v168_reserved_margin_usd')
                report.update(status='DETACHED_NATIVE_SEQUENTIAL_RESERVATION_ONLY',
                    native_funded_check={'sizing':{k:selected[0]['sizing'].get(k) for k in fields} if selected else None},
                    detached_selected_count=len(selected),detached_selected_receipt=native_rank_receipt(selected),
                    sequential_receipts=batch_receipts,
                    unverified=['actual_exchange_fill','native_complete_parallel_pair','production_activation'])
                self._prepared_t1=_PreparedT1Continuation(nominal=nominal,actual=actual_ms,
                    source_book=self._preflow[0],source_candidates=self._preflow[1],owned=owned,
                    diag=diag,flow=flow,flow_snaps=snaps,after_gate=[indexes[id(c)] for c in after_flow],
                    after_pressure=[indexes[id(c)] for c in after_pressure],pilot_active=pilot_active,
                    pilot_reasons={indexes[k]:v for k,v in reasons.items()},pilot_report=pilot,weak_report=weak,
                    report=report,live_scope=live,
                    candidate_observations=[{k:c[k] for k in ('v176_gate','v178_context') if k in c} for c in candidates],
                    eligible_indexes=[indexes[id(c)] for c in final],selected_indexes=[indexes[id(c)] for c in selected],
                    final_rejections={indexes[k]:v for k,v in rejects.items()},candidate_snapshots=candidates,
                    batch_receipts=batch_receipts)
                self._prepared_t1_sha=self._prepared_t1.output_digest()
                return report
            # Offline single-candidate native funded/second-size boundary
            # diagnostic never creates a reservation or implies live output.
            pick=ranked[0];raw=depth_receipts[pick['symbol']]
            gate_token=None
            if live is not None:
                source=(funding_receipts or {}).get(pick['symbol'])
                if _native_funding_witness(pick,source,raw,nominal,actual_ms)['status']!='FUNDING_SOURCE_PARITY_ONLY':
                    report.update(status='HOLD_LIVE_T1_FUNDING_SOURCE_UNVERIFIED');return report
                if p.positions(owned):
                    report.update(status='HOLD_LIVE_T1_ACTIVE_PORTFOLIO_UNVERIFIED');return report
                gate_token=_LIVE_T1_GATE_SCOPE.set({'arm':live,'actual_ms':actual_ms,
                    'candidate_sha256':_identity_digest(pick),'book_sha256':_book_digest(owned),
                    'depth_sha256':_book_digest(raw),'funding_receipt':json.dumps(source,sort_keys=True,separators=(',',':'),allow_nan=False)})
            try:
                with _open_t1_funded_scope(owned,pick,nominal,actual_ms,live_scope=live) as (c1,b1,size_ok):
                    if not size_ok:
                        report.update(status='HOLD_T1_PORTFOLIO_OR_QUOTE_CLOCK_UNKNOWN');return report
                    if not _native_depth_flow_receipt_matches(raw,flow[pick['symbol']],pick['symbol'],actual_ms):
                        report.update(status='HOLD_T1_RECEIPT_FLOW_IDENTITY_CHANGED');return report
                    boundary=evaluate_native_creation_boundary_fixture(c1,b1,actual_ms,raw)
                    report['native_creation_boundary']=boundary['boundary']
                    funded=boundary['funded']
                    fields=('contracts','portfolio_reserved_risk_usd','v168_net_tp_usd','v168_net_rr_usd','v168_leverage','v168_reserved_margin_usd')
                    report['native_funded_check']={'status':'NATIVE_FUNDED_DIAGNOSTIC_NOT_ADMISSION' if funded else 'NATIVE_FUNDED_REJECTED',
                        'sizing':{k:funded.get(k) for k in fields} if funded else None,
                        'full_sizing_sha256':_book_digest(funded) if funded else None,
                        'native_final_rejection':boundary.get('rejections'),
                        'rejection_reason':c1.get('alpha_execution_reason')}
                    if live is not None:report.update(status='HOLD_LIVE_T1_NATIVE_CREATION_RELEASE')
            except (ValueError,TypeError,RuntimeError,KeyError):
                report.update(status='HOLD_T1_FUNDED_SCOPE_UNKNOWN')
            finally:
                if gate_token is not None:_LIVE_T1_GATE_SCOPE.reset(gate_token)
            if len(ranked)>1:report['unverified'].append('sequential_native_reservation')
            return report
        try:
            with _open_t1_target_siblings(eligible,nominal,actual_ms) as candidates:
                report['t1_ALT_sibling_count']=sum(c.get('primary_target_origin')=='ALTERNATIVE_BASE' for c in candidates)
                return filters(candidates,b,eligible)
        except ValueError:
            report.update(status='HOLD_T1_ALT_OR_TARGET_PROOF_UNAVAILABLE');return report

    def resume_prepared_t1(self,flow,actual_ms):
        from alfa_jit_pb_bridge import current_batch
        batch=current_batch()
        if batch is not None:
            return self._context.run(self._resume_pb_prepared_t1,flow,actual_ms,batch)
        return self._context.run(self._resume_prepared_t1,flow,actual_ms)

    def _resume_pb_prepared_t1(self,flow,actual_ms,batch):
        from alfa_jit_pb_bridge import bind_native_context
        if batch.capture is None or batch.capture.scope is not self._live_scope:
            raise ValueError('PB actual prepared source scope missing')
        with bind_native_context(batch):return self._resume_prepared_t1(flow,actual_ms)

    def _resume_prepared_t1(self,flow,actual_ms):
        if self._done or self._prepared_t1 is None:
            raise ValueError('No actual native prepared no-admit t1 result')
        packet=self._prepared_t1
        if (packet.actual!=actual_ms or packet.flow!=flow
            or packet.output_digest()!=self._prepared_t1_sha):
            raise ValueError('Prepared native t1 output, flow or decision clock changed')
        self._done=True
        owner_token=_PREPARED_T1_OWNER.set((packet,self._prepared_t1_sha))
        try:
            try:self._runner.send(packet)
            except StopIteration as done:
                self._state['updated_ts']=actual_ms
                from datetime import datetime,timezone
                import mexc_multi_scanner as sc
                self._state['updated_kyiv']=datetime.fromtimestamp(actual_ms/1000,tz=timezone.utc).astimezone(sc.KYIV_TZ).strftime("%d.%m.%Y %H:%M")
                return self._book,done.value,self._state
            raise RuntimeError('Prepared native t1 continuation unexpectedly yielded twice')
        finally:
            try:self._runner.close()
            finally:_PREPARED_T1_OWNER.reset(owner_token)

    def resume(self,flow):
        if self._live_scope is not None:raise ValueError('Live t1 cannot resume a nominal t0 fixed fixture')
        return self._context.run(self._resume,flow)

    def _resume(self,flow):
        if self._done:
            raise ValueError('Native primary stage already consumed')
        self._done=True
        now=self._checkpoint['nominal_ms']
        symbols={r.get('symbol') for r in self._state.get('instruments',())}
        try:
            if not _staged_fixture_allowed(now) or type(flow) is not dict or set(flow)!=symbols:
                raise ValueError('Native primary fixture needs exact complete flow roster')
            for snap in flow.values():
                if (type(snap) is not dict or type(snap.get('depth_ts')) is not int or type(snap.get('depth_received_ts')) is not int
                    or not 0<snap['depth_ts']<=snap['depth_received_ts']<=now):
                    raise ValueError('Native fixture depth clock unavailable or future')
            try:self._runner.send(deepcopy(flow))
            except StopIteration as done:
                return self._book,done.value,self._state
            raise RuntimeError('Native primary fixture unexpectedly yielded twice')
        finally:self._runner.close()

    def close(self):
        self._done=True
        self._context.run(self._runner.close)


@contextmanager
def open_primary_fixture(sc,book,state,inputs,transfers=(),*,fixture_transport,allow_new=True,t0_deals=None,_live_scope=None):
    """Actual native resumable primary stage, only at a known fixture clock.

    Caller must provide independently prepared control transfer inputs; this is
    not a production or live adapter. Active management/evidence/candidates
    run exactly once on a cloned book. No private observers or external writes.
    """
    import mexc_profit_v168 as p
    import alfa_decision_audit as da
    nominal=state.get('updated_ts')
    if _live_scope is None:
        transport_ok=(type(fixture_transport) is FrozenFixtureTransport and type(nominal) is int
            and nominal==time.time_ns()//1000000 and (state.get('health') or {}).get('source')=='WORKER_OR_LOCAL')
    else:
        from alfa_jit_live_adapter import _live_arm_allowed
        transport_ok=_live_arm_allowed(_live_scope,nominal) and fixture_transport is _live_scope.broker
    if (not transport_ok or not p._primary_budget_enabled() or p.independent_shadow._FEED.get() is not None
        or p.candidate_v2.enabled() or p.market_receipts.current() is not None
        or da._PRIVATE.get() is not None or _PRIMARY_FIXTURE_SCOPE.get() is not None):
        raise ValueError('Native primary staging is restricted to a private-observers-OFF frozen fixture')
    if {r.get('symbol') for r in state.get('instruments',())}!=set(p.universe.ACTIVE_SYMBOLS):
        raise ValueError('Native primary staged fixture requires the full active roster')
    b=deepcopy(book);x=deepcopy(state);raw=deepcopy(inputs);transfer_copy=deepcopy(transfers)
    context=copy_context()
    # Keep actual ALT proof/diagnostic context with the suspended primary
    # generator; other native controls must never inherit its scope.
    def driver():
        token=_PRIMARY_FIXTURE_SCOPE.set(nominal)
        live_token=_PRIMARY_LIVE_SCOPE.set(_live_scope)
        try:
            with p.alt_horizon.cycle(nominal,x['instruments'],p._primary_budget_enabled()):
                runner=p._update_core(sc,b,x,raw,transfer_copy,allow_new,(),{},staged_fixture=True)
                try:
                    supplied=yield next(runner)
                    try:runner.send(supplied)
                    except StopIteration as done:return done.value
                    raise RuntimeError('Native primary core yielded twice')
                finally:runner.close()
        finally:
            _PRIMARY_LIVE_SCOPE.reset(live_token)
            _PRIMARY_FIXTURE_SCOPE.reset(token)
    runner=driver()
    try:
        cp,preflow=context.run(next,runner)
        session=FixturePrimaryContinuation(runner,b,x,cp,context,preflow,fixture_transport,t0_deals,_live_scope)
        try:yield session
        finally:session.close()
    finally:context.run(runner.close)


_PARALLEL_FIXTURE_SCOPE=ContextVar('alfa_native_parallel_fixture_stage',default=None)


def _parallel_fixture_allowed(stage,root,state,inputs):
    if _PARALLEL_FIXTURE_SCOPE.get() is not stage or root is not stage.root or inputs is not stage.inputs:return False
    if stage.prepared_decision_ms is None:
        return state is stage.state and time.time_ns()//1000000==state.get('updated_ts')
    if state is not stage.prepared_state or state.get('updated_ts')!=stage.prepared_decision_ms:return False
    if stage.live_scope is None:return time.time_ns()//1000000==stage.prepared_decision_ms
    from alfa_jit_live_adapter import _live_arm_allowed
    return _live_arm_allowed(stage.live_scope,stage.state.get('updated_ts'))


class FixtureParallelContinuation:
    """Actual native control + primary continuation, owning detached fixtures.

    Only ST_M15_CONTROL runs before Depth: its native selector does not consume
    book depth. Other profiles retain original ordering and run once after full
    flow is available. A/B must still prove parity; no live clock proof.
    """
    def __init__(self,sc,root,state,inputs,deals,setup,plan,staged_control,transfers,
                 primary,legacy_ledger,allow_new,allow_new_primary,control_closures,live_scope=None,actual_t1=False):
        self.sc=sc;self.root=root;self.state=state;self.inputs=inputs;self.deals=deals
        self.setup=setup;self.plan=plan;self.control=staged_control;self.transfers=transfers;self.primary=primary
        self.legacy_ledger=legacy_ledger;self.allow_new=allow_new;self.allow_new_primary=allow_new_primary
        self.control_closures=control_closures;self.control_taken=False;self.primary_taken=False;self.done=False
        self.live_scope=live_scope;self.actual_t1=actual_t1 or live_scope is not None
        self.prepared_decision_ms=None;self.prepared_state=None

    def checkpoint(self):
        return {'stage':'NATIVE_CONTROL_PRIMARY_PRE_FLOW_FIXED_FIXTURE',
                'st_control_staged':self.control is not None,
                'st_control_clock':'ORDINARY_T1' if self.actual_t1 else 'FIXED_NOMINAL',
                'native_control_transfer_count':sum(source=='CONTROL_PAPER' for _,source in self.transfers),
                'new_control_closures':self.control_closures,
                'new_control_closure_status':'OBSERVED_FIXTURE' if self.control_closures else 'NOT_EVALUATED_NO_NEW_CLOSURE',
                'primary':self.primary.checkpoint(),'actual_decision_clock':'NOT_EVALUATED'}

    def complete_observations(self,sc,root,state,inputs,flow):
        import mexc_parallel_v164 as par
        if not _parallel_fixture_allowed(self,root,state,inputs):
            raise ValueError('Staged native parallel scope moved')
        base_keys=('regime','side','change','vol_ratio','oi','oi_delta_pct','funding')
        now=self.setup['now'] if self.prepared_decision_ms is None else self.prepared_decision_ms
        expected=set(self.setup['by_sym'])
        if type(flow) is not dict or set(flow)!=expected:
            raise ValueError('Staged native parallel needs complete active Flow roster')
        merged={}
        for sym,obs in self.setup['observations'].items():
            snap=par.fresh(flow[sym],now)
            non_depth={k:v for k,v in snap.items() if not k.startswith('depth_') and k not in ('best_bid','best_ask')}
            if self.prepared_decision_ms is None:
                same=non_depth=={k:v for k,v in obs.items() if k not in base_keys}
            else:same=_native_tape_fields(flow[sym])==self.deals[sym]
            if not same:raise ValueError('Native control deal/flow context changed after preflow')
            merged[sym]={**{k:obs[k] for k in base_keys},**snap}
        result={**self.setup,'observations':merged}
        if self.prepared_decision_ms is not None:
            result.update(now=now,by_sym={r['symbol']:r for r in state['instruments']})
        return result,self.plan

    def take_control(self):
        if self.control_taken or self.control is None:
            raise ValueError('Native ST control unavailable or already consumed')
        self.control_taken=True
        return self.control

    def take_primary(self,actual_transfers,flow):
        if self.primary_taken or actual_transfers!=self.transfers:
            raise ValueError('HOLD_T1_NATIVE_CONTROL_TRANSFERS_CHANGED_OR_REUSED')
        self.primary_taken=True
        if self.prepared_decision_ms is None:
            book,summary,state=self.primary.resume(flow);expected=self.state
        else:
            book,summary,state=self.primary.resume_prepared_t1(flow,self.prepared_decision_ms);expected=self.prepared_state
        if state!=expected:
            raise ValueError('Staged primary native state changed outside normal ordering')
        return book,summary

    def prepare_control_t1(self,flow,actual_ms):
        """Run the original ST control once at actual t1, before any primary reservation.

        This is an owned detached control result. The original parallel
        orchestrator consumes it at its usual slot; other profiles remain t1.
        Prior transfer mismatch is explicit HOLD, never a stale-primary decision.
        """
        import mexc_parallel_v164 as par
        import mexc_profit_v168 as p
        from datetime import datetime,timezone
        import mexc_multi_scanner as sc
        nominal=self.state['updated_ts']
        if (self.done or not self.actual_t1 or self.control is not None or self.prepared_decision_ms is not None
            or type(actual_ms) is not int or not nominal<actual_ms
            or actual_ms//60000!=nominal//60000):
            raise ValueError('Actual t1 control staging unavailable')
        if self.live_scope is None:
            if time.time_ns()//1000000!=actual_ms:raise ValueError('Actual control fixture clock moved')
        else:
            from alfa_jit_live_adapter import _live_arm_allowed
            if not _live_arm_allowed(self.live_scope,nominal):raise ValueError('Actual control live scope unavailable')
        self.prepared_decision_ms=actual_ms
        self.prepared_state=deepcopy(self.state);self.prepared_state['updated_ts']=actual_ms
        self.prepared_state['updated_kyiv']=datetime.fromtimestamp(actual_ms/1000,tz=timezone.utc).astimezone(sc.KYIV_TZ).strftime("%d.%m.%Y %H:%M")
        token=_PARALLEL_FIXTURE_SCOPE.set(self)
        try:
            setup,_=self.complete_observations(self.sc,self.root,self.prepared_state,self.inputs,flow)
        finally:_PARALLEL_FIXTURE_SCOPE.reset(token)
        books=setup['books']
        for profile,profile_allow,is_st,is_new in self.plan:
            if profile=='ST_M15_CONTROL':
                self.control=par._control_profile_cycle(self.sc,books.get(profile,{}),self.prepared_state,
                    self.inputs,flow,setup['observations'],setup['by_sym'],profile,profile_allow,is_st,is_new,
                    actual_ms,setup['budget'],setup['defaults'])
                break
        prospective={**books,'ST_M15_CONTROL':self.control[0]} if self.control is not None else books
        actual_transfers=p.transfer_rows(prospective,self.legacy_ledger)
        if actual_transfers!=self.transfers:
            return {'status':'HOLD_T1_NATIVE_CONTROL_TRANSFERS_CHANGED','actual_transfer_count':len(actual_transfers),
                    'prior_transfer_count':len(self.transfers)}
        self.primary._t1_control_proof=(self.live_scope,actual_ms,_book_digest(flow),
            _book_digest(actual_transfers),_book_digest(self.control) if self.control is not None else None)
        return {'status':'CONTROL_TRANSFER_EXACT','actual_transfer_count':len(actual_transfers)}

    def resume_prepared_t1(self,flow,actual_ms):
        """Finish actual full native parallel once for a prepared no-admit t1.

        Remaining independent profiles retain their original native
        candidate selection, slot order, active management and same-cycle
        close/admission flags. Only ST control and primary management were
        staged at the common t0; primary native gates already ran once.
        """
        import mexc_parallel_v164 as par
        import mexc_multi_scanner as sc
        from datetime import datetime,timezone
        if not self.actual_t1 or self.done or self.primary._prepared_t1 is None:
            raise ValueError('Native parallel distinct-clock no-admit result unavailable')
        packet=self.primary._prepared_t1
        if packet.actual!=actual_ms or packet.flow!=flow:
            raise ValueError('Native parallel prepared flow or clock changed')
        proof=self.primary._t1_control_proof
        if (type(proof) is not tuple or proof[:4]!=(self.live_scope,actual_ms,_book_digest(flow),_book_digest(self.transfers))
            or proof[4]!=(_book_digest(self.control) if self.control is not None else None)
            or self.prepared_decision_ms!=actual_ms):
            raise ValueError('HOLD_T1_CONTROL_PROOF_CHANGED')
        self.done=True
        token=_PARALLEL_FIXTURE_SCOPE.set(self)
        try:
            out=par.update(self.sc,self.root,self.prepared_state,self.inputs,deepcopy(flow),allow_new=self.allow_new,
                legacy_ledger=self.legacy_ledger,primary_profit=True,allow_new_primary=self.allow_new_primary,
                _staged_fixture=self)
            if not self.primary_taken or (self.control is not None and not self.control_taken) or any(r.get('mode')=='ERROR' for r in out['accounts'].values()):
                raise ValueError('Native prepared parallel t1 failed or skipped continuation')
            return self.root,out,self.prepared_state
        finally:_PARALLEL_FIXTURE_SCOPE.reset(token)

    def resume(self,flow):
        if self.actual_t1:raise ValueError('Distinct-clock t1 cannot replay nominal parallel lifecycle')
        import mexc_parallel_v164 as par
        if self.done:
            raise ValueError('Native parallel fixture already consumed')
        self.done=True
        token=_PARALLEL_FIXTURE_SCOPE.set(self)
        try:
            out=par.update(self.sc,self.root,self.state,self.inputs,deepcopy(flow),allow_new=self.allow_new,
                           legacy_ledger=self.legacy_ledger,primary_profit=True,allow_new_primary=self.allow_new_primary,
                           _staged_fixture=self)
            if not self.primary_taken or (self.control is not None and not self.control_taken) or any(r.get('mode')=='ERROR' for r in out['accounts'].values()):
                raise ValueError('Native staged parallel failed or skipped required continuation')
            return self.root,out,self.state
        finally:_PARALLEL_FIXTURE_SCOPE.reset(token)


def native_clock_sensitive_management(root):
    """Count all native profiles; distinct-clock primary management is sensitive."""
    from mexc_profit_v168 import PROFILE
    books=root.get('books',{})
    if type(books) is not dict:raise ValueError('Native parallel books malformed')
    active={}
    for profile,book in books.items():
        if type(book) is not dict:raise ValueError('Native parallel book malformed')
        count=0
        for key,value in book.items():
            if isinstance(key,str) and key.endswith('_active') and value:
                if type(value) is not dict:raise ValueError('Native active lifecycle malformed')
                count+=1
        if count:active[profile]=count
    # For distinct clocks ST_M15_CONTROL now stays on ordinary t1, alongside
    # the other controls. Only primary is clock-sensitive; all counts visible.
    sensitive={k:v for k,v in active.items() if k==PROFILE}
    return {'active_by_profile':active,'clock_sensitive_active':sensitive}


class OrdinaryManagementFallback:
    """Owned native fallback; never stage t0 or allocate JIT requests."""
    def __init__(self,sc,root,state,inputs,legacy,allow_new,allow_new_primary,activity,fixture_transport):
        self.sc=sc;self.root=deepcopy(root);self.state=deepcopy(state);self.inputs=deepcopy(inputs)
        self.legacy=deepcopy(legacy);self.allow_new=allow_new;self.allow_new_primary=allow_new_primary
        self.activity=deepcopy(activity);self.transport=fixture_transport;self.done=False

    def checkpoint(self):
        return {'stage':'ORDINARY_ACTIVE_MANAGEMENT_FALLBACK','native_management':deepcopy(self.activity),
                'jit_eligible':False,'actual_decision_clock':'ORDINARY_ONLY'}

    def resume_prepared_t1(self,flow,actual_ms):
        import mexc_parallel_v164 as par
        from datetime import datetime,timezone
        nominal=self.state['updated_ts']
        if (self.done or type(self.transport) is not FrozenFixtureTransport
            or type(actual_ms) is not int or not nominal<actual_ms
            or actual_ms!=time.time_ns()//1000000 or actual_ms//60000!=nominal//60000
            or type(flow) is not dict or set(flow)!={r.get('symbol') for r in self.state['instruments']}):
            raise ValueError('Ordinary fallback requires the actual detached native clock and complete flow')
        self.done=True
        self.state['updated_ts']=actual_ms
        self.state['updated_kyiv']=datetime.fromtimestamp(actual_ms/1000,tz=timezone.utc).astimezone(self.sc.KYIV_TZ).strftime("%d.%m.%Y %H:%M")
        # Original ordinary native _parallel_setup/profile update, once. No
        # earlier cancellation, reservation release, scope move, or timestamp rewrite.
        out=par.update(self.sc,self.root,self.state,self.inputs,deepcopy(flow),allow_new=self.allow_new,
            legacy_ledger=self.legacy,primary_profit=True,allow_new_primary=self.allow_new_primary)
        if any(v.get('mode')=='ERROR' for v in out['accounts'].values()):
            raise ValueError('Ordinary fallback native profile failed')
        return self.root,out,self.state


@contextmanager
def open_parallel_fixture(sc,root,state,inputs,deals,*,fixture_transport,
                          legacy_ledger=(),allow_new=True,allow_new_primary=None,_live_scope=None,actual_t1=False):
    """Shared native control stage + primary pre-flow, only fixed fixture.

    Transfer source is the exact staged ST_M15_CONTROL book plus legacy ledger.
    Do not call from runtime. No private captures, orders outside owned clones,
    or archive flush. Actual t1 and live source freshness remain unproven.
    """
    import mexc_parallel_v164 as par
    import mexc_profit_v168 as p
    import alfa_decision_audit as da
    now=state.get('updated_ts')
    if _live_scope is None:
        transport_ok=(type(fixture_transport) is FrozenFixtureTransport and type(now) is int
            and now==time.time_ns()//1000000 and (state.get('health') or {}).get('source')=='WORKER_OR_LOCAL')
    else:
        from alfa_jit_live_adapter import _live_arm_allowed
        transport_ok=_live_arm_allowed(_live_scope,now) and fixture_transport is _live_scope.broker
    if (not transport_ok or not p._primary_budget_enabled() or p.independent_shadow._FEED.get() is not None
        or p.candidate_v2.enabled() or p.market_receipts.current() is not None or da._PRIVATE.get() is not None
        or _PARALLEL_FIXTURE_SCOPE.get() is not None):
        raise ValueError('Native parallel staging requires frozen private-observers-OFF fixture')
    if (set(deals)!=set(p.universe.ACTIVE_SYMBOLS)
        or any(type(row) is not dict or any(k.startswith('depth_') or k in ('best_bid','best_ask') for k in row) for row in deals.values())):
        raise ValueError('Native parallel preflow must receive only complete existing deal snapshots')
    if type(actual_t1) is not bool:raise ValueError('Native two-clock mode invalid')
    activity=native_clock_sensitive_management(root)
    if (actual_t1 or _live_scope is not None) and activity['clock_sensitive_active']:
        # Live orchestration must stop before broker traffic; the ordinary
        # production scan remains untouched. Same-clock fixture is still valid.
        if _live_scope is not None:raise ValueError('HOLD_ORDINARY_ACTIVE_MANAGEMENT_REQUIRED')
        yield OrdinaryManagementFallback(sc,root,state,inputs,legacy_ledger,allow_new,allow_new_primary,activity,fixture_transport)
        return
    owned=deepcopy(root);x=deepcopy(state);raw=deepcopy(inputs);partial=deepcopy(deals);legacy=deepcopy(legacy_ledger)
    setup=par._parallel_setup(sc,owned,x,raw,partial)
    books=setup['books'];plan=list(par._profile_plan(books,allow_new))
    old_transfers=p.transfer_rows(books,legacy)
    staged_control=None
    for profile,profile_allow,is_st,is_new in plan:
        if profile=='ST_M15_CONTROL' and not actual_t1 and _live_scope is None:
            staged_control=par._control_profile_cycle(sc,books.get(profile,{}),x,raw,partial,
                setup['observations'],setup['by_sym'],profile,profile_allow,is_st,is_new,now,setup['budget'],setup['defaults'])
            break
    staged_books={**books,'ST_M15_CONTROL':staged_control[0]} if staged_control is not None else books
    transfers=p.transfer_rows(staged_books,legacy)
    def close_id(h):
        return (h.get('symbol'),h.get('trade_id') or h.get('signal_id'),h.get('closed_ts'))
    before={close_id(h) for h,source in old_transfers if source=='CONTROL_PAPER'}
    closures=sum(close_id(h) not in before for h,source in transfers if source=='CONTROL_PAPER')
    primary_allow=allow_new if allow_new_primary is None else bool(allow_new_primary)
    import os
    v168_on=primary_allow and os.getenv('BZU_V168_PAPER','true').lower() in ('true','1','yes')
    with open_primary_fixture(sc,books.get(p.PROFILE,{}),x,raw,transfers,
                              fixture_transport=fixture_transport,allow_new=v168_on,t0_deals=partial,_live_scope=_live_scope) as primary:
        session=FixtureParallelContinuation(sc,owned,x,raw,partial,setup,plan,staged_control,deepcopy(transfers),
                    primary,legacy,allow_new,allow_new_primary,closures,_live_scope,actual_t1)
        yield session


_T1_SIZE_SCOPE=ContextVar('alfa_native_t1_size_fixture',default=None)
def _identity_digest(c):
    # Entire frozen native candidate. Only known native final output fields may
    # change during leverage trials; all decision inputs/metadata stay exact.
    return hashlib.sha256(json.dumps({k:v for k,v in c.items() if k not in ('alpha_execution_reason','primary_depth_admission')},sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _book_digest(book):
    return hashlib.sha256(json.dumps(book,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _t1_sizing_allowed(book,decision_ms,candidate):
    scope=_T1_SIZE_SCOPE.get()
    try:
        return bool(scope and id(book)==scope['book_id'] and book.get('_v168_asof')==scope['nominal_ms']
                    and type(decision_ms) is int and decision_ms==scope['actual_ms'] and _t1_clock_allowed(scope,decision_ms)
                    and scope['size_clock_known'] and _book_digest(book)==scope['book_sha256']
                    and _identity_digest(candidate)==scope['candidate_sha256'])
    except (ValueError,TypeError,OverflowError):return False


@contextmanager
def _open_t1_target_siblings(candidates,nominal,actual_ms):
    """Reissue only actual live-verified t0 ALT BASE proof sources at t1."""
    import alfa_primary_alt_horizon as h
    owned=deepcopy(candidates);sources=[];ready={}
    for original,c in zip(candidates,owned):
        if c.get('primary_target_frozen')!=[c.get(k) for k in h.FIELDS]:
            raise ValueError('Native t1 frozen target identity changed')
        origin=c.get('primary_target_origin')
        if origin=='ALTERNATIVE_BASE':
            if not h.live_verified(original) or original[h.PROOF]['asof_ms']!=nominal:
                raise ValueError('Native t0 ALT proof not live verified')
            proof=deepcopy(original[h.PROOF]);sym=c['symbol'];clock=proof['input_ready_ms']
            if sym in ready and ready[sym]!=clock:raise ValueError('ALT input clock mismatch')
            ready[sym]=clock;sources.append((c,proof))
            c.pop(h.PROOF,None);c.pop(h.DIGEST,None)
        elif origin in ('NATIVE_BASE','NATIVE_DETECTOR'):
            if h.PROOF in c or h.DIGEST in c:raise ValueError('Unexpected ALT proof on native target')
        else:raise ValueError('Native t1 target origin unavailable')
    rows=[{'symbol':sym,h.READY:stamp} for sym,stamp in ready.items()]
    with h.cycle(actual_ms,rows,bool(sources)):
        for c,proof in sources:
            h.issue(c,proof['closed_m15'],proof['closed_h1'],actual_ms,proof['source'])
            if (not h.live_verified(c) or c[h.PROOF]['source']!=proof['source']
                or c[h.PROOF]['frozen']!=proof['frozen']):
                raise ValueError('Native sibling t1 proof not causally reissued')
        yield owned


_LIVE_T1_GATE_SCOPE=ContextVar('alfa_native_live_t1_gate_scope',default=None)


def _t1_clock_allowed(scope,actual_ms):
    now=time.time_ns()//1000000
    live=scope.get('live_scope')
    if live is None:return actual_ms==now
    from alfa_jit_live_adapter import _live_arm_allowed
    return (_live_arm_allowed(live,scope['nominal_ms']) and
        0<=now-actual_ms<=2000 and now//60000==actual_ms//60000)


@contextmanager
def _open_t1_funded_scope(book,candidate,nominal,actual_ms,*,live_scope=None):
    """Native funded check on owned candidate whose t1 target scope is live.

    A real sealed-arm diagnostic may only use its actual downstream gate
    receipt and a flat primary portfolio invariant at both captured clocks.
    This is not a production lifecycle, executable-volume or order release.
    """
    import mexc_profit_v168 as p
    import alfa_primary_alt_horizon as h
    if _T1_SIZE_SCOPE.get() is not None:raise ValueError('Nested native t1 funded scope')
    if candidate.get('primary_target_frozen')!=[candidate.get(k) for k in h.FIELDS]:
        raise ValueError('Native t1 target geometry changed')
    if candidate.get('primary_target_origin')=='ALTERNATIVE_BASE' and not h.live_verified(candidate):
        raise ValueError('Native t1 ALT proof unavailable')
    c=deepcopy(candidate);b=deepcopy(book)
    quote=c.get('quote_ts');known=c.get('signal_known_ts')
    common=(type(quote) is int and type(known) is int and 0<quote<=nominal and actual_ms-quote<=60000
        and 0<known<=nominal and not p.is_quiet_hours(nominal) and not p.is_quiet_hours(actual_ms) and not p.positions(b))
    if live_scope is None:
        size_ok=common and not b.get('v168_probes') and not (b.get('v178_pairs') or {}).get('active')
    else:
        gate=_LIVE_T1_GATE_SCOPE.get()
        size_ok=bool(common and gate and gate['arm'] is live_scope and gate['actual_ms']==actual_ms
            and gate['candidate_sha256']==_identity_digest(candidate) and gate['book_sha256']==_book_digest(book)
            and p.reservations(b,nominal)==p.reservations(b,actual_ms)
            and p.risk_slots(b,nominal)==p.risk_slots(b,actual_ms))
    token=_T1_SIZE_SCOPE.set({'book_id':id(b),'nominal_ms':nominal,'actual_ms':actual_ms,
        'candidate_sha256':_identity_digest(c),'book_sha256':_book_digest(b),'size_clock_known':size_ok,'live_scope':live_scope})
    try:yield c,b,size_ok
    finally:_T1_SIZE_SCOPE.reset(token)


@contextmanager
def open_t1_size_fixture(book,candidate,actual_ms,*,fixture_transport):
    """Sibling t1 ALT proof and native funded sizing only on detached fixture."""
    import mexc_profit_v168 as p
    import alfa_primary_alt_horizon as h
    nominal=book.get('_v168_asof')
    if (type(fixture_transport) is not FrozenFixtureTransport or type(nominal) is not int
        or type(actual_ms) is not int or actual_ms!=time.time_ns()//1000000
        or not nominal<actual_ms or actual_ms//60000!=nominal//60000 or _T1_SIZE_SCOPE.get() is not None
        or not p._primary_budget_enabled() or p.candidate_v2.enabled()
        or p.market_receipts.current() is not None or p.independent_shadow._FEED.get() is not None):
        raise ValueError('Native t1 proof/sizing fixture clock or scope unavailable')
    with _open_t1_target_siblings([candidate],nominal,actual_ms) as rows:
        with _open_t1_funded_scope(book,rows[0],nominal,actual_ms) as (c,b,size_ok):
            receipt={'status':'T1_SIBLING_PROOF_AND_NATIVE_SIZE_ONLY_HOLD_FULL_GATES',
                     'management_asof_ms':nominal,'decision_asof_ms':actual_ms,
                     'native_admission':None,'t1_sizing_clock_known':size_ok,
                     't0_ALT_proof_sha256':candidate.get(h.DIGEST),'t1_ALT_proof_sha256':c.get(h.DIGEST),
                     'unverified':['actual_funding_boundary','native_V171_and_final_rank','complete_native_flow_BTC_pilot_recheck',
                                   'actual_final_creation_clock','active_management_at_distinct_clocks']}
            yield c,b,receipt


class _NativePrimaryDepthBatchHold(ValueError):
    def __init__(self,receipt):
        super().__init__('Native primary Depth final gate held detached batch')
        self.receipt=deepcopy(receipt)


_T1_BATCH_SCOPE=ContextVar('alfa_owned_t1_native_batch',default=None)
_T1_MECHANICS_SCOPE=ContextVar('alfa_native_t1_financial_mechanics_fixture',default=None)


def _native_t1_batch_allowed(batch,book,eligible,now):
    try:
        return (type(batch) is _OwnedT1NativeBatch and _T1_BATCH_SCOPE.get() is batch
            and id(book)==batch.book_id and now==batch.actual_ms
            and _book_digest(book)==batch.expected_book
            and _book_digest([_identity_digest(c) for c in eligible])==batch.pool_digest)
    except (ValueError,TypeError,OverflowError):return False


class _OwnedT1NativeBatch:
    """Actual shared native rank loop, on one owned detached primary book.

    Never a caller-supplied callback, order API, persistent account or fixture
    approval. A fresh broker-backed parent and all prior native gates are
    required; the native loop itself recomputes remaining cap after each
    actual clone-local reservation.
    """
    def __init__(self,session,book,eligible,flow,depths,funds,actual_ms,native_snapshots):
        import mexc_profit_v168 as p
        from alfa_jit_live_adapter import _live_arm_allowed,_bind_live_receipts
        nominal=session._checkpoint['nominal_ms'];live=session._live_scope
        proof=session._t1_control_proof
        mechanical=(type(session) is _FinancialMechanicsSession and _T1_MECHANICS_SCOPE.get() is session)
        if mechanical:
            allowed=(type(session.transport) is FrozenFixtureTransport and live is None
                and actual_ms==time.time_ns()//1000000 and proof==('MECHANICS_ONLY',actual_ms,_book_digest(flow)))
        else:
            allowed=(type(session) is FixturePrimaryContinuation and live is not None
                and _live_arm_allowed(live,nominal) and _bind_live_receipts(live,depths,funds,actual_ms)
                and type(proof) is tuple and proof[:3]==(live,actual_ms,_book_digest(flow)))
        if (not allowed or p.positions(book) or book.get('_v168_asof')!=nominal
            or not eligible or p.adaptive.enabled()):
            raise ValueError('Owned native batch control, portfolio or source unavailable')
        self.mechanical=mechanical;self.session=session
        self.live=live;self.nominal=nominal;self.actual_ms=actual_ms;self.book_id=id(book)
        self.priority=frozenset(session._checkpoint['priority_symbols'])
        self.pool_digest=_book_digest([_identity_digest(c) for c in eligible])
        self.identity={id(c):_identity_digest(c) for c in eligible}
        self.depths=deepcopy(depths);self.funds=deepcopy(funds);self.flow=deepcopy(flow)
        if type(native_snapshots) is not dict or set(native_snapshots)!=set(flow):raise ValueError('Owned native depth roster changed')
        self.native_snapshots=deepcopy(native_snapshots)
        self.expected_book=_book_digest(book);self.active={};self.attempt=None;self.receipts=[]
        self.placement_proof=None

    def begin(self,book,pick,cap,now):
        import mexc_profit_v168 as p
        import alfa_jit_depth_off as depth
        if (_T1_BATCH_SCOPE.get() is not self or _T1_SIZE_SCOPE.get() is not None
            or self.attempt is not None or id(book)!=self.book_id or now!=self.actual_ms
            or _book_digest(book)!=self.expected_book or cap!=p.budget(book)
            or self.identity.get(id(pick))!=_identity_digest(pick)):
            raise ValueError('Owned native batch candidate or budget changed')
        sym=pick['symbol'];wall=time.time_ns()//1000000;raw=self.depths.get(sym);fund=self.funds.get(sym)
        if (sym not in self.priority or len(self.active)>=MAX_PRIORITY
            or not _t1_clock_allowed({'live_scope':self.live,'nominal_ms':self.nominal},now)
            or _native_funding_witness(pick,fund,raw,self.nominal,wall)['status']!='FUNDING_SOURCE_PARITY_ONLY'
            or not _native_depth_flow_receipt_matches(raw,self.flow.get(sym),sym,now)
            or type(pick.get('quote_ts')) is not int or not 0<pick['quote_ts']<=self.nominal
            or wall-pick['quote_ts']>60000 or type(pick.get('signal_known_ts')) is not int
            or not 0<pick['signal_known_ts']<=self.nominal):
            raise ValueError('Owned native batch candidate source or final priority unavailable')
        # Do not duplicate the final age gate before sizing. PR99 owns the
        # actual checked wall timestamp at the native creation boundary.
        active={a['symbol']:_book_digest(a) for a in p.positions(book)}
        if active!=self.active:raise ValueError('Owned native batch prior reservation changed')
        self.attempt={'symbol':sym,'cap_before':deepcopy(cap),
            'reservations_before':p.reservations(book,now),'slots_before':p.risk_slots(book,now,cap),
            'active_before':deepcopy(active),'boundary':None}
        return _T1_SIZE_SCOPE.set({'book_id':id(book),'nominal_ms':self.nominal,'actual_ms':now,
            'candidate_sha256':_identity_digest(pick),'book_sha256':_book_digest(book),
            'size_clock_known':True,'live_scope':self.live,'batch':self})

    def place(self,sc,book,pick,k,cap,now,funded,native_snapshot):
        if (_T1_BATCH_SCOPE.get() is not self or self.attempt is None or self.attempt['symbol']!=pick['symbol']
            or id(book)!=self.book_id or now!=self.actual_ms or _T1_SIZE_SCOPE.get().get('batch') is not self
            or native_snapshot!=self.native_snapshots.get(pick.get('symbol'))):
            raise ValueError('Owned native placement scope unavailable')
        prior=_T1_SIZE_SCOPE.get()
        token=_T1_SIZE_SCOPE.set({**prior,'candidate_sha256':_identity_digest(pick),'book_sha256':_book_digest(book)})
        scope={'book_id':id(book),'candidate_id':id(pick),'cap':deepcopy(cap),'cap_sha256':_book_digest(cap),
            'depth_receipt':json.dumps(self.depths[pick['symbol']],sort_keys=True,separators=(',',':'),allow_nan=False),
            'funding_receipt':json.dumps(self.funds[pick['symbol']],sort_keys=True,separators=(',',':'),allow_nan=False),
            'funded_sha256':_book_digest(funded),'boundary':None,'batch':self}
        create=_T1_CREATION_SCOPE.set(scope)
        try:
            from alfa_jit_pb_bridge import final_source_lock
            with final_source_lock(pick['symbol'],self.depths[pick['symbol']]):
                sc._advance_single_slot(k,sc._slot_group(pick['cluster']),{'instruments':[pick]},book,
                    now_ms=now,budget=cap,primary_depth_required=True,primary_depth_snapshot=native_snapshot,detached_t1=True)
            self.attempt['boundary']=deepcopy(scope['boundary'])
            native_receipt=pick.get('primary_depth_admission')
            if type(native_receipt) is dict and native_receipt.get('status')!='PASS':
                # Native actual final gate owns the rejection. No detached
                # fallback or second candidate after an unpaired result.
                raise _NativePrimaryDepthBatchHold(native_receipt)
            if not scope['boundary'] or scope['boundary']['status']!='DETACHED_NATIVE_WOULD_CREATE':
                # A native rejection is not a lost market order; full pair
                # evidence must hold rather than approve another candidate on stale source.
                raise ValueError('Owned native creation boundary unavailable')
        finally:
            _T1_CREATION_SCOPE.reset(create);_T1_SIZE_SCOPE.reset(token)

    def placement_allowed(self,book,candidate,actual_ms):
        import mexc_profit_v168 as p
        return bool(_T1_BATCH_SCOPE.get() is self and (not self.mechanical or _T1_MECHANICS_SCOPE.get() is self.session) and self.attempt is not None
            and id(book)==self.book_id and actual_ms==self.actual_ms
            and self.attempt['symbol']==candidate.get('symbol') and candidate.get('symbol') not in self.active
            and {a['symbol']:_book_digest(a) for a in p.positions(book)}==self.active
            and p.risk_slots(book,actual_ms)['free_slots']>0 and len(self.active)<MAX_PRIORITY)

    def end(self,token,book,pick):
        import mexc_profit_v168 as p
        try:
            after={a['symbol']:_book_digest(a) for a in p.positions(book)}
            if any(after.get(k)!=v for k,v in self.active.items()) or set(after)-set(self.active)-{pick['symbol']}:
                raise ValueError('Owned native batch changed prior active lifecycle')
            placed=pick['symbol'] in after and pick['symbol'] not in self.active
            boundary=self.attempt.get('boundary')
            if placed and (not boundary or boundary.get('status')!='DETACHED_NATIVE_WOULD_CREATE'):
                raise ValueError('Owned native reservation lacks actual insertion receipt')
            cap=p.budget(book);used,notional,margin=p.reservations(book,self.actual_ms)
            if used>cap['risk_usd']+1e-8 or notional>cap['notional_usd']+1e-8 or margin>cap['deposit_usdt']+1e-8:
                raise ValueError('Owned native sequential reservation cap exceeded')
            self.receipts.append({**self.attempt,'would_reserve':placed,'native_final_depth_receipt':deepcopy(pick.get('primary_depth_admission')),'reservations_after':(used,notional,margin),
                'slots_after':p.risk_slots(book,self.actual_ms,cap),'owned_book_sha256':_book_digest(book)})
            self.active=after;self.expected_book=_book_digest(book);self.attempt=None
        finally:_T1_SIZE_SCOPE.reset(token)


class _FinancialMechanicsSession:
    """Private synthetic unit fixture, not a native V171/market qualification."""
    def __init__(self,transport,nominal,actual,priority,flow):
        self.transport=transport;self._live_scope=None
        self._checkpoint={'nominal_ms':nominal,'priority_symbols':tuple(priority)}
        self._t1_control_proof=('MECHANICS_ONLY',actual,_book_digest(flow))


def run_t1_native_financial_mechanics_fixture(book,candidates,flow,depths,funds,actual_ms,*,fixture_transport,pb_sources=None):
    """Explicit network-free unit fixture of shared financial order mechanics.

    Does not assert native V171/rank source or actual market eligibility.
    No caller can route a live broker, production book or arbitrary fetcher
    through this test-only entrypoint; every result is an owned copy.
    """
    import mexc_profit_v168 as p
    import alfa_primary_alt_horizon as h
    nominal=book.get('_v168_asof')
    priority=tuple(dict.fromkeys(c['symbol'] for c in candidates))
    if (type(fixture_transport) is not FrozenFixtureTransport or _T1_MECHANICS_SCOPE.get() is not None
        or _T1_BATCH_SCOPE.get() is not None or _PRIMARY_LIVE_SCOPE.get() is not None
        or type(nominal) is not int or type(actual_ms) is not int or nominal>=actual_ms
        or actual_ms!=time.time_ns()//1000000 or actual_ms//60000!=nominal//60000
        or not 1<=len(priority)<=MAX_PRIORITY or set(depths)!=set(funds) or set(depths)!=set(flow) or set(depths)!=set(priority)
        or p.positions(book) or p.candidate_v2.enabled() or p.market_receipts.current() is not None
        or p.independent_shadow._FEED.get() is not None
        or any(c.get('primary_target_origin') not in ('NATIVE_BASE','NATIVE_DETECTOR')
            or c.get('primary_target_frozen')!=[c.get(k) for k in h.FIELDS] for c in candidates)):
        raise ValueError('Detached financial mechanics fixture scope unavailable')
    for source in (depths,funds):
        for sym,receipt in source.items():
            if (type(receipt) is not dict or receipt.get('redirected') is not False
                or type(receipt.get('attempts')) is not int or receipt['attempts']!=1
                or type(receipt.get('http_status')) is not int or receipt['http_status']!=200
                or receipt.get('payload')!=json.loads(fixture_transport._json.get(receipt.get('url'),'null'))):
                raise ValueError('Financial mechanics fixture raw source mismatch')
    if pb_sources is not None:
        from alfa_jit_pb_bridge import fixture_scope
        with fixture_scope(pb_sources,depths,candidates,priority,actual_ms,fixture_transport) as pb:
            mixed,receipts=pb.project(flow,depths)
            return _run_financial_mechanics_owned(book,candidates,mixed,receipts,funds,actual_ms,fixture_transport,nominal,priority)
    return _run_financial_mechanics_owned(book,candidates,flow,depths,funds,actual_ms,fixture_transport,nominal,priority)


def _run_financial_mechanics_owned(book,candidates,flow,depths,funds,actual_ms,fixture_transport,nominal,priority):
    owned=deepcopy(book);ranks=deepcopy(candidates)
    diag={c['symbol']:{'entry_routes':{}} for c in ranks}
    session=_FinancialMechanicsSession(fixture_transport,nominal,actual_ms,priority,flow)
    token=_T1_MECHANICS_SCOPE.set(session)
    try:
        selected,rejected,receipts=_run_owned_t1_native_batch(session,owned,ranks,flow,depths,funds,actual_ms,diag)
        return {'status':'SYNTHETIC_FINANCIAL_MECHANICS_ONLY','book':owned,
            'selected':[deepcopy(c) for c in selected],'receipts':receipts,'rejections':list(rejected.values()),
            'native_admission':None,'actual_market_eligibility':'NOT_EVALUATED'}
    finally:_T1_MECHANICS_SCOPE.reset(token)


def _run_owned_t1_native_batch(session,book,eligible,flow,depths,funds,actual_ms,diag,*,native_snapshots=None):
    import mexc_profit_v168 as p
    import mexc_multi_scanner as sc
    if _T1_BATCH_SCOPE.get() is not None:raise ValueError('Nested owned native batch')
    if native_snapshots is None:
        if type(session) is not _FinancialMechanicsSession:raise ValueError('Native t1 final snapshot missing')
        native_snapshots={sym:p.flow_fresh(snap,actual_ms) for sym,snap in flow.items()}
    batch=_OwnedT1NativeBatch(session,book,eligible,flow,depths,funds,actual_ms,native_snapshots)
    rejects={};token=_T1_BATCH_SCOPE.set(batch)
    try:
        selected=p.admit_ranked(sc,book,eligible,actual_ms,diag,{},None,rejects,
            primary_depth_required=True,primary_depth_snapshots=native_snapshots,_detached_t1_batch=batch)
        return selected,rejects,deepcopy(batch.receipts)
    finally:_T1_BATCH_SCOPE.reset(token)


_T1_CREATION_SCOPE=ContextVar('alfa_native_t1_creation_fixture',default=None)


def _t1_creation_size_allowed(book,candidate,cap,actual_ms):
    scope=_T1_CREATION_SCOPE.get()
    try:
        return bool(scope and id(book)==scope['book_id'] and id(candidate)==scope['candidate_id']
            and _book_digest(cap)==scope['cap_sha256'] and _t1_sizing_allowed(book,actual_ms,candidate))
    except (ValueError,TypeError,OverflowError):return False


def _t1_creation_entry_allowed(book,state,cap,actual_ms,slot_key,group_name):
    import mexc_profit_v168 as p
    import mexc_multi_scanner as sc
    candidates=state.get('instruments',()) if type(state) is dict else ()
    return (len(candidates)==1 and type(candidates[0]) is dict
        and _t1_creation_size_allowed(book,candidates[0],cap,actual_ms)
        and slot_key==p.slot(candidates[0]['symbol']) and group_name==sc._slot_group(candidates[0]['cluster'])
        and not book.get(slot_key+'_active')
        and ((not p.positions(book) and not (_T1_CREATION_SCOPE.get() or {}).get('batch'))
             or (type((_T1_CREATION_SCOPE.get() or {}).get('batch')) is _OwnedT1NativeBatch
                 and _T1_CREATION_SCOPE.get()['batch'].placement_allowed(book,candidates[0],actual_ms))))


def _t1_creation_boundary(book,candidate,actual_ms,witness,native_snapshot):
    """Actual native insertion boundary, after its second size call.

    The current fixture-only scope cannot issue an order approval. A
    quote/depth receipt alone is not an authenticated funding, executable
    volume, full V171/rank or portfolio lifecycle release.
    """
    import alfa_jit_depth_off as depth
    scope=_T1_CREATION_SCOPE.get()
    if scope is None:raise ValueError('Missing detached native creation scope')
    report={'status':'HOLD_T1_CREATION_WITNESSES_UNKNOWN','native_admission':None,
        'native_second_size_matches':False,'depth_age_ms':None,'known_top_contracts':None,
        'planned_contracts':None,'placement_clock_ms':None,
        'unverified':['actual_funding_boundary','actual_mark_and_cost_witness',
            'full_live_native_V171_rank','actual_portfolio_lifecycle','actual_executable_volume']}
    scope['boundary']=report
    # Reuse the ordinary PR99 check's exact actual wall sample; no second
    # independent age gate or second time basis for detached creation.
    now=witness.get('checked_ms') if type(witness) is dict else None
    report['placement_clock_ms']=now
    report['native_primary_depth_gate']=deepcopy(witness)
    if (type(now) is not int or not _t1_clock_allowed(_T1_SIZE_SCOPE.get() or {},actual_ms) or not _t1_creation_size_allowed(book,candidate,scope['cap'],actual_ms)
        or _book_digest(candidate.get('sizing'))!=scope['funded_sha256']):
        report.update(status='HOLD_T1_NATIVE_RESIZE_OR_CLOCK_CHANGED');return False
    report['native_second_size_matches']=True
    frozen=json.loads(scope['depth_receipt'])
    try:
        sym=candidate['symbol']
        from alfa_jit_pb_bridge import is_pb,level_witness,SOURCE_KIND
        from alfa_primary_depth_gate import variant_id,VERSION,SOURCE
        if is_pb(frozen):
            if frozen.get('decision_ms')!=actual_ms:raise ValueError('PB receipt binding')
            stamp,bid,ask=level_witness(frozen,sym)
            expected_source=SOURCE_KIND
        else:
            if (frozen.get('url')!=depth.BASE+sym+'?limit=10' or frozen.get('redirected') is not False
                or type(frozen.get('attempts')) is not int or frozen['attempts']!=1
                or type(frozen.get('http_status')) is not int or frozen['http_status']!=200
                or frozen.get('decision_ms')!=actual_ms):
                raise ValueError('Receipt binding')
            stamp,bid,ask=depth._book(frozen['payload'],sym)
            expected_source=SOURCE
        receive=frozen.get('receive_ms')
        if (candidate.get('primary_depth_admission') is not witness
            or witness.get('version')!=VERSION or witness.get('status')!='PASS' or witness.get('source_kind')!=expected_source
            or witness.get('variant_sha256')!=variant_id(candidate) or witness.get('nominal_ms')!=actual_ms
            or witness.get('source_ts')!=stamp or witness.get('receive_ts')!=receive
            or not _native_depth_flow_receipt_matches(frozen,native_snapshot,sym,actual_ms)
            or not 0<stamp<=receive<=actual_ms<=now or witness.get('age_ms')!=now-stamp):
            report.update(status='HOLD_T1_NATIVE_DEPTH_WITNESS_MISMATCH');return False
        # This is a projection of the existing native receipt, not another
        # source-age decision. Native check alone established PASS <=2000.
        report['depth_age_ms']={'source_to_receive_ms':receive-stamp,'receive_to_decision_ms':now-receive,
            'source_to_decision_ms':witness['age_ms'],'fresh':witness['status']=='PASS'}
        if scope.get('funding_receipt') is not None:
            funding=_native_funding_witness(candidate,json.loads(scope['funding_receipt']),frozen,_T1_SIZE_SCOPE.get()['nominal_ms'],now)
            report['funding_source_check']=funding
            if funding['status']!='FUNDING_SOURCE_PARITY_ONLY':
                report.update(status='HOLD_T1_CREATION_FUNDING_SOURCE_CHANGED');return False
        if (bid[0],ask[0])!=(depth._num(candidate['bid']),depth._num(candidate['ask'])):
            report.update(status='HOLD_T1_CREATION_BBO_REBUILD_REQUIRED');return False
        quantity=ask[1] if candidate['side']==1 else bid[1]
        planned=depth._num(candidate['sizing']['contracts'])
        report.update(known_top_contracts=float(quantity),planned_contracts=float(planned))
        if candidate.get('order_type')=='MARKET' and quantity<planned:
            report.update(status='HOLD_T1_CREATION_INSUFFICIENT_KNOWN_TOP_VOLUME');return False
    except (ValueError,TypeError,KeyError,ArithmeticError):
        report.update(status='HOLD_T1_CREATION_INVALID_DEPTH_OR_QUANTITY');return False
    # Valid visible quantity is not an executed fill. Only the sealed real
    # native rank/portfolio batch can reserve on its owned detached book.
    batch=scope.get('batch')
    if (type(batch) is _OwnedT1NativeBatch and batch.placement_allowed(book,candidate,actual_ms)
        and scope.get('funding_receipt') is not None):
        report.update(status='DETACHED_NATIVE_WOULD_CREATE',
            unverified=(['synthetic_financial_mechanics_no_native_market_qualification','actual_exchange_fill','production_activation'] if batch.mechanical else ['actual_exchange_fill','production_activation']))
        return True
    # Standalone offline fixture never grants even a clone admission.
    return False


def evaluate_native_creation_boundary_fixture(candidate,book,actual_ms,depth_receipt):
    """Use the exact shared final gate then the native scanner insertion path.

    Requires already-owned t1 fixture scope, clone-local only. Rebind the
    immutable full candidate/book digest after the known native CatA update
    before the scanner's second sizing. Never bypass the native boundary or
    release an order from this incomplete fixture witness.
    """
    import mexc_profit_v168 as p
    import mexc_multi_scanner as sc
    if (_T1_CREATION_SCOPE.get() is not None or not _t1_sizing_allowed(book,actual_ms,candidate)
        or p.positions(book)):
        raise ValueError('Missing exact detached t1 financial scope')
    frozen=json.dumps(depth_receipt,sort_keys=True,separators=(',',':'),allow_nan=False)
    live=_T1_SIZE_SCOPE.get().get('live_scope');gate=_LIVE_T1_GATE_SCOPE.get()
    if live is not None and (not gate or gate['arm'] is not live or gate['depth_sha256']!=_book_digest(depth_receipt)):
        raise ValueError('Live native boundary source receipt mismatch')
    diag={candidate['symbol']:{'entry_routes':{}}};rejects={}
    funded=p._native_funded_admission_check(candidate,book,None,actual_ms,diag,rejects,decision_asof_ms=actual_ms)
    if funded is None:
        return {'status':'HOLD_T1_NATIVE_FUNDED_REJECT','native_admission':None,'funded':None,
            'rejections':list(rejects.values()),'boundary':None}
    cap=p.budget(book)
    size_scope=_T1_SIZE_SCOPE.get()
    token=_T1_SIZE_SCOPE.set({**size_scope,'candidate_sha256':_identity_digest(candidate),'book_sha256':_book_digest(book)})
    scope={'book_id':id(book),'candidate_id':id(candidate),'cap':deepcopy(cap),'cap_sha256':_book_digest(cap),
        'depth_receipt':frozen,'funded_sha256':_book_digest(funded),'boundary':None,
        'funding_receipt':gate['funding_receipt'] if live is not None else None}
    create_token=_T1_CREATION_SCOPE.set(scope)
    try:
        from alfa_jit_pb_bridge import is_pb,projection_for,final_source_lock
        native_snapshot=(projection_for(depth_receipt,candidate['symbol']) if is_pb(depth_receipt)
            else __import__('mexc_microstructure_v164').parse_depth(depth_receipt['payload'],depth_receipt['receive_ms']))
        with final_source_lock(candidate['symbol'],depth_receipt):
            result=sc._advance_single_slot(p.slot(candidate['symbol']),sc._slot_group(candidate['cluster']),
                {'instruments':[candidate]},book,now_ms=actual_ms,budget=cap,primary_depth_required=True,
                primary_depth_snapshot=native_snapshot,detached_t1=True)
        if p.positions(book) or result.get('occupied'):
            raise RuntimeError('Detached t1 incomplete witness created native reservation')
        return {'status':'HOLD_T1_NATIVE_CREATION_BOUNDARY','native_admission':None,'funded':deepcopy(funded),
            'boundary':deepcopy(scope['boundary']),'native_result':result.get('status','NO_NATIVE_CANDIDATE')}
    finally:
        _T1_CREATION_SCOPE.reset(create_token)
        _T1_SIZE_SCOPE.reset(token)
