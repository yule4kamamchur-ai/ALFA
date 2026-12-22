from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace
import json,subprocess,unittest,hashlib,os
import ordinary_source as a
from test_economic_source import testsources,ident
class NativeGitWire(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.sample=testsources(ret_memory=True)[0]
 def test_ordinary_committed_tree_job_and_memory_cursor(self):
    stage,state,s,token,memory=self.sample;id=ident(s['run'])
    env={'GITHUB_ACTIONS':'true','GITHUB_REF_PROTECTED':'true','GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_RUN_ATTEMPT':'1',
         'GITHUB_SHA':id['build'],'GITHUB_WORKFLOW_SHA':id['build'],'GITHUB_WORKFLOW_REF':id['workflow'],'GITHUB_REPOSITORY_ID':str(id['repo_id']),
         'GITHUB_REPOSITORY':id['repo'],'GITHUB_REF':id['ref'],'GITHUB_RUN_ID':str(id['run']),'ACTUAL_PUBLIC_PERSIST_OUTCOME':'success'}
    with TemporaryDirectory() as tmp:
        root=Path(tmp)/'teststate';(root/'current').mkdir(parents=True);g=Path(tmp)/'repo';g.mkdir()
        git=lambda *args:subprocess.check_output(['git','-C',str(g),*args],stderr=subprocess.DEVNULL).decode().strip()
        git('init','-q');git('config','user.email','fixture@invalid');git('config','user.name','fixture');git('commit','--allow-empty','-qm','before')
        parent=git('rev-parse','HEAD');(g/'state').mkdir()
        for x,b in ((a.STATE,state),(a.MEMORY,memory)):
            (g/'state'/x).write_bytes(b);(root/'current'/x).write_bytes(b)
        git('add','state');git('commit','-qm','native fixture')
        head=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}');persist={'name':'Persist only after a successful, explicitly requested cycle','status':'completed','conclusion':'success'}
        flag={'conclusion':'success'}
        def get(p):
            if p.endswith('/git/ref/heads/alfa-runtime'):return {'ref':a.e.SOURCE,'object':{'sha':head,'type':'commit'}}
            if p.endswith('/git/commits/'+head):return {'sha':head,'parents':[{'sha':parent}],'tree':{'sha':tree}}
            if p.endswith('/actions/runs/711'):return {'id':711,'run_attempt':1,'event':'workflow_dispatch','head_branch':'main','path':'.github/workflows/alfa-paper.yml','head_sha':id['build'],'repository':{'id':1503999681},'head_repository':{'id':1503999681},'status':'in_progress'}
            return {'jobs':[{'id':9876,'run_id':711,'run_attempt':1,'name':'paper','status':'in_progress','head_sha':id['build'],'steps':[{**persist,**flag}]}]}
        with patch.object(a,'scope',return_value=(None,root,g)):
            raw,source=a.current_source(env,get)
            self.assertEqual(raw,state);self.assertEqual(source['commit'],head);self.assertEqual(source['lifetime'],s['lifetime']);self.assertEqual(source['memory_blob'],s['memory_blob']);self.assertFalse(source['run_completed_success'])
            flag['conclusion']='failure'
            with self.assertRaisesRegex(a.e.Hold,'PERSIST_UNCONFIRMED'):a.current_source(env,get)
            flag['conclusion']='success';(root/'current'/a.STATE).write_bytes(state+b' ')
            with self.assertRaisesRegex(a.e.Hold,'TWIN_BYTES'):a.current_source(env,get)
if __name__=='__main__':unittest.main()

