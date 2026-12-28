"""One explicitly requested PAPER cash/session reset, never an exchange order.
Keep complete historical/learning rows in the normal book; reset only cash and
presentation counters. Ordinary scans cannot initiate a reset.
"""
from copy import deepcopy
import math
import os
import re
import hashlib
import json
import mexc_universe_v1718 as universe
import mexc_manual_v17165 as manual

KEY = 'v172_financial_session'
RESET_ID = 'ALFA_PAPER_CLEAN_START_20261220_V1'
RESET_ID_V2 = 'ALFA_PAPER_CLEAN_START_20261223_V2'
ARCHIVE_V1 = 'v172_financial_session_v1_archive'
RESET_ID_V3 = 'ALFA_PAPER_CLEAN_START_20261228_V3_500'
ARCHIVE_V2 = 'v172_financial_session_v2_archive'
SEED_V3 = 500.
STARTING_SEEDS = {None: 100., RESET_ID: 100., RESET_ID_V2: 100., RESET_ID_V3: SEED_V3}
V3_PARENT_INPUT = 'reset_session_v3_parent'
V3_PARENT_ENV = 'ALFA_OWNER_SESSION_RESET_V3_PARENT'
V3_INTERNAL = 'ALFA_OWNER_SESSION_RESET_V3_INTERNAL'
V3_ARCHIVE_ENV = 'ALFA_OWNER_SESSION_RESET_V3_ARCHIVE'
# Exact publicly observed LIVE AVAX identity at owner instruction. Only a
# naturally closed native row with this identity permits the one-shot V3.
V3_AVAX = dict(symbol='AVAX_USDT', side=1,
    trade_id='AVAX_USDT:1:ATLAS_INTRADAY_RECLAIM_1:1798427220000',
    opened_ts=1798428060000, placed_ts=1798427630887,
    signal_event_key='AVAX_USDT:1:EVENT:5994757', entry=5.621, initial_stop=5.576, tp=5.722,
    closed_ts=1798441380000, exit=5.576, final_stop=5.576, reason='STOP',
    close_origin='BOT', net_usd=-6.74, net_r=-1.1227)
V3_AVAX_REGISTRY_SHA256='1d176a082fe58ef715affb435e0cc66f7ff24bff9c0c7430783779125a210085'
V3_NATURAL_REASONS = frozenset(('STOP','TAKE_PROFIT','BE_STOP','PROFIT_LOCK_STOP',
                                'TP1_BE_STOP','TP1_RUNNER_TP','V1713_IMPULSE_EXHAUSTED',
                                'V1715_THESIS_INVALIDATED','V172_LOCAL_REVERSAL',
                                'THESIS_DECAY','STALE_EXIT','TIME_EXIT'))
RESET_INSTANCE = '87ce9395a35a493788c238a09162ebd1'
FIELDS = ('trades','wins','net_usd','net_r','gross_profit','gross_loss')


def requested():
    return os.getenv('ALFA_OWNER_SESSION_RESET','false').lower() == 'true'


def requested_v2():
    return os.getenv('ALFA_OWNER_SESSION_RESET_V2_INTERNAL') == RESET_ID_V2


def flat_v2(book, summary, now):
    import mexc_profit_v168 as p
    if not isinstance(summary,dict) or book.get(KEY,{}).get('id')!=RESET_ID or ARCHIVE_V1 in book:
        return False
    # No hidden or malformed exposure; visible and native exposure must both be exactly zero.
    if any(v is not None for k,v in book.items() if k.startswith('v168_') and k.endswith('_active')):
        return False
    if any(type(summary.get(k)) not in (int,float) or summary[k]!=0 for k in
           ('open_count','protected_count','unprotected_count','reserved_usdt','reserved_notional_usdt','margin_used_usdt')):
        return False
    if type(summary.get('free_slots')) is not int or summary['free_slots']!=2 or book.get('last_summary',{}).get('open_positions')!=[]:
        return False
    try:
        return p.positions(book)==[] and p.reservations(book,now)==(0,0,0) and p.risk_slots(book,now)['free_slots']==2 and all(math.isfinite(v) for v in p.account_equity(book)) and p.account_equity(book)[0]==p.account_equity(book)[1]
    except (ValueError,TypeError,KeyError,OverflowError):
        return False


