"""Owner-only V3 flat cutover, exact committed parent, immutable native outbox.

No independent writer, exchange access, or scheduler. The existing scanner,
ledger guard, atomic generation pointer and fast-forward transport are reused.
"""
import hashlib
import json
import re
from pathlib import Path
import mexc_paper_session_reset as reset

REPO='yule4kamamchur-ai/ALFA'
REPO_ID=1503999681
OWNER='yule4kamamchur-ai'
OWNER_ID=286479969
WORKFLOW=REPO+'/.github/workflows/alfa-paper.yml@refs/heads/main'
MAX_EVENTS=8192
MAX_EVENT_BYTES=256*1024
FIELDS=('symbol','side','opened_ts','closed_ts','entry','exit','initial_stop','final_stop','tp',
        'net_usd','net_r','reason','close_origin')


def _sha(s, n):
    return isinstance(s,str) and re.fullmatch('[a-f0-9]{'+str(n)+'}',s) is not None and s!='0'*n


def require(ok, detail):
    if not ok:
        raise ValueError('ALFA V3 '+detail)


def authorize(env, root, *, bootstrap=False, experimental=False):
    expected={'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':REPO,'GITHUB_REPOSITORY_ID':str(REPO_ID),
              'GITHUB_ACTOR':OWNER,'GITHUB_ACTOR_ID':str(OWNER_ID),'GITHUB_TRIGGERING_ACTOR':OWNER,
              'GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true',
              'GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_RUN_ATTEMPT':'1',
              'GITHUB_WORKFLOW_REF':WORKFLOW,'ALFA_NEW_LEDGER':'false'}
    parent=env.get(reset.V3_PARENT_ENV)
    require(not bootstrap and not experimental and all(env.get(k)==v for k,v in expected.items())
            and root.absolute()==(Path(env.get('RUNNER_TEMP','/nonexistent'))/'alfa-private'/'.alfa-state').absolute()
            and _sha(parent,40) and parent==env.get('ALFA_RESET_PRIOR_RUNTIME_SHA')
            and _sha(env.get('GITHUB_SHA'),40) and env.get('GITHUB_WORKFLOW_SHA')==env.get('GITHUB_SHA')
            and re.fullmatch('[1-9][0-9]{0,19}',env.get('GITHUB_RUN_ID','')) is not None,
            'unauthorized or stale parent')
    require(all(env.get(k) in (None,'','false','failure','skipped') for k in
                ('ALFA_OWNER_SESSION_RESET_V2_APPROVED','ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE',
                 'ALFA_NATIVE_DNA_V2_REQUESTED','ALFA_NATIVE_DNA_V2_SUCCESSOR_REQUESTED',
                 'ALFA_CANDIDATE_ONLY_REQUESTED','ALFA_CANDIDATE_ONLY_CAPTURE',
                 'ALFA_CANDIDATE_AUTO_CAPTURE','ALFA_STAGED_CAPTURE','ALFA_AUDITED_NEW_SEGMENT_CAPTURE',
                 'ALFA_STAGED_MARKET_RECEIPTS_CAPTURE','ALFA_STAGED_DEPTH_RECEIPTS_CAPTURE',
                 'ALFA_SHADOW_PREPARE','ALFA_ATLAS_NATIVE_ALLOWED')), 'conflicting scope')
    event_path=Path(env.get('GITHUB_EVENT_PATH','/nonexistent'))
    require(event_path.is_file() and not event_path.is_symlink() and 0<event_path.stat().st_size<=65536,'missing owner event')
    event=json.loads(event_path.read_text()); inp=event.get('inputs')
    require(event.get('repository',{}).get('id')==REPO_ID and event['repository'].get('full_name')==REPO
            and event['repository'].get('private') is False and event.get('sender',{}).get('id')==OWNER_ID
            and event['sender'].get('login')==OWNER and event.get('ref') in ('main','refs/heads/main')
            and isinstance(inp,dict) and inp.get(reset.V3_PARENT_INPUT)==parent and inp.get('persist')=='true'
            and all(inp.get(k,'false')=='false' for k in ('bootstrap','reset_session_v2','candidate_only_v2'))
            and all(inp.get(k,'')=='' for k in ('dna_v2_prospective_permit','dna_v2_successor_permit','shared_off_permit','clean_profile_cutover'))
            and set(inp)<={reset.V3_PARENT_INPUT,'persist','bootstrap','reset_session_v2','candidate_only_v2',
                          'dna_v2_prospective_permit','dna_v2_successor_permit','shared_off_permit','clean_profile_cutover'},
            'invalid owner event')
    return parent


