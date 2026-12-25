"""One detached A after verified ordinary provider push; never a B epoch or writer."""
from __future__ import annotations
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
import json,re,sys,time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
import alfa_shared_off_scope as scope

VERSION='ALFA_SHARED_OFF_PUBLIC_V1'
ARMS=('H1_M15','PR102','V171')
STATES=frozenset(('OBSERVED','NO_ELIGIBLE_SOURCE','UNKNOWN','NOT_EVALUATED'))
COUNTERS=frozenset(('actual_h1_missing_observations','actual_m15_missing_observations',
    'matched_unique_variants','budget_or_fixed_cap_not_evaluated','conditional_h1','conditional_m15',
    'source_match_events','source_discrepancy_events','native_cache_match_events',
    'native_context_match_events','native_gate_result_match_events','targeted_native_gate_observations',
    'known_unique_events_lower_bound','sampled_unique_events','source_compared_unique_events','unknown_sample_events',
    'identity_unknown_observations','capture_unknown_observations','proposal_matches','proposal_unknown','proposal_candidates',
    'conditional_structural_only','full_native_finance_unknown','conditional_funded_preview_count','conditional_funded_count','conditional_funded_rejected_count',
    'known_source_evaluations','unknown_source_evaluations','native_targets','native_reference_size_pass','native_reference_size_rejected',
    'native_v171_gate_pass','native_v171_gate_rejected','native_final_pool','native_alt_horizon_unknown','native_economic_rejection','native_structure_rejection','native_other_unknown',
    'conditional_cat_a_pass_count','conditional_floor_pass_count','final_depth_unknown_count'))
MAX_COUNT=1000000

def _count(v):return type(v) is int and 0<=v<=MAX_COUNT

def arm(status='UNKNOWN',counts=None):
    return {'status':status if status in STATES else 'UNKNOWN','counts':{k:v for k,v in (counts or {}).items() if k in COUNTERS and _count(v)},
        'execution_evaluated':False,'terminal_evaluated':False,'financial_admission_evaluated':False}

def validate_public(r,actual,prior,scope_sha):
    if (type(r) is not dict or set(r)!={'version','status','actual_runtime_sha','prior_runtime_sha','scope_sha256','source_frame_sha256',
        'a_receipt_sha256','actual_order_count','a_exact_native_parity','arms','combined_status','child_elapsed_ms','production_activation','b_continuity_changed',
        'new_orders','market_gets','terminal_pairs_counted'} or r['version']!=VERSION or r['status']!='OBSERVED_DETACHED_A_PARITY'
        or r['actual_runtime_sha']!=actual or r['prior_runtime_sha']!=prior or r['scope_sha256']!=scope_sha
        or not scope.hash64(r['source_frame_sha256']) or not scope.hash64(r['a_receipt_sha256'])
        or r['a_exact_native_parity'] is not True or not _count(r['actual_order_count']) or r['actual_order_count']>7
        or r['combined_status']!='UNKNOWN_NO_FULL_NATIVE_EQUIVALENCE' or type(r['child_elapsed_ms']) is not int or not 0<=r['child_elapsed_ms']<=5000
        or any(r[k] is not False for k in ('production_activation','b_continuity_changed'))
        or any(type(r[k]) is not int or r[k]!=0 for k in ('new_orders','market_gets','terminal_pairs_counted'))
        or type(r['arms']) is not dict or set(r['arms'])!=set(ARMS)):return False
    for a in r['arms'].values():
        if (type(a) is not dict or set(a)!={'status','counts','execution_evaluated','terminal_evaluated','financial_admission_evaluated'}
            or a['status'] not in STATES or type(a['counts']) is not dict or not set(a['counts'])<=COUNTERS
            or not all(_count(v) for v in a['counts'].values())
            or any(a[k] is not False for k in ('execution_evaluated','terminal_evaluated','financial_admission_evaluated'))):return False
    return True

def _blocked(*args,**kwargs):raise scope.Hold('SHARED_OFF_NETWORK_FORBIDDEN')

def _book(obj):
    import mexc_storage_v17181 as storage
    import mexc_profit_v168 as p
    return storage.unpack_memory(obj)['parallel_v164']['books'][p.PROFILE]

