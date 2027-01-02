"""Separate PRIVATE OFF pre-cap funded source receipt.
No scanner I/O, order, sizing, budget or slot calls. Copy actual economic
read-set only, preserve absence, exact history summation order and active
position proof. Never attach to public state or strict candidate V2 rows.
A structural sibling captures prepared candidate and provides its exact
same-object digest/raw ID; the two are independently sealed and joined later.
"""
from __future__ import annotations
from contextvars import ContextVar
from contextlib import contextmanager
from copy import deepcopy
import hashlib,json,math,os,re

VERSION="ALFA_PRIVATE_DNA_PRECAP_FUNDED_V2"
_CTX=ContextVar("alfa_private_precap_funded",default=None)
MAX_ROWS=8
MAX_BOOK_BYTES=262144
MAX_RECEIPT_BYTES=524288
ENV_KEYS=("ALFA_PAPER_TARGET10","BZU_SIDE_HEAT","BZU_SIDE_HEAT_STEPS","BZU_V171_ASSET_DNA","BZU_V171_STRICT_RISK","BZU_V180_REHABILITATION")
FEE_NAMES=("TAKER_FEE_RATE","MAKER_FEE_RATE","SLIPPAGE_RATE")
BOOK_FIELDS=("_v168_asof","_v167_slots")
CAP_FIELDS=("deposit_usdt","equity_usdt","balance_usdt","risk_usd","notional_usd","max_leverage","min_leverage","risk_scale","position_margin_usdt","max_trade_risk_usdt","portfolio_risk_usdt","max_positions")
COST_QUOTE_FIELDS=("contract_spec","liquidation_metadata","liquidation_mark","entry_fee_rate","exit_fee_rate","entry_slip_rate","exit_slip_rate","fee_rate","slippage_rate","spread_cost_rate","funding_rate","tick","bid","ask","quote_ts","quote_valid","signal_known_ts","order_type")

def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def digest(x):return hashlib.sha256(canonical(x)).hexdigest()
def _sha(x):return type(x) is str and len(x)==64 and any(ch!="0" for ch in x) and all(ch in "0123456789abcdef" for ch in x)
def _num(x):return type(x) in (int,float) and math.isfinite(x)
def _slot(x):return type(x) is str and len(x)<=80 and re.fullmatch("[a-zA-Z0-9_]+",x) is not None
def _clock(x,now):return type(x) is int and 0<x<=now
def _fail(s,why):
    s["incomplete"]=True
    if why not in s["errors"]:s["errors"].append(why)
    return None

@contextmanager
def capture_funding():
    # Caller has separately authorized private observation; default context OFF.
    state=dict(rows=[],books={},seen=set(),incomplete=False,errors=[])
    token=_CTX.set(state)
    try:yield state
    finally:_CTX.reset(token)

def enabled():return _CTX.get() is not None

