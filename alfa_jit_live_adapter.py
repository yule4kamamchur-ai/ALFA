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
    _require(book.get("cycles")==summary.get("cycles") and book.get("admissions",0)==summary.get("admissions",0),"LEDGER_COUNTER_MISMATCH")
    _require(p._primary_budget_enabled() and not p.target10_enabled() and p.independent_shadow._FEED.get() is None
        and not p.candidate_v2.enabled() and p.market_receipts.current() is None,"ACTIVE_PRIVATE_OR_TARGET_MODE")
    _require(os.getenv("ALFA_PRIMARY_DEPTH_LAST","false").lower()=="true"
        and os.getenv("ALFA_PAPER_CAT_A_GUARDS","false").lower()=="true"
        and os.getenv("ALFA_CAT_A_MIN_NET_RR","")=="disabled"
        and os.getenv("ALFA_CAT_A_RELATIVE_OPPOSED","false").lower()=="false","CONFIGURATION_MISMATCH")
    return Policy(expected_policy_sha256,MODE,checkpoint_head,exact_code_head,digest(memory),digest(state),digest(events),updated,_AUTH)


def _verified(policy):
    return type(policy) is Policy and policy.authority is _AUTH and policy.mode==MODE


@contextmanager
def sealed_entrypoint(policy):
    # Only the reviewed one-shot hosted entrypoint calls this. Until native
    # end-to-end release exists it cannot start any market acquisition.
    _require(_verified(policy) and _POLICY_SCOPE.get() is None,"UNSEALED_POLICY")
    _require(FULL_NATIVE_PAIR_READY,"LIVE_NATIVE_PAIR_RELEASE_MISSING")
    token=_POLICY_SCOPE.set(policy)
    try:yield
    finally:_POLICY_SCOPE.reset(token)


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
            and _POLICY_SCOPE.get() is scope.policy and _verified(scope.policy)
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
    _require(_POLICY_SCOPE.get() is policy and _verified(policy) and FULL_NATIVE_PAIR_READY,"UNSEALED_LIVE_COMMON")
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
