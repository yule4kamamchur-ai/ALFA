"""Private A/B/C state, synthetic fixtures only."""
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from copy import deepcopy
import mexc_profit_v168 as p
from test_alfa_target10_adaptive import candidate, NOW

class ShadowTest(unittest.TestCase):
    def test_independent_books_and_policy(self):
        import alfa_target10_shadow as s
        ledger=s.new_ledger()
        self.assertEqual(set(ledger['books']),{'A','B','C'})
        for b in ledger['books'].values():
            self.assertEqual(p.account_equity(b),(100.,100.))
            self.assertEqual(p.risk_slots(b,NOW)['free_slots'],2)
        ledger['books']['A']['sentinel']=123
        self.assertNotIn('sentinel',ledger['books']['C'])
        with patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'false'}):
            with s.policy('B'):
                self.assertTrue(p.target10_enabled())
            self.assertFalse(p.target10_enabled())

    def test_private_transaction_and_no_reset(self):
        import alfa_target10_shadow as s
        with TemporaryDirectory() as tmp, patch.dict(os.environ,{'GITHUB_ACTIONS':'false'}):
            root=Path(tmp)/'.alfa-state'; dest=Path(tmp)/'private';dest.mkdir(mode=0o700)
            s.initialize(root,dest)
            with self.assertRaises(FileExistsError):
                s.initialize(root,dest)
            def advance(ledger):
                return {'asof_ts':NOW}
            self.assertEqual(s.transact(root,dest,advance),{'asof_ts':NOW})
            def fail(ledger):
                ledger['books']['A']['example']=False
                raise ValueError('failure')
            with self.assertRaises(ValueError):s.transact(root,dest,fail)
            self.assertEqual(s.transact(root,dest,lambda l:l['books']['A']),{})
            with patch.dict(os.environ,{'GITHUB_ACTIONS':'true'}):
                with self.assertRaises(ValueError):s.transact(root,dest,lambda l:None)

    def test_no_auto_create(self):
        import alfa_target10_shadow as s
        with TemporaryDirectory() as tmp, patch.dict(os.environ,{'GITHUB_ACTIONS':'false'}):
            root=Path(tmp)/'.alfa-state';dest=Path(tmp)/'private';dest.mkdir(mode=0o700)
            with self.assertRaises(FileNotFoundError):
                s.transact(root,dest,lambda l:None)

    def test_two_complete_scans_and_primary_isolation(self):
        import json
        import alfa_target10_shadow as s
        from alfa_runtime import MEMORY
        from test_alfa_runtime import fixture
        with TemporaryDirectory() as tmp, patch.dict(os.environ,{'GITHUB_ACTIONS':'false'}):
            root=Path(tmp)/'.alfa-state';dest=Path(tmp)/'private';dest.mkdir(mode=0o700)
            s.initialize(root,dest)
            first,receipt=s.run_shadow_cycle(root,dest,bootstrap=True,fetcher=fixture)
            self.assertEqual(receipt['status'],'PRIMARY_COMMITTED_PRIVATE_SAVED')
            self.assertEqual(receipt['accounts']['C']['alfa_target10_adaptive']['mode'],'INDEPENDENT_C_BASELINE_COLLECTION')
            self.assertEqual(receipt['accounts']['A']['balance_usdt'],100)
            self.assertEqual(first['main_summary']['initial_deposit'],100)
            raw=(root/'current'/MEMORY).read_text()
            self.assertNotIn(s.VERSION,raw)
            self.assertNotIn('INDEPENDENT_C_BASELINE_COLLECTION',raw)
            second,receipt=s.run_shadow_cycle(root,dest,fetcher=fixture)
            self.assertEqual(receipt['status'],'PRIMARY_COMMITTED_PRIVATE_SAVED')
            ledger=json.loads((dest/s.FILE).read_text())
            self.assertEqual(len(ledger['receipts']),2)
            import gzip,base64
            traces=ledger['receipts'][0]['decision_traces_gzip_b64']
            self.assertEqual(set(traces),{'A','B','C'})
            for value in traces.values():
                private=json.loads(gzip.decompress(base64.b64decode(value)))
                self.assertEqual(private['asof_ts'],first['updated_ts'])
                self.assertIn('raw_candidates',private)
                self.assertIn('targets',private)
            self.assertNotIn('decision_traces_gzip_b64',receipt)
            self.assertEqual(ledger['last_ts'],second['updated_ts'])
            self.assertEqual(first['updated_ts'],ledger['receipts'][1]['previous_ts'])
            for b in ledger['books'].values():self.assertEqual(b['cycles'],2)
            self.assertFalse(p.target10_enabled())
            self.assertIsNone(s.current_policy())

    def test_failed_shadow_keeps_primary_and_private_checkpoint(self):
        import alfa_target10_shadow as s
        from test_alfa_runtime import fixture
        with TemporaryDirectory() as tmp, patch.dict(os.environ,{'GITHUB_ACTIONS':'false'}):
            root=Path(tmp)/'.alfa-state';dest=Path(tmp)/'private';dest.mkdir(mode=0o700)
            s.initialize(root,dest);before=(dest/s.FILE).read_bytes()
            with patch.object(s,'advance_ledger',side_effect=ValueError('simulated')):
                state,receipt=s.run_shadow_cycle(root,dest,bootstrap=True,fetcher=fixture)
            self.assertEqual(receipt['status'],'PRIMARY_COMMITTED_PRIVATE_FAILED')
            self.assertTrue((root/'current').is_symlink())
            self.assertEqual((dest/s.FILE).read_bytes(),before)

    def test_only_explicit_shadow_labels_for_C(self):
        import alfa_target10_adaptive as a
        from test_alfa_target10_adaptive import closed
        c=candidate()
        actual=[closed(c,i) for i in range(32)]
        private=deepcopy(actual)
        for h in private:h[a.COHORT]['source']='SHADOW_BASELINE_ADMISSION'
        self.assertEqual(a.evidence(c,actual,NOW,shadow=True)['n'],0)
        self.assertEqual(a.evidence(c,private,NOW)['n'],0)
        self.assertEqual(a.evidence(c,private,NOW,shadow=True)['n'],32)

    def test_market_and_limit_execution_quantity_and_attribution(self):
        from test_alfa_runtime import TwoRiskSlotsTests
        import mexc_multi_scanner as sc
        import alfa_target10_adaptive as a
        import alfa_target10_shadow as s
        fixture=TwoRiskSlotsTests();fixture.p=p
        outcomes={}
        for order in ('MARKET','LIMIT'):
            for mode in ('A','B','C'):
                b={'_v168_asof':NOW,'_v167_slots':[p.slot(sym) for sym in p.universe.ACTIVE_SYMBOLS]}
                c=fixture.target10_apt();c['order_type']=order
                with patch.dict(os.environ,{'ALFA_PAPER_TARGET10':'false','ALFA_PAPER_TARGET10_ADAPTIVE_OBSERVE':'true','BZU_QUIET_HOURS_ENABLED':'false'}),s.policy(mode):
                    sc._advance_single_slot(p.slot(c['symbol']),'CRYPTO',{'instruments':[c]},b,now_ms=NOW,budget=p.budget(b))
                    active=b[p.slot(c['symbol'])+'_active'];z=active['sizing']
                    self.assertEqual(active['phase'],'OPEN' if order=='MARKET' else 'PENDING_LIMIT')
                    if mode=='A':self.assertEqual(active[a.COHORT]['source'],'SHADOW_BASELINE_ADMISSION')
                    else:self.assertNotIn(a.COHORT,active)
                    self.assertLessEqual(p.reservations(b,NOW)[0],7.5)
                    self.assertEqual(p.risk_slots(b,NOW)['free_slots'],1)
                    result={'reason':'STOP_LOSS' if order=='MARKET' else 'LIMIT_EXPIRED','quality':'OBSERVED_M1','closed_ts':NOW+60000,'exit':c['stop']}
                    with patch.object(sc,'advance',return_value=result),patch.object(sc,'funding_accrual',return_value=(0.,p.GOOD_FUND)):
                        sc._advance_single_slot(p.slot(c['symbol']),'CRYPTO',{'instruments':[{'symbol':c['symbol']}]},b,now_ms=NOW+60000,advance_only=True)
                    self.assertFalse(p.positions(b))
                    outcomes[order,mode]=(z['contracts'],p.account_equity(b)[0])
            self.assertEqual(outcomes[order,'A'],outcomes[order,'C'])
            self.assertGreater(outcomes[order,'B'][0],outcomes[order,'A'][0])
        self.assertLess(outcomes['MARKET','B'][1],outcomes['MARKET','A'][1])

    def test_truncated_book_is_not_bootstrapped(self):
        import alfa_target10_shadow as s
        data=s.new_ledger()
        data['last_ts']=NOW
        data['receipts']=[{'asof_ts':NOW,'previous_ts':None}]
        with self.assertRaisesRegex(ValueError,'missing or inconsistent'):
            s._validate(data)
