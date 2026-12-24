"""OFF preparatory validator, no network, no scope mutation/admission.
Input is only protected job-start injection of existing permit/digest pairs.
Output is a bounded snapshot label, NOT independent current global OFF proof.
Never print exception data, input, hashes, expiry times, filenames or secret bytes.
"""
from __future__ import annotations
import candidate_bounded_pilot as p
import candidate_bounded_reader as b
import candidate_staged_pilot as staged

PAIRS=(
 ('ALFA_STAGED_PERMIT','ALFA_STAGED_DIGEST','STAGED'),
 ('ALFA_CANDIDATE_BOUNDED_PERMIT','ALFA_CANDIDATE_BOUNDED_DIGEST','BOUNDED'),
 ('ALFA_CANDIDATE_AUTO_PERMIT','ALFA_CANDIDATE_AUTO_DIGEST','AUTO'),
)

def _oid(value,n=64):
    value=p.oid(value,n);p.need(set(value)!={'0'});return value

def _validate(raw,digest,kind,now):
    p.need(type(raw) is str and 0<len(raw)<=8192)
    permit=b.parse_json(raw)
    p.need(type(permit) is dict and raw==p.enc(permit))
    common='repo workflow path build owner attempt first_number expiry genesis_tip_commitment genesis_ack'
    p.obj(permit,common+(
      ' version issued sealer_workflow sealer_path delivery_workflow delivery_path' if kind=='STAGED' else
      ' verifier_workflow verifier_path verifier_step'+(' mode' if kind=='AUTO' else '')))
    for key,val in dict(repo=p.REPO,workflow=p.WORKFLOW,path=p.PATH,owner=p.OWNER,attempt=1).items():
        p.exact(permit[key],val)
    p.need(p.num(permit['first_number'])>p.GEN_NUMBER)
    expiry=p.num(permit['expiry']);p.need(expiry<=now)
    for key,n in [('build',40),('genesis_tip_commitment',64),('genesis_ack',64)]:_oid(permit[key],n)
    if kind=='STAGED':
        for key,val in dict(version=staged.VERSION,sealer_path=staged.SEAL_PATH,delivery_path=staged.DELIVERY_PATH).items():
            p.exact(permit[key],val)
        issued=p.num(permit['issued']);p.need(0<expiry-issued<=7200)
        p.need(len({p.WORKFLOW,p.GEN_READER_WF,p.num(permit['sealer_workflow']),p.num(permit['delivery_workflow'])})==4)
        version=staged.VERSION
    else:
        p.need(p.num(permit['verifier_workflow'])!=p.WORKFLOW)
        p.exact(permit['verifier_path'],'.github/workflows/alfa-candidate-bounded-auto-verify.yml' if kind=='AUTO' else '.github/workflows/alfa-candidate-bounded-verify.yml')
        p.exact(permit['verifier_step'],'Read private receipt')
        if kind=='AUTO':p.exact(permit['mode'],p.AUTO)
        version=p.VERSION
    cid=p.h([version,'permit',permit]);p.exact(cid,_oid(digest));return cid

def validate_expired_job_start_permits(env,now):
    """Cannot establish secret version unchanged after job started. No callers
    may convert this status to INDEPENDENTLY_VERIFIED_NO_ACTIVE_SCOPE.
    Absent, invalid, unexpired or duplicated permit is HOLD, not OFF.
    """
    try:
        p.num(now)
        ids=[_validate(env[permit],env[digest],kind,now) for permit,digest,kind in PAIRS]
        p.need(len(set(ids))==3)
        return {'status':'PROTECTED_JOB_START_ALL_THREE_EXPIRED','current_scope_authority':'UNKNOWN'}
    except Exception:
        return {'status':'HOLD_PERMIT_SNAPSHOT_UNKNOWN','current_scope_authority':'UNKNOWN'}
