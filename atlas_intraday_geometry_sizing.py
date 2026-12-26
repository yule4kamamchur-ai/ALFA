"""Detached native sizing observer for the explicit atlas geometry A/B.

The ordinary trading system never imports or invokes this context. It observes
existing calls (not extra trials), preserving all inputs/outputs. It is intended
only for a single-threaded offline replay with already available native data.
No raw candidate data is emitted by the aggregate receipt.
"""
from contextlib import contextmanager
from decimal import Decimal
from os import getenv
from unittest.mock import patch

import atlas_intraday_geometry as geometry


def _x10_margin_bound(fields, last):
    """Prove the next contract step fails allocation, not risk/venue/scale.

    This is a sizing-constraint witness, *not* a proof that higher leverage
    would pass liquidation or other downstream requirements.
    """
    try:
        e,stop,risk_cap,nb,cost,spec,z=last
        d=lambda x:Decimal(str(x))
        e,stop,risk_cap,nb,cost=map(d,(e,stop,risk_cap,nb,cost))
        # Liquidation resizing may evaluate a different last trial from the
        # final selected safe quantity. Only classify an exact final witness.
        for native,reported in (('contracts','contracts'),('contract_step','step'),
                                ('contract_size','contract_size'),('qty','qty'),
                                ('notional','notional')):
            if d(z[native])!=d(fields[reported]):
                return False
        net=d(fields['net_tp'])
        if not net.is_finite() or not net<d(10):
            return False
        nxt=d(z['contracts'])+d(z['contract_step'])
        qty=nxt*d(z['contract_size'])
        next_notional=qty*e
        if next_notional<=nb or nxt>d(spec['maxVol']):
            return False
        if qty*(abs(e-stop)+cost*(e+stop))>risk_cap:
            return False
        allocation=d(fields['allocation'])
        available_notional=d(fields['notional_cap'])-d(fields['reserved_notional'])
        loss=d(fields['loss_cost_per_unit'])
        if next_notional>available_notional:
            return False
        # Native allocation cap at 10x including stressed loss costs.
        return next_notional/d(10)+qty*loss>allocation
    except (KeyError,TypeError,ValueError,ArithmeticError,OverflowError):
        return False


@contextmanager
def native_sizing_observer(*, detached=False):
    """Record only actual final native adaptive calls during explicit A/B."""
    if detached is not True or not geometry.observing() or getenv('GITHUB_ACTIONS')=='true':
        raise ValueError('detached research receipt required')
    import atlas_intraday as pilot
    import mexc_profit_v168 as engine
    size=engine.size
    trial_fn=engine._size_at_leverage
    contract=engine.contract_size
    fields=engine.candidate_v2.fields
    trial_stack=[]
    size_stack=[]

    def observed_fields(c,**kw):
        result=fields(c,**kw)
        if trial_stack and trial_stack[-1]['candidate'] is c:
            trial_stack[-1]['fields'].update(kw)
        return result

    def observed_contract(*args,**kwargs):
        result=contract(*args,**kwargs)
        if trial_stack and len(args)>=6:
            z=result[0]
            if type(z) is dict and 'contracts' in z:
                # Store only within the synchronous trial, then discard.
                trial_stack[-1]['last']=(*args[:5],dict(args[5]),dict(z))
        return result

    def observed_trial(c,*args,**kwargs):
        if not size_stack or not size_stack[-1]['observe']:
            return trial_fn(c,*args,**kwargs)
        row=dict(candidate=c,fields={},last=None)
        trial_stack.append(row)
        try:
            result=trial_fn(c,*args,**kwargs)
        finally:
            trial_stack.pop()
        lev=kwargs.get('selected_leverage')
        if type(lev) is int:
            size_stack[-1]['trials'][lev]=dict(reason=c.get('alpha_execution_reason') if result is None else 'PASS',
                    net_tp=row['fields'].get('net_tp'),margin_bound=_x10_margin_bound(row['fields'],row['last']) if lev==10 else False)
        return result

    def observed_size(c,book,*args,**kwargs):
        observe=False
        try:
            observe=(kwargs.get('primary_final') is True and not kwargs.get('research',False)
                    and kwargs.get('target10_override') is None
                    and engine.independent_shadow.current_policy() is None
                    and engine._primary_budget_enabled() and pilot.marked(c)
                    and geometry.calm(c['trail_atr_m5'],c['entry'])
                    and 0<c['risk']/c['entry']<.008)
        except (TypeError,KeyError,ValueError,ArithmeticError):
            pass
        row=dict(observe=observe,trials={})
        size_stack.append(row)
        try:
            result=size(c,book,*args,**kwargs)
        finally:
            size_stack.pop()
        if observe:
            event=(c.get('signal_event_key'),c.get('entry'),c.get('stop'),c.get('tp'))
            now=book.get('_v168_asof')
            order=c.get('order_type','UNKNOWN')
            note=lambda reason:geometry.note(now,event,order,'NATIVE_SIZE',reason)
            note('EVALUATED')
            if result is not None:
                note('PASS')
            else:
                at10=row['trials'].get(10)
                tp=[r for r in row['trials'].values() if r['reason']=='ALFA_PRIMARY_NET_TP_LT_10']
                if tp:
                    note('NET_TP_LT_10_TRIAL')
                if at10 and at10['reason']=='ALFA_PRIMARY_NET_TP_LT_10':
                    note('X10_NET_TP_LT_10')
                    note('X10_MARGIN_BOUND_TP_LT_10' if at10['margin_bound'] else 'X10_MARGIN_BINDING_UNPROVEN')
                elif at10:
                    note('X10_OTHER_REJECT')
                else:
                    note('X10_NOT_EVALUATED')
                if not tp:
                    note('OTHER_OR_UNKNOWN')
        return result

    with patch.object(engine,'size',observed_size),patch.object(engine,'_size_at_leverage',observed_trial),\
         patch.object(engine,'contract_size',observed_contract),patch.object(engine.candidate_v2,'fields',observed_fields):
        yield
