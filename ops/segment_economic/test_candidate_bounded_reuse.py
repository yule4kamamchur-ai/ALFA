"""Focused immutable archive reuse and fresh-original drift fixtures."""
import copy,unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
from contextlib import ExitStack
import candidate_only_entrypoint as ce
import candidate_bounded_reader as r
import candidate_bounded_pilot as p
import candidate_bounded_write as w
from test_candidate_bounded_integration import fixture,H,PIN
from test_candidate_bounded_pilot import NOW,BUILD
from test_candidate_bounded_reader import MockGit

class OldFixture:
    def __init__(self):
        self.head='a'*40;self.source='b'*40;self.seal='c'*64
        self.control_bytes=b'exact control bytes';self.control=ce.a.git_blob(self.control_bytes)
        self.pin=NS(build=BUILD,repository_id=123,installation_id=45,actor_id=67,
                    old_head=self.head,old_control=self.control,old_seal=self.seal,
                    old_source=self.source,old_clock=100,old_lifetime=(1,2),
                    commitment=lambda:'d'*64)
        self.env={'GITHUB_SHA':BUILD,'GITHUB_WORKFLOW_SHA':BUILD}
        self.scope=NS(repository_id=123,installation_id=45,actor_id=67)
        self.cp=NS(head=self.head,data_digest='e'*64,record=NS(seal=lambda scope:self.seal))
        self.descriptors=[];self.manifests={};self.archive_bytes={}
        self.connects=[];self.consistent_calls=[];self.confirm_calls=[];self.archive_reads=[];self.chain_checks=[]
        for i in range(3):
            raw=('immutable archive '+str(i)).encode();path='archive-'+str(i)
            rows=[{'next':str(n)} for n in range(20)]
            d=dict(path=path,git_blob=ce.a.git_blob(raw),sha256=ce.e.digest(raw),batch=i+1,
                   **{'from':i*20+1,'to':(i+1)*20},
                   previous_record='start',last_record='19')
            self.descriptors.append(d);self.archive_bytes[path]=raw
            self.manifests[raw]=dict(v='ALFA_ECONOMIC_BATCH_INDEX_V1',segment='fixture',batch=i+1,receipts=rows)
    def connect(self,rd,mode):
        self.assert_mode=mode
        pr=dict(ordinal=67,segment='fixture',source=self.source,asof_ts=100,lifetime=[1,2])
        g=NS(s=self.scope,sid='fixture',clock=lambda:100,deadline=165,payloads={self.head:{'prior':pr,'private_journal':{'archives':copy.deepcopy(self.descriptors)}}},
             path=lambda p:p)
        def leaf(head,path):
            if path==ce.a.CTRL:return self.control,self.control_bytes
            raw=self.archive_bytes[path];self.archive_reads.append((id(g),path))
            return ce.a.git_blob(raw),raw
        g.leaf=leaf;g.cp=self.cp
        self.connects.append(g)
        return g
    def consistent(self,g,scope):
        self.consistent_calls.append(id(g));return g.cp,71,'unused'
    def confirm(self,prior,env):self.confirm_calls.append(prior['source'])
    def check_row(self,row,n,last):self.chain_checks.append(n);return row['next']
    def patches(self):
        es=ExitStack()
        es.enter_context(patch.object(ce.epoch,'connect',side_effect=self.connect))
        es.enter_context(patch.object(ce.epoch.P,'consistent',side_effect=self.consistent))
        es.enter_context(patch.object(ce.ep,'confirm',side_effect=self.confirm))
        es.enter_context(patch.object(ce.a,'unzip',side_effect=lambda raw,limit:self.manifests[raw]))
        es.enter_context(patch.object(ce.a,'check_row',side_effect=self.check_row))
        return es

