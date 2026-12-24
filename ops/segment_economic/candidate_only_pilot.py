"""OFF-only candidate receipt planner, no provider calls and no economic advance.
Trusted caller verifies protected authorization, immutable old witness/archives,
native signed stage, public Git ancestry, and all private Git readbacks. This
module neither supplies those authorities nor authorizes an unattended retry.
"""
from dataclasses import dataclass,field
from types import MappingProxyType
import hashlib
import economic_source as e
import economic_archive as a
from native_observer import validate_stage_v2

BASELINE='fa9a9df98a8b6b3a64f424c8581529c1d92ba6a9'
OLD_SOURCE='52414d3bc4078d23f4a5a5e2cba3fc7c82fe4715'
VERSION='ALFA_CANDIDATE_ONLY_PILOT_V1'
PRIVATE_REPO_ID=1505167913
PREFIX='decision-observation/v2/candidate-only/'
PUBLIC_REPO_ID=1503999681
PUBLIC_WORKFLOW_ID=461041859
PUBLIC_WORKFLOW_PATH='.github/workflows/alfa-paper.yml'
def require(x):e.ok(x,'HOLD_CANDIDATE_ONLY_PILOT')
@dataclass(frozen=True,repr=False)
class Pin:
    # Supplied only from protected independent authorization, not stage/input.
    old_head:str;old_control:str;old_source:str;old_clock:int;old_lifetime:tuple
    old_seal:str;build:str;run:int;nonce:str;expires_unix:int;repository_id:int;installation_id:int;actor_id:int
    # Zero is the existing tag mode; positive selects an explicitly distinct permit.
    permit_run_number:int=0
    def validate(self):
        require(self.old_head==BASELINE and self.old_source==OLD_SOURCE and
                e.oid(self.old_control,40) and e.exact_pos(self.old_clock) and
                type(self.old_lifetime) is tuple and len(self.old_lifetime)==2 and all(e.exact_pos(v) for v in self.old_lifetime) and
                e.oid(self.old_seal,64) and e.oid(self.build,40) and e.exact_pos(self.run) and e.oid(self.nonce,64) and e.exact_pos(self.expires_unix) and type(self.repository_id) is int and self.repository_id==PRIVATE_REPO_ID and e.exact_pos(self.installation_id) and e.exact_pos(self.actor_id) and
                type(self.permit_run_number) is int and 0<=self.permit_run_number<2**53)
    def commitment(self):
        self.validate()
        # The protected approval identity is independent of any run ID, which
        # does not exist until dispatch. Same nonce cannot mint a second lane.
        base=[VERSION,'OWNER_AUTH',286479969,PUBLIC_REPO_ID,self.repository_id,self.installation_id,self.actor_id,self.old_head,self.old_control,self.old_source,self.old_clock,list(self.old_lifetime),self.old_seal,self.build,self.nonce,self.expires_unix]
        if self.permit_run_number:base+=['RUN_NUMBER_ONCE_V1',PUBLIC_WORKFLOW_ID,PUBLIC_WORKFLOW_PATH,self.permit_run_number]
        return e.h(base)
    def run_commitment(self,source_commit):
        require(e.oid(source_commit,40))
        return e.h([VERSION,'RUN_SOURCE',self.commitment(),self.run,source_commit])
    def ref(self):return 'refs/heads/candidate-v2-'+self.commitment()[:32]
    def tags(self,source_commit):
        require(e.oid(source_commit,40))
        sid=self.commitment()
        return tuple('refs/tags/alfa-candidate-v2-'+e.h([VERSION,sid,k,val]) for k,val in (('once',1),('source',self.run_commitment(source_commit))))
@dataclass(frozen=True,repr=False)
class Proposal:
    pin_commitment:str;ref:str;expected_head:str;tags:tuple;source_commit:str;files:object=field(repr=False)
    manifest_sha256:str
