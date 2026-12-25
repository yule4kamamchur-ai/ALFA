// OFF only: causal natural-target historical evidence, never an ALFA admission.
// The legacy potential.analogues() ATR_ER_FIRST_PASSAGE output is a price-touch
// proxy and may not be supplied as a native execution receipt.
const VERSION="ALFA_ALT_NATURAL_HORIZON_EVIDENCE_OFF_V1";
const HORIZONS=[15,60,240,1080];
const ALT=["ALTERNATIVE_BASE","ALTERNATIVE_EXT"];
const OUTCOMES=["TP","SL","BE","OTHER","TIMEOUT"];
const clock=x=>Number.isSafeInteger(x)&&x>0;
const num=x=>typeof x==="number"&&Number.isFinite(x);
const positive=x=>num(x)&&x>0;
const id=x=>typeof x==="string"&&x.length>0;
const exact=(a,b)=>JSON.stringify(stable(a))===JSON.stringify(stable(b));
function stable(x){if(Array.isArray(x))return x.map(stable);if(x&&typeof x==="object")return Object.fromEntries(Object.keys(x).sort().map(k=>[k,stable(x[k])]));if(x===null||["string","boolean"].includes(typeof x)||num(x))return x;throw Error("NON_JSON_RECEIPT");}
function bound(v,key,ms,row){try{return typeof v==="function"&&exact(v(key,ms),row);}catch{return false;}}
function geometry(c){
 if(!c||!id(c.event_id)||!id(c.candidate_id)||!id(c.signal_id)||!id(c.symbol)||!id(c.route)||!["MARKET","LIMIT"].includes(c.order_type)||
    ![1,-1].includes(c.side)||!["TREND","TRANSITION","FLAT"].includes(c.regime)||
    ![c.entry,c.stop,c.tp,c.atr,c.tick].every(positive)||!clock(c.decision_ms)||!HORIZONS.includes(c.horizon_min))return false;
 const d=c.side*(c.entry-c.stop),g=c.side*(c.tp-c.entry),f=c.features;
 const close=(a,b)=>num(a)&&Math.abs(a-b)<=1e-9*Math.max(1,Math.abs(a),Math.abs(b));
 return d>0&&g>0&&f?.version==="ATR_ER_V1685"&&Number.isInteger(f.barriers)&&f.barriers>=0&&f.barriers<=2&&
   num(f.er)&&f.er>=0&&f.er<=1&&close(f.stop_atr,d/c.atr)&&close(f.target_atr,g/c.atr);
}
// Same feature bounds as mexc_potential_v1684.compatible_features.
function compatible(a,b){return a.barriers===b.barriers&&Math.abs(a.er-b.er)<=.25&&["stop_atr","target_atr"].every(k=>.67<=a[k]/b[k]&&a[k]/b[k]<=1.5);}
function natural(c,origins=ALT){
 const z=c.target_receipt;
 return origins.includes(c.origin)&&c.target_kind==="V1684_CONFIRMED_ZONE"&&Array.isArray(c.frozen)&&
    exact(c.frozen,[c.symbol,c.event_id,c.signal_id,c.side,c.entry,c.stop,c.tp,c.order_type])&&
    z&&id(z.source_id)&&["CONFIRMED_SWING","OPPOSING_ZONE"].includes(z.source_kind)&&
    clock(z.confirmed_ms)&&clock(z.received_ms)&&z.confirmed_ms<=z.received_ms&&z.received_ms<=c.decision_ms&&
    positive(z.native_level)&&z.native_rounded_tp===c.tp&&Math.abs(z.native_level-c.tp)<=c.tick+1e-9&&
    (z.source_kind!=="OPPOSING_ZONE"||z.side===-c.side);
}
function receipt(c,h,verify){
 if(!geometry(h)||!natural(h,[...ALT,"NATIVE_BASE","NATIVE_DETECTOR"])||h.event_id===c.event_id||h.candidate_id===c.candidate_id)return "IDENTITY_OR_GEOMETRY_UNKNOWN";
 if(h.symbol!==c.symbol||h.route!==c.route||h.side!==c.side||h.order_type!==c.order_type||h.regime!==c.regime||
    h.horizon_min!==c.horizon_min||!compatible(c.features,h.features))return "CONTEXT_NOT_MATCHED";
 const end=h.decision_ms+h.horizon_min*60000;
 if(!clock(h.first_event_ms)||!clock(h.observed_through_ms)||!clock(h.settled_ms)||!clock(h.known_ms)||
    h.decision_ms>=c.decision_ms||h.first_event_ms<h.decision_ms||h.first_event_ms>end||
    h.observed_through_ms<h.first_event_ms||h.settled_ms<h.first_event_ms||h.known_ms<Math.max(h.settled_ms,h.observed_through_ms)||
    h.known_ms>=c.decision_ms||!bound(verify,h.candidate_id,h.known_ms,h))return "CAUSAL_RECEIPT_UNKNOWN";
 if(!OUTCOMES.includes(h.first_outcome)||h.path_complete!==true||h.first_order_proven!==true||
    (h.first_outcome==="TIMEOUT"&&(h.first_event_ms!==end||h.observed_through_ms<end)))return "FIRST_BARRIER_UNKNOWN";
 if(h.evidence_kind==="PRICE_TOUCH_PROXY")return ["TP","SL","TIMEOUT"].includes(h.first_outcome)?"PRICE_TOUCH_PROXY":"FIRST_BARRIER_UNKNOWN";
 if(h.evidence_kind!=="NATIVE_EXECUTION"||h.execution_scope!=="PAPER_NATIVE"||h.fill_order_proven!==true||h.execution_size_verified!==true||!id(h.fill_id)||!clock(h.fill_ms)||h.fill_ms<h.decision_ms||
    h.fill_ms>h.first_event_ms||h.fill_price!==h.entry||!positive(h.filled_contracts)||!id(h.terminal_id)||
    h.full_terminal!==true||h.cost_complete!==true)return "EXECUTION_UNKNOWN";
 return "NATIVE_EXECUTION";
}
function counts(rows){const out=Object.fromEntries(OUTCOMES.map(k=>[k,0]));for(const r of rows)out[r.first_outcome]++;return {n:rows.length,counts:out,p_tp_beta11:rows.length?(out.TP+1)/(rows.length+2):null};}
function evaluate(candidate,historical,{verifyCandidate,verifyHistory}={}){
 const result={version:VERSION,expected_policy_reason:"ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN",current_categorical:null,admitted:false,pnl:null,
  status:"UNKNOWN",native:counts([]),price_touch_only:counts([]),excluded:{}};
 if(!geometry(candidate)||!natural(candidate)||!bound(verifyCandidate,candidate.candidate_id,candidate.decision_ms,candidate)){
  return {...result,reason:"NATURAL_TARGET_SOURCE_UNKNOWN"};
 }
 if(candidate.current_rejection_reason!==result.expected_policy_reason)return {...result,reason:"CURRENT_REJECTION_SOURCE_UNKNOWN"};
 result.current_categorical=candidate.current_rejection_reason;
 if(!Array.isArray(historical))return {...result,reason:"HISTORY_UNKNOWN"};
 const reject=k=>result.excluded[k]=(result.excluded[k]||0)+1;
 let pre=[];const keys=new Map();
 for(const h of historical){
  let k=receipt(candidate,h,verifyHistory);
  if(!["NATIVE_EXECUTION","PRICE_TOUCH_PROXY"].includes(k)){reject(k);continue;}
  pre.push({h,k});keys.set(h.event_id,(keys.get(h.event_id)||0)+1);
 }
 // Exclude reused native fill or terminal IDs even across distinct event IDs.
 const ids=[new Map(),new Map()];
 for(const {h,k} of pre)if(k==="NATIVE_EXECUTION")["fill_id","terminal_id"].forEach((field,i)=>{const events=ids[i].get(h[field])||new Set();events.add(h.event_id);ids[i].set(h[field],events);});
 pre=pre.filter(x=>{if(x.k==="NATIVE_EXECUTION"&&["fill_id","terminal_id"].some((field,i)=>ids[i].get(x.h[field]).size>1)){reject("DUPLICATE_EXECUTION_ID");return false;}if(keys.get(x.h.event_id)>1){reject("DUPLICATE_EVENT");return false;}return true;});
 // Reject both sides of any overlapping decision/outcome window. Do not choose
 // the more profitable member. Settled time is included conservatively.
 const windows=pre.map(x=>[x.h.decision_ms,Math.max(x.h.decision_ms+x.h.horizon_min*60000,x.h.settled_ms,x.h.observed_through_ms)]);
 pre=pre.filter((x,i)=>{if(windows.some((w,j)=>j!==i&&windows[i][0]<w[1]&&w[0]<windows[i][1])){reject("OVERLAPPING_EVENT");return false;}return true;});
 result.native=counts(pre.filter(x=>x.k==="NATIVE_EXECUTION").map(x=>x.h));
 result.price_touch_only=counts(pre.filter(x=>x.k==="PRICE_TOUCH_PROXY").map(x=>x.h));
 result.status=result.native.n?"HISTORICAL_REACHABILITY_EVIDENCE_NOT_ADMISSION":"UNKNOWN";
 result.reason=result.native.n?"NO_AUDITED_ADMISSION_THRESHOLD_OR_LIVE_RELEASE":"NO_CAUSAL_MATCHED_NATIVE_EXECUTION";
 return result;
}
module.exports={evaluate,compatible};
