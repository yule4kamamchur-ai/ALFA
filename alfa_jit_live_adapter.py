"""Sealed detached native common-frame adapter. No production call site.

The actual paired t1 admission/lifecycle release is not yet proved. The
entrypoint remains hard HOLD before any network until that release exists.
"""
from __future__ import annotations
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from copy import deepcopy
import hashlib,json,math,re,time,os

VERSION="ALFA_JIT_NATIVE_PAIRED_LIVE_1"
MODE="DETACHED_NATIVE_NO_PERSIST"
FULL_NATIVE_PAIR_READY=False
PB_NATIVE_PAIR_READY=True  # proof branch only; exact read-only grant still mandatory
READ_ONLY_PROOF_REF='research/jit-native-pb-bootstrap-proof-20261225'
READ_ONLY_MAIN_SHA='6f67ce1d7af3ac20d16eebdb1f7c12075a398342'
READ_ONLY_REPO='yule4kamamchur-ai/ALFA'
READ_ONLY_REPO_ID=1503999681
READ_ONLY_OWNER_ID=286479969
READ_ONLY_OWNER='yule4kamamchur-ai'
_READ_ONLY_GRANT=ContextVar('alfa_one_shot_detached_measurement',default=None)
_READ_ONLY_AUTH=object()
_USED_PROOF_RUNS=set()
_CONSUMED_PROOF_RUNS=set()
_AUTH=object()
_POLICY_SCOPE=ContextVar("alfa_sealed_live_policy",default=None)
_COMMON_SCOPE=ContextVar("alfa_sealed_live_common",default=None)
_HEX40=re.compile(r"[0-9a-f]{40}\Z")
_HEX64=re.compile(r"[0-9a-f]{64}\Z")
MAX_CHECKPOINT_AGE_MS=180000


class Hold(RuntimeError):pass


def _require(ok,reason):
    if not ok:raise Hold(reason)


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


@dataclass(frozen=True)
class Policy:
    digest:str
    mode:str
    checkpoint_head:str
    code_head:str
    memory_digest:str
    state_digest:str
    events_digest:str
    checkpoint_ms:int
    authority:object


@dataclass(frozen=True)
class CommonPlan:
    mode:str
    cut_ms:int
    symbols:tuple
    urls:tuple
    optional_urls:tuple
    memory_digest:str
    digest:str


@dataclass(frozen=True)
class CommonScope:
    policy:Policy
    plan:CommonPlan
    broker:object
    fetcher:object


def _native_v2_session_counter_projection(book,summary,updated):
    """Native lifetime book vs authenticated V2 session-projected display."""
    import mexc_profit_v168 as p
    import mexc_paper_session_reset as session
    try:
        s=book[session.KEY];last=book['last_summary'];public=summary['financial_session'];stored=last['financial_session']
        started=s['started_ts']
        if (type(s) is not dict or s['id']!='ALFA_PAPER_CLEAN_START_20261223_V2'
            or type(started) is not int or not 0<started<=updated
            or type(public) is not dict or type(stored) is not dict
            or any(v.get('id')!=s['id'] or v.get('started_ts')!=started or v.get('prior_history_preserved') is not True for v in (public,stored))
            or any(type(v.get('started_ts')) is not int or v['started_ts']!=started for v in (summary,last))):
            return False
        raw=(book['cycles'],book['admissions']);prior=(s['prior_cycles'],s['prior_admissions'])
        if any(type(v) is not int or v<0 for v in raw+prior) or any(b>a for a,b in zip(raw,prior)):return False
        # Use the original native present implementation; no independent
        # economics/counter rewriting, no reset or mutation of the book.
        projected={'initial_deposit':summary['initial_deposit'],'asset_stats':{},'close_origin_stats':{}}
        session.present(book,projected,p.rows(book,'_history'),updated)
        expected=(projected['cycles'],projected['admissions'])
        return all(type(v.get(k)) is int and v[k]==n for v in (summary,last) for k,n in zip(('cycles','admissions'),expected))
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError):return False


def _native_parallel_checkpoint_matches(memory,state,updated):
    """Every actual public profile row equals its persisted native book summary."""
    import mexc_parallel_v164 as par
    try:
        books=memory[par.KEY]['books'];accounts=state[par.KEY]['accounts']
        if type(books) is not dict or type(accounts) is not dict or len(accounts)!=9 or set(accounts)!=set(books):
            return False
        return all(type(book) is dict and type(accounts[name]) is dict
            and type(book.get('last_run_ts')) is int and book['last_run_ts']==updated
            and type(accounts[name].get('asof_ts')) is int and accounts[name]['asof_ts']==updated
            and accounts[name].get('mode')!='ERROR' and accounts[name]==book.get('last_summary')
            for name,book in books.items())
    except (KeyError,TypeError,AttributeError):return False


