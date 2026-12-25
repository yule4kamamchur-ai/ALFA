// Research-only adapter for PR57. No I/O, writer, trading gate or scheduler.
// readAuthenticated must independently read and verify the entire immutable
// stage/bundle, policy and native context; never just echo supplied objects.
const {observe}=require("./alfa_alt_horizon_private_sidecar_off");
const VERSION="ALFA_ALT_HORIZON_RECEIPT_PRODUCER_OFF_V1";
const SHA=(x,n)=>typeof x==="string"&&x.length===n&&/^[a-f0-9]+$/.test(x)&&!/^0+$/.test(x);
const ms=x=>Number.isSafeInteger(x)&&x>0;
const clk=x=>Array.isArray(x)&&x.length===2&&x.every(ms);
const before=(a,b)=>clk(a)&&clk(b)&&a[0]<=b[0]&&a[1]<=b[1];
const id=x=>typeof x==="string"&&x.length>0;
function canonical(x){
 if(Array.isArray(x))return x.map(canonical);
 if(x&&typeof x==="object")return Object.fromEntries(Object.keys(x).sort().map(k=>[k,canonical(x[k])]));
 if(x===null||typeof x==="boolean"||typeof x==="string"||typeof x==="number"&&Number.isFinite(x))return x;
 throw Error("NON_JSON");
}
const exact=(a,b)=>JSON.stringify(canonical(a))===JSON.stringify(canonical(b));
function produce(stage_sha256,target_id,history,{readAuthenticated,verifyHistory}={}){
 const out={version:VERSION,status:"UNKNOWN",reason:"AUTHENTICATED_SOURCE_UNKNOWN",missing:[],admitted:false,pnl:null,verdict:null};
 try {
  if(!SHA(stage_sha256,64)||!id(target_id)||typeof readAuthenticated!=="function")return out;
  // Only the independently authenticated immutable snapshot, not a caller's
  // candidate or guessed receipts, is allowed to supply these fields.
  const b=readAuthenticated(stage_sha256,target_id);
  if(b?.stage_sha256!==stage_sha256||b.row?.target_id!==target_id)return out;
  const {row,alt,bar,policy,native_context}=b;
  const i=row.identity,s=row.source;
  const a=alt?.targets?.[target_id],source=a?.target_source,f=a?.features,raw=a?.raw_signal,q=bar?.quotes?.[i?.symbol];
  const absent=(ok,code)=>{if(!ok)out.missing.push(code);};
  absent(i&&s&&row.outcome==="ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN"&&SHA(row.variant_id,64)&&
   ["ALTERNATIVE_BASE","ALTERNATIVE_EXT"].includes(s.primary_target_origin),"NATIVE_ALT_ROW_UNKNOWN");
  absent(a&&a.target_id===target_id&&a.variant_id===row.variant_id&&a.event_id===row.event_id&&a.signal_id===i?.signal_id&&
   a.origin===s?.primary_target_origin&&a.target_kind===s?.target_kind&&exact(a.frozen,row.frozen)&&
   a.native_rounded_tp===i?.tp&&SHA(a.source_receipt_sha256,64),"ALT_RECEIPT_BINDING_UNKNOWN");
  absent(SHA(b.source_build,40)&&ms(b.source_run)&&alt?.source_build===b.source_build&&bar?.source_build===b.source_build&&
   alt?.source_run===b.source_run&&bar?.source_run===b.source_run&&bar?.native_asof===b.stage_asof_ms&&before(bar?.capture_started,bar?.capture_finished),"BAR_ENVELOPE_UNKNOWN");
  const records=bar?.records;
  const refs=(x,known)=>Array.isArray(x)&&x.length>0&&new Set(x).size===x.length&&
   x.every(k=>SHA(k,64)&&records?.[k]?.symbol===i?.symbol&&before(records[k].known,known));
  absent(source&&SHA(source.source_id,64)&&source.symbol===i?.symbol&&ms(source.confirmed_ms)&&
   source.confirmed_ms<=source.input_decode_receipt_clock?.[0]&&before(source.input_decode_receipt_clock,source.input_known_clock)&&
   before(source.input_known_clock,source.observed_clock)&&before(source.observed_clock,a?.target_assembly)&&
   refs(source.input_receipt_ids,source.input_known_clock),"NATURAL_TARGET_SOURCE_UNKNOWN");
  absent(f?.status==="OBSERVED"&&f.values?.version==="ATR_ER_V1685"&&refs(f.input_receipt_ids,f.computed)&&
   before(a?.target_assembly,f.computed),"ATR_ER_SOURCE_UNKNOWN");
  absent(raw?.event_id===row.event_id&&raw?.signal_known_ts===s?.signal_known_ts&&ms(s?.signal_known_ts)&&
   raw.actual_raw_observed?.[0]>=s.signal_known_ts&&before(raw.actual_raw_observed,a?.target_assembly),"RAW_RECOGNITION_UNKNOWN");
  absent(bar?.targets?.[target_id]?.symbol===i?.symbol&&exact(bar?.targets?.[target_id]?.target_known,a?.target_assembly)&&
   a?.rejection?.reason===row.outcome&&before(f?.computed,a.rejection.actual_observed)&&
   before(a.rejection.actual_observed,bar?.capture_finished),"TARGET_REJECTION_CLOCK_UNKNOWN");
  // Native st.context is NOT the optional alternative-trend public frame.
  // This record must be externally authenticated to the exact native event.
  absent(native_context?.event_id===row.event_id&&native_context?.variant_id===row.variant_id&&
   native_context?.regime===row.context?.htf_state&&before(native_context?.known_clock,a?.target_assembly),"NATIVE_CONTEXT_UNKNOWN");
  absent(q?.symbol===i?.symbol&&q?.native_quote_ms===s?.quote_ts&&ms(s?.quote_ts)&&
   q.status==="OBSERVED_TICKER_RESPONSE_WITH_TRADE_CLOCK"&&ms(q.receive?.[0])&&s.quote_ts<=q.receive[0]&&
   before(q.receive,q.applied)&&before(q.applied,a?.target_assembly),"QUOTE_RECEIPT_UNKNOWN");
  absent(id(policy?.id)&&[15,60,240,1080].includes(policy?.horizon_min)&&ms(policy?.registered_ms)&&
   policy.registered_ms<=Math.min(s?.signal_known_ts,raw?.actual_raw_observed?.[0]),"HORIZON_POLICY_UNKNOWN");
  if(out.missing.length)return {...out,reason:out.missing[0]};
  const w={stage_sha256,target_id,variant_id:row.variant_id,event_id:row.event_id,source_receipt_sha256:a.source_receipt_sha256,
   horizon_policy_id:policy.id,horizon_policy_registered_ms:policy.registered_ms,horizon_min:policy.horizon_min,
   signal_known_ts:s.signal_known_ts,signal_received_ms:raw.actual_raw_observed[0],
   target_assembly_ms:a.target_assembly[0],features_known_ms:f.computed[0],context_known_ms:native_context.known_clock[0],
   quote_received_ms:q.receive[0],rejection_decision_ms:a.rejection.actual_observed[0],regime:native_context.regime,
   atr:f.atr,features:f.values,current_rejection_reason:row.outcome,
   target_receipt:{source_id:source.source_id,source_kind:source.source_kind,side:source.side,
   confirmed_ms:source.confirmed_ms,received_ms:source.input_known_clock[0],native_level:source.native_level,native_rounded_tp:a.native_rounded_tp}};
  // All witness fields above come from the authenticated exact bundle.
  // Bind to its canonical identities; no fallback to public bars or model outcomes.
  const result=observe({...b,row,witness:w},history,{
   verifyStageRow:(sh,rt,asof,done,tid)=>sh===stage_sha256&&rt===b.runtime_sha&&asof===b.stage_asof_ms&&done===b.stage_completed_ms&&tid===target_id?row:null,
   verifyTargetWitness:(sh,tid,vid)=>sh===stage_sha256&&tid===target_id&&vid===row.variant_id?w:null,
   verifyHistory
  });
  return {...out,status:result.status,reason:result.reason,verdict:result.verdict};
 }catch{return out;}
}
// Native stage projection. The independent reader must attest SHA, seal,
// source build/run, committed public runtime SHA and stage completion. The
// existing Python economic_source.source_record owns that verification;
// this function never treats its caller-supplied material as verification.
// No native context or policy may be inferred from the alternate trend frame.
function produceStage(stage_sha256,target_id,history,{readVerifiedStage,readVerifiedContext,readVerifiedPolicy,verifyHistory}={}){
 const readAuthenticated=(sha,tid)=>{
  if(typeof readVerifiedStage!=="function")return null;
  const proof=readVerifiedStage(sha),st=proof?.stage,ident=st?.ident,d=st?.decisions,p=st?.market_provenance;
  if(proof?.stage_sha256!==sha||!SHA(proof.runtime_sha,40)||!ms(proof.stage_completed_ms)||
   ident?.repo_id!==1503999681||ident.repo!=="yule4kamamchur-ai/ALFA"||ident.ref!=="refs/heads/main"||
   ident.workflow!==ident.repo+"/.github/workflows/alfa-paper.yml@refs/heads/main"||ident.attempt!==1||
   !SHA(ident.build,40)||!ms(ident.run)||d?.ordinary_run!==ident.run||d?.asof_ts!==st.ts||
   d?.version!=="ALFA_SEGMENT_NATIVE_SOURCE_OBSERVATION_V2"||d?.candidate_receipts?.status!=="OBSERVED"||
   !Array.isArray(d.candidate_receipts.rows)||d.candidate_receipts.rows.length>10000)return null;
  const rows=d.candidate_receipts.rows.filter(r=>r.target_id===tid);
  if(rows.length!==1)return null;
  const row=rows[0];
  return {stage_sha256:sha,runtime_sha:proof.runtime_sha,stage_completed_ms:proof.stage_completed_ms,
   stage_asof_ms:st.ts,source_build:ident.build,source_run:ident.run,row,alt:p?.alt_target_receipts_v1,
   bar:p?.bar_receipts_v1,native_context:typeof readVerifiedContext==="function"?readVerifiedContext(sha,tid,row.variant_id):null,
   policy:typeof readVerifiedPolicy==="function"?readVerifiedPolicy(sha,tid,row.variant_id):null};
 };
 return produce(stage_sha256,target_id,history,{readAuthenticated,verifyHistory});
}
module.exports={produce,produceStage};