def archive_v1(book, source_sha):
    import mexc_profit_v168 as p
    if not isinstance(source_sha,str) or not re.fullmatch('[a-f0-9]{40}',source_sha):
        raise ValueError('Missing exact prior ALFA runtime commit')
    summary=book['last_summary']
    # Raw history remains in the book and immutable parent plus cold archive refs.
    rows=session_history(book,p.rows(book,'_history'))
    ids=[]
    for h in rows:
        trade_id=h.get('trade_id') or h.get('signal_event_key')
        if not isinstance(trade_id,str) or not trade_id or type(h.get('closed_ts')) is not int:
            raise ValueError('Missing prior closure identity')
        ids.append(dict(symbol=h['symbol'],opened_ts=h['opened_ts'],closed_ts=h['closed_ts'],trade_id=trade_id,event_id=hashlib.sha256(f"{trade_id}:{h['closed_ts']}".encode()).hexdigest()))
    return dict(prior_runtime_sha=source_sha,closure_registry_path='closure_events',visible_closure_ids=ids,session=deepcopy(book[KEY]),capital=deepcopy(book.get('v172_capital')),
                summary={k:deepcopy(summary[k]) for k in ('asof_ts','started_ts','balance_usdt','equity_usdt','realised_usdt','trades','wins','wr_pct','pf','scan_mdd_usdt','cycles','admissions')})


def attempt_v2(book, now):
    import mexc_profit_v168 as p
    if not flat_v2(book,book.get('last_summary'),now):
        return {'status':'WAITING_CONFIRMED_FLAT'}
    b=deepcopy(book);hist=p.rows(b,'_history');totals=_totals(b,hist);bal,eq=p.account_equity(b)
    b[ARCHIVE_V1]=archive_v1(b,os.getenv('ALFA_RESET_PRIOR_RUNTIME_SHA'))
    b[KEY]=dict(id=RESET_ID_V2,started_ts=now,baseline=totals,asset_baseline=universe.asset_stats(b,hist),origin_baseline=manual.origin_stats(b,hist,totals['trades'],totals['wins'],totals['net_usd']),prior_capital=deepcopy(b.get(p.CAPITAL_KEY)),prior_balance_usdt=bal,prior_peak_usdt=b.get('peak'),prior_mdd_usdt=b.get('mdd'),prior_cycles=b.get('cycles',0),prior_admissions=b.get('admissions',0),closed=[],cancelled=[])
    b[p.CAPITAL_KEY]=dict(effective_ts=now,starting_balance_usdt=p.INITIAL_BALANCE,pre_upgrade_realised_usdt=totals['net_usd'],cash_adjustment_usdt=p.INITIAL_BALANCE-bal,prior_peak_usdt=b.get('peak',p.INITIAL_BALANCE),prior_mdd_usdt=b.get('mdd',0.))
    b['peak']=p.INITIAL_BALANCE;b['mdd']=0.
    book.clear();book.update(b)
    return {'status':'RESET_DONE','closed':0,'cancelled':0,'prior_balance_usdt':round(bal,2),'started_ts':now}



def requested_v3():
    return os.getenv(V3_INTERNAL) == RESET_ID_V3


def starting_seed(session_id):
    if session_id not in STARTING_SEEDS:
        raise ValueError('Unknown PAPER financial session')
    return STARTING_SEEDS[session_id]


def flat_v3(book, summary, now):
    import mexc_profit_v168 as p
    try:
        if (not isinstance(summary, dict) or book.get(KEY,{}).get('id')!=RESET_ID_V2
                or ARCHIVE_V1 not in book or ARCHIVE_V2 in book
                or summary.get('initial_deposit')!=100
                or summary.get('open_positions',[])!=[]
                or book.get('last_summary',{}).get('open_positions')!=[]):
            return False
        if any(v is not None for k,v in book.items() if k.startswith('v168_') and k.endswith('_active')):
            return False
        if any(type(summary.get(k)) not in (int,float) or summary[k]!=0 for k in
               ('open_count','protected_count','unprotected_count','reserved_usdt','reserved_notional_usdt','margin_used_usdt')):
            return False
        if type(summary.get('free_slots')) is not int or summary['free_slots']!=2:
            return False
        bal,eq=p.account_equity(book)
        return (p.positions(book)==[] and p.reservations(book,now)==(0,0,0)
                and p.risk_slots(book,now)['free_slots']==2 and math.isfinite(bal)
                and math.isfinite(eq) and bal==eq
                and math.isclose(bal,summary['balance_usdt'],rel_tol=0.,abs_tol=1e-8)
                and math.isclose(eq,summary['equity_usdt'],rel_tol=0.,abs_tol=1e-8))
    except (AttributeError,ValueError,TypeError,KeyError,OverflowError):
        return False