class Test(unittest.TestCase):
    def test_reopen_requires_verified_archive_and_rechecks_fresh_scope_tip(self):
        f=OldFixture()
        with f.patches():
            g1,verify1,reopen=ce.old_reader(f.env,f.pin,retain_reopen=True)
            with self.assertRaises(ce.e.Hold):reopen()
            self.assertEqual(len(f.connects),1)
            verify1();verify1()
            self.assertEqual(len(f.archive_reads),3)
            self.assertEqual(len(f.chain_checks),60)
            self.assertEqual(len(f.confirm_calls),1)
            g1.clock=lambda:165
            with self.assertRaises(ce.e.Hold):verify1()
            self.assertEqual(g1.deadline,165)
            g2,verify2=reopen()
            self.assertIsNot(g1,g2)
            verify2();verify2()
            self.assertEqual(len(f.connects),2)
            self.assertEqual(len(f.consistent_calls),4)
            self.assertEqual(len(f.confirm_calls),2)
            self.assertEqual(len(f.archive_reads),3)
            self.assertEqual(len(f.chain_checks),60)
            self.assertEqual(f.assert_mode,'readonly')

    def test_reopened_exact_old_head_and_descriptor_drift_rejected(self):
        for drift in ('head','archive'):
            with self.subTest(drift=drift):
                f=OldFixture()
                with f.patches():
                    _,verify,reopen=ce.old_reader(f.env,f.pin,retain_reopen=True)
                    verify();g2,v2=reopen()
                    if drift=='head':
                        g2.cp=NS(head='9'*40,data_digest=f.cp.data_digest,record=f.cp.record)
                        g2.payloads['9'*40]=g2.payloads[f.head]
                    else:g2.payloads[f.head]['private_journal']['archives'][0]['sha256']='0'*64
                    with self.assertRaises(ce.e.Hold):v2()
                    self.assertEqual(len(f.archive_reads),3)

    def test_original_receipt_hash_and_fresh_pre_cas_ref_guard(self):
        pin=NS(commitment=lambda:'d'*64);old=NS(PREFIX='decision-observation/v2/candidate-only/')
        head='a'*40;prefix=old.PREFIX+pin.commitment()+'/'
        rb=b'exact original source receipt fixture';rh=r.digest(rb)
        path=prefix+'receipt-'+rh+'.json.gz';ctrl=dict(record=path,record_sha256=rh,record_git_blob=r.blob(rb))
        cb=p.enc(ctrl).encode();g=MockGit();g.clock=lambda:100;g.deadline=165
        g.leaf(head,prefix+'control.json',cb);g.leaf(head,path,rb)
        tip=dict(head=head,control=r.digest(cb),receipt=rh,source=p.GEN_SOURCE,
                 ordinal=1,source_run=p.GEN_RUN,source_number=p.GEN_NUMBER,build=p.GEN_BUILD,anchor=p.BASELINE)
        self.assertEqual(r.check_original_bytes(g,tip,pin,old),tip['control'])
        g.leaf(head,path,b'mutated receipt')
        with self.assertRaises(p.Hold):r.check_original_bytes(g,tip,pin,old)
        # Actual one-shot primitive, mock provider: original ref drifts only
        # just before CAS, after reservation, and must not invoke mutation.
        x,plan,source,files,host,original,*_=fixture()
        permit=x[0];permit['mode']=p.AUTO;plan['scope']=p.h([p.VERSION,'permit',permit])
        host.refs[H.PRIVATE,H.OLD_REF]=p.BASELINE
        checks=[];host.verify_original=lambda:checks.append('immutable bytes')
        old_ref=host._ref;calls=[]
        def ref(repo,name,token):
            if repo==H.PRIVATE and name==PIN.ref():
                calls.append(name)
                if len(calls)==3:return '0'*40
            return old_ref(repo,name,token)
        host._ref=ref
        with patch.object(r,'revalidate_witness',return_value=None),self.assertRaises(p.AutoHold):
            w.commit_once(host,H,permit,plan,source,files,PIN,original,NOW,NS(),{})
        self.assertEqual([c[0] for c in host.calls],['create','create','create'])
        self.assertEqual(checks,['immutable bytes','immutable bytes'])
if __name__=='__main__':unittest.main()