def exact_a_parity(frame,prior_book,actual_book,actual_state,a):
    import alfa_native_dna_ab_source as source
    import alfa_native_dna_ab_post_persist as replay
    import alfa_dna_native_replay_receipts as native
    da=actual_state['main_summary']['decision_audit'];baseline=da['native_dna_ab_receipts'];meta=da['native_dna_ab_source']
    if (a.get('depth_status')!='EXACT_ACTUAL_WALL_PROOF'
        or source.digest(a['summary']['decision_audit']['native_dna_ab_receipts'])!=meta['baseline_receipt_sha256']
        or source.digest(baseline)!=meta['baseline_receipt_sha256']
        or source.digest(a['summary']['primary_depth_final_gate'])!=source.digest(actual_state['main_summary']['primary_depth_final_gate'])):
        return None
    with patch.dict('os.environ',replay._allowed_env(frame),clear=True):
        observed=native.capture_native_placements(prior_book,actual_book,frame['asof_ts'])
    if observed.get('status')!='OBSERVED_NATIVE_PLACEMENTS' or observed!=a['placements']:return None
    normal=replay._persist_shape(deepcopy(a['book']))
    if source.digest({k:v for k,v in normal.items() if k!='last_summary'})!=source.digest({k:v for k,v in actual_book.items() if k!='last_summary'}):return None
    return observed

def evaluate_one(frame,prior_book,actual_book,actual_state,*,deadline_ns):
    import alfa_h1_opposing_zone_frame_off as h1
    import alfa_primary_alt_horizon as h
    from alfa_v171_existing_a_observer_off import ExistingAObserver
    import hashlib
    import mexc_profit_v168 as p
    import alfa_native_dna_ab_post_persist as native_replay
    from ops.alfa_shared_detector_origin_observer import Observer
    from ops import alfa_shared_detector_native_b as native_b
    alias=ROOT/'alfa_pr102_detector_origin_off.py'
    scope.need(hashlib.sha256(alias.read_bytes()).hexdigest()=='37a6b127ebbdcc6ad4b86e1fba87634d85e24b9fe3c26be57a8ef2f233d41463','SHARED_OFF_PR102_PIN')
    import alfa_pr102_detector_origin_off as proposal_module
    da=actual_state['main_summary']['decision_audit'];meta=da['native_dna_ab_source'];depth=actual_state['main_summary']['primary_depth_final_gate']
    obs=ExistingAObserver(meta['frame_sha256'],deadline_s=deadline_ns/1e9,max_events=3)
    origin=Observer(p,proposal_module,deadline_ns)
    bound=None;exact=False
    try:
        with patch('socket.socket',side_effect=_blocked),obs.observe_existing_a(),origin.observe_existing_a():
            a,bound=h1.capture_existing_a_once(frame,prior_book,depth,meta,deadline_ns=deadline_ns,source_steps=(h.H1,h.M15))
        parity=exact_a_parity(frame,prior_book,actual_book,actual_state,a)
        if parity is None:raise scope.Hold('SHARED_OFF_ACTUAL_A_PARITY')
        exact=True
        arms={k:arm('NOT_EVALUATED') for k in ARMS}
        if time.perf_counter_ns()<deadline_ns:
            out=h1.evaluate_existing_a_off(frame,prior_book,actual_book,actual_state,a,bound,deadline_ns=deadline_ns)
            bound=None
            counts={k:out[k] for k in ('actual_h1_missing_observations','actual_m15_missing_observations','matched_unique_variants','budget_or_fixed_cap_not_evaluated') if k in out}
            counts.update(conditional_h1=(out.get('counts') or {}).get('CONDITIONAL_H1_ZONE_PRICE_PATH_ONLY',0),
                          conditional_m15=(out.get('counts') or {}).get('CONDITIONAL_M15_ZONE_PRICE_PATH_ONLY',0))
            known=counts['conditional_h1']+counts['conditional_m15']+(out.get('counts') or {}).get('NO_TP_FIRST',0)
            counts['known_source_evaluations']=known
            counts['unknown_source_evaluations']=max(0,counts.get('matched_unique_variants',0)-known)
            status='NO_ELIGIBLE_SOURCE' if out.get('status')=='NO_ELIGIBLE_SOURCE' else 'OBSERVED' if out.get('status')=='OBSERVED_DETACHED_SOURCE_PARITY' and known>0 else 'UNKNOWN'
            arms['H1_M15']=arm(status,counts)
        # PR102 follows H1/M15. Exact source-owned additional contender
        # may receive one separate full native B on the same immutable prior.
        # Current-wall divergence is explicitly unknown (never execution).
        with patch.dict('os.environ',native_replay._allowed_env(frame),clear=True),patch('time.time',return_value=frame['asof_ts']/1000),patch('time.time_ns',return_value=frame['asof_ts']*1000000),patch('socket.socket',side_effect=_blocked):
            pr=origin.finish(exact_a_receipt_verified=True)
        sealed=origin.take_native_b()
        if sealed is not None:
            b=native_b.compare(frame,prior_book,a,depth,sealed,deadline_ns=deadline_ns)
            pr={**pr,**b}
        elif pr.get('status')=='OBSERVED':pr={**pr,'status':'UNKNOWN','full_native_finance_unknown':1}
        arms['PR102']=arm(pr.get('status','UNKNOWN'),pr)
        if time.perf_counter_ns()<deadline_ns:
            v=obs.finish(exact_a_receipt_verified=True)
            arms['V171']=arm('OBSERVED' if v.get('status')=='OBSERVED' else 'UNKNOWN',v)
        else:obs.finish(exact_a_receipt_verified=False)
        return parity,arms
    finally:
        if bound is not None:h1.discard_existing_a(bound)
        # Clear V171 local raw context even if native A or another arm fails.
        obs.discard();origin.discard()

