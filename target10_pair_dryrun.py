"""Read-only isolated prospective model proposal. No custody client or writer.
One historical anchor + direct child from approved native source receipts. Does
not publish books, infer independent fills, create genesis or change any ledger.
"""
import os,hashlib
from pathlib import Path
from dataclasses import dataclass
import verify_public_receipt as public
from target10_signed_source import SourceRequest,preflight
from research import target10_economic_proposal as economic
from custody_protocol import Hold,require,oid

BRANCH='refs/heads/research/target10-signed-pair-dryrun-20261223'
SOURCE_BUILD='142d4b137c0a9dc8e9b486f9f6be730ee88f5ef9'
# Explicit non-production sentinel authority, never emitted or written.
DRY_GENESIS=hashlib.sha256(b'TARGET10_IN_MEMORY_DRY_RUN_NOT_CUSTODY').hexdigest()

@dataclass(frozen=True)
class ReadOnlySourcePin:
    source_build:str
    def validate(self):
        require(self.source_build==SOURCE_BUILD,'HOLD_DRY_SOURCE_BUILD')

def lane(env):
    expected={'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':public.REPO,'GITHUB_REPOSITORY_ID':str(public.REPO_ID),
              'GITHUB_REF':BRANCH,'GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_RUN_ATTEMPT':'1',
              'GITHUB_ACTOR_ID':str(public.OWNER_ID),'APPROVE_PAIR_DRYRUN':'true',
              'GITHUB_WORKFLOW_REF':public.REPO+'/.github/workflows/alfa-ci.yml@'+BRANCH,
              'ALFA_APPROVED_SOURCE_BUILD':SOURCE_BUILD}
    require(all(env.get(k)==v for k,v in expected.items()) and env.get('GITHUB_ACTOR') and
            env.get('GITHUB_ACTOR')==env.get('GITHUB_TRIGGERING_ACTOR') and oid(env.get('GITHUB_SHA')) and
            env['GITHUB_SHA']==env.get('REVIEWED_PAIR_BUILD')==env.get('GITHUB_WORKFLOW_SHA'),'HOLD_PAIR_DRYRUN_LANE')

def dry_run(source_repo,model_build,*,report_verified=False):
    require(oid(model_build),'HOLD_DRY_MODEL_BUILD')
    public.require_pair(public.APPROVED_PINS)
    old,new=(pin.receipt() for pin in public.APPROVED_PINS)
    requests=tuple(SourceRequest(r['runtime_sha'],r['build_sha'],r['run_id'],r['updated_ts']) for r in (old,new))
    try:lookup=preflight(source_repo,ReadOnlySourcePin(SOURCE_BUILD),requests)
    except public.DiagnosticHold:raise
    except public.Hold:raise
    except Exception:raise Hold('HOLD_PAIR_NATIVE_SOURCE') from None
    if report_verified is True:print('PUBLIC_DETACHED_SIGNATURE_PAIR_VERIFIED')
    # Existing signed source verifier authenticated both exact native snapshots.
    # Context below is deliberately in-memory only; no actual custody authority.
    ctx=economic.Context(economic.REPO_ID,economic.BRANCH,1,DRY_GENESIS,model_build,SOURCE_BUILD,
                         economic.runner.APPROVED_CONFIG_SHA256,'0'*40,DRY_GENESIS,0,
                         old['runtime_sha'],old['updated_ts'],None)
    try:prop=economic.propose(source_repo,ctx,{},new['runtime_sha'],approved=True,receipt_lookup=lookup)
    except Exception:raise Hold('HOLD_PAIR_MODEL_PROPOSAL') from None
    economic.check_files(prop.files)
    require(prop.source_sha==new['runtime_sha'] and prop.source_ts==new['updated_ts'] and
            prop.source_receipt_sha256==public.APPROVED_PINS[1].receipt_digest and
            prop.manifest_sha256==economic.sha(prop.files[economic.MANIFEST]),'HOLD_DRY_PROPOSAL')
    state=economic.decode(prop.files[economic.STATE]);manifest=economic.decode(prop.files[economic.MANIFEST])
    require(state['mode']==economic.model.MODE_LABEL and set(state['accounts'])==set(economic.model.MODELS)
            and state['cycles']==1 and manifest['authority']==ctx.authority() and manifest['seq']==1
            and manifest['checksums']=={k:economic.sha(v) for k,v in prop.files.items() if k!=economic.MANIFEST}
            and all(prop.files[economic.BOOKS[k]]==economic.book_bytes(state,k) for k in economic.model.MODELS),
            'HOLD_DRY_BOOK_ISOLATION')
    return True

def main():
    try:
        lane(os.environ)
        temp=Path(os.environ['RUNNER_TEMP']);src=temp/'alfa-source-proof'
        require(temp.is_absolute() and src.resolve()==src and src.is_dir(),'HOLD_DRY_SOURCE_PATH')
        dry_run(str(src),os.environ['GITHUB_SHA'],report_verified=True)
    except public.DiagnosticHold as exc:print(str(exc));return 3
    except Hold as exc:
        safe={'HOLD_PAIR_DRYRUN_LANE','HOLD_DRY_SOURCE_PATH','HOLD_DRY_MODEL_BUILD','HOLD_PAIR_NATIVE_SOURCE',
              'HOLD_PAIR_MODEL_PROPOSAL','HOLD_DRY_PROPOSAL','HOLD_DRY_BOOK_ISOLATION'}
        print(str(exc) if str(exc) in safe else 'HOLD_ECONOMIC_PAIR_DRY_RUN');return 3
    except Exception:print('HOLD_ECONOMIC_PAIR_DRY_RUN');return 3
    # This is a proposal, not a custody write or evidence of independent fills.
    print('ECONOMIC_DRY_RUN_PASS')
    return 0
if __name__=='__main__':raise SystemExit(main())
