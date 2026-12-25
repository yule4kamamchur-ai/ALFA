"""Bounded aggregate-only read audit, no runtime state writes or market requests."""
import hashlib,json,os,re,subprocess,sys
from collections import Counter
from urllib.parse import urlencode,quote
from urllib.request import Request,build_opener,HTTPRedirectHandler

REPO="yule4kamamchur-ai/ALFA"
REPO_ID=1503999681
OWNER_ID=286479969
BRANCH="research/market-history-audit-20261225-0700-1200"
ANCHOR="ee595133d7017f62d23952478207c5ad105c5879"
PATH="state/multi_scanner_state.json"
START=1798174800000 # 2026-12-25 05:00 UTC
END=1798192800000   # 2026-12-25 10:00 UTC
MAX_STATES=180
BASE="https://api.github.com/repos/"+REPO
HEX40=re.compile(r"[0-9a-f]{40}")
ORDERS=("MARKET","LIMIT","UNKNOWN")
SCALARS=("raw_observations","raw_known_unique_events","raw_unknown_event_observations",
 "target_observations","target_known_unique_events","target_unknown_event_observations",
 "target_known_unique_variants","target_unknown_variant_observations")
MAPS=("raw_outcomes","dna_variant_observations","dna_market_absence_reasons",
 "target_from_raw_order","funded_preview","stages","outcomes","final_rejection_reasons","native_selected_receipts")
ALT_SCALARS=("target_observations","alt_refusal_observations","known_unique_refused_events",
 "unknown_event_identity_observations","known_unique_refused_variants","unknown_variant_identity_observations",
 "base_attempted_observations","base_unattempted_observations","base_verified_observations",
 "base_unknown_observations","known_unique_base_events","known_unique_base_variants",
 "unknown_base_event_identity_observations","unknown_base_variant_identity_observations")
ALT_MAPS=("all_origins","all_frozen","refused_origins","refused_frozen","refused_target_kinds",
 "source_witness_status","history_status","base_horizon_status","base_horizon_refused_status",
 "base_unique_events_by_status","base_unique_variants_by_status")
class Hold(ValueError):pass
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None
def need(ok,reason):
    if not ok:raise Hold(reason)
def pairs(items):
    d={}
    for k,v in items:
        need(k not in d,"DUPLICATE_JSON_KEY")
        d[k]=v
    return d
def parse(raw):
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in ()).throw(Hold("NONFINITE_JSON")))
def counter_map(v):
    need(type(v) is dict and len(v)<=64 and all(type(k) is str and type(n) is int and 0<=n<=100000 for k,n in v.items()),"MALFORMED_COUNTER")
    out=Counter()
    for k,n in v.items():out[k if re.fullmatch(r"[A-Z_][A-Z0-9_]{0,119}",k) else "UNKNOWN_LABEL"]+=n
    return out
def guard():
    with open(os.environ["GITHUB_EVENT_PATH"],"rb") as f:e=parse(f.read(2_000_000))
    p=e["pull_request"];head=p["head"]
    expected=os.environ["EXPECTED_HEAD_SHA"]
    need(os.environ.get("GITHUB_REPOSITORY")==REPO and os.environ.get("GITHUB_RUN_ATTEMPT")=="1" and os.environ.get("GITHUB_EVENT_NAME")=="pull_request" and os.environ.get("GITHUB_ACTOR_ID")==str(OWNER_ID) and os.environ.get("GITHUB_TRIGGERING_ACTOR")==os.environ.get("GITHUB_ACTOR") and e["action"]=="opened" and e["sender"]["id"]==OWNER_ID and e["repository"]["id"]==REPO_ID and head["repo"]["id"]==REPO_ID and head["repo"]["full_name"]==REPO and head["ref"]==BRANCH and p["base"]["ref"]=="main" and head["sha"]==expected and HEX40.fullmatch(expected),"SCOPE_GUARD")
    need(subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()==expected,"CHECKOUT_SHA")