def v3_closed_avax(book, now):
    """Exact original native AVAX closure, never disappearance or manual exit."""
    import mexc_profit_v168 as p
    rows=[h for h in p.rows(book,'_history') if isinstance(h,dict)
          and h.get('trade_id')==V3_AVAX['trade_id']]
    if len(rows)!=1:
        raise ValueError('V3 needs exactly one native AVAX close')
    h=rows[0]
    if (any(h.get(k)!=v for k,v in V3_AVAX.items())
            or h.get('close_origin')!='BOT' or h.get('reason') not in V3_NATURAL_REASONS
            or any(k in h for k in ('financial_reset_id','manual_request_id','manual_requested_ts','manual_actor'))
            or type(h.get('closed_ts')) is not int or not h['opened_ts']<h['closed_ts']<=now
            or h['opened_ts']<=book[KEY]['started_ts']
            or type(h.get('net_usd')) not in (float,int) or not math.isfinite(h['net_usd'])):
        raise ValueError('V3 needs exact naturally closed native AVAX')
    return h


def _close_id(row):
    key=row.get('trade_id') or row.get('signal_event_key')
    closed=row.get('closed_ts')
    if not isinstance(key,str) or not key or type(closed) is not int:
        raise ValueError('V3 closure identity missing')
    return hashlib.sha256(f'{key}:{closed}'.encode()).hexdigest()


def archive_v2(book, source_sha, registry):
    """Immutable index of all outbox events plus the complete old V2 session."""
    import mexc_profit_v168 as p
    if not isinstance(source_sha,str) or not re.fullmatch('[a-f0-9]{40}',source_sha):
        raise ValueError('V3 prior runtime SHA missing')
    rows=session_history(book,p.rows(book,'_history'))
    avax=v3_closed_avax(book,book['last_summary']['asof_ts'])
    ids=[_close_id(h) for h in rows]
    if len(ids)!=len(set(ids)) or not isinstance(registry,list):
        raise ValueError('V3 registry identity missing')
    indexed={x['event_id']:x['sha256'] for x in registry}
    if len(indexed)!=len(registry) or any(i not in indexed for i in ids):
        raise ValueError('V3 registry lacks prior native closes')
    return dict(prior_runtime_sha=source_sha,closure_registry_path='closure_events',
                closure_registry_manifest=deepcopy(registry),visible_closure_ids=ids,
                natural_avax_event_id=_close_id(avax),session=deepcopy(book[KEY]),
                capital=deepcopy(book.get(p.CAPITAL_KEY)),
                summary={k:deepcopy(book['last_summary'][k]) for k in
                         ('asof_ts','started_ts','balance_usdt','equity_usdt','realised_usdt',
                          'trades','wins','wr_pct','pf','scan_mdd_usdt','cycles','admissions')})


