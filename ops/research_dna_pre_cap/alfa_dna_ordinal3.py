"""ALFA PAPER OFF: one generic displaced LIMIT ordinal3 structural comparison.
Pinned native source slices are code-only. No orders, account mutation, data
fetch, SL/TP fitting, new target class, fee override or policy activation.
A is exact native cap2; B differs by one detached stopping literal after a
structurally valid deduplicated append. Only ST_M1_SHORT_PULLBACK is in scope.
A/B stock market admission path and all risk/final monetary gates remain native.
Actual economics require separately authenticated native funded size/gate and
lifecycle receipts; this adapter does not treat structural targets as fills.
"""
import copy,hashlib,json,math
from statistics import mean
from decimal import Decimal,ROUND_CEILING,ROUND_FLOOR
from contextvars import ContextVar
from types import SimpleNamespace

VERSION="ALFA_DNA_GENERIC_ORDINAL3_OFF_1"
ENGINE_PIN="3c38b6c871e15cae15d705f91831a8ba71273e39"
PACK_SHA256="1d22db2a7930a7a104d1e176bf1ad8963f5613f873b1a5159e0a9546d2a73af8"
ROUTE="ST_M1_SHORT_PULLBACK"
STEPS=(60000,300000,900000,3600000,14400000)
ASSETS=("SOL_USDT","LINK_USDT","LTC_USDT","APT_USDT","ORDI_USDT","SUI_USDT","NEAR_USDT")
CAPS=(240,200,160,120,100)
NEEDLE="if len(out)>=2:break"

def require(ok,reason):
    if not ok:raise ValueError(reason)
def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)
def digest(x):return hashlib.sha256(canonical(x).encode()).hexdigest()
def sha40(x):
    return type(x) is str and len(x)==40 and any(c!="0" for c in x) and all(c in "0123456789abcdef" for c in x)
def number(x):
    return type(x) in (int,float) and math.isfinite(x)
def ts(x):return type(x) is int and 10**12<=x<10**13
def proof(grants,role,x):
    return type(grants) is frozenset and (role,digest(x)) in grants

class FrozenEnv:
    """Only the exact decision-scope fee and native TTL inputs, never OS secrets."""
    def __init__(self,x):self.x=copy.deepcopy(x)
    def getenv(self,k,default=None):
        return self.x[k] if k in self.x and self.x[k] is not None else default

def _compile(pack,path,names,ns):
    f=pack["files"][path]["snippets"]
    # This is only reviewed exact source bytes pinned by PACK_SHA256.
    exec(compile("\n\n".join(f[n] for n in names),"<ALFA-pinned "+path+">","exec"),ns)
    return ns

