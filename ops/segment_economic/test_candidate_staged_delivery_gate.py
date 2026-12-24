"""Focused pure independent verifier and first reservation proposal fixtures."""
import unittest
from copy import deepcopy
import candidate_staged_pilot as s
import candidate_bounded_pilot as p
from test_candidate_staged_pilot import fixture,oid


def verifier_fixture(ordinal):
    f=fixture(ordinal-1)
    row=f['history'].pop()
    pending={k:v for k,v in row.items() if k not in ('verifier','verifier_log','verifier_marker_ts')}
    v=row['verifier']
    f['current_job']=dict(id=v['id'],run_id=v['run_id'],attempt=v['attempt'],build=v['build'],
                         name=v['name'],status='in_progress',conclusion=None,started=v['started'])
    return f,pending,row['verifier_log']


class Test(unittest.TestCase):
    def test_first_prepare_before_reservation_is_not_plan_authority(self):
        f=fixture();f['delivery_reservation']=None
        out=s.prepare_plan(**f);self.assertEqual(out['ordinal'],2)
        with self.assertRaises(p.Hold):s.plan(**f)
        with self.assertRaises(p.Hold):s.plan(**f,_prepare=True)
        f=fixture(1)
        with self.assertRaises(p.Hold):s.prepare_plan(**f)

    def test_all_three_independent_verifiers_including_final(self):
        for ordinal in (2,3,4):
            f,pending,expected=verifier_fixture(ordinal)
            self.assertEqual(s.verify_plan(**f,pending=pending),expected)

    def test_verifier_missing_or_masked_writer_and_wrong_receipt_rejected(self):
        for mutation in ('writer_log','writer_failure','same_job','wrong_pointer','reservation_missing','wrong_time'):
            f,pending,_=verifier_fixture(3)
            if mutation=='writer_log':pending['writer_log']='masked failure'
            elif mutation=='writer_failure':pending['writer']['conclusion']='failure'
            elif mutation=='same_job':f['current_job']['id']=pending['writer']['id']
            elif mutation=='wrong_pointer':pending['tip']['receipt']=oid(999)
            elif mutation=='reservation_missing':f['existing_append_refs'].pop()
            else:f['current_job']['started']=pending['writer']['completed']-1
            with self.subTest(mutation=mutation),self.assertRaises(p.Hold):s.verify_plan(**f,pending=pending)

if __name__=='__main__':unittest.main()
