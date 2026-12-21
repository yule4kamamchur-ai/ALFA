import unittest
from copy import deepcopy
from unittest.mock import patch
from ops import alfa_shadow_transport as t
from alfa_target10_shadow import new_ledger

class TestTransport(unittest.TestCase):
    def test_initial_receipt_and_corruption(self):
        raw=t.pack(new_ledger(),None)
        ledger,source=t.unpack(raw)
        self.assertEqual(ledger,new_ledger())
        self.assertIsNone(source)
        with self.assertRaises(ValueError):t.unpack(raw[:-2]+b'xx')

    def test_wrong_visibility_rejected(self):
        with self.assertRaises(ValueError):
            t.assert_destination(lambda *a,**kw:{'id':t.DEST_ID,'full_name':t.DEST,'private':False,'visibility':'public'})

    def test_three_successive_readbacks_and_no_duplicate(self):
        remote=t.MemorySink()
        raw=t.pack(new_ledger(),None);remote.seed(raw)
        for i in range(1,4):
            prior,sha=remote.read()
            ledger,_=t.unpack(prior)
            # synthetic checkpoint advancement with three independent books
            ts=1800000000000+i*120000
            for b in ledger['books'].values():
                b.update(cycles=i,last_run_ts=ts,_v168_asof=ts,started_ts=1800000120000,_v167_slots=['fixture'])
            ledger['receipts'].append({'asof_ts':ts,'previous_ts':ledger['last_ts']})
            ledger['last_ts']=ts
            candidate=t.pack(ledger,{'asof_ts':ts,'public_commit':str(i)*40,'run_id':i})
            self.assertEqual(t.deliver(remote,sha,candidate),'SAVED_READBACK')
            self.assertEqual(t.deliver(remote,sha,candidate),'ALREADY_SAVED_READBACK')
        self.assertEqual(remote.writes,3)
        self.assertEqual(t.unpack(remote.read()[0])[0]['last_ts'],1800000360000)
        with self.assertRaises(ValueError):t.deliver(remote,'missing',raw)

    def test_app_installation_scope_accepts_only_shadow_repo(self):
        sink=t.GitHubSink('fixture-only')
        def api(method,path,payload=None):
            if path.startswith('/repos/'):return {'id':t.DEST_ID,'full_name':t.DEST,'private':True,'visibility':'private'}
            return {'total_count':1,'repositories':[{'id':t.DEST_ID,'full_name':t.DEST,'private':True}]}
        with patch.object(sink,'api',side_effect=api):sink.check_scope()

    def test_app_installation_scope_rejects_additional_repo(self):
        sink=t.GitHubSink('fixture-only')
        def api(method,path,payload=None):
            if path.startswith('/repos/'):return {'id':t.DEST_ID,'full_name':t.DEST,'private':True,'visibility':'private'}
            return {'total_count':2,'repositories':[{'id':t.DEST_ID,'full_name':t.DEST,'private':True},{'id':99,'full_name':'other/private','private':True}]}
        with patch.object(sink,'api',side_effect=api):
            with self.assertRaises(ValueError):sink.check_scope()

    def test_fourth_valid_successor_refused(self):
        remote=t.MemorySink();ledger=new_ledger();remote.seed(t.pack(ledger,None))
        for i in range(1,5):
            ts=1800000000000+i*120000
            for b in ledger['books'].values():
                b.update(cycles=i,last_run_ts=ts,_v168_asof=ts,started_ts=1800000120000,_v167_slots=['fixture'])
            ledger['receipts'].append({'asof_ts':ts,'previous_ts':ledger['last_ts']})
            ledger['last_ts']=ts
            candidate=t.pack(ledger,{'asof_ts':ts,'public_commit':str(i)*40,'run_id':i})
            if i==4:
                with self.assertRaises(ValueError):t.deliver(remote,remote.read()[1],candidate)
            else:t.deliver(remote,remote.read()[1],candidate)
        self.assertEqual(remote.writes,3)
