"""Independent, pure D successor after an expressly frozen pilot. No network, persistence, or order placement.
A digest is not authentication: caller has verified immutable private old book hashes, case-specific
authority, first-cap receipt/log and public git ancestry before invoking us. No old book objects accepted.
"""
from copy import deepcopy
import re
import alfa_target10_d_segment as R3
import alfa_target10_d_offline as D
from alfa_target10_d_segment import need, h, digest, git, ms, namespace, identity_tools, check_baseline, SOURCE, OFFLINE

BORDER='ALFA_NONFLAT_PILOT_SUCCESSOR_V1'
KIND='VERIFIED_SEPARATE_SUCCESSOR_GENESIS'
B_KEYS=set('v authority_sha256 old_private_head old_global_ordinal old_seal old_source old_asof_ms old_book_sha256 old_status previous_period_outcomes new_segment_id model_ids initial_models first_cap first_economic gap trade_capability'.split())
def keys(d,ks):return type(d) is dict and set(d)==set(ks)
def posi(x):return type(x) is int and x>0

def from_epoch_boundary(boundary,*,expected_boundary_sha256,expected_issuer_sha256):
    """Strict projection of a bounded, separately provider-authenticated successor. No gap fills are created."""
    b=boundary
    need(keys(b,B_KEYS) and b['v']==BORDER and b['trade_capability']=='SIMULATED_ONLY','BAD_SUCCESSOR_SCHEMA')
    need(digest(expected_boundary_sha256) and h(b)==expected_boundary_sha256 and digest(expected_issuer_sha256)
         and b['authority_sha256']==expected_issuer_sha256,'UNBOUND_SUCCESSOR_AUTHORITY')
    need(git(b['old_private_head']) and type(b['old_global_ordinal']) is int and b['old_global_ordinal']==4 and digest(b['old_seal'])
         and git(b['old_source']) and ms(b['old_asof_ms']) and keys(b['old_book_sha256'],'ABCD') and all(digest(x) for x in b['old_book_sha256'].values())
         and b['old_status']=='FROZEN_NO_DISPOSITION' and b['previous_period_outcomes'] is None,'UNATTESTED_FROZEN_PILOT')
    shared=identity_tools()[1]
    sid=shared(['ALFA_PILOT_TO_CONTINUOUS_DISTINCT_V1',expected_issuer_sha256,b['old_private_head'],4,b['old_seal'],b['old_source']]);ids=namespace(sid)
    need(b['new_segment_id']==sid and keys(b['model_ids'],'ABCD') and ids==b['model_ids'] and len(set(ids.values()))==4
         and keys(b['initial_models'],'ABCD'),'WRONG_SUCCESSOR_IDENTITIES')
    for a in 'ABCD':
        v=b['initial_models'][a]
        need(keys(v,('book_id','opening_usdt','ordinal','economic_results')) and v['book_id']==ids[a] and type(v['opening_usdt']) in (int,float)
             and v['opening_usdt']==100 and type(v['ordinal']) is int and v['ordinal']==0 and v['economic_results'] is None,'NOT_EMPTY_SUCCESSOR')
    cap=b['first_cap'];n=b['first_economic'];gap=b['gap']
    need(keys(cap,('source','run','job','marker_binding_sha256')) and git(cap['source']) and cap['source']!=b['old_source'] and posi(cap['run']) and posi(cap['job']) and digest(cap['marker_binding_sha256']),'MISSING_CAP_RECEIPT')
    need(keys(n,('source','parent','run','asof_ms')) and all(git(n[x]) for x in ('source','parent')) and len({n['source'],cap['source'],b['old_source']})==3
         and n['parent'] not in (n['source'],b['old_source']) and posi(n['run']) and n['run']!=cap['run'] and ms(n['asof_ms']) and n['asof_ms']>b['old_asof_ms'],'UNBOUND_FIRST_ECONOMIC_SOURCE')
    need(keys(gap,('status','sources_between','unobserved_outcomes')) and gap['status']=='UNKNOWN_NOT_BACKFILLED' and gap['unobserved_outcomes'] is None
         and posi(gap['sources_between']) and ((gap['sources_between']==1)==(n['parent']==cap['source'])),'INVALID_SUCCESSOR_GAP')
    return dict(kind=KIND,new_segment_id=sid,model_ids=ids,source_sha=b['old_source'],source_asof_ms=b['old_asof_ms'],
                boundary=deepcopy(b),boundary_sha256=expected_boundary_sha256,issuer_sha256=expected_issuer_sha256)

def genesis(control,*,expected_control_sha256,offline=False):
    need(offline is True,'OFF_BY_DEFAULT')
    need(type(control) is dict and control.get('kind')==KIND and digest(expected_control_sha256) and h(control)==expected_control_sha256,'SUCCESSOR_CONTROL_NOT_BOUND')
    c=from_epoch_boundary(control['boundary'],expected_boundary_sha256=control['boundary_sha256'],expected_issuer_sha256=control['issuer_sha256'])
    need(c==control,'DERIVED_SUCCESSOR_CONTROL_MISMATCH')
    return dict(schema='ALFA_D_SEPARATE_SUCCESSOR_READER_1',mode=OFFLINE,segment=c['new_segment_id'],models=c['model_ids'],control_sha256=expected_control_sha256,
        genesis_source_sha=c['source_sha'],genesis_asof=c['source_asof_ms'],d_opening_usdt=100,ordinal=0,model_id=c['model_ids']['D'],previous_anchor=None,
        initial_economic_asof=None,initial_gap_receipt=None,next_abc_sha256=None,ledger=D.new(),native_proxy_metrics_only=True,verified_closed_all_costs_usdt=None,promotion_evidence=False)

# Functions below deliberately mirror the reviewed R3 code after genesis identity has been resolved.
# Unit test checks source equality of check_prior and _unchanged_step to their original fixed policy.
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
def _unchanged_step(prior,feed,abc,control,receipt,*,expected_control_sha256,expected_manifest_sha256,expected_runtime_profile_sha256,expected_abc_transition_sha256,expected_initial_gap_sha256=None,offline=False):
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

def step(prior,feed,abc,control,receipt,*,expected_control_sha256,expected_manifest_sha256,expected_runtime_profile_sha256,expected_abc_transition_sha256,expected_initial_gap_sha256=None,offline=False):
    # A signed successor pins the unique FIRST economically observed source + old cut. 'cap' itself never becomes model tick.
    need(offline is True and type(prior) is dict and type(receipt) is dict and type(control) is dict,'BAD_SUCCESSOR_TICK')
    if prior.get('ordinal')==0:
        n=control['boundary']['first_economic'];gap=receipt.get('initial_source_gap')
        need(receipt.get('source_sha')==n['source'] and receipt.get('source_parent_sha')==n['parent'] and receipt.get('asof_ms')==n['asof_ms']
             and receipt.get('cycle_id')=='ordinary-'+str(n['run']) and type(gap) is dict and type(gap.get('ahead_by')) is int
             and gap['ahead_by']==control['boundary']['gap']['sources_between'],'WRONG_FIRST_SUCCESSOR_TICK')
    return _unchanged_step(prior,feed,abc,control,receipt,expected_control_sha256=expected_control_sha256,expected_manifest_sha256=expected_manifest_sha256,
               expected_runtime_profile_sha256=expected_runtime_profile_sha256,expected_abc_transition_sha256=expected_abc_transition_sha256,
               expected_initial_gap_sha256=expected_initial_gap_sha256,offline=offline)
