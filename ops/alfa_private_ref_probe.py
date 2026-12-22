"""Manual synthetic refs+control-plane comment conformance. Never handles scanner/trading data.
Two create-only lightweight refs at an EXISTING approved synthetic commit; one private
commit-comment on an existing inert commit. No file, branch, release, PATCH or DELETE route.
"""
import base64,hashlib,json,os,re,sys,time
from datetime import datetime,timezone
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.parse import quote
BASE='/repos/yule4kamamchur-ai/ALFA-SHADOW-LOG'; NAME=BASE[7:]; SID=1505167913
SRC='yule4kamamchur-ai/ALFA'; WF=SRC+'/.github/workflows/alfa-private-ref-witness-probe.yml@refs/heads/main'
LIST='/installation/repositories?per_page=100'; LAST=BASE+'/comments?per_page=1'
H=lambda b:hashlib.sha256(b).hexdigest()
enc=lambda v:json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def ck(v):
    if not v:raise ValueError('HOLD')
def oid(v):return type(v) is str and bool(re.fullmatch('[a-f0-9]{40}',v)) and v!='0'*40
def pos(v):return type(v) is int and 0<v<2**63
def unique(items):
    d={}
    for k,v in items:
        ck(k not in d);d[k]=v
    return d
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):return None
def api(token,writekind,clock):
    ck(type(token) is str and len(token)>0)
    http=build_opener(NoRedirect())
    def call(method,path,data=None):
        ck(path==LIST or path==BASE or path.startswith(BASE+'/'))
        ck(re.fullmatch(r'[/A-Za-z0-9_?=&.\-]+',path) and '..' not in path)
        if method=='POST':
            ck((writekind=='ref' and path==BASE+'/git/refs') or
               (writekind=='comment' and re.fullmatch(BASE+'/commits/[0-9a-f]{40}/comments',path)))
        else:ck(method=='GET' and data is None)
        req=Request('https://api.github.com'+path,method=method,data=None if data is None else enc(data),headers={
           'User-Agent':'ALFA-private-ref-conformance','Authorization':'Bearer '+token,
           'Accept':'application/vnd.github+json','Content-Type':'application/json','X-GitHub-Api-Version':'2022-11-28'})
        ck(clock()>0)
        with http.open(req,timeout=min(6,clock())) as response:
            raw=response.read(128001);status=response.status;link=response.headers.get('Link','')
        ck(clock()>0 and len(raw)<=128000)
        return status,json.loads(raw,object_pairs_hook=unique),link
    return call
