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

def replaced_child_fixture(obs):
    source=[row(CUT-60000*i,i) for i in range(5,0,-1)]
    before=sc.fetch_klines(SYM,"Min1",10,CUT,lambda _:payload(source),provenance=obs)
    higher=sc.aggregate_bars(before,60,300,CUT)
    m.derived(obs,SYM,"Min1","Min5",before,higher,m.stamp(obs))
    replacement=sc.fetch_klines(SYM,"Min1",10,CUT,
        lambda _:payload([row(before[-1].ts,100)]),provenance=obs)
    after=before[:-1]+replacement
    m.selected(obs,{(SYM,"Min1"):after,(SYM,"Min5"):higher})
    frame=state({"Min1":after,"Min5":higher})
    return before,after,higher,frame,obs.refs[id(before[-1])][1]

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
    def test_sparse_replaced_child_exact_original_no_duplicate_frame_rows(self):
        with m.capture(BUILD,RUN,clock=Clock()) as obs:
            before,after,higher,frame,old_id=replaced_child_fixture(obs)
            unchanged=copy.deepcopy(frame)
            sealed=obs.seal([(sc,frame,{}, {})],frame)
            self.assertIsNotNone(sealed)
            self.assertEqual(frame,unchanged)
            self.assertEqual(sealed["retained_tuples"],{old_id:m.bar_tuple(before[-1])})
            self.assertEqual(m.sha(sealed["retained_tuples"][old_id]),sealed["records"][old_id]["bar_sha256"])
            latest=sealed["series"][SYM]["Min1"][-1]["receipt_id"]
            self.assertNotEqual(latest,old_id)
            self.assertEqual(sealed["records"][latest]["bar_sha256"],m.sha(m.bar_tuple(after[-1])))
            parent=sealed["series"][SYM]["Min5"][0]["receipt_id"]
            self.assertIn(old_id,sealed["records"][parent]["child_ids"])
            self.assertNotIn(latest,sealed["records"][parent]["child_ids"])
            self.assertLess(sealed["records"][old_id]["known"][1],sealed["records"][latest]["known"][1])
    def test_materialization_duplicate_missing_or_unobserved_replacement_unknown(self):
        for defect in ("duplicate","missing_original","unobserved_replacement"):
            with self.subTest(defect=defect), m.capture(BUILD,RUN,clock=Clock()) as obs:
                _,_,_,frame,old_id=replaced_child_fixture(obs)
                series=frame["instruments"][0]["_potential_series"]["Min1"]
                if defect=="duplicate":
                    # Even identical duplicate data is ambiguous.
                    series.append(copy.deepcopy(series[-1]))
                elif defect=="missing_original":
                    del obs.source_values[old_id]
                else:
                    series[-1]=pack([row(series[-1]["t"]*1000,200)])[0]
                unchanged=copy.deepcopy(frame)
                self.assertIsNone(obs.seal([(sc,frame,{}, {})],frame))
                self.assertEqual(frame,unchanged)
    def test_replacement_outside_emitted_graph_unknown(self):
        with m.capture(BUILD,RUN,clock=Clock()) as obs:
            old=[row(CUT-60000*i,i) for i in range(125,120,-1)]
            before=sc.fetch_klines(SYM,"Min1",200,CUT,lambda _:payload(old),provenance=obs)
            higher=sc.aggregate_bars(before,60,300,CUT)
            self.assertEqual(len(higher),1)
            m.derived(obs,SYM,"Min1","Min5",before,higher,m.stamp(obs))
            tail=[row(before[-1].ts,200)]+[row(CUT-60000*i,i) for i in range(120,0,-1)]
            latest=sc.fetch_klines(SYM,"Min1",200,CUT,lambda _:payload(tail),provenance=obs)
            after=before[:-1]+latest
            self.assertEqual(len(after),125)
            m.selected(obs,{(SYM,"Min1"):after,(SYM,"Min5"):higher})
            frame=state({"Min1":after,"Min5":higher})
            unchanged=copy.deepcopy(frame)
            # Final replacement itself is now outside the last-120 emitted
            # source roots; the detached reader cannot prove this replacement.
            self.assertNotIn(latest[0],after[-m.CAPS["Min1"]:])
            self.assertIsNone(obs.seal([(sc,frame,{}, {})],frame))
            self.assertEqual(frame,unchanged)
    def test_exact_native_context_and_oversize_private_only(self):
        from unittest.mock import patch
        bars=[row(CUT-900000*i,30-i) for i in range(30,0,-1)]
        with m.capture(BUILD,RUN,clock=Clock()) as obs:
            rows=sc.fetch_klines(SYM,"Min15",40,CUT,lambda _:payload(bars),provenance=obs)
            m.selected(obs,{(SYM,"Min15"):rows})
            actual=alt.market_frame(rows,CUT)
            original=copy.deepcopy(actual)
            m.context_frame(SYM,rows,CUT,actual)
            actual["h1_side"]=-actual["h1_side"]
            frame=state({"Min15":rows})
            sealed=obs.seal([(sc,frame,{}, {})],frame)
            self.assertEqual(sealed["context_frames"][SYM],original)
            self.assertEqual(m.sha(sealed["context_frames"][SYM]),sealed["contexts"][SYM]["frame_sha256"])
            self.assertEqual(sealed["retained_tuples"],{})
        with m.capture(BUILD,RUN,clock=Clock()) as obs:
            _,_,_,frame,_=replaced_child_fixture(obs)
            unchanged=copy.deepcopy(frame)
            ticker=SimpleNamespace(annotate=lambda feed,state:{SYM:{"clock":"UNKNOWN"}})
            with patch.object(m,"MAX_BYTES",1):
                result=m.PrivateStageWitness(obs,ticker).annotate([(sc,frame,{}, {})],frame)
            self.assertEqual(result,{SYM:{"clock":"UNKNOWN"},"bar_receipts_v1":None})
            self.assertEqual(frame,unchanged)
    def test_existing_ticker_receipt_trade_clock_separate_and_fail_closed(self):
        trade_ms=CUT+1950
        base=dict(symbol=SYM,timestamp=str(trade_ms),bid1="10.00",ask1="10.01",lastPrice="10.005")
        for case,expected in (
            ("good",None),("missing","MISSING_SOURCE_CLOCK"),
            ("future","FUTURE_SOURCE_CLOCK"),("stale","STALE_SOURCE_CLOCK"),
            ("duplicate","DUPLICATE_SOURCE_SYMBOL"),("frame_mismatch","UNBOUND_NATIVE_QUOTE"),
            ("bad_payload","QUOTE_CAPTURE_UNAVAILABLE"),
        ):
            with self.subTest(case=case):
                row=copy.deepcopy(base)
                if case=="missing":
                    del row["timestamp"]
                elif case=="future":
                    row["timestamp"]=CUT+3000
                elif case=="stale":
                    row["timestamp"]=CUT-1000
                raw=dict(success=True,code=0,data=[row])
                if case=="duplicate":
                    raw["data"].insert(0,copy.deepcopy(row))
                if case=="bad_payload":
                    raw["code"]=1
                calls=[]
                def fetch(url):
                    calls.append(url)
                    return copy.deepcopy(raw)
                native_cutoff=CUT+2003
                baseline=sc.fetch_all_tickers(fetcher=fetch)
                baseline[SYM]["_observed_ts"]=sc._validate_live_ticker(baseline[SYM],native_cutoff)
                with m.capture(BUILD,RUN,clock=Clock()) as obs:
                    tickers=sc.fetch_all_tickers(fetcher=fetch,provenance=obs)
                    tickers[SYM]["_observed_ts"]=sc._validate_live_ticker(tickers[SYM],native_cutoff)
                    m.quote_select(obs,tickers,native_cutoff,m.quote_stamp(obs))
                    m.selected(obs,{})
                    self.assertEqual(tickers,baseline)
                    frame=state({})
                    frame["updated_ts"]=CUT+2005
                    market=frame["instruments"][0]
                    market.update(quote_valid=True,quote_ts=tickers[SYM]["_observed_ts"],
                                  bid=float(row["bid1"]),ask=float(row["ask1"]),price=float(row["lastPrice"]))
                    primary=copy.deepcopy(frame)
                    if case=="frame_mismatch":
                        primary["instruments"][0]["bid"]=9.99
                    before=copy.deepcopy(frame)
                    sealed=obs.seal([(sc,frame,{SYM:copy.deepcopy(market)}, {})],primary)
                    self.assertIsNotNone(sealed)
                    self.assertEqual(frame,before)
                    rec=sealed["quotes"][SYM]
                    self.assertEqual(rec["reason"],expected)
                    self.assertIsNone(rec["execution_size"])
                    self.assertEqual(rec["execution_size_status"],"UNKNOWN")
                    self.assertIsNone(rec["bbo_event_timestamp_ms"])
                    self.assertEqual(rec["bbo_event_clock_status"],"UNKNOWN")
                    if case=="good":
                        self.assertEqual(rec["status"],"OBSERVED_TICKER_RESPONSE_WITH_TRADE_CLOCK")
                        self.assertEqual(rec["source_timestamp_ms"],trade_ms)
                        self.assertEqual(rec["native_quote_ms"],trade_ms)
                        self.assertEqual(rec["receive"][0],CUT+2002)
                        self.assertEqual(rec["parsed"][0],CUT+2003)
                        self.assertEqual(rec["applied"][0],CUT+2004)
                        self.assertEqual(rec["age_decode_ms"],52)
                        self.assertEqual(rec["age_apply_ms"],54)
                        self.assertEqual(rec["wire_row_sha256"],m.sha(rec["wire_fields"]))
                        batch=sealed["quote_batches"][rec["batch_id"]]
                        self.assertEqual(batch["decoded_payload_sha256"],m.sha(raw))
                        self.assertEqual(batch["clock_semantics"],"TICKER_LAST_TRADE_TIME_NOT_BBO_UPDATE")
                    else:
                        self.assertEqual(rec["status"],"UNKNOWN")
                self.assertEqual(calls,["https://api.mexc.com/api/v1/contract/ticker"]*2)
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
