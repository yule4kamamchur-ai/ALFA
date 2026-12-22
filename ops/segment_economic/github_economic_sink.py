"""Fixed private GitHub projection for ordinary economic Shadow receipts. No arbitrary ref/file/URL.
Only established GitHub REST reads, fresh disposable per-cycle reservations, opaque private PRE
and exactly one atomic expectedHeadOid commit allowed. No delete/update-ref/retry/market action.
"""
import base64,hashlib,json,os,re,time
from urllib.request import Request,build_opener,HTTPRedirectHandler
import economic_source as e,economic_archive as a
from ops.segment_checkpoint import first_writer as f
import private_fence as pf
import github_witness_tail as wt
BASE=f.BASE
NEW=f.NEW
Q='mutation EconomicCycle($input:CreateCommitOnBranchInput!){createCommitOnBranch(input:$input){clientMutationId commit{oid} ref{name prefix target{oid} repository{databaseId nameWithOwner isPrivate}}}}'
PATH_RE=r'decision-observation/v1/economic/(?:checkpoint\.json\.gz|control\.json|batches/[0-9]{9}/(?:manifest-[a-f0-9]{64}\.json\.gz|records/[0-9]{9}-[a-f0-9]{64}\.json\.gz))'
def guard(pred,code):e.ok(bool(pred),code)
def wire(method,path,token,body=None,deadline=None):
    guard(isinstance(token,str) and 12<=len(token)<=4096 and time.monotonic()<deadline and type(path) is str and path.startswith('/') and not path.startswith('//') and not any(x in path for x in (':','\\','..','%','#')),'HOLD_CREDENTIAL_OR_TIME')
    hdr={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','Content-Type':'application/json','User-Agent':'ALFA-private-economic-observer','X-GitHub-Api-Version':'2022-11-28'}
    obj=None if body is None else e.encoded(body);guard(obj is None or len(obj)<=19_000_000,'HOLD_FRAME_CAP')
    req=Request('https://api.github.com'+path,method=method,data=obj,headers=hdr)
    with build_opener(f.NoRedirect()).open(req,timeout=min(7,max(.1,deadline-time.monotonic()))) as r:
        b=r.read(12_500_001);guard(len(b)<=12_500_000 and time.monotonic()<deadline,'HOLD_BODY_CAP')
        return r.status,json.loads(b),r.headers.get('Link','')
class Private:
    def __init__(self,cfg,genesis,ref_token,witness_token,installation_id,*,clock=time.monotonic,wire_fn=wire,mode='readonly',ttl=65):
        guard(mode in ('readonly','economic') and installation_id==cfg['installation_id'] and e.oid(genesis,40) and
             ref_token and witness_token and (mode=='readonly' or ref_token!=witness_token) and 0<ttl<=70,'HOLD_HOST_SCOPE')
        self.s=f.scope_from(cfg);self.cfg=cfg;self.genesis=genesis;self.deadline=clock()+ttl;self.clock=clock;self.wire=wire_fn
        self.r=witness_token;self.w=ref_token;self.mode=mode;self.fresh=None;self.used=set();self.memo={};self.checkpoints={};self.payloads={};self.mutations=0
    def allowed_get(self,path):
        if path in (BASE,'/installation/repositories?per_page=100'):return True
        if not path.startswith(BASE+'/'):return False
        tail=path[len(BASE):]
        return bool(re.fullmatch(r'/git/(?:commits|blobs|trees)/[a-f0-9]{40}',tail) or
           re.fullmatch(r'/commits/[a-f0-9]{40}\?per_page=20&page=1',tail) or
           re.fullmatch(r'/git/matching-refs/(?:heads/(?:main|target10-abc-v1|decision-observation-v1)|tags/alfa-fence-[a-f0-9]{64})',tail) or
           re.fullmatch(r'/comments(?:\?per_page=1&page=[1-9][0-9]{0,6}|/[1-9][0-9]{0,17})',tail))
    def get(self,path,token=None):
        guard(self.allowed_get(path),'HOLD_PRIVATE_READ_SCOPE')
        status,obj,link=self.wire('GET',path,token or self.r,deadline=self.deadline);guard(status==200,'HOLD_PRIVATE_GET')
        return obj,link
    def post(self,label,url,body,token,want):
        guard(self.mode=='economic' and self.fresh is not None and label not in self.used and len(self.used)<4,'HOLD_DUPLICATE_ATTEMPT')
        st=self.fresh;tags=st.tags(self.s);mark=st.marker(self.s)
        if label in ('tag-0','tag-1'):
            guard(url==BASE+'/git/refs' and want==201 and token==self.w and body=={'ref':tags[int(label[-1])],'sha':st.prev},'HOLD_REF_MUTATION_SCOPE')
        elif label=='witness':
            guard(url==BASE+'/commits/'+self.s.anchor+'/comments' and want==201 and token==self.r and body=={'body':f.encode(dict(v=mark[0],ordinal=mark[1],seal=mark[2])).decode()},'HOLD_COMMENT_MUTATION_SCOPE')
        elif label=='commit':
            guard(url=='/graphql' and want==200 and token==self.w and self.used=={'tag-0','tag-1','witness'} and
                  type(body) is dict and body.get('query')==Q and e.h(body)==getattr(self,'approved_body',None),'HOLD_GRAPHQL_MUTATION_SCOPE')
        else:raise e.Hold('HOLD_PRIVATE_MUTATION_ROUTE')
        self.used.add(label) # even an unknown ACK is consumed
        status,obj,link=self.wire('POST',url,token,body,self.deadline);guard(status==want and not link,'HOLD_MUTATION_AMBIGUOUS')
        return obj
    def initialize(self):
        for tok in ((self.r,self.w) if self.mode=='economic' else (self.r,)):
            repo,_=self.get(BASE,tok);scope,_=self.get('/installation/repositories?per_page=100',tok)
            guard(repo['id']==f.OLD_REPO and repo['full_name']==f.FULL and repo['private'] is True and repo['archived'] is False and repo['visibility']=='private'
                  and scope['total_count']==1 and len(scope['repositories'])==1 and scope['repositories'][0]['id']==f.OLD_REPO and
                  scope['repositories'][0]['full_name']==f.FULL and scope['repositories'][0]['private'] is True,'HOLD_PRIVATE_INSTALLATION')
        guard(self.target(f.PILOT)==self.cfg['pilot_commit'] and self.target('refs/heads/main')==self.cfg['anchor_commit'],'HOLD_LEGACY_DRIFT')
        self.initial=self.restore_seed();return self
    def scope(self):
        return pf.ScopeRead(True,self.s.repository_id,self.s.installation_id,self.s.actor_id,self.s.anchor)
    def target(self,name):
        guard(name in (NEW,f.PILOT,'refs/heads/main') or re.fullmatch(r'refs/tags/alfa-fence-[a-f0-9]{64}',name),'HOLD_REF_SCOPE')
        data,link=self.get(BASE+'/git/matching-refs/'+name.removeprefix('refs/'));guard(type(data) is list and len(data)<=1 and not link,'HOLD_AMBIGUOUS_REF')
        if not data:return None
        d=data[0];guard(d['ref']==name and d['object']['type']=='commit' and e.oid(d['object']['sha'],40),'HOLD_BROKEN_REF');return d['object']['sha']
    def obj(self,kind,oid):
        guard(kind in ('commits','blobs','trees') and e.oid(oid,40),'HOLD_BAD_GIT_ID')
        k=(kind,oid)
        if k in self.memo:return self.memo[k]
        d,link=self.get(BASE+'/git/'+kind+'/'+oid);guard(d.get('sha')==oid and not link,'HOLD_GIT_BINDING')
        if kind=='blobs':
            guard(d['encoding']=='base64' and type(d['size']) is int and 0<d['size']<=8_100_000,'HOLD_BLOB_SIZE')
            d0=base64.b64decode(''.join(d['content'].splitlines()),validate=True);guard(len(d0)==d['size'] and a.git_blob(d0)==oid,'HOLD_GIT_BLOB');d=d0
        elif kind=='trees':guard(d['truncated'] is False and type(d['tree']) is list,'HOLD_INCOMPLETE_TREE')
        self.memo[k]=d;return d
    def leaf(self,head,path,*,allow_absent=False):
        guard(path in ('target10/checkpoint.json','decision-observation/v1/baseline.json','decision-observation/v1/new-segment-genesis.json','decision-observation/v1/first-control.json')
              or re.fullmatch(r'decision-observation/v1/records/[a-f0-9]{64}\.json',path) or re.fullmatch(PATH_RE,path),'HOLD_FILE_SCOPE')
        return self._read_checked_leaf(head,path,allow_absent)
    def _read_checked_leaf(self,head,path,allow_absent):
        tree=self.obj('commits',head)['tree']['sha'];parts=path.split('/')
        for i,k in enumerate(parts):
            a0=[r for r in self.obj('trees',tree)['tree'] if r.get('path')==k]
            if not a0 and allow_absent:return None,None
            guard(len(a0)==1 and a0[0].get('type')==('blob' if i==len(parts)-1 else 'tree') and
                  a0[0].get('mode')==('100644' if i==len(parts)-1 else '040000') and e.oid(a0[0].get('sha'),40),'HOLD_PRIVATE_PATH')
            tree=a0[0]['sha']
        return tree,self.obj('blobs',tree)
    def commit_info(self,oid):
        c=self.obj('commits',oid);meta,links=self.get(BASE+'/commits/'+oid+'?per_page=20&page=1')
        guard(meta['sha']==oid and meta.get('author',{}).get('id')==self.s.actor_id and meta['author']['type']=='Bot' and
              len(c['parents'])==1 and e.oid(c['parents'][0]['sha'],40) and not links and type(meta.get('files')) is list
              and 0<len(meta['files'])<=7,'HOLD_COMMIT_PROVENANCE')
        return c['parents'][0]['sha'],meta['files']
    def restore_seed(self):
        cfg=self.cfg;head=self.genesis;p,changed=self.commit_info(head);guard(p==cfg['pilot_commit'],'HOLD_GENESIS_PARENT')
        paths={c['filename'] for c in changed};guard(len(paths)==4 and all(c['status']=='added' for c in changed),'HOLD_GENESIS_DIFF')
        prefix='decision-observation/v1/';rec=[k for k in paths if re.fullmatch(prefix+r'records/[a-f0-9]{64}\.json',k)]
        guard(len(rec)==1 and paths=={rec[0],prefix+'baseline.json',prefix+'new-segment-genesis.json',prefix+'first-control.json'},'HOLD_GENESIS_PATHS')
        files={k:self.leaf(head,k)[1] for k in sorted(paths)}
        catalog=json.loads(files[prefix+'baseline.json']);gen=json.loads(files[prefix+'new-segment-genesis.json']);obs=json.loads(files[rec[0]])
        ctrl=json.loads(files[prefix+'first-control.json']);step=pf.Step(**ctrl['record']);step.validate(self.s)
        state={k:b for k,b in files.items() if k!=prefix+'first-control.json'}
        dg=f.sha(f.encode([[k,f.sha(v)] for k,v in sorted(state.items())]));sid=e.h(['ALFA-SHADOW-SEGMENT',self.s.fields()])
        guard(ctrl['v']=='ALFA_SEGMENT_FIRST_FENCE_V1' and ctrl['receipt_scope']=='SOURCE_ONLY' and step.n==1 and step.prev==p and
             step.old_data_digest==self.s.baseline_data_digest and step.new_data_digest==dg and step.prev_seal==self.s.baseline_seal and
             ctrl['seal']==step.seal(self.s) and tuple(ctrl['tag_reservation'])==step.tags(self.s) and all(self.target(k)==p for k in step.tags(self.s)) and
             self.leaf(head,'target10/checkpoint.json')[0]==cfg['pilot_blob'] and
             catalog['private_archive']['envelope_sha256']==cfg['pilot_envelope_sha256'] and catalog['private_archive']['commit']==p and
             all(catalog['books_at_cutoff'][k]['book_bytes_sha256']==cfg['book_sha256'][k] for k in 'ABC') and
             catalog['gap']['status']=='UNKNOWN_NOT_BACKFILLED' and obs['catalog_sha256']==f.sha(files[prefix+'baseline.json']) and
             obs['kind']=='PUBLIC_SOURCE_RECEIPT_ONLY' and obs['net_pnl'] is None and obs['candidates'] is None and
             obs['record_id']==e.h([1503999681,e.SOURCE,obs['source_commit'],obs['ordinary_run'],obs['public_state_blob']]) and
             obs['source_commit']==cfg['source_commit'] and obs['ordinary_run']==cfg['source_run_id'] and
             gen['legacy_archive_digest']==self.s.baseline_data_digest,'HOLD_UNVERIFIED_FIRST_SEED')
        prior=e.seed(sid,gen,obs['source_commit'],obs['asof_ts'])
        out=(pf.Checkpoint(head,p,dg,step),{'prior':prior,'private_journal':a.zeros(),'d_checkpoint':None})
        self.checkpoints[head]=out[0];self.payloads[head]=out[1];self.seed_material=(gen,obs,catalog)
        return out
    def immutable(self,oid):
        if oid in self.checkpoints:return self.checkpoints[oid]
        p,diff=self.commit_info(oid);rows={v['filename']:v for v in diff};guard(len(rows)==len(diff) and
             a.CTRL in rows and a.STATE in rows and len(rows) in (3,4) and
             all(re.fullmatch(PATH_RE,k) and v['status'] in ('added','modified') and (k in (a.CTRL,a.STATE) or v['status']=='added') for k,v in rows.items()),'HOLD_PRIVATE_DIFF')
        ctrl=json.loads(self.leaf(oid,a.CTRL)[1]);step=pf.Step(**ctrl['step']);step.validate(self.s)
        leafs=ctrl['files'];guard(set(ctrl)=={'v','step','seal','files','segment'} and ctrl['v']=='ALFA_SEGMENT_ECONOMIC_FENCE_V1' and
              step.n>=2 and step.prev==p and ctrl['seal']==step.seal(self.s) and ctrl['segment']==self.initial[1]['prior']['segment'] and
              type(leafs) is dict and set(leafs)==set(rows)-{a.CTRL} and step.new_data_digest==e.h(leafs),'HOLD_PRIVATE_CONTROL')
        for k,d in leafs.items():
            bo,b=self.leaf(oid,k);guard(bo==rows[k]['sha'] and d==[bo,e.digest(b)],'HOLD_PRIVATE_BODY_READBACK')
        ct=a.restore(self.leaf(oid,a.STATE)[1],leafs[a.STATE][1]);pr=ct['prior'];guard(pr['ordinal']+1==step.n and pr['source']==step.source_commit and pr['source_identity']==step.source_cycle and
              pr['last_observation_digest']==step.statement_digest and pr['segment']==ctrl['segment'],'HOLD_PRIVATE_CURSOR')
        recpaths=[k for k in leafs if '/records/' in k];guard(len(recpaths)==1,'HOLD_PRIVATE_RECEIPT_COUNT')
        rr=a.unzip(self.leaf(oid,recpaths[0])[1],a.MAX_RECEIPT)
        guard(rr['ordinal']==pr['ordinal'] and rr['segment']==pr['segment'] and rr['source']['commit']==pr['source'] and rr['source']['run']==pr['run'] and
              rr['stage_sha256']==pr['last_observation_digest'] and e.digest(e.encoded(rr['ordinary_native_stage']))==rr['stage_sha256'] and
              a.cpath(pr['ordinal'],ct['private_journal']['last_record_sha256'])==recpaths[0],'HOLD_PRIVATE_RECEIPT')
        cp=pf.Checkpoint(oid,p,step.new_data_digest,step);self.checkpoints[oid]=cp;self.payloads[oid]=ct;return cp
    def tip(self):
        oid=self.target(NEW);guard(e.oid(oid,40),'HOLD_SEGMENT_NOT_CREATED');return self.immutable(oid)
    def tail(self):
        b=wt.Baseline(self.cfg['baseline_comment_id'],self.cfg['baseline_comment_body_sha256'])
        def rd(p):
            obj,ln=self.get(p);return 200,obj,ln
        return wt.tail_reader(self.s,b,rd)
    def co(self,obj,body):
        guard(obj['commit_id']==self.s.anchor and obj['user']['id']==self.s.actor_id and obj['user']['type']=='Bot' and
             obj.get('path') is None and obj['created_at']==obj['updated_at'] and obj['body']==f.encode(body).decode() and e.exact_pos(obj['id']),'HOLD_WITNESS_ID')
        return pf.Witness(obj['id'],self.s.actor_id,self.s.anchor,(body['v'],body['ordinal'],body['seal']),True)
    def witness_id(self,mid):
        obj,_=self.get(BASE+'/comments/'+str(mid));return self.co(obj,{'v':'ALFA_PR13_PRE_V1','ordinal':self.fresh.n,'seal':self.fresh.seal(self.s)})
    def create(self,name,parent):
        vv=self.fresh;keys=vv.tags(self.s);guard(name in keys and parent==vv.prev,'HOLD_REF_MUTATION_SCOPE')
        out=self.post('tag-'+str(keys.index(name)),BASE+'/git/refs',{'ref':name,'sha':parent},self.w,201)
        guard(out['ref']==name and out['object']['type']=='commit' and out['object']['sha']==parent,'HOLD_REF_RESULT');return 201,(name,parent)
    def create_witness(self,marker):
        guard(marker==self.fresh.marker(self.s),'HOLD_COMMENT_MUTATION_SCOPE')
        body=dict(v=marker[0],ordinal=marker[1],seal=marker[2]);url=BASE+'/commits/'+self.s.anchor+'/comments'
        out=self.post('witness',url,{'body':f.encode(body).decode()},self.r,201);return 201,self.co(out,body)
    def send(self,expected,step,files):
        guard(step is self.fresh and expected==step.prev and a.CTRL in files and a.STATE in files and len(files) in (3,4) and
              all(re.fullmatch(PATH_RE,k) for k in files) and sum(map(len,files.values()))<=13_000_000,'HOLD_ECONOMIC_MUTATION_SCOPE')
        return self._send_approved(expected,step,files)
    def _send_approved(self,expected,step,files):
        data={'branch':{'repositoryNameWithOwner':f.FULL,'branchName':f.REF},'expectedHeadOid':expected,
              'message':{'headline':'Private isolated Shadow economic cycle'},'clientMutationId':step.seal(self.s),
              'fileChanges':{'additions':[{'path':k,'contents':base64.b64encode(b).decode()} for k,b in sorted(files.items())]}}
        body={'query':Q,'variables':{'input':data}};self.approved_body=e.h(body)
        out=self.post('commit','/graphql',body,self.w,200)
        guard('errors' not in out,'HOLD_PRIVATE_GRAPHQL');x=out['data']['createCommitOnBranch'];ref=x['ref'];oid=x['commit']['oid']
        guard(ref['repository']['databaseId']==f.OLD_REPO and ref['repository']['nameWithOwner']==f.FULL and ref['repository']['isPrivate'] is True and
             ref['prefix']+ref['name']==NEW and ref['target']['oid']==oid and e.oid(oid,40) and x['clientMutationId']==step.seal(self.s),'HOLD_GRAPHQL_READBACK')
        return oid
    def deliver(self,cp,changes,full,frame):
        guard(self.fresh is None and cp.record and full['ordinal']==cp.record.n and full['segment']==self.initial[1]['prior']['segment'],'HOLD_WRONG_NEXT')
        leafs={k:[a.git_blob(v),e.digest(v)] for k,v in changes.items()};dg=e.h(leafs)
        st=pf.Step(cp.record.n+1,cp.head,cp.record.seal(self.s),full['source_identity'],full['source'],e.digest(frame.sealed_bytes),cp.data_digest,dg)
        st.validate(self.s)
        for path in changes:
            if path!=a.STATE:guard(self.leaf(cp.head,path,allow_absent=True)==(None,None),'HOLD_EXISTING_IMMUTABLE_PATH')
        if cp.record.n==1:guard(all(self.leaf(cp.head,path,allow_absent=True)==(None,None) for path in (a.CTRL,a.STATE)),'HOLD_EXISTING_ECONOMIC_HEAD')
        if full['ordinal']%a.BATCH==0:
            ct=a.restore(changes[a.STATE],e.digest(changes[a.STATE]));desc=ct['private_journal']['archives'][-1]
            def verified(path,oid):
                if path in changes:
                    b=changes[path];guard(a.git_blob(b)==oid,'HOLD_STAGED_ARCHIVE_BLOB');return b
                old_id,b=self.leaf(cp.head,path);guard(old_id==oid,'HOLD_ARCHIVAL_PARENT_REF');return b
            a.reconstruct_archive(desc,full['segment'],verified)
        self.fresh=st
        files=dict(changes);files[a.CTRL]=f.encode({'v':'ALFA_SEGMENT_ECONOMIC_FENCE_V1','step':st.__dict__,'seal':st.seal(self.s),'files':leafs,'segment':full['segment']})
        guard(len(files) in (3,4) and sum(map(len,files.values()))<=13_000_000,'HOLD_PRE_RESERVATION_BUDGET')
        return pf.dispatch(self,self.s,st,lambda expected,s:self.send(expected,s,files))