def run(w,r,e,cfg,now=time.time):
    stop=min(now()+90,cfg['expires'])
    def before():ck(now()<stop)
    ck(set(cfg)=={'reviewed','target','anchor','expires','bot_id','synthetic_events_approved','epoch'})
    ck(all(oid(cfg[k]) for k in ('reviewed','target','anchor')) and cfg['target']!=cfg['anchor'])
    ck(type(cfg['epoch']) is str and re.fullmatch('[0-9a-f]{32}',cfg['epoch']) and cfg['epoch']!='0'*32)
    ck(cfg['synthetic_events_approved'] is True and pos(cfg['bot_id']) and pos(cfg['expires']) and now()<cfg['expires']<=now()+3*3600)
    exact={'GITHUB_ACTOR_ID':'286479969','GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':SRC,'GITHUB_REPOSITORY_ID':'1503999681','GITHUB_EVENT_NAME':'workflow_dispatch',
      'GITHUB_RUN_ATTEMPT':'1','GITHUB_REF':'refs/heads/main','GITHUB_REF_PROTECTED':'true','GITHUB_WORKFLOW_REF':WF,
      'GITHUB_WORKFLOW_SHA':cfg['reviewed'],'GITHUB_SHA':cfg['reviewed'],'REVIEWED_HEAD':cfg['reviewed']}
    ck(all(e.get(k)==v for k,v in exact.items()) and re.fullmatch('[1-9][0-9]{0,15}',e.get('GITHUB_RUN_ID','')))
    def call(a,m,p,data=None,accept=200):
        before();status,body,links=a(m,p,data);before();ck(status==accept);return body,links
    def get(a,p):return call(a,'GET',p)[0]
    def scope(a):
        q=get(a,BASE);ck(q.get('id')==SID and q.get('full_name')==NAME and q.get('private') is True and q.get('visibility')=='private' and q.get('default_branch')=='main' and not q.get('archived'))
        v=get(a,LIST);ck(v.get('total_count')==1 and len(v.get('repositories',[]))==1)
        o=v['repositories'][0];ck(o.get('id')==SID and o.get('full_name')==NAME and o.get('private') is True)
    scope(w);scope(r)
    tag=lambda x:'refs/tags/alfa-synth-fence-v1-'+H(enc([SID,cfg['epoch'],x]))[:48]
    n1,n2=tag('ordinal-1'),tag('synthetic-cycle-1')
    def refok(v,name,sha):
        ck(v.get('ref')==name and v.get('object',{}).get('type')=='commit' and v['object'].get('sha')==sha)
    def ref(name,sha):refok(get(r,BASE+'/git/ref/'+name.removeprefix('refs/')),name,sha)
    def anchors():
        ref('refs/heads/main',cfg['anchor']);ref('refs/heads/permissions-canary-v1',cfg['target'])
    def trees():
        for sha in [cfg['anchor'],cfg['target']]:
            g=get(r,BASE+'/git/commits/'+sha);ck(g.get('sha')==sha and oid(g.get('tree',{}).get('sha')))
            tree=get(r,BASE+'/git/trees/'+g['tree']['sha']+'?recursive=1')
            ck(tree.get('sha')==g['tree']['sha'] and tree.get('truncated') is False and type(tree.get('tree')) is list and
               all(type(i) is dict and type(i.get('path')) is str and not i['path'].casefold().startswith('.github/workflows/') for i in tree['tree']))
    anchors();trees()
    # Narrow first-epoch fixture: an existing/global comment or any pagination is HOLD.
    # No matching-ref 404 is used as permission. Never grant from an existing ref/comment.
    arr,links=call(r,'GET',LAST);ck(arr==[] and not links)
    for n in (n1,n2):
        arr,links=call(r,'GET',BASE+'/git/matching-refs/'+n.removeprefix('refs/'));ck(arr==[] and not links)
    scope(r)
    for n in (n1,n2):
        ans,unused=call(w,'POST',BASE+'/git/refs',{'ref':n,'sha':cfg['target']},201)
        refok(ans,n,cfg['target']);ref(n,cfg['target'])
    anchors();ref(n1,cfg['target']);ref(n2,cfg['target'])
    arr,links=call(r,'GET',LAST);ck(arr==[] and not links)
    stamp=enc(dict(v='ALFA_PRIVATE_REF_FENCE_FIXTURE_V1',synthetic=True,no_market_data=True,ordinal=1,
        seal=H(enc([n1,n2,cfg['target'],cfg['anchor'],cfg['epoch'],e['GITHUB_RUN_ID'],cfg['reviewed']])))).decode()
    scope(r);since=now()
    ans,unused=call(r,'POST',BASE+'/commits/'+cfg['anchor']+'/comments',{'body':stamp},201)
    def comment(o,id_):
        ck(pos(id_) and o.get('id')==id_ and o.get('commit_id')==cfg['anchor'] and o.get('body')==stamp and o.get('path') is None and
           o.get('user',{}).get('id')==cfg['bot_id'] and o['user'].get('type')=='Bot' and o.get('created_at')==o.get('updated_at'))
        dt=datetime.fromisoformat(o['created_at'].replace('Z','+00:00'));ck(dt.utcoffset()==timezone.utc.utcoffset(dt) and since-10<=dt.timestamp()<=now()+10)
    cid=ans.get('id');comment(ans,cid);comment(get(r,BASE+'/comments/'+str(cid)),cid)
    arr,links=call(r,'GET',LAST);ck(len(arr)==1 and not links);comment(arr[0],cid)
    anchors();ref(n1,cfg['target']);ref(n2,cfg['target'])
    scope(r)
    return cid # no public logging of private proof/ID