def build_native(source_pack,env):
    """Compile just the exact reviewed pure native slices, not the scanner or state.
    No arbitrary caller code: one fixed SHA binds every input snippet and blob pin.
    """
    require(type(source_pack) is bytes and hashlib.sha256(source_pack).hexdigest()==PACK_SHA256,"PINNED_NATIVE_SOURCE_MISMATCH")
    pack=json.loads(source_pack)
    require(pack.get("source_commit")==ENGINE_PIN and pack.get("schema")=="ALFA_DNA_ORDINAL3_NATIVE_SLICES_1","PINNED_NATIVE_SCHEMA_MISMATCH")
    o=FrozenEnv(env)
    direction=_compile(pack,"mexc_direction.py",("contiguous","scale","closed_prefix"),{"mean":mean})
    geometry=_compile(pack,"mexc_geometry.py",("directional_round",),{"Decimal":Decimal,"ROUND_CEILING":ROUND_CEILING,"ROUND_FLOOR":ROUND_FLOOR})
    cost=_compile(pack,"mexc_opportunity.py",("rates","cost_r"),{"math":math,"os":o})
    common={**{k:direction[k] for k in ("contiguous","scale","closed_prefix")}, "directional_round":geometry["directional_round"],"rates":cost["rates"],"cost_r":cost["cost_r"],"math":math}
    potential=_compile(pack,"mexc_potential_v1684.py",("STEPS","complete","zones","levels"),dict(common))
    dna=_compile(pack,"mexc_asset_dna_v171.py",("POLICY","SCHEMA_PREFIX","H1_STOP_MIN","_pivots","asset_class","schema","tag","enabled","displaced"),{**common,"complete":potential["complete"],"os":o})
    original=pack["files"]["mexc_asset_dna_v171.py"]["snippets"]["displaced"]
    require(original.count(NEEDLE)==1,"NATIVE_CAP_SEAM_CHANGED")
    expanded=dict(dna)
    changed=original.replace(NEEDLE,"if len(out)>=3:break")
    # Original native function object and globals remain untouched.
    exec(compile(changed,"<ALFA OFF generic ordinal3 detached>","exec"),expanded)
    recovery=_compile(pack,"mexc_profit_v167.py",("recover_ok",),{"closed_prefix":direction["closed_prefix"]})
    ip=_compile(pack,"alfa_target10_shadow.py",("_POLICY","current_policy"),{"ContextVar":ContextVar})
    target=_compile(pack,"mexc_profit_v168.py",("TP_BANDS","DYNAMIC_BANDS","PRIMARY_TARGET_ID_FIELDS",
        "PRIMARY_TARGET_ORIGIN","PRIMARY_TARGET_FROZEN","RESEARCH_ROUTES","schema_for","potential_schema","tp_band","tag_target","potential_targets"),
        {**common,"potential":SimpleNamespace(levels=potential["levels"]),"independent_shadow":SimpleNamespace(current_policy=ip["current_policy"])})
    gate=_compile(pack,"mexc_signal_gate_v176.py",("_flag","_num","enabled","ttl_enabled","settings","apply_ttl"),{"math":math,"os":o})
    return SimpleNamespace(enabled=dna["enabled"],asset_class=dna["asset_class"],research_routes=target["RESEARCH_ROUTES"],
                           stock=dna["displaced"],expanded=expanded["displaced"],recover=recovery["recover_ok"],
                           target=target["potential_targets"],tag=dna["tag"],ttl=gate["apply_ttl"])

def _bars(scope):
    out=[]
    q=scope["series"];now=scope["decision_ms"]
    require(type(q) is list and len(q)==len(STEPS),"SERIES_SOURCE_UNKNOWN")
    for rows,step,cap in zip(q,STEPS,CAPS):
        require(type(rows) is list and len(rows)<=cap,"SERIES_BOUNDS_UNKNOWN")
        prev=0;arr=[]
        for b in rows:
            t=b["ts"];k=b["known_ms"]
            require(ts(t) and ts(k) and t%step==0 and prev<t and t+step<=k<=now
                 and all(number(b[j]) for j in ("open","high","low","close","volume"))
                 and 0<b["low"]<=min(b["open"],b["close"])<=max(b["open"],b["close"])<=b["high"] and b["volume"]>=0,"SERIES_CAUSAL_OR_GEOMETRY_UNKNOWN")
            arr.append(SimpleNamespace(**{j:b[j] for j in ("ts","open","high","low","close","volume")}))
            prev=t
        out.append(arr)
    return tuple(out)

def _env(scope,symbol):
    x=scope["environment"]
    prefix=symbol.replace("_USDT","")
    allowed={f"MEXC_{p}{n}" for p in ("",prefix+"_") for n in ("TAKER_FEE_RATE","MAKER_FEE_RATE","SLIPPAGE_RATE")}
    allowed.add("BZU_V171_ASSET_DNA")
    allowed.update("BZU_V176_"+n for n in ("GATE","TTL","LIMIT_TTL_MIN","LIMIT_TTL_MAX","MAX_SIGNAL_AGE_MIN",
       "SPREAD_RATIO","SPREAD_MAX_BPS","DEPTH_QTY_ADVERSE","DEPTH_COUNT_ADVERSE","TRADE_ADVERSE","TRADE_MIN_COUNT","FLOW_REQUIRED"))
    require(type(x) is dict and set(x)<=allowed and all(v is None or type(v) is str for v in x.values()),"NATIVE_FEE_TTL_SCOPE_UNKNOWN")
    # For actual receipt scopes the independent prepared-input grant verifies
    # that all omitted settings were actually absent (native defaults).
    return x