def project_native_book(book,now):
    """Exact sizing/equity/reservation read-set, not a reconstructed ledger.
    mexc_equity_v165.equity uses archived.net, configured slots' ordered
    history net_usd and active pnl. Explicit index must cover every discovered
    history/active and seven native active slots; native positions/risk read active dicts
    with original cost/funding/liquidation witnesses. No other histories.
    Key presence is preserved (absence has native default semantics).
    """
    if type(book) is not dict or type(now) is not int or book.get("_v168_asof")!=now:raise ValueError("BOOK_CLOCK_UNKNOWN")
    out={"_v168_asof":now}
    # Native equity uses configured order; positions uses universe.slots:
    # configured -> seven active names -> discovered history keys -> active keys.
    # Persist an explicit covering ordered index, never synthesize missing
    # accounting slots. This makes canonical sorted-JSON readback order-safe.
    configured=book.get("_v167_slots")
    active_slots=("v168_sol_usdt","v168_link_usdt","v168_ltc_usdt","v168_apt_usdt","v168_ordi_usdt","v168_sui_usdt","v168_near_usdt")
    if type(configured) not in (list,tuple) or len(configured)>32 or not all(_slot(x) for x in configured) or len(set(configured))!=len(configured):raise ValueError("BOOK_SLOT_SCHEMA_UNKNOWN")
    if not all(type(k) is str for k in book):raise ValueError("BOOK_SLOT_DISCOVERY_UNKNOWN")
    discovered=[k[:-8] for k in book if k.startswith("v168_") and k.endswith("_usdt_history")]
    discovered.extend(k[:-7] for k in book if k.startswith("v168_") and k.endswith("_usdt_active"))
    native_order=list(dict.fromkeys([*configured,*active_slots,*discovered]))
    if native_order!=list(configured):raise ValueError("BOOK_SLOT_COVERAGE_UNKNOWN")
    out["_v167_slots"]=list(configured)
    if "archived" in book:
        arc=book["archived"]
        if type(arc) is not dict:raise ValueError("BOOK_ARCHIVE_UNKNOWN")
        if "net" in arc and not _num(arc["net"]):raise ValueError("BOOK_ARCHIVE_NET_UNKNOWN")
        out["archived"]={k:arc[k] for k in ("net",) if k in arc}
    if "v172_capital" in book:
        capital=book["v172_capital"]
        if type(capital) is not dict or any(k in capital and not _num(capital[k]) for k in ("starting_balance_usdt","pre_upgrade_realised_usdt")):raise ValueError("BOOK_CAPITAL_UNKNOWN")
        out["v172_capital"]={k:capital[k] for k in ("starting_balance_usdt","pre_upgrade_realised_usdt") if k in capital}
    from alfa_capital_adjustment400 import KEY as cash_key,offset as cash_offset
    if cash_key in book:
        cash_offset(book)
        out[cash_key]=deepcopy(book[cash_key])
    for slot in configured:
        k=slot+"_history"
        if k in book:
            x=book[k]
            if type(x) is not list or len(x)>4096 or not all(type(h) is dict and _num(h.get("net_usd")) for h in x):raise ValueError("BOOK_REALIZED_UNKNOWN")
            out[k]=[{"net_usd":h["net_usd"]} for h in x]
    # All native positions now resolve in the explicit identical index order;
    # configured history and active keys preserve presence and full witnesses.
    for slot in native_order:
        k=slot+"_active"
        if k in book:
            val=book[k]
            if val is not None and type(val) is not dict:raise ValueError("BOOK_ACTIVE_UNKNOWN")
            out[k]=deepcopy(val)
    if len(canonical(out))>MAX_BOOK_BYTES:raise ValueError("BOOK_SIZE_BOUND")
    return out

def _cap(cap):
    if type(cap) is not dict:return None
    # Actual already-computed budget(book) only; never call budget in observer.
    return {k:deepcopy(cap[k]) if k in cap else None for k in CAP_FIELDS}

def _cost_quote(c,now):
    q={k:deepcopy(c[k]) if k in c else None for k in COST_QUOTE_FIELDS}
    missing=[]
    for k in ("contract_spec","liquidation_metadata","liquidation_mark"):
        if type(q[k]) is not dict:missing.append(k)
    for k in ("entry_fee_rate","exit_fee_rate","entry_slip_rate","exit_slip_rate","spread_cost_rate","funding_rate","tick","bid","ask"):
        if not _num(q[k]):missing.append(k)
    for k in ("quote_ts","signal_known_ts"):
        if not _clock(q[k],now):missing.append(k)
    if q["quote_valid"] is not True or not all(_num(q[k]) and q[k]>0 for k in ("tick","bid","ask")) or _num(q["bid"]) and _num(q["ask"]) and q["bid"]>q["ask"]:missing.append("quote_validity")
    if any(_num(q[k]) and q[k]<0 for k in ("entry_fee_rate","exit_fee_rate","entry_slip_rate","exit_slip_rate","spread_cost_rate")):missing.append("cost_domain")
    if _clock(q["quote_ts"],now) and _clock(q["signal_known_ts"],now) and not q["signal_known_ts"]<=q["quote_ts"]:missing.append("causal_quote_order")
    spec=q["contract_spec"];mark=q["liquidation_mark"];meta=q["liquidation_metadata"]
    if type(spec) is dict and not all(_num(spec.get(k)) and spec[k]>0 for k in ("contractSize","volUnit","minVol","maxVol","maxLeverage")):missing.append("contract_spec_fields")
    if type(mark) is dict and (not _clock(mark.get("exchange_ts"),now) or not _clock(mark.get("received_ts"),now) or mark.get("exchange_ts")>mark.get("received_ts")):missing.append("liquidation_mark_clock")
    if type(meta) is dict and (not _clock(meta.get("received_ts"),now) or type(meta.get("fields")) is not dict):missing.append("liquidation_metadata_clock")
    return q,missing