def verify_checkpoint_and_policy(memory,state,events,expected_policy_sha256,exact_code_head,checkpoint_head):
    """Validate actual public ALFA flat checkpoint and current protected policy.

    Files/checkouts/archives are independently pinned by the sealed entrypoint.
    Do not reset, archive-flush, run_cycle, persist or contact external systems.
    """
    import mexc_profit_v168 as p
    import mexc_parallel_v164 as par
    _require(type(memory) is dict and type(state) is dict and type(events) is dict,"BAD_CHECKPOINT")
    _require(isinstance(exact_code_head,str) and _HEX40.fullmatch(exact_code_head) and isinstance(checkpoint_head,str) and _HEX40.fullmatch(checkpoint_head),"UNPINNED_CHECKPOINT")
    now=time.time_ns()//1000000;updated=state.get("updated_ts")
    _require(type(updated) is int and 0<=now-updated<=MAX_CHECKPOINT_AGE_MS,"STALE_CHECKPOINT")
    rt=state.get("alfa_runtime") or {};summary=state.get("main_summary") or {}
    actual=state.get("main_policy")
    _require(rt.get("project")=="ALFA" and rt.get("mode")=="PAPER" and state.get("main_profile")==p.PROFILE,"WRONG_RUNTIME")
    _require(type(actual) is dict and isinstance(expected_policy_sha256,str) and _HEX64.fullmatch(expected_policy_sha256)
        and digest(actual)==expected_policy_sha256,"POLICY_HASH_MISMATCH")
    # These are the protected primary values, not the legacy reference fields.
    wanted={"actual_min_gross_rr":2.,"actual_max_net_rr":5.,"actual_min_net_rr":None,
            "actual_min_net_tp_usd":10.,"max_risk_usd":7.5,"portfolio_risk_usdt":15.,"max_unprotected":2,"max_leverage":10}
    _require(all(k in actual and actual[k]==v for k,v in wanted.items()),"WRONG_CURRENT_PRIMARY_POLICY")
    _require(state.get("main_status")=="OK" and (state.get("health") or {}).get("status")=="OK"
        and events.get("main_profile")==p.PROFILE and events.get("updated_ts")==updated
        and not events.get("active") and summary.get("open_count")==0 and summary.get("free_slots")==2,"PUBLIC_NOT_FLAT_OR_HEALTHY")
    book=(memory.get(par.KEY) or {}).get("books",{}).get(p.PROFILE)
    _require(type(book) is dict and book.get("last_run_ts")==updated and not p.positions(book),"LEDGER_NOT_FLAT_OR_MATCHED")
    _require(p.risk_slots(book,updated)["free_slots"]==2 and p.reservations(book,updated)==(0.,0.,0.),"LEDGER_RESERVATIONS")
    balance,equity=p.account_equity(book)
    _require((balance,equity)==(summary.get("balance_usdt"),summary.get("equity_usdt")),"LEDGER_EQUITY_MISMATCH")
    _require(_native_v2_session_counter_projection(book,summary,updated),"LEDGER_V2_SESSION_COUNTER_MISMATCH")
    _require(_native_parallel_checkpoint_matches(memory,state,updated),"LEDGER_NINE_PROFILE_CHECKPOINT_MISMATCH")
    _require(p._primary_budget_enabled() and not p.target10_enabled() and p.independent_shadow._FEED.get() is None
        and not p.candidate_v2.enabled() and p.market_receipts.current() is None,"ACTIVE_PRIVATE_OR_TARGET_MODE")
    _require(os.getenv("ALFA_PRIMARY_DEPTH_LAST","false").lower()=="true"
        and os.getenv("ALFA_PAPER_CAT_A_GUARDS","false").lower()=="true"
        and os.getenv("ALFA_CAT_A_MIN_NET_RR","")=="disabled"
        and os.getenv("ALFA_CAT_A_RELATIVE_OPPOSED","false").lower()=="false","CONFIGURATION_MISMATCH")
    return Policy(expected_policy_sha256,MODE,checkpoint_head,exact_code_head,digest(memory),digest(state),digest(events),updated,_AUTH)


def _verified(policy):
    return type(policy) is Policy and policy.authority is _AUTH and policy.mode==MODE


@dataclass(frozen=True)
class _ReadOnlyProof:
    policy:Policy
    run_id:str
    authority:object


def authorize_one_shot_read_only(policy):
    """Only a reviewed owner-repo opened-PR attempt1 may make public GETs."""
    from pathlib import Path
    _require(_verified(policy) and os.getenv('GITHUB_ACTIONS')=='true'
        and os.getenv('GITHUB_EVENT_NAME')=='pull_request'
        and os.getenv('GITHUB_RUN_ATTEMPT')=='1'
        and os.getenv('GITHUB_REPOSITORY')==READ_ONLY_REPO
        and os.getenv('GITHUB_REPOSITORY_ID')==str(READ_ONLY_REPO_ID)
        and os.getenv('GITHUB_ACTOR')==READ_ONLY_OWNER
        and os.getenv('GITHUB_ACTOR_ID')==str(READ_ONLY_OWNER_ID)
        and os.getenv('GITHUB_TRIGGERING_ACTOR')==READ_ONLY_OWNER
        and os.getenv('GITHUB_HEAD_REF')==READ_ONLY_PROOF_REF
        and os.getenv('GITHUB_BASE_REF')=='main',"READ_ONLY_PROOF_HOST_SCOPE")
    run=os.getenv('GITHUB_RUN_ID','')
    _require(run.isdigit() and run not in _USED_PROOF_RUNS,"READ_ONLY_PROOF_ALREADY_USED")
    try:
        event=json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
        pr=event['pull_request']
        sender=event.get('sender') or {}
        def exact_repo(repo):
            return (type(repo) is dict and type(repo.get('id')) is int and repo['id']==READ_ONLY_REPO_ID
                and repo.get('full_name')==READ_ONLY_REPO and repo.get('private') is False
                and (repo.get('owner') or {}).get('login')==READ_ONLY_OWNER
                and (repo.get('owner') or {}).get('id')==READ_ONLY_OWNER_ID)
        _require(event.get('action')=='opened' and sender.get('login')==READ_ONLY_OWNER
            and type(sender.get('id')) is int and sender['id']==READ_ONLY_OWNER_ID
            and exact_repo(event.get('repository'))
            and pr['head']['ref']==READ_ONLY_PROOF_REF
            and pr['head']['sha']==policy.code_head and exact_repo(pr['head']['repo'])
            and exact_repo(pr['base']['repo']) and pr['base']['ref']=='main',
            "READ_ONLY_PROOF_EVENT_SCOPE")
    except (OSError,KeyError,TypeError,ValueError):raise Hold('READ_ONLY_PROOF_EVENT_UNKNOWN')
    _USED_PROOF_RUNS.add(run)
    return _ReadOnlyProof(policy,run,_READ_ONLY_AUTH)


