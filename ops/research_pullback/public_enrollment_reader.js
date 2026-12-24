// OFF prospective source reader. No scanner, order, account mutation or network.
// Caller must fetch state from authenticated immutable Git commit, not HEAD path.
const POLICY="ALFA_NATIVE_FUNDED_REPRICE_M1_1BAR_SHADOW_V1";
const SESSION="ALFA_PAPER_CLEAN_START_20261223_V2";
const sha=/^[a-f0-9]{40}$/;
const price=x=>typeof x==="number"&&Number.isFinite(x)&&x>0;
const clock=x=>Number.isSafeInteger(x)&&x>0;
const nonempty=x=>typeof x==="string"&&x.length>0;
function freezePublicSnapshot(state,source_sha){
 if(!sha.test(source_sha)||state?.main_summary?.financial_session?.id!==SESSION||
    state?.main_profile!=="V168_PROFIT_5_7"||!clock(state.updated_ts)||
    state.updated_ts!==state?.main_summary?.decision_audit?.asof_ts||
    !Array.isArray(state.instruments))throw Error("SOURCE_UNKNOWN");
 const ts=state.updated_ts;
 const counts={NO_NATIVE_SIGNAL:0,UNKNOWN_GEOMETRY:0,UNKNOWN_NATIVE_FINAL_RECEIPT:0};
 const pending=[];
 for(const r of state.instruments){
  if(!nonempty(r.signal_id)||!nonempty(r.signal_event_key)||![1,-1].includes(r.side)){counts.NO_NATIVE_SIGNAL++;continue;}
  if(!nonempty(r.symbol)||!nonempty(r.setup)||!clock(r.signal_known_ts)||
     r.signal_known_ts>ts||![r.entry,r.stop,r.tp].every(price)||
     r.side*(r.entry-r.stop)<=0||r.side*(r.tp-r.entry)<=0){counts.UNKNOWN_GEOMETRY++;continue;}
  // Display row cannot attest native origin, actual final refusal, funded quantity,
  // full gates or execution. Keep a pending descriptor; never enroll as a pair.
  counts.UNKNOWN_NATIVE_FINAL_RECEIPT++;
  pending.push({event_id:r.signal_event_key,signal_id:r.signal_id,symbol:r.symbol,
   setup:r.setup,side:r.side,entry:r.entry,stop:r.stop,tp:r.tp,
   signal_known_ts:r.signal_known_ts,source_asof:ts});
 }
 const a=state.main_summary.decision_audit;
 return {source_sha,source_asof:ts,policy:POLICY,counts,pending,
  enrolled:[],execution:null,pnl:null,
  observation:{raw:a.raw_candidates,variants:a.target_count,pool:a.pool_count,
   admitted:a.admitted_count,unknown_size:a.executable_size_unavailable,
   target_outcomes:{...a.target_outcomes}}};
}
function nextPublicSnapshot(previous,state,source_sha){
 const current=freezePublicSnapshot(state,source_sha);
 if(current.source_sha===previous.source_sha||current.source_asof<=previous.source_asof)
    throw Error("NOT_NEW_SOURCE");
 // Public absence is neither no-entry final proof nor settled result.
 return {previous_source_sha:previous.source_sha,current,
  paired_outcome:null,status:previous.enrolled.length===0?"NO_ENROLLMENT":"AWAIT_NATIVE_RECEIPTS"};
}

module.exports={freezePublicSnapshot,nextPublicSnapshot};
