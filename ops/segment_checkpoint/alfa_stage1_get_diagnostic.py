"""Diagnostic for Stage-1 prewrite READ predicates. No caller-input URL, scanner, scan, branch, tag or comment mutation.
Public output is one enumerated triple; no error text, network payload, project fingerprint or token leaves this function.
The trusted host supplies two fixed-scope GET-only readers returning (status, json, Link), not an arbitrary mutation client.
"""
import re, time
from urllib.error import HTTPError, URLError
from http.client import RemoteDisconnected
from socket import timeout
from first_writer import (exact_config,scope_from,compile_files,Provider)
import github_prepare_segment as gp, github_witness_tail as gt
from segmented_cutover import OLD_REPO,SOURCE_REPO,NEW,PILOT,Pins
from private_fence import Hold

PASS_RESULTS={'PASS','PASS_LAST_PAGE_1_EMPTY'}
OUTCOMES=PASS_RESULTS|{'PERMISSION_DENIED','NOT_FOUND','CONFLICT','RATE_LIMIT','SERVER_ERROR','NETWORK_ERROR','SCHEMA_ERROR','UNCLASSIFIED_HOLD','TIMEOUT','PARTLY_PRESENT','CONFIG_INVALID','CURRENT_SOURCE_EXPIRED'}
GATES=set("""HOLD_CONFIG HOLD_CONFIG_PIN_TYPE HOLD_CONFIG_DEADLINE HOLD_SCOPE HOLD_REPO_OR_VISIBILITY HOLD_APP_SCOPE HOLD_INSTALLATION_SCOPE HOLD_PRIOR_PIN HOLD_CUTOVER_INPUT HOLD_PILOT_MOVED HOLD_SOURCE_GIT HOLD_COMMIT_OR_PARENT HOLD_GIT_TREE HOLD_PATH_PROOF HOLD_TREE_KIND HOLD_PRIVATE_BLOB_PIN HOLD_BLOB_API HOLD_GIT_BLOB_HASH HOLD_PILOT_BYTES HOLD_PILOT_ENVELOPE HOLD_PILOT_GZIP HOLD_PILOT_LEDGER_DIGEST HOLD_EXPECT_EXACT_PILOT HOLD_PILOT_CHRONOLOGY HOLD_PILOT_SOURCE HOLD_PILOT_BOOK_CURSOR HOLD_UNKNOWN_ACTIVE_PHASE HOLD_NOT_ORDINARY_SOURCE_RUN HOLD_RUNTIME_REF HOLD_RUNTIME_ANCESTRY HOLD_PRIMARY_JOB HOLD_PRIMARY_PERSIST HOLD_COMPARE HOLD_NO_PRIVATE_SEPARATION HOLD_SOURCE_TREE_OR_RUN HOLD_SOURCE_HEALTH HOLD_GAP_PROOF HOLD_PRIVATE_MIGRATION_PROOF HOLD_NATIVE_GENESIS HOLD_IMMUTABLE_TREE HOLD_TREE_COVERAGE HOLD_PRIVATE_TREE HOLD_UNSUPPORTED_FILE HOLD_EXISTING_PRIVATE_NAMESPACE HOLD_AMBIGUOUS_REF HOLD_REF HOLD_SCOPE_OR_DEADLINE HOLD_COMMENT_READ HOLD_BASE_WITNESS HOLD_PAGINATION HOLD_LOOKAHEAD_BODY_TYPE HOLD_LOOKAHEAD_NONEMPTY HOLD_LOOKAHEAD_NEXT HOLD_LOOKAHEAD_LAST_AFTER_ONE HOLD_LOOKAHEAD_REL_NOT_ONE HOLD_WITNESS_PAGE HOLD_COMMENT_PROVENANCE HOLD_COMMENT_ENVELOPE HOLD_WITNESS_COUNT_OR_ORDINAL HOLD_WITNESS_PROVENANCE HOLD_FIRST_PAGE HOLD_BASE_WITNESS_LOOKAHEAD HOLD_LAST_PAGE_UNKNOWN HOLD_LAST_PAGE_RACED HOLD_WITNESS_ORDER HOLD_WITNESS_BY_ID HOLD_WITNESS_VIEW_CHANGED HOLD_PROVIDER_RESPONSE HOLD_PROVIDER_BOUNDS HOLD_BLOB_BODY HOLD_READ_ONLY_ROUTE HOLD_FROZEN_BUILD_GATE HOLD_DURATION""".split())
PHASES=('CONFIG','EVENT_ATTESTATION','PRIVATE_SCOPE','SOURCE_MEMBERSHIP','PREPARE','PILOT_TREE','OLD_NAMESPACE','BASELINE_REFS','WITNESS','RESERVATION_REFS','DONE')
ROUTES=('NONE','META','INSTALLATION','PILOT_REF','SOURCE_REF','COMMIT','TREE','BLOB','RUN','JOBS','ANCESTRY','RECURSIVE_TREE','ANCHOR_REF','NEW_REF','FENCE_REF','WITNESS_PAGE','WITNESS_BY_ID')
def route(path,public,rid):
    base=gp.SBASE if public else gp.DBASE
    if path==base:return 'META'
    if not public and path=='/installation/repositories?per_page=100':return 'INSTALLATION'
    if not isinstance(path,str) or not path.startswith(base+'/') or len(path)>500:raise Hold('HOLD_READ_ONLY_ROUTE')
    tail=path[len(base):];H='[a-f0-9]{40}'
    for pattern,kind in ((r'/git/commits/'+H,'COMMIT'),(r'/git/trees/'+H,'TREE'),(r'/git/blobs/'+H,'BLOB')):
        if re.fullmatch(pattern,tail):return kind
    if public:
        for p,k in ((f'/actions/runs/{rid}','RUN'),(f'/actions/runs/{rid}/jobs?filter=latest&per_page=20','JOBS'),('/git/ref/heads/alfa-runtime','SOURCE_REF')):
            if tail==p:return k
        if re.fullmatch('/compare/'+H+r'\.\.\.'+H+r'\?per_page=1&page=2',tail):return 'ANCESTRY'
    else:
        for prefix,k in [(r'/git/trees/'+H+r'\?recursive=1','RECURSIVE_TREE'),(r'/git/ref/heads/target10-abc-v1','PILOT_REF'),
                      (r'/git/matching-refs/heads/target10-abc-v1','PILOT_REF'),(r'/git/matching-refs/heads/main','ANCHOR_REF'),
                      (r'/git/matching-refs/heads/decision-observation-v1','NEW_REF'),(r'/git/matching-refs/tags/alfa-fence-[a-f0-9]{64}','FENCE_REF'),
                      (r'/comments\?per_page=1&page=[1-9][0-9]{0,6}','WITNESS_PAGE'),(r'/comments/[1-9][0-9]{0,17}','WITNESS_BY_ID')]:
            if re.fullmatch(prefix,tail):return k
    raise Hold('HOLD_READ_ONLY_ROUTE')
