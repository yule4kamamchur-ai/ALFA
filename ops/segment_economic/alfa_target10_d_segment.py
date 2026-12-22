"""Pure, default-OFF bridge for an independent new private Adaptive-D segment.
No I/O, secret, workflow, financial publication or writer. Verified envelopes are provided by a separate reader.
"""
from copy import deepcopy
from hashlib import sha256
import json, re

import alfa_target10_d_offline as D
import alfa_target10_shadow as ABC
import mexc_profit_v168 as engine

SPEC='ALFA_D_SEGMENT_READER_1'
SOURCE='ALFA_SAVED_FULL_NATIVE_INPUT'
OFFLINE='OFFLINE_REPLAY_ONLY'

def h(x):
    # Matches wall-clock independent #5 segment ID canonicalizer; scope is public-safe string/int fields.
    return sha256(json.dumps(x,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def digest(x): return isinstance(x,str) and re.fullmatch('[a-f0-9]{64}',x) is not None
def git(x): return isinstance(x,str) and re.fullmatch('[a-f0-9]{40}',x) is not None
def ms(x): return type(x) is int and 10**12<=x<10**13
def need(pred,reason):
    if not pred:raise ValueError(reason)
def identity_tools():
    # Use writer's single pure canonical encoder and typed Scope normalizer, never create a credential or invoke its workflow.
    from ops.segment_checkpoint.private_fence import Scope, h as writer_hash
    return Scope,writer_hash
def namespace(segment):
    need(digest(segment),'INVALID_SEGMENT')
    _,shared=identity_tools();return {arm:shared([segment,arm]) for arm in 'ABCD'}
def genesis(control,*,expected_control_sha256,offline=False):
    """Called only for a verified new SOURCE_ONLY genesis. Never use to recover or replace existing state."""
    need(offline is True,'OFF_BY_DEFAULT')
    need(digest(expected_control_sha256) and h(control)==expected_control_sha256,'CONTROL_NOT_BOUND')
    scope=control['new_segment_scope'];seg=control['new_segment_id'];ids=namespace(seg)
    Scope,shared=identity_tools()
    need(type(scope) is list and len(scope)==9,'UNBOUND_SEGMENT_SCOPE')
    try: fields=Scope(*scope).fields()
    except Exception:raise ValueError('UNBOUND_SEGMENT_SCOPE') from None
    need(fields[0]==1505167913 and fields==scope and shared(['ALFA-SHADOW-SEGMENT',fields])==seg,'UNBOUND_SEGMENT_SCOPE')
    need(digest(control.get('verified_writer_packet_sha256')) and git(control.get('writer_private_commit')),'MISSING_WRITER_BINDING')
    need(control.get('model_ids')==ids and len(set(ids.values()))==4,'UNBOUND_MODEL_IDS')
    need(control.get('opening_usdt')=={a:100 for a in 'ABCD'} and control.get('kind')=='SOURCE_ONLY_GENESIS','NOT_NEW_SEGMENT')
    need(ms(control.get('source_asof_ms')) and git(control.get('source_sha')) and digest(control.get('frozen_legacy_ref_sha256'))
         and control.get('inherit_positions') is False and control.get('inherit_labels') is False
         and control.get('legacy_gap')=='UNKNOWN_UNOBSERVED','FROZEN_LEGACY_REFERENCE_REQUIRED')
    return dict(schema=SPEC,mode=OFFLINE,segment=seg,models=ids,control_sha256=expected_control_sha256,
                genesis_source_sha=control['source_sha'],genesis_asof=control['source_asof_ms'],
                d_opening_usdt=100,ordinal=0,model_id=ids['D'],previous_anchor=None,
                initial_economic_asof=None,initial_gap_receipt=None,next_abc_sha256=None,ledger=D.new(),native_proxy_metrics_only=True,
                verified_closed_all_costs_usdt=None,promotion_evidence=False)
def from_writer(scope_fields,gen,observation,*,catalog,private_commit,expected_packet_sha256,expected_authority_sha256):
    """After first_writer.last_proof readback: no network, no old ledger or scanner lookup.
    Inputs are the exact JSON objects independently read at the attested writer commit.
    """
    Scope,shared=identity_tools()
    need(git(private_commit) and digest(expected_packet_sha256) and
         shared([private_commit,scope_fields,gen,observation,catalog])==expected_packet_sha256,'WRITER_PACKET_NOT_BOUND')
    need(type(scope_fields) is list and len(scope_fields)==9,'INVALID_WRITER_SCOPE')
    try:fields=Scope(*scope_fields).fields()
    except Exception:raise ValueError('INVALID_WRITER_SCOPE') from None
    need(fields[0]==1505167913 and digest(expected_authority_sha256) and shared([fields[0],fields[1],fields[2],fields[4]])==expected_authority_sha256,'WRONG_PRIVATE_AUTHORITY')
    sid=shared(['ALFA-SHADOW-SEGMENT',fields]);models=namespace(sid)
    need(type(catalog) is dict and catalog.get('version')=='ALFA_DECISION_CUTOVER_V1'
         and type(catalog.get('private_archive')) is dict and catalog['private_archive'].get('ref')=='refs/heads/target10-abc-v1'
         and catalog['private_archive'].get('commit')==fields[5] and catalog['private_archive'].get('envelope_sha256')==fields[-1]
         and shared(catalog)==observation.get('catalog_sha256'),'IMMUTABLE_CATALOG_MISMATCH')
    run=observation.get('ordinary_run');blob=observation.get('public_state_blob')
    need(type(run) is int and run>0 and git(blob) and git(observation.get('source_commit')) and
         digest(observation.get('source_sha256')) and observation.get('record_id')==shared([1503999681,'refs/heads/alfa-runtime',observation['source_commit'],run,blob]),
         'ORDINARY_OBSERVATION_KEY_MISMATCH')
    need(gen.get('version')=='ALFA_NEW_INDEPENDENT_SEGMENT_GENESIS_V1' and gen.get('segment_id')==sid and gen.get('separate_from_prior_realized') is True
         and type(gen.get('native_cycles')) is int and gen['native_cycles']==0 and gen.get('native_abc_genesis')==ABC.new_ledger()
         and gen.get('settled_funding','?') is None and gen.get('funding_provenance')=='UNKNOWN_UNTIL_NATIVE_SETTLEMENT'
         and gen.get('d_activation')=='HOLD_PENDING_INDEPENDENT_NATIVE_FEED_AND_APPROVED_D_MODULE'
         and gen.get('legacy_archive_digest')==fields[-1] and set(gen.get('models',{}))==set('ABCD'),'WRITER_NOT_CLEAN_GENESIS')
    for arm,rec in gen['models'].items():
        need(rec==dict(segment_book_id=models[arm],opening_usdt=100,stage='NOT_ADVANCED',economic_results=None),'WRITER_MODEL_MISMATCH')
    need(observation.get('version')=='ALFA_DECISION_SOURCE_OBS_V1' and observation.get('kind')=='PUBLIC_SOURCE_RECEIPT_ONLY'
         and observation.get('management')=='NOT_RUN' and observation.get('candidate_coverage')=='UNKNOWN_NOT_CAPTURED'
         and all(observation.get(k,'?') is None for k in ('candidates','fill_count','net_pnl'))
         and git(observation.get('source_commit')) and ms(observation.get('asof_ts')) and
         digest(observation.get('record_id')) and digest(observation.get('catalog_sha256')),'WRITER_NOT_SOURCE_ONLY')
    return dict(kind='SOURCE_ONLY_GENESIS',new_segment_scope=fields,new_segment_id=sid,
            model_ids=models,opening_usdt={a:100 for a in 'ABCD'},source_sha=observation['source_commit'],source_asof_ms=observation['asof_ts'],
            inherit_positions=False,inherit_labels=False,legacy_gap='UNKNOWN_UNOBSERVED',frozen_legacy_ref_sha256=gen['legacy_archive_digest'],
            verified_writer_packet_sha256=expected_packet_sha256,writer_private_commit=private_commit)
def check_prior(prior,ctrl,ctrlsha):
    g=genesis(ctrl,expected_control_sha256=ctrlsha,offline=True)
    need(set(g)==set(prior) and all(g[k]==prior[k] for k in g.keys()-{'ordinal','ledger','previous_anchor','initial_economic_asof','initial_gap_receipt','next_abc_sha256'}),'FOREIGN_SEGMENT_OR_MODEL')
    ordinal=prior['ordinal'];need(type(ordinal) is int and ordinal>=0,'BAD_ORDINAL')
    if ordinal==0:need(prior==g,'NONEMPTY_GENESIS')
    else:
        led=prior['ledger']; cursor=led.get('cursor') or {}
        need(len(led.get('receipts',[]))==ordinal and digest(prior.get('previous_anchor'))
             and digest(prior.get('next_abc_sha256')) and ms(prior.get('initial_economic_asof')) and prior['initial_economic_asof']>g['genesis_asof']
             and cursor==led['receipts'][-1]['cursor'] and led['receipts'][0]['cursor']['asof_ts']==prior['initial_economic_asof']
             and cursor.get('d_book_sha256')==D.digest(led['book']),'DAMAGED_D_CHECKPOINT')
    return g
def check_baseline(base,prior,segment_id,control_asof):
    ABC._validate(base)
    n=prior['ordinal']
    if not n:
        need(base==ABC.new_ledger(),'NO_IMPORT_AT_GENESIS')
    else:
        need(len(base['receipts'])==n and base['last_ts']==prior['ledger']['cursor']['asof_ts']
             and base['receipts'][0]['asof_ts']==prior['initial_economic_asof'],'A_D_COHORT_CLOCK_MISMATCH')
        need(all(a['asof_ts']==b['cursor']['asof_ts'] for a,b in zip(base['receipts'],prior['ledger']['receipts'])),'UNEQUAL_ECONOMIC_CHRONOLOGY')
        for book in base['books'].values():
            archive=book.get('archived',{})
            need(type(archive) is dict and all(type(v) in (int,float) and v==0 for v in archive.values())
                 and engine.starting_balance(book)==100 and not book.get('archived_last_closed_ts')
                 and not (book.get(engine.CAPITAL_KEY) or {}).get('pre_upgrade_realised_usdt'),'ARCHIVE_JOIN_OR_GENESIS_BALANCE_UNAVAILABLE')
            slots=[engine.slot(s) for s in engine.universe.ACTIVE_SYMBOLS]
            index=book['_v167_slots']; need(type(index) is list and len(index)==len(set(index)) and set(index)==set(slots),'UNREVIEWED_NATIVE_SLOT_INDEX')
            for k,value in book.items():
                match=re.fullmatch(r'([a-z0-9_]+_usdt)_(active|history|unfilled)',k)
                if not match or not value:continue
                slot,suf=match.groups();need(slot in slots,'FOREIGN_SLOT_DATA')
                if suf=='active':rows=[value]
                else:need(type(value) is list,'INVALID_LEDGER_ROWS');rows=value
                for row in rows:
                    t=row.get('placed_ts');o=row.get('opened_ts');z=row.get('closed_ts');sym=row.get('symbol');end=base['last_ts']
                    need(ms(t) and control_asof<t<=end and isinstance(sym,str) and engine.slot(sym)==slot,'PRE_SEGMENT_OR_UNKNOWN_HISTORY')
                    if suf=='active':
                        if row.get('phase')=='PENDING_LIMIT':need(o is None,'INCONSISTENT_RESERVATION')
                        else:need(row.get('phase')=='OPEN' and ms(o) and t<=o<=end,'INVALID_OPEN_CHRONOLOGY')
                    elif suf=='history':
                        need(ms(o) and ms(z) and t<=o<=z<=end,'INVALID_CLOSURE_CHRONOLOGY')
                    else:
                        z=row.get('ts',row.get('closed_ts'))
                        need(o is None and ms(z) and t<=z<=end,'INVALID_UNFILLED_CHRONOLOGY')
    return base
def step(prior,feed,abc,control,receipt,*,expected_control_sha256,expected_manifest_sha256,expected_runtime_profile_sha256,expected_abc_transition_sha256,expected_initial_gap_sha256=None,offline=False):
    """Verified transport manifest -> copy-only D transition; source-only/canary never enters finance.
    No SHA argument provides authentication. Single authoritative append-only reader/atomic writer is external.
    """
    need(offline is True,'OFF_BY_DEFAULT')
    g=check_prior(prior,control,expected_control_sha256)
    need(digest(expected_manifest_sha256) and h(receipt)==expected_manifest_sha256,'NATIVE_CYCLE_MANIFEST_NOT_BOUND')
    need(receipt.get('kind')==SOURCE and receipt.get('scope')=='NEW_SEGMENT_ECONOMIC_CYCLE' and
         receipt.get('trade_capability')=='SIMULATED_ONLY' and receipt.get('legacy_gap')=='UNKNOWN_UNOBSERVED','NOT_ECONOMIC_NATIVE_INPUT')
    need(receipt.get('segment_id')==g['segment'] and receipt.get('model_ids')==g['models'] and
         receipt.get('control_sha256')==expected_control_sha256 and receipt.get('prior_d_wrapper_sha256')==h(prior),'CROSS_SEGMENT_OR_STALE_D')
    need(digest(expected_runtime_profile_sha256) and receipt.get('reviewed_runtime_profile_sha256')==expected_runtime_profile_sha256,'UNPINNED_RUNTIME')
    nil=prior['ordinal']==0
    last=g['genesis_source_sha'] if nil else prior['ledger']['cursor']['source_commit']
    last_time=g['genesis_asof'] if nil else prior['ledger']['cursor']['asof_ts']
    source=receipt.get('source_sha');cy=receipt.get('cycle_id');time=receipt.get('asof_ms')
    need(git(source) and source!=last and git(receipt.get('source_parent_sha')) and receipt['source_parent_sha']!=source and
         receipt.get('previous_manifest_sha256')==prior['previous_anchor'] and type(receipt.get('ordinal')) is int and
         receipt['ordinal']==prior['ordinal']+1 and ms(time) and time>last_time and
         isinstance(cy,str) and bool(re.fullmatch('[A-Za-z0-9._/-]{1,112}',cy)),'NONCONTIGUOUS_SOURCE')
    parent=receipt['source_parent_sha']; gap=receipt.get('initial_source_gap')
    if parent==last:
        need(gap is None and expected_initial_gap_sha256 is None,'UNEXPECTED_GAP')
    else:
        need(nil and type(gap) is dict and digest(expected_initial_gap_sha256) and h(gap)==expected_initial_gap_sha256
             and gap.get('schema')=='AUDITED_INITIAL_SOURCE_ONLY_TO_ECONOMIC_BOUNDARY_V1'
             and gap.get('status')=='UNKNOWN_NOT_BACKFILLED' and set(gap).issuperset({'intervening_trades','intervening_net_usdt','missing_economic_ticks'})
             and all(gap[k] is None for k in ('intervening_trades','intervening_net_usdt','missing_economic_ticks'))
             and gap.get('segment_id')==g['segment'] and gap.get('writer_control_sha256')==expected_control_sha256
             and gap.get('source_repo_id')==1503999681 and gap.get('source_ref')=='refs/heads/alfa-runtime'
             and gap.get('from_source_only_sha')==last and gap.get('from_asof_ms')==last_time and gap.get('to_parent_sha')==parent
             and gap.get('to_first_economic_sha')==source and gap.get('to_asof_ms')==time
             and gap.get('verified_merge_base')==last and type(gap.get('ahead_by')) is int and gap['ahead_by']>=1
             and type(gap.get('behind_by')) is int and gap['behind_by']==0
             and digest(gap.get('immutable_ancestry_receipt_sha256')),'NO_AUTHENTICATED_FIRST_ECONOMIC_GAP')
    need(receipt.get('source_repo_id')==1503999681 and type(receipt.get('source_repo_id')) is int and
         receipt.get('source_ref')=='refs/heads/alfa-runtime','FOREIGN_SOURCE')
    need(feed and len(feed)==1 and feed[0][1].get('updated_ts')==time and D.feed_digest(feed)==receipt.get('native_feed_sha256'),'INVALID_FEED')
    check_baseline(abc,prior,g['segment'],g['genesis_asof'])
    if not nil:need(prior['next_abc_sha256']==D.digest(abc),'PREVIOUS_IMMUTABLE_A_RESULT_MISMATCH')
    # D does not receive forward A labels. The independently verified ABC publisher commits only the result digest from the same tick.
    tr=receipt.get('abc_transition');need(type(tr) is dict and digest(expected_abc_transition_sha256) and h(tr)==expected_abc_transition_sha256
         and tr.get('kind')=='VERIFIED_NEW_ABC_TRANSITION' and tr.get('segment_id')==g['segment'] and tr.get('model_ids')=={x:g['models'][x] for x in 'ABC'}
         and tr.get('source_sha')==source and tr.get('asof_ms')==time and tr.get('native_feed_sha256')==receipt['native_feed_sha256']
         and tr.get('before_sha256')==D.digest(abc) and digest(tr.get('after_sha256')) and tr['after_sha256']!=tr['before_sha256'],
         'INDEPENDENT_ABC_TRANSITION_REQUIRED')
    need(receipt.get('prior_abc_sha256')==D.digest(abc) and receipt.get('abc_segment_id')==g['segment']
         and receipt.get('baseline_a_model_id')==g['models']['A'],'BASELINE_NOT_NEW_A')
    # After a modeled closure, it's unsafe to spend modeled P&L for a subsequent admission until
    # a private economic verifier provides a complete reconciliation. A copied/edited A or D is not allowed.
    # Native updater below is permitted to manage existing positions, incl full close, but not to admit.
    from alfa_target10_segment_guard import exact_cost_guard
    with exact_cost_guard():
        result=D.advance(prior['ledger'],feed,abc,source_commit=source,cycle_id=g['models']['D']+'/'+cy,previous_commit=None if nil else last,
             expected_feed_sha256=receipt['native_feed_sha256'],expected_a_sha256=receipt['prior_abc_sha256'],
             expected_prior_d_sha256=D.digest(prior['ledger']),offline=True)
    out={**deepcopy(prior),'ordinal':prior['ordinal']+1,'ledger':result,'initial_gap_receipt':deepcopy(gap) if nil else prior['initial_gap_receipt'],'next_abc_sha256':tr['after_sha256'],'previous_anchor':expected_manifest_sha256,
         'initial_economic_asof':prior['initial_economic_asof'] if not nil else time}
    # No exact cash, forecasting result or venue fill is inferred from a successful input.
    return out