def registry_snapshot(folder, book=None):
    require(folder is not None and folder.is_dir() and not folder.is_symlink(),'missing closure registry')
    files=sorted(folder.iterdir(),key=lambda p:p.name)
    require(0<len(files)<=MAX_EVENTS,'invalid closure registry count')
    receipts={};manifest=[]
    for p in files:
        eid=p.stem
        require(p.name==eid+'.json' and _sha(eid,64) and p.is_file() and not p.is_symlink()
                and 0<p.stat().st_size<=MAX_EVENT_BYTES,'invalid closure registry member')
        raw=p.read_bytes();row=json.loads(raw)
        require(isinstance(row,dict) and row.get('event_id')==eid and row.get('schema')==1
                and row.get('source')=='ALFA_PAPER' and reset._close_id(row)==eid,'invalid closure registry identity')
        receipts[eid]=row
        manifest.append(dict(event_id=eid,sha256=hashlib.sha256(raw).hexdigest()))
    if book is not None:
        import mexc_profit_v168 as profit
        rows=reset.session_history(book,profit.rows(book,'_history'))
        for row in rows:
            receipt=receipts.get(reset._close_id(row))
            require(receipt is not None and all(receipt.get(k)==row.get(k) for k in FIELDS),
                    'closure registry does not match native V2 close')
        avax=reset.v3_closed_avax(book,book['last_summary']['asof_ts'])
        require(any(x['event_id']==reset._close_id(avax) and x['sha256']==reset.V3_AVAX_REGISTRY_SHA256
                    for x in manifest),'missing or changed exact immutable AVAX receipt')
    return manifest


def validate_archive_shape(archive):
    require(isinstance(archive,dict) and _sha(archive.get('prior_runtime_sha'),40)
            and archive.get('session',{}).get('id')==reset.RESET_ID_V2
            and archive.get('capital',{}).get('starting_balance_usdt')==100
            and archive.get('closure_registry_path')=='closure_events','invalid V2 archive')
    refs=archive.get('closure_registry_manifest')
    require(isinstance(refs,list) and 0<len(refs)<=MAX_EVENTS and all(
            isinstance(x,dict) and set(x)=={'event_id','sha256'} and _sha(x['event_id'],64)
            and _sha(x['sha256'],64) for x in refs),'invalid archived registry manifest')
    keys=[x['event_id'] for x in refs]
    ids=archive.get('visible_closure_ids')
    require(keys==sorted(set(keys)) and isinstance(ids,list) and all(_sha(x,64) for x in ids)
            and len(ids)==len(set(ids)) and set(ids)<=set(keys) and archive.get('natural_avax_event_id') in ids,
            'invalid archived closure identities')
    require(any(x['event_id']==archive['natural_avax_event_id']
                and x['sha256']==reset.V3_AVAX_REGISTRY_SHA256 for x in refs),
            'old immutable AVAX receipt mismatch')


def verify_archive_registry(archive,folder):
    validate_archive_shape(archive)
    observed={x['event_id']:x['sha256'] for x in registry_snapshot(folder)}
    require(all(observed.get(x['event_id'])==x['sha256'] for x in archive['closure_registry_manifest']),
            'old immutable closure registry changed')