def attempt_v3(book, now):
    import mexc_profit_v168 as p
    if not requested_v3() or not flat_v3(book,book.get('last_summary'),now):
        return {'status':'WAITING_CONFIRMED_FLAT'}
    supplied=json.loads(os.environ[V3_ARCHIVE_ENV])
    expected=archive_v2(book,os.getenv('ALFA_RESET_PRIOR_RUNTIME_SHA'),
                        supplied['closure_registry_manifest'])
    if expected!=supplied:
        raise ValueError('V3 prior archive mismatch')
    b=deepcopy(book);hist=p.rows(b,'_history');totals=_totals(b,hist);bal,eq=p.account_equity(b)
    b[ARCHIVE_V2]=expected
    b[KEY]=dict(id=RESET_ID_V3,started_ts=now,baseline=totals,asset_baseline=universe.asset_stats(b,hist),
                origin_baseline=manual.origin_stats(b,hist,totals['trades'],totals['wins'],totals['net_usd']),
                prior_capital=deepcopy(b.get(p.CAPITAL_KEY)),prior_balance_usdt=bal,
                prior_peak_usdt=b.get('peak'),prior_mdd_usdt=b.get('mdd'),prior_cycles=b.get('cycles',0),
                prior_admissions=b.get('admissions',0),closed=[],cancelled=[])
    b[p.CAPITAL_KEY]=dict(effective_ts=now,starting_balance_usdt=SEED_V3,
                          pre_upgrade_realised_usdt=totals['net_usd'],cash_adjustment_usdt=SEED_V3-bal,
                          prior_peak_usdt=b.get('peak',100.),prior_mdd_usdt=b.get('mdd',0.))
    b['peak']=SEED_V3;b['mdd']=0.
    book.clear();book.update(b)
    return {'status':'RESET_DONE','closed':0,'cancelled':0,'prior_balance_usdt':round(bal,2),
            'starting_balance_usdt':SEED_V3,'started_ts':now}


def session_history(book, history):
    s=book.get(KEY)
    return [h for h in history if h['closed_ts']>s['started_ts']] if s else history


def _totals(book, history):
    vals=[float(h['net_usd']) for h in history]; a=book.get('archived',{})
    return dict(trades=len(vals)+a.get('trades',0),wins=sum(v>0 for v in vals)+a.get('wins',0),net_usd=sum(vals)+a.get('net',0),gross_profit=sum(max(v,0) for v in vals)+a.get('gross_profit',0),gross_loss=sum(max(-v,0) for v in vals)+a.get('gross_loss',0))


def attempt(sc, book, data, now):
    """Run after normal chronological advancement. All-or-nothing on a copy.
    Quote-proxy manual settlements reuse the existing PAPER cost calculation.
    Never count an administrative cancellation as an unfilled trading sample.
    """
    import mexc_profit_v168 as p
    if book.get(KEY,{}).get('id') == RESET_ID:
        return {'status':'ALREADY_RESET'}
    # Validate every remaining OPEN position before changing anything.
    for a in p.positions(book):
        if a.get('phase') == 'PENDING_LIMIT':
            import mexc_pending_priority as pending
            if not pending.safe_pending(a,data.get(a['symbol'],({},))[0],now):
                return {'status':'WAITING_PENDING_EVIDENCE','symbol':a['symbol']}
            continue
        r=data.get(a['symbol'],({},))[0]
        try:
            bid,ask=float(r['bid']),float(r['ask']);ts=int(r['quote_ts'])
            if a.get('phase')!='OPEN' or r.get('quote_valid') is not True or not(0<=now-ts<=30000 and ts>=max(int(a['opened_ts']),int(a.get('processed_until_ts',0)))) or not(math.isfinite(bid) and math.isfinite(ask) and 0<bid<=ask):
                raise ValueError('quote')
        except (KeyError,TypeError,ValueError,OverflowError):
            return {'status':'WAITING_FRESH_QUOTE','symbol':a['symbol']}
    if not any(x[0].get('analysis_fresh') for x in data.values()) or not any(x[0].get('quote_valid') is True and 0<=now-int(x[0].get('quote_ts') or 0)<=30000 for x in data.values()):
        return {'status':'WAITING_FRESH_QUOTE'}
    b=deepcopy(book); cancelled=[]; settled=[]
    for a in list(p.positions(b)):
        k=p.slot(a['symbol']); ak=k+'_active'; hk=k+'_history'
        if a.get('phase')=='PENDING_LIMIT':
            cancelled.append({'reason':'ADMIN_PAPER_SESSION_RESET','quality':'ADMIN_CANCEL','ts':now,'record':deepcopy(a)})
            b[ak]=None
            continue
        base=data[a['symbol']][0]; n=len(b.get(hk,[]))
        # This is an internal, owner-requested session operation, NOT an issue.
        # Use the established manual quote path and remove the internal sentinel.
        req=dict(issue=0,symbol=a['symbol'],opened_ts=a['opened_ts'],trade_id=a.get('trade_id') or a.get('signal_id'),requested_ts=int(base['quote_ts']),actor='PAPER_FINANCIAL_RESET')
        sc._advance_single_slot(k,sc._slot_group(base['cluster']),{'instruments':[deepcopy(base)]},b,now_ms=now,advance_only=True,manual_request=req)
        if b.get(ak) or len(b.get(hk,[]))!=n+1:
            return {'status':'WAITING_FRESH_QUOTE','symbol':a['symbol']}
        h=b[hk][-1]
        if h.get('manual_request_id')==0:
            h.pop('manual_request_id');h['reason_ua']='Фінансовий перезапуск PAPER';h['financial_reset_id']=RESET_ID
        settled.append({'symbol':a['symbol'],'exit':h['exit'],'net_usd':h['net_usd'],'reason':h['reason']})
    assert not p.positions(b)
    hist=p.rows(b,'_history'); totals=_totals(b,hist)
    bal,eq=p.account_equity(b)
    if not(math.isfinite(bal) and math.isfinite(eq) and math.isfinite(totals['net_usd'])):
        raise ValueError('Cannot reset invalid PAPER accounting')
    b[KEY]=dict(id=RESET_ID,started_ts=now,baseline=totals,asset_baseline=universe.asset_stats(b,hist),origin_baseline=manual.origin_stats(b,hist,totals['trades'],totals['wins'],totals['net_usd']),prior_capital=deepcopy(b.get(p.CAPITAL_KEY)),prior_balance_usdt=bal,prior_peak_usdt=b.get('peak'),prior_mdd_usdt=b.get('mdd'),prior_cycles=b.get('cycles',0),prior_admissions=b.get('admissions',0),closed=settled,cancelled=cancelled)
    b[p.CAPITAL_KEY]=dict(effective_ts=now,starting_balance_usdt=p.INITIAL_BALANCE,pre_upgrade_realised_usdt=totals['net_usd'],cash_adjustment_usdt=p.INITIAL_BALANCE-bal,prior_peak_usdt=b.get('peak',p.INITIAL_BALANCE),prior_mdd_usdt=b.get('mdd',0.))
    b['peak']=p.INITIAL_BALANCE;b['mdd']=0.
    book.clear();book.update(b)
    return {'status':'RESET_DONE','closed':len(settled),'cancelled':len(cancelled),'prior_balance_usdt':round(bal,2),'started_ts':now}


