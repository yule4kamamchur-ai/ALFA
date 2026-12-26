"""Detached OFF-only policy prototype. No HTTP, credential, or CLI implementation.
Caller must supply proof from trusted in-process/workflow outcome sources.
No trading state is read or changed; no code in main imports this module.
"""
from dataclasses import dataclass
import re

REPO='yule4kamamchur-ai/ALFA'
REPO_ID='1503999681'
REF='refs/heads/control/atlas-paper-combined-off'
PATH='/repos/'+REPO+'/git/ref/heads/control/atlas-paper-combined-off'
CREATE='/repos/'+REPO+'/git/refs'


def sha(s):
    return type(s) is str and re.fullmatch('[a-f0-9]{40}',s) is not None

@dataclass(frozen=True)
class Scope:
    # Trusted workflow context only, not scanner logs or market JSON.
    repo: str
    repo_id: str
    ref: str
    event: str
    run_id: str
    attempt: int
    protected: bool
    persist: bool
    ordinary: bool
    native_started: bool
    reviewed_sha: str
    event_sha: str
    checkout_sha: str

    def allowed(self):
        return (self.repo==REPO and self.repo_id==REPO_ID and self.ref=='refs/heads/main'
                and self.event=='workflow_dispatch' and type(self.run_id) is str
                and re.fullmatch('[1-9][0-9]*',self.run_id) is not None
                and type(self.attempt) is int and self.attempt==1
                and self.protected is True and self.persist is True
                and self.ordinary is True and self.native_started is True
                and sha(self.reviewed_sha) and sha(self.event_sha) and sha(self.checkout_sha))

@dataclass(frozen=True)
class Policy:
    enabled: bool=False
    # Requires explicit later owner decision: no default numeric threshold.
    rate_429_threshold: int|None=None

@dataclass(frozen=True)
class Evidence:
    scan_outcome: str
    persist_outcome: str
    health_status: str|None=None
    # Versioned exact aggregate emitted directly by MarketSession, no log parsing.
    transport: dict|None=None
    # Trusted typed validators; mere absence of telemetry is never FAIL.
    protected_invariant: str='UNKNOWN' # FAIL only from exact validator
    leak: str='UNKNOWN'                # CONFIRMED only from explicit verified proof


def observed_429(report):
    """Return actual response count and suppressed prewire count, or UNKNOWN.
    Only complete typed aggregate counters, never residual string/log errors.
    """
    try:
        if type(report) is not dict or report['version']!='ALFA_PUBLIC_MARKET_KEEPALIVE_V1':return None
        total=report['totals']
        if type(total) is not dict or set(total)!={'INITIAL','JIT'}:return None
        actual=blocked=calls=0
        required={'calls','wire_attempted','wire_sent','reused','http_429','api_429','cooldown_no_wire','timeout'}
        for t in total.values():
            if type(t) is not dict or set(t)!=required or any(type(v) is not int or v<0 for v in t.values()):return None
            c,attempted,sent,used,http,api,skip,timeout=(t[k] for k in ('calls','wire_attempted','wire_sent','reused','http_429','api_429','cooldown_no_wire','timeout'))
            if not (http+api<=sent<=attempted<=c and used<=sent and skip<=c-attempted and timeout<=c):return None
            actual+=http+api;blocked+=skip;calls+=c
        if type(report['observed']) is not int or report['observed']!=calls:return None
        return actual,blocked
    except (KeyError,TypeError):return None


def decide(scope,policy,evidence):
    if type(scope) is not Scope or type(policy) is not Policy or type(evidence) is not Evidence or not scope.allowed():return 'OUT_OF_SCOPE',None
    if policy.enabled is not True:return 'OFF',None
    # Mismatch only when all exact identities are present and trusted.
    if scope.reviewed_sha!=scope.event_sha or scope.event_sha!=scope.checkout_sha:return 'STOP','SOURCE_SHA_MISMATCH'
    if evidence.scan_outcome=='failure' or (evidence.scan_outcome=='success' and evidence.persist_outcome=='failure'):return 'STOP','ON_CYCLE_FAILED'
    if evidence.protected_invariant=='FAIL':return 'STOP','PROTECTED_INVARIANT_FAILED'
    if evidence.leak=='CONFIRMED':return 'STOP','CONFIRMED_LEAK'
    n=observed_429(evidence.transport)
    if n is None:return 'OBSERVE','TELEMETRY_UNKNOWN'
    actual,blocked=n
    if actual>=2 and blocked>0 and evidence.health_status in ('FAILED_DATA','DEGRADED'):
        threshold=policy.rate_429_threshold
        if type(threshold) is int and threshold>=2 and actual>=threshold:return 'STOP','REPEATED_ACTUAL_429'
        return 'OBSERVE','CONFIRMED_429_CLUSTER_POLICY_NOT_ENABLED'
    return 'OBSERVE',None


def _valid_existing(status,body):
    return status==200 and type(body) is dict and body.get('ref')==REF and type(body.get('object')) is dict and body['object'].get('type')=='commit' and sha(body['object'].get('sha'))


def apply(scope,policy,evidence,request):
    """Fixture-only injected request(method,path,body)->(status,body).
    No real request adapter shipped. One POST maximum, exact constant ref.
    Never update/delete an existing ref. Verify after ambiguous response.
    """
    verdict,reason=decide(scope,policy,evidence)
    if verdict!='STOP':return verdict,reason
    try: status,body=request('GET',PATH,None)
    except Exception:return 'STOP_UNCONFIRMED',reason
    if _valid_existing(status,body):return 'STOP_ALREADY_SET',reason
    if status!=404:return 'STOP_UNCONFIRMED',reason
    try: request('POST',CREATE,{'ref':REF,'sha':scope.reviewed_sha})
    except Exception:pass # one attempt only; read back exact ref
    try: status,body=request('GET',PATH,None)
    except Exception:return 'STOP_UNCONFIRMED',reason
    return ('STOP_CONFIRMED' if _valid_existing(status,body) else 'STOP_UNCONFIRMED'),reason