def record_funding(raw_id,c,book,candidate_book,cap,replaceable,now,*,prepared_candidate_sha256=None):
    """Adjacent to structural pre-cap receipt at actual native decision clock.
    prepared_candidate_sha256 must come from the same-object structural hook;
    the private combined reader binds it to full reconstructed prepared input.
    OFF returns immediately before touching any argument. No errors escape.
    """
    s=_CTX.get()
    if s is None:return None
    try:
        if type(c) is not dict or c.get("v167_route")!="ST_M1_SHORT_PULLBACK":return None
        symbol=c.get("symbol")
        if type(symbol) is not str or not re.fullmatch("[A-Z0-9]+_USDT",symbol):return _fail(s,"SYMBOL_UNKNOWN")
        if symbol in ("UKOIL_USDT","XPT_USDT"):return None
        if type(raw_id) is not str or not 0<len(raw_id)<=240 or not _sha(prepared_candidate_sha256) or type(now) is not int or now<=0 or not re.fullmatch(re.escape(f"{now}:{symbol}:raw:")+r"[1-9][0-9]*",raw_id):return _fail(s,"STRUCTURAL_SOURCE_BINDING_UNKNOWN")
        key=(raw_id,now,symbol)
        if key in s["seen"]:return _fail(s,"DUPLICATE_PREPARED_KEY")
        if len(s["rows"])>=MAX_ROWS:return _fail(s,"ROW_CAP_EXCEEDED")
        try:native_book=project_native_book(book,now)
        except ValueError as exc:return _fail(s,str(exc))
        bid=digest(native_book)
        # Replacement copy represents cancellation not committed. Do not spend
        # trial funds or label them as a possible actual LIMIT. Actual original
        # book is still preserved for analysis. No trial book copied or exposed.
        direct=candidate_book is book and replaceable is None
        book_scope="DIRECT_PRECAP_PREVIEW" if direct else "REPLACEMENT_TRIAL_UNSUPPORTED_LIMIT"
        qc,missing=_cost_quote(c,now)
        bcap=_cap(cap)
        if bcap is None or not all(_num(bcap[k]) for k in CAP_FIELDS):missing.append("native_cap")
        fee_prefix=symbol.replace("_USDT","")
        fee_env={k:os.getenv(k) for nm in FEE_NAMES for k in (f"MEXC_{nm}",f"MEXC_{fee_prefix}_{nm}")}
        row=dict(raw_id=raw_id,asof=now,symbol=symbol,prepared_candidate_sha256=prepared_candidate_sha256,
                 book_scope=book_scope,book_sha256=bid,native_cap=bcap,cost_quote=qc,
                 native_env={k:os.getenv(k) for k in ENV_KEYS},fee_env=fee_env,
                 observed_reserved_risk=None,observed_reserved_margin=None,observed_used_slots=None,
                 reserve_status="REPLAY_NATIVE_READSET_NOT_OBSERVED_AGGREGATE",
                 market_size=None,market_status="UNJOINED_NATIVE_MARKET_RECEIPT",
                 status="OBSERVED_SOURCE_ONLY" if direct and not missing else "UNKNOWN",
                 missing=missing,execution=None,pnl=None,admission=None)
        proposed_books={**s["books"],bid:native_book}; proposed_rows=[*s["rows"],row]
        if len(canonical(dict(books=proposed_books,rows=proposed_rows)))>MAX_RECEIPT_BYTES:return _fail(s,"RECEIPT_BYTE_CAP_EXCEEDED")
        s["books"]=proposed_books;s["rows"]=proposed_rows;s["seen"].add(key)
        if not direct or missing:s["incomplete"]=True
        return digest(row)
    except Exception:return _fail(s,"FUNDED_SOURCE_CAPTURE_UNKNOWN")

def seal_funding(scope):
    """Separate PRIVATE sidecar payload only. The original candidate V2 is
    untouched. No provider/journal/admission claim; caller must independently
    bind its immutable stage/build/run/source and structural sibling digest.
    """
    try:
        if type(scope) is not dict:return None
        if any(digest(b)!=k for k,b in scope["books"].items()) or any(r["book_sha256"] not in scope["books"] for r in scope["rows"]):return None
        keys={(r["raw_id"],r["asof"],r["symbol"]) for r in scope["rows"]}
        if len(keys)!=len(scope["rows"]) or len(keys)>MAX_ROWS:return None
        out=dict(version=VERSION,status="INCOMPLETE" if scope["incomplete"] else "OBSERVED_SOURCE_ONLY",scope="PRIVATE_OFF_PRECAP",rows=deepcopy(scope["rows"]),books=deepcopy(scope["books"]),errors=list(scope["errors"]),financial_results=None,model_executions=None)
        if len(canonical(out))>MAX_RECEIPT_BYTES:return None
        return out
    except Exception:return None
