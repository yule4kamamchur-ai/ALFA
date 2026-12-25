"""Detached OFF-only JIT Depth measurement contract, not a trading adapter.

The native seven-symbol flow, active management and nominal decision clock remain
untouched. Inputs are offline fixture or separately authorized recorded evidence;
no transport, scanner, environment knob, mutation, or executable admission.
A future caller must create authenticated native receipts and re-run all price/
flow/time-dependent gates; this prototype deliberately never grants an order.
"""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import re

MAX_AGE_MS=2000
LIMITER_MS=140
MAX_EXTRA=2
BASE='https://api.mexc.com/api/v1/contract/depth/'
SYMBOL=re.compile(r'^[A-Z0-9]{1,24}_USDT$')
REQUIRED_GATES=('source','signal','flow','btc','alt_trend','weak_route','final_sizing',
                'category_a','final_floor','quiet_hours','slots','margin','liquidation')
IDENTITY=('symbol','side','order_type','entry','stop','tp','signal_id','signal_event_key')
REBUILD_REQUIRED=('native_rebuild','flow','btc','rank','signal','quote','liquidation',
                  'funding','cost','size','gross_rr','net_rr','net_tp','category_a',
                  'risk','slots','margin','quiet_hours','target_provenance')


def enabled():
    return False


def _ts(x):
    return type(x) is int and 10**12<=x<10**13


def _num(x):
    if type(x) not in (int,float,str) or len(str(x))>40:
        raise ValueError('INVALID_NUMBER')
    try:
        d=Decimal(str(x))
    except InvalidOperation:
        raise ValueError('INVALID_NUMBER')
    if not d.is_finite() or d<=0:
        raise ValueError('INVALID_NUMBER')
    return d


def _sym(s):
    return type(s) is str and SYMBOL.fullmatch(s) is not None


def _candidate(c):
    if type(c) is not dict or not _sym(c.get('symbol')) or type(c.get('side')) is not int or c['side'] not in (-1,1) or c.get('order_type') not in ('LIMIT','MARKET'):
        return False
    if not all(type(c.get(k)) is str and c[k] for k in ('signal_id','signal_event_key')):
        return False
    try:
        e,sl,tp,b,a=(_num(c.get(k)) for k in ('entry','stop','tp','bid','ask'))
        side=c['side']
        return b<a and side*(e-sl)>0 and side*(tp-e)>0
    except (ValueError,ArithmeticError):
        return False


def plan(native_ranked):
    """Select at most two distinct symbols in provided native final rank order.

    Only the explicit synthetic/recorded FINAL_PREFLIGHT receipt seam is supported.
    This is NOT proof that caller input is native or passed real gates.
    Replacements are deliberately excluded; actual PAPER is never advanced.
    """
    out=[];seen=set()
    for r in native_ranked:
        if type(r) is not dict or r.get('stage')!='FINAL_PREFLIGHT' or r.get('replacement') is not False:
            continue
        c=r.get('candidate');g=r.get('gates')
        if not _candidate(c) or type(g) is not dict or any(g.get(k) is not True for k in REQUIRED_GATES):
            continue
        if not _ts(r.get('nominal_ms')) or c['symbol'] in seen:
            continue
        seen.add(c['symbol']);out.append(deepcopy(r))
        if len(out)==MAX_EXTRA:break
    return out


def _age(depth,receive,decision):
    if not all(_ts(x) for x in (depth,receive,decision)) or not depth<=receive<=decision:
        return None
    return dict(source_to_receive_ms=receive-depth,receive_to_decision_ms=decision-receive,
                source_to_decision_ms=decision-depth, fresh=decision-depth<=MAX_AGE_MS)


