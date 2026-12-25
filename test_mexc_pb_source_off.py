import unittest
from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
from hashlib import sha256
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
    def test_engine_interval_first_seed_unknown_and_no_exact_event(self):
        s=source();first=frame(101,asks=((".5901","8"),))
        apply(s,first);r=s.observe(decision_ms=T+102)
        a=s.price_change_interval(r,"ask",decision_ms=T+103)
        self.assertEqual(a.status,"UNKNOWN_NO_PREVIOUS_ENGINE_FRAME")
        self.assertIsNone(a.lower_engine_cts_ms)
        self.assertEqual(a.upper_engine_cts_ms,T+10)
        self.assertIsNone(a.exact_bbo_event_ms)
        self.assertEqual(a.local_chronology_status,"UNKNOWN_NO_VERIFIED_CLOCK_BOUND")
        self.assertEqual(a.execution,"UNKNOWN")
        self.assertEqual(s.price_change_interval(r,"bid",decision_ms=T+104).status,
            "UNKNOWN_NO_PRICE_CHANGE")
        with self.assertRaises(Hold):s.price_change_interval(r,"other",decision_ms=T+104)

    def test_contiguous_price_interval_prior_frame_and_no_refresh(self):
        s=source();first=frame(101,bids=((".5899","12"),))
        apply(s,first);second=frame(102,104,asks=((".5901","8"),),cts=T+110)
        apply(s,second,T+120);r=s.observe(decision_ms=T+122)
        i=s.price_change_interval(r,"ask",decision_ms=T+123)
        self.assertEqual(i.status,"OBSERVED_ENGINE_INTERVAL_ONLY")
        self.assertEqual((i.lower_engine_cts_ms,i.upper_engine_cts_ms),(T+10,T+110))
        p=i.change.prior_frame
        self.assertEqual((p.generation,p.version,p.cts_ms,p.system_ms,p.receive_ms,p.apply_ms),
            ("first",101,T+10,T+11,T+100,T+101))
        self.assertEqual(p.frame_sha256,sha256(first).hexdigest())
        self.assertEqual(i.change.frame_sha256,sha256(second).hexdigest())
        self.assertIsNone(i.exact_bbo_event_ms)
        # Quantity-only update and then unrelated update do not refresh the
        # old price interval. Current book may be fresh while event is old.
        apply(s,frame(105,asks=((".5901","9"),),cts=T+130),T+140)
        q=s.observe(decision_ms=T+142)
        j=s.price_change_interval(q,"ask",decision_ms=T+143)
        self.assertEqual(j.change,i.change)
        self.assertEqual(j.lower_engine_cts_ms,i.lower_engine_cts_ms)
        apply(s,frame(106,bids=((".5899","13"),),cts=T+2150),T+2160)
        q=s.observe(decision_ms=T+2162)
        j=s.price_change_interval(q,"ask",decision_ms=T+2163)
        self.assertEqual(j.status,"HISTORICAL_ENGINE_INTERVAL_ONLY")
        self.assertEqual(j.change,i.change)
        with self.assertRaises(Hold):s.price_change_interval(r,"ask",decision_ms=T+2163)

    def test_equal_engine_ms_and_gap_do_not_prove_interval(self):
        s=source();apply(s,frame(101))
        apply(s,frame(102,asks=((".5901","8"),)),T+110)
        r=s.observe(decision_ms=T+112)
        i=s.price_change_interval(r,"ask",decision_ms=T+113)
        self.assertEqual(i.status,"UNKNOWN_ENGINE_CLOCK_RESOLUTION")
        self.assertIsNone(i.exact_bbo_event_ms)
        with self.assertRaises(Hold):apply(s,frame(104),T+120)
        with self.assertRaises(Hold):s.price_change_interval(r,"ask",decision_ms=T+122)
        fresh=source("new");apply(fresh,frame(101,asks=((".5901","8"),)),T+130)
        q=fresh.observe(decision_ms=T+132)
        self.assertEqual(fresh.price_change_interval(q,"ask",decision_ms=T+133).status,
            "UNKNOWN_NO_PREVIOUS_ENGINE_FRAME")
        with self.assertRaises(Hold):fresh.price_change_interval(r,"ask",decision_ms=T+133)

    def test_beyond_seed_not_witnessed(self):
        s=source();apply(s,frame(101,asks=((".5904","100"),),bids=((".5898","100"),)))
        r=s.observe(decision_ms=T+102)
        self.assertEqual(len(r.asks),2);self.assertEqual(len(r.bids),2)
if __name__=="__main__":unittest.main(verbosity=2)
