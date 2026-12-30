/**
 * Read-only native PAPER autopsy: 8 actual ledger closures at 09:13 Kyiv.
 * Usage: node research/atlas_day_native_exit.mjs DIRECTORY
 * DIRECTORY contains exact authorized public runtime state samples named <SHA>.json.
 * No network actions and no runtime writes. MFE/MAE chart bounds exclude partial
 * open bar and closing stop bar; postexit full M1 bars only, fixed 240m horizon,
 * SL-first for same bar. Postexit TP touch after an initial TP was already reached
 * is not evidence of a missed profit. All comparator outcomes are chart scenarios,
 * not observed exchange fills. Never extrapolate 48m censor to a full horizon.
 */
import fs from "node:fs";
import path from "node:path";
const CUTOFF="86b5bc7486fec24c897dd4d3ee392f7c330e419b";
const MANIFEST=[
  {
    "sha": "d1ef37911d7907b89ef3f2f915001614305d9092",
    "date": "2026-12-28T14:51:56Z",
    "symbols": [
      "NEAR_USDT",
      "APT_USDT",
      "ORDI_USDT"
    ]
  },
  {
    "sha": "c339a5eb863d2e6c12c97ffe371f12f516d52a60",
    "date": "2026-12-28T15:57:54Z",
    "symbols": [
      "NEAR_USDT",
      "APT_USDT",
      "ORDI_USDT"
    ]
  },
  {
    "sha": "299ec1a31fb8ff9ef5db71c20207c6bec4907cd2",
    "date": "2026-12-28T17:03:57Z",
    "symbols": [
      "NEAR_USDT",
      "APT_USDT",
      "ORDI_USDT"
    ]
  },
  {
    "sha": "618bda5d74ac6b291ad2ab1784daa7d734b40b8f",
    "date": "2026-12-28T18:09:53Z",
    "symbols": [
      "NEAR_USDT",
      "APT_USDT",
      "ORDI_USDT"
    ]
  },
  {
    "sha": "74445ef057bc5a4ba9466f209f6f5c72c2efecca",
    "date": "2026-12-28T19:16:24Z",
    "symbols": [
      "NEAR_USDT",
      "APT_USDT",
      "ORDI_USDT"
    ]
  },
  {
    "sha": "192c8728a274bb79483aa0aca6f225a575f41067",
    "date": "2026-12-28T20:21:50Z",
    "symbols": [
      "NEAR_USDT",
      "APT_USDT",
      "ORDI_USDT"
    ]
  },
  {
    "sha": "371380a2e46bde8a38ab76f606bd622e83d231dd",
    "date": "2026-12-28T21:27:53Z",
    "symbols": [
      "NEAR_USDT",
      "APT_USDT",
      "ORDI_USDT"
    ]
  },
  {
    "sha": "ccc5273bb79536887ad2062ccdc1e9e608dacfec",
    "date": "2026-12-28T22:33:53Z",
    "symbols": [
      "NEAR_USDT",
      "APT_USDT",
      "ORDI_USDT"
    ]
  },
  {
    "sha": "5b714229d43286901f0350a9c89b186ada76d5bf",
    "date": "2026-12-28T23:39:52Z",
    "symbols": [
      "NEAR_USDT",
      "APT_USDT",
      "ORDI_USDT"
    ]
  },
  {
    "sha": "79f7b79465b09820e1e66ca4147325473a88b52f",
    "date": "2026-12-29T00:29:57Z",
    "symbols": [
      "NEAR_USDT",
      "APT_USDT",
      "ORDI_USDT"
    ]
  },
  {
    "sha": "1dbbc44faf766fc7f7fa4c74295f0d52abc79ed0",
    "date": "2026-12-29T11:42:00Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "8425bfb00b9082426fe94693c8eec8669f786a48",
    "date": "2026-12-29T12:48:01Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "fb501848ffa2d258384962c2c1ad319f5f7de338",
    "date": "2026-12-29T13:53:53Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "87114334df0784e8aa4e1ea76d4438441a06637d",
    "date": "2026-12-29T14:59:57Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "6211d6970b1f6a360157a45853fcc7a44ea5b852",
    "date": "2026-12-29T16:06:14Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "5fa3d460cc90d50ba9ae44b04cc21c159f152180",
    "date": "2026-12-29T17:11:50Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "eb0efcfb17c3c70bdceb4c8df515f59a1cde7e8b",
    "date": "2026-12-29T18:17:54Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "56656cddbff78efe16773132dc17ddd22ac263e4",
    "date": "2026-12-29T19:23:55Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "a8e1646dc4c047b833f97230952878ff09b3f3f9",
    "date": "2026-12-29T20:29:53Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "c131beeb335026cfee7184b55fb46fd33dd955da",
    "date": "2026-12-29T21:36:13Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "0d439b57c92aea2de74bf8da5dccb4a3d21a7b36",
    "date": "2026-12-29T22:41:56Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "948c80bda97897e07c6acd036f4515eb0c59580b",
    "date": "2026-12-29T23:47:53Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "768d097b433a2765dc52368c6f3c1ab89b33c089",
    "date": "2026-12-30T00:53:52Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "15bbe08b996fc47ad45837f09cd137066e5c2f8e",
    "date": "2026-12-30T01:59:54Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "da91cc0ceef3370c60cf430d07174ab80bc09078",
    "date": "2026-12-30T03:06:09Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "9729bcbaeea9ba89b2fa59d476b77dc3237a3668",
    "date": "2026-12-30T04:11:56Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "5731931958134a009f7a9a74882878b7ad12a60e",
    "date": "2026-12-30T05:17:48Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "e04c743c78f374010dde4d0f28fb32374b1d2e06",
    "date": "2026-12-30T06:23:52Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  },
  {
    "sha": "86b5bc7486fec24c897dd4d3ee392f7c330e419b",
    "date": "2026-12-30T07:13:55Z",
    "symbols": [
      "NEAR_USDT",
      "ETH_USDT",
      "LINK_USDT"
    ]
  }
];
function nativeExitAudit(x,snaps){
 const symbols=new Set(x.closed_history.map(a=>a.symbol));
 let maps={},conflicts=[];
 const seen=new Set();
 for(let s of snaps){
   if(seen.has(s.sha))throw Error("Duplicate snapshot");
   seen.add(s.sha);
   if(s.t>x.updated_ts||s.scan>x.scan_started_ts)throw Error("Future source");
   for(let a of s.data){
     if(!symbols.has(a.s))continue;
     let m=maps[a.s]??=new Map();
     for(let q of a.bars){let t=q[0];
       if(!q.every(Number.isFinite)||t%60000||t+60000>s.scan||q[3]<=0||q[3]>Math.min(q[1],q[4])||q[2]<Math.max(q[1],q[4]))throw Error("Invalid source bar");
       if(!m.has(t))m.set(t,q);
       else if(m.get(t)!==null&&JSON.stringify(m.get(t))!==JSON.stringify(q)){m.set(t,null);conflicts.push([a.s,t])}
     }
   }
 }
 function windows(map,start,end){let rows=[],missing=[];for(let t=Math.ceil(start/60000)*60000;t+60000<=end;t+=60000){let q=map.get(t);if(q)rows.push(q);else missing.push(t)}return {rows,missing}}
 let out=[],ids=new Set();
 for(let a of x.closed_history){
   let id=JSON.stringify([a.symbol,a.trade_id??null,a.opened_ts,a.closed_ts]);if(ids.has(id))throw Error("Duplicate closure");ids.add(id);
   let map=maps[a.symbol],row={symbol:a.symbol,placed:a.placed_ts,opened:a.opened_ts,closed:a.closed_ts,route:a.route_name||a.v167_route,kind:a.route,side:a.side,entry:a.entry,exit:a.exit,SL:a.initial_stop,TP:a.tp,risk:a.risk,net:a.net_usd,netR:a.net_r,grossR:a.gross_r,reason:a.reason,origin:a.close_origin,quality:a.quality,peakR:a.peak_r,atr_pct:a.atr_pct??null,regime:a.regime,activation:a.v1712_adaptive_lock?.activation_r??null,peakNet:a.v1713_runner_state?.peak_net_usd??null,initialTargetReached:a.v1713_runner_state?.initial_target_reached??null,realizedMfeGrossCapture:a.peak_r>0&&a.gross_r>0?a.gross_r/a.peak_r:null,realizedPeakNetCapture:a.v1713_runner_state?.peak_net_usd>0?a.net_usd/a.v1713_runner_state.peak_net_usd:null};
   if(map&&Number.isFinite(a.risk)&&a.risk>0&&(a.side===1||a.side===-1)){
     let w=windows(map,a.opened_ts,a.closed_ts-1),risk=a.risk,s=a.side,e=a.entry;
     let adv=w.rows.map(q=>s*(e-(s===1?q[3]:q[2]))/risk),fav=w.rows.map(q=>s*((s===1?q[2]:q[3])-e)/risk);
     row.inside={n:w.rows.length,missing:w.missing.length,mfeLower:w.rows.length?Math.max(0,...fav):null,maeLower:w.rows.length?Math.max(0,...adv):null};
     let end=Math.min(x.scan_started_ts,a.closed_ts+240*60000),p=windows(map,a.closed_ts,end),first=null,firstGap=p.missing[0]??Infinity;
     for(let q of p.rows){if(q[0]>=firstGap)break;let sl=s*((s===1?q[3]:q[2])-a.initial_stop)<=0,tp=s*((s===1?q[2]:q[3])-a.tp)>=0;if(sl||tp){first={status:sl?"SL":"TP",time:q[0]+60000,both:sl&&tp};break;}}
     let contiguous=p.rows.filter(q=>q[0]<firstGap);
     row.post={n:p.rows.length,missing:p.missing.length,coverageFull:end>=a.closed_ts+240*60000&&p.missing.length===0,first:first||{status:p.missing.length?"UNKNOWN_GAP":end>=a.closed_ts+240*60000?"TIMEOUT":"CENSORED"},maxFollowR:contiguous.length?Math.max(...contiguous.map(q=>s*((s===1?q[2]:q[3])-a.entry)/risk)):null,minFollowR:contiguous.length?Math.min(...contiguous.map(q=>s*((s===1?q[3]:q[2])-a.entry)/risk)):null,postexitMaxMoreR:contiguous.length?Math.max(0,...contiguous.map(q=>s*((s===1?q[2]:q[3])-a.exit)/risk)):null,lastObservedR:contiguous.length?s*(contiguous.at(-1)[4]-e)/risk:null};
   }out.push(row)
 }
 return {snapshot_n:snaps.length,mapCounts:Object.fromEntries(Object.entries(maps).map(([k,v])=>[k,v.size])),conflicts,out}
}
function selfTest(){
 const z=60000,ledger={updated_ts:6*z,scan_started_ts:6*z,closed_history:[{symbol:'X',side:1,entry:100,exit:101,initial_stop:98,tp:104,risk:2,opened_ts:z,closed_ts:3*z,gross_r:.5,net_r:.4,peak_r:1}]};
 const s={sha:"fixture",t:5*z,scan:5*z,data:[{s:"X",bars:[[z,100,101,99,100],[2*z,100,101,99,101],[3*z,101,105,97,101]]}]};
 let a=nativeExitAudit(ledger,[s]).out[0];if(a.inside.n!==1||a.post.first.status!=="SL"||!a.post.first.both)throw Error("SL-first or boundary");
 let q=structuredClone(s);q.sha="conflict";q.data[0].bars[2][2]=106;let b=nativeExitAudit(ledger,[s,q]);if(b.conflicts.length!==1||b.out[0].post.first.status!=="UNKNOWN_GAP")throw Error("Conflict fail closed");
 let p=structuredClone(s);p.t=7*z;try{nativeExitAudit(ledger,[p]);throw Error("future accepted")}catch(e){if(!String(e).includes("Future source"))throw e}
 console.log("3/3 native exit audit fixtures PASS");
}
if(process.argv[2]==="--self-test"){selfTest();}
else{
 const dir=process.argv[2];if(!dir)throw Error("Provide snapshot directory or --self-test");
 const read=sha=>JSON.parse(fs.readFileSync(path.join(dir,sha+".json"),"utf8"));
 const x=read(CUTOFF);
 const snaps=MANIFEST.map(r=>{const s=read(r.sha);return {sha:r.sha,date:r.date,t:s.updated_ts,scan:s.scan_started_ts,data:s.instruments.filter(a=>r.symbols.includes(a.symbol)).map(a=>({s:a.symbol,bars:(a.chart_candles_1m||[]).filter(q=>q.t*1000+60000<=s.scan_started_ts).map(q=>[q.t*1000,q.o,q.h,q.l,q.c])}))}});
 console.log(JSON.stringify(nativeExitAudit(x,snaps),null,2));
}