def _prepare(scope,grants):
    now=scope["decision_ms"];c=scope["prepared"];q=scope["quote"];z=scope["zones"];zknown=scope["zone_actual_known_ms"]
    pop=scope.get("population")
    require(pop in ("SYNTHETIC_ONLY","PAPER_RECEIPTS","DETACHED_REPLAY") and scope.get("source_commit")==ENGINE_PIN
         and sha40(scope.get("runtime_ref")) and sha40(scope.get("source_blob")) and type(scope.get("run_id")) is int and scope["run_id"]>0
         and type(scope.get("instance")) is str and scope["instance"] and ts(now) and ts(scope.get("prepared_known_ms"))
         and scope["prepared_known_ms"]<=now,"SOURCE_ID_OR_CLOCK_UNKNOWN")
    if pop!="SYNTHETIC_ONLY":require(proof(grants,"NATIVE_PREPARED_INPUT",scope),"ACTUAL_PREPARED_SOURCE_NOT_ATTESTED")
    require(type(c) is dict and c.get("symbol") in ASSETS and type(c.get("side")) is int and c["side"] in (-1,1)
         and c.get("v167_route")==ROUTE and not c.get("v1686_zone") and c.get("status")=="READY" and not c.get("rejection_codes")
         and c.get("order_type") in ("LIMIT","MARKET"),"OUTSIDE_FROZEN_GENERIC_ROUTE")
    prefix=f'{c["symbol"]}:{c["side"]}:EVENT:'
    event=c.get("signal_event_key")
    require(type(event) is str and event.startswith(prefix) and event[len(prefix):].isascii() and event[len(prefix):].isdecimal()
         and type(c.get("signal_id")) is str and c["signal_id"] and ts(c.get("signal_known_ts")) and c["signal_known_ts"]<=scope["prepared_known_ms"]
         and type(c.get("model_schema")) is str and type(c.get("family")) is str,"NATIVE_EVENT_IDENTITY_UNKNOWN")
    require(all(number(c.get(k)) and c[k]>0 for k in ("entry","stop","tp","risk","tick","bid","ask"))
         and c["bid"]<=c["ask"] and type(q) is dict and q.get("symbol")==c["symbol"] and q.get("bid")==c["bid"] and q.get("ask")==c["ask"]
         and ts(q.get("exchange_ts")) and ts(q.get("received_ts")) and q["exchange_ts"]==c.get("quote_ts")
         and q["exchange_ts"]<=q["received_ts"]<=scope["prepared_known_ms"]<=now and now-q["exchange_ts"]<=60000,"CAUSAL_QUOTE_UNKNOWN")
    require(type(z) is list and len(z)<=256 and type(zknown) is list and len(zknown)==len(z),"ZONE_SOURCE_UNKNOWN")
    for r,k in zip(z,zknown):
        require(type(r) is dict and type(r.get("side")) is int and r["side"] in (-1,1) and type(r.get("kind")) is str
             and ts(r.get("known")) and ts(k) and r["known"]<=k<=now
             and number(r.get("low")) and number(r.get("high")) and 0<r["low"]<=r["high"]
             and r.get("step") in STEPS and type(r.get("touches")) is int and r["touches"]>=0,"ZONE_CAUSAL_SOURCE_UNKNOWN")
    u=scope["unfilled"]
    require(scope.get("unfilled_complete") is True and type(u) is list and len(u)<=500
         and all(type(r) is dict and ts(r.get("ts")) and r["ts"]<=now for r in u),"UNFILLED_HISTORY_UNKNOWN")
    return c,now,_bars(scope),z,u,_env(scope,c["symbol"])

def _no_atr(_):
    # Actual native recover_ok must use independently pinned scanner ATR if it
    # reaches that branch. Never substitute a different volatility estimate.
    raise ValueError("NATIVE_RECOVER_ATR_REQUIRED")

def _target_view(x):
    return {k:x.get(k) for k in ("signal_id","signal_event_key","entry","stop","tp","risk","order_type","rr",
                                 "primary_target_origin","primary_target_frozen","target_kind","limit_ttl_min","v171_entry")}

