const test=require("node:test"),assert=require("node:assert/strict");
const {evaluate}=require("./alfa_alt_natural_horizon_off");
function frame(key,ms,origin="ALTERNATIVE_BASE"){
 const x={event_id:"LINK:1:"+key,candidate_id:"c:"+key,signal_id:"s:"+key,symbol:"LINK_USDT",route:"SMC_ORDER_BLOCK",order_type:"LIMIT",side:1,regime:"TREND",entry:10,stop:9,tp:12,atr:1,tick:.01,decision_ms:ms,horizon_min:15,origin,target_kind:"V1684_CONFIRMED_ZONE",features:{version:"ATR_ER_V1685",barriers:1,er:.6,stop_atr:1,target_atr:2},target_receipt:{source_id:"z:"+key,source_kind:"OPPOSING_ZONE",side:-1,confirmed_ms:ms-20,received_ms:ms-10,native_level:12,native_rounded_tp:12}};
 x.frozen=[x.symbol,x.event_id,x.signal_id,x.side,x.entry,x.stop,x.tp,x.order_type];if(origin.startsWith("ALTERNATIVE_"))x.current_rejection_reason="ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN";return x;
}
function history(key,ms,kind="NATIVE_EXECUTION"){
 const x=frame(key,ms,"NATIVE_BASE");return {...x,evidence_kind:kind,execution_scope:"PAPER_NATIVE",fill_order_proven:true,execution_size_verified:true,fill_id:"f:"+key,fill_ms:ms+1,fill_price:10,filled_contracts:1,terminal_id:"t:"+key,full_terminal:true,cost_complete:true,first_event_ms:ms+100,observed_through_ms:ms+200,settled_ms:ms+300,known_ms:ms+400,first_outcome:"TP",path_complete:true,first_order_proven:true};
}
function run(c,rows,override={}){
 const source=JSON.parse(JSON.stringify(c)),copy=JSON.parse(JSON.stringify(rows));
 const opts={verifyCandidate:(key,ms)=>key===source.candidate_id&&ms===source.decision_ms?source:null,verifyHistory:(key,ms)=>copy.find(x=>x.candidate_id===key&&x.known_ms===ms),...override};
 return evaluate(c,rows,opts);
}
test("native settled first-barrier receipts separate from touch-only",()=>{
 const c=frame("now",10000000),a=history("a",1000000),b=history("b",3000000),p=history("p",5000000,"PRICE_TOUCH_PROXY");
 b.first_outcome="SL";const r=run(c,[a,b,p]);
 assert.equal(r.native.n,2);assert.equal(r.native.counts.TP,1);assert.equal(r.native.counts.SL,1);assert.equal(r.price_touch_only.n,1);assert.equal(r.status,"HISTORICAL_REACHABILITY_EVIDENCE_NOT_ADMISSION");assert.equal(r.admitted,false);assert.equal(r.pnl,null);
});
test("future settlement or receipt never matched",()=>{
 const c=frame("now",10000000),a=history("a",1000000);a.known_ms=c.decision_ms;
 const r=run(c,[a]);assert.equal(r.status,"UNKNOWN");assert.equal(r.excluded.CAUSAL_RECEIPT_UNKNOWN,1);
});
test("duplicate and overlap excluded without choosing winners",()=>{
 const c=frame("now",10000000),a=history("dup",1000000),b=history("b",3000000),d=history("d",3100000);a.first_outcome="SL";
 const r=run(c,[a,JSON.parse(JSON.stringify(a)),b,d]);assert.equal(r.native.n,0);assert.equal(r.excluded.DUPLICATE_EVENT,2);assert.equal(r.excluded.OVERLAPPING_EVENT,2);
});
test("unverified barrier and unverified native size stay unknown",()=>{
 const c=frame("now",10000000),a=history("a",1000000),b=history("b",3000000);
 a.first_order_proven=false;b.execution_size_verified=false;const r=run(c,[a,b]);
 assert.equal(r.native.n,0);assert.equal(r.excluded.FIRST_BARRIER_UNKNOWN,1);assert.equal(r.excluded.EXECUTION_UNKNOWN,1);
});
test("native target identity, provenance cannot be relabelled",()=>{
 const c=frame("now",10000000),a=history("a",1000000);c.origin="NATIVE_BASE";
 assert.equal(run(c,[a]).reason,"NATURAL_TARGET_SOURCE_UNKNOWN");
 c.origin="ALTERNATIVE_BASE";c.target_receipt.received_ms=c.decision_ms+1;
 assert.equal(run(c,[a]).reason,"NATURAL_TARGET_SOURCE_UNKNOWN");
 c.target_receipt.received_ms=c.decision_ms-1;c.frozen[6]=13;
 assert.equal(run(c,[a]).reason,"NATURAL_TARGET_SOURCE_UNKNOWN");
});
test("touch without execution or synthetic analogue aggregate never admits",()=>{
 const c=frame("now",10000000),p=history("p",1000000,"PRICE_TOUCH_PROXY");
 const r=run(c,[p,{n:99,p_tp:.9}]);assert.equal(r.native.n,0);assert.equal(r.price_touch_only.n,1);assert.equal(r.status,"UNKNOWN");assert.equal(r.admitted,false);assert.equal(r.pnl,null);
});
test("actual authenticated current rejection required for comparison",()=>{
 const c=frame("now",10000000),a=history("a",1000000);
 delete c.current_rejection_reason;let r=run(c,[a]);assert.equal(r.current_categorical,null);assert.equal(r.reason,"CURRENT_REJECTION_SOURCE_UNKNOWN");assert.equal(r.native.n,0);
 c.current_rejection_reason="ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN";r=run(c,[a]);assert.equal(r.current_categorical,c.current_rejection_reason);assert.equal(r.native.n,1);
});
test("distinct native events sharing a fill or terminal are excluded",()=>{
 const c=frame("now",10000000),a=history("a",1000000),b=history("b",3000000),d=history("d",5000000),e=history("e",7000000);
 b.fill_id=a.fill_id;e.terminal_id=d.terminal_id;const r=run(c,[a,b,d,e]);
 assert.equal(r.native.n,0);assert.equal(r.excluded.DUPLICATE_EXECUTION_ID,4);assert.equal(r.status,"UNKNOWN");
});
