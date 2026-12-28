"""Narrow transport proof for the one owner-authorized PAPER evaluation cutover.

The existing ledger guard remains authoritative for all cash/history transitions.
A historical WORKFLOW_DISPATCH generation is valid only when these native
receipts, flat evaluation marker and exact observed closure identities agree.
Creating/exporting such a generation additionally requires the original
owner-protected input, exact restored Git parent and prior active identity set.
No exchange calls, private API, backup or runtime write.
"""
from __future__ import annotations
import hashlib,json,math,os,re
from pathlib import Path
from alfa_evaluation_epoch import KEY,VERSION
from mexc_paper_session_reset import _totals

RECEIPT='clean_profile_cutover_receipt'
VERSION_RECEIPT='ALFA_CLEAN_CUTOVER_RECEIPT_V1'
SHA=re.compile(r'[a-f0-9]{40}')
HASH=re.compile(r'[a-f0-9]{64}')
def require(ok,message):
    if not ok:raise ValueError('ALFA clean cutover: '+message)
def _number(x):
    return type(x) in (int,float) and math.isfinite(x)
def _eq(a,b):
    return _number(a) and _number(b) and math.isclose(a,b,rel_tol=0.,abs_tol=1e-7)
def _identity(x):
    return (x.get('symbol'),x.get('opened_ts'),x.get('trade_id') or x.get('signal_id'))
def _canonical_payload(parent,positions):
    return dict(prior_runtime_sha=parent,positions=positions)
def _digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def _book_rows(book):
    return [r for k in book['_v167_slots'] for r in book.get(k+'_history',[])]
def _positions(book):
    return [book[k+'_active'] for k in book['_v167_slots'] if book.get(k+'_active') is not None]
def record(operation,now):
    return dict(version=VERSION_RECEIPT,operation_id=operation['operation_id'],
        prior_runtime_sha=operation['prior_runtime_sha'],position_ids=operation['position_ids'],
        run_id=operation['run_id'],requested_ts=operation['requested_ts'],committed_ts=now)

