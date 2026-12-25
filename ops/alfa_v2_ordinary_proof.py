"""Hash-only ordinary primary provenance for a separately approved one-successor permit.

Runs only alongside the existing public persist receipt. No market reads,
private transport, authority escalation, order mutation or new event archive.
"""
from __future__ import annotations
import hashlib,json,math,os,re,stat
from pathlib import Path
from ops import alfa_persist_receipt as base
from ops.alfa_ledger_guard import validate_pair,_layout
from mexc_paper_session_reset import KEY,ARCHIVE_V1,RESET_ID_V2
import alfa_native_dna_ab_source as src
import alfa_native_dna_ab_v2_scope as old

VERSION='ALFA_V2_ORDINARY_PROOF_V1'
ARTIFACT='alfa-v2-ordinary-proof-v1'
OUTDIR=ARTIFACT
FILE='proof.json'
FINGERPRINT='ALFA_NATIVE_PRIMARY_FLAT_PROTECTED_FINGERPRINT_V1'
NEXT_INPUT='dna_v2_successor_permit'
DENIED_PROOF={
    'run_id':51779631756,'run_number':3774,'job_id':160076207298,
    'build_sha':'b98a9603924d06b21dd5d11115a9813ddd84983e',
    'runtime_sha':'df509a20ea509ae066a038bf7ba1ba67e68c8b29',
    'state_blob':'7979ded7f273dbbb15b686a65c82e9b5ca1a222f',
    'permit_sha256':'d9cd21af95c48b2c3090e92d41d69a5e8340f6b8b0b44c6d8b66d66bf23f9854',
    'authorized_prior':'0fd179f0de3a4ce21d6398ad76013c1a3704abe0',
    'actual_prior':'d287f56f0f5b1ba50e131502e95057f998a6aa74',
    'refusal':{'status':'HOLD_OWNER_PERMIT','reason':'V2_PERMIT_SCOPE','continuity_broken':False}}
PUBLIC_KEYS=('mode','started_ts','initial_deposit','balance_usdt','equity_usdt','realised_usdt',
    'trades','wins','admissions','scan_mdd_usdt','reserved_usdt','risk_budget_usdt','risk_policy',
    'max_positions','max_unprotected','position_margin_usdt','max_trade_risk_usdt','portfolio_risk_usdt',
    'free_slots','unprotected_count','free_margin_usdt','reserved_notional_usdt','margin_used_usdt',
    'notional_cap_usdt','over_cap','open_count','max_leverage','primary_leverage_policy')
BOOK_KEYS=('started_ts','admissions','archived','archived_last_closed_ts','mdd','peak','consumed_signals',
    'v172_capital','v1712_restore_cancelled','v1718_archived_asset_stats',KEY,ARCHIVE_V1)
LIMIT=8*1024*1024

def require(ok,reason):
    if not ok:raise ValueError(reason)
def canonical(x):return (json.dumps(x,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':'))+'\n').encode('utf-8')
def digest(x):return hashlib.sha256(canonical(x)).hexdigest()
def exactnum(x):return type(x) in (int,float) and math.isfinite(x)
def sha(x,n=64):return type(x) is str and re.fullmatch(r'[a-f0-9]{'+str(n)+'}',x) is not None
def known_history(state):
    j=state.get(src.RUNTIME_KEY)
    old._historical(j)
    require(old.KEY not in j,'V2_EXISTING_EPOCH')
    refusal=j.get('v2_launch_refusal')
    require(refusal is None or refusal==DENIED_PROOF['refusal'],'V2_PRIOR_REFUSAL_UNKNOWN')
    return dict(decision_count=j['decision_count'],head_sha256=j['head_sha256'],
        failure_head_sha256=j['model_failure_head_sha256'],retained_v1_delta_sha256=j['model_delta']['delta_sha256'],
        historical_terminal_count=j['terminal_count'],paired_complete=j['paired_complete'],
        live_nonfatal_refusal_sha256=digest(refusal) if refusal is not None else None)
def protected_fingerprint(state,mem,closure_tree):
    # validate_pair verifies actual authoritative ledger/timestamp/twin, not a
    # dashboard proxy; existing transport already verified archive chunk files.
    book,public,active,hot=validate_pair(state,mem)
    require(not active and public.get('open_count')==0,'V2_NOT_FLAT')
    # Native compact_summary removes the redundant public open_positions list;
    # validate_pair already matches every actual slot to published active views.
    require(all(type(public.get(k)) in (int,float) and public[k]==0 for k in
        ('reserved_usdt','reserved_notional_usdt','margin_used_usdt','unprotected_count')) and
        public.get('free_slots')==2 and public.get('over_cap') is False,'V2_NOT_FLAT')
    require(exactnum(public.get('balance_usdt')) and public.get('equity_usdt')==public['balance_usdt'] and
        public.get('free_margin_usdt')==public['balance_usdt'] and book.get(KEY,{}).get('id')==RESET_ID_V2,
        'V2_PRIMARY_ACCOUNT')
    require(all(k in public for k in PUBLIC_KEYS),'V2_PRIMARY_FIELD_UNKNOWN')
    require(type(book.get('admissions')) is int and book['admissions']>=0 and
        type(public['admissions']) is int and public['admissions']>=0,'V2_ADMISSION_UNKNOWN')
    slots=book['_v167_slots']
    protected_slots=[]
    for slot in slots:
        require(book.get(slot+'_active') is None,'V2_NOT_FLAT')
        protected_slots.append(dict(slot=slot,fields={k:{'present':k in book,'value':book.get(k)}
            for k in (slot+'_active',slot+'_history',slot+'_unfilled',slot+'_daily',slot+'_prior_daily')}))
    require(type(closure_tree) is bytes and len(closure_tree)<=LIMIT,'V2_CLOSURE_TREE')
    entries=[]
    for row in closure_tree.split(b'\0'):
        if not row:continue
        text=row.decode('ascii')
        require(re.fullmatch(r'100644 blob [a-f0-9]{40}\tclosure_events/[a-f0-9]{64}\.json',text) is not None,
            'V2_CLOSURE_TREE')
        entries.append(text)
    require(len(set(entries))==len(entries),'V2_CLOSURE_TREE')
    # Include the exact primary archive refs/staged/hot records; do not
    # normalize away changed order, cancellation history or risk counters.
    body=dict(version=FINGERPRINT,account=state['alfa_runtime'],public={k:public[k] for k in PUBLIC_KEYS},
        book={k:{'present':k in book,'value':book.get(k)} for k in BOOK_KEYS},
        slots=protected_slots,primary_archive=_layout(mem,book),
        published_closed_history=state['closed_history'],closure_registry_sha256=hashlib.sha256(closure_tree).hexdigest())
    raw=src._json_bytes(body)
    require(len(raw)<=LIMIT,'V2_PRIMARY_FINGERPRINT_CAP')
    return dict(version=FINGERPRINT,sha256=hashlib.sha256(raw).hexdigest(),actual_flat=True,
        slots=len(slots),open_count=0,closure_registry_sha256=body['closure_registry_sha256'])