def _book(payload,symbol):
    if type(payload) is not dict or payload.get('success') is not True or type(payload.get('code')) is not int or payload['code']!=0:
        raise ValueError('BAD_API_ENVELOPE')
    p=payload.get('data')
    if type(p) is not dict or p.get('symbol',symbol)!=symbol or not _ts(p.get('timestamp')) or type(p.get('version')) is not int or p['version']<=0:
        raise ValueError('BAD_DEPTH_METADATA')
    def side(key):
        rows=p.get(key)
        if type(rows) is not list or not 0<len(rows)<=10:raise ValueError('BAD_DEPTH_LEVELS')
        levels=[]
        for r in rows:
            if type(r) is not list or len(r)!=3:raise ValueError('BAD_DEPTH_LEVEL')
            q,n,k=map(_num,r)
            if k!=k.to_integral_value():raise ValueError('INVALID_ORDER_COUNT')
            levels.append((q,n))
        if len({q for q,_ in levels})!=len(levels):raise ValueError('DUPLICATE_PRICE')
        return levels
    bid=max(side('bids'));ask=min(side('asks'))
    if bid[0]>=ask[0]:raise ValueError('CROSSED_BOOK')
    return p['timestamp'],bid,ask


def evaluate(native_ranked, late_receipts, *, last_baseline_wire_ms=None, offline=False):
    """Compare frozen baseline and late source ages, no requests or admissions.

    Explicit offline only. Receipts must be in request order (not completion
    order), from exactly the planned symbols and URL; a 429 ends the batch.
    Observed clock spacing is checked, not asserted to prove the native limiter.
    Missing marks, time or dependencies are UNKNOWN. New BBO -> full native
    rebuild on future cycle, never revise an already-formed candidate.
    """
    report=dict(status='OFF',planned=0,receipts=0,rows=[],native_admissions=None,
                execution='UNKNOWN',actual_performance='NOT_EVALUATED',max_extra_requests=MAX_EXTRA)
    if offline is not True:return report
    picked=plan(native_ranked)
    report.update(status='OFFLINE_MEASUREMENT_ONLY',planned=len(picked))
    if not picked:
        report['status']='NOT_EVALUATED_NO_FINAL_PREFLIGHT'
        return report
    if type(late_receipts) is not list or len(late_receipts)>len(picked) or not _ts(last_baseline_wire_ms):
        report['status']='UNKNOWN_REQUEST_BUDGET_OR_CLOCK';return report
    last=last_baseline_wire_ms
    for i,r in enumerate(late_receipts):
        c=picked[i]['candidate'];sym=c['symbol'];nominal=picked[i]['nominal_ms']
        row=dict(symbol=sym,identity=[c[k] for k in IDENTITY],nominal_ms=nominal,
                 baseline=None,late=None,status='UNKNOWN')
        report['rows'].append(row);report['receipts']+=1
        if type(r) is not dict or r.get('url')!=BASE+sym+'?limit=10' or r.get('redirected') is not False or r.get('attempts')!=1 or type(r.get('attempts')) is not int:
            row['status']='UNKNOWN_TRANSPORT';break
        q,w,rx,decision=(r.get(k) for k in ('queue_ms','wire_ms','receive_ms','decision_ms'))
        if not all(_ts(x) for x in (q,w,rx,decision)) or not nominal<=q<=w<=rx<=decision or w-last<LIMITER_MS:
            row['status']='UNKNOWN_REQUEST_CLOCK_OR_LIMITER';break
        last=w;row['transport']={'queue_to_wire_ms':w-q,'wire_to_receive_ms':rx-w}
        base_decision=picked[i].get('decision_ms')
        row['baseline']=_age(picked[i].get('depth_ts'),picked[i].get('depth_received_ts'),base_decision)
        if not row['baseline'] or not picked[i]['depth_received_ts']<=nominal<=base_decision<=q:
            row['status']='UNKNOWN_BASELINE_CLOCK';break
        if type(r.get('http_status')) is not int:row['status']='UNKNOWN_HTTP';break
        if r['http_status']==429:
            row['status']='HTTP_429_STOP_NO_RETRY'
            if i+1<len(late_receipts):report['status']='INVALID_RECEIPTS_AFTER_429'
            break
        if r['http_status']!=200:row['status']='UNKNOWN_HTTP';break
        try:
            ds,b,a=_book(r.get('payload'),sym)
            age=_age(ds,rx,decision);row['late']=age
            if not age:row['status']='UNKNOWN_DEPTH_CLOCK';continue
            if not age['fresh']:row['status']='STALE_DEPTH';continue
            # Native candidate geometry and quote are immutable at its nominal time.
            if b[0]!=_num(c['bid']) or a[0]!=_num(c['ask']):
                row['status']='NEED_NATIVE_REBUILD_BBO';continue
            row['displayed_bid_contracts']=str(b[1]);row['displayed_ask_contracts']=str(a[1])
            m=picked[i].get('liquidation_mark')
            if type(m) is not dict or m.get('symbol')!=sym or not _ts(m.get('asof_ms')) or not m['asof_ms']<=nominal<=decision or decision-m['asof_ms']>60000:
                row['status']='UNKNOWN_MARK';continue
            if _num(m.get('bid'))!=b[0] or _num(m.get('ask'))!=a[0]:
                row['status']='NEED_NATIVE_REBUILD_MARK';continue
            # Source age is not execution or fresh revalidation of nominal gates.
            # Native fresh proof, coherent future decision clock and every
            # dependency below remain deliberately unimplemented here.
            row['status']='NATIVE_REVALIDATION_REQUIRED'
            row['missing_native_revalidation']=list(REBUILD_REQUIRED)
        except (ValueError,ArithmeticError):
            row['status']='UNKNOWN_DEPTH_OR_MARK'
    return report


