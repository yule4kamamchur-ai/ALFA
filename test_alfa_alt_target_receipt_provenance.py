import copy,unittest
from types import SimpleNamespace
import alfa_market_receipt_provenance as market
import alfa_candidate_receipts_v2 as cv
import alfa_alt_target_receipt_provenance as alt
BASE=1798100000000
BUILD="a"*40
SYM="LINK_USDT"
class Clock:
 def __init__(self):self.n=0
 def __call__(self):self.n+=1;return [BASE+self.n,1000000+self.n]
def setup():
 clock=Clock()
 bars=[SimpleNamespace(ts=(BASE//300000-20+i)*300000,open=10.,high=12.,low=9.,close=11.,volume=1.) for i in range(15)]
 c=dict(symbol=SYM,signal_event_key="LINK_USDT:1:EVENT:7",signal_id="raw7",v167_route="SMC_ORDER_BLOCK",model_schema="m",side=1,order_type="LIMIT",entry=10.,stop=9.,tp=12.,risk=1.,tick=.01,target_kind="V1684_CONFIRMED_ZONE",primary_target_origin="ALTERNATIVE_BASE",signal_known_ts=BASE-100,quote_ts=BASE-200)
 c["primary_target_frozen"]=[c[k] for k in ("symbol","signal_event_key","signal_id","side","entry","stop","tp","order_type")]
 return clock,bars,c
def capture(drop=False,zone=False,wrapper=False):
 clock,bars,c=setup();baseline=copy.deepcopy(c)
 with market.capture(BUILD,1,clock=clock) as obs,cv.capture():
  obs.selection={};bid="b"*64;obs.batches[bid]={"receive":clock()};ids=[]
  for b in bars:
   rid=obs._add(SYM,"Min5",b,dict(batch_id=bid,child_ids=[],known=clock()))
   obs.selection[(SYM,"Min5",b.ts,market.sha(market.bar_tuple(b)))]=rid;ids.append(rid)
  alt.raw_signal(1,c,SYM)
  raw=(2.,300000,True);merged=dict(distance=2.,strength=300000,touches=1,untouched=True)
  if zone:
   z=dict(kind="ORDER_BLOCK",side=-1,low=12.,high=12.2,known=bars[-1].ts+300000,step=300000,touches=0,atr=1.)
   alt.zone(SYM,z,bars);alt.zone_level(c,raw,z)
  else:alt.pivot(c,raw,300000,12.,bars[-1].ts+300000,bars)
  alt.representative(merged,raw);alt.target_level(c,merged)
  cv.target(c,BASE,1)
  audit=SimpleNamespace(now=BASE,targets=[(1,c,{})],private=[])
  market.target(audit,c);alt.target(audit,c)
  alt.features(c,bars,1.,dict(version="ATR_ER_V1685",stop_atr=1.,target_atr=2.,er=.6,barriers=1))
  c["alpha_execution_reason"]=alt.REASON;alt.rejection(c)
  del c["alpha_execution_reason"]
  bar_receipts={"records":dict(obs.records),"capture_finished":clock()}
  if drop:del bar_receipts["records"][ids[0]]
  if wrapper:
   obs.seal=lambda feed,state:bar_receipts
   result=market.PrivateStageWitness(obs).annotate([],{});return result,c,baseline
  side=alt.seal(obs,bar_receipts);return side,c,baseline
class ALTSource(unittest.TestCase):
 def test_actual_native_hook_order_and_immutable_candidate(self):
  for zone in (False,True):
   side,c,old=capture(zone=zone);self.assertEqual(c,old)
   row=next(iter(side["targets"].values()))
   self.assertEqual(row["status"],"OBSERVED_SOURCE_FIELDS_ONLY")
   self.assertEqual(row["target_source"]["source_kind"],"OPPOSING_ZONE" if zone else "CONFIRMED_SWING")
   self.assertEqual(row["target_source"]["native_level"],12)
   self.assertEqual(row["native_rounded_tp"],12)
   self.assertIsNotNone(row["variant_id"])
   self.assertLess(row["raw_signal"]["signal_known_ts"],row["raw_signal"]["actual_raw_observed"][0])
   self.assertLessEqual(row["target_source"]["input_decode_receipt_clock"][0],row["target_source"]["input_known_clock"][0])
   self.assertLessEqual(row["features"]["computed"][0],row["rejection"]["actual_observed"][0])
 def test_unretained_source_receipt_unknown(self):
  side,_,_=capture(drop=True);row=next(iter(side["targets"].values()))
  self.assertEqual(row["status"],"UNKNOWN");self.assertIsNone(row["target_source"]);self.assertIsNone(row["features"])
 def test_native_outputs_same_when_observer_off(self):
  import mexc_potential_v1684 as native_pot,mexc_smc_v1686 as native_smc
  clock,bars,c=setup();c["target_kind"]="SMC_PLACEHOLDER";bars[7].high=13.
  series=[[],bars,[],[],[]]
  expected=(native_pot.zones(c,series,BASE),native_pot.levels(c,series,BASE),
            native_pot.features(c,series,BASE),native_smc.structure_map(series,BASE,.01,symbol=SYM))
  self.assertTrue(expected[0]);self.assertTrue(expected[1])
  with market.capture(BUILD,1,clock=clock):
   actual=(native_pot.zones(c,series,BASE),native_pot.levels(c,series,BASE),
           native_pot.features(c,series,BASE),native_smc.structure_map(series,BASE,.01,symbol=SYM))
   self.assertEqual(expected,actual)
 def test_native_level_hook_preserves_actual_representative(self):
  import mexc_potential_v1684 as native_pot
  clock,bars,c=setup();bars[7].high=13.;c["target_kind"]="SMC_PLACEHOLDER"
  series=[[],bars,[],[],[]]
  old=native_pot.levels(c,series,BASE)
  with market.capture(BUILD,1,clock=clock) as obs,cv.capture():
   obs.selection={};bid="b"*64;obs.batches[bid]={"receive":clock()}
   for b in bars:
    rid=obs._add(SYM,"Min5",b,dict(batch_id=bid,child_ids=[],known=clock()))
    obs.selection[(SYM,"Min5",b.ts,market.sha(market.bar_tuple(b)))]=rid
   new=native_pot.levels(c,series,BASE)
   self.assertEqual(new,old);self.assertTrue(new)
   chosen=next(x for x in new if x["tp"]==13.)
   chosen["primary_target_origin"]="ALTERNATIVE_EXT"
   chosen["primary_target_frozen"]=[chosen[k] for k in ("symbol","signal_event_key","signal_id","side","entry","stop","tp","order_type")]
   alt.raw_signal(1,c,SYM);cv.target(chosen,BASE,1)
   audit=SimpleNamespace(now=BASE,targets=[(1,chosen,{})],private=[])
   market.target(audit,chosen);alt.target(audit,chosen)
   native_pot.features(chosen,series,BASE)
   chosen["alpha_execution_reason"]=alt.REASON;alt.rejection(chosen)
   side=alt.seal(obs,{"records":dict(obs.records),"capture_finished":clock()})
   row=next(iter(side["targets"].values()))
   self.assertEqual(row["target_source"]["source_kind"],"CONFIRMED_SWING")
   self.assertEqual(row["target_source"]["native_level"],13.)
   self.assertEqual(row["status"],"OBSERVED_SOURCE_FIELDS_ONLY")
 def test_private_witness_adds_sibling_only_for_existing_evidence(self):
  result,c,old=capture(wrapper=True)
  self.assertEqual(c,old);self.assertIn("bar_receipts_v1",result)
  self.assertEqual(next(iter(result["alt_target_receipts_v1"]["targets"].values()))["status"],"OBSERVED_SOURCE_FIELDS_ONLY")
  no=SimpleNamespace(seal=lambda feed,state:None)
  self.assertEqual(market.PrivateStageWitness(no).annotate([],{}),{"bar_receipts_v1":None})