def hc(code):
    if code in (401,403):return 'PERMISSION_DENIED'
    if code==404:return 'NOT_FOUND'
    if code in (409,422):return 'CONFLICT'
    if code==429:return 'RATE_LIMIT'
    return 'SERVER_ERROR' if type(code) is int and 500<=code<600 else 'SCHEMA_ERROR'

def diagnose(raw,read_private,read_public,*,source_commit,source_run_id,now=time.time):
    """Re-evaluates only current GET predicates. Original run env never fabricated; token minting/owner_gate outside.
    Do not supply existing writable client objects here. A single read identity does not prove two previous credentials.
    """
    phase='CONFIG';rt='NONE'
    def result(status):
        return ((phase if phase in PHASES else 'CONFIG'),(rt if rt in ROUTES else 'NONE'),
                status if status in (GATES|OUTCOMES) else 'UNCLASSIFIED_HOLD')
    try:
        cfg=exact_config(raw);s=scope_from(cfg);s.validate()
        phase='EVENT_ATTESTATION'
        if not (s.repository_id==OLD_REPO and cfg['source_commit']==source_commit and cfg['source_run_id']==source_run_id):
            return result('HOLD_FROZEN_BUILD_GATE')
        if now()>=cfg['expires_unix']:return result('CURRENT_SOURCE_EXPIRED')
        count=0;deadline=time.monotonic()+125
        def get(path,public=False):
            nonlocal rt,count
            rt=route(path,public,source_run_id);count+=1
            if count>110 or time.monotonic()>=deadline:raise Hold('HOLD_DURATION')
            o=(read_public if public else read_private)(path)
            if type(o) is not tuple or len(o)!=3 or type(o[0]) is not int or type(o[2]) is not str:raise Hold('HOLD_PROVIDER_RESPONSE')
            if o[0]!=200:raise HTTPError('about:blank',o[0],'',{},None)
            return o
        class R:
            def get(self,path):return get(path)[1]
            def call(self,l,method,path,body=None,expected=200):
                if method!='GET' or body is not None or expected!=200:raise Hold('HOLD_READ_ONLY_ROUTE')
                _,o,k=get(path);return o,k
            r=None
        reader=R()
        phase='PRIVATE_SCOPE'
        gp.ensure_meta(reader.get,gp.DBASE,OLD_REPO,True);apps=reader.get('/installation/repositories?per_page=100')
        q=apps.get('repositories')
        if type(q) is not list or len(q)!=1 or apps.get('total_count')!=1 or q[0].get('id')!=OLD_REPO or q[0].get('full_name')!=gp.DBASE[7:] or q[0].get('private') is not True:
            raise Hold('HOLD_APP_SCOPE')
        phase='SOURCE_MEMBERSHIP';p=Pins(OLD_REPO,PILOT,cfg['pilot_commit'],cfg['pilot_blob'],cfg['pilot_envelope_sha256'],cfg['pilot_inner_sha256'])
        prepared=gp.verify(p,source_commit,source_run_id,reader.get,lambda path:get(path,True)[1])
        phase='PREPARE';_,st=compile_files(cfg,s,prepared)
        phase='PILOT_TREE';_,old=Provider.leaves(reader,cfg['pilot_commit'])
        phase='OLD_NAMESPACE'
        if old.get('target10/checkpoint.json')!=cfg['pilot_blob'] or any(k.startswith('decision-observation/') for k in old):raise Hold('HOLD_EXISTING_PRIVATE_NAMESPACE')
        phase='BASELINE_REFS'
        if Provider.ref(reader,PILOT)!=cfg['pilot_commit'] or Provider.ref(reader,'refs/heads/main')!=cfg['anchor_commit']:raise Hold('HOLD_SCOPE_OR_DEADLINE')
        phase='WITNESS'
        b=gt.Baseline(cfg['baseline_comment_id'],cfg['baseline_comment_body_sha256']);singleton=[]
        w=gt.tail_reader(s,b,lambda path:get(path),observe_singleton=singleton.append)
        phase='RESERVATION_REFS'
        empty=[Provider.ref(reader,k) is None for k in (*st.tags(s),NEW)]
        if w.latest is not None or not all(empty):return result('PARTLY_PRESENT')
        phase='DONE';rt='NONE';return result('PASS_LAST_PAGE_1_EMPTY' if singleton==['LAST_PAGE_1_EMPTY'] else 'PASS')
    except HTTPError as e:return result(hc(e.code))
    except (timeout,TimeoutError):return result('TIMEOUT')
    except (URLError,RemoteDisconnected,OSError):return result('NETWORK_ERROR')
    except Hold as e:return result(e.args[0] if len(e.args)==1 and type(e.args[0]) is str else 'UNCLASSIFIED_HOLD')
    except (ValueError,TypeError,KeyError,AttributeError):return result('CONFIG_INVALID' if phase=='CONFIG' else 'SCHEMA_ERROR')
    except Exception:return result('UNCLASSIFIED_HOLD')
