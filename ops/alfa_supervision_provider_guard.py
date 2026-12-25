"""Read-only provider readiness for future 0012 cutover.

Current ordinary workflow remains enabled. This module can only observe
the exact ALFA repository, workflow, refs and effective rules. It never
disables a workflow, creates refs, or grants write authority. Historical
old-run restore and non-force CAS barriers are independently enforced by
the transactional Git writer after a separately authorized cutover.
"""
import json
import os
import re
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError

from ops.alfa_supervision_controller import LEGACY_WORKFLOW_ID,LEGACY_WORKFLOW_PATH
from alfa_supervision_lease import Hold,Owner,AttemptStatus

REPO='yule4kamamchur-ai/ALFA'
BASE='https://api.github.com/repos/'+REPO
SHA=re.compile('[a-f0-9]{40}')
REFS=('alfa-runtime','alfa-supervision-lease')
NONTERMINAL=('queued','in_progress','requested','waiting','pending')
MAX_RESPONSE=2_000_000


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise Hold('PROVIDER_REDIRECT_FORBIDDEN')


def _need(ok,reason):
    if not ok:raise Hold(reason)


class ReadOnlyProvider:
    def __init__(self,token):
        _need(type(token) is str and bool(token) and '\n' not in token and '\r' not in token,'PROVIDER_READ_AUTH_REQUIRED')
        self._token=token;self._opener=build_opener(_NoRedirect())

    def _get(self,path):
        # Every allowed path is fixed below; callers cannot request arbitrary URLs.
        allowed={'/actions/workflows/'+str(LEGACY_WORKFLOW_ID),'/git/ref/heads/main',
            *('/git/ref/heads/'+r for r in REFS),*('/rules/branches/'+r for r in REFS),
            *('/actions/workflows/'+str(LEGACY_WORKFLOW_ID)+'/runs?status='+s+'&per_page=1' for s in NONTERMINAL)}
        _need(path in allowed or re.fullmatch(r'/actions/runs/[1-9][0-9]*/attempts/[1-9][0-9]*',path),'PROVIDER_PATH_SCOPE')
        url=BASE+path
        req=Request(url,method='GET',headers={'Authorization':'Bearer '+self._token,
            'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28','User-Agent':'ALFA-0012-readiness'})
        try:
            with self._opener.open(req,timeout=7.) as response:
                _need(response.status==200 and response.geturl()==url,'PROVIDER_RESPONSE_SCOPE')
                raw=response.read(MAX_RESPONSE+1);_need(len(raw)<=MAX_RESPONSE,'PROVIDER_RESPONSE_LIMIT')
                return json.loads(raw)
        except (HTTPError,ValueError,OSError) as exc:
            # No raw headers, URLs with secrets or response body in evidence.
            raise Hold('PROVIDER_READ_UNVERIFIED') from exc

    def current_attempt(self,owner):
        """Exact running dispatcher witness for same-owner renewal only."""
        _need(type(owner) is Owner and owner.attempt==1,'PROVIDER_OWNER_IDENTITY')
        owner.validate()
        _need(os.getenv('GITHUB_REPOSITORY')==REPO and os.getenv('GITHUB_RUN_ID')==str(owner.run_id)
            and os.getenv('GITHUB_RUN_ATTEMPT')==str(owner.attempt) and os.getenv('GITHUB_SHA')==owner.build_sha
            and os.getenv('GITHUB_EVENT_NAME')=='workflow_dispatch'
            and os.getenv('GITHUB_WORKFLOW_REF')==REPO+'/'+LEGACY_WORKFLOW_PATH+'@refs/heads/main',
            'PROVIDER_CURRENT_PROCESS_IDENTITY')
        run=self._get('/actions/runs/'+str(owner.run_id)+'/attempts/'+str(owner.attempt))
        _need(type(run) is dict and run.get('id')==owner.run_id and run.get('run_attempt')==owner.attempt
            and run.get('head_sha')==owner.build_sha and run.get('workflow_id')==LEGACY_WORKFLOW_ID
            and run.get('event')=='workflow_dispatch' and run.get('head_branch')=='main'
            and run.get('repository',{}).get('full_name')==REPO and run.get('actor',{}).get('login')=='yule4kamamchur-ai'
            and run.get('status')=='in_progress' and run.get('conclusion') is None,
            'PROVIDER_CURRENT_ATTEMPT_UNVERIFIED')
        return AttemptStatus(owner,'in_progress',None)

    def inspect(self,*,approved_main):
        _need(type(approved_main) is str and SHA.fullmatch(approved_main),'PROVIDER_MAIN_PIN_REQUIRED')
        main=self._get('/git/ref/heads/main')
        _need(type(main) is dict and main.get('ref')=='refs/heads/main'
            and main.get('object',{}).get('type')=='commit' and main['object'].get('sha')==approved_main,
            'PROVIDER_MAIN_MOVED')
        workflow=self._get('/actions/workflows/'+str(LEGACY_WORKFLOW_ID))
        _need(type(workflow) is dict and workflow.get('id')==LEGACY_WORKFLOW_ID and workflow.get('path')==LEGACY_WORKFLOW_PATH,
            'LEGACY_WORKFLOW_IDENTITY_CHANGED')
        if workflow.get('state')!='disabled_manually':
            return {'status':'HOLD_LEGACY_WORKFLOW_NOT_DISABLED','provider_write_authority':False}
        counts={}
        for status in NONTERMINAL:
            rows=self._get('/actions/workflows/'+str(LEGACY_WORKFLOW_ID)+'/runs?status='+status+'&per_page=1')
            _need(type(rows) is dict and type(rows.get('total_count')) is int and rows['total_count']>=0
                and type(rows.get('workflow_runs')) is list,'LEGACY_RUN_LIST_UNVERIFIED')
            counts[status]=rows['total_count']
            if rows['total_count']!=0 or rows['workflow_runs']:
                return {'status':'HOLD_LEGACY_RUNS_NOT_DRAINED','provider_write_authority':False}
        rules={}
        for ref in REFS:
            body=self._get('/rules/branches/'+ref)
            _need(type(body) is list and all(type(x) is dict for x in body),'PROVIDER_RULES_UNVERIFIED')
            types={x.get('type') for x in body}
            # Effective non-fast-forward and deletion restrictions are
            # necessary, but not sufficient without exact bypass policy.
            if not {'non_fast_forward','deletion'}<=types:
                return {'status':'HOLD_REF_PROTECTION_UNVERIFIED','provider_write_authority':False}
            rules[ref]=sorted(t for t in types if type(t) is str)
        # Do not infer no-bypass from effective rule names. Before real
        # activation independently verify full ruleset/protection + actor
        # bypass policy, credential/dispatch authority and exact two-ref genesis.
        return {'status':'HOLD_PROVIDER_WRITE_AUTHORITY_NOT_RELEASED','legacy_drained':counts,
            'effective_rule_types':rules,'provider_write_authority':False}
