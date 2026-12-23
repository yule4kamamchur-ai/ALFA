"""One read-only diagnostic of failed detached child receipt. Never signs.
This is not the production detached signer lane: it calls identical scoped read
primitives with immutable child pins, and never emits signer outputs or a digest.
"""
import os
from urllib.request import build_opener
import alfa_detached_receipt as d
RUN=51323395908
BUILD='142d4b137c0a9dc8e9b486f9f6be730ee88f5ef9'
DIGEST='f4f197ef235857078e60a07662cfe51238215bd980a4875a6aa1b75a34523ea3'
ARTIFACT=17658316902
BRANCH='refs/heads/research/detached-reader-diagnostic-20261223'

def lane(env):
    expected={'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':d.REPO,'GITHUB_REPOSITORY_ID':str(d.REPO_ID),
              'GITHUB_REF':BRANCH,'GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_RUN_ATTEMPT':'1',
              'GITHUB_ACTOR_ID':d.OWNER_ID,'APPROVE_READER_DIAGNOSTIC':'true',
              'GITHUB_WORKFLOW_REF':d.REPO+'/.github/workflows/alfa-ci.yml@'+BRANCH}
    if not (all(env.get(k)==v for k,v in expected.items()) and env.get('GITHUB_ACTOR') and
            env.get('GITHUB_ACTOR')==env.get('GITHUB_TRIGGERING_ACTOR') and d.sha(env.get('GITHUB_SHA')) and
            env.get('GITHUB_SHA')==env.get('REVIEWED_DIAGNOSTIC_BUILD')==env.get('GITHUB_WORKFLOW_SHA')):
        raise d.DiagnosticHold('HOLD_DIAGNOSTIC_LANE')

def probe(env,opener=None):
    lane(env)
    token=env.get('ALFA_SOURCE_READ_TOKEN','')
    if not (type(token) is str and 12<=len(token)<=4096):raise d.DiagnosticHold('HOLD_DIAGNOSTIC_TOKEN')
    opener=opener or build_opener(d.NoRedirect())
    d.stage('SOURCE_RUN',d.source_run,d.stage('SOURCE_RUN',d.get_json,opener,f'/actions/runs/{RUN}',token),RUN,BUILD)
    meta=d.stage('ARTIFACT_META',d.artifact_meta,d.stage('ARTIFACT_META',d.get_json,opener,f'/actions/runs/{RUN}/artifacts?name={d.NAME}&per_page=2',token),RUN,BUILD)
    if meta[0]!=ARTIFACT:raise d.DiagnosticHold('HOLD_DIAGNOSTIC_ARTIFACT_PIN')
    receipt=d.stage('RECEIPT_DECODE',d.decode_receipt,d.stage('ARTIFACT_DOWNLOAD',d.download,opener,token,meta[0]),meta,RUN,BUILD,DIGEST)
    d.stage('NATIVE_BYTES',d.verify_native,receipt,opener)

def main():
    try:probe(os.environ)
    except d.DiagnosticHold as exc:
        # DiagnosticHold originates solely in reviewed local fixed enum checks.
        print(str(exc));return 3
    except Exception:print('HOLD_DIAGNOSTIC_UNKNOWN_STAGE');return 3
    print('EXACT_READER_DIAGNOSTIC_PASS');return 0
if __name__=='__main__':raise SystemExit(main())
