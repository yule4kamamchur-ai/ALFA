"""ALFA-only primary PAPER generation consistency check, no I/O or orders."""
import gzip
import hashlib
import json
import math
import re


def allow_initial_bootstrap(root, snapshots, explicitly_requested):
    if not explicitly_requested or any(snapshots.iterdir()):
        return False
    if any(p.name not in {'.lock','identity.json','snapshots','closure_events'} for p in root.iterdir()):
        return False
    events=root/'closure_events'
    return (not events.is_symlink() and (not events.exists() or (events.is_dir() and not any(events.iterdir()))))

PROFILE = 'V168_PROFIT_5_7'
SLOT = re.compile(r'v168_[a-z0-9]+_usdt\Z')
ARCHIVE_MAX_EXPANDED = 24 * 1024 * 1024
CONSERVATION = ('mode', 'started_ts', 'asof_ts', 'cycles', 'initial_deposit',
                'balance_usdt', 'equity_usdt', 'realised_usdt', 'trades', 'wins', 'open_count')


def require(condition, detail):
    if not condition:
        raise ValueError('ALFA existing PAPER ledger inconsistent: ' + detail)


def mapping(obj, label):
    require(isinstance(obj, dict), label)
    return obj


def count(obj):
    return type(obj) is int and obj >= 0


def ts(obj):
    return type(obj) is int and 10**12 <= obj < 10**13


def money(obj):
    return type(obj) in (int, float) and math.isfinite(obj)


def near(a, b):
    return money(a) and money(b) and math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-8)


def ident(a):
    a=mapping(a,'trade record')
    key=a.get('trade_id') or a.get('signal_id') or a.get('signal_event_key')
    sym,opened=a.get('symbol'),a.get('opened_ts')
    require(isinstance(sym,str) and sym and isinstance(key,str) and key and ts(opened),
            'trade identity')
    return sym,opened,key


def active_view(a):
    a=mapping(a,'active record')
    if a.get('phase')=='OPEN':
        return 'OPEN',*ident(a),a.get('side'),a.get('entry'),a.get('initial_stop'),a.get('stop'),a.get('tp'),a.get('pnl_usd',0)
    key=a.get('trade_id') or a.get('signal_id') or a.get('signal_event_key')
    require(a.get('phase')=='PENDING_LIMIT' and isinstance(key,str) and key and ts(a.get('placed_ts')),
            'pending limit identity')
    return 'PENDING_LIMIT',a.get('symbol'),a['placed_ts'],key,a.get('side'),a.get('entry'),a.get('initial_stop'),a.get('stop'),a.get('tp'),a.get('pnl_usd',0)


def _close_signature(row):
    key=(*ident(row),row.get('closed_ts'))
    require(ts(key[-1]) and money(row.get('net_usd')), 'invalid archived close')
    return (*key,row['net_usd'])


def _layout(memory,book):
    storage=mapping(memory.get('v1716_storage',{}),'archive manifest')
    streams=mapping(storage.get('streams',{}),'archive streams')
    staged=mapping(book.get('_v1716_archive_staging',{}),'archive staging')
    result={}
    for slot in book['_v167_slots']:
        key=slot+'_history'
        stream='paper_'+PROFILE+'_'+key
        meta=mapping(streams.get(stream,{}),'primary archive stream')
        chunks=meta.get('chunks',[])
        staging=staged.get(key,[])
        require(isinstance(chunks,list) and not meta.get('pruned_count') and
                isinstance(staging,list),'primary archive may not be pruned or malformed')
        offset=0
        for entry in chunks:
            entry=mapping(entry,'primary archive reference')
            digest=entry.get('sha256')
            require(entry.get('start')==offset and count(entry.get('count')) and entry['count']>0 and
                    isinstance(digest,str) and re.fullmatch(r'[0-9a-f]{64}',digest) and
                    entry.get('file')==f'{stream}-{offset:012d}-{digest[:16]}.json.gz','primary archive sequence')
            offset+=entry['count']
        require(meta.get('count',0)==offset,'primary archive manifest total')
        result[slot]=(stream,chunks,staging,book.get(key,[]),offset)
    prefix='paper_'+PROFILE+'_v168_'
    allowed={v[0] for v in result.values()}
    require(not any(k.startswith(prefix) and k.endswith('_usdt_history') and k not in allowed for k in streams),
            'unindexed primary archive stream')
    return result


