import unittest, json
from urllib.error import HTTPError
from copy import deepcopy
from unittest.mock import patch
from test_alfa_private_segment_first import Wire, f, now, encode
from alfa_stage1_get_diagnostic import diagnose,route,ROUTES,PHASES,GATES,OUTCOMES
class T(unittest.TestCase):
    def one(self,w,pr=None,pu=None):
        def priv(p):return w.lane('GET',p)
        def pub(p):return (200,w.public(p),'')
        return diagnose(encode(w.cfg).decode(),pr or priv,pu or pub,source_commit=w.source,source_run_id=w.cfg['source_run_id'],now=now)
    def test_full_preflight_runs_zero_writes(self):
        w=Wire();old=deepcopy((w.refs,w.commits,w.comments,w.blobs));x=self.one(w)
        self.assertEqual(x,('DONE','NONE','PASS'));self.assertEqual(w.writes,[])
        self.assertEqual((w.refs,w.commits,w.comments,w.blobs),old)
    def test_never_reruns_if_origin_has_partly_written_ref(self):
        w=Wire();w.refs[f.NEW]=w.old;self.assertEqual(self.one(w),('RESERVATION_REFS','NEW_REF','PARTLY_PRESENT'))
        self.assertEqual(w.writes,[])
    def test_http_classes_leak_no_private_body(self):
        for code,label in [(401,'PERMISSION_DENIED'),(403,'PERMISSION_DENIED'),(404,'NOT_FOUND'),(422,'CONFLICT'),(502,'SERVER_ERROR'),(429,'RATE_LIMIT')]:
            w=Wire()
            def bad(p):return (code,{'message':'SENSITIVE_BODY'},'SENSITIVE_LINK')
            self.assertEqual(self.one(w,pr=bad),('PRIVATE_SCOPE','META',label))
    def test_exact_source_gate_after_absent_run_step(self):
        w=Wire()
        def pu(path):
            obj=w.public(path)
            if '/jobs?' in path:obj['jobs'][0]['steps']=[]
            return 200,obj,''
        self.assertEqual(self.one(w,pu=pu),('SOURCE_MEMBERSHIP','JOBS','HOLD_PRIMARY_PERSIST'))
    def test_arbitrary_error_redacted(self):
        w=Wire()
        def bad(p):raise RuntimeError('GH_PRIVATE_DO_NOT_LOG')
        self.assertEqual(self.one(w,pr=bad),('PRIVATE_SCOPE','META','UNCLASSIFIED_HOLD'))
    def test_private_tree_policy_reject(self):
        w=Wire()
        def priv(path):
            status,obj,link=w.lane('GET',path)
            if '?recursive=1' in path:
                obj['tree'].append(dict(path='.github/workflows/xx.yml',type='blob',mode='100644',sha='e'*40))
            return status,obj,link
        self.assertEqual(self.one(w,pr=priv),('PILOT_TREE','RECURSIVE_TREE','HOLD_PRIVATE_TREE'))
    def test_witness_behavior_only_fixed_enum(self):
        w=Wire()
        def priv(path):
            status,obj,link=w.lane('GET',path)
            if '/comments?per_page=1&page=2' in path:link='<https://example.invalid/private-secret>; rel="first"'
            return status,obj,link
        self.assertEqual(self.one(w,pr=priv),('WITNESS','WITNESS_PAGE','HOLD_PAGINATION'))
        self.assertEqual(w.writes,[])
    def test_empty_lookahead_matrix_sanitized_and_no_writes(self):
        w=Wire();one=w.link
        cases=[(200,[],one(1,'last'),'PASS_LAST_PAGE_1_EMPTY'),
               (200,[],', '.join(one(1,r) for r in ['prev','last','first']),'PASS_LAST_PAGE_1_EMPTY'),
               (200,[],one(1,'first'),'PASS'),(200,[],'','PASS'),
               (200,[],one(2,'last'),'HOLD_LOOKAHEAD_LAST_AFTER_ONE'),
               (200,[],one(2,'first'),'HOLD_LOOKAHEAD_REL_NOT_ONE'),
               (200,[],one(2,'prev'),'HOLD_LOOKAHEAD_REL_NOT_ONE'),
               (200,[],one(1,'next'),'HOLD_LOOKAHEAD_NEXT'),
               (200,[],one(2,'next'),'HOLD_LOOKAHEAD_NEXT'),
               (200,[{}],one(1,'last'),'HOLD_LOOKAHEAD_NONEMPTY'),
               (200,[{},{}],one(1,'last'),'HOLD_LOOKAHEAD_NONEMPTY'),
               (200,{},one(1,'last'),'HOLD_LOOKAHEAD_BODY_TYPE'),
               (200,None,'','HOLD_LOOKAHEAD_BODY_TYPE'),
               (206,[],one(1,'last'),'SCHEMA_ERROR'),
               (200,[],one(1,'last')+','+one(1,'last'),'HOLD_PAGINATION'),
               (200,[],one(1,'last').replace('api.github.com','example.invalid'),'HOLD_PAGINATION'),
               (200,[],one(1,'last').replace('per_page=1','per_page=1&extra='),'HOLD_PAGINATION'),
               (200,[],one(1,'last').replace('per_page=1','per_page=1&per_page='),'HOLD_PAGINATION'),
               (200,[],one(1,'last').replace('per_page=1','per_page=2'),'HOLD_PAGINATION'),
               (200,[],one(1,'last').replace('page=1>','page=01>'),'HOLD_PAGINATION')]
        for status,body,link,expected in cases:
            with self.subTest(expected=expected):
                observed=[]
                def get(path):
                    if path.endswith('/comments?per_page=1&page=2'):
                        observed.append('tail');return status,body,link
                    if '/comments/' in path:observed.append('by-id')
                    return w.lane('GET',path)
                outcome=self.one(w,pr=get)
                self.assertEqual(outcome[-1],expected)
                if expected.startswith('PASS'):self.assertEqual(observed,['tail','by-id','tail'])
                else:self.assertEqual(outcome[:2],('WITNESS','WITNESS_PAGE'))
                self.assertEqual(w.writes,[])
    def test_redundant_last_must_be_stable_and_by_id_must_agree(self):
        for change in ('repeated_row','different_shape','by_id','unset_baseline','surplus_first_header'):
            with self.subTest(change=change):
                w=Wire();kc=0
                def get(p):
                    nonlocal kc
                    status,b,l=w.lane('GET',p)
                    if p.endswith('/comments?per_page=1&page=2'):
                        kc+=1;l=w.link(1,'last')
                        if kc==2 and change=='different_shape':l=''
                        if kc==2 and change=='repeated_row':b=[w.comments[0]]
                    elif '/comments/' in p and change=='by_id':b={**b,'updated_at':'not-a-timestamp'}
                    elif p.endswith('/comments?per_page=1&page=1'):
                        if change=='unset_baseline':b=[]
                        if change=='surplus_first_header':l=w.link(1,'last')
                    return status,b,l
                self.assertFalse(self.one(w,pr=get)[-1].startswith('PASS'));self.assertFalse(w.writes)
    def test_writer_contract_redundant_last_exactly_one_fake_insert_and_readback(self):
        w=Wire();og=w.get
        def get(p):
            b,l=og(p)
            if p.endswith('/comments?per_page=1&page=2') and b==[]:l+=', '+w.link(1,'last')
            return b,l
        w.get=get
        self.assertTrue(w.execute().startswith('PRIVATE_SEGMENT_INITIAL'))
        before=list(w.writes);self.assertIn('CONFIRMED',w.execute(ro=True))
        self.assertEqual(w.writes,before)
        with self.assertRaises(f.Hold):w.execute()
        self.assertEqual(w.writes,before)
    def test_reject_paths_outside_immutable_or_bounded_scope(self):
        for path,public in [('/graphql',False),('/repos/other/repo',True),(f.BASE+'/issues/1',False),(f.BASE+'/git/refs',False),(f.gp.SBASE+'/actions/runs/999',True),(f.gp.SBASE+'/compare/'+'.'*41,True)]:
            with self.assertRaises(Exception):route(path,public,99)
    def test_no_malformed_config_log_or_analyze(self):
        w=Wire();actual=diagnose('SENSITIVE_SECRET',None,None,source_commit=w.source,source_run_id=99,now=now)
        self.assertEqual(actual,('CONFIG','NONE','CONFIG_INVALID'))
    def test_one_read_permission_not_a_claim_about_past_writers(self):
        w=Wire();bad=diagnose(encode(w.cfg).decode(),None,None,source_commit=w.source,source_run_id=0,now=now)
        self.assertEqual(bad,('EVENT_ATTESTATION','NONE','HOLD_FROZEN_BUILD_GATE'))
    def test_host_request_is_get_only_and_redirect_disabled(self):
        import alfa_stage1_diag_entry as ent
        import time
        x=ent.FixedOrigin();self.assertIsNone(x.redirect_request(None))
        class Reply:
            status=200;headers={}
            def read(self,n):return b'{"ok":true}'
            def __enter__(self):return self
            def __exit__(self,*x):pass
        class Transport:
            def open(me,req,timeout):
                self.assertEqual(req.get_method(),'GET');self.assertIsNone(req.data);self.assertEqual(req.full_url,'https://api.github.com'+f.BASE);return Reply()
        with patch.object(ent,'build_opener',return_value=Transport()):
            q=ent.make_reader('dummy',False,time.monotonic()+2)
            self.assertEqual(q(f.BASE),(200,{'ok':True},''))
            with self.assertRaises(Exception):q('/graphql')
    def test_host_authority_and_cutoff(self):
        import alfa_stage1_diag_entry as ent
        w=Wire();c={**w.cfg,'source_commit':ent.SOURCE,'source_run_id':ent.RUN}
        e={**w.e,'GITHUB_WORKFLOW_REF':f.PUB+'/'+ent.DIAG_WF+'@refs/heads/main','READ_INSTALLATION_ID':str(c['installation_id'])}
        self.assertTrue(ent.gate(e,c,now()))
        for k in ('GITHUB_WORKFLOW_SHA','GITHUB_REPOSITORY_ID','GITHUB_REF_PROTECTED','READ_INSTALLATION_ID','GITHUB_TRIGGERING_ACTOR','GITHUB_RUN_ATTEMPT'):
            self.assertFalse(ent.gate({**e,k:'other'},c,now()))
        self.assertFalse(ent.gate(e,c,c['expires_unix']))
