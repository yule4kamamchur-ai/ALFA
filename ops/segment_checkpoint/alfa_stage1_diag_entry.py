"""Owner/main-only GET preflight. No CLI, supplied URL, artifact, trade, retry or private write."""
from pathlib import Path
import sys,os,time,json
from urllib.request import build_opener,Request,HTTPRedirectHandler,ProxyHandler
sys.path.insert(0,str(Path(__file__).resolve().parent))
from alfa_stage1_get_diagnostic import diagnose,route,PHASES,ROUTES,GATES,OUTCOMES,PASS_RESULTS
from first_writer import exact_config,OWNER,PUB,WF as WRITER_WF
from private_fence import Hold,hx
SOURCE='cecf5b36132f8cfa8f955867b1227b2cb7be8c91'
RUN=50985479807
DIAG_WF='.github/workflows/alfa-private-segment-get-diagnostic.yml'
def gate(e,cfg,now):
    req=dict(GITHUB_ACTOR_ID=OWNER,GITHUB_ACTIONS='true',GITHUB_REPOSITORY=PUB,GITHUB_REPOSITORY_ID='1503999681',
       GITHUB_REF='refs/heads/main',GITHUB_REF_PROTECTED='true',GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_RUN_ATTEMPT='1',
       GITHUB_WORKFLOW_REF=PUB+'/'+DIAG_WF+'@refs/heads/main')
    return (all(e.get(k)==v for k,v in req.items()) and bool(e.get('GITHUB_ACTOR')) and e.get('GITHUB_TRIGGERING_ACTOR')==e['GITHUB_ACTOR']
        and hx(e.get('REVIEWED_HEAD'),40) and e['REVIEWED_HEAD']==e.get('GITHUB_SHA')==e.get('GITHUB_WORKFLOW_SHA')
        and e.get('READ_INSTALLATION_ID')==str(cfg['installation_id']) and cfg['source_commit']==SOURCE and cfg['source_run_id']==RUN
        and now<cfg['expires_unix']<=now+7200)
class FixedOrigin(HTTPRedirectHandler):
    def redirect_request(self,*a):return None
def make_reader(token,public,deadline):
    if type(token) is not str or not 0<len(token)<=4000:raise Hold('HOLD_FROZEN_BUILD_GATE')
    op=build_opener(ProxyHandler({}),FixedOrigin());total=0
    def get(path):
        nonlocal total
        route(path,public,RUN)
        remaining=deadline-time.monotonic()
        if remaining<=0:raise Hold('HOLD_DURATION')
        req=Request('https://api.github.com'+path,method='GET',data=None,headers={'User-Agent':'ALFA-stage1-bounded-read',
          'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28','Authorization':'Bearer '+token})
        with op.open(req,timeout=min(7.,remaining)) as response:
            data=response.read(1550001);status=response.status;link=response.headers.get('Link','')
        total+=len(data)
        if len(data)>1550000 or total>6500000 or time.monotonic()>deadline:raise Hold('HOLD_PROVIDER_BOUNDS')
        return status,json.loads(data),link
    return get
def main(e):
    try:
        raw=e.get('ALFA_SEGMENT_EPOCH_PINS');cfg=exact_config(raw)
        if not gate(e,cfg,time.time()):return ('EVENT_ATTESTATION','NONE','HOLD_FROZEN_BUILD_GATE')
        deadline=time.monotonic()+min(125.,max(0.,cfg['expires_unix']-time.time()))
        return diagnose(raw,make_reader(e.get('PRIVATE_READ_TOKEN'),False,deadline),make_reader(e.get('PUBLIC_READ_TOKEN'),True,deadline),
                        source_commit=SOURCE,source_run_id=RUN)
    except Exception:return ('CONFIG','NONE','CONFIG_INVALID')
if __name__=='__main__':
    p,r,c=main(os.environ)
    if p not in PHASES or r not in ROUTES or c not in GATES|OUTCOMES:p,r,c='CONFIG','NONE','UNCLASSIFIED_HOLD'
    print('ALFA_STAGE1_READONLY',p,r,c);sys.exit(0 if c in PASS_RESULTS else 2)
