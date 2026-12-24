"""Focused generated delivery host fixtures. No network, private credentials or scanner.
CAS tests mock authenticated collect/readbacks, not actual provider authority.
"""
import unittest
from copy import deepcopy
from types import SimpleNamespace as NS
from unittest.mock import patch
import candidate_bounded_pilot as p
import candidate_bounded_reader as b
import candidate_staged_pilot as s
import candidate_staged_delivery as d
from test_candidate_staged_pilot import fixture,oid
from test_candidate_staged_delivery_gate import verifier_fixture
from test_candidate_bounded_reader import rawrun
from test_candidate_bounded_integration import Host as OldHost,H,PIN
from test_candidate_staged_source import Git


def public_pairs(f,duplicate=False):
    sources=[r['source'] for r in f['stages']]
    seals=[r['sealer_run']['run'] for r in f['stages']]
    titles={r['sealer_run']['run']['id']:'ALFA_STAGED_SOURCE_'+str(r['source']['id'])+'_'+str(r['source']['number']) for r in f['stages']}
    if duplicate:
        extra={**seals[0],'id':99999,'number':9999};seals.append(extra);titles[extra['id']]=titles[seals[0]['id']]
    lookup={r['id']:r for r in sources+seals}
    def get(path):
        rid=int(path.rsplit('/',1)[-1]);raw=rawrun(lookup[rid]);raw['display_title']=titles[rid];return raw
    return NS(listing=lambda wf,start:sources if wf==p.WORKFLOW else seals,
              checked_number=lambda rows,n:[r for r in rows if r['number']==n],
              get=get,run=lambda rid:lookup[rid])


class Host(OldHost):
    def __init__(self,f):
        super().__init__(dict(build=f['permit']['build']),dict(commit=f['stages'][0]['manifest']['source']),f['genesis']['tip']['head'])
        self.reader=Git(); self.wall=lambda:f['now']; self.verify_original=lambda:None
        self.clock=lambda:0;self.deadline=100
        self.verify_old=lambda:None


def cas_fixture():
    f=fixture();f['delivery_reservation']=None;host=Host(f)
    return f,host


def fake_collect(f,host,corrupt=False):
    calls=[]
    def collect(*args,**kw):
        reserved=kw['reserved'];initialized=kw.get('initialized',False);post=kw.get('post_head')
        if kw.get('current_reserved'):
            ptag,itag=d.append_refs(f['digest'],2,f['stages'][0]['source']['number'])
            p.exact(host.refs[H.PUB,ptag],f['permit']['build'])
            p.exact(host.refs[H.PRIVATE,itag],f['genesis']['tip']['head'])
        if host.reader.clock()>=host.reader.deadline:raise p.Hold('expired transport')
        row=deepcopy(f);scope=f['digest']
        if reserved:
            p.exact(host.refs[H.PUB,d.delivery_ref(scope)],f['permit']['build'])
            row['delivery_reservation']=dict(key=s.delivery_once(scope,f['delivery']['run']['id']),
                                             run=f['delivery']['run']['id'],build=f['permit']['build'])
        if initialized and post is None:p.exact(host.refs[H.PRIVATE,d.journal_ref(scope)],f['genesis']['tip']['head'])
        if post is not None:p.exact(host.refs[H.PRIVATE,d.journal_ref(scope)],post)
        calls.append((reserved,initialized,post))
        if corrupt and initialized:row['stages'][0]['head']=oid(999,40)
        return row,None
    return collect,calls


