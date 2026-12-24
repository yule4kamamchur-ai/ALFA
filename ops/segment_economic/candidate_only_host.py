"""OFF-only candidate source receipt host. No CLI or workflow activation.

Existing trusted in-process ordinary_source.read_verified_current must validate
the OIDC signed stage and native public commit; existing private read-only
verifier supplies the pinned old checkpoint. The caller must additionally
authenticate the protected owner/build/attempt lane and independent permit.
Never invoke twice after any reservation request, even on missing response.
"""
from dataclasses import dataclass
import base64,time
import economic_source as e
import candidate_only_pilot as p
import github_economic_sink as sink
from ops.segment_checkpoint import first_writer as f

PUB='/repos/yule4kamamchur-ai/ALFA'
PRIVATE=f.BASE
OWNER=286479969
OLD_REF=f.NEW
PUBLIC_TAG_DOMAIN='ALFA_CANDIDATE_ONCE_PUBLIC_V1'
Q='mutation CandidateReceipt($input:CreateCommitOnBranchInput!){createCommitOnBranch(input:$input){clientMutationId commit{oid} ref{name prefix target{oid} repository{databaseId nameWithOwner isPrivate}}}}'
def req(x):e.ok(x,'HOLD_CANDIDATE_HOST')
@dataclass(frozen=True,repr=False)
class OldReadback:
    # Constructed only by the existing independently authenticated read-only
    # current old successor verifier, never from caller-supplied dispatch input.
    head:str;control:str;source:str;clock:int;lifetime:tuple;seal:str;ordinal:int;archives:tuple
def check_old(pin,row):
    req(type(row) is OldReadback and (row.head,row.control,row.source,row.clock,row.lifetime,row.seal)==
        (pin.old_head,pin.old_control,pin.old_source,pin.old_clock,pin.old_lifetime,pin.old_seal)
        and row.ordinal==67 and row.archives==(20,40,60))
def public_tag(pin):
    return 'refs/tags/alfa-v2-once-'+e.h([PUBLIC_TAG_DOMAIN,pin.commitment()])
def ref_path(base,ref):
    # Callers pass only constants or derived refs below.
    req(type(ref) is str and ref.startswith('refs/'))
    return base+'/git/matching-refs/'+ref.removeprefix('refs/')
def verify_number_run(pin,r,*,completed=False):
    """Strict GitHub-owned identity. No private input defines the current run."""
    req(type(pin) is p.Pin and e.exact_pos(pin.permit_run_number) and type(r) is dict)
    for k,v in (('id',pin.run),('workflow_id',p.PUBLIC_WORKFLOW_ID),('run_number',pin.permit_run_number),('run_attempt',1)):
        req(type(r.get(k)) is int and r[k]==v)
    for k,v in (('repository',p.PUBLIC_REPO_ID),('head_repository',p.PUBLIC_REPO_ID),
                ('actor',OWNER),('triggering_actor',OWNER)):
        obj=r.get(k);req(type(obj) is dict and type(obj.get('id')) is int and obj['id']==v)
    req(r.get('event')=='workflow_dispatch' and r.get('head_branch')=='main'
        and r.get('path')==p.PUBLIC_WORKFLOW_PATH and r.get('head_sha')==pin.build)
    req((r.get('status')=='completed' and r.get('conclusion')=='success') if completed
        else (r.get('status')=='in_progress' and r.get('conclusion') is None))
    return True
