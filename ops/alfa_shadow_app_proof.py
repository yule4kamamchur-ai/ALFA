"""Manual synthetic GitHub App proof; no transport, ledger, market or scanner imports."""
import base64
import hashlib
import json
import os
import re
import secrets
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

SOURCE='yule4kamamchur-ai/ALFA'
SINK='yule4kamamchur-ai/ALFA-SHADOW-LOG'
SID=1505167913
BRANCH='permissions-canary-v1'
BASE='/repos/'+SINK
WORKFLOW=SOURCE+'/.github/workflows/alfa-shadow-app-proof.yml@refs/heads/main'
MAX=512_000

def require(condition):
    if not condition: raise ValueError('Proof unavailable')

def encoded(v):
    return json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False).encode()

def oid(blob):
    return hashlib.sha1(b'blob '+str(len(blob)).encode()+b'\0'+blob,usedforsecurity=False).hexdigest()

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None

def client(token):
    require(bool(token))
    http=build_opener(NoRedirect())
    def api(method,path,data=None):
        # All routes are built here from constants, a validated decimal run ID or a full Git SHA.
        require(method in ('GET','PUT') and (path.startswith(BASE) or path=='/installation/repositories?per_page=100'))
        req=Request('https://api.github.com'+path,method=method, data=None if data is None else encoded(data),
                    headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json',
                             'X-GitHub-Api-Version':'2022-11-28','Content-Type':'application/json',
                             'User-Agent':'ALFA-private-App-synthetic-proof'})
        with http.open(req,timeout=8) as response:
            raw=response.read(MAX+1)
        require(len(raw)<=MAX)
        return json.loads(raw)
    return api

def _scope(env):
    exact={'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':SOURCE,'GITHUB_REPOSITORY_ID':'1503999681',
           'GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_RUN_ATTEMPT':'1',
           'GITHUB_REF':'refs/heads/main','GITHUB_WORKFLOW_REF':WORKFLOW}
    require(all(env.get(k)==v for k,v in exact.items()))
    h=env.get('GITHUB_SHA',''); i=env.get('GITHUB_RUN_ID','')
    require(re.fullmatch('[0-9a-f]{40}',h) and env.get('REVIEWED_HEAD')==h)
    require(re.fullmatch('[1-9][0-9]{0,15}',i))
    return h,i

def prove(api,env,nonce=lambda:secrets.token_hex(16)):
    h,i=_scope(env)
    r=api('GET',BASE)
    require(r.get('id')==SID and r.get('full_name')==SINK and r.get('private') is True and r.get('visibility')=='private')
    selected=api('GET','/installation/repositories?per_page=100')
    repos=selected.get('repositories')
    require(type(selected.get('total_count')) is int and selected['total_count']==1 and isinstance(repos,list) and len(repos)==1 and
            repos[0].get('id')==SID and repos[0].get('full_name')==SINK and repos[0].get('private') is True)
    leaf='checks/app-contents-v1/run-'+i+'.json'; endpoint=BASE+'/contents/'+leaf
    try:api('GET',endpoint+'?ref='+BRANCH)
    except HTTPError as exc:
        if exc.code!=404:raise
    else:raise ValueError('Not a fresh proof')
    fresh=nonce();require(re.fullmatch('[0-9a-f]{32}',fresh))
    raw=encoded(dict(version='ALFA_MANUAL_APP_CONTENTS_PROOF_V1',synthetic=True,contains_market_or_trade_data=False,
                     head=h,run_id=int(i),attempt=1,nonce=fresh))
    try:
        put=api('PUT',endpoint,dict(branch=BRANCH,message='Synthetic private App write proof [skip ci]',content=base64.b64encode(raw).decode()))
    except (URLError,OSError) as exc:
        # An explicit denial or CAS conflict isn't successful even if the path already exists.
        if isinstance(exc,HTTPError) and not (exc.code in (408,504) or 500<=exc.code<=599):raise
        hits=api('GET',BASE+'/commits?'+urlencode({'sha':BRANCH,'path':leaf,'per_page':1}))
        require(isinstance(hits,list) and len(hits)==1)
        commit=hits[0].get('sha')
    else:
        c=put.get('content',{})
        require(c.get('path')==leaf and c.get('type')=='file' and c.get('sha')==oid(raw))
        commit=put.get('commit',{}).get('sha')
    require(isinstance(commit,str) and re.fullmatch('[0-9a-f]{40}',commit))
    change=api('GET',BASE+'/commits/'+commit)
    files=change.get('files')
    require(change.get('sha')==commit and isinstance(change.get('parents'),list) and len(change['parents'])==1 and
            isinstance(files,list) and len(files)==1 and files[0].get('filename')==leaf and files[0].get('status')=='added')
    v=api('GET',endpoint+'?ref='+commit)
    require(v.get('path')==leaf and v.get('type')=='file' and v.get('encoding')=='base64' and
            type(v.get('size')) is int and v['size']==len(raw) and v.get('sha')==oid(raw))
    require(base64.b64decode(''.join(v['content'].split()),validate=True)==raw)
    return commit

if __name__=='__main__':
    try: prove(client(os.environ.pop('ALFA_APP_PROBE_TOKEN','')),os.environ)
    except Exception:
        print('ALFA_APP_PROOF_HOLD',file=sys.stderr);sys.exit(2)
    print('ALFA_APP_FRESH_WRITE_IMMUTABLE_READBACK_OK')
