const test=require("node:test");
const assert=require("node:assert/strict");
const {freezePublicSnapshot,nextPublicSnapshot}=require("./public_enrollment_reader");
const sha="a".repeat(40),next="b".repeat(40);
function frame(t,rows){
 return {updated_ts:t,main_profile:"V168_PROFIT_5_7",main_summary:{financial_session:{id:"ALFA_PAPER_CLEAN_START_20261223_V2"},decision_audit:{asof_ts:t,raw_candidates:0,target_count:0,pool_count:0,admitted_count:0,executable_size_unavailable:7,target_outcomes:{}}},instruments:rows};
}
test("WATCH/null is missing signal, not realized zero",()=>{
 const result=freezePublicSnapshot(frame(100,[{signal_id:null,side:0}]),sha);
 assert.equal(result.counts.NO_NATIVE_SIGNAL,1);assert.equal(result.enrolled.length,0);
 assert.equal(result.execution,null);assert.equal(result.pnl,null);
});
test("complete display geometry remains pending native proof",()=>{
 const result=freezePublicSnapshot(frame(100,[{symbol:"LINK_USDT",setup:"ST",signal_id:"s",signal_event_key:"e",side:1,entry:10,stop:9,tp:12,signal_known_ts:90}]),sha);
 assert.equal(result.counts.UNKNOWN_NATIVE_FINAL_RECEIPT,1);assert.equal(result.enrolled.length,0);
 assert.equal(result.pending[0].source_asof,100);
});
test("duplicate and time rollback cannot produce paired result",()=>{
 const d0=freezePublicSnapshot(frame(100,[]),sha);
 assert.throws(()=>nextPublicSnapshot(d0,frame(101,[]),sha),/NOT_NEW_SOURCE/);
 assert.throws(()=>nextPublicSnapshot(d0,frame(99,[]),next),/NOT_NEW_SOURCE/);
 assert.equal(nextPublicSnapshot(d0,frame(101,[]),next).paired_outcome,null);
});
test("session or source clock mismatch fail closed",()=>{
 const bad=frame(100,[]);bad.main_summary.financial_session.id="OTHER";
 assert.throws(()=>freezePublicSnapshot(bad,sha),/SOURCE_UNKNOWN/);
 bad.main_summary.financial_session.id="ALFA_PAPER_CLEAN_START_20261223_V2";
 bad.main_summary.decision_audit.asof_ts=99;
 assert.throws(()=>freezePublicSnapshot(bad,sha),/SOURCE_UNKNOWN/);
});
