import copy
import unittest
import alfa_capital_adjustment400 as a
import mexc_profit_v168 as p
import alfa_evaluation_epoch as e

class Capital400(unittest.TestCase):
    def book(self):
        b={'_v167_slots':['v168_bnb_usdt'], 'v168_bnb_usdt_active':{'phase':'OPEN','pnl_usd':2.0}, 
           'v168_bnb_usdt_history':[{'net_usd':3.}], 'v172_capital':{'starting_balance_usdt':500.,'pre_upgrade_realised_usdt':0.,'effective_ts':a.SESSION_TS},
           'peak':527.8,'mdd':25.39,e.KEY:{'id':a.EPOCH_ID,'peak_usdt':527.8}}
        return b

    def test_one_time_cash_only(self):
        b=self.book(); old=copy.deepcopy(b)
        self.assertFalse(a.apply(b,503.,505.,233.5,1800000000000))
        self.assertEqual(b,old)
        with a.scope('a'*40,1):
            self.assertTrue(a.apply(b,503.,505.,233.5,1800000000000))
            self.assertEqual(p.account_equity(b),(400.,402.))
            self.assertAlmostEqual(b['peak'],424.8)
            self.assertAlmostEqual(b[e.KEY]['peak_usdt'],424.8)
            self.assertEqual(b['mdd'],old['mdd'])
            self.assertEqual(b['v172_capital'],old['v172_capital'])
            self.assertEqual(b['v168_bnb_usdt_active'],old['v168_bnb_usdt_active'])
            self.assertEqual(b['v168_bnb_usdt_history'],old['v168_bnb_usdt_history'])
            again=copy.deepcopy(b)
            self.assertFalse(a.apply(b,400.,402.,233.5,1800000120000))
            self.assertEqual(b,again)
        b['v168_bnb_usdt_history'].append({'net_usd':-5.})
        self.assertEqual(p.account_equity(b),(395.,397.))
    def test_no_wrong_epoch_or_overcollateral_or_increase(self):
        for balance,equity,margin,epoch in [(503,505,401,a.EPOCH_ID),(399,401,100,a.EPOCH_ID),(503,505,100,'wrong')]:
            b=self.book();b[e.KEY]['id']=epoch; before=copy.deepcopy(b)
            with a.scope('a'*40,1):
                self.assertFalse(a.apply(b,balance,equity,margin,1800000000000))
            self.assertEqual(b,before)
    def test_invalid_receipt_rejected(self):
        b=self.book()
        with a.scope('a'*40,1):a.apply(b,503.,505.,233.5,1800000000000)
        b[a.KEY]['adjustment_usdt']=-104.
        with self.assertRaises(ValueError):a.offset(b)