def _compare(source_pack,scope,*,grants=frozenset(),native_atr=None,private_handoff=False):
    try:
        c,now,series,zones,unfilled,env=_prepare(scope,grants)
        require(native_atr is None,"NATIVE_SCANNER_ATR_UNPINNED")
        native=build_native(source_pack,env)
        require(native.enabled() and native.asset_class(c["symbol"])=="ALT" and ROUTE not in native.research_routes,
                "NATIVE_DNA_LANE_NOT_ENABLED")
        a,why_a=native.stock(copy.deepcopy(c),copy.deepcopy(series),copy.deepcopy(zones),now)
        b,why_b=native.expanded(copy.deepcopy(c),copy.deepcopy(series),copy.deepcopy(zones),now)
        require(type(a) is list and type(b) is list and len(a)<=2 and len(b)<=3 and len(a)<=len(b)
             and canonical(a)==canonical(b[:len(a)]) and why_a==why_b,"A_STOCK_PREFIX_PARITY_FAILURE")
        require(len(b)<=len(a)+1 and (len(b)==len(a) or len(a)==2),"B_ORDINAL_BOUND_FAILURE")
        require(why_a!="V171_H1_STRUCTURE_UNAVAILABLE","NATIVE_H1_M5_STRUCTURE_UNKNOWN")
        # Use exact original recovery input scope and only naturally selected BASE.
        def post(x,private):
            if private is not None:private.append(None)
            relevant=[{**h,"model_schema":x["model_schema"]} for h in unfilled if h.get("v167_route")==ROUTE]
            # No caller callback or inferred ATR: if actual native recovery
            # reaches the ATR branch, this scope has no pinned scanner ATR.
            accepted=native.recover(copy.deepcopy(x),copy.deepcopy(relevant),now,copy.deepcopy(series[0]),_no_atr,c["ask"] if x["side"]==1 else c["bid"])
            if not accepted:return {"displaced":_target_view(x),"recovery":"NATIVE_REJECT","natural_base":None,"target_rows":0}
            targets=native.target(copy.deepcopy(x),copy.deepcopy(series),now,copy.deepcopy(zones))
            bases=[v for v in targets if v.get("primary_target_origin")=="NATIVE_BASE" and v.get("v168_tp_band")=="BASE"
                   and v.get("target_kind")=="V1684_CONFIRMED_ZONE"]
            require(len(bases)<=1,"NATIVE_BASE_IDENTITY_AMBIGUOUS")
            natural=None
            if bases:
                v=bases[0];g=[v[k] for k in ("entry","stop","tp","order_type")]
                tagged=native.ttl(native.tag(copy.deepcopy(v)))
                require([tagged[k] for k in ("entry","stop","tp","order_type")]==g
                     and tagged.get("primary_target_origin")=="NATIVE_BASE" and tagged.get("primary_target_frozen")==v.get("primary_target_frozen"),"NATIVE_DOWNSTREAM_GEOMETRY_CHANGED")
                natural=_target_view(tagged)
                if private is not None:private[-1]=copy.deepcopy(tagged)
            return {"displaced":_target_view(x),"recovery":"NATIVE_PASS","natural_base":natural,"target_rows":len(targets),
                    "alternative_rows":sum(v.get("primary_target_origin") in ("ALTERNATIVE_BASE","ALTERNATIVE_EXT") for v in targets)}
        full_A,full_B,full_extra=([],[],[]) if private_handoff else (None,None,None)
        A=[post(x,full_A) for x in a];Bprefix=[post(x,full_B) for x in b[:len(a)]]
        require(canonical(A)==canonical(Bprefix),"A_DOWNSTREAM_PREFIX_PARITY_FAILURE")
        if private_handoff:require(canonical(full_A)==canonical(full_B),"A_FULL_CANDIDATE_PREFIX_PARITY_FAILURE")
        extra=post(b[2],full_extra) if len(b)==3 else None
        if extra:require(extra["displaced"]["signal_event_key"]==c["signal_event_key"]
                         and extra["displaced"]["signal_id"] not in [x["displaced"]["signal_id"] for x in A],"THIRD_NATIVE_EVENT_ALIAS")
        result={"version":VERSION,"active":False,"status":"STRUCTURAL_COMPARISON_ONLY","population":scope["population"],
                "instance":scope["instance"],"symbol":c["symbol"],"side":c["side"],"event_id":c["signal_event_key"],"source_ref":scope["runtime_ref"],
                "stock_displaced_count":len(a),"expanded_displaced_count":len(b),"native_displaced_reason":why_a,"stock_prefix_equal":True,"stock_sha256":digest(a),
                "A":A,"B_additional_ordinal":3 if extra is not None else None,"B_additional":extra,
                "extra_natural_base_structural_rows":int(extra is not None and extra["natural_base"] is not None),
                "reference_gate":"UNKNOWN_NO_AUTHENTICATED_NATIVE_SIZE_RECEIPT",
                "funded_final_gate":"UNKNOWN_NO_AUTHENTICATED_NATIVE_SIZE_RECEIPT",
                "additional_confirmed_funded":0,"admission":None,"execution":None,"pnl":None}
        if private_handoff:
            scope_hash=digest(scope)
            records=[]
            # These are detached derivations of the authenticated prepared source,
            # not observed native final-candidate or placement receipts.
            for ordinal,child in enumerate(full_A+full_extra,1):
                if child is None:continue
                require(child["signal_event_key"]==c["signal_event_key"]
                        and child["symbol"]==c["symbol"] and child["side"]==c["side"]
                        and child["order_type"]=="LIMIT" and child["v167_route"]==ROUTE
                        and child["primary_target_origin"]=="NATIVE_BASE"
                        and child["primary_target_frozen"]==[child[k] for k in
                            ("symbol","signal_event_key","signal_id","side","entry","stop","tp","order_type")],
                        "HANDOFF_NATIVE_IDENTITY_UNKNOWN")
                child_hash=digest(child)
                binding={"prepared_scope_sha256":scope_hash,"ordinal":ordinal,
                         "tagged_full_candidate_sha256":child_hash}
                records.append({"candidate_id":"DNA3:"+digest(binding),
                    "ordinal":ordinal,"candidate_sha256":child_hash,
                    "derivation":binding,
                    "prepared_scope_sha256":scope_hash,
                    "candidate":copy.deepcopy(child)})
            require(len({r["candidate_id"] for r in records})==len(records)
                    and len({r["candidate"]["signal_id"] for r in records})==len(records),"HANDOFF_ALIAS")
            return {"structural":result,"private_candidate_handoff":{
                "schema":"ALFA_DNA3_ECONOMIC_HANDOFF_OFF_1",
                "population":scope["population"],"instance":scope["instance"],
                "runtime_ref":scope["runtime_ref"],"source_blob":scope["source_blob"],
                "source_commit":scope["source_commit"],"run_id":scope["run_id"],
                "decision_ms":now,"prepared_scope_sha256":scope_hash,
                "event_id":c["signal_event_key"],"records":records}}
        return result
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError,RuntimeError) as e:
        return {"version":VERSION,"active":False,"status":"UNKNOWN","reason":str(e)[:160] if type(e) is ValueError else "MISSING_NATIVE_INPUT","additional_confirmed_funded":0,"admission":None,"execution":None,"pnl":None}

