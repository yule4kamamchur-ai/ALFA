#!/usr/bin/env node
// Offline research only. Usage: node research/hf_pr207_blocker_replay.mjs <dir> [start ISO] [end ISO]
// dir contains authorized, independently fetched immutable runtime snapshots named <sha>.json.
// No network, no PAPER state writes. Output a JSON report. No real trades or executable fill claim.
import fs from 'node:fs';
import path from 'node:path';
import {createHash} from 'node:crypto';
const sha=s=>createHash('sha256').update(s,'utf8').digest('hex');
const inc=(o,k,n=1)=>{o[k]=(o[k]||0)+n;};
const has=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);
function replay(a,map,ttl=60,horizon=240){const get=t=>map[a.sym+"|"+(t/1000)]?.k;const start=Math.ceil(a.time/60000)*60000,part=Math.floor(a.time/60000)*60000;const hitSL=k=>a.side===1?k[3]<=a.S:k[2]>=a.S;const hitTP=k=>a.side===1?k[2]>=a.T:k[3]<=a.T;const limitTouch=k=>a.side===1?k[3]<=a.E-a.tick+1e-10:k[2]>=a.E+a.tick-1e-10;const out=(status,time=null,fill=null,exit=null)=>({status,time,fill,exit});const slExit=k=>a.side===1?Math.min(a.S,k[1]):Math.max(a.S,k[1]);if(![a.E,a.S,a.T,a.tick].every(x=>Number.isFinite(x)&&x>0)||a.side*(a.E-a.S)<=0||a.side*(a.T-a.E)<=0)return out("UNKNOWN_GEOMETRY");let fill=a.order==="MARKET"?a.time:null,from=start;
if(part!==start){const k=get(part);if(!k)return out("CENSORED_START");if(a.order==="LIMIT"&&limitTouch(k))return out("UNKNOWN_PLACEMENT_PARTIAL_MINUTE");if(a.order==="MARKET"&&(hitSL(k)||hitTP(k)))return out("UNKNOWN_ENTRY_PARTIAL_MINUTE",part,fill);}
if(a.order==="LIMIT"){const expiry=a.time+ttl*60000;let t=start;for(;t+60000<=expiry;t+=60000){const k=get(t);if(!k)return out("CENSORED_TTL");if(!limitTouch(k))continue;fill=t;from=t+60000;if(a.side===1?k[1]<=a.S:k[1]>=a.S)return out("UNKNOWN_FILL_BAR_GAP",t,fill);if(hitSL(k))return out("SL",t,fill,a.S);if(hitTP(k))return out("UNKNOWN_FILL_BAR_TARGET",t,fill);break;}
if(fill===null){if(t<expiry){const k=get(t);if(!k)return out("CENSORED_TTL");if(limitTouch(k))return out("UNKNOWN_TTL_PARTIAL_MINUTE",t);}return out("LIMIT_TTL_NO_CHART_FILL",expiry);}}
else if(a.order!=="MARKET")return out("UNKNOWN_ORDER");
let end=fill+horizon*60000;
for(let t=from;t+60000<=end;t+=60000){const k=get(t);if(!k)return out("CENSORED_POST_FILL",t,fill);if(hitSL(k))return out("SL",t,fill,slExit(k));if(hitTP(k))return out("TP",t,fill,a.T);}
return out("TIMEOUT_240M",end,fill);}
// Fail closed: missing candles, exact causal partial boundaries, strict chart-only fill witness,
// both-touch SL-first. Fixed 240m mark is a sensitivity, not ALFA's native exit policy.
function economics(a,z,map){
  let gross=z.status==='TP'?a.rr:z.status==='SL'?a.side*(z.exit-a.E)/Math.abs(a.E-a.S):null;
  let mark=gross;
  if(z.status==='TIMEOUT_240M'){
    const t=Math.floor(z.time/60000)*60000-60000;
    const k=map[a.sym+'|'+t/1000]?.k;
    if(k)mark=a.side*(k[4]-a.E)/Math.abs(a.E-a.S);
  }
  const r12=.0012*a.E/Math.abs(a.E-a.S),r16=.0016*a.E/Math.abs(a.E-a.S);
  const previewUSD=z.status==='TP'&&Number.isFinite(a.plannedTP)?a.plannedTP:
    z.status==='SL'&&z.exit===a.S&&Number.isFinite(a.plannedRisk)?-a.plannedRisk:null;
  return {...z,grossR:gross,netR12:gross===null?null:gross-r12,netR16:gross===null?null:gross-r16,
    simulatedUSD:previewUSD,markGrossR:mark,markNetR12:mark===null?null:mark-r12,markNetR16:mark===null?null:mark-r16};
}
function summarize(rows){
  const groups={};
  for(const x of rows){
    const a=groups[x.why]??={n:0,ready:0,win:0,net12:0,net16:0,gain12:0,loss12:0,outcomes:{},plannedUSD_n:0,plannedUSD_TP_SL:0,adverse_stop_gap_n:0};
    a.n++;inc(a.outcomes,x.status);if(x.status==='SL'&&x.exit!==x.S)a.adverse_stop_gap_n++;if(x.simulatedUSD!==null){a.plannedUSD_n++;a.plannedUSD_TP_SL+=x.simulatedUSD;}
    if(x.markNetR12!==null){a.ready++;a.net12+=x.markNetR12;a.net16+=x.markNetR16;if(x.markNetR12>0){a.win++;a.gain12+=x.markNetR12}else{a.loss12-=x.markNetR12}}
  }
  return Object.entries(groups).map(([k,v])=>({k,...v,pf12:v.loss12?v.gain12/v.loss12:null,ev12:v.ready?v.net12/v.ready:null}));
}
function analyze(snapshots,start,end){
 const aggregate={cycles:0,raw:0,allowed:0,geometries:0,terminal_observations:0,omitted:0,observer_errors:0,counts:{},generation:{},checks:{},jit:{},unique_signals:0,unique_event_routes:0};
 const signalSet=new Set(),eventSet=new Set(),signalReason={},firstSignal={},map={},conflicts=new Set(),candidates=[],manifest=[],builds=new Set();
 let m1rows=0;
 const sorted=snapshots.filter(({x})=>x.updated_ts>=start&&x.updated_ts<=end).sort((a,b)=>a.x.updated_ts-b.x.updated_ts);
 const seen=new Set();
 for(const {sha:commit,x} of sorted){
  if(seen.has(x.updated_ts))throw Error('duplicate runtime timestamp '+x.updated_ts);
  seen.add(x.updated_ts);manifest.push({sha:commit,updated_ts:x.updated_ts});
  const m=x.main_summary,d=m.clean_path_diagnostics||{};
  const build=m.decision_audit?.native_dna_ab_receipts?.source_build_sha||'UNKNOWN';builds.add(build);
  aggregate.cycles++;aggregate.raw+=m.decision_audit?.raw_candidates||0;aggregate.omitted+=d.omitted||0;aggregate.observer_errors+=d.observer_errors||0;
  const rows=(d.records||[]).filter(r=>r.scope==='ALLOWED');
  for(const a of rows){
   aggregate.allowed++;inc(aggregate.generation,a.generation_reason);aggregate.geometries+=a.entries_after_retry||0;
   if(a.signal_sha256)signalSet.add(a.signal_sha256);if(a.event_sha256)eventSet.add(a.event_sha256+'|'+a.canonical_route);
   const first=firstSignal[a.signal_sha256]??={time:x.updated_ts,reasons:new Set()};
   const out=a.target_outcomes?.clean||{};
   for(const[k,v]of Object.entries(out)){inc(aggregate.counts,k,v);aggregate.terminal_observations+=v;if(a.signal_sha256)(signalReason[k]??=new Set()).add(a.signal_sha256);if(first.time===x.updated_ts)first.reasons.add(k);}
   for(const vs of Object.values(a.checks||{}))for(const[k,v]of Object.entries(vs||{}))inc(aggregate.checks,k,v);
  }
  for(const j of m.primary_depth_final_gate?.jit_records||[])inc(aggregate.jit,j.requote_reject||j.reason||'PASS');
  for(const a of x.instruments||[]){
   for(const q of a.chart_candles_1m||[]){
    const k=[q.t,q.o,q.h,q.l,q.c,q.v];if(!Number.isFinite(q.t)||q.t*1000<start-60000||q.t*1000+60000>x.scan_started_ts)continue;
    const id=a.symbol+'|'+k[0],old=map[id];m1rows++;
    if(!has(map,id))map[id]={k,sha:commit};
    else if(old!==null&&JSON.stringify(old.k)!==JSON.stringify(k)){map[id]=null;conflicts.add(id);}
   }
   const b=a.v168_best_potential,rec=b?.tp_next_structural_receipt;
   if(!rec?.identity||b.tp_mode!=='NEXT_STRUCTURAL_RR'||!rec.decision_ms)continue;
   const[sym,event,signal,side,E,S,T,order]=rec.identity;
   if(!(sym===a.symbol&&side===b.side&&E===b.entry&&S===b.stop&&T===b.tp&&order===b.order_type))continue;
   let rawsignal=signal;
   // Causal native suffix constructed in mexc_asset_dna_v171.py:319.
   if(order==='LIMIT'){const idx=signal.lastIndexOf(':DNA:');if(idx>0&&Number(signal.slice(idx+5))===E)rawsignal=signal.slice(0,idx);}
   const matching=rows.filter(r=>r.symbol===sym&&r.canonical_route===b.route&&r.signal_sha256===sha(rawsignal)&&r.event_sha256===sha(event)&&r.side===side&&r.nearest_targets?.some(n=>n.order_type===order&&Math.abs(n.gross_rr-b.rr)<1e-8));
   if(matching.length!==1)continue;
   const r=matching[0],out=r.target_outcomes?.clean||{};
   let why=b.final_admission_reason||b.reason||b.admission;
   if(!(out[why]>0)){if(b.eligible&&Object.keys(out).length===1&&out.ADMITTED===1)why='ADMITTED';else continue;}
   const j=(m.primary_depth_final_gate?.jit_records||[]).filter(j=>(j.requote_reject||j.reason)&&j.event_sha256===sha(JSON.stringify(event))&&j.symbol===sym&&j.side===side&&j.order_type===order);
   const jitWhy=why==='ALFA_PRIMARY_DEPTH_UNKNOWN'&&j.length===1&&r.clean_targets===1?(j[0].requote_reject||j[0].reason):null;
   candidates.push({sha:commit,time:rec.decision_ms,sym,event:sha(event),signal:sha(rawsignal),route:b.route,side,E,S,T,order,why,jitWhy,rr:b.rr,tick:a.tick,quote:a.quote_ts,plannedRisk:b.planned_loss_usd,plannedTP:b.net_tp_usd});
  }
 }
 aggregate.unique_signals=signalSet.size;aggregate.unique_event_routes=eventSet.size;
 aggregate.signal_reason_counts=Object.fromEntries(Object.entries(signalReason).map(([k,s])=>[k,s.size]));
 aggregate.first_signal_cycle_counts={};for(const e of Object.values(firstSignal))for(const k of e.reasons)inc(aggregate.first_signal_cycle_counts,k);
 const unique=new Map();for(const a of candidates){const key=JSON.stringify([a.signal,a.sym,a.side,a.E,a.S,a.T,a.order]);if(!unique.has(key))unique.set(key,a);}
 const blocked=[...unique.values()].filter(a=>a.why!=='ADMITTED').map(a=>({...a,...economics(a,replay(a,map),map)}));
 const dedupEvents=new Map();for(const a of blocked){const key=JSON.stringify([a.event,a.route,a.why]);if(!dedupEvents.has(key))dedupEvents.set(key,a);}
 return {builds:[...builds],manifest,aggregate,m1:{rows:m1rows,unique:Object.keys(map).length,conflicts:[...conflicts]},exact:{matched:candidates.length,unique:unique.size,blocked:blocked.length},by_unique_geometry:summarize(blocked),by_first_event_route_reason:summarize([...dedupEvents.values()]),by_jit_exact_bound:summarize(blocked.filter(x=>x.jitWhy).map(x=>({...x,why:x.jitWhy})))};
}
function selftest(){
 const m=(sym,t,o,h,l,c)=>({[sym+'|'+t/1000]:{k:[t/1000,o,h,l,c,1]}});
 const a={sym:'X',time:60000,order:'LIMIT',side:1,E:100,S:98,T:103,tick:0.1,rr:1.5};
 // Touch at entry is not strict fill; a subsequent full bar through one tick can fill.
 let map={...m('X',60000,101,102,100,101),...m('X',120000,101,102,99.8,100),...m('X',180000,100,104,97,102)};
 if(replay(a,map).status!=='SL')throw Error('strict tick and SL-first');
 map={...m('X',60000,101,104,99.8,101)};
 if(replay(a,map).status!=='UNKNOWN_FILL_BAR_TARGET')throw Error('fill bar ambiguity');
 const b={...a,time:61000};
 if(replay(b,map).status!=='UNKNOWN_PLACEMENT_PARTIAL_MINUTE')throw Error('partial placement');
 if(replay(a,{}).status!=='CENSORED_TTL')throw Error('missing data');
 // Adverse stop gap after known MARKET start; never assume an exact stop fill.
 const c={...a,order:'MARKET'};let mg=m('X',60000,96,97,95,96);
 const gap=replay(c,mg);if(gap.status!=='SL'||gap.exit!==96||economics(c,gap,mg).grossR!==-2)throw Error('adverse stop gap');
 if(replay(a,mg).status!=='UNKNOWN_FILL_BAR_GAP')throw Error('LIMIT gap through fill and stop');
 console.log('6/6 replay edge fixtures PASS');
}
if(process.argv[2]==='--selftest'){selftest();}
else if(!process.argv[2])throw Error('Supply immutable snapshot directory or --selftest');
else{
 const dir=process.argv[2],start=Date.parse(process.argv[3]||'2026-12-29T11:41:00Z'),end=Date.parse(process.argv[4]||'2026-12-30T05:00:00Z');
 const snapshots=fs.readdirSync(dir).filter(f=>/^[0-9a-f]{40}\.json$/.test(f)).map(f=>({sha:f.slice(0,40),x:JSON.parse(fs.readFileSync(path.join(dir,f),'utf8'))}));
 console.log(JSON.stringify(analyze(snapshots,start,end),null,2));
}