def native_partial_recheck(preflight,book,baseline_flow,late_receipt,*,last_baseline_wire_ms=None,offline=False):
    """Actual native pure checks on detached copies; deliberately not full JIT.

    No new clock is assigned to the frozen candidate or book. Nominal sizing is
    independently replayed for A/B, and time-dependent checks use separate wall
    decision time. Unknown rank/BTC/native-ALT provenance remains a HOLD.
    Caller provides a synthetic/recorded preflight specimen, not a native receipt.
    """
    if offline is not True:return {'status':'OFF'}
    import mexc_profit_v168 as p
    import mexc_signal_gate_v176 as v176
    import mexc_microstructure_v164 as micro
    import alfa_primary_liquidation as liq

    measurement=evaluate([preflight],[late_receipt],last_baseline_wire_ms=last_baseline_wire_ms,offline=True)
    if not measurement['rows'] or measurement['rows'][0]['status']!='NATIVE_REVALIDATION_REQUIRED':
        return {'status':'UNKNOWN_NATIVE_RECHECK_MEASUREMENT','admission':None,'measurement':measurement}
    a=deepcopy(preflight);c=a.get('candidate');nominal=a.get('nominal_ms')
    actual=late_receipt.get('decision_ms')
    result={'status':'NATIVE_REVALIDATION_REQUIRED','nominal_ms':nominal,'actual_ms':actual,
            'execution':'UNKNOWN','admission':None,'native_checks':{}}
    checks=result['native_checks']
    try:
        if not plan([a]) or not p._primary_budget_enabled() or p.candidate_v2.enabled() or p.alt_horizon.active() or not _ts(actual) or actual<nominal or book.get('_v168_asof')!=nominal:
            result['status']='UNKNOWN_NATIVE_SCOPE';return result
        if c.get('primary_target_origin') not in ('NATIVE_BASE','NATIVE_DETECTOR'):
            result['status']='NATIVE_ALT_REISSUE_REQUIRED';return result
        # Same closed-bar epoch only; a new bar requires a fresh candidate.
        quote=c.get('quote_ts');signal=c.get('signal_known_ts')
        if not _ts(quote) or not _ts(signal) or not signal<=nominal or not quote<=nominal or actual-quote>60000 or actual//60000!=nominal//60000:
            result['status']='NEED_NATIVE_REBUILD_CLOCK';return result
        if p.is_quiet_hours(nominal) or p.is_quiet_hours(actual):
            result['status']='NATIVE_QUIET_HOURS';return result
        if not p.cat_a.guards_enabled() or not v176.freshness_enabled() or not v176.flow_enabled():
            result['status']='UNKNOWN_NATIVE_GATE_CONFIGURATION';return result
        ds,bbo_bid,bbo_ask=_book(late_receipt['payload'],c['symbol'])
        rx=late_receipt['receive_ms'];late_age=_age(ds,rx,actual)
        if not late_age or not late_age['fresh'] or bbo_bid[0]!=_num(c['bid']) or bbo_ask[0]!=_num(c['ask']):
            result['status']='NEED_NATIVE_REBUILD_DEPTH';return result
        # Strictly require fresh original trade tape. Never use a depth-only
        # snapshot's native missing-flow permissiveness as execution evidence.
        if (baseline_flow.get('depth_ts')!=a.get('depth_ts') or baseline_flow.get('depth_received_ts')!=a.get('depth_received_ts')):
            result['status']='UNKNOWN_BASELINE_PAIR';return result
        latest=micro.fresh({**baseline_flow,**micro.parse_depth(late_receipt['payload'],rx)},actual)
        base=micro.fresh(baseline_flow,nominal)
        needed=('trade_ts','trade_received_ts','trade_count','trade_imbalance','depth_ts','depth_received_ts','best_bid','best_ask')
        if not all(k in latest and latest[k] is not None and k in base and base[k] is not None for k in needed):
            result['status']='UNKNOWN_NATIVE_FLOW';return result
        if any(_num(snap[k])!=_num(c[q]) for snap in (base,latest) for k,q in (('best_bid','bid'),('best_ask','ask'))):
            result['status']='NEED_NATIVE_REBUILD_BBO';return result
        reports=[]
        for snap,decision in ((base,nominal),(latest,actual)):
            cb=deepcopy(c);bk=deepcopy(book)
            g=v176.check(cb,snap,bk,decision);cap=p.budget(bk)
            report={'v176':g,'slots':p.risk_slots(bk,decision,cap)['free_slots']}
            reports.append(report)
            if not g.get('ok') or not report['slots'] or bk.get(p.slot(cb['symbol'])+'_active'):
                report['status']='NATIVE_FLOW_OR_SLOT_REJECT';continue
            # All native funded gates on the original nominal time, not a new
            # retrospective entry. Actual wall-clock liquidation is separate.
            z=p.size(cb,bk,cap,primary_final=True)
            if z is None:
                report.update(status='NATIVE_SIZE_REJECT',reason=cb.get('alpha_execution_reason'));continue
            cb['sizing']=z
            cat_ok,cat_result=p._cat_a_admit_check(bk,cb,decision)
            gross=p._primary_final_gross_reason(cb['entry'],cb['stop'],cb['tp'],cb['side'])
            floor=p._primary_final_floor_reason(cb,z.get('v168_net_tp_usd'))
            rr=p._primary_final_rr_reason(z.get('portfolio_reserved_risk_usd'),z.get('v168_net_tp_usd'))
            # Native final sizing stores the exact typed quantity in its leverage witness.
            qz=z['primary_leverage_witness']['quantity']
            liq_reason,proof=liq.verify(cb,qz,z['v168_leverage'],decision,p.price_cost,z['v168_funding_reserve_rate'],
                        primary_leverage_cap=p.PRIMARY_MAX_LEVERAGE)
            report.update(sizing=z,category_a=cat_result,gross=gross,net_rr=rr,net_tp=floor,liquidation=liq_reason,
                          liquidation_proof=proof,status='NATIVE_PARTIAL_PASS' if cat_ok and not any((gross,rr,floor,liq_reason)) and proof else 'NATIVE_PARTIAL_REJECT')
        checks.update(baseline=reports[0],jit=reports[1])
        result['nominal_financial_parity']=bool(reports[0].get('status')==reports[1].get('status')=='NATIVE_PARTIAL_PASS' and
                                        reports[0]['sizing']==reports[1]['sizing'])
        result['unverified_dependencies']=['full_rank_rebuild','BTC_pressure','alt_trend_at_actual','native_candidate_rebuild',
            'actual_reservations_and_budget_recheck','fresh_native_mark_and_funding_source','last_closed_bar_receipt',
            'actual_consumed_identity_and_full_target_proof','executable_size_and_fill_chronology']
        return result
    except (AttributeError,KeyError,ValueError,TypeError,ArithmeticError) as exc:
        result['status']='UNKNOWN_NATIVE_RECHECK';result['error_type']=type(exc).__name__;return result
