"""Isolated native Shadow A comparison, same frozen market cycle, no network."""
from copy import deepcopy
import json
import logging


def report(book,start):
    def rows(suffix):
        for slot in book.get('_v167_slots',()):
            items=book.get(slot+suffix)
            for x in ([items] if suffix=='_active' else items or []):
                if x and (x.get('placed_ts') or x.get('opened_ts') or 0)>=start:
                    yield x
    result={}
    for kind in ('MARKET','LIMIT'):
        closed=[h for h in rows('_history') if h.get('route')==kind]
        active=[a for a in rows('_active') if a.get('order_type')==kind]
        misses=sum(1 for _ in rows('_unfilled')) if kind=='LIMIT' else 0
        filled=len(closed)+sum(a.get('phase')=='OPEN' for a in active)
        orders=len(closed)+len(active)+misses
        vals=[h['net_usd'] for h in closed]
        wins=sum(v>0 for v in vals)
        loss=-sum(v for v in vals if v<0)
        result[kind]=dict(orders=orders,filled=filled,unfilled=misses,closed=len(vals),wins=wins,
            fill_pct=round(100*filled/orders,2) if orders else None,
            win_pct=round(100*wins/len(vals),2) if vals else None,
            net_usdt=round(sum(vals),4),net_r=round(sum(h['net_r'] for h in closed),4),
            profit_factor=round(sum(v for v in vals if v>0)/loss,3) if loss else None)
    return result


def compare(root,sc,state,inputs,flow,book,summary):
    import mexc_profit_v168 as engine
    from alfa_target10_shadow import policy
    from alfa_decision_audit import capture_private
    from mexc_storage_v1716 import STAGE
    now=state['updated_ts']
    key='atlas_legacy_comparison_v1'
    try:
        old=root.get(key,{})
        start=old.get('start',now)
        b=deepcopy(old.get('shadow',{}))
        if now<=old.get('last',0):
            raise ValueError('duplicate comparison')
        with policy('A'),capture_private():
            other=engine.update(sc,b,deepcopy(state),deepcopy(inputs),allow_new=True,flow=deepcopy(flow))
        if other['asof_ts']!=now or summary['asof_ts']!=now:
            raise ValueError('cycle skew')
        # Keep independent simulation state only. Never publish raw feed or trace.
        b.pop('last_summary',None)
        b.pop(STAGE,None)
        for k in ('v168_probe_history','v168_probe_unfilled'):
            if k in b:b[k]=b[k][-60:]
        snapshot=dict(start=start,last=now,shadow=b,cycles=old.get('cycles',0)+1)
        output=dict(status='PAIRED',since_ms=start,asof_ms=now,paired_cycles=snapshot['cycles'],
                    window='RETAINED_SINCE_SWITCH',shadow_policy='A',same_feed=True,
                    adaptive_paper=report(book,start),legacy_shadow=report(b,start))
        json.dumps((snapshot,output),allow_nan=False)
        root[key]=snapshot
        summary['strategy_comparison']=output
    except Exception as exc:
        logging.exception('Isolated legacy comparison failed')
        summary['strategy_comparison']=dict(status='UNPAIRED',asof_ms=now,error=type(exc).__name__)
