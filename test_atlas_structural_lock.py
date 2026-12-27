import unittest
from unittest.mock import patch

import atlas_structural_lock as lock


class StructuralLockTests(unittest.TestCase):
    end = 90000000

    def setUp(self):
        self.position = dict(side=1, entry=100., risk=10., initial_stop=90.,
                             tp=125., phase='OPEN', v171_runner=True,
                             be_armed=True, opened_ts=45000000, tick=.1,
                             tp1_enabled=False, symbol='TEST_USDT')
        self.item = dict(symbol='TEST_USDT', candles_5m=self.bars(300))

    def bars(self, seconds, side=1):
        bars = []
        for i in range(15):
            low = 106 if i == 12 else 108
            bar = dict(t=self.end // 1000 - (15-i)*seconds,
                       o=109, h=110, l=low, c=109)
            if side < 0:
                bar.update(h=200-low, l=90, c=91, o=91)
            bars.append(bar)
        return bars

    def run_lock(self, stop=101., peak=1.2, price=109.):
        return lock.protect(self.position, self.item, stop, peak, price, self.end, .1)

    def test_off_and_no_retrofit(self):
        lock.enroll(self.position)
        self.assertNotIn(lock.KEY, self.position)
        with patch.object(lock, 'ENABLED', True):
            self.assertEqual(self.run_lock(), 101.)
            lock.enroll(self.position)
        self.assertEqual(self.run_lock(), 101.)
        self.assertNotIn('atlas_lock_decision', self.position)

    @patch.object(lock, 'ENABLED', True)
    def test_confirmed_stop_and_prefix(self):
        lock.enroll(self.position)
        baseline = self.run_lock()
        self.assertEqual(baseline, 105.4)
        self.assertEqual(self.position['stop_effective_ts'], self.end)
        self.assertEqual((self.position['initial_stop'], self.position['tp']), (90., 125.))
        self.item['candles_5m'].append(dict(t=self.end//1000, l=80, h=120, c=109, o=108))
        self.assertEqual(self.run_lock(), baseline)
        self.assertEqual(self.run_lock(stop=106.), 106.)

    @patch.object(lock, 'ENABLED', True)
    def test_short_m15(self):
        self.position.update(side=-1, tp=75, initial_stop=110.)
        self.item = dict(symbol='TEST_USDT', candles_15m=self.bars(900, -1))
        lock.enroll(self.position)
        self.assertEqual(self.run_lock(99., 1.1, 91.), 94.6)
        self.assertEqual(self.run_lock(94., 1.1, 91.), 94.)

    @patch.object(lock, 'ENABLED', True)
    def test_fallbacks(self):
        lock.enroll(self.position)
        self.assertEqual(self.run_lock(peak=.99), 101.)
        self.assertEqual(self.run_lock(price=105), 101.)
        for key, value in [('data_gap', True), ('be_armed', False),
                           ('opened_ts', self.end-300000), ('phase','PENDING_LIMIT')]:
            with patch.dict(self.position, {key:value}):
                self.assertEqual(self.run_lock(), 101.)
        for rows in [self.bars(300)[:-1], self.bars(300)[1:], [None],
                     self.bars(300)+[self.bars(300)[-1]]]:
            self.item['candles_5m'] = rows
            self.assertEqual(self.run_lock(), 101.)
        self.assertNotIn('atlas_lock_decision', self.position)

    @patch.object(lock, 'ENABLED', True)
    def test_nearest_and_monotonic(self):
        lock.enroll(self.position)
        self.item['candles_15m'] = self.bars(900)
        self.item['candles_15m'][12]['l'] = 107
        for i in range(100):
            stop = 101+i/10
            self.assertGreaterEqual(self.run_lock(stop), stop)
        self.assertEqual(self.position['atlas_lock_decision']['minutes'], 15)
