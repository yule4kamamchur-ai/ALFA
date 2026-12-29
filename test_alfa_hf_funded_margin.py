import os
import sys
import types
import unittest
from unittest.mock import patch
import alfa_hf_funded_margin as m


class FundedMarginTests(unittest.TestCase):
    def setUp(self):
        self.c={"primary_target_origin":"NATIVE_DETECTOR"}
        self.hf=types.ModuleType("alfa_high_freq_paper")
        self.hf.registered=lambda c: c is self.c
        self.hf.reason=lambda c,**kw: None if c is self.c else "bad"
        self.hf.geometry_ok=lambda c: c is self.c
        self.clean=types.ModuleType("alfa_clean_profile")
        self.clean.economics_v2=lambda: True
        self.clean.structural_scope=lambda c: c is self.c
        patcher=patch.dict(sys.modules,{"alfa_high_freq_paper":self.hf,"alfa_clean_profile":self.clean})
        patcher.start();self.addCleanup(patcher.stop)
        self.args=dict(clean=True,primary_adaptive=True,research=False,available=492.23)
        self.w={m.KEY:m.VERSION,"funded_economics_policy":m.CLEAN_ECONOMICS}
        self.ad=dict(funded=492.23,used_margin=100.,available=392.23,allocation=392.23)

    def test_default_off_and_exact_scope(self):
        with patch.dict(os.environ,{m.FLAG:"false"}):
            self.assertEqual(m.ceiling(self.c,**self.args),(100.,None))
        with patch.dict(os.environ,{m.FLAG:"true"}):
            self.assertEqual(m.ceiling(self.c,**self.args),(492.23,m.VERSION))
            self.assertEqual(m.ceiling(dict(self.c),**self.args),(100.,None))
            for k,v in (("clean",False),("primary_adaptive",False),("research",True)):
                self.assertEqual(m.ceiling(self.c,**{**self.args,k:v}),(100.,None))
            self.assertEqual(m.ceiling(self.c,**{**self.args,"available":30.}),(30.,m.VERSION))
            self.assertEqual(m.ceiling(self.c,**{**self.args,"available":0.}),(0.,m.VERSION))

    def test_historical_off_and_on_old_and_new(self):
        for flag in ("false","true"):
            with patch.dict(os.environ,{m.FLAG:flag}):
                self.assertEqual(m.retained_ceiling({},dict(self.c),{},v2_receipt=False),100.)
                self.assertEqual(m.retained_ceiling(self.w,self.c,self.ad,v2_receipt=True),392.23)
                self.assertRaises(ValueError,m.retained_ceiling,self.w,self.c,self.ad,v2_receipt=False)

    def test_historical_tamper_and_scope(self):
        bad_ad=[dict(self.ad,used_margin=101.),
                dict(self.ad,available=493.),
                dict(self.ad,allocation=100.),
                dict(self.ad,allocation=True),
                dict(self.ad,funded=float("nan")),
                dict(self.ad,used_margin=600.)]
        for x in bad_ad:
            self.assertRaises(ValueError,m.retained_ceiling,self.w,self.c,x,v2_receipt=True)
        for w in ({**self.w,m.KEY:"other"},
                  {**self.w,"funded_economics_policy":"other"}):
            self.assertRaises(ValueError,m.retained_ceiling,w,self.c,self.ad,v2_receipt=True)
        self.assertRaises(ValueError,m.retained_ceiling,self.w,dict(self.c),self.ad,v2_receipt=True)
        for value in (True,-1,float("inf"),float("nan"),None,"500"):
            self.assertRaises(ValueError,m.ceiling,self.c,**{**self.args,"available":value})

    def test_actual_authority_and_origin_never_from_marker(self):
        with patch.dict(os.environ,{m.FLAG:"true"}):
            before=dict(self.c)
            for o in (None,"ALTERNATIVE_EXT","SYNTHETIC"):
                self.c["primary_target_origin"]=o
                self.assertEqual(m.ceiling(self.c,**self.args),(100.,None))
            self.c.update(before)
            self.hf.registered=lambda c:False
            self.assertEqual(m.ceiling(self.c,**self.args),(100.,None))
            self.assertEqual(self.c,before)


if __name__=="__main__":unittest.main()
