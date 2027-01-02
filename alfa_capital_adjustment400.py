"""One owner-authorized PAPER cash withdrawal, independent of trade P&L.

The receipt is immutable and tied to the actual V3 cash / clean evaluation
epoch. Only an ordinary protected persisted scan can create it. Turning the
flag OFF prevents application, not accounting for an executed withdrawal.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import math
import re

KEY='alfa_owner_capital_adjustment_400'
OPERATION='OWNER_20270102_PAPER_BALANCE_400'
SESSION_TS=1798443561982
EPOCH_ID='0ef36bd599ba97efee6708f54c8a0fa9983310a2a493aa7b1144b3daba08db0b'
TARGET=400.
FLAG='ALFA_OWNER_CAPITAL400_ENABLED'
_CTX=ContextVar('alfa_capital400',default=None)
def number(x):
    return type(x) in (int,float) and math.isfinite(x)
def near(a,b):
    return number(a) and number(b) and math.isclose(a,b,rel_tol=0.,abs_tol=1e-7)
def matches(book):
    return (book.get('v172_capital',{}).get('effective_ts')==SESSION_TS
            and book['v172_capital'].get('starting_balance_usdt')==500.
            and book.get('alfa_evaluation_epoch',{}).get('id')==EPOCH_ID)
@contextmanager
def scope(parent,run_id):
    if not isinstance(parent,str) or re.fullmatch('[0-9a-f]{40}',parent) is None or type(run_id) is not int or run_id<=0:
        raise ValueError('Invalid PAPER capital authorization')
    token=_CTX.set((parent,run_id))
    try:yield
    finally:_CTX.reset(token)

def offset(book):
    if KEY not in book:return 0.
    r=book[KEY]
    if (type(r) is not dict or set(r)!={'operation','session_ts','epoch_id','prior_runtime_sha','run_id','applied_ts',
            'balance_before_usdt','balance_after_usdt','adjustment_usdt'}
            or r['operation']!=OPERATION or r['session_ts']!=SESSION_TS or r['epoch_id']!=EPOCH_ID
            or not isinstance(r['prior_runtime_sha'],str) or not re.fullmatch('[0-9a-f]{40}',r['prior_runtime_sha'])
            or type(r['run_id']) is not int or r['run_id']<=0
            or type(r['applied_ts']) is not int or r['applied_ts']<=SESSION_TS
            or not number(r['balance_before_usdt']) or r['balance_before_usdt']<TARGET
            or r['balance_after_usdt']!=TARGET or not near(r['adjustment_usdt'],TARGET-r['balance_before_usdt'])):
        raise ValueError('Invalid PAPER capital receipt')
    return r['adjustment_usdt']

def eligible(book):
    return _CTX.get() is not None and KEY not in book and matches(book)

def apply(book,balance,equity,margin,now):
    permit=_CTX.get()
    if not eligible(book):
        return False
    epoch=book['alfa_evaluation_epoch']
    if (not all(number(x) for x in (balance,equity,margin,book.get('peak'),epoch.get('peak_usdt')))
            or not isinstance(now,int) or now<=SESSION_TS or balance<TARGET or margin<0
            or margin>min(TARGET,equity+TARGET-balance)):
        return False
    delta=TARGET-balance
    book[KEY]=dict(operation=OPERATION,session_ts=SESSION_TS,epoch_id=EPOCH_ID,
        prior_runtime_sha=permit[0],run_id=permit[1],applied_ts=now,balance_before_usdt=balance,
        balance_after_usdt=TARGET,adjustment_usdt=delta)
    # Shift both high-water marks by cash flow, preserving actual drawdown.
    book['peak']+=delta
    epoch['peak_usdt']+=delta
    return True
