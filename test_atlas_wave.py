import unittest
from types import SimpleNamespace as Bar
import atlas_wave as wave

class WaveTests(unittest.TestCase):
    def test_cooldown(self):
        book = {'_v167_slots':['x'], 'x_unfilled':[dict(symbol='SOL',side=1,placed_ts=100)]}
        self.assertTrue(wave.blocked(book,'SOL',1,21600099))
        self.assertFalse(wave.blocked(book,'SOL',1,21600100))
        self.assertFalse(wave.blocked(book,'SOL',-1,200))
        self.assertFalse(wave.blocked(book,'LTC',1,200))

    def test_retest(self):
        rows = [Bar(ts=i*300000,open=98,low=97,high=100,close=99) for i in range(30)]
        rows[-2] = Bar(ts=28*300000,open=99,low=98,high=104,close=103)
        rows[-1] = Bar(ts=29*300000,open=100,low=99,high=102,close=101)
        self.assertEqual(wave.pattern(rows,300000,1,.1,9000000)[0],100)
        self.assertIsNone(wave.pattern(rows,300000,1,.1,8999999))
        self.assertIsNone(wave.pattern(rows,300000,-1,.1,9000000))
        self.assertGreater(wave.budget(rows,1),0)
        del rows[10]
        self.assertIsNone(wave.budget(rows,1))

    def test_primary_only(self):
        from unittest.mock import patch
        with wave.primary({},True):
            self.assertFalse(wave.active())
        with patch.object(wave,'ENABLED',True):
            with wave.primary({},False):
                self.assertFalse(wave.active())
            with wave.primary({},True):
                self.assertTrue(wave.active())
                c = dict(symbol='S', side=1, entry=100, risk=3, tp=106,
                         target_kind='V1684_CONFIRMED_ZONE', primary_target_origin='NATIVE_BASE',
                         atlas_swing=True, atlas_wave={'level':100})
                self.assertIsNone(wave.veto(c,1))
                for k,v in [('tp',105.99),('atlas_swing',False),('v167_route','MEMORY_RETEST'),
                            ('primary_target_origin','ALTERNATIVE_EXT')]:
                    self.assertTrue(wave.veto(dict(c, **{k:v}),1))
        self.assertFalse(wave.active())

    def test_real_geometry_and_closed_confirmation(self):
        import mexc_multi_scanner as sc
        f = [sc.Bar(i*300000,99.8,100,99.7,99.9,10) for i in range(30)]
        f[-2] = sc.Bar(8400000,99.95,100.2,99.94,100.15,10)
        f[-1] = sc.Bar(8700000,100,100.1,99.98,100.07,10)
        m = [sc.Bar(i*60000,100,100.1,99.98,100+(i-147)*.035,10) for i in range(147,150)]
        base = dict(symbol='SOL_USDT',bid=100.06,ask=100.07,tick=.01,quote_ts=9000000)
        def find():
            return wave.detect(sc,base,{},9000000,m,f,[],sc.instrument_spec('SOL_USDT'),{'state':'TREND','st_side':1,'st_state':'TREND'})
        self.assertEqual([(x['order_type'],x['entry']) for x in find()],[('MARKET',100.07),('LIMIT',100)])
        m[-1] = sc.Bar(149*60000,100.08,100.1,99.98,100.07,10)
        self.assertEqual([x['order_type'] for x in find()],['MARKET'])
        base['quote_ts']-=1
        self.assertEqual(find(),[])

    def test_m1_unbroken_pivot(self):
        rows = [Bar(ts=i*60000,low=99.96,high=100.04) for i in range(15)]
        rows[9].low = 99.93
        self.assertAlmostEqual(wave.nearby_level(rows,1,100,.01,99.8,.1),99.93)
        self.assertIsNone(wave.nearby_level(rows,1,100,.01,99.8,.07))
        rows[14].low = 99.92
        self.assertIsNone(wave.nearby_level(rows,1,100,.01,99.8,.1))

    def test_short_confirmation(self):
        bars = [Bar(ts=i*900000,open=102,low=100,high=103,close=101) for i in range(10)]
        bars[-2] = Bar(ts=7200000,open=101,low=96,high=102,close=97)
        bars[-1] = Bar(ts=8100000,open=100,low=98,high=101,close=99)
        self.assertEqual(wave.pattern(bars,900000,-1,.1,9000000),(100,101))
        self.assertIsNone(wave.pattern(bars,900000,-1,.1,9120000))

    def test_restart_and_active_slots(self):
        import json
        row = dict(symbol='SOL', side=-1, placed_ts=1)
        for key,value in [('a_active',row),('a_history',[row]),('a_unfilled',[row])]:
            book = json.loads(json.dumps({'_v167_slots':['a'],key:value}))
            self.assertTrue(wave.blocked(book,'SOL',-1,100))
            self.assertFalse(wave.blocked(book,'SOL',1,100))
