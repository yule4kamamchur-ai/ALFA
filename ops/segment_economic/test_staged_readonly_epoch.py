"""Exact workflow_run old-readonly approval regression, generated fixtures only."""
from types import SimpleNamespace as NS
from unittest.mock import patch
import unittest
import epoch_entry as epoch
import candidate_only_entrypoint as ce
import candidate_staged_pilot as s
import candidate_staged_adapter as ad
import candidate_staged_delivery as delivery
import candidate_bounded_reader as br
import candidate_bounded_pilot as p
import economic_source as e
from test_candidate_staged_pilot import fixture,oid


def env_fixture(role='sealer'):
    f=fixture();permit=f['permit'];build=permit['build'];seal=role=='sealer'
    path=s.SEAL_PATH if seal else s.DELIVERY_PATH
    run=f['stages'][-1]['sealer_run']['run'] if seal else f['delivery']['run']
    job='stage_seal' if seal else role+'2'
    env=dict(GITHUB_ACTIONS='true',GITHUB_REF_PROTECTED='true',GITHUB_EVENT_NAME='workflow_run',
          GITHUB_RUN_ATTEMPT='1',GITHUB_ACTOR_ID=str(p.OWNER),GITHUB_REPOSITORY=br.REPO,
          GITHUB_REPOSITORY_ID=str(p.REPO),GITHUB_REF='refs/heads/main',
          GITHUB_WORKFLOW_REF=br.REPO+'/'+path+'@refs/heads/main',GITHUB_SHA=build,GITHUB_WORKFLOW_SHA=build,
          GITHUB_ACTOR='fixture-owner',GITHUB_TRIGGERING_ACTOR='fixture-owner',GITHUB_JOB=job,
          GITHUB_RUN_ID=str(run['id']),GITHUB_RUN_NUMBER=str(run['number']),
          ALFA_STAGED_MODE='true',ALFA_STAGED_APPROVED_BUILD=build,ALFA_STAGED_PERMIT=p.enc(permit),
          ALFA_STAGED_DIGEST=f['digest'],ALFA_CANDIDATE_BOUNDED_READ_ONLY='true',
          ALFA_CANDIDATE_ONLY_SOURCE_RUN_ID=str(p.GEN_RUN),ALFA_CANDIDATE_ONLY_ACK=permit['genesis_ack'],
          ALFA_SHADOW_ECONOMIC_MODE='OFF',ALFA_ECONOMIC_GENESIS=oid(701,40),
          PUBLIC_SOURCE_READ_TOKEN='fixture-public-read-token',PRIVATE_WITNESS_TOKEN='fixture-private-read-token')
    return f,env,run


