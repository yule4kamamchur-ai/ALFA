// OFF private sidecar seam for PR57; no native row mutation or writer.
// The exact validated V2 receipt and target witness must be independently read
// from authenticated immutable source; callbacks cannot be self-attestations.
const {evaluate}=require("./alfa_alt_natural_horizon_off");
const VERSION="ALFA_ALT_HORIZON_PRIVATE_SIDECAR_OFF_V1";
const REASON="ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN";
const sha=(x,n)=>typeof x==="string"&&x.length===n&&/^[a-f0-9]+$/.test(x)&&!/^0+$/.test(x);
const clock=x=>Number.isSafeInteger(x)&&x>0;
const id=x=>typeof x==="string"&&x.length>0;
function canonical(x){
 if(Array.isArray(x))return x.map(canonical);
 if(x&&typeof x==="object")return Object.fromEntries(Object.keys(x).sort().map(k=>[k,canonical(x[k])]));
 if(x===null||typeof x==="string"||typeof x==="boolean"||(typeof x==="number"&&Number.isFinite(x)))return x;
 throw Error("NON_JSON_RECEIPT");
}
const exact=(a,b)=>JSON.stringify(canonical(a))===JSON.stringify(canonical(b));
function observe(envelope,history,{verifyStageRow,verifyTargetWitness,verifyHistory}={}){
 const out={version:VERSION,stage_sha256:null,target_id:null,variant_id:null,event_id:null,
   status:"UNKNOWN",reason:"NATIVE_STAGE_UNKNOWN",verdict:null,admitted:false,pnl:null};
 try {
  const {stage_sha256,runtime_sha,stage_asof_ms,stage_completed_ms,row,witness}=envelope;
  if(!sha(stage_sha256,64)||!sha(runtime_sha,40)||!clock(stage_asof_ms)||!clock(stage_completed_ms)||stage_completed_ms<stage_asof_ms||
     !id(row?.target_id)||!sha(row.variant_id,64)||!id(row.event_id)||typeof verifyStageRow!=="function"||
     !exact(verifyStageRow(stage_sha256,runtime_sha,stage_asof_ms,stage_completed_ms,row.target_id),row))return out;
  Object.assign(out,{stage_sha256,target_id:row.target_id,variant_id:row.variant_id,event_id:row.event_id});
  const i=row.identity,s=row.source;
  if(row.outcome!==REASON||!["ALTERNATIVE_BASE","ALTERNATIVE_EXT"].includes(s?.primary_target_origin)||
     s.target_kind!=="V1684_CONFIRMED_ZONE"||row.event_id!==i?.signal_event_key||
     row.funded?.asof!==stage_asof_ms||!row.target_id.startsWith(stage_asof_ms+":"+i.symbol+":target:")||
     !exact(row.frozen,[i.symbol,i.signal_event_key,i.signal_id,i.side,i.entry,i.stop,i.tp,i.order_type]))
     return {...out,reason:"NATIVE_ALT_REJECTION_OR_IDENTITY_UNAVAILABLE"};
  if(!witness||typeof verifyTargetWitness!=="function"||
     !exact(verifyTargetWitness(stage_sha256,row.target_id,row.variant_id),witness)||
     witness.stage_sha256!==stage_sha256||witness.target_id!==row.target_id||witness.variant_id!==row.variant_id||witness.event_id!==row.event_id||
     !sha(witness.source_receipt_sha256,64)||!id(witness.horizon_policy_id))
     return {...out,reason:"TARGET_PROVENANCE_UNKNOWN"};
  const clocks=["signal_known_ts","signal_received_ms","target_assembly_ms","features_known_ms","context_known_ms","quote_received_ms","rejection_decision_ms","horizon_policy_registered_ms"];
  if(!clocks.every(k=>clock(witness[k]))||!clock(s.signal_known_ts)||s.signal_known_ts>stage_asof_ms||witness.signal_known_ts!==s.signal_known_ts||
     witness.signal_received_ms<s.signal_known_ts||witness.signal_received_ms>witness.target_assembly_ms||witness.target_assembly_ms<stage_asof_ms||
     witness.rejection_decision_ms>stage_completed_ms||witness.target_assembly_ms>witness.rejection_decision_ms||
     witness.features_known_ms<witness.target_assembly_ms||witness.features_known_ms>witness.rejection_decision_ms||
     witness.context_known_ms>witness.target_assembly_ms||witness.quote_received_ms>witness.target_assembly_ms||
     !clock(s.quote_ts)||s.quote_ts>witness.quote_received_ms||
     witness.horizon_policy_registered_ms>Math.min(s.signal_known_ts,witness.signal_received_ms)||
     !clock(witness.target_receipt?.received_ms)||witness.target_receipt.received_ms>witness.target_assembly_ms)
     return {...out,reason:"ACTUAL_CAUSAL_RECEIPT_CLOCK_UNKNOWN"};
  if(witness.regime!==row.context?.htf_state||witness.current_rejection_reason!==row.outcome||
     !Number.isInteger(s.v168_barrier_count)||s.v168_barrier_count<0||witness.features?.barriers!==Math.min(2,s.v168_barrier_count))
     return {...out,reason:"NATIVE_FEATURE_OR_REJECTION_BINDING_UNKNOWN"};
  const candidate={candidate_id:row.variant_id,event_id:row.event_id,signal_id:i.signal_id,symbol:i.symbol,
     route:i.v167_route,order_type:i.order_type,side:i.side,regime:witness.regime,entry:i.entry,stop:i.stop,tp:i.tp,
     atr:witness.atr,tick:s.tick,decision_ms:witness.rejection_decision_ms,horizon_min:witness.horizon_min,
     origin:s.primary_target_origin,target_kind:s.target_kind,frozen:row.frozen,target_receipt:witness.target_receipt,
     features:witness.features,current_rejection_reason:row.outcome};
  // Callback binds only the already independently authenticated canonical join;
  // evaluate does not acquire, manufacture, or mutate any source receipt.
  // Signal cutoff is intentionally distinct from the later rejection/evaluation clock.
  // Inspect only receipt clock metadata before passing any historical outcome to the evaluator.
  const history_cutoff_ms=Math.min(s.signal_known_ts,witness.signal_received_ms);
  let history_after_signal_excluded=0,history_unknown_clock_excluded=0;
  const causal=Array.isArray(history)?history.filter(h=>{if(!clock(h?.known_ms)){history_unknown_clock_excluded++;return false;}if(h.known_ms>=history_cutoff_ms){history_after_signal_excluded++;return false;}return true;}):history;
  const causalVerifier=(cid,ms)=>clock(ms)&&ms<history_cutoff_ms&&typeof verifyHistory==="function"?verifyHistory(cid,ms):null;
  const verdict=evaluate(candidate,causal,{verifyCandidate:(cid,ms)=>cid===candidate.candidate_id&&ms===candidate.decision_ms?candidate:null,verifyHistory:causalVerifier});
  return {...out,history_cutoff_ms,rejection_decision_ms:witness.rejection_decision_ms,history_after_signal_excluded,history_unknown_clock_excluded,status:verdict.status,reason:verdict.reason,verdict};
 }catch{return out;}
}
module.exports={observe};
