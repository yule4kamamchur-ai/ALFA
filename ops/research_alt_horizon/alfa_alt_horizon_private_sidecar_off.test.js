const test=require("node:test"),assert=require("node:assert/strict");
const {observe}=require("./alfa_alt_horizon_private_sidecar_off");
function fixture(){
 const asof=10000000,stage="a".repeat(64),runtime="b".repeat(40),variant="c".repeat(64),event="LINK_USDT:1:EVENT:1",target=asof+":LINK_USDT:target:1";
 const identity={symbol:"LINK_USDT",signal_event_key:event,signal_id:"s:1",v167_route:"SMC_ORDER_BLOCK",model_schema:"native",side:1,order_type:"LIMIT",entry:10,stop:9,tp:12};
 const row={target_id:target,variant_id:variant,event_id:event,outcome:"ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN",identity,source:{primary_target_origin:"ALTERNATIVE_BASE",target_kind:"V1684_CONFIRMED_ZONE",tick:.01,quote_ts:asof-20,signal_known_ts:asof-50,v168_barrier_count:1},frozen:["LINK_USDT",event,"s:1",1,10,9,12,"LIMIT"],context:{htf_state:"TREND"},funded:{asof}};
 const witness={stage_sha256:stage,target_id:target,variant_id:variant,event_id:event,source_receipt_sha256:"d".repeat(64),horizon_policy_id:"predeclared-15m",signal_known_ts:asof-50,signal_received_ms:asof-40,target_assembly_ms:asof+20,features_known_ms:asof+21,context_known_ms:asof-5,quote_received_ms:asof-10,rejection_decision_ms:asof+30,horizon_policy_registered_ms:asof-100,regime:"TREND",atr:1,features:{version:"ATR_ER_V1685",barriers:1,er:.6,stop_atr:1,target_atr:2},horizon_min:15,current_rejection_reason:row.outcome,target_receipt:{source_id:"z:1",source_kind:"OPPOSING_ZONE",side:-1,confirmed_ms:asof-100,received_ms:asof-5,native_level:12,native_rounded_tp:12}};
 return {stage_sha256:stage,runtime_sha:runtime,stage_asof_ms:asof,stage_completed_ms:asof+100,row,witness};
}
function run(e,opts={},history=[]){
 const copy=JSON.parse(JSON.stringify(e));
 return observe(e,history,{verifyStageRow:()=>copy.row,verifyTargetWitness:()=>copy.witness,verifyHistory:()=>null,...opts});
}
test("authenticated native row attaches evaluator verdict only, original unchanged",()=>{
 const e=fixture(),before=JSON.stringify(e);const r=run(e);
 assert.equal(r.target_id,e.row.target_id);assert.equal(r.variant_id,e.row.variant_id);assert.equal(r.event_id,e.row.event_id);
 assert.equal(r.reason,"NO_CAUSAL_MATCHED_NATIVE_EXECUTION");assert.equal(r.verdict.current_categorical,e.row.outcome);
 assert.equal(r.admitted,false);assert.equal(r.pnl,null);assert.equal(JSON.stringify(e),before);
});
test("missing/mismatched provenance or native rejection stays fail-closed",()=>{
 const e=fixture();assert.equal(run(e,{verifyTargetWitness:()=>null}).reason,"TARGET_PROVENANCE_UNKNOWN");
 e.row.outcome="ADMITTED";const r=run(e);assert.equal(r.reason,"NATIVE_ALT_REJECTION_OR_IDENTITY_UNAVAILABLE");assert.equal(r.verdict,null);
});
test("actual quote, feature and rejection clocks not theoretical close",()=>{
 const e=fixture();e.witness.rejection_decision_ms=e.stage_completed_ms+1;
 const r=run(e);assert.equal(r.reason,"ACTUAL_CAUSAL_RECEIPT_CLOCK_UNKNOWN");assert.equal(r.verdict,null);
 const f=fixture();delete f.witness.quote_received_ms;assert.equal(run(f).reason,"ACTUAL_CAUSAL_RECEIPT_CLOCK_UNKNOWN");
});
function historic(key,ms,known){
 const h={candidate_id:"h:"+key,event_id:"e:"+key,signal_id:"s:"+key,symbol:"LINK_USDT",route:"SMC_ORDER_BLOCK",order_type:"LIMIT",side:1,regime:"TREND",entry:10,stop:9,tp:12,atr:1,tick:.01,decision_ms:ms,horizon_min:15,origin:"NATIVE_BASE",target_kind:"V1684_CONFIRMED_ZONE",features:{version:"ATR_ER_V1685",barriers:1,er:.6,stop_atr:1,target_atr:2},target_receipt:{source_id:"z:"+key,source_kind:"OPPOSING_ZONE",side:-1,confirmed_ms:ms-20,received_ms:ms-10,native_level:12,native_rounded_tp:12},
 evidence_kind:"NATIVE_EXECUTION",execution_scope:"PAPER_NATIVE",fill_order_proven:true,execution_size_verified:true,fill_id:"f:"+key,fill_ms:ms+1,fill_price:10,filled_contracts:1,terminal_id:"t:"+key,full_terminal:true,cost_complete:true,first_event_ms:ms+100,observed_through_ms:ms+200,settled_ms:ms+300,known_ms:known,first_outcome:"TP",path_complete:true,first_order_proven:true};
 h.frozen=[h.symbol,h.event_id,h.signal_id,h.side,h.entry,h.stop,h.tp,h.order_type];return h;
}
test("pre-signal evidence included but receipt after signal before rejection excluded",()=>{
 const e=fixture(),good=historic("good",1000000,e.row.source.signal_known_ts-1),late=historic("late",3000000,e.row.source.signal_known_ts+1),history=[good,late,{known_ms:null}];
 const r=run(e,{verifyHistory:(key,ms)=>history.find(x=>x.candidate_id===key&&x.known_ms===ms)},history);
 assert.equal(r.verdict.native.n,1);assert.equal(r.history_after_signal_excluded,1);assert.equal(r.history_unknown_clock_excluded,1);
 assert.equal(r.history_cutoff_ms,e.row.source.signal_known_ts);assert.equal(r.rejection_decision_ms,e.witness.rejection_decision_ms);
 e.witness.horizon_policy_registered_ms=e.row.source.signal_known_ts+1;
 assert.equal(run(e).reason,"ACTUAL_CAUSAL_RECEIPT_CLOCK_UNKNOWN");
});
test("all-zero stage and source witness hashes rejected",()=>{
 const e=fixture();e.stage_sha256="0".repeat(64);e.witness.stage_sha256=e.stage_sha256;
 assert.equal(run(e).reason,"NATIVE_STAGE_UNKNOWN");
 const f=fixture();f.witness.source_receipt_sha256="0".repeat(64);
 assert.equal(run(f).reason,"TARGET_PROVENANCE_UNKNOWN");
});