def _verify_current_proof_anchor(policy):
    # Exact public Git refs only, no market or private data. A new runtime
    # generation/main invalidates the owner's current flat proof condition.
    import subprocess
    _require(_read_only_pair_allowed(policy),"READ_ONLY_PROOF_ANCHOR_SCOPE")
    _require(0<=time.time_ns()//1000000-policy.checkpoint_ms<=MAX_CHECKPOINT_AGE_MS,'STALE_CHECKPOINT')
    try:
        raw=subprocess.check_output(['git','ls-remote','https://github.com/yule4kamamchur-ai/ALFA.git',
            'refs/heads/main','refs/heads/alfa-runtime'],text=True,timeout=3,stderr=subprocess.DEVNULL,
            env={**{k:v for k,v in os.environ.items() if not k.startswith('GIT_')},'GIT_TERMINAL_PROMPT':'0','GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':os.devnull})
        lines=raw.splitlines()
        _require(len(lines)==2,'READ_ONLY_PROOF_ANCHOR_UNKNOWN')
        rows=dict((ref,sha) for sha,ref in (line.split() for line in lines))
    except (OSError,ValueError,subprocess.SubprocessError):raise Hold('READ_ONLY_PROOF_ANCHOR_UNKNOWN') from None
    _require(rows=={'refs/heads/main':READ_ONLY_MAIN_SHA,'refs/heads/alfa-runtime':policy.checkpoint_head},
        'READ_ONLY_PROOF_ANCHOR_MOVED')
    _require(0<=time.time_ns()//1000000-policy.checkpoint_ms<=MAX_CHECKPOINT_AGE_MS,'STALE_CHECKPOINT')


def _guard_first_broker_market(broker,arm,*,wire_only=False):
    """Exact proof-only first COMMON/A broker request gate, not a fetch."""
    policy=_POLICY_SCOPE.get()
    _require(_read_only_pair_allowed(policy),'READ_ONLY_FIRST_MARKET_SCOPE')
    if arm=='COMMON':
        scope=_COMMON_SCOPE.get()
        _require(type(scope) is CommonScope and scope.policy is policy and scope.broker is broker,'READ_ONLY_FIRST_COMMON_SCOPE')
        minute=scope.plan.cut_ms//60000
    elif arm=='A':
        scope=_ARM_SCOPE.get()
        _require(type(scope) is LiveArmScope and scope.arm=='B' and scope.policy is policy and scope.broker is broker,'READ_ONLY_FIRST_A_SCOPE')
        minute=scope.nominal_ms//60000
    else:raise Hold('READ_ONLY_FIRST_MARKET_SCOPE')
    if not wire_only:_verify_current_proof_anchor(policy)
    now=time.time_ns()//1000000
    _require(0<=now-policy.checkpoint_ms<=MAX_CHECKPOINT_AGE_MS,'STALE_CHECKPOINT')
    _require(now//60000==minute,'READ_ONLY_FIRST_MARKET_MINUTE_MOVED')


def _read_only_pair_allowed(policy):
    grant=_READ_ONLY_GRANT.get()
    return bool(type(grant) is _ReadOnlyProof and grant.authority is _READ_ONLY_AUTH
        and grant.policy is policy and grant.run_id in _USED_PROOF_RUNS
        and _POLICY_SCOPE.get() is policy)


@contextmanager
def sealed_entrypoint(policy,*,one_shot=None):
    # No production activation. Only the audited branch's one opened-PR
    # run may measure actual public market data; every book is detached.
    _require(_verified(policy) and _POLICY_SCOPE.get() is None
        and _READ_ONLY_GRANT.get() is None,"UNSEALED_POLICY")
    _require(type(one_shot) is _ReadOnlyProof and one_shot.authority is _READ_ONLY_AUTH
        and one_shot.policy is policy and one_shot.run_id in _USED_PROOF_RUNS
        and one_shot.run_id not in _CONSUMED_PROOF_RUNS,
        "LIVE_NATIVE_PAIR_RELEASE_MISSING")
    _CONSUMED_PROOF_RUNS.add(one_shot.run_id)
    token=_POLICY_SCOPE.set(policy);grant_token=_READ_ONLY_GRANT.set(one_shot)
    try:yield
    finally:
        _READ_ONLY_GRANT.reset(grant_token);_POLICY_SCOPE.reset(token)


def plan_common_frame(memory,public_state,policy):
    import mexc_multi_scanner as sc
    _require(_verified(policy) and digest(memory)==policy.memory_digest and digest(public_state)==policy.state_digest,"UNVERIFIED_CHECKPOINT")
    cut=time.time_ns()//1000000
    _require(0<=cut-policy.checkpoint_ms<=MAX_CHECKPOINT_AGE_MS,"STALE_CHECKPOINT")
    symbols,urls=sc.native_common_request_plan(memory,cut)
    optional=(sc.MEXC_BASE+"/api/v1/contract/detail/country",)
    value={"cut_ms":cut,"symbols":symbols,"urls":urls,"optional":optional,"memory":policy.memory_digest}
    return CommonPlan("PURE_NATIVE_PRE_DEPTH",cut,symbols,urls,optional,policy.memory_digest,digest(value))


def _live_common_allowed(scope,fetcher,memory):
    from alfa_jit_live_transport import Broker,BoundFetcher
    try:
        return bool(type(scope) is CommonScope and _COMMON_SCOPE.get() is scope
            and _POLICY_SCOPE.get() is scope.policy and _verified(scope.policy) and _read_only_pair_allowed(scope.policy)
            and type(scope.broker) is Broker and not scope.broker.fixture_only
            and type(fetcher) is BoundFetcher and fetcher is scope.fetcher
            and fetcher.broker is scope.broker and fetcher.arm=="COMMON"
            and digest(memory)==scope.plan.memory_digest==scope.policy.memory_digest
            and scope.broker.common==frozenset(scope.plan.urls)
            and scope.broker.optional==frozenset(scope.plan.optional_urls))
    except (ValueError,TypeError,KeyError,AttributeError):return False


def capture_common_native_frame(plan,memory,policy,broker):
    """One actual native pre-Depth common call under sealed scope only."""
    from alfa_jit_live_transport import Broker
    import mexc_multi_scanner as sc
    _require(_POLICY_SCOPE.get() is policy and _verified(policy) and _read_only_pair_allowed(policy),"UNSEALED_LIVE_COMMON")
    _require(type(plan) is CommonPlan and type(broker) is Broker and not broker.fixture_only
        and broker.common==frozenset(plan.urls) and broker.optional==frozenset(plan.optional_urls)
        and not broker.priority and not broker.ledger and not broker.stop,"WRONG_COMMON_TRANSPORT")
    _require(digest(memory)==plan.memory_digest==policy.memory_digest,"CHECKPOINT_MOVED")
    symbols,urls=sc.native_common_request_plan(memory,plan.cut_ms)
    _require((symbols,urls)==(plan.symbols,plan.urls),"NATIVE_PLAN_MOVED")
    plan_value={"cut_ms":plan.cut_ms,"symbols":plan.symbols,"urls":plan.urls,"optional":plan.optional_urls,"memory":plan.memory_digest}
    _require(digest(plan_value)==plan.digest,"NATIVE_PLAN_DIGEST_MOVED")
    _require(time.time_ns()//1000000//60000==plan.cut_ms//60000,"COMMON_BOUNDARY_ALREADY_MOVED")
    fetcher=broker.bind("COMMON");scope=CommonScope(policy,plan,broker,fetcher)
    token=_COMMON_SCOPE.set(scope)
    try:
        frame=sc.run_scan(fetcher=fetcher,memory=deepcopy(memory),apply_locks=False,primary_profit=True,
            jit_predepth_export=True,_jit_live_common=scope)
    finally:_COMMON_SCOPE.reset(token)
    raw=frame.checkout();seed=raw["native_state_seed"]
    expected=set(plan.urls)-set(plan.optional_urls)
    _require(not broker.stop and all(("COMMON",u) in broker.receipts for u in expected)
        and all(arm=="COMMON" for arm,url in broker.ledger),"COMMON_TRANSPORT_INCOMPLETE")
    _require(seed.get("health",{}).get("status")=="OK" and len(seed.get("instruments",()))==7
        and set(raw["depth_roster"])==set(plan.symbols) and digest(raw["prior_ledger"])==plan.memory_digest
        and digest(memory)==plan.memory_digest,"NATIVE_COMMON_FRAME_INCOMPLETE")
    return frame


_ARM_SCOPE=ContextVar("alfa_sealed_live_arm",default=None)


@dataclass(frozen=True)
class LiveArmScope:
    policy:Policy
    plan:CommonPlan
    broker:object
    arm:str
    nominal_ms:int
    frame_sha256:str


def _live_arm_allowed(scope,nominal_ms):
    from alfa_jit_live_transport import Broker
    try:
        now=time.time_ns()//1000000
        return bool(type(scope) is LiveArmScope and _read_only_pair_allowed(scope.policy) and _ARM_SCOPE.get() is scope
            and _POLICY_SCOPE.get() is scope.policy and _verified(scope.policy)
            and type(scope.broker) is Broker and not scope.broker.fixture_only
            and not scope.broker.stop and scope.arm in ("A","B")
            and type(nominal_ms) is int and nominal_ms==scope.nominal_ms
            and nominal_ms<=now and now//60000==nominal_ms//60000)
    except (ValueError,TypeError,AttributeError):return False


def _bind_live_receipts(scope,depth_receipts,funding_receipts,decision_ms):
    from alfa_jit_live_transport import _depth,_funding
    if not _live_arm_allowed(scope,scope.nominal_ms):return False
    try:
        symbols=set(scope.plan.symbols);priority=set(scope.broker.priority[scope.arm])
        if type(depth_receipts) is not dict or set(depth_receipts)!=symbols:return False
        if type(funding_receipts) is not dict or set(funding_receipts)!=priority:return False
        from alfa_jit_pb_bridge import is_pb,live_seed_matches
        return (all((live_seed_matches(scope,r,sym,decision_ms) if is_pb(r)
                    else r==scope.broker.receipt(scope.arm,_depth(sym),decision_ms)) for sym,r in depth_receipts.items())
            and all(r==scope.broker.receipt(scope.arm,_funding(sym),decision_ms) for sym,r in funding_receipts.items()))
    except (ValueError,TypeError,KeyError,AttributeError,RuntimeError):return False


@contextmanager
def open_native_live_arm(frame,memory,policy,plan,broker,arm):
    """Actual native same-cycle ST control+primary preflow on owned ledger.

    Unlike the fixed-clock fixture, management uses recorded common-frame t0
    and the actual wall may advance within that same closed minute. No native
    t0 ordinary resume may consume a newer Depth. The live t1 branch only
    emits detached gate receipts until full lifecycle/admission release.
    """
    import mexc_multi_scanner as sc
    import mexc_parallel_v164 as par
    import mexc_storage_v1716 as archive
    import alfa_jit_depth_native as native
    from alfa_jit_live_transport import Broker
    _require(_read_only_pair_allowed(policy) and _POLICY_SCOPE.get() is policy and _verified(policy),"UNSEALED_LIVE_ARM")
    _require(type(frame) is native.NativePreDepthFrame and digest(memory)==policy.memory_digest
        and type(broker) is Broker and not broker.fixture_only and arm in ("A","B"),"BAD_LIVE_ARM_SCOPE")
    raw=frame.checkout();nominal=raw["source_clocks"]["captured_wall_ms"]
    _require(digest(raw["prior_ledger"])==policy.memory_digest and nominal//60000==time.time_ns()//1000000//60000,"LIVE_ARM_BOUNDARY")
    seed=deepcopy(raw["native_state_seed"]);seed["updated_ts"]=nominal
    from datetime import datetime,timezone
    seed["updated_kyiv"]=datetime.fromtimestamp(nominal/1000,tz=timezone.utc).astimezone(sc.KYIV_TZ).strftime("%d.%m.%Y %H:%M")
    inputs=seed.pop("_v164_inputs");deals=seed.pop("_v164_flow")
    owned=deepcopy(memory.get(par.KEY,{}));legacy=deepcopy(memory.get("opportunity_ledger",{}).get("resolved",[]))
    scope=LiveArmScope(policy,plan,broker,arm,nominal,frame.sha256)
    token=_ARM_SCOPE.set(scope);archive_token=archive._ACTIVE.set(True)
    try:
        _require(not native.native_clock_sensitive_management(owned)['clock_sensitive_active'],"HOLD_ORDINARY_ACTIVE_MANAGEMENT_REQUIRED")
        with native.open_parallel_fixture(sc,owned,seed,inputs,deals,fixture_transport=broker,
            legacy_ledger=legacy,allow_new=par.enabled(),allow_new_primary=True,_live_scope=scope,actual_t1=True) as staged:
            yield staged,scope,deals
    finally:
        archive._ACTIVE.reset(archive_token)
        _ARM_SCOPE.reset(token)


def _collect_live_arm_depth(broker,arm,symbols,priority,nominal_ms,*,pb_priority=False):
    from alfa_jit_live_transport import _depth,_funding
    nonpriority=[sym for sym in symbols if sym not in priority]
    def get(url):
        _require(not broker.stop and time.time_ns()//1000000//60000==nominal_ms//60000,"LIVE_ARM_BOUNDARY_MOVED_BEFORE_GET")
        return broker.fetch(arm,url)
    if arm=="B":
        for sym in nonpriority:get(_depth(sym))
    for sym in priority:get(_funding(sym))
    _require(not pb_priority or arm=='B','PB_PRIORITY_ARM_SCOPE')
    if not pb_priority:
        for sym in (symbols if arm=="A" else priority):get(_depth(sym))




@dataclass
class OrdinaryAObserver:
    scope:LiveArmScope|None
    decision_ms:int
    flow_digest:str
    records:dict
    fixture_transport:object=None


@contextmanager
def ordinary_A_fixture_observer(flow,decision_ms,fixture_transport):
    import mexc_profit_v168 as p
    from alfa_jit_depth_native import FrozenFixtureTransport
    _require(type(fixture_transport) is FrozenFixtureTransport and type(decision_ms) is int
        and decision_ms==time.time_ns()//1000000 and _POLICY_SCOPE.get() is None
        and p._DETACHED_ORDINARY_A_SCOPE.get() is None and p._primary_budget_enabled()
        and not p.candidate_v2.enabled() and p.market_receipts.current() is None,"UNSEALED_ORDINARY_A_FIXTURE")
    observer=OrdinaryAObserver(None,decision_ms,digest(flow),{},fixture_transport)
    token=p._DETACHED_ORDINARY_A_SCOPE.set(observer)
    try:yield observer
    finally:p._DETACHED_ORDINARY_A_SCOPE.reset(token)




def _parallel_final_lifecycle(root):
    """Exact trading/evidence projection; no latency or raw quote telemetry."""
    result={}
    for profile,book in (root.get('books') or {}).items():
        result[profile]={k:v for k,v in book.items() if k.endswith(('_active','_history','_unfilled'))
            or k in ('consumed_signals','contexts','v168_probes','v168_probe_history','v168_probe_unfilled',
                     'v178_pairs','v1712_restore_cancelled','archived','archived_last_closed_ts','admissions')}
    return digest(result)


def _native_management_projection(book,evidence_history,transfers,now):
    """Compare trading/evidence state, not a re-labelled decision timestamp."""
    import mexc_profit_v168 as p
    return digest({"active":p.positions(book),"history":p.rows(book,'_history'),
        "unfilled":p.rows(book,'_unfilled'),"consumed":book.get('consumed_signals',{}),
        "probes":book.get('v168_probes',{}),"probe_history":book.get('v168_probe_history',[]),
        "probe_unfilled":book.get('v168_probe_unfilled',[]),"paired":book.get('v178_pairs',{}),
        "restore_cancelled":book.get('v1712_restore_cancelled',[]),
        "evidence_history":evidence_history,"transfers":transfers,
        "reservations":p.reservations(book,now),"risk_slots":p.risk_slots(book,now)})


def _observe_ordinary_A(observer,phase,state,book,candidates,flow,evidence_history,transfers):
    """Only actual ordinary A native pipeline, no arbitrary gate callback."""
    import mexc_profit_v168 as p
    import alfa_jit_depth_native as native
    _require(type(observer) is OrdinaryAObserver and p._DETACHED_ORDINARY_A_SCOPE.get() is observer,"ORDINARY_A_RECEIPT_SCOPE")
    if observer.scope is None:
        from alfa_jit_depth_native import FrozenFixtureTransport
        allowed=(type(observer.fixture_transport) is FrozenFixtureTransport and _POLICY_SCOPE.get() is None
            and observer.decision_ms==time.time_ns()//1000000 and (state.get('health') or {}).get('source')=='WORKER_OR_LOCAL')
    else:allowed=_live_arm_allowed(observer.scope,observer.scope.nominal_ms) and observer.scope.arm=='A'
    _require(allowed and state.get('updated_ts')==observer.decision_ms and digest(flow)==observer.flow_digest,"ORDINARY_A_RECEIPT_SCOPE")
    records=observer.records
    expected=('preflow','ranked','selected')
    _require(len(records)<len(expected) and phase==expected[len(records)],"ORDINARY_A_RECEIPT_ORDER")
    ranked=p.ranked_candidates(candidates) if phase!='selected' else list(candidates)
    receipt=native.native_rank_receipt(ranked);receipt['count']=len(ranked)
    if phase=='preflow':
        receipt['management_sha256']=_native_management_projection(book,evidence_history,transfers,observer.decision_ms)
    if phase=='selected':
        wall=time.time_ns()//1000000
        from alfa_jit_depth_off import _age
        ages=[_age(flow[c['symbol']].get('depth_ts'),flow[c['symbol']].get('depth_received_ts'),wall) for c in ranked]
        receipt['post_admission_wall_age_ms']=[x['source_to_decision_ms'] if x else None for x in ages]
        receipt['would_admit_count']=len(ranked)
        receipt['funded']=[{k:(c.get('sizing') or {}).get(k) for k in (
            'contracts','portfolio_reserved_risk_usd','v168_net_tp_usd','v168_net_rr_usd','v168_leverage','v168_reserved_margin_usd')} for c in ranked]
        receipt['full_funded_sha256']=[digest(c.get('sizing')) for c in ranked]
    records[phase]=receipt


def _final_depth_aggregate(summary):
    d=(summary or {}).get('primary_depth_final_gate') or {}
    return {'attempts':d.get('attempts',0),'counts':d.get('counts',{}),
        'records':[{k:r.get(k) for k in ('source_kind','status','age_ms','selected')}
            for r in (d.get('records') or [])[:64]]}


def run_ordinary_native_A(frame,memory,policy,plan,broker,nominal):
    """Actual normal parallel/native primary pipeline after A's Depth.

    Own clone only; native simulation may yield would-admit, never publish
    ledger, events, archive, dashboard, orders or notifications.
    """
    import mexc_multi_scanner as sc
    import mexc_parallel_v164 as par
    import mexc_profit_v168 as p
    import mexc_microstructure_v164 as micro
    import mexc_storage_v1716 as archive
    from alfa_jit_live_transport import _depth,_funding
    _require(_read_only_pair_allowed(policy) and _POLICY_SCOPE.get() is policy and _verified(policy),"UNSEALED_ORDINARY_A")
    raw=frame.checkout();seed=deepcopy(raw['native_state_seed'])
    decision=time.time_ns()//1000000
    _require(nominal//60000==decision//60000 and digest(memory)==policy.memory_digest,"ORDINARY_A_BOUNDARY")
    seed['updated_ts']=decision
    from datetime import datetime,timezone
    seed['updated_kyiv']=datetime.fromtimestamp(decision/1000,tz=timezone.utc).astimezone(sc.KYIV_TZ).strftime("%d.%m.%Y %H:%M")
    inputs=seed.pop('_v164_inputs');deals=seed.pop('_v164_flow')
    depths={sym:broker.receipt("A",_depth(sym),decision) for sym in plan.symbols}
    funds={sym:broker.receipt("A",_funding(sym),decision) for sym in broker.priority["A"]}
    flow={sym:{**deepcopy(deals[sym]),**micro.parse_depth(depths[sym]["payload"],depths[sym]["receive_ms"])} for sym in plan.symbols}
    scope=LiveArmScope(policy,plan,broker,"A",nominal,frame.sha256)
    token=_ARM_SCOPE.set(scope)
    observer=OrdinaryAObserver(scope,decision,digest(flow),{})
    obs_token=p._DETACHED_ORDINARY_A_SCOPE.set(observer)
    owned=deepcopy(memory.get(par.KEY,{}));legacy=deepcopy(memory.get("opportunity_ledger",{}).get("resolved",[]))
    try:
        _require(_bind_live_receipts(scope,depths,funds,decision),"ORDINARY_A_BROKER_RECEIPTS")
        @archive.archival_cycle
        def execute():
            return par.update(sc,owned,seed,inputs,flow,allow_new=par.enabled(),primary_profit=True,
                legacy_ledger=legacy,allow_new_primary=True)
        out=execute()
        _require(all(r.get('mode')!='ERROR' for r in out['accounts'].values()) and set(observer.records)=={'preflow','ranked','selected'},"ORDINARY_A_NATIVE_FAILURE")
    finally:
        p._DETACHED_ORDINARY_A_SCOPE.reset(obs_token);_ARM_SCOPE.reset(token)
    pre=observer.records['preflow'];ranked=observer.records['ranked'];selected=observer.records['selected']
    return {"status":"ORDINARY_A_CLONE_WOULD_ADMIT_ONLY","preflow_sha256":pre['native_postflow_ranked_sha256'],
        "managed_state_sha256":pre['management_sha256'],"native_gates":{**ranked,
            'native_postflow_ranked_count':ranked['count'],'native_funded_check':{'sizing':selected['funded'][0] if selected['funded'] else None}},
        "ordinary_A_selected":selected,"complete_parallel_postflow":True,"final_lifecycle_sha256":_parallel_final_lifecycle(owned),
        "actual_final_depth_gate":_final_depth_aggregate(out.get("accounts",{}).get(p.PROFILE)),
        "depth_count":len(depths),"funding_count":len(funds),"native_admission":None,
        "actual_performance":"NOT_EVALUATED_NO_B_RELEASE"}


def _evaluate_native_live_arm(staged,scope,deals,broker,pb_capture=None):
    import mexc_microstructure_v164 as micro
    from alfa_jit_live_transport import _depth,_funding,_pb_seed
    _require(_live_arm_allowed(scope,scope.nominal_ms),"LIVE_ARM_CLOCK_MOVED")
    if pb_capture is None:
        decision=time.time_ns()//1000000;pairs=None
    else:
        decision,pairs=pb_capture.observe()
    symbols=scope.plan.symbols;priority=broker.priority[scope.arm]
    seeds={sym:broker.receipt(scope.arm,_pb_seed(sym) if pairs is not None and sym in pairs else _depth(sym),decision) for sym in symbols}
    funds={sym:broker.receipt(scope.arm,_funding(sym),decision) for sym in priority}
    # The 1000-level historical initializer is never a REST decision input.
    flow={sym:{**deepcopy(deals[sym]),**({} if pairs is not None and sym in pairs else micro.parse_depth(seeds[sym]["payload"],seeds[sym]["receive_ms"]))} for sym in symbols}
    if pb_capture is None:
        return _evaluate_native_live_flow(staged,scope,flow,seeds,funds,decision)
    from alfa_jit_pb_bridge import live_batch_scope
    with live_batch_scope(pb_capture,scope,pairs,seeds,staged.primary._preflow[1],decision) as batch:
        mixed,depths=batch.project(flow,seeds)
        result=_evaluate_native_live_flow(staged,scope,mixed,depths,funds,decision,pb_batch=batch)
        result['pb_acquisition']={'wss_subscriptions':len(pairs),'seed_gets':pb_capture.seed_count,
            'frames':sum(x.frames for x in pb_capture.streams.values()),
            'source_kind':'PB_ENGINE_BOOK_NOT_BBO_EVENT','clock_offset':'UNKNOWN_NOT_RTT',
            'books':[{'symbol':sym,'version':r.version,'engine_to_receive_ms':r.receive_ms-r.cts_ms,
                'receive_to_native_decision_ms':decision-r.receive_ms,'engine_to_native_decision_ms':decision-r.cts_ms}
                for sym,(_,r) in pairs.items()]}
        return result


def _evaluate_native_live_flow(staged,scope,flow,depths,funds,decision,pb_batch=None):
    cp=staged.checkpoint()
    management=_native_management_projection(staged.primary._book,staged.primary._preflow[6],staged.transfers,scope.nominal_ms)
    control=staged.prepare_control_t1(flow,decision)
    if control['status']!='CONTROL_TRANSFER_EXACT':
        return {'status':control['status'],'preflow_sha256':digest(cp["primary"]["eligible"]),
            'managed_state_sha256':management,'native_gates':{},'complete_parallel_postflow':False,
            'final_lifecycle_sha256':None,'depth_count':len(depths),'funding_count':len(funds),
            'native_admission':None,'actual_performance':'NOT_EVALUATED_CONTROL_TRANSFER'}
    result=staged.primary.evaluate_priority_batch_v2(flow,decision,depth_receipts=depths,funding_receipts=funds,pb_sources=pb_batch)
    complete=False;final_lifecycle=None;depth_gate=None
    if staged.primary._prepared_t1 is not None:
        # Both source binding and full native portfolio continuation remain
        # within the same owned t1 context. PB supersession is HOLD, not swap.
        root,out,updated=staged.resume_prepared_t1(flow,decision)
        complete=True;final_lifecycle=_parallel_final_lifecycle(root)
        from mexc_profit_v168 import PROFILE
        depth_gate=_final_depth_aggregate(out.get('accounts',{}).get(PROFILE))
    return {"status":result["status"],"preflow_sha256":digest(cp["primary"]["eligible"]),
        "managed_state_sha256":management,"native_gates":result,"complete_parallel_postflow":complete,"final_lifecycle_sha256":final_lifecycle,
        "depth_count":len(depths),"funding_count":len(funds),**({} if pb_batch is None else {"pb_engine_priority_count":len(pb_batch.items)}),
        "actual_final_depth_gate":depth_gate,
        "native_admission":None,"actual_performance":"NOT_EVALUATED_FULL_NATIVE_RELEASE"}

def run_native_pair(frame,memory,policy,plan,broker,*,pb_priority=False):
    """Real read-only arm ordering and actual native preflow/gate evaluation.

    The sealed release remains hard OFF until the remaining native live
    portfolio/ALT/final creation and parallel-clock proof is established.
    """
    _require(_read_only_pair_allowed(policy) and _POLICY_SCOPE.get() is policy,"LIVE_NATIVE_PAIR_RELEASE_MISSING")
    _require(type(pb_priority) is bool and (not pb_priority or PB_NATIVE_PAIR_READY),'PB_LIVE_SOURCE_RELEASE_MISSING')
    before=digest(memory);frame_hash=frame.sha256
    # B's genuine native pre-flow rank is frozen before either arm's Depth.
    with open_native_live_arm(frame,memory,policy,plan,broker,"B") as (stage_b,scope_b,deals_b):
        priority=tuple(stage_b.checkpoint()["primary"]["priority_symbols"])
        if not priority:return {"status":"NOT_EVALUATED_EMPTY","native_admission":None}
        broker.declare_priority("A",priority);broker.declare_priority("B",priority)
        _collect_live_arm_depth(broker,"A",plan.symbols,priority,scope_b.nominal_ms)
        # A executes its native preflow after ordinary-roster Depth; B had
        # already staged the same native management/evidence at common t0.
        result_a=run_ordinary_native_A(frame,memory,policy,plan,broker,scope_b.nominal_ms)
        _verify_current_proof_anchor(policy)
        _collect_live_arm_depth(broker,"B",plan.symbols,priority,scope_b.nominal_ms,pb_priority=pb_priority)
        if pb_priority:
            _verify_current_proof_anchor(policy)
            from alfa_jit_live_transport import capture_pb_priority_arm
            with capture_pb_priority_arm(scope_b,stage_b,broker,priority) as captured:
                result_b=_evaluate_native_live_arm(stage_b,scope_b,deals_b,broker,pb_capture=captured)
        else:result_b=_evaluate_native_live_arm(stage_b,scope_b,deals_b,broker)
    _require(digest(memory)==before and frame.sha256==frame_hash,"LIVE_FRAME_MUTATED")
    if result_a["preflow_sha256"]!=result_b["preflow_sha256"]:
        status="NO_PAIR_NATIVE_PREFLOW"
    elif result_a["managed_state_sha256"]!=result_b["managed_state_sha256"]:
        status="NO_PAIR_NATIVE_MANAGEMENT_EVIDENCE"
    elif (result_b.get('complete_parallel_postflow') and result_a.get('final_lifecycle_sha256')!=result_b.get('final_lifecycle_sha256')):
        status='NO_PAIR_NATIVE_FINAL_LIFECYCLE_EVIDENCE'
    else:
        ga=result_a["native_gates"];gb=result_b["native_gates"]
        if not ga.get("native_postflow_ranked_count") and not gb.get("native_postflow_ranked_count"):
            status="NOT_EVALUATED_NO_FINAL_NATIVE_CANDIDATE"
        elif (ga.get("native_postflow_ranked_sha256")!=gb.get("native_postflow_ranked_sha256")
            or ga.get("native_rank_economics_sha256")!=gb.get("native_rank_economics_sha256")
            or (ga.get("native_funded_check") or {}).get("sizing")!=(gb.get("native_funded_check") or {}).get("sizing")):
            status="NO_PAIR_NATIVE_FINAL_RANK_OR_ECONOMICS"
        else:status="HOLD_FULL_NATIVE_LIVE_ADMISSION_AND_PARALLEL"
    return {"status":status,"A":result_a,"B":result_b,"native_admission":None,"actual_performance":"NOT_EVALUATED"}