def inspect_generation(state,book,closure_dir=None):
    """Validate a single committed generation. Restore needs no ephemeral env."""
    from alfa_clean_profile import SYMBOLS
    summary=state['main_summary'];private=book['last_summary']
    mode=(state.get('manual_control') or {}).get('mode')
    receipt=summary.get(RECEIPT);epoch=book.get(KEY)
    if receipt is None:
        require(mode=='DISABLED','unverified manual generation')
        # Every new epoch's first publication must carry its cutover receipt.
        if isinstance(epoch,dict) and epoch.get('started_ts')==state['updated_ts']:
            raise ValueError('ALFA clean cutover: first epoch publication lacks receipt')
        require(private.get(RECEIPT) is None,'public/private receipt mismatch')
        return None
    require(type(receipt) is dict and set(receipt)=={'version','operation_id','prior_runtime_sha','position_ids',
                'run_id','requested_ts','committed_ts'} and receipt.get('version')==VERSION_RECEIPT,
                'invalid generation receipt')
    require(receipt==private.get(RECEIPT) and isinstance(epoch,dict) and receipt==epoch.get(RECEIPT),
            'public/private/epoch provenance mismatch')
    now=state['updated_ts']; parent=receipt['prior_runtime_sha']; ids=receipt['position_ids']
    run_id=receipt['run_id'];requested=receipt['requested_ts'];op=receipt['operation_id']
    require(isinstance(parent,str) and SHA.fullmatch(parent) is not None and isinstance(op,str) and HASH.fullmatch(op) is not None
            and type(run_id) is int and run_id>0 and type(requested) is int and 10**12<=requested<=now
            and now-requested<=15*60*1000 and receipt['committed_ts']==now,
            'invalid source timing/identity')
    require(type(ids) is list and len(ids)<=12,'invalid position identities')
    for row in ids:
        require(type(row) is dict and set(row)=={'symbol','opened_ts','trade_id'} and type(row['symbol']) is str
                and row['symbol'] in SYMBOLS and type(row['opened_ts']) is int and 10**12<=row['opened_ts']<=requested
                and isinstance(row['trade_id'],str) and bool(row['trade_id']),'invalid native position identity')
    ordered=sorted(map(_identity,ids))
    require(len(set(ordered))==len(ordered) and _digest(_canonical_payload(parent,ids))==op,'operation identity mismatch')
    require(mode==('WORKFLOW_DISPATCH' if ordered else 'DISABLED'),'manual generation mode mismatch')
    require(not _positions(book) and summary.get('open_count')==0 and summary.get('allow_new') is False,'cutover not flat/drained')
    view=summary.get('evaluation_epoch')
    require(isinstance(view,dict) and view==private.get('evaluation_epoch') and view.get('version')==VERSION
            and view.get('id')==op==epoch.get('id') and epoch.get('version')==VERSION
            and view.get('started_ts')==epoch.get('started_ts')==now and view.get('status')=='OBSERVED',
            'evaluation epoch identity')
    require(all(type(view.get(k)) is int and view[k]==0 for k in ('trades','wins','losses','cycles','admissions'))
            and _eq(view.get('realised_usdt'),0.) and _eq(view.get('scan_mdd_usdt'),0.)
            and view.get('wr_pct') is None and view.get('pf') is None
            and all(_eq(v,summary['balance_usdt']) for v in (summary.get('equity_usdt'),
                view.get('balance_usdt'),view.get('equity_usdt'),view.get('starting_balance_usdt'),epoch.get('starting_balance_usdt'))),
            'nonzero or unreconciled epoch statistics')
    rows=_book_rows(book)
    totals=_totals(book,rows)
    require(epoch.get('baseline')==totals and epoch.get('baseline_cycles')==book.get('cycles')
            and epoch.get('baseline_admissions')==book.get('admissions',0) and epoch.get('last_ordinal')==totals['trades']
            and _eq(epoch.get('peak_usdt'),summary['balance_usdt']) and _eq(epoch.get('scan_mdd_usdt'),0.),
            'epoch baseline does not reconcile to native ledger')
    results=summary.get('manual_results')
    require(type(results) is list and len(results)==len(ordered) and results==private.get('manual_results')
            and (state.get('manual_control') or {}).get('results',[])==results,
            'manual result list mismatch')
    by_issue={}
    for r in results:
        require(type(r) is dict and type(r.get('issue')) is int and r['issue'] not in by_issue,'invalid receipt issue')
        by_issue[r['issue']]=r
    for i,ident in enumerate(ordered,1):
        issue=run_id*100+i;r=by_issue.get(issue)
        require(r is not None and r.get('symbol')==ident[0] and r.get('opened_ts')==ident[1]
                and r.get('requested_ts')==requested and r.get('status') in ('EXECUTED','ALREADY_CLOSED'),
                'terminal receipt mismatch')
        matches=[row for row in rows if _identity(row)==ident]
        require(len(matches)==1,'missing/duplicate native terminal close')
        h=matches[0]
        require(type(h.get('closed_ts')) is int and ident[1]<=h['closed_ts']<=now
                and _eq(h.get('net_usd'),r.get('net_usd')) and h.get('reason')==r.get('reason'),
                'native closure receipt mismatch')
        from mexc_paper_session_reset import _close_id
        require(closure_dir is not None and closure_dir.is_dir() and not closure_dir.is_symlink(),
                'native closure outbox unavailable')
        path=closure_dir/(_close_id(h)+'.json')
        require(path.is_file() and not path.is_symlink() and 0<path.stat().st_size<=256*1024,
                'native immutable closure event missing')
        event=json.loads(path.read_bytes())
        require(isinstance(event,dict) and event.get('event_id')==_close_id(h) and event.get('schema')==1
                and event.get('source')=='ALFA_PAPER' and all(event.get(k)==h.get(k) for k in (
                    'symbol','side','trade_id','opened_ts','closed_ts','entry','exit','initial_stop','final_stop',
                    'tp','net_usd','net_r','reason','close_origin')),
                'native immutable closure event contradicts terminal history')
        if r['status']=='EXECUTED':
            require(h.get('close_origin')=='MANUAL' and h.get('reason')=='MANUAL_CLOSE'
                    and h.get('manual_request_id')==issue and h.get('manual_requested_ts')==requested
                    and h.get('manual_actor')=='OWNER_WORKFLOW' and h['closed_ts']>=requested
                    and isinstance(h.get('v1714_exit_evidence'),dict),
                    'manual close origin/identity mismatch')
            ev=h['v1714_exit_evidence'];quote_ts=ev.get('quote_ts')
            require(ev.get('source')=='MANUAL_QUOTE' and _eq(ev.get('quote'),h.get('exit'))
                    and type(quote_ts) is int and requested<=quote_ts<=h['closed_ts']
                    and h['closed_ts']-quote_ts<=30_000 and ev.get('processed_at_ts')==h['closed_ts'],
                    'manual closure lacks causal native quote proof')
        else:
            require(h.get('close_origin')=='BOT' and h.get('reason')!='MANUAL_CLOSE',
                    'natural native closure mislabeled as manual')
    return receipt