// Scoped producer adapter regressions; existing tests remain unchanged.
{
const test=require("node:test"),assert=require("node:assert/strict");
const {produce,produceStage}=require("./alfa_alt_horizon_receipt_producer_off");
const original={
  "stage_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "runtime_sha": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "stage_asof_ms": 1798127000000,
  "stage_completed_ms": 1798127000100,
  "row": {
    "target_id": "1798127000000:LINK_USDT:target:1",
    "variant_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
    "event_id": "LINK_USDT:1:EVENT:1",
    "outcome": "ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN",
    "identity": {
      "symbol": "LINK_USDT",
      "signal_event_key": "LINK_USDT:1:EVENT:1",
      "signal_id": "s",
      "v167_route": "SMC_ORDER_BLOCK",
      "model_schema": "native",
      "side": 1,
      "order_type": "LIMIT",
      "entry": 10,
      "stop": 9,
      "tp": 12
    },
    "source": {
      "primary_target_origin": "ALTERNATIVE_BASE",
      "target_kind": "V1684_CONFIRMED_ZONE",
      "tick": 0.01,
      "quote_ts": 1798126999980,
      "signal_known_ts": 1798126999950,
      "v168_barrier_count": 1
    },
    "frozen": [
      "LINK_USDT",
      "LINK_USDT:1:EVENT:1",
      "s",
      1,
      10,
      9,
      12,
      "LIMIT"
    ],
    "context": {
      "htf_state": "TREND"
    },
    "funded": {
      "asof": 1798127000000
    }
  },
  "alt": {
    "source_build": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "source_run": 123,
    "targets": {
      "1798127000000:LINK_USDT:target:1": {
        "target_id": "1798127000000:LINK_USDT:target:1",
        "variant_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
        "event_id": "LINK_USDT:1:EVENT:1",
        "signal_id": "s",
        "origin": "ALTERNATIVE_BASE",
        "target_kind": "V1684_CONFIRMED_ZONE",
        "frozen": [
          "LINK_USDT",
          "LINK_USDT:1:EVENT:1",
          "s",
          1,
          10,
          9,
          12,
          "LIMIT"
        ],
        "native_rounded_tp": 12,
        "source_receipt_sha256": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
        "target_assembly": [
          1798127000020,
          100020
        ],
        "raw_signal": {
          "event_id": "LINK_USDT:1:EVENT:1",
          "signal_known_ts": 1798126999950,
          "actual_raw_observed": [
            1798126999960,
            99960
          ]
        },
        "target_source": {
          "source_id": "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
          "source_kind": "OPPOSING_ZONE",
          "symbol": "LINK_USDT",
          "native_level": 12,
          "side": -1,
          "confirmed_ms": 1798126999900,
          "input_decode_receipt_clock": [
            1798126999970,
            99970
          ],
          "input_known_clock": [
            1798126999975,
            99975
          ],
          "observed_clock": [
            1798126999985,
            99985
          ],
          "input_receipt_ids": [
            "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
          ]
        },
        "features": {
          "status": "OBSERVED",
          "atr": 1,
          "values": {
            "version": "ATR_ER_V1685",
            "barriers": 1,
            "er": 0.6,
            "stop_atr": 1,
            "target_atr": 2
          },
          "computed": [
            1798127000021,
            100021
          ],
          "input_receipt_ids": [
            "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
          ]
        },
        "rejection": {
          "reason": "ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN",
          "actual_observed": [
            1798127000030,
            100030
          ]
        }
      }
    }
  },
  "bar": {
    "source_build": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "source_run": 123,
    "native_asof": 1798127000000,
    "capture_started": [
      1798126999000,
      99000
    ],
    "capture_finished": [
      1798127000100,
      100100
    ],
    "records": {
      "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd": {
        "symbol": "LINK_USDT",
        "known": [
          1798126999975,
          99975
        ]
      }
    },
    "targets": {
      "1798127000000:LINK_USDT:target:1": {
        "symbol": "LINK_USDT",
        "target_known": [
          1798127000020,
          100020
        ]
      }
    },
    "quotes": {
      "LINK_USDT": {
        "symbol": "LINK_USDT",
        "native_quote_ms": 1798126999980,
        "status": "OBSERVED_TICKER_RESPONSE_WITH_TRADE_CLOCK",
        "receive": [
          1798126999990,
          99990
        ],
        "applied": [
          1798126999995,
          99995
        ]
      }
    }
  },
  "policy": {
    "id": "preregistered",
    "horizon_min": 15,
    "registered_ms": 1798126999000
  },
  "native_context": {
    "event_id": "LINK_USDT:1:EVENT:1",
    "variant_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
    "regime": "TREND",
    "known_clock": [
      1798126999995,
      99995
    ]
  },
  "source_build": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "source_run": 123
};
const stage=original.stage_sha256,target=original.row.target_id, asof=original.stage_asof_ms, rid=Object.keys(original.bar.records)[0], c=d=>[asof+d,100000+d];
const tests=[["complete-empty-history",()=>{},"NO_CAUSAL_MATCHED_NATIVE_EXECUTION"],["absent source",x=>delete x.alt.targets[target].target_source,"NATURAL_TARGET_SOURCE_UNKNOWN"],["missing context",x=>delete x.native_context,"NATIVE_CONTEXT_UNKNOWN"],["late policy",x=>x.policy.registered_ms=asof,"HORIZON_POLICY_UNKNOWN"],["missing quote",x=>delete x.bar.quotes.LINK_USDT,"QUOTE_RECEIPT_UNKNOWN"],["missing bar",x=>delete x.bar.records[rid],"NATURAL_TARGET_SOURCE_UNKNOWN"],["wrong target",x=>x.alt.targets[target].native_rounded_tp=11,"ALT_RECEIPT_BINDING_UNKNOWN"],["late source",x=>x.alt.targets[target].target_source.observed_clock=c(25),"NATURAL_TARGET_SOURCE_UNKNOWN"],["both wrong build",x=>{x.alt.source_build=x.bar.source_build="9".repeat(40)},"BAR_ENVELOPE_UNKNOWN"],["both missing run",x=>{delete x.alt.source_run;delete x.bar.source_run},"BAR_ENVELOPE_UNKNOWN"]];
for(const [name,mut,expect] of tests)test(name,()=>{const x=JSON.parse(JSON.stringify(original));mut(x);const v=produce(stage,target,[],{readAuthenticated:()=>x});assert.equal(v.reason,expect);assert.equal(v.admitted,false);assert.equal(v.pnl,null);});
const proof={
  "stage_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "runtime_sha": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "stage_completed_ms": 1798127000100,
  "stage": {
    "ts": 1798127000000,
    "ident": {
      "repo_id": 1503999681,
      "repo": "yule4kamamchur-ai/ALFA",
      "ref": "refs/heads/main",
      "workflow": "yule4kamamchur-ai/ALFA/.github/workflows/alfa-paper.yml@refs/heads/main",
      "attempt": 1,
      "build": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
      "run": 123
    },
    "decisions": {
      "ordinary_run": 123,
      "asof_ts": 1798127000000,
      "version": "ALFA_SEGMENT_NATIVE_SOURCE_OBSERVATION_V2",
      "candidate_receipts": {
        "status": "OBSERVED",
        "rows": [
          {
            "target_id": "1798127000000:LINK_USDT:target:1",
            "variant_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
            "event_id": "LINK_USDT:1:EVENT:1",
            "outcome": "ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN",
            "identity": {
              "symbol": "LINK_USDT",
              "signal_event_key": "LINK_USDT:1:EVENT:1",
              "signal_id": "s",
              "v167_route": "SMC_ORDER_BLOCK",
              "model_schema": "native",
              "side": 1,
              "order_type": "LIMIT",
              "entry": 10,
              "stop": 9,
              "tp": 12
            },
            "source": {
              "primary_target_origin": "ALTERNATIVE_BASE",
              "target_kind": "V1684_CONFIRMED_ZONE",
              "tick": 0.01,
              "quote_ts": 1798126999980,
              "signal_known_ts": 1798126999950,
              "v168_barrier_count": 1
            },
            "frozen": [
              "LINK_USDT",
              "LINK_USDT:1:EVENT:1",
              "s",
              1,
              10,
              9,
              12,
              "LIMIT"
            ],
            "context": {
              "htf_state": "TREND"
            },
            "funded": {
              "asof": 1798127000000
            }
          }
        ]
      }
    },
    "market_provenance": {
      "alt_target_receipts_v1": {
        "source_build": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        "source_run": 123,
        "targets": {
          "1798127000000:LINK_USDT:target:1": {
            "target_id": "1798127000000:LINK_USDT:target:1",
            "variant_id": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
            "event_id": "LINK_USDT:1:EVENT:1",
            "signal_id": "s",
            "origin": "ALTERNATIVE_BASE",
            "target_kind": "V1684_CONFIRMED_ZONE",
            "frozen": [
              "LINK_USDT",
              "LINK_USDT:1:EVENT:1",
              "s",
              1,
              10,
              9,
              12,
              "LIMIT"
            ],
            "native_rounded_tp": 12,
            "source_receipt_sha256": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
            "target_assembly": [
              1798127000020,
              100020
            ],
            "raw_signal": {
              "event_id": "LINK_USDT:1:EVENT:1",
              "signal_known_ts": 1798126999950,
              "actual_raw_observed": [
                1798126999960,
                99960
              ]
            },
            "target_source": {
              "source_id": "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
              "source_kind": "OPPOSING_ZONE",
              "symbol": "LINK_USDT",
              "native_level": 12,
              "side": -1,
              "confirmed_ms": 1798126999900,
              "input_decode_receipt_clock": [
                1798126999970,
                99970
              ],
              "input_known_clock": [
                1798126999975,
                99975
              ],
              "observed_clock": [
                1798126999985,
                99985
              ],
              "input_receipt_ids": [
                "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
              ]
            },
            "features": {
              "status": "OBSERVED",
              "atr": 1,
              "values": {
                "version": "ATR_ER_V1685",
                "barriers": 1,
                "er": 0.6,
                "stop_atr": 1,
                "target_atr": 2
              },
              "computed": [
                1798127000021,
                100021
              ],
              "input_receipt_ids": [
                "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd"
              ]
            },
            "rejection": {
              "reason": "ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN",
              "actual_observed": [
                1798127000030,
                100030
              ]
            }
          }
        }
      },
      "bar_receipts_v1": {
        "source_build": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        "source_run": 123,
        "native_asof": 1798127000000,
        "capture_started": [
          1798126999000,
          99000
        ],
        "capture_finished": [
          1798127000100,
          100100
        ],
        "records": {
          "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd": {
            "symbol": "LINK_USDT",
            "known": [
              1798126999975,
              99975
            ]
          }
        },
        "targets": {
          "1798127000000:LINK_USDT:target:1": {
            "symbol": "LINK_USDT",
            "target_known": [
              1798127000020,
              100020
            ]
          }
        },
        "quotes": {
          "LINK_USDT": {
            "symbol": "LINK_USDT",
            "native_quote_ms": 1798126999980,
            "status": "OBSERVED_TICKER_RESPONSE_WITH_TRADE_CLOCK",
            "receive": [
              1798126999990,
              99990
            ],
            "applied": [
              1798126999995,
              99995
            ]
          }
        }
      }
    }
  }
};
test("stage projection missing native policy/context",()=>{const v=produceStage(stage,target,[],{readVerifiedStage:()=>proof});assert.deepEqual(v.missing,["NATIVE_CONTEXT_UNKNOWN","HORIZON_POLICY_UNKNOWN"]);assert.equal(v.admitted,false);});
test("stage projection complete synthetic, empty native history",()=>{const v=produceStage(stage,target,[],{readVerifiedStage:()=>proof,readVerifiedContext:()=>original.native_context,readVerifiedPolicy:()=>original.policy});assert.equal(v.reason,"NO_CAUSAL_MATCHED_NATIVE_EXECUTION");assert.equal(v.admitted,false);});

}

