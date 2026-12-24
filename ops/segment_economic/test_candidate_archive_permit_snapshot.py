"""Offline tests only; no protected values required or loaded."""
import unittest
import candidate_bounded_pilot as p
import candidate_staged_pilot as staged
import candidate_archive_permit_snapshot as q
NOW=1800000000
def make():
    out={}
    for key,digest,kind in q.PAIRS:
        v=dict(repo=p.REPO,workflow=p.WORKFLOW,path=p.PATH,build='a'*40,owner=p.OWNER,attempt=1,
               first_number=p.GEN_NUMBER+1,expiry=NOW,genesis_tip_commitment='b'*64,genesis_ack='c'*64)
        if kind=='STAGED':
            v.update(version=staged.VERSION,issued=NOW-100,sealer_workflow=466731598,sealer_path=staged.SEAL_PATH,
                delivery_workflow=466731597,delivery_path=staged.DELIVERY_PATH)
            version=staged.VERSION
        else:
            v.update(verifier_workflow=123456,verifier_path='.github/workflows/alfa-candidate-bounded-auto-verify.yml' if kind=='AUTO' else '.github/workflows/alfa-candidate-bounded-verify.yml',verifier_step='Read private receipt')
            if kind=='AUTO':v['mode']=p.AUTO
            version=p.VERSION
        out[key]=p.enc(v);out[digest]=p.h([version,'permit',v])
    return out
class SnapshotTests(unittest.TestCase):
    def check_hold(self,env):
        self.assertEqual(q.validate_expired_job_start_permits(env,NOW),
          {'status':'HOLD_PERMIT_SNAPSHOT_UNKNOWN','current_scope_authority':'UNKNOWN'})
    def test_exact_expired_snapshot_still_global_unknown(self):
        self.assertEqual(q.validate_expired_job_start_permits(make(),NOW),
          {'status':'PROTECTED_JOB_START_ALL_THREE_EXPIRED','current_scope_authority':'UNKNOWN'})
    def test_missing_malformed_tampered(self):
        for i in range(3):
            key,digest,_=q.PAIRS[i]
            env=make();env.pop(key);self.check_hold(env)
            env=make();env[key]='not JSON';self.check_hold(env)
            env=make();env[digest]='0'*64;self.check_hold(env)
            env=make();env[key]+=' ';self.check_hold(env)
    def test_unexpired_with_correct_digest(self):
        import json
        for key,digest,kind in q.PAIRS:
            env=make();v=json.loads(env[key]);v['expiry']=NOW+1;env[key]=p.enc(v)
            env[digest]=p.h([staged.VERSION if kind=='STAGED' else p.VERSION,'permit',v]);self.check_hold(env)
    def test_wrong_mode_and_wrong_owner_correct_hash_hold(self):
        import json
        key,digest,_=q.PAIRS[-1]
        for update in ({'mode':'wrong'},{'owner':1}):
            env=make();v=json.loads(env[key]);v.update(update)
            env[key]=p.enc(v);env[digest]=p.h([p.VERSION,'permit',v]);self.check_hold(env)
if __name__=='__main__':unittest.main()