def compare(source_pack,scope,*,grants=frozenset(),native_atr=None):
    return _compare(source_pack,scope,grants=grants,native_atr=native_atr)

def compare_for_economics(source_pack,scope,*,grants=frozenset()):
    """Private OFF handoff only; never persist raw candidates publicly.
    Structural gates unchanged. Actual source authenticity remains an
    independent grant and native economics is a separate read-only adapter.
    Unknown input never exports a partial candidate handoff.
    """
    out=_compare(source_pack,scope,grants=grants,private_handoff=True)
    if "structural" not in out:return {"structural":out,"private_candidate_handoff":None}
    return out

def summarize_unique(results):
    require(type(results) is list and len(results)<=256,"UNBOUNDED_RESULTS")
    groups={};unknown=0
    for r in results:
        if type(r) is not dict or r.get("status")!="STRUCTURAL_COMPARISON_ONLY":unknown+=1;continue
        k=(r["population"],r["instance"],r["symbol"],r["side"],r["event_id"])
        groups.setdefault(k,{})[digest(r)]=r
    clean=[next(iter(g.values())) for g in groups.values() if len(g)==1]
    return {"unique_bound_events":len(groups),"conflicting_event_rows":sum(len(g)!=1 for g in groups.values()),
            "unknown_input_rows":unknown,"structural_extra_by_population":{p:sum(r["extra_natural_base_structural_rows"] for r in clean if r["population"]==p)
             for p in ("PAPER_RECEIPTS","DETACHED_REPLAY","SYNTHETIC_ONLY")},
            "actual_additional_confirmed_funded":0,"actual_pnl":None}