def present(book, summary, history, now):
    """Derive session stats by subtracting the saved all-time baseline.
    This remains correct when old/new rows move to the existing cold archives.
    Learning still reads the unchanged all-time history and evidence.
    """
    s=book.get(KEY)
    if not s:return
    h=session_history(book,history);t=_totals(book,history);base=s['baseline']
    n=t['trades']-base['trades'];w=t['wins']-base['wins'];net=round(t['net_usd']-base['net_usd'],2)
    gp=max(0.,t['gross_profit']-base['gross_profit']);gl=max(0.,t['gross_loss']-base['gross_loss'])
    cut=max(now-7*86400000,s['started_ts']+1);covered=book.get('archived_last_closed_ts',0)<cut
    summary.update(started_ts=s['started_ts'],cycles=book.get('cycles',0)-s['prior_cycles'],admissions=book.get('admissions',0)-s['prior_admissions'],trades=n,wins=w,wr_pct=100*w/n if n else None,pf=gp/gl if gl else None,realised_usdt=net,policy_realised_usdt=net,recent_closed=sorted(h,key=lambda x:x['closed_ts'],reverse=True)[:3],weekly_closed_usdt=round(sum(x['net_usd'] for x in h if x['closed_ts']>=cut),2) if covered else None,weekly_full=covered and s['started_ts']<=now-7*86400000,financial_session={'id':s['id'],'started_ts':s['started_ts'],'starting_balance_usdt':summary['initial_deposit'],'prior_history_preserved':True})
    for sym,a in summary['asset_stats'].items():
        old=s['asset_baseline'].get(sym,{})
        for k in FIELDS:a[k]=round(a[k]-old.get(k,0),8)
        a['wr_pct']=100*a['wins']/a['trades'] if a['trades'] else None
        a['pf']=a['gross_profit']/a['gross_loss'] if a['gross_loss']>0 else None
    for origin,a in summary['close_origin_stats'].items():
        old=s['origin_baseline'].get(origin,{})
        for k in ('trades','wins','net_usd'):a[k]=round(a[k]-old.get(k,0),2)