// Archived public price-path diagnostics only (not native execution).
{
const test=require("node:test"),assert=require("node:assert/strict");
const {evaluatePricePath}=require("./alfa_alt_archive_price_horizon_off");
const src="1".repeat(40),obs="2".repeat(40),sym="LINK_USDT";
const t=Date.parse("2026-12-24T14:48:00Z"),end=t+15*60000,cut=Date.parse("2026-12-24T15:10:00Z");
const archiveFixture=()=>{
 const preview={primary_target_origin:"ALTERNATIVE_BASE",target_kind:"V1684_CONFIRMED_ZONE",reason:"ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN",final_admission_status:"NOT_EVALUATED",order_type:"LIMIT",route:"SMC_ORDER_BLOCK",side:1,entry:100,stop:98,tp:104};
 const identity={project:"ALFA",mode:"PAPER",instance:"87ce9395a35a493788c238a09162ebd1"};
 const makeRun=(id,created,updated)=>({id,repository_id:1503999681,head_sha:"b".repeat(40),status:"completed",conclusion:"success",run_attempt:1,event:"schedule",path:".github/workflows/alfa-paper.yml",created_at:created,updated_at:updated});
 const h=id=>({run_id:String(id),source:"GITHUB_ACTIONS",run_attempt:"1",status:"OK"});
 const a={ref:src,repository_full_name:"yule4kamamchur-ai/ALFA",repository_id:1503999681,blob:"a".repeat(40),commit_author:"github-actions[bot]",commit_created_at:"2026-12-24T14:47:46Z",run:makeRun(1,"2026-12-24T14:47:30Z","2026-12-24T14:47:51Z"),
  state:{exchange:"MEXC",updated_ts:Date.parse("2026-12-24T14:47:43Z"),main_status:"OK",main_profile:"V168_PROFIT_5_7",main_summary:{mode:"PAPER_SEPARATE_ACCOUNT",asof_ts:Date.parse("2026-12-24T14:47:43Z")},alfa_runtime:identity,health:h(1),instruments:[{symbol:sym,status:"WATCH",phase:null,signal_id:null,signal_event_key:null,v168_best_potential:preview,chart_candles_1m:[{t:(t-120000)/1000,o:100.1,h:100.4,l:99.9,c:100.2,v:12}]}]}};
 const bars=Array.from({length:15},(_,i)=>({t:(t+i*60000)/1000,o:100.1,h:100.4,l:99.9,c:100.2,v:12}));
 const b={ref:obs,repository_full_name:"yule4kamamchur-ai/ALFA",repository_id:1503999681,blob:"c".repeat(40),commit_author:"github-actions[bot]",commit_created_at:"2026-12-24T15:04:01Z",run:makeRun(2,"2026-12-24T15:03:30Z","2026-12-24T15:04:05Z"),
  state:{exchange:"MEXC",updated_ts:Date.parse("2026-12-24T15:04:00Z"),main_status:"OK",main_profile:"V168_PROFIT_5_7",main_summary:{mode:"PAPER_SEPARATE_ACCOUNT",asof_ts:Date.parse("2026-12-24T15:04:00Z")},alfa_runtime:identity,health:h(2),instruments:[{symbol:sym,chart_candles_1m:bars}]}};
 return {a,b,bars,preview};
};
const archiveRun=(f,cutoff=cut)=>evaluatePricePath(src,obs,sym,cutoff,{readVerifiedRuntime:ref=>ref===src?f.a:ref===obs?f.b:null});
test("archived complete 15-minute price proxy, no economic outcome",()=>{const r=archiveRun(archiveFixture());assert.equal(r.status,"HISTORICAL_PUBLISHED_GEOMETRY_PRICE_PROXY");assert.equal(r.outcome,"TIMEOUT");assert.equal(r.path_start_ms,t);assert.equal(r.path_end_ms,end);assert.equal(r.bar_count,15);assert.equal(r.entry_touch_count,15);assert.equal(r.admitted,false);assert.equal(r.execution,null);assert.equal(r.pnl,null);assert.equal(r.event_id,null);assert.equal(r.native_target_provenance,"UNKNOWN");});
test("no price range entry touch is not loss, timeout or fill",()=>{const f=archiveFixture();for(const x of f.bars)Object.assign(x,{o:101,h:102,l:100.5,c:101});const r=archiveRun(f);assert.equal(r.outcome,"ENTRY_NOT_TOUCHED");assert.equal(r.execution,null);});
test("first barrier proxy after separate entry bar",()=>{for(const [key,value,want] of [["h",104,"TP_TOUCH_FIRST"],["l",98,"SL_TOUCH_FIRST"]]){const f=archiveFixture();f.bars[1][key]=value;const r=archiveRun(f);assert.equal(r.outcome,want);assert.equal(r.first_bar_ms,t+60000);assert.equal(r.execution,null);}});
test("entry and barrier same minute or competing barriers remain ambiguous",()=>{const a=archiveFixture();a.bars[0].h=104;assert.equal(archiveRun(a).outcome,"AMBIGUOUS");const b=archiveFixture();b.bars[1].h=105;b.bars[1].l=97;assert.equal(archiveRun(b).outcome,"AMBIGUOUS");});
test("strict archive availability before supplied cutoff",()=>{const f=archiveFixture();const known=Date.parse(f.b.run.updated_at)+1000;assert.equal(archiveRun(f,known).reason,"ARCHIVE_NOT_PRIOR_KNOWN");assert.equal(archiveRun(f,known+1).outcome,"TIMEOUT");});
test("missing, duplicate or invalid bars and incomplete horizons hold",()=>{const a=archiveFixture();a.bars.splice(5,1);assert.equal(archiveRun(a).reason,"M1_PATH_GAP");const b=archiveFixture();b.bars[2].t=b.bars[1].t;assert.equal(archiveRun(b).reason,"BAR_SOURCE_UNKNOWN");const c=archiveFixture();c.bars[1].v=null;assert.equal(archiveRun(c).reason,"BAR_SOURCE_UNKNOWN");const d=archiveFixture();d.b.state.updated_ts=end-1;d.b.state.main_summary.asof_ts=end-1;d.b.commit_created_at="2026-12-24T15:03:00Z";d.b.run.created_at="2026-12-24T15:02:00Z";assert.equal(archiveRun(d).reason,"HORIZON_NOT_COMPLETE");});
test("wrong commit/run identity and absent rejected preview cannot become evidence",()=>{const a=archiveFixture();a.b.run.run_attempt=2;assert.equal(archiveRun(a).reason,"ARCHIVE_AUTHORITY_UNKNOWN");const b=archiveFixture();b.b.state.health.run_id="999";assert.equal(archiveRun(b).reason,"ARCHIVE_AUTHORITY_UNKNOWN");const c=archiveFixture();c.preview.primary_target_origin="NATIVE_BASE";assert.equal(archiveRun(c).reason,"PUBLISHED_ALT_PREVIEW_UNKNOWN");const d=archiveFixture();d.a.state.instruments[0].signal_event_key="UNBOUND";assert.equal(archiveRun(d).reason,"PUBLISHED_ALT_PREVIEW_UNKNOWN");});
test("source/observation overlap conflict and wrong repo fail closed",()=>{const f=archiveFixture();f.bars.unshift({...f.a.state.instruments[0].chart_candles_1m[0],v:99});assert.equal(archiveRun(f).reason,"ARCHIVE_BAR_CONFLICT");const g=archiveFixture();g.b.repository_id=1;assert.equal(archiveRun(g).reason,"ARCHIVE_AUTHORITY_UNKNOWN");});

}