def aggregate(states,index_shas):
    totals={order:{**{k:0 for k in SCALARS},**{k:Counter() for k in MAPS}} for order in ORDERS}
    alt_total={**{k:0 for k in ALT_SCALARS},**{k:Counter() for k in ALT_MAPS}}
    alt_coverage=Counter();alt_asof=[]
    coverage=Counter();seen_asof=set();observed_asof=[];actual_open=set();actual_closed=set();actual_unknown=Counter()
    for sha,state in states:
        ts=state.get("updated_ts")
        need(type(ts) is int and ts>10**12,"STATE_CLOCK")
        if not START<=ts<=END:coverage["outside_window"]+=1;continue
        if ts in seen_asof:coverage["duplicate_asof"]+=1;continue
        seen_asof.add(ts)
        coverage["in_window"]+=1
        # Keep actual native ledger observations distinct from funnel admission.
        # Use only explicit stable IDs + native order type; no inferred fills.
        if state.get("main_profile")=="V168_PROFIT_5_7":
            active=[]
            for slot in ("oil_slot","cm_slot","metal_slot"):
                group=state.get(slot)
                if type(group) is dict and type(group.get("active_positions")) is list:active.extend(group["active_positions"])
                elif type(group) is dict and type(group.get("active")) is dict:active.append(group["active"])
            for x in active+list(state.get("closed_history") or []):
                if type(x) is not dict:continue
                opened=x.get("opened_ts")
                if type(opened) is not int or not START<=opened<=END:continue
                if x.get("order_type") not in ("MARKET","LIMIT"):actual_unknown["unknown_order_type_observations"]+=1;continue
                if x["order_type"]!="MARKET":continue
                trade=x.get("trade_id")
                if type(trade) is not str or not trade:actual_unknown["unknown_market_trade_identity_observations"]+=1;continue
                if x.get("phase")=="OPEN":actual_open.add(trade)
                if type(x.get("closed_ts")) is int and x["closed_ts"]<=END and x["closed_ts"]>=opened:actual_closed.add(trade)
        summary=state.get("main_summary",{})
        audit=summary.get("decision_audit",{})
        alt=audit.get("alt_origin_audit")
        if type(alt) is not dict:alt_coverage["absent"]+=1
        elif alt.get("version")!="ALFA_PRIMARY_ALT_ORIGIN_COUNTS_V2" or alt.get("status")!="OBSERVED" or summary.get("asof_ts")!=ts:
            alt_coverage["invalid_or_other_version"]+=1
        else:
            vals={k:alt.get(k) for k in ALT_SCALARS}
            if not all(type(n) is int and 0<=n<=100000 for n in vals.values()) or any(type(alt.get(k)) is not dict for k in ALT_MAPS):
                alt_coverage["incomplete"]+=1
            else:
                maps={k:counter_map(alt[k]) for k in ALT_MAPS}
                need(sum(maps["all_origins"].values())==vals["target_observations"] and sum(maps["refused_origins"].values())==vals["alt_refusal_observations"],"ALT_ORIGIN_COUNTS")
                for k,v in vals.items():alt_total[k]+=v
                for k,v in maps.items():alt_total[k].update(v)
                alt_asof.append(ts)
        f=audit.get("market_limit_funnel")
        if type(f) is not dict:coverage["funnel_absent"]+=1;continue
        if f.get("version")!="ALFA_MARKET_LIMIT_CYCLE_FUNNEL_V2" or f.get("scope")!="PRIMARY_PAPER_ONLY" or f.get("status")!="OBSERVED" or f.get("asof_ts")!=ts:
            coverage["funnel_invalid_or_other_version"]+=1;continue
        if any(type(f.get(k)) is not int or f[k]!=0 for k in ("observer_errors","identity_overflow","unmapped_raw_results")):
            coverage["funnel_incomplete"]+=1;continue
        by=f.get("by_raw_and_target_order")
        need(type(by) is dict and set(by)==set(ORDERS),"FUNNEL_ORDER_SCHEMA")
        checked={}
        for order,x in by.items():
            need(type(x) is dict,"FUNNEL_ORDER_SCHEMA")
            vals={k:x.get(k) for k in SCALARS}
            need(all(type(n) is int and 0<=n<=100000 for n in vals.values()),"FUNNEL_SCALAR")
            maps={k:counter_map(x.get(k)) for k in MAPS}
            need(vals["raw_known_unique_events"]+vals["raw_unknown_event_observations"]<=vals["raw_observations"] and vals["target_known_unique_events"]+vals["target_unknown_event_observations"]<=vals["target_observations"] and vals["target_known_unique_variants"]+vals["target_unknown_variant_observations"]<=vals["target_observations"],"FUNNEL_IDENTITY_COUNTS")
            checked[order]=(vals,maps)
        for order,(vals,maps) in checked.items():
            for k,v in vals.items():totals[order][k]+=v
            for k,v in maps.items():totals[order][k].update(v)
        observed_asof.append(ts)
    return {"status":"AGGREGATE_ONLY","anchor":ANCHOR,"start_ms":START,"end_ms":END,
      "indexed_commits":len(index_shas),"index_sha256":hashlib.sha256("\n".join(index_shas).encode()).hexdigest(),
      "coverage":dict(coverage),"observed_cycles":len(observed_asof),"first_observed_ms":min(observed_asof,default=None),
      "last_observed_ms":max(observed_asof,default=None),"counts":totals,
      "global_unique_event_ids":"UNKNOWN_ONLY_PER_CYCLE_AGGREGATES",
      "alt_origin_audit":{"coverage":dict(alt_coverage),"observed_cycles":len(alt_asof),"first_observed_ms":min(alt_asof,default=None),"last_observed_ms":max(alt_asof,default=None),"counts":alt_total,"unique_counts":"SUM_OF_PER_CYCLE_COUNTS_STATUSES_CAN_OVERLAP","ext_policy":"CATEGORICAL_GATE_SEPARATE_FROM_BASE"},
      "actual_market_open_seen_unique":len(actual_open),"actual_market_closed_seen_unique":len(actual_closed),
      "actual_market_open_or_closed_seen_unique":len(actual_open|actual_closed),"actual_market_unknown":dict(actual_unknown),
      "actual_coverage":"PUBLISHED_SNAPSHOTS_ONLY_NOT_INFERRED_FILL"}

