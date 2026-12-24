// OFF historical price-only projection from independently verified public
// immutable ALFA runtime snapshots. Never a native target, fill, PnL or gate.
// This fixed 15-minute diagnostic is not a fitted or preregistered strategy.
const VERSION="ALFA_PUBLIC_ARCHIVE_PRICE_PATH_OFF_V1", MINUTE=60000, HORIZON=15;
const REPO="yule4kamamchur-ai/ALFA", WORKFLOW=".github/workflows/alfa-paper.yml";
const sha=x=>typeof x==="string"&&/^[a-f0-9]{40}$/.test(x)&&!/^0+$/.test(x);
const num=x=>typeof x==="number"&&Number.isFinite(x);
const ms=x=>Number.isSafeInteger(x)&&x>=1e12&&x<1e13;
function boundDate(s){
 if(typeof s!=="string"||!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(s))return null;
 const t=Date.parse(s);return ms(t)?t:null;
}
function bundle(ref,reader){
 // Reader is the existing independent source authority, not a caller echo:
 // it must bind exact runtime commit, state blob and success workflow run.
 // This code has no I/O and does not implement that authority.
 if(!sha(ref)||typeof reader!=="function")return null;
 const x=reader(ref),s=x?.state,r=x?.run;
 if(x?.ref!==ref||x.repository_full_name!==REPO||x.repository_id!==1503999681||!sha(x.blob)||x.commit_author!=="github-actions[bot]"||
   r?.repository_id!==1503999681||!sha(r.head_sha)||r?.status!=="completed"||r?.conclusion!=="success"||
   r?.run_attempt!==1||!["schedule","workflow_dispatch"].includes(r.event)||r.path!==WORKFLOW||
   !Number.isSafeInteger(r.id)||r.id<=0||s?.health?.run_id!==String(r.id)||
   s.health.source!=="GITHUB_ACTIONS"||s.health.run_attempt!=="1"||
   s.health.status!=="OK"||s.main_status!=="OK"||s.main_profile!=="V168_PROFIT_5_7"||
   s.main_summary?.mode!=="PAPER_SEPARATE_ACCOUNT"||s.main_summary?.asof_ts!==s.updated_ts||
   s.alfa_runtime?.project!=="ALFA"||s.alfa_runtime?.mode!=="PAPER"||
   s.alfa_runtime?.instance!=="87ce9395a35a493788c238a09162ebd1"||s.exchange!=="MEXC"||
   !ms(s.updated_ts)||!Array.isArray(s.instruments)||s.instruments.length>10)return null;
 const start=boundDate(r.created_at),end=boundDate(r.updated_at),commit=boundDate(x.commit_created_at);
 if(start===null||end===null||commit===null||!(start<=s.updated_ts&&s.updated_ts<commit+1000&&commit<=end&&start<=end))return null;
 // GitHub metadata is second precision. Use the next second as the upper
 // bound, not candle close time or an invented receive-clock reading.
 return {x,s,known_ms:Math.max(commit,end)+1000};
}
function row(b,symbol){
 const rows=b.s.instruments.filter(x=>x?.symbol===symbol);
 return rows.length===1?rows[0]:null;
}
function bars(row,asof){
 const result=new Map(),xs=row?.chart_candles_1m;
 if(!Array.isArray(xs)||xs.length>120)return null;
 let last=0;
 for(const b of xs){
  if(!Number.isSafeInteger(b?.t)||b.t<=last||b.t%60!==0||!ms(b.t*1000)||
    b.t*1000+MINUTE>asof||![b.o,b.h,b.l,b.c,b.v].every(num)||
    !(0<b.l&&b.l<=Math.min(b.o,b.c)&&Math.max(b.o,b.c)<=b.h&&b.v>=0))return null;
  last=b.t;result.set(b.t*1000,b);
 }
 return result;
}
function preview(x){
 const p=x?.v168_best_potential;
 if(!p||x.status!=="WATCH"||x.phase!==null||x.signal_id!==null||x.signal_event_key!==null||
    !["ALTERNATIVE_BASE","ALTERNATIVE_EXT"].includes(p.primary_target_origin)||
    p.target_kind!=="V1684_CONFIRMED_ZONE"||p.reason!=="ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN"||
    p.final_admission_status!=="NOT_EVALUATED"||!["MARKET","LIMIT"].includes(p.order_type)||
    typeof p.route!=="string"||![1,-1].includes(p.side)||
    ![p.entry,p.stop,p.tp].every(v=>num(v)&&v>0)||p.side*(p.entry-p.stop)<=0||p.side*(p.tp-p.entry)<=0)return null;
 return p;
}
function evaluatePricePath(source_sha,observation_sha,symbol,history_cutoff_ms,{readVerifiedRuntime}={}){
 const out={version:VERSION,horizon_min:HORIZON,status:"UNKNOWN",reason:"ARCHIVE_AUTHORITY_UNKNOWN",
   evidence_kind:"PRICE_TOUCH_PROXY_ONLY",native_target_provenance:"UNKNOWN",event_id:null,admitted:false,execution:null,pnl:null,
   source_sha:null,observation_sha:null,source_blob:null,observation_blob:null,
   source_known_ms:null,path_start_ms:null,path_end_ms:null,path_known_ms:null,bar_count:null,entry_touch_count:null,outcome:null};
 try{
  if(!ms(history_cutoff_ms)||typeof symbol!=="string"||!/^([A-Z0-9]+)_USDT$/.test(symbol)||source_sha===observation_sha)return out;
  const a=bundle(source_sha,readVerifiedRuntime),b=bundle(observation_sha,readVerifiedRuntime);
  if(!a||!b)return out;
  Object.assign(out,{source_sha,observation_sha,source_blob:a.x.blob,observation_blob:b.x.blob,source_known_ms:a.known_ms,path_known_ms:b.known_ms});
  // No outcome may be consumed from a snapshot published at/after the supplied
  // cutoff. A caller must separately provide the exact signal-known cutoff
  // for a real causal candidate; a runtime as-of is retrospective only.
  if(!(a.known_ms<b.known_ms&&b.known_ms<history_cutoff_ms))return {...out,reason:"ARCHIVE_NOT_PRIOR_KNOWN"};
  const p=preview(row(a,symbol));if(!p)return {...out,reason:"PUBLISHED_ALT_PREVIEW_UNKNOWN"};
  const start=Math.ceil(a.known_ms/MINUTE)*MINUTE,end=start+HORIZON*MINUTE;
  Object.assign(out,{path_start_ms:start,path_end_ms:end});
  if(b.s.updated_ts<end)return {...out,reason:"HORIZON_NOT_COMPLETE"};
  const known=bars(row(b,symbol),b.s.updated_ts),prior=bars(row(a,symbol),a.s.updated_ts);
  if(!known||!prior)return {...out,reason:"BAR_SOURCE_UNKNOWN"};
  for(const [t,x] of prior){const y=known.get(t);if(y&&["o","h","l","c","v"].some(k=>x[k]!==y[k]))return {...out,reason:"ARCHIVE_BAR_CONFLICT"};}
  const path=[];for(let t=start;t<end;t+=MINUTE){const x=known.get(t);if(!x)return {...out,reason:"M1_PATH_GAP"};path.push(x);}
  let touched=false,entries=0,first=null,first_ms=null;
  for(const x of path){
   const entry=x.l<=p.entry&&p.entry<=x.h;
   if(entry)entries++;
   if(first!==null)continue;
   const tp=p.side===1?x.h>=p.tp:x.l<=p.tp,sl=p.side===1?x.l<=p.stop:x.h>=p.stop;
   if(!touched){
    if(!entry)continue;
    touched=true;
    // Minute OHLC cannot establish entry-vs-barrier ordering on the touch bar.
    if(tp||sl){first="AMBIGUOUS";first_ms=x.t*1000;}
   }else if(tp||sl){first=tp&&sl?"AMBIGUOUS":tp?"TP_TOUCH_FIRST":"SL_TOUCH_FIRST";first_ms=x.t*1000;}
  }
  return {...out,status:"HISTORICAL_PUBLISHED_GEOMETRY_PRICE_PROXY",reason:"NO_NATIVE_SOURCE_OR_EXECUTION_RECEIPT",
    bar_count:path.length,entry_touch_count:entries,outcome:first??(touched?"TIMEOUT":"ENTRY_NOT_TOUCHED"),first_bar_ms:first_ms};
 }catch{return out;}
}
module.exports={evaluatePricePath};