class Test(unittest.TestCase):
    def test_exact_dispatch_gate_red_and_readonly_sealer_green(self):
        f,env,run=env_fixture()
        overlay={**env,'ALFA_ECONOMIC_APPROVED_BUILD':env['GITHUB_SHA'],'ALFA_SHADOW_ECONOMIC_MODE':'CONTINUOUS'}
        for mode in ('readonly','economic'):
            with self.assertRaisesRegex(e.Hold,'HOLD_NO_APPROVED_DEPLOYMENT'):epoch.connect(overlay,mode)
        with patch.object(epoch.time if hasattr(epoch,'time') else __import__('time'),'time',return_value=f['now']),              patch.object(ad,'sealer_source',return_value=f['stages'][-1]['source']) as auth,              patch.object(epoch,'_open_staged_readonly',return_value='readonly-fixture') as connect:
            self.assertEqual(epoch.connect_staged_reader(env,env['GITHUB_SHA']),'readonly-fixture')
            self.assertTrue(auth.called)
            rd,seed=connect.call_args.args
            self.assertEqual(seed,env['ALFA_ECONOMIC_GENESIS'])
            self.assertEqual(rd['GITHUB_EVENT_NAME'],'workflow_run')
            self.assertEqual(rd['ALFA_SHADOW_ECONOMIC_MODE'],'CONTINUOUS')
            self.assertEqual(env['ALFA_SHADOW_ECONOMIC_MODE'],'OFF')
            self.assertEqual(rd['GITHUB_SHA'],env['GITHUB_SHA'])
            self.assertNotIn('PRIVATE_REF_TOKEN',rd)

    def test_exact_delivery_writer_and_verifier_can_only_open_readonly(self):
        for role in ('write','verify'):
            f,env,run=env_fixture(role)
            public=NS(run=lambda rid:run)
            with self.subTest(role=role),patch.object(__import__('time'),'time',return_value=f['now']),                  patch.object(br,'Public',return_value=public),                  patch.object(delivery,'delivery_identity',return_value=f['delivery']) as auth,                  patch.object(delivery,'current_job',return_value=f['current_job']) as job,                  patch.object(epoch,'_open_staged_readonly',return_value='readonly-fixture') as connect:
                self.assertEqual(epoch.connect_staged_reader(env,env['GITHUB_SHA']),'readonly-fixture')
                self.assertTrue(auth.called and job.called)
                rd,seed=connect.call_args.args;self.assertEqual(seed,env['ALFA_ECONOMIC_GENESIS'])
                self.assertEqual(rd['GITHUB_EVENT_NAME'],'workflow_run')
                self.assertNotIn('PRIVATE_REF_TOKEN',rd)

    def test_wrong_actor_attempt_job_event_build_or_write_scope_holds(self):
        bad=dict(GITHUB_ACTOR_ID='1',GITHUB_TRIGGERING_ACTOR='other',GITHUB_RUN_ATTEMPT='2',
                 GITHUB_JOB='unrelated',GITHUB_EVENT_NAME='workflow_dispatch',GITHUB_WORKFLOW_REF='elsewhere',
                 GITHUB_SHA=oid(999,40),PRIVATE_REF_TOKEN='unexpected-writer',WRITER_INSTALLATION_ID='1',
                 GITHUB_TOKEN='unexpected-token',ACTIONS_ID_TOKEN_REQUEST_TOKEN='unexpected-oidc',
                 ALFA_CANDIDATE_BOUNDED_READ_ONLY='false')
        for key,value in bad.items():
            f,env,_=env_fixture();build=env['GITHUB_SHA'];env[key]=value
            with self.subTest(key=key),patch.object(__import__('time'),'time',return_value=f['now']),                  patch.object(ad,'sealer_source',return_value=f['stages'][-1]['source']),                  patch.object(epoch,'_open_staged_readonly') as connect:
                with self.assertRaises((e.Hold,p.Hold)):epoch.connect_staged_reader(env,build)
                self.assertFalse(connect.called)
        f,env,_=env_fixture()
        with patch.object(__import__('time'),'time',return_value=f['now']),              patch.object(ad,'sealer_source',side_effect=p.Hold('wrong trigger')),             patch.object(epoch,'_open_staged_readonly') as connect:
            with self.assertRaises(p.Hold):epoch.connect_staged_reader(env,env['GITHUB_SHA'])
            self.assertFalse(connect.called)

    def test_readonly_transport_has_no_economic_writer_parameter(self):
        f,env,_=env_fixture();env.update(ALFA_SHADOW_ECONOMIC_MODE='CONTINUOUS',
                 ALFA_ECONOMIC_CUTOVER='fixture-cutover',ALFA_SEGMENT_EPOCH_PINS='fixture-config',
                 WITNESS_INSTALLATION_ID='42')
        pin=NS();cfg=dict(installation_id=42);transport=NS(initialize=lambda:NS(configure=lambda _: 'reader'))
        with patch.object(epoch.gate,'exact_pin',return_value=pin),patch.object(epoch.S.S.f,'exact_config',return_value=cfg), \
             patch.object(epoch.S,'Epoch',return_value=transport) as ctor:
            self.assertEqual(epoch._open_staged_readonly(env,env['ALFA_ECONOMIC_GENESIS']),'reader')
            args,kw=ctor.call_args;self.assertEqual(kw,dict(mode='readonly'))
            self.assertEqual(args[2],env['PRIVATE_WITNESS_TOKEN']);self.assertEqual(args[2],args[3])
            self.assertEqual(args[4],42)
            env['PRIVATE_REF_TOKEN']='unexpected-writer'
            with self.assertRaises(e.Hold):epoch._open_staged_readonly(env,env['ALFA_ECONOMIC_GENESIS'])
            self.assertEqual(ctor.call_count,1)

    def test_old_reader_routes_original_env_only_to_staged_reader(self):
        f,env,_=env_fixture();build=env['GITHUB_SHA']
        pin=NS(build=p.GEN_BUILD,repository_id=10,installation_id=11,actor_id=12)
        g=NS(s=NS(repository_id=10,installation_id=11,actor_id=12))
        with patch.object(epoch,'connect_staged_reader',return_value=g) as staged,patch.object(epoch,'connect') as old:
            result=ce.old_reader(env,pin,reviewed_reader_build=build)
            self.assertIs(result[0],g);staged.assert_called_once_with(env,build);self.assertFalse(old.called)
            self.assertEqual(env['ALFA_SHADOW_ECONOMIC_MODE'],'OFF')
        dispatch={**env,'GITHUB_EVENT_NAME':'workflow_dispatch','ALFA_STAGED_MODE':'false'}
        with patch.object(epoch,'connect_staged_reader') as staged,patch.object(epoch,'connect',return_value=g) as old:
            self.assertIs(ce.old_reader(dispatch,pin,reviewed_reader_build=build)[0],g)
            self.assertFalse(staged.called);rd,mode=old.call_args.args;self.assertEqual(mode,'readonly')
            self.assertEqual(rd['GITHUB_EVENT_NAME'],'workflow_dispatch')

if __name__=='__main__':unittest.main()