PRIOR_MAIN='d746555a7bf3b1e228092ff0cfc8ef4c1dd63437' # PUBLIC source run data, not private references
PRIOR_RUN=50980760436
PRIOR_START='2026-12-22T05:25:11Z'; PRIOR_END='2026-12-22T05:25:25Z'
FRESH_UNTIL=int(datetime(2026,12,22,7,0,tzinfo=timezone.utc).timestamp())
def derive_fixture(r,e,now=time.time):
    # Resolve exact existing synthetic receipt by original public workflow + same installed App.
    # No mutable current market/trading data, extra secret, App-key handling or extra write.
    ck(e.get('GITHUB_ACTOR_ID')=='286479969')
    ck(e.get('REVIEWED_HEAD')==e.get('GITHUB_SHA') and oid(e.get('GITHUB_SHA')))
    ck(e.get('GITHUB_REPOSITORY_ID')=='1503999681' and e.get('GITHUB_RUN_ATTEMPT')=='1' and
       e.get('GITHUB_REF_PROTECTED')=='true' and e.get('GITHUB_WORKFLOW_REF')==WF and now()<FRESH_UNTIL)
    slug=e.get('APP_SLUG','');ck(re.fullmatch('[a-zA-Z0-9][A-Za-z0-9-]{0,49}',slug))
    def get(path):
        code,body,link=r('GET',path,None);ck(code==200 and not link);return body
    meta=get(BASE);ck(meta.get('id')==SID and meta.get('private') is True and meta.get('visibility')=='private' and
        meta.get('full_name')==NAME and meta.get('default_branch')=='main')
    inst=get(LIST);ck(inst.get('total_count')==1 and len(inst.get('repositories',[]))==1 and inst['repositories'][0].get('id')==SID)
    def branch(n):
        o=get(BASE+'/git/ref/heads/'+n);ck(o.get('ref')=='refs/heads/'+n and o.get('object',{}).get('type')=='commit' and oid(o['object'].get('sha')))
        return o['object']['sha']
    anchor=branch('main');target=branch('permissions-canary-v1');ck(anchor!=target)
    path='checks/app-contents-v1/run-'+str(PRIOR_RUN)+'.json'
    changed=get(BASE+'/commits/'+target);p=changed.get('parents',[]);fs=changed.get('files',[])
    ck(changed.get('sha')==target and len(p)==1 and p[0].get('sha')==anchor and len(fs)==1 and
       fs[0].get('filename')==path and fs[0].get('status')=='added')
    author=changed.get('author') or {};ck(author.get('type')=='Bot' and author.get('login')==slug+'[bot]' and pos(author.get('id')))
    c=changed.get('commit') or {}
    ck(c.get('message')=='Synthetic private App write proof [skip ci]' and (c.get('verification') or {}).get('verified') is True
       and c['verification'].get('reason')=='valid')
    for k in ('author','committer'):
        dd=(c.get(k) or {}).get('date');ck(type(dd) is str and PRIOR_START<=dd<=PRIOR_END)
    history=get(BASE+'/commits?sha=permissions-canary-v1&path='+path+'&per_page=2')
    ck(type(history) is list and len(history)==1 and history[0].get('sha')==target)
    obj=get(BASE+'/contents/'+path+'?ref='+target);ck(obj.get('path')==path and obj.get('type')=='file' and obj.get('encoding')=='base64' and type(obj.get('size')) is int and 0<obj['size']<1024)
    raw=base64.b64decode(''.join(obj['content'].split()),validate=True)
    ck(len(raw)==obj['size'] and obj.get('sha')==hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\x00'+raw,usedforsecurity=False).hexdigest())
    v=json.loads(raw,object_pairs_hook=unique);nonce=v.get('nonce')
    ck(type(nonce) is str and re.fullmatch('[0-9a-f]{32}',nonce) and nonce!='0'*32 and
       raw==enc(dict(version='ALFA_MANUAL_APP_CONTENTS_PROOF_V1',synthetic=True,contains_market_or_trade_data=False,
           head=PRIOR_MAIN,run_id=PRIOR_RUN,attempt=1,nonce=nonce)))
    return dict(reviewed=e['GITHUB_SHA'],target=target,anchor=anchor,expires=FRESH_UNTIL,
                bot_id=author['id'],synthetic_events_approved=True,epoch=nonce)
def main():
    try:
        wtoken=os.environ.pop('PRIVATE_REF_TOKEN');rtoken=os.environ.pop('PRIVATE_WITNESS_TOKEN');ck(wtoken!=rtoken)
        started=time.monotonic()
        left=lambda:90-(time.monotonic()-started)
        reader=api(rtoken,'comment',left)
        cfg=derive_fixture(reader,os.environ)
        run(api(wtoken,'ref',left),reader,os.environ,cfg)
    except Exception:
        print('PRIVATE_REF_FIXTURE_HOLD',file=sys.stderr);return 2
    print('PRIVATE_REF_FIXTURE_VERIFIED');return 0
if __name__=='__main__':sys.exit(main())