def plan(pin,frame,source,ancestry,*,approved_commitment,verified_owner_id):
    """Signature/source_record already verified; ancestry from exact independent
    merge-base Git compare, not a string/dict supplied by dispatch input."""
    require(type(verified_owner_id) is int and verified_owner_id==286479969 and type(pin) is Pin and pin.commitment()==approved_commitment and type(frame) is e.VerifiedFrame and frame.source_sha256==e.digest(e.encoded(source)))
    d=e.only_safely(frame.sealed_bytes);ident=d['ident'];dec=d['decisions']
    validate_stage_v2(dec)
    require(e.legal_identity(ident) and ident['build']==pin.build and ident['run']==pin.run and
            source['run']==pin.run and source['build']==pin.build and source['repo_id']==1503999681)
    ts=d['ts'];head=source['commit'];parent=source['parent'];old=pin.old_source
    require(e.exact_pos(ts) and pin.old_clock<ts<=pin.expires_unix*1000 and e.oid(head,40) and e.oid(parent,40) and head!=parent and head!=old and
            type(ancestry) is dict and set(ancestry)=={'direct_compare_verified','base','head','merge_base','ahead','behind','receipt_sha256'} and
            ancestry['direct_compare_verified'] is True and ancestry['base']==ancestry['merge_base']==old and ancestry['head']==parent and
            type(ancestry['behind']) is int and ancestry['behind']==0 and e.exact_pos(ancestry['ahead']) and ancestry['receipt_sha256']==e.h([old,parent,old,ancestry['ahead'],ancestry['behind']]) and
            source['lifetime']==[pin.old_lifetime[0],pin.old_lifetime[1]+ancestry['ahead']+1])
    proof=pin.commitment();prefix=PREFIX+proof+'/'
    rec={'version':VERSION,'ordinal':1,'scope_commitment':proof,'kind':'SOURCE_ONLY_CANDIDATE_OBSERVATION',
         'old_head':pin.old_head,'old_control':pin.old_control,'old_seal':pin.old_seal,'run_binding_sha256':pin.run_commitment(head),
         'gap':{'status':'UNKNOWN_NOT_BACKFILLED','old_source':old,'first_observed_source':head,'parent':parent,
                'old_clock':pin.old_clock,'first_observed_clock':ts,'sources_between':ancestry['ahead'],
                'ancestry_receipt_sha256':ancestry['receipt_sha256'],'intervening_trade_results':None,'intervening_pnl':None},
         'source':source,'stage_sha256':e.digest(frame.sealed_bytes),'ordinary_native_stage':d,
         'model_executions':None,'financial_results':None}
    record=a.z(rec,a.MAX_RECEIPT);rh=e.digest(record)
    path=prefix+'receipt-'+rh+'.json.gz'
    body={'version':VERSION,'scope_commitment':proof,'ordinal':1,'expected_parent':pin.old_head,
          'record':path,'record_sha256':rh,'record_git_blob':a.git_blob(record),'source_commit':head,
          'stage_sha256':rec['stage_sha256'],'run_binding_sha256':pin.run_commitment(head),'reservation_tags':list(pin.tags(head))}
    raw=e.encoded(body)
    files=MappingProxyType({path:record,prefix+'control.json':raw})
    return Proposal(proof,pin.ref(),pin.old_head,pin.tags(head),head,files,e.digest(raw))
def exact_proposal(pin,proposal,frame,source,ancestry,protected_commitment,verified_owner_id):
    # Re-derive from independently authenticated inputs, not from the proposal's
    # own receipt. Manually constructing the dataclass is not a capability.
    require(type(proposal) is Proposal and type(proposal.files) is MappingProxyType)
    expected=plan(pin,frame,source,ancestry,approved_commitment=protected_commitment,verified_owner_id=verified_owner_id)
    require((proposal.pin_commitment,proposal.ref,proposal.expected_head,proposal.tags,proposal.source_commit,proposal.manifest_sha256)==
            (expected.pin_commitment,expected.ref,expected.expected_head,expected.tags,expected.source_commit,expected.manifest_sha256)
            and dict(proposal.files)==dict(expected.files)
            and all(type(k) is str and type(v) is bytes for k,v in proposal.files.items()))
    return expected

def before(pin,proposal,*,frame,source,ancestry,protected_commitment,verified_owner_id,now_unix,reservation_attempted,old_ref,branch_head,tags,namespace_absent):
    """Necessary preconditions for the single write; caller independently checks
    exact provider scope and one-shot permit consumed. Never creates a branch."""
    require(type(pin) is Pin and type(now_unix) is int and 0<pin.expires_unix-now_unix<=7200 and reservation_attempted is False)
    exact_proposal(pin,proposal,frame,source,ancestry,protected_commitment,verified_owner_id)
    require(type(pin) is Pin and type(proposal) is Proposal and protected_commitment==pin.commitment()==proposal.pin_commitment and
            proposal.ref==pin.ref() and proposal.tags==pin.tags(proposal.source_commit) and
            proposal.expected_head==old_ref==branch_head==pin.old_head and namespace_absent is True and
            type(tags) is dict and set(tags)==set(proposal.tags) and all(v is None for v in tags.values()))
    return True
def classify_readback(pin,proposal,*,frame,source,ancestry,protected_commitment,verified_owner_id,reservation_attempted,old_ref,branch_head,tags,commit_parent,actual_files,old_tree_unchanged):
    """Read-only reconciliation. Never authorizes re-append, even when all
    objects absent; before-ACK joint rollback is not distinguishable."""
    require(reservation_attempted is True)
    exact_proposal(pin,proposal,frame,source,ancestry,protected_commitment,verified_owner_id)
    require(type(pin) is Pin and type(proposal) is Proposal and protected_commitment==pin.commitment()==proposal.pin_commitment and
            proposal.ref==pin.ref() and proposal.tags==pin.tags(proposal.source_commit) and old_ref==pin.old_head and
            e.oid(branch_head,40) and branch_head!=pin.old_head and commit_parent==pin.old_head and
            type(tags) is dict and tags==dict.fromkeys(proposal.tags,pin.old_head) and
            old_tree_unchanged is True and type(actual_files) is dict and actual_files==dict(proposal.files))
    return 'SOURCE_ONLY_PRIVATE_READBACK_PASS',e.h([VERSION,proposal.pin_commitment,branch_head,proposal.manifest_sha256])
