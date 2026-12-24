"""Actual production ref-reader semantics and first-delivery absence regressions."""
import contextlib,io,unittest
from urllib.error import HTTPError
from types import SimpleNamespace as NS
from unittest.mock import patch
import candidate_bounded_pilot as p
import candidate_bounded_reader as b
import candidate_staged_pilot as s
import candidate_staged_delivery as d
import candidate_only_verify as cv
import candidate_only_host as ch
from test_candidate_staged_delivery import cas_fixture,Host
from test_candidate_bounded_integration import H,PIN
from test_candidate_staged_pilot import oid

class Test(unittest.TestCase):
    def test_exact_optional_matching_refs_and_strict_required_unchanged(self):
        name='refs/tags/alfa-fixture';base='/repos/example/private';token='fixture-read-only'
        exact={'ref':name,'object':{'type':'commit','sha':'a'*40}}
        def get(value):
            def fetch(url,headers):
                self.assertEqual(url,'https://api.github.com'+ch.ref_path(base,name))
                self.assertEqual(headers,{'Authorization':'Bearer '+token})
                return value
            return fetch
        with self.assertRaises(Exception):cv.ref(base,name,token,fetch=get([]))
        self.assertIsNone(cv.optional_ref(base,name,token,fetch=get([])))
        self.assertEqual(cv.optional_ref(base,name,token,fetch=get([exact])),'a'*40)
        self.assertEqual(cv.ref(base,name,token,fetch=get([exact])),'a'*40)
        for bad in (None,{},False,[None],[exact,exact],[{**exact,'ref':name+'-collision'}],
                    [{**exact,'object':{'type':'tag','sha':'a'*40}}],
                    [{**exact,'object':{'type':'commit','sha':'x'*40}}]):
            with self.subTest(bad=bad),self.assertRaises(Exception):cv.optional_ref(base,name,token,fetch=get(bad))
        def failed(*args,**kw):raise TimeoutError('provider unavailable, not absence')
        with self.assertRaises(TimeoutError):cv.optional_ref(base,name,token,fetch=failed)
        for status in (404,500):
            def http_failed(*args,**kw):raise HTTPError('https://api.github.com/',status,'fixture',None,None)
            with self.subTest(status=status),self.assertRaises(HTTPError) as caught:
                cv.optional_ref(base,name,token,fetch=http_failed)
            self.assertEqual(caught.exception.code,status)

    def test_first_collect_and_exact_pre_reservation_real_optional_reader(self):
        for fault in (None,'future','required','wrong_required','wrong_reserved'):
            f,host=cas_fixture();scope=f['digest'];run=f['delivery']['run'];permit=f['permit'];origin=f['genesis']['tip']
            host.refs[H.PUB,'refs/heads/main']=permit['build']
            host.refs[H.PRIVATE,H.OLD_REF]=p.BASELINE
            for tag in PIN.tags(p.GEN_SOURCE):host.refs[H.PRIVATE,tag]=p.BASELINE
            if fault=='future':
                future,_=d.append_refs(scope,4,f['stages'][2]['source']['number'])
                host.refs[H.PUB,future]=permit['build']
            if fault=='required':del host.refs[H.PUB,'refs/heads/main']
            if fault=='wrong_required':host.refs[H.PUB,'refs/heads/main']='e'*40
            if fault=='wrong_reserved':host.refs[H.PUB,d.delivery_ref(scope)]='e'*40
            def fetch(url,headers):
                token=headers['Authorization'].removeprefix('Bearer ')
                self.assertIn(token,(host.pub,host.r))
                # Provider matching-refs returns an exact empty list for absence.
                return [dict(ref=name,object=dict(type='commit',sha=val))
                        for (base,name),val in host.refs.items()
                        if ('https://api.github.com'+ch.ref_path(base,name)).startswith(url)]
            port=NS(ref=lambda base,name,token:cv.ref(base,name,token,fetch=fetch),
                    optional_ref=lambda base,name,token:cv.optional_ref(base,name,token,fetch=fetch))
            env={'PUBLIC_SOURCE_READ_TOKEN':host.pub,'PRIVATE_WITNESS_TOKEN':host.r}
            args=(port,H,env,host.reader,PIN,f['genesis'],NS(),permit,scope,run['id'],run['number'],2,'write')
            with contextlib.redirect_stdout(io.StringIO()),patch.object(d,'delivery_identity',return_value=f['delivery']),patch.object(d,'all_stages',return_value=f['stages']),patch.object(b,'ancestry',return_value=f['genesis']['ancestry']),patch.object(d,'current_job',return_value=f['current_job']),patch.object(b,'check_original_bytes',return_value=origin['control']),patch.object(d.time,'time',return_value=f['now']):
                if fault is not None:
                    with self.assertRaises(Exception):d.collect(*args,material=True,reserved=fault=='wrong_reserved')
                    self.assertEqual(host.calls,[])
                else:
                    initial,pending=d.collect(*args,material=True,reserved=False)
                    self.assertIsNone(pending);self.assertIsNone(initial['delivery_reservation'])
                    self.assertEqual(s.prepare_plan(**initial),s.prepare_plan(**f))
                    # Same real collect and optional reader run again before first
                    # public create-only reservation; simulated lost response
                    # blocks every subsequent private mutation, no retry.
                    host.lose_reservation=True
                    with self.assertRaises(p.Hold):d.append_once(host,H,port,env,permit,scope,f['genesis'],PIN,NS(),run['id'],run['number'],2,initial)
                    self.assertEqual([row[0] for row in host.calls],['create'])
                    self.assertEqual(host.calls[0][2],d.delivery_ref(scope))
                    with self.assertRaises(p.Hold):d.append_once(host,H,port,env,permit,scope,f['genesis'],PIN,NS(),run['id'],run['number'],2,initial)
                    self.assertEqual(len(host.calls),1)

if __name__=='__main__':unittest.main()