class Test(unittest.TestCase):
    def test_authoritative_three_unique_source_sealer_pairs(self):
        f=fixture();pairs=d.source_sealer_pairs(public_pairs(f),f['permit'])
        self.assertEqual([x[0]['number'] for x in pairs],[4000,4001,4002])
        with self.assertRaises(p.Hold):d.source_sealer_pairs(public_pairs(f,True),f['permit'])
        f=fixture();f['stages'][1]['sealer_run']['run']['status']='in_progress'
        with self.assertRaises(p.Hold):d.source_sealer_pairs(public_pairs(f),f['permit'])

    def test_exact_nested_delivery_trigger_rejects_any_duplicate(self):
        f=fixture();own=f['delivery']['run'];final=f['stages'][-1]['sealer_run']['run'];n=f['permit']['first_number']+2
        title='ALFA_STAGED_DELIVERY_'+str(final['id'])+'_ALFA_STAGED_SOURCE_'+str(f['stages'][-1]['source']['id'])+'_'+str(n)
        seal_title='ALFA_STAGED_SOURCE_'+str(f['stages'][-1]['source']['id'])+'_'+str(n)
        duplicate={**own,'id':99998,'number':9998,'status':'queued','conclusion':None}
        def port(rows):
            lookup={x['id']:x for x in rows+[final]}
            def get(path):
                rid=int(path.rsplit('/',1)[-1]);raw=rawrun(lookup[rid]);raw['display_title']=seal_title if rid==final['id'] else title;return raw
            return NS(run=lambda rid:lookup[rid],get=get,listing=lambda wf,start:rows)
        with patch.object(d,'event_locator',return_value=final):
            self.assertEqual(d.delivery_identity({},port([own]),f['permit'],own['id'],own['number']),f['delivery'])
            with self.assertRaises(p.Hold):d.delivery_identity({},port([own,duplicate]),f['permit'],own['id'],own['number'])

    def test_journal_pointer_bytes_and_history_under_own_first_cas(self):
        f=fixture();scope=f['digest'];stage=f['stages'][0];plan=s.plan(**f);rid=f['delivery']['run']['id']
        files=d.journal_files(plan,stage,rid);g=Git();head=oid(777,40);origin=f['genesis']['tip']['head']
        g.add(head,origin,files)
        tip,parent,ctrl,actual=d.read_journal(g,head,scope,2,stage,rid)
        self.assertEqual(actual,files);self.assertEqual(tip['receipt'],s.pointer_digest(stage));self.assertEqual(parent,origin)
        pointer=next(v for k,v in files.items() if k.endswith('.json') and 'pointer-' in k)
        self.assertNotIn(b'ordinary_native_stage',pointer)
        env={'PUBLIC_SOURCE_READ_TOKEN':'pub','PRIVATE_WITNESS_TOKEN':'read'}
        cv=NS(ref=lambda base,ref,tok:head if ref==d.journal_ref(scope) else None)
        cv.optional_ref=cv.ref
        history,pending,prior,refs=d.read_history(cv,H,env,g,None,f['permit'],scope,f['genesis'],f['stages'],
                  f['delivery'],2,'write',f['now'],initialized=True,post_head=head)
        self.assertEqual((history,pending,prior,refs),([],None,f['genesis']['tip'],[]))
        current_pub,current_priv=d.append_refs(scope,2,stage['source']['number'])
        cv_ok=NS(ref=lambda base,ref,tok:head if ref==d.journal_ref(scope) else f['permit']['build'] if ref==current_pub else origin if ref==current_priv else None)
        cv_ok.optional_ref=cv_ok.ref
        d.read_history(cv_ok,H,env,g,None,f['permit'],scope,f['genesis'],f['stages'],f['delivery'],2,'write',f['now'],initialized=True,post_head=head,current_reserved=True)
        cv_bad=NS(ref=lambda base,ref,tok:head if ref==d.journal_ref(scope) else f['permit']['build'] if ref==current_pub else oid(999,40) if ref==current_priv else None)
        cv_bad.optional_ref=cv_bad.ref
        with self.assertRaises(p.Hold):d.read_history(cv_bad,H,env,g,None,f['permit'],scope,f['genesis'],f['stages'],f['delivery'],2,'write',f['now'],initialized=True,post_head=head,current_reserved=True)
        future_pub,_=d.append_refs(scope,3,f['stages'][1]['source']['number'])
        cv2=NS(ref=lambda base,ref,tok:head if ref==d.journal_ref(scope) else f['permit']['build'] if ref==future_pub else None)
        cv2.optional_ref=cv2.ref
        with self.assertRaises(p.Hold):d.read_history(cv2,H,env,g,None,f['permit'],scope,f['genesis'],f['stages'],
                     f['delivery'],2,'write',f['now'],initialized=True,post_head=head)
        g.deadline=-1
        with self.assertRaises(p.Hold):d.read_journal(g,head,scope,2,stage,rid)
        g.deadline=100
        path=next(k for k in files if 'pointer-' in k)
        g.leaves[head,path]=(b.blob(b'wrong'),b'wrong')
        with self.assertRaises(p.Hold):d.read_journal(g,head,scope,2,stage,rid)

    def invoke(self,f,host,collector):
        scope=f['digest'];rid=f['delivery']['run']['id']
        with patch.object(d,'collect',side_effect=collector):
            return d.append_once(host,H,NS(),{},f['permit'],scope,f['genesis'],PIN,None,rid,
                                  f['delivery']['run']['number'],2,f)

    def test_exclusive_delivery_and_append_cas_ambiguity_no_retry(self):
        f,host=cas_fixture();collect,calls=fake_collect(f,host)
        result=self.invoke(f,host,collect)
        self.assertTrue(result.startswith(s.WRITER_MARK))
        self.assertEqual([c[0] for c in host.calls],['create','create','create','create','cas'])
        self.assertEqual(host.refs[H.PRIVATE,d.journal_ref(f['digest'])],'b'*40)
        self.assertEqual(host.refs[H.PRIVATE,PIN.ref()],f['genesis']['tip']['head'])
        with self.assertRaises(p.Hold):self.invoke(f,host,collect)
        self.assertEqual(len(host.calls),5)
        f,host=cas_fixture();collect,_=fake_collect(f,host);host.lose_reservation=True
        with self.assertRaises(p.Hold):self.invoke(f,host,collect)
        with self.assertRaises(p.Hold):self.invoke(f,host,collect)
        self.assertEqual([c[0] for c in host.calls],['create'])
        f,host=cas_fixture();collect,_=fake_collect(f,host);host.graphql_mode='failure'
        with self.assertRaises(p.Hold):self.invoke(f,host,collect)
        with self.assertRaises(p.Hold):self.invoke(f,host,collect)
        self.assertEqual([c[0] for c in host.calls],['create','create','create','create','cas'])

    def test_pre_cas_stage_and_prior_ack_ref_drift_or_ttl_holds(self):
        f,host=cas_fixture();collect,_=fake_collect(f,host,corrupt=True)
        with self.assertRaises(p.Hold):self.invoke(f,host,collect)
        self.assertEqual([c[0] for c in host.calls],['create','create','create','create'])
        f,host=cas_fixture();collect,_=fake_collect(f,host);host.reader.deadline=-1
        with self.assertRaises(p.Hold):self.invoke(f,host,collect)
        self.assertEqual(host.calls,[])
        f=fixture(1)
        for k in ('ack','head','ref'):
            changed=deepcopy(f)
            if k=='ack':changed['history'][0]['verifier_log']='tampered'
            elif k=='head':changed['current_tip']['head']=oid(777,40)
            else:changed['existing_append_refs'][0]['parent']=oid(777,40)
            with self.subTest(k=k),self.assertRaises(p.Hold):d.stable_witness(f,changed)

    def test_readonly_verify_path_never_writer_or_scanner(self):
        import ordinary_source as src
        f,pending,expected=verifier_fixture(4);g=Git()
        env={'PUBLIC_SOURCE_READ_TOKEN':'fixture-token','PRIVATE_WITNESS_TOKEN':'fixture-reader'}
        port=(f['permit'],f['digest'],f['delivery']['run']['id'],f['delivery']['run']['number'],4)
        with patch.object(d,'lane',return_value=port),patch.object(d,'delivery_identity',return_value=f['delivery']),             patch.object(b,'Public',return_value=NS()),patch.object(b,'read_genesis',return_value=(f['genesis'],g,PIN,lambda:(g,lambda:None))),             patch.object(d,'collect',return_value=(f,pending)),patch.object(d.StageProofStore,'seal',return_value=None),patch.object(d.time,'time',return_value=f['now']),             patch.object(d,'append_once',side_effect=AssertionError('read-only must never write')) as w,             patch.object(src,'scan',side_effect=AssertionError('no scanner')) as scan,             patch.object(src,'run_one',side_effect=AssertionError('no primary')) as primary:
            self.assertEqual(d.run_delivery('verify',env),expected)
            self.assertFalse(w.called or scan.called or primary.called)

if __name__=='__main__':unittest.main()