def authorize_export(root,receipt,previous_state,previous_book,current_book,parent,env=None):
    """Bind a newly published epoch to the original authorized exact Git parent."""
    env=os.environ if env is None else env
    expected=Path(env.get('RUNNER_TEMP','/nonexistent'))/'alfa-private'/'.alfa-state'
    require(root.absolute()==expected.absolute() and env.get('ALFA_PERSIST')=='true'
            and env.get('ALFA_CLEAN_PROFILE_EXPORT_APPROVED')=='true'
            and env.get('GITHUB_ACTIONS')=='true' and env.get('GITHUB_REPOSITORY')=='yule4kamamchur-ai/ALFA'
            and env.get('GITHUB_REPOSITORY_ID')=='1503999681' and env.get('GITHUB_REF')=='refs/heads/main'
            and env.get('GITHUB_REF_PROTECTED')=='true' and env.get('GITHUB_EVENT_NAME')=='workflow_dispatch'
            and env.get('GITHUB_RUN_ATTEMPT')=='1' and env.get('GITHUB_ACTOR_ID')=='286479969'
            and env.get('ALFA_NEW_LEDGER')=='false' and env.get('ALFA_OWNER_SESSION_RESET_V3_PARENT','')=='',
            'export lacks protected owner authority')
    require(type(receipt) is dict and parent==receipt.get('prior_runtime_sha')==env.get('ALFA_RESET_PRIOR_RUNTIME_SHA')
            and str(receipt.get('run_id'))==env.get('GITHUB_RUN_ID'),'export parent/run mismatch')
    try:raw=json.loads(env.get('ALFA_CLEAN_PROFILE_CUTOVER',''))
    except (ValueError,TypeError):raise ValueError('ALFA clean cutover: invalid export permit')
    require(raw==_canonical_payload(parent,receipt['position_ids']),'export permit differs from issued operation')
    # Verify the same native GitHub workflow and its owner dispatch event;
    # never manufacture authority from an inherited environment flag alone.
    from ops.alfa_capital500_guard import REPO,REPO_ID,OWNER,OWNER_ID,WORKFLOW
    require(env.get('GITHUB_ACTOR')==OWNER and env.get('GITHUB_TRIGGERING_ACTOR')==OWNER
            and env.get('GITHUB_WORKFLOW_REF')==WORKFLOW
            and isinstance(env.get('GITHUB_SHA'),str) and SHA.fullmatch(env['GITHUB_SHA']) is not None
            and env['GITHUB_SHA']!='0'*40 and env.get('GITHUB_WORKFLOW_SHA')==env['GITHUB_SHA']
            and re.fullmatch('[1-9][0-9]{0,19}',env.get('GITHUB_RUN_ID','')) is not None,
            'invalid source workflow identity')
    event_path=Path(env.get('GITHUB_EVENT_PATH','/nonexistent'))
    require(event_path.is_file() and not event_path.is_symlink() and 0<event_path.stat().st_size<=65536,
            'owner dispatch event missing')
    event=json.loads(event_path.read_bytes());inp=event.get('inputs') if isinstance(event,dict) else None
    require(isinstance(inp,dict) and event.get('repository',{}).get('id')==REPO_ID
            and event['repository'].get('full_name')==REPO and event['repository'].get('private') is False
            and event.get('sender',{}).get('id')==OWNER_ID and event['sender'].get('login')==OWNER
            and event.get('ref') in ('main','refs/heads/main') and inp.get('persist')=='true'
            and inp.get('clean_profile_cutover')==env.get('ALFA_CLEAN_PROFILE_CUTOVER')
            and all(inp.get(k,'false')=='false' for k in ('bootstrap','reset_session_v2','candidate_only_v2'))
            and all(inp.get(k,'')=='' for k in ('reset_session_v3_parent','dna_v2_prospective_permit','dna_v2_successor_permit','shared_off_permit'))
            and set(inp)<={'clean_profile_cutover','persist','bootstrap','reset_session_v2','candidate_only_v2',
                           'reset_session_v3_parent','dna_v2_prospective_permit','dna_v2_successor_permit','shared_off_permit'},
            'owner dispatch event differs from source permit')
    require(KEY not in previous_book and receipt==current_book[KEY].get(RECEIPT)
            and previous_state['updated_ts']<=receipt['requested_ts']<=receipt['committed_ts'],
            'epoch already present or request clock invalid')
    old_active=_positions(previous_book)
    require(all(a.get('phase')=='OPEN' for a in old_active)
            and sorted(map(_identity,old_active))==sorted(map(_identity,receipt['position_ids'])),
            'prior native positions differ from owner permit')
    # Existing hot rows / archive refs are not an operator-created backup or
    # rewritten history. A compaction during cutover is refused rather than
    # weakening the native preservation guarantee.
    for k in previous_book['_v167_slots']:
        old=previous_book.get(k+'_history',[]);new=current_book.get(k+'_history',[])
        require(new[:len(old)]==old,'prior native history changed/compacted during cutover')
    require(previous_book.get('archived',{})==current_book.get('archived',{}),
            'historical archive accounting changed during cutover')
    old_totals=_totals(previous_book,_book_rows(previous_book))
    new_totals=_totals(current_book,_book_rows(current_book))
    require(new_totals['trades']-old_totals['trades']==len(old_active),'unexpected native close count')
    return True

def guard_epoch_transition(root,previous_state,previous_book,state,current_book,parent,env=None):
    receipt=inspect_generation(state,current_book,root/'closure_events')
    old=previous_book.get(KEY);new=current_book.get(KEY)
    if old is None and new is not None:
        require(receipt is not None,'new epoch missing authorized receipt')
        authorize_export(root,receipt,previous_state,previous_book,current_book,parent,env)
    else:
        require(receipt is None,'cutover receipt replayed outside new epoch')
        if old is not None:
            require(isinstance(new,dict) and isinstance(old,dict) and all(old.get(k)==new.get(k) for k in (
                    'version','id','started_ts','starting_balance_usdt','baseline','baseline_cycles','baseline_admissions',RECEIPT)),
                    'existing epoch identity changed/disappeared')
    # Explicit permit must never be consumed by an unrelated ordinary generation.
    e=os.environ if env is None else env
    require(not e.get('ALFA_CLEAN_PROFILE_CUTOVER') or receipt is not None,'cutover permit without new epoch')