def _chunk_rows(archive_dir,stream,ref):
    require(archive_dir is not None and not archive_dir.is_symlink() and archive_dir.is_dir(),
            'primary archive evidence directory missing or unsafe')
    path=archive_dir/ref['file']
    require(not path.is_symlink() and path.is_file(),'missing primary archive evidence')
    with gzip.open(path,'rb') as f:
        raw=f.read(ARCHIVE_MAX_EXPANDED+1)
    require(len(raw)<=ARCHIVE_MAX_EXPANDED and hashlib.sha256(raw).hexdigest()==ref['sha256'],
            'primary archive checksum or size')
    row=mapping(json.loads(raw),'archive body')
    body=row.get('rows')
    require(row.get('stream')==stream and row.get('start')==ref['start'] and
            isinstance(body,list) and len(body)==ref['count'],'primary archive chunk metadata')
    return [_close_signature(h) for h in body]


def validate_pair(state, memory):
    state=mapping(state,'state root')
    memory=mapping(memory,'memory root')
    par=mapping(memory.get('parallel_v164'),'parallel PAPER container')
    books=mapping(par.get('books'),'PAPER books container')
    book=mapping(books.get(PROFILE),'primary PAPER book missing')
    public=mapping(state.get('main_summary'),'published main summary')
    summary=mapping(book.get('last_summary'),'stored primary summary')
    when=state.get('updated_ts')
    require(state.get('main_profile')==PROFILE and state.get('main_status')=='OK' and ts(when)
            and when==memory.get('last_run_ts')==book.get('last_run_ts')==summary.get('asof_ts')==public.get('asof_ts'),
            'primary generation timestamp/profile')
    require(all(k in public and k in summary and public[k]==summary[k] for k in CONSERVATION),
            'state/memory summary mismatch')
    from mexc_paper_session_reset import (KEY, RESET_ID, RESET_ID_V2, RESET_INSTANCE, ARCHIVE_V1,
        archive_v1, flat_v2, RESET_ID_V3, ARCHIVE_V2, archive_v2, flat_v3, starting_seed)
    sess=book.get(KEY)
    base={}
    start=book.get('started_ts'); prior_cycles=0
    if sess is not None:
        sess=mapping(sess,'financial session')
        if 'alfa_runtime' in state:require(state['alfa_runtime'].get('instance')==RESET_INSTANCE,'foreign session owner')
        require(sess.get('id') in (RESET_ID,RESET_ID_V2,RESET_ID_V3) and ts(sess.get('started_ts')) and start<=sess['started_ts']<=when and count(sess.get('prior_cycles')), 'unapproved financial session reset')
        if sess['id'] in (RESET_ID_V2,RESET_ID_V3):
            arc_v1=mapping(book.get(ARCHIVE_V1),'V1 session archive')
            require(isinstance(arc_v1.get('prior_runtime_sha'),str) and re.fullmatch('[a-f0-9]{40}',arc_v1['prior_runtime_sha']) and arc_v1.get('session',{}).get('id')==RESET_ID and arc_v1.get('closure_registry_path')=='closure_events' and isinstance(arc_v1.get('visible_closure_ids'),list),'V2 session archive identity')
        if sess['id']==RESET_ID_V3:
            from ops.alfa_capital500_guard import validate_archive_shape
            validate_archive_shape(book.get(ARCHIVE_V2))
            require(public.get('financial_session',{}).get('starting_balance_usdt')==starting_seed(RESET_ID_V3)
                    and public['financial_session'].get('prior_history_preserved') is True,
                    'V3 public seed/archive marker mismatch')
        else:
            require(ARCHIVE_V2 not in book,'premature V2 archive')
        start=sess['started_ts']; prior_cycles=sess['prior_cycles'];base=mapping(sess.get('baseline'),'session baseline')
        require(count(base.get('trades')) and count(base.get('wins')) and base['wins']<=base['trades'] and money(base.get('net_usd')), 'invalid session baseline')
        require(public.get('financial_session',{}).get('id')==sess['id'] and public['financial_session'].get('started_ts')==start, 'session publication mismatch')
    expected_seed=starting_seed(sess['id'] if sess else None)
    require(public['mode']=='PAPER_SEPARATE_ACCOUNT' and public['initial_deposit']==expected_seed and
            ts(book.get('started_ts')) and start==public['started_ts']<=when and
            count(book.get('cycles')) and count(public['cycles']) and book['cycles']-prior_cycles==public['cycles'] and book['cycles']>0 and
            count(public['trades']) and count(public['wins']) and public['wins']<=public['trades'] and
            count(public['open_count']) and money(public['balance_usdt']) and money(public['realised_usdt']),
            'invalid primary accounting metadata')
    slots=book.get('_v167_slots')
    require(isinstance(slots,list) and slots and all(isinstance(k,str) and SLOT.fullmatch(k) for k in slots)
            and len(set(slots))==len(slots), 'primary slot index')
    layout=_layout(memory,book)
    require(all(k in slots for k in
                (name.rsplit('_',1)[0] for name in book
                 if name.startswith('v168_') and name.endswith(('_usdt_active','_usdt_history')))),
            'unindexed primary position or history')
    hot=[]
    actual=[]
    primary_symbols=set()
    for k in slots:
        history=book.get(k+'_history',[])
        require(isinstance(history,list),'primary slot history')
        for row in history:
            rid=ident(row)
            require(ts(row.get('closed_ts')) and rid[1]<=row['closed_ts']<=when and
                    money(row.get('net_usd')), 'incomplete close record')
            hot.append(row)
        item=book.get(k+'_active')
        if item is not None:
            view=active_view(item)
            raw=view[1]
            require(isinstance(raw,str) and raw.isascii() and k=='v168_'+raw.lower(),
                    'primary position symbol does not match its canonical slot')
            sym=raw.lower()
            require(sym not in primary_symbols,'primary symbol is already active')
            primary_symbols.add(sym)
            actual.append(view)
    visible=[]
    for name in ('oil_slot','cm_slot','metal_slot'):
        xs=mapping(state.get(name),'published primary slot').get('active_positions')
        require(isinstance(xs,list),'published active positions')
        visible.extend(active_view(a) for a in xs)
    required_prices=lambda a: isinstance(a[1],str) and a[4] in (-1,1) and all(money(x) for x in (a[5],a[7],a[8],a[9]))
    require(all(required_prices(a) for a in actual+visible) and
            len(actual)==len(visible)==public['open_count'] and
            len(set(actual))==len(actual) and set(actual)==set(visible), 'active position mismatch')
    arc=mapping(book.get('archived',{}),'primary archive totals')
    retained=len(hot); closed=[a['net_usd'] for a in hot]
    cold=arc.get('trades',0); cold_wins=arc.get('wins',0); cold_net=arc.get('net',0)
    require(count(cold) and count(cold_wins) and cold_wins<=cold and money(cold_net) and
            retained+cold-base.get('trades',0)==public['trades'] and sum(v>0 for v in closed)+cold_wins-base.get('wins',0)==public['wins'] and
            near(round(sum(closed)+cold_net-base.get('net_usd',0),2),public['realised_usdt']),
            'closed-history or archive totals mismatch')
    require(cold==sum(v[4]+len(v[2]) for v in layout.values()),'primary archived counts do not match staging and manifest')
    for _,_,staging,_,_ in layout.values():
        for row in staging:
            _close_signature(row)
    # Existing capital migration math, not a new adjustment. Do not use floating equity.
    cap=mapping(book.get('v172_capital',{}),'primary capital metadata')
    seed=cap.get('starting_balance_usdt',100)
    offset=cap.get('pre_upgrade_realised_usdt',0)
    if sess is not None:
        require(near(offset,base['net_usd']) and cap.get('effective_ts')==start, 'session capital baseline mismatch')
    import alfa_capital_adjustment400 as cash400
    adjustment=cash400.offset(book)
    if cash400.KEY in book:
        require(cash400.matches(book) and public.get(cash400.KEY)==summary.get(cash400.KEY)==book[cash400.KEY]
                and book[cash400.KEY]['applied_ts']<=when,'capital adjustment receipt mismatch')
    else:
        require(cash400.KEY not in public and cash400.KEY not in summary,'unbacked capital adjustment')
    require(seed==expected_seed and money(offset) and near(seed + sum(closed) + cold_net - offset + adjustment,public['balance_usdt']),
            'cash does not reconcile with primary ledger')
    require(near(public['balance_usdt']+sum(a[9] for a in actual),public['equity_usdt']),
            'marked equity does not reconcile with stored positions')
    # Mirror V168 publication: per-group ascending, then stable descending and take 120.
    # Explicit deployment list. Never silently drop an unknown filled close.
    visible_history=state.get('closed_history')
    require(isinstance(visible_history,list),'published primary closed history is missing')
    order={'UKOIL_USDT':0,'XPT_USDT':2,
           **{s:1 for s in ('SOL_USDT','LINK_USDT','LTC_USDT','APT_USDT','ORDI_USDT',
                           'SUI_USDT','NEAR_USDT','ATOM_USDT','ETH_USDT','XRP_USDT',
                           'DOGE_USDT','BNB_USDT','AVAX_USDT')}}
    require(all(row['symbol'] in order for row in hot),'unmapped primary close symbol')
    grouped=sorted([h for h in hot if not sess or h['closed_ts']>start],key=lambda h:(order[h['symbol']],h['closed_ts']))
    published=sorted(grouped,key=lambda h:h['closed_ts'],reverse=True)[:120]
    expected=[_close_signature(row) for row in published]
    got=[_close_signature(row) for row in visible_history]
    require(len(set(sig[:-1] for sig in map(_close_signature,hot)))==len(hot),'duplicate hot primary close')
    require(got==expected,'published close does not match retained ledger projection')
    return book,public,actual,hot


