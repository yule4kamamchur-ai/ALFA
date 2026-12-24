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