class Host:
    def __init__(self,*,public_token,writer_token,reader_token,writer_installation_id,reader_installation_id,old_reader,verify_old,wire=sink.wire,clock=time.monotonic,wall=time.time,ttl=65):
        req(all(type(t) is str and 12<=len(t)<=4096 for t in (public_token,writer_token,reader_token)) and
            len({public_token,writer_token,reader_token})==3 and callable(verify_old) and 0<ttl<=70 and
            old_reader.s.repository_id==f.OLD_REPO and e.exact_pos(old_reader.s.actor_id) and
            e.exact_pos(writer_installation_id) and writer_installation_id==reader_installation_id==old_reader.s.installation_id)
        self.pub=public_token;self.w=writer_token;self.r=reader_token
        self.reader=old_reader;self.verify_old=verify_old;self.wire=wire;self.clock=clock;self.deadline=clock()+ttl
        self.started=False;self.wall=wall;self.expires=None;self.installation_id=writer_installation_id
    def _call(self,method,path,token,body,expected):
        req(self.clock()<self.deadline and (self.expires is None or self.wall()<self.expires))
        try:status,obj,link=self.wire(method,path,token,body,self.deadline)
        except Exception:raise e.Hold('HOLD_CANDIDATE_TRANSPORT_NO_RETRY') from None
        req(status==expected and not link);return obj
    def _get(self,path,token):return self._call('GET',path,token,None,200)
    def _ref(self,base,ref,token):
        rows=self._get(ref_path(base,ref),token)
        req(type(rows) is list and len(rows)<=1)
        if not rows:return None
        x=rows[0];req(x.get('ref')==ref and x.get('object',{}).get('type')=='commit' and e.oid(x['object'].get('sha'),40))
        return x['object']['sha']
    def _create(self,base,ref,sha,token,read_token):
        # Only called with exact prederived ref/commit, create-exclusive, never update.
        x=self._call('POST',base+'/git/refs',token,dict(ref=ref,sha=sha),201)
        req(x.get('ref')==ref and x.get('object',{}).get('type')=='commit' and x['object'].get('sha')==sha and self._ref(base,ref,read_token)==sha)
    def _scope(self,pin):
        x=self._get(PUB,self.pub)
        req(x.get('id')==1503999681 and x.get('full_name')=='yule4kamamchur-ai/ALFA' and x.get('private') is False and x.get('archived') is False)
        req(self._ref(PUB,'refs/heads/main',self.pub)==pin.build)
        for tok in (self.w,self.r):
            x=self._get(PRIVATE,tok);r=self._get('/installation/repositories?per_page=100',tok)
            req(type(x) is dict and x.get('id')==f.OLD_REPO and x.get('full_name')==f.FULL and x.get('private') is True and x.get('archived') is False and
                type(r) is dict and r.get('total_count')==1 and type(r.get('repositories')) is list and len(r['repositories'])==1 and
                r['repositories'][0].get('id')==f.OLD_REPO and r['repositories'][0].get('private') is True and r['repositories'][0].get('full_name')==f.FULL)
        req(self._ref(PRIVATE,OLD_REF,self.r)==pin.old_head)
    def _owner_run(self,pin,source):
        r=self._get(PUB+'/actions/runs/'+str(pin.run),self.pub)
        if pin.permit_run_number:verify_number_run(pin,r)
        req(r.get('id')==pin.run==source['run'] and r.get('run_attempt')==1 and r.get('event')=='workflow_dispatch'
            and r.get('head_branch')=='main' and r.get('path')=='.github/workflows/alfa-paper.yml'
            and r.get('head_sha')==pin.build==source['build'] and r.get('status')=='in_progress'
            and all(r.get(k,{}).get('id')==1503999681 for k in ('repository','head_repository'))
            and r.get('actor',{}).get('id')==OWNER and r.get('triggering_actor',{}).get('id')==OWNER
            and source.get('persisted_exact_commit') is True and source.get('run_completed_success') is False)
        return OWNER
    def execute(self,pin,frame,source,ancestry,*,approved_commitment,explicit_owner_lane=False):
        # This class is one invocation only; fresh runs also share atomic public nonce.
        req(not self.started and explicit_owner_lane is True and type(pin) is p.Pin
            and 0<pin.expires_unix-self.wall()<=7200 and
            pin.repository_id==self.reader.s.repository_id==f.OLD_REPO and
            pin.installation_id==self.installation_id==self.reader.s.installation_id and pin.actor_id==self.reader.s.actor_id)
        self.started=True;self.expires=pin.expires_unix
        self._scope(pin);owner=self._owner_run(pin,source);check_old(pin,self.verify_old())
        q=p.plan(pin,frame,source,ancestry,approved_commitment=approved_commitment,verified_owner_id=owner)
        p.exact_proposal(pin,q,frame,source,ancestry,approved_commitment,owner)
        pubtag=public_tag(pin)
        # A virgin branch only, no existing nonce/tag/scope. Never adopt half-written state.
        req(self._ref(PUB,pubtag,self.pub) is None and self._ref(PRIVATE,q.ref,self.r) is None and
            all(self._ref(PRIVATE,t,self.r) is None for t in q.tags))
        for path in q.files:req(self.reader._read_checked_leaf(pin.old_head,path,True)==(None,None))
        # Independent atomically create-only PUBLIC permit BEFORE any private write.
        # A timeout/409/422 is terminal; no private mutation can follow.
        self._create(PUB,pubtag,pin.build,self.pub,self.pub)
        # Recheck old/read-only authority and public permit before private mutations.
        self._scope(pin);check_old(pin,self.verify_old())
        if pin.permit_run_number:self._owner_run(pin,source)
        req(self._ref(PUB,pubtag,self.pub)==pin.build and self._ref(PRIVATE,q.ref,self.r) is None and
            all(self._ref(PRIVATE,t,self.r) is None for t in q.tags))
        for tag in q.tags:self._create(PRIVATE,tag,pin.old_head,self.w,self.r)
        self._create(PRIVATE,q.ref,pin.old_head,self.w,self.r)
        req(self._ref(PRIVATE,q.ref,self.r)==pin.old_head and all(self._ref(PRIVATE,t,self.r)==pin.old_head for t in q.tags)
            and self._ref(PRIVATE,OLD_REF,self.r)==pin.old_head and self._ref(PUB,pubtag,self.pub)==pin.build)
        # Exactly two already-validated files, never accept arbitrary paths.
        p.exact_proposal(pin,q,frame,source,ancestry,approved_commitment,owner)
        mid=e.h([p.VERSION,'CAS',q.pin_commitment,q.manifest_sha256,pin.run,q.source_commit])
        body={'query':Q,'variables':{'input':{'branch':{'repositoryNameWithOwner':f.FULL,'branchName':q.ref.removeprefix('refs/heads/')},
            'expectedHeadOid':pin.old_head,'message':{'headline':'Isolated private candidate source receipt'},
            'clientMutationId':mid,'fileChanges':{'additions':[{'path':k,'contents':base64.b64encode(b).decode('ascii')} for k,b in sorted(q.files.items())]}}}}
        x=self._call('POST','/graphql',self.w,body,200)
        req(not x.get('errors'));v=x['data']['createCommitOnBranch'];ref=v['ref'];head=v['commit']['oid'];repo=ref['repository']
        req(v.get('clientMutationId')==mid and e.oid(head,40) and ref['prefix']+ref['name']==q.ref and ref['target']['oid']==head and
            repo['databaseId']==f.OLD_REPO and repo['nameWithOwner']==f.FULL and repo['isPrivate'] is True)
        parent,diff=self.reader.commit_info(head)
        req(parent==pin.old_head and type(diff) is list and len(diff)==len(q.files) and
            {d['filename'] for d in diff}==set(q.files) and all(d.get('status')=='added' for d in diff))
        actual={}
        for d in diff:
            k=d['filename'];oid,raw=self.reader._read_checked_leaf(head,k,False)
            req(oid==d['sha']==sink.a.git_blob(raw));actual[k]=raw
        self._scope(pin);check_old(pin,self.verify_old())
        req(self._ref(PUB,pubtag,self.pub)==pin.build)
        return p.classify_readback(pin,q,frame=frame,source=source,ancestry=ancestry,protected_commitment=approved_commitment,
             verified_owner_id=owner,reservation_attempted=True,old_ref=self._ref(PRIVATE,OLD_REF,self.r),
             branch_head=self._ref(PRIVATE,q.ref,self.r),tags={t:self._ref(PRIVATE,t,self.r) for t in q.tags},
             commit_parent=parent,actual_files=actual,old_tree_unchanged=True)
