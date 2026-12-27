"""Owner-authorized ALFA PAPER pilot: extra veto on new admissions only.

Keep joint V1 for ordinary entries. Scoped intraday reversals use H1/M15. Missing or
inconsistent observation is not approval. No change to primary sizing,
lifecycle, ranking, risk, existing pending reservations, or shadow baseline.
"""
import os
from collections import Counter,defaultdict
from alfa_alt_trend_research import trend_verdict

VERSION='ALFA_ALT_TREND_PAPER_PILOT_1'
CONFLICT='ALFA_ALT_TREND_COUNTER_UNCONFIRMED'
UNAVAILABLE='ALFA_ALT_TREND_CONTEXT_UNAVAILABLE'
MARKER='alt_trend_paper_pilot'

def enabled():
    return os.getenv('ALFA_ALT_TREND_PAPER_PILOT')=='true'

def filter_pool(candidates,frames,now,*,active):
    """Return subset, explicit reason by object identity, per-scan diagnostics.
    No mutation or copies of candidates; blocked candidates remain in Shadow.
    """
    report=dict(version=VERSION,mode='PAPER_ENTRY_FILTER' if active else 'DISABLED',
                checked=0,passed=0,blocked_conflict=0,blocked_unknown=0,
                symbols={},automatic_promotion=False)
    import atlas_intraday as pilot
    from atlas_roster import NAMES
    import atlas_passive_gates as passive
    scope=pilot._SCOPE.get()
    scoped=scope is not None
    coexist=(scoped and scope.get('coexistence') is True and
             scope.get('nominal_ms')==now and pilot.coexistence_window(now))
    exclusive=scoped and not coexist
    if not active and not scoped:return list(candidates),{},report
    kept=[];blocked={};by=defaultdict(Counter)
    for c in candidates:
        report['checked']+=1
        sym=str(c.get('symbol') or 'UNKNOWN')
        by[sym]['checked']+=1
        if scoped and sym in NAMES and sym not in scope.get('radar',()):
            blocked[id(c)]='ATLAS_OUTSIDE_LIQUID_RADAR'
            report['blocked_radar']=report.get('blocked_radar',0)+1
            by[sym]['blocked_radar']+=1
            continue
        if exclusive and (not active or not pilot.verified(c,now)):
            blocked[id(c)]='LEGACY_SHADOW_ONLY'
            report['legacy_excluded']=report.get('legacy_excluded',0)+1
            continue
        if coexist and (not active or (pilot.looks_adaptive(c) and not pilot.verified(c,now))
                        or (not pilot.looks_adaptive(c) and not pilot.legacy_allowed(c))):
            blocked[id(c)]='ATLAS_COEXISTENCE_ROUTE_BLOCKED'
            report['blocked_conflict']+=1;by[sym]['blocked_conflict']+=1
            continue
        # Only new admissions in the protected primary scan. Do not consume
        # a cooldown from a nomination, Shadow probe or another candidate.
        if scoped and pilot.cooling(scope.get('book',{}),c,now):
            blocked[id(c)]='ATLAS_SYMBOL_SIDE_COOLDOWN_6H'
            report['blocked_cooldown']=report.get('blocked_cooldown',0)+1
            by[sym]['blocked_cooldown']+=1
            continue
        reason=UNAVAILABLE
        authenticated=False
        fresh=None
        try:
            ctx=c.get('v178_context') or {};frozen=ctx.get('alt_trend_v1')
            fresh=trend_verdict(frames.get(sym),c.get('side'),ctx,now)
            # Validate frozen placement-time verdict against current cycle.
            if fresh.get('status')=='OBSERVED' and fresh==frozen:
                authenticated=True
                if pilot.marked(c):
                    reason=None if pilot.reversal(c,fresh,now) else CONFLICT
                elif fresh.get('joint_retest')=='PASS':reason=None
                elif fresh.get('joint_retest')=='SKIP':reason=CONFLICT
        except Exception:
            pass
        # Only an authentic directional Legacy verdict may become passive.
        # Missing/invalid evidence, Adaptive thesis and scope/route guards stay active.
        legacy=coexist and not pilot.looks_adaptive(c)
        bypass=(legacy and authenticated and reason is not None and
                fresh.get('joint_retest') in ('SKIP','UNKNOWN') and
                passive.enabled(passive.TREND,now))
        if legacy and authenticated:
            classification=(passive.PASS if reason is None else
                            passive.BLOCK if reason==CONFLICT else passive.UNKNOWN)
            passive.observe(c,now,passive.TREND,classification,reason,proof=fresh,bypassed=bypass)
        elif scoped and pilot.marked(c):
            passive.observe(c,now,passive.TREND,passive.UNKNOWN,'NOT_APPLICABLE_ADAPTIVE_MODEL')
        if bypass:
            k='passive_'+('would_block' if reason==CONFLICT else 'unknown')
            report[k]=report.get(k,0)+1;by[sym][k]+=1
        if reason is None or bypass:
            kept.append(c);report['passed']+=1;by[sym]['passed']+=1
        else:
            blocked[id(c)]=reason
            k='blocked_conflict' if reason==CONFLICT else 'blocked_unknown'
            report[k]+=1;by[sym][k]+=1
    report['symbols']={s:dict(x) for s,x in by.items()}
    return kept,blocked,report

def annotate_pass(c,now):
    """Only a PASS tag, not a fill. Actual PAPER history persists this
    additive context via the existing position/closure audit fields."""
    import atlas_intraday as pilot
    if pilot.marked(c):
        c['v178_context']={**c['v178_context'],'intraday_filter':pilot.MODEL}
        return
    c['v178_context']={**c['v178_context'],MARKER:
                       dict(version=VERSION,status='PASSED_ADMISSION_FILTER',decision_ts=now)}

def apply_diagnostics(before,after,blocked,diag):
    """Label rejections accurately; don't change any trading input.
    A route with another surviving variant is not incorrectly marked blocked.
    """
    survivors={(c.get('symbol'),c.get('v167_route')) for c in after}
    for c in before:
        reason=blocked.get(id(c))
        if not reason:continue
        sym=c.get('symbol');route=c.get('v167_route')
        d=diag.setdefault(sym,{})
        rj=d.setdefault('rejections',[])
        if reason not in rj:rj.insert(0,reason)
        if (sym,route) not in survivors and route:
            d.setdefault('entry_routes',{})[route]=reason

def paper_results(hist,active):
    """Attribution only: actual positions tagged at passage, retained ledger
    history only. Never use these metrics to auto-switch the strategy."""
    def tagged(a):
        marker=(a.get('v178_context') or {}).get(MARKER) or {}
        placed=a.get('placed_ts')
        return (marker.get('version')==VERSION and marker.get('status')=='PASSED_ADMISSION_FILTER'
                and type(placed) is int and marker.get('decision_ts')==placed)
    closed=[h for h in hist if tagged(h)]
    net=[h['net_usd'] for h in closed]
    gp=sum(v for v in net if v>0);gl=-sum(v for v in net if v<0)
    return dict(retained_history_only=True,closed=len(net),wins=sum(v>0 for v in net),
                net_usdt=round(sum(net),8),wr_pct=100*sum(v>0 for v in net)/len(net) if net else None,
                pf=gp/gl if gl>0 else None,open=sum(tagged(a) and a.get('phase')=='OPEN' for a in active),
                pending=sum(tagged(a) and a.get('phase')=='PENDING_LIMIT' for a in active))