def fixture_test():
    # Tiny deterministic aggregate fixture, deliberately no market or ledger data.
    def order(raw=0,target=0):
        return {**{k:0 for k in SCALARS},**{k:{} for k in MAPS},
          "raw_observations":raw,"raw_known_unique_events":raw,
          "target_observations":target,"target_known_unique_events":target,
          "target_known_unique_variants":target}
    by={"MARKET":order(2,1),"LIMIT":order(0,1),"UNKNOWN":order()}
    by["MARKET"]["target_from_raw_order"]={"MARKET":1}
    by["LIMIT"]["target_from_raw_order"]={"MARKET":1}
    by["MARKET"]["raw_outcomes"]={"TARGET_VARIANTS":2}
    alt={**{k:0 for k in ALT_SCALARS},**{k:{} for k in ALT_MAPS},
      "version":"ALFA_PRIMARY_ALT_ORIGIN_COUNTS_V2","status":"OBSERVED",
      "target_observations":2,"all_origins":{"ALTERNATIVE_BASE":1,"ALTERNATIVE_EXT":1},
      "alt_refusal_observations":2,"refused_origins":{"ALTERNATIVE_BASE":1,"ALTERNATIVE_EXT":1}}
    f={"version":"ALFA_MARKET_LIMIT_CYCLE_FUNNEL_V2","scope":"PRIMARY_PAPER_ONLY","status":"OBSERVED",
      "asof_ts":START,"observer_errors":0,"identity_overflow":0,"unmapped_raw_results":0,
      "by_raw_and_target_order":by}
    state={"updated_ts":START,"main_summary":{"asof_ts":START,
        "decision_audit":{"market_limit_funnel":f,"alt_origin_audit":alt}}}
    a=aggregate([("a",state),("b",state),("c",{"updated_ts":START+1}),("d",{"updated_ts":START-1})],["a","b","c","d"])
    need(a["observed_cycles"]==1 and a["coverage"]=={"in_window":2,"duplicate_asof":1,"funnel_absent":1,"outside_window":1}
      and a["counts"]["MARKET"]["raw_observations"]==2 and a["counts"]["LIMIT"]["target_from_raw_order"]["MARKET"]==1
      and a["alt_origin_audit"]["counts"]["refused_origins"]["ALTERNATIVE_EXT"]==1,"FIXTURE_COUNTS")
    try:parse(b'{"a":1,"a":2}')
    except Hold:pass
    else:raise Hold("FIXTURE_DUPLICATE")
    by["MARKET"]["raw_observations"]=-1
    try:aggregate([("a",state)],["a"])
    except Hold:pass
    else:raise Hold("FIXTURE_INVALID")
    need(counter_map({"untrusted raw text":3,"NORMAL":2})=={"UNKNOWN_LABEL":3,"NORMAL":2},"FIXTURE_LABEL_REDACTION")
    print('{"fixture_status":"PASS","fixtures":4}',flush=True)

