import unittest
from copy import deepcopy
from unittest.mock import patch
from ops import alfa_shadow_transport as t
from alfa_target10_shadow import new_ledger, bind_receipt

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
            source={'asof_ts':ts,'public_commit':str(i)*40,'public_parent':str(i-1)*40,'run_id':i}
            bind_receipt(ledger,source)
            candidate=t.pack(ledger,source)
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
            source={'asof_ts':ts,'public_commit':str(i)*40,'public_parent':str(i-1)*40,'run_id':i}
            bind_receipt(ledger,source)
            candidate=t.pack(ledger,source)
            if i==4:
                with self.assertRaises(ValueError):t.deliver(remote,remote.read()[1],candidate)
            else:t.deliver(remote,remote.read()[1],candidate)
        self.assertEqual(remote.writes,3)

    def test_rotation_keeps_books_and_immutable_rows(self):
        import alfa_target10_shadow as s
        ledger=new_ledger()
        for i in range(1,22):
            ts=1800000000000+i*120000
            for b in ledger['books'].values():
                b.update(cycles=i,last_run_ts=ts,_v168_asof=ts,started_ts=1800000120000,_v167_slots=['fixture'])
            ledger['receipts'].append({'asof_ts':ts,'previous_ts':ledger['last_ts']})
            ledger['last_ts']=ts
        ledger['books']['A']['_v1716_archive_staging']={'history':[{'event':'immutable'}]}
        original=deepcopy(ledger)
        files={}
        def save(ref,blob):files.setdefault(ref['file'],blob)
        s.rotate_receipts(ledger,save)
        self.assertEqual(len(ledger['receipts']),1)
        self.assertEqual(len(ledger['archives']),1)
        ref=ledger['archives'][0]
        archive=s.decode_archive(ref,files[ref['file']])
        self.assertEqual(archive['receipts'],original['receipts'][:20])
        self.assertEqual(archive['staged']['A'],{'history':[{'event':'immutable'}]})
        self.assertEqual(ledger['books']['B'],original['books']['B'])
        self.assertEqual(ledger['books']['C'],original['books']['C'])
        self.assertNotIn('_v1716_archive_staging',ledger['books']['A'])
        s._validate(ledger)
        with self.assertRaises(ValueError):s.decode_archive(ref,files[ref['file']][:-1])
        raw=t.pack(ledger,{'asof_ts':ledger['last_ts'],'public_commit':'a'*40,'run_id':1})
        self.assertEqual(t.unpack(raw)[0],ledger)

    def test_failed_archive_write_never_removes_rows(self):
        import alfa_target10_shadow as s
        ledger=new_ledger()
        for i in range(1,21):
            ts=i*120000
            for b in ledger['books'].values():
                b.update(cycles=i,last_run_ts=ts,_v168_asof=ts,started_ts=120000,_v167_slots=['fixture'])
            ledger['receipts'].append({'asof_ts':ts,'previous_ts':ledger['last_ts']})
            ledger['last_ts']=ts
        ledger['books']['A']['_v1716_archive_staging']={'history':[1,2]}
        original=deepcopy(ledger)
        def fail(*args):raise OSError('injected')
        with self.assertRaises(OSError):s.rotate_receipts(ledger,fail)
        self.assertEqual(ledger,original)

    def test_rotated_successor_requires_same_history_and_source(self):
        import alfa_target10_shadow as s
        remote=t.MemorySink();ledger=new_ledger()
        for i in range(1,21):
            ts=i*120000
            for b in ledger['books'].values():
                b.update(cycles=i,last_run_ts=ts,_v168_asof=ts,started_ts=120000,_v167_slots=['fixture'])
            ledger['receipts'].append({'asof_ts':ts,'previous_ts':ledger['last_ts']})
            ledger['last_ts']=ts
            source={'asof_ts':ts,'public_commit':f'{i:040x}','public_parent':f'{i-1:040x}','run_id':i}
            # Legacy first 3 receipts are explicitly unbound; leave intact.
            if i>3:s.bind_receipt(ledger,source)
            if i==19:remote.seed(t.pack(ledger,source))
        previous,sha=remote.read()
        files={}
        s.rotate_receipts(ledger,lambda ref,blob: files.setdefault(ref['file'],blob))
        new=t.pack(ledger,source)
        with patch.object(t,'PILOT_LIMIT',21):
            with self.assertRaises(ValueError):t.deliver(remote,sha,new,{})
            self.assertEqual(remote.read()[0],previous)
            self.assertEqual(t.deliver(remote,sha,new,files),'SAVED_READBACK')
            self.assertEqual(t.deliver(remote,sha,new,files),'ALREADY_SAVED_READBACK')
        ref=ledger['archives'][0]
        archived=s.decode_archive(ref,remote.archive_read(ref))
        self.assertTrue(all('source' not in r for r in archived['receipts'][:3]))
        self.assertEqual(archived['receipts'][-1]['source'],source)
        self.assertEqual(remote.writes,1)

    def test_successor_source_gap_and_unbound_rejected(self):
        remote=t.MemorySink();ledger=new_ledger()
        for i in range(1,3):
            ts=i*120000
            for b in ledger['books'].values():
                b.update(cycles=i,last_run_ts=ts,_v168_asof=ts,started_ts=120000,_v167_slots=['fixture'])
            ledger['receipts'].append({'asof_ts':ts,'previous_ts':ledger['last_ts']})
            ledger['last_ts']=ts
            source={'asof_ts':ts,'public_commit':str(i)*40,'public_parent':'0'*40,'run_id':i}
            if i==1:
                bind_receipt(ledger,source);remote.seed(t.pack(ledger,source))
        _,sha=remote.read()
        with self.assertRaisesRegex(ValueError,'missing binding'):t.deliver(remote,sha,t.pack(ledger,{**source,'public_parent':'1'*40}))
        bind_receipt(ledger,source)
        with self.assertRaises(ValueError):t.deliver(remote,sha,t.pack(ledger,source))
        self.assertEqual(remote.writes,0)

    def test_local_transaction_rotation_and_archive_integrity_hold(self):
        import os
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import alfa_target10_shadow as s
        with TemporaryDirectory() as tmp, patch.dict(os.environ,{'GITHUB_ACTIONS':'false'}):
            root=Path(tmp)/'.alfa-state';dest=Path(tmp)/'private';dest.mkdir(mode=0o700)
            s.initialize(root,dest)
            def advance(l):
                i=s.archive_count(l)+1;ts=i*120000
                for b in l['books'].values():
                    b.update(cycles=i,last_run_ts=ts,_v168_asof=ts,started_ts=120000,_v167_slots=['fixture'])
                l['receipts'].append({'asof_ts':ts,'previous_ts':l['last_ts']})
                l['last_ts']=ts
            for _ in range(21):s.transact(root,dest,advance)
            import json
            ledger=json.loads((dest/s.FILE).read_bytes())
            self.assertEqual(s.archive_count(ledger),21)
            self.assertEqual(len(ledger['receipts']),1)
            ref=ledger['archives'][0];path=dest/ref['file']
            self.assertEqual(len(s.decode_archive(ref,path.read_bytes())['receipts']),20)
            before=(dest/s.FILE).read_bytes()
            path.write_bytes(b'corrupt')
            with self.assertRaises(ValueError):s.transact(root,dest,advance)
            self.assertEqual((dest/s.FILE).read_bytes(),before)

    def test_two_rotations_and_archive_failure_then_retry(self):
        import alfa_target10_shadow as s
        class Sink(t.MemorySink):
            fail_archive=False
            lose_ack=False
            def archive_write(self,ref,blob):
                if self.fail_archive:raise OSError('archive unavailable')
                super().archive_write(ref,blob)
            def write(self,prior,blob):
                super().write(prior,blob)
                if self.lose_ack:raise OSError('ack lost')
        sink=Sink();sink.seed(t.pack(new_ledger(),None))
        expected=[]
        with patch.object(t,'PILOT_LIMIT',50):
            for i in range(1,42):
                old,sha=sink.read();ledger,_=t.unpack(old);ts=i*120000
                for book in ledger['books'].values():
                    book.update(cycles=i,last_run_ts=ts,_v168_asof=ts,started_ts=120000,_v167_slots=['fixture'], balance=100+i/100)
                ledger['receipts'].append({'asof_ts':ts,'previous_ts':ledger['last_ts']})
                ledger['last_ts']=ts
                source={'asof_ts':ts,'public_commit':f'{i:040x}','public_parent':f'{i-1:040x}','run_id':i}
                s.bind_receipt(ledger,source);expected.append(deepcopy(ledger['receipts'][-1]))
                files={};s.rotate_receipts(ledger,lambda ref,blob:files.setdefault(ref['file'],blob))
                raw=t.pack(ledger,source)
                if i in (20,40):
                    sink.fail_archive=True
                    with self.assertRaises(OSError):t.deliver(sink,sha,raw,files)
                    self.assertEqual(sink.read()[0],old)
                    sink.fail_archive=False;sink.lose_ack=True
                self.assertIn(t.deliver(sink,sha,raw,files),('SAVED_READBACK','ALREADY_SAVED_READBACK'))
                sink.lose_ack=False
        ledger,_=t.unpack(sink.read()[0])
        self.assertEqual(s.archive_count(ledger),41)
        self.assertEqual(len(ledger['archives']),2)
        actual=[]
        for ref in ledger['archives']:actual.extend(s.decode_archive(ref,sink.archive_read(ref))['receipts'])
        self.assertEqual(actual+ledger['receipts'],expected)
        self.assertEqual([book['balance'] for book in ledger['books'].values()],[100.41]*3)
        self.assertEqual(sink.writes,41)