def validate_existing_archive(memory,book,archive_dir):
    """Verify primary closed history only; research archive may be much larger."""
    realised=[]
    for stream,chunks,staging,_,_ in _layout(memory,book).values():
        realised.extend(_close_signature(row)[-1] for row in staging)
        for ref in chunks:
            realised.extend(sig[-1] for sig in _chunk_rows(archive_dir,stream,ref))
    arc=book.get('archived',{})
    require(arc.get('trades',0)==len(realised) and arc.get('wins',0)==sum(v>0 for v in realised) and
            near(arc.get('net',0),sum(realised)), 'primary verified archive totals mismatch')


def validate_transition(before_state,before_memory,state,memory,*,consecutive=True,archive_dir=None,prior_runtime_sha=None,closure_dir=None,allow_v3=False):
    before, b, before_active,old_hot = validate_pair(before_state,before_memory)
    after, a, active, hot = validate_pair(state,memory)
    from mexc_paper_session_reset import (KEY, RESET_ID, RESET_ID_V2, RESET_INSTANCE, ARCHIVE_V1,
        archive_v1, flat_v2, RESET_ID_V3, ARCHIVE_V2, archive_v2, flat_v3, starting_seed)
    old_session=before.get(KEY); new_session=after.get(KEY)
    cutover_v2=(isinstance(old_session,dict) and old_session.get('id')==RESET_ID and isinstance(new_session,dict) and new_session.get('id')==RESET_ID_V2)
    cutover_v3=(isinstance(old_session,dict) and old_session.get('id')==RESET_ID_V2 and isinstance(new_session,dict) and new_session.get('id')==RESET_ID_V3)
    cutover=(old_session is None and new_session is not None) or cutover_v2 or cutover_v3
    if cutover_v3:
        from ops.alfa_capital500_guard import registry_snapshot
        require(allow_v3 is True and not before_active and not active and flat_v3(before,b,b['asof_ts'])
                and flat_v3(before,before['last_summary'],b['asof_ts'])
                and after.get(ARCHIVE_V2)==archive_v2(before,prior_runtime_sha,registry_snapshot(closure_dir,before)),
                'unconfirmed flat or V2 archive mismatch')
        require(a.get('admissions')==0 and a.get('scan_mdd_usdt')==0 and a.get('wr_pct') is None
                and a.get('pf') is None and new_session.get('closed')==[] and new_session.get('cancelled')==[],
                'V3 visible counters or native exposure not reset')
        require(new_session['baseline']['trades']==old_session['baseline']['trades']+b['trades']
                and new_session['baseline']['wins']==old_session['baseline']['wins']+b['wins']
                and near(new_session['baseline']['net_usd'],old_session['baseline']['net_usd']+b['realised_usdt']),
                'V3 baseline mismatch')
        # This one flat transition must preserve the exact old history rows,
        # not just their cash signatures. No raw trade rewrite or archival at
        # cutover; an unusual concurrent compaction waits for the next permit.
        require(all(before.get(k+'_history',[])==after.get(k+'_history',[]) for k in before['_v167_slots'])
                and before.get('archived',{})==after.get('archived',{})
                and before.get('_v1716_archive_staging',{})==after.get('_v1716_archive_staging',{}),
                'V3 native history changed')
    else:
        require(before.get(ARCHIVE_V2)==after.get(ARCHIVE_V2),'V2 archive changed')
    if cutover_v2:
        require(not before_active and not active and flat_v2(before,b,b['asof_ts']) and flat_v2(before,before['last_summary'],b['asof_ts']) and after.get(ARCHIVE_V1)==archive_v1(before,prior_runtime_sha),'unconfirmed flat or V1 archive mismatch')
        require(a.get('admissions')==0 and a.get('scan_mdd_usdt')==0 and a.get('wr_pct') is None and a.get('pf') is None,'V2 visible session counters not reset')
        require(new_session['baseline']['trades']==old_session['baseline']['trades']+b['trades'] and new_session['baseline']['wins']==old_session['baseline']['wins']+b['wins'] and near(new_session['baseline']['net_usd'],old_session['baseline']['net_usd']+b['realised_usdt']),'V2 baseline mismatch')
    else:
        require(before.get(ARCHIVE_V1)==after.get(ARCHIVE_V1),'V1 archive changed')
    require(a['asof_ts']>b['asof_ts'] and after['started_ts']==before['started_ts'] and after['cycles']>before['cycles'] and (not consecutive or after['cycles']==before['cycles']+1),'generation or underlying cycle reset')
    if cutover:
        seed=starting_seed(new_session['id'])
        require(before_state.get('alfa_runtime',{}).get('instance')==RESET_INSTANCE and new_session.get('id')==(RESET_ID_V3 if cutover_v3 else RESET_ID_V2 if cutover_v2 else RESET_ID) and new_session['started_ts']==a['asof_ts'] and new_session['prior_cycles']==after['cycles'] and a['cycles']==a['trades']==a['wins']==a['open_count']==0 and near(a['realised_usdt'],0) and near(a['balance_usdt'],seed) and near(a['equity_usdt'],seed), 'unauthorized or incomplete session cutover')
        prior_cap=before.get('v172_capital',{})
        prior_cash=prior_cap.get('starting_balance_usdt',100)+new_session['baseline']['net_usd']-prior_cap.get('pre_upgrade_realised_usdt',0)
        require(near(prior_cash,new_session.get('prior_balance_usdt')), 'pre-cutover cash mismatch')
        require(new_session.get('prior_capital')==before.get('v172_capital') and near(after['v172_capital'].get('cash_adjustment_usdt'),seed-new_session.get('prior_balance_usdt',0)), 'session cash adjustment mismatch')
    else:
        require(old_session==new_session and a['started_ts']==b['started_ts'] and a['cycles']>b['cycles'] and a['trades']>=b['trades'] and 0<=a['wins']-b['wins']<=a['trades']-b['trades'] and before.get('v172_capital',{})==after.get('v172_capital',{}),'generation, trade counts or cash policy reset')
    import alfa_capital_adjustment400 as cash400
    old_cash=before.get(cash400.KEY);new_cash=after.get(cash400.KEY)
    if old_cash is not None:
        require(old_cash==new_cash,'committed capital adjustment changed or disappeared')
    elif new_cash is not None:
        require(not cutover and cash400.matches(before) and cash400.matches(after)
                and new_cash['prior_runtime_sha']==prior_runtime_sha and new_cash['applied_ts']==a['asof_ts']
                and near(new_cash['balance_before_usdt'],b['balance_usdt']+a['realised_usdt']-b['realised_usdt'])
                and near(a['balance_usdt'],cash400.TARGET)
                and a['scan_mdd_usdt']+1e-7>=b['scan_mdd_usdt'], 'unauthorized capital adjustment transition')
    prior_layout=_layout(before_memory,before)
    next_layout=_layout(memory,after)
    new_closures=0
    for slot,(stream,chunks,staged,fresh_hot,_) in next_layout.items():
        _,old_chunks,old_staged,prior_hot,_=prior_layout.get(slot,(stream,[],[],[],0))
        require(chunks[:len(old_chunks)]==old_chunks,'old primary archive refs changed or disappeared')
        fresh_cold=[sig for chunk in chunks[len(old_chunks):] for sig in _chunk_rows(archive_dir,stream,chunk)]
        old=[_close_signature(h) for h in old_staged+prior_hot]
        new=fresh_cold+[_close_signature(h) for h in staged+fresh_hot]
        require(new[:len(old)]==old,'old primary close lost, changed or moved out of sequence')
        new_closures+=len(new)-len(old)
    require(not (prior_layout.keys()-next_layout.keys()),'previously indexed primary slot disappeared')
    expected_closures=0 if cutover_v2 or cutover_v3 else (new_session['baseline']['trades']-b['trades']) if cutover else a['trades']-b['trades']
    require(new_closures==expected_closures,'new primary close count mismatch')
    live_ids={item[1:4] for item in active if item[0]=='OPEN'}
    ended={ident(item) for item in hot}
    require(after['cycles']-before['cycles']!=1 or all(item[1:4] in live_ids or item[1:4] in ended for item in before_active if item[0]=='OPEN'),
            'carried OPEN position disappeared without a recorded close')
