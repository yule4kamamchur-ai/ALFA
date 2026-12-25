import unittest
from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
from ops.alfa_mexc_pb_depth_off import Hold
from ops.alfa_mexc_pb_source_off import Source

T=1798191864000
def var(v):
    out=bytearray()
    while v>127:out.append((v&127)|128);v>>=7
    out.append(v);return bytes(out)
def field(n,x):
    if type(x) is int:return var(n<<3)+var(x)
    if type(x) is str:x=x.encode()
    return var((n<<3)|2)+var(len(x))+x
def level(p,q):
    return field(1,p)+field(2,q)+field(3,int(Decimal(q)>0))
def frame(begin,end=None,bids=(),asks=(),cts=T+10,system=None):
    end=begin if end is None else end
    p=b"".join(field(1,level(*a)) for a in asks)+b"".join(field(2,level(*b)) for b in bids)
    p+=field(3,begin)+field(4,end)+field(6,cts)
    return field(1,"SUI_USDT")+field(2,"push.depth")+field(3,cts+1 if system is None else system)+field(2016,p)
def source(g="first",step="1"):
    return Source(symbol="SUI_USDT",generation=g,tick=".0001",
      contract_size="1",volume_step=step,spec_source="fixture-native-spec-sha",
      seed_payload={"success":True,"code":0,"data":{"symbol":"SUI_USDT","version":100,
       "timestamp":T-5,"bids":[[".5900","20",1],[".5899","10",1]],
       "asks":[[".5902","15",1],[".5903","10",1]]}},seed_receive_ms=T)
def apply(s,f,receive=T+100,applied=None):
    s.apply_frame(f,receive_ms=receive,apply_ms=receive+1 if applied is None else applied)
class Tests(unittest.TestCase):
    def test_seed_no_engine_or_change(self):
        with self.assertRaises(Hold):source().observe(decision_ms=T)
    def test_contiguous_unchanged(self):
        s=source();apply(s,frame(101,bids=((".5899","12"),)))
        r=s.observe(decision_ms=T+102)
        self.assertEqual((r.version,r.age_ms,r.bid_change,r.ask_change,r.execution),(101,92,None,None,"UNKNOWN"))
        self.assertEqual(r.bids[0],(Decimal(".5900"),Decimal(20)))
        with self.assertRaises(FrozenInstanceError):r.version=3
    def test_qty_only_then_price_change_and_unchanged(self):
        s=source();apply(s,frame(101,bids=((".5900","21"),)))
        a=s.observe(decision_ms=T+102)
        self.assertEqual(a.bid_change.current,(Decimal(".5900"),Decimal(21)))
        self.assertIsNone(a.bid_price_change)
        apply(s,frame(102,104,bids=((".5901","7"),),cts=T+110),T+120)
        b=s.observe(decision_ms=T+122)
        self.assertEqual((b.bid_price_change.begin,b.bid_price_change.end),(102,104))
        self.assertEqual(b.bid_price_change.timing,"CONTIGUOUS_FRAME_BOUND_NOT_PER_LEVEL")
        apply(s,frame(105,asks=((".5903","12"),),cts=T+130),T+140)
        c=s.observe(decision_ms=T+142)
        self.assertEqual(c.bid_price_change.observed_cts_ms,T+110)
        self.assertEqual(c.bid_change,b.bid_change)
        self.assertIsNone(c.ask_change)
        with self.assertRaises(Hold):s.require_current(b,decision_ms=T+142)
        self.assertIs(s.require_current(c,decision_ms=T+143),c)
    def test_quantity_after_price_preserves_price_clock(self):
        s=source();apply(s,frame(101,asks=((".5901","8"),)))
        a=s.observe(decision_ms=T+102)
        apply(s,frame(102,asks=((".5901","9"),),cts=T+110),T+120)
        b=s.observe(decision_ms=T+122)
        self.assertEqual(b.ask_price_change,a.ask_price_change)
        self.assertNotEqual(b.ask_change,a.ask_change)
    def test_gap_latch_reconnect(self):
        s=source();apply(s,frame(101,bids=((".5900","21"),)))
        r=s.observe(decision_ms=T+102)
        with self.assertRaises(Hold):apply(s,frame(103),T+120)
        with self.assertRaises(Hold):apply(s,frame(102),T+130)
        with self.assertRaises(Hold):s.require_current(r,decision_ms=T+130)
        new=source("second")
        with self.assertRaises(Hold):new.observe(decision_ms=T+100)
        apply(new,frame(101),T+130);b=new.observe(decision_ms=T+132)
        self.assertIsNone(b.bid_change)
        with self.assertRaises(Hold):new.require_current(r,decision_ms=T+132)
    def test_explicit_disconnect(self):
        s=source();apply(s,frame(101));r=s.observe(decision_ms=T+102)
        s.invalidate()
        with self.assertRaises(Hold):s.require_current(r,decision_ms=T+103)
    def test_units(self):
        s=source()
        with self.assertRaises(Hold):apply(s,frame(101,bids=((".5900","20.1"),)))
        s=source()
        with self.assertRaises(Hold):apply(s,frame(101,bids=((".59001","20"),)))
    def test_timestamps_stale_no_rewrite(self):
        s=source();apply(s,frame(101))
        r=s.observe(decision_ms=T+2010)
        self.assertEqual(r.age_ms,2000)
        with self.assertRaises(Hold):s.require_current(r,decision_ms=T+2011)
        with self.assertRaises(Hold):s.require_current(replace(r),decision_ms=T+2010)
        with self.assertRaises(Hold):s.observe(decision_ms=T+2011)
        with self.assertRaises(Hold):s.observe(decision_ms=T+2010)
        with self.assertRaises(Hold):s.require_current(r,decision_ms=T+2010)
    def test_apply_and_system_regression(self):
        s=source()
        with self.assertRaises(Hold):apply(s,frame(101),applied=T+99)
        s=source();apply(s,frame(101,system=T+90))
        with self.assertRaises(Hold):apply(s,frame(102,cts=T+11,system=T+80),T+110)
    def test_beyond_seed_not_witnessed(self):
        s=source();apply(s,frame(101,asks=((".5904","100"),),bids=((".5898","100"),)))
        r=s.observe(decision_ms=T+102)
        self.assertEqual(len(r.asks),2);self.assertEqual(len(r.bids),2)
if __name__=="__main__":unittest.main(verbosity=2)