def ordinary_event(env):
    event=old._workflow_event(env)
    require(type(event) is dict,'V2_EVENT_UNKNOWN')
    inputs=event.get('inputs') or {}
    require(type(inputs) is dict and set(inputs)<=
        {'bootstrap','reset_session_v2','candidate_only_v2','persist',old.INPUT,NEXT_INPUT} and
        inputs.get('persist')=='true' and all(inputs.get(k,'false')=='false' for k in
        ('bootstrap','reset_session_v2','candidate_only_v2')) and inputs.get(old.INPUT,'')=='' and
        inputs.get(NEXT_INPUT,'')=='','V2_NOT_ORDINARY')
    require((event.get('repository') or {}).get('id')==base.REPO_ID and
        (event.get('repository') or {}).get('full_name')==base.REPO and
        (event.get('repository') or {}).get('private') is False and
        (event.get('sender') or {}).get('id')==int(base.OWNER_ID),'V2_OWNER_EVENT')
    number=env.get('GITHUB_RUN_NUMBER','')
    require(re.fullmatch(r'[1-9][0-9]{0,19}',number) is not None,'V2_RUN_NUMBER')
    # base.build_receipt has already checked protected owner/build/workflow/
    # run attempt1. The original provider event flags are independently read.
    return dict(event='workflow_dispatch',owner_actor_id=int(base.OWNER_ID),sender_id=int(base.OWNER_ID),
        run_number=int(number),run_attempt=1,protected_main=True,
        persist=True,bootstrap=False,reset=False,candidate=False,v2_requested=False,private_capture=False)

def make_proof(env,receipt,state,mem,repo,git=base.git_bytes):
    scope=ordinary_event(env)
    history=known_history(state)
    meta=((state.get('main_summary') or {}).get('decision_audit') or {}).get('native_dna_ab_source') or {}
    require(meta.get('status')=='SOURCE_STORED_EPHEMERAL' and meta.get('code_build_sha')==receipt['build_sha'] and
        meta.get('prior_runtime_sha')==receipt['runtime_parent'] and meta.get('asof_ts')==receipt['updated_ts'] and
        all(sha(meta.get(k)) for k in ('frame_sha256','prior_book_sha256','baseline_receipt_sha256')),'V2_NATIVE_ORDINARY_SOURCE')
    # SOURCE_STORED_EPHEMERAL only arises after source.before refuses every
    # private/reset/manual mode, and the protected event has no permit input.
    closure=git(repo,'ls-tree','-r','-z',receipt['runtime_sha'],'closure_events')
    fingerprint=protected_fingerprint(state,mem,closure)
    # V1 receipt bytes remain exact: sorted compact ASCII plus LF.
    body=dict(version=VERSION,v1_receipt_sha256=digest(receipt),receipt=receipt,ordinary_scope=scope,
        native_source_sha256=src.digest(meta),protected_primary=fingerprint,old_history=history,
        prior_denied_scope_proof=DENIED_PROOF)
    return {**body,'proof_sha256':digest(body)}

def write_proof(env,proof):
    temp=Path(env['RUNNER_TEMP'])
    require(temp.is_absolute() and temp.resolve()==temp and temp.is_dir(),'V2_OUTPUT_SCOPE')
    raw=canonical(proof);require(0<len(raw)<=16384,'V2_PROOF_CAP')
    dest=temp/OUTDIR;dest.mkdir(mode=0o700,exist_ok=False)
    fd=os.open(dest/FILE,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:f.write(raw)
    output=Path(env.get('GITHUB_OUTPUT',''))
    require(output.is_absolute() and output.parent==temp/'_runner_file_commands' and
        re.fullmatch(r'set_output_[a-f0-9-]+',output.name) is not None,'V2_OUTPUT_SCOPE')
    fd=os.open(output,os.O_WRONLY|os.O_APPEND|os.O_NOFOLLOW)
    try:
        require(stat.S_ISREG(os.fstat(fd).st_mode),'V2_OUTPUT_SCOPE')
        line=b'v2_ordinary_proof_ready=true\n'
        require(os.write(fd,line)==len(line),'V2_OUTPUT_SCOPE')
    finally:os.close(fd)

def try_emit(env,receipt,state,mem,repo,git):
    try:
        proof=make_proof(env,receipt,state,mem,repo,git)
        write_proof(env,proof)
        return True
    except Exception:
        # Hash-only companion is optional; V1 and PAPER are never blocked.
        return False