def main():
    guard()
    fixture_test()
    token=os.environ["GH_TOKEN"]
    need(bool(token),"NO_READ_TOKEN")
    opener=build_opener(NoRedirect)
    calls=0
    def read(path,raw=False):
        nonlocal calls
        need(path.startswith("/") and calls<MAX_STATES+3,"CALL_CAP")
        calls+=1
        req=Request(BASE+path,headers={"Authorization":"Bearer "+token,
            "Accept":"application/vnd.github.raw+json" if raw else "application/vnd.github+json",
            "User-Agent":"ALFA-bounded-history-audit","X-GitHub-Api-Version":"2022-11-28"})
        with opener.open(req,timeout=12) as response:
            need(response.geturl()==BASE+path and response.status==200,"GITHUB_RESPONSE")
            data=response.read(8_388_609)
            need(len(data)<=8_388_608,"BODY_CAP")
        return parse(data)
    commits=[]
    for page in range(1,4):
        params={"sha":ANCHOR,"path":PATH,"since":"2026-12-25T04:59:00Z","until":"2026-12-25T10:00:00Z","per_page":100,"page":page}
        batch=read("/commits?"+urlencode(params))
        need(type(batch) is list and len(batch)<=100,"COMMIT_INDEX")
        for c in batch:
            sha=c.get("sha")
            need(type(sha) is str and HEX40.fullmatch(sha) and sha not in commits,"COMMIT_INDEX")
            commits.append(sha)
            need(len(commits)<=MAX_STATES,"STATE_CAP")
        if len(batch)<100:break
    else:raise Hold("INDEX_PAGE_CAP")
    need(commits and commits[0]==ANCHOR,"INDEX_ANCHOR")
    states=((sha,read("/contents/"+quote(PATH,safe="/")+"?ref="+sha,raw=True)) for sha in commits)
    result=aggregate(states,commits)
    result["github_read_calls"]=calls
    print(json.dumps(result,ensure_ascii=False,separators=(",",":"),allow_nan=False))
if __name__=="__main__":
    try:main()
    except Exception:
        # Never expose raw API error body, token, private fields or traceback.
        print('{"status":"HOLD_READ_OR_VALIDATION_FAILURE","counts":"UNKNOWN"}')
        sys.exit(1)