def _count_actual_orders(placements):
    # Exact native placement receipt contains individual placements only,
    # counted once from actual A, never from any experimental arm.
    rows=placements.get('placements')
    if type(rows) is list and len(rows)<=1000:return len(rows)
    raise scope.Hold('SHARED_OFF_PLACEMENT_COUNT_UNKNOWN')

def replay(actual,prior,scope_sha):
    import alfa_native_dna_ab_source as source
    p=scope.spool()
    stored=json.loads(scope.read(p/scope.HS,8192));used=json.loads(scope.read(p/scope.USED,8192))
    scope.need(scope.sha(actual) and scope.sha(prior) and scope.hash64(scope_sha)
        and stored.get('scope_sha256')==scope_sha==scope.digest(stored['permit'])
        and stored['permit']['prior_runtime_sha']==prior and used=={'actual_runtime_sha':actual,'scope_sha256':scope_sha}
        and stored['permit']['expires_ms']>scope.clock(),'SHARED_OFF_CHILD_SCOPE')
    started=time.perf_counter_ns();deadline=started+5_000_000_000
    state=scope.git_json(actual,'multi_scanner_state.json',16*1024*1024)
    prior_state=scope.git_json(prior,'multi_scanner_state.json',16*1024*1024)
    from ops.alfa_persist_receipt import IDENT
    health=state.get('health') or {}
    scope.need(state.get('alfa_runtime')==prior_state.get('alfa_runtime')==IDENT and health.get('source')=='GITHUB_ACTIONS'
        and str(health.get('run_id'))==stored['run_id'] and str(health.get('run_attempt'))=='1','SHARED_OFF_CHILD_NATIVE_RUN_IDENTITY')
    scope.need(scope._held(state)==scope._held(prior_state)==stored['held_b_sha256'],'SHARED_OFF_CHILD_B_CHANGED')
    ab=state['main_summary']['decision_audit'];meta=ab['native_dna_ab_source']
    scope.need(meta['code_build_sha']==stored['permit']['build_sha'] and meta['prior_runtime_sha']==prior
        and meta['asof_ts']==state['updated_ts'],'SHARED_OFF_CHILD_SOURCE')
    prior_memory=scope.git_json(prior,'multi_scanner_memory.json',64*1024*1024)
    actual_memory=scope.git_json(actual,'multi_scanner_memory.json',64*1024*1024)
    scope.need(actual_memory.get('last_run_ts')==state['updated_ts'] and prior_memory.get('last_run_ts')==prior_state['updated_ts'],'SHARED_OFF_CHILD_NATIVE_MEMORY_IDENTITY')
    prior_book=_book(prior_memory);actual_book=_book(actual_memory)
    frame,reason=source.load_exact(p,meta,prior_book,ab['native_dna_ab_receipts'])
    scope.need(frame is not None and reason is None and time.perf_counter_ns()<deadline,'SHARED_OFF_CHILD_SOURCE')
    observed,arms=evaluate_one(frame,prior_book,actual_book,state,deadline_ns=deadline)
    scope.need(time.perf_counter_ns()<deadline,'SHARED_OFF_CHILD_TIMEOUT')
    out=dict(version=VERSION,status='OBSERVED_DETACHED_A_PARITY',actual_runtime_sha=actual,prior_runtime_sha=prior,
        scope_sha256=scope_sha,source_frame_sha256=meta['frame_sha256'],a_receipt_sha256=meta['baseline_receipt_sha256'],
        actual_order_count=_count_actual_orders(observed),a_exact_native_parity=True,arms=arms,
        combined_status='UNKNOWN_NO_FULL_NATIVE_EQUIVALENCE',child_elapsed_ms=(time.perf_counter_ns()-started)//1_000_000,
        production_activation=False,b_continuity_changed=False,new_orders=0,market_gets=0,terminal_pairs_counted=0)
    scope.need(validate_public(out,actual,prior,scope_sha),'SHARED_OFF_OUTPUT')
    return out

if __name__=='__main__':
    try:
        if len(sys.argv)!=4:raise scope.Hold('SHARED_OFF_ARGS')
        with patch('socket.socket',side_effect=_blocked):
            result=replay(*sys.argv[1:])
        print(json.dumps(result,allow_nan=False,separators=(',',':')))
    except Exception:
        # Parent never publishes unverified failure/result; no raw exception.
        raise SystemExit(2)
