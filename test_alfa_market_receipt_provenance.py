"""Scoped offline receipt-clock tests; no network/runner/credentials."""
import copy
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import alfa_market_receipt_provenance as m
import alfa_alt_trend_research as alt
import mexc_multi_scanner as sc

CUT = 1798104600000
BUILD = "a"*40
RUN = 123
SYM = "SOL_USDT"

class Clock:
    def __init__(self):self.wall = CUT + 2000; self.mono = 1000000
    def __call__(self):
        self.wall += 1; self.mono += 1000000
        return self.wall,self.mono

def row(ts,i=0):
    o=10+i/100
    return sc.Bar(ts,o,o+1,o-.5,o+.2,2.)

def payload(rows):
    return dict(success=True,code=0,data=dict(time=[b.ts//1000 for b in rows],
        open=[b.open for b in rows],high=[b.high for b in rows],
        low=[b.low for b in rows],close=[b.close for b in rows],vol=[b.volume for b in rows]))

def pack(rows):
    return [dict(t=b.ts//1000,o=b.open,h=b.high,l=b.low,c=b.close,v=b.volume) for b in rows]

def state(data):
    return dict(updated_ts=CUT,health=dict(run_id=str(RUN),run_attempt="1"),
        alfa_runtime=dict(mode="PAPER",project="ALFA"),
        instruments=[dict(symbol=SYM,_potential_series={k:pack(v) for k,v in data.items()})])

class ReceiptTests(unittest.TestCase):
    def test_worker_refresh_same_value_uses_actual_latest_and_derived(self):
        source=[row(CUT-60000*i,i) for i in range(5,0,-1)]
        response=payload(source); calls=[]
        def fetch(url):calls.append(url);return copy.deepcopy(response)
        with m.capture(BUILD,RUN,clock=Clock()) as obs:
            # ContextVar is not inherited by worker: explicit provenance is required.
            with ThreadPoolExecutor(max_workers=1) as pool:
                a=pool.submit(sc.fetch_klines,SYM,"Min1",10,CUT,fetch,provenance=obs).result()
                b=pool.submit(sc.fetch_klines,SYM,"Min1",10,CUT,fetch,provenance=obs).result()
            self.assertEqual(a,b)
            self.assertIsNot(a[0],b[0])
            higher=sc.aggregate_bars(b,60,300,CUT)
            self.assertEqual(len(higher),1)
            m.derived(obs,SYM,"Min1","Min5",b,higher,m.stamp(obs))
            m.selected(obs,{(SYM,"Min1"):b,(SYM,"Min5"):higher})
            frame=state({"Min1":b,"Min5":higher}); before=copy.deepcopy(frame)
            sealed=obs.seal([(sc,frame,{}, {})],frame)
            self.assertIsNotNone(sealed)
            self.assertEqual(frame,before)
            self.assertEqual(len(calls),2)
            recids=[x["receipt_id"] for x in sealed["series"][SYM]["Min1"]]
            recs=[sealed["records"][r] for r in recids]
            self.assertEqual(len(set(r["batch_id"] for r in recs)),1)
            last=sealed["batches"][recs[0]["batch_id"]]
            first=min(obs.batches.values(),key=lambda q:q["known"][1])
            self.assertGreater(last["receive"][1],first["known"][1])
            self.assertEqual(len(sealed["batches"]),1)
            rid=sealed["series"][SYM]["Min5"][0]["receipt_id"]
            agg=sealed["records"][rid]
            self.assertEqual(agg["child_ids"],recids)
            self.assertGreaterEqual(agg["known"][1],last["known"][1])
        self.assertIsNone(m.current())
    def test_real_context_clock_and_missing_child_unknown(self):
        bars=[row(CUT-900000*i,30-i) for i in range(30,0,-1)]
        with m.capture(BUILD,RUN,clock=Clock()) as obs:
            rows=sc.fetch_klines(SYM,"Min15",40,CUT,lambda _:payload(bars),provenance=obs)
            m.selected(obs,{(SYM,"Min15"):rows})
            actual=alt.market_frame(rows,CUT)
            self.assertEqual(actual["status"],"OBSERVED")
            m.context_frame(SYM,rows,CUT,actual)
            candidate={"symbol":SYM};audit=SimpleNamespace(private=[],now=CUT,targets=[(1,candidate,{})])
            m.target(audit,candidate)
            src=state({"Min15":rows})
            out=obs.seal([(sc,src,{}, {})],src)
            self.assertIsNotNone(out)
            ctx=out["contexts"][SYM]
            self.assertEqual(ctx["status"],"OBSERVED")
            self.assertEqual(ctx["theoretical_asof"],CUT)
            self.assertGreater(ctx["known"][0],CUT)
            self.assertTrue(all(out["records"][i]["known"][1]<=ctx["known"][1] for i in ctx["input_ids"]))
            self.assertGreater(out["targets"][f"{CUT}:{SYM}:target:1"]["target_known"][1],ctx["known"][1])
        with m.capture(BUILD,RUN,clock=Clock()) as obs:
            # Identity of one final row is not the observed native object.
            original=sc.fetch_klines(SYM,"Min15",40,CUT,lambda _:payload(bars),provenance=obs)
            rows=original[:-1]+[copy.deepcopy(original[-1])]
            m.selected(obs,{(SYM,"Min15"):rows})
            m.context_frame(SYM,rows,CUT,alt.market_frame(rows,CUT))
            src=state({"Min15":rows});out=obs.seal([(sc,src,{}, {})],src)
            self.assertEqual(out["contexts"][SYM]["status"],"UNKNOWN")
            self.assertIsNone(out["contexts"][SYM]["known"])
            self.assertEqual(out["series"][SYM]["Min15"][-1]["receipt_id"],None)
    def test_off_and_observer_failure_never_change_native_return(self):
        bar=row(CUT-60000); calls=[]
        def fetch(url):calls.append(url);return payload([bar])
        baseline=sc.fetch_klines(SYM,"Min1",10,CUT,fetch)
        with m.capture(BUILD,RUN,clock=Clock()) as obs:
            def bad_clock():raise RuntimeError("fixture")
            obs.clock=bad_clock
            observed=sc.fetch_klines(SYM,"Min1",10,CUT,fetch,provenance=obs)
            self.assertEqual(observed,baseline)
            self.assertTrue(obs.failed)
            self.assertIsNone(obs.seal([],{}))
        self.assertEqual(len(calls),2)
    def test_ambiguous_raw_private_unknown_preserves_native_result(self):
        good=payload([row(CUT-60000)])
        mutations={}
        duplicate=copy.deepcopy(good)
        for field in duplicate["data"]:duplicate["data"][field] *= 2
        duplicate["data"]["close"][-1] += .1
        mutations["duplicate"]=duplicate
        fractional=copy.deepcopy(good)
        fractional["data"]["time"][0] += .5
        mutations["fractional_timestamp"]=fractional
        negative=copy.deepcopy(good)
        negative["data"]["vol"][0]=-1
        mutations["negative_volume"]=negative
        unequal=copy.deepcopy(good)
        unequal["data"]["vol"].append(1)
        mutations["unequal_arrays"]=unequal
        boolean=copy.deepcopy(good)
        boolean["data"]["vol"][0]=True
        mutations["boolean_volume"]=boolean
        for name,response in mutations.items():
            with self.subTest(name=name):
                calls=[]
                def fetch(url):calls.append(url);return copy.deepcopy(response)
                baseline=sc.fetch_klines(SYM,"Min1",10,CUT,fetch)
                with m.capture(BUILD,RUN,clock=Clock()) as obs:
                    observed=sc.fetch_klines(SYM,"Min1",10,CUT,fetch,provenance=obs)
                    self.assertEqual(observed,baseline)
                    self.assertTrue(obs.failed)
                    self.assertEqual(obs.records,{})
                    self.assertIsNone(obs.seal([],{}))
                self.assertEqual(len(calls),2)
        # Explicitly valid numeric strings + aligned canonical timestamp still bind.
        exact=copy.deepcopy(good)
        exact["data"]={k:[str(x) for x in a] for k,a in exact["data"].items()}
        with m.capture(BUILD,RUN,clock=Clock()) as obs:
            rows=sc.fetch_klines(SYM,"Min1",10,CUT,lambda _:exact,provenance=obs)
            m.selected(obs,{(SYM,"Min1"):rows})
            src=state({"Min1":rows})
            sealed=obs.seal([(sc,src,{}, {})],src)
            self.assertIsNotNone(sealed)
            self.assertIsNotNone(sealed["series"][SYM]["Min1"][0]["receipt_id"])
    def test_decode_return_before_cutoff_cannot_be_cured_by_later_parse(self):
        response=payload([row(CUT-60000)])
        calls=[]
        def fetch(url):calls.append(url);return copy.deepcopy(response)
        baseline=sc.fetch_klines(SYM,"Min1",10,CUT,fetch)
        clock=iter([(CUT-1000,100),(CUT-1,200),(CUT+1,300)])
        with m.capture(BUILD,RUN,clock=lambda:next(clock)) as obs:
            observed=sc.fetch_klines(SYM,"Min1",10,CUT,fetch,provenance=obs)
            self.assertEqual(observed,baseline)
            self.assertTrue(obs.failed)
            self.assertEqual(obs.records,{})
        self.assertEqual(len(calls),2)
        # Equality at decode-return is allowed: the parsed bar is already closed.
        clock=iter([(CUT-1000,100),(CUT,200),(CUT+1,300)])
        with m.capture(BUILD,RUN,clock=lambda:next(clock)) as obs:
            observed=sc.fetch_klines(SYM,"Min1",10,CUT,fetch,provenance=obs)
            self.assertEqual(observed,baseline)
            self.assertFalse(obs.failed)
            self.assertEqual(len(obs.records),1)
    def test_stage_adapter_exactly_one_runner_no_retry(self):
        calls=[]
        def runner():calls.append("primary");raise RuntimeError("primary_failure")
        def host(run,args,kw,ident,market_witness=None):
            self.assertIsNotNone(m.current())
            self.assertIsInstance(market_witness,m.PrivateStageWitness)
            return run(*args,**kw)
        with self.assertRaisesRegex(RuntimeError,"primary_failure"):
            m.capture_stage(host,runner,(),{},{"build":BUILD,"run":RUN})
        self.assertEqual(calls,["primary"])
        self.assertIsNone(m.current())

if __name__=="__main__":unittest.main()
