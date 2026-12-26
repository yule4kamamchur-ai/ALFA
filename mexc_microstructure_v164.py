"""Bounded public REST snapshot collector. No private endpoints or order execution."""
from __future__ import annotations
import math,time,json,re
from concurrent.futures import ThreadPoolExecutor,as_completed

MAX_SAMPLES=5040
MAX_BYTES=1_500_000
MAX_AGE_MS=30000
REST_DEPTH_LAYOUT='MEXC_CONTRACT_REST_PRICE_CONTRACTS_ORDERS_V1'
TRADE_FLOW_DIAGNOSTIC_VERSION='ALFA_TRADE_FLOW_SOURCE_V1'
TRADE_FLOW_DIAGNOSTIC_CAP=12
_TRADE_COUNTERS=('rows_seen','accepted','filtered_age','filtered_future','filtered_side','filtered_m1')
SAMPLE_FIELDS=('regime','side','change','vol_ratio','oi','oi_delta_pct','funding','depth_ts','depth_received_ts','best_bid','best_ask','depth_count_imbalance','depth_qty_imbalance','trade_received_ts','trade_ts','trade_count','trade_window_ms','trade_imbalance','depth_error','deals_error')

def _positive(x):
    v=float(x)
    if not math.isfinite(v) or v<=0:raise ValueError('bad number')
    return v

def imbalance(a,b):return (a-b)/(a+b) if a+b>0 else None

def parse_depth(payload,received):
    d=payload['data'];ts=int(d['timestamp'])
    if not 0<=received-ts<=MAX_AGE_MS:raise ValueError('stale depth')
    def levels(side,reverse):
        rows=[(_positive(x[0]),_positive(x[1]),_positive(x[2])) for x in d[side]]
        return sorted(rows,reverse=reverse)[:10]
    a,b=levels('asks',False),levels('bids',True)
    if not a or not b or b[0][0]>=a[0][0]:raise ValueError('crossed/empty depth')
    # REST depth levels are [price, displayed contracts, order count]. Keep
    # the original aliases for V164's compact, unversioned sample history:
    # "count" stores contracts and "qty" stores orders. Only fresh REST
    # snapshots carry the layout tag; SAMPLE_FIELDS deliberately excludes it.
    contracts=imbalance(sum(x[1] for x in b),sum(x[1] for x in a))
    orders=imbalance(sum(x[2] for x in b),sum(x[2] for x in a))
    return {'depth_ts':ts,'depth_received_ts':received,'best_bid':b[0][0],'best_ask':a[0][0],
            'depth_count_imbalance':contracts,'depth_qty_imbalance':orders,'depth_layout':REST_DEPTH_LAYOUT}

def parse_deals(payload,received,*,diagnostic=None):
    rows=payload['data'];buy=sell=0.;times=[]
    if diagnostic is not None:
        diagnostic['rows_shape']='LIST' if type(rows) is list else 'NON_LIST'
        diagnostic['rows_total']=len(rows) if type(rows) is list else None
        diagnostic.update({k:0 for k in _TRADE_COUNTERS})
    for x in rows:
        if diagnostic is not None:diagnostic['rows_seen']+=1
        ts=int(x['t']);side=int(x['T'])
        if not 0<=received-ts<=MAX_AGE_MS:
            if diagnostic is not None:diagnostic['filtered_future' if ts>received else 'filtered_age']+=1
            continue
        if side not in (1,2):
            if diagnostic is not None:diagnostic['filtered_side']+=1
            continue
        if int(x.get('M',2))==1:
            if diagnostic is not None:diagnostic['filtered_m1']+=1
            continue
        value=_positive(x['p'])*_positive(x['v']);times.append(ts)
        if side==1:buy+=value
        else:sell+=value
        if diagnostic is not None:diagnostic['accepted']+=1
    parsed={'trade_received_ts':received,'trade_ts':max(times) if times else None,'trade_count':len(times),
            'trade_window_ms':max(times)-min(times) if times else None,'trade_imbalance':imbalance(buy,sell)}
    if diagnostic is not None:
        diagnostic['parse_status']='PARSED' if times else 'NO_QUALIFYING_TRADES'
        diagnostic.update({k:parsed[k] for k in ('trade_ts','trade_received_ts','trade_count','trade_window_ms')})
    return parsed


def _diag_clock(v):
    return v if type(v) is int and 0<v<=10**16 else None


def _diag_count(v):
    # Never serialize an unbounded or attacker-supplied object.
    return v if type(v) is int and 0<=v<=1_000_000 else None


def trade_flow_preflight_diagnostic(snap,now):
    """Explain the *existing* JIT predicate. No market values or gate inputs.

    The authoritative gate runs separately; this observer never authorizes it.
    """
    a,b=snap.get('trade_ts'),snap.get('trade_received_ts')
    count,v=snap.get('trade_count'),snap.get('trade_imbalance')
    out=dict(checked_ms=_diag_clock(now),trade_ts=_diag_clock(a),trade_received_ts=_diag_clock(b),
             trade_count=_diag_count(count),trade_window_ms=_diag_count(snap.get('trade_window_ms')))
    if not all(k in snap for k in ('trade_ts','trade_received_ts','trade_count','trade_imbalance')):
        reason='MISSING_FIELDS'
    elif type(a) is not int or type(b) is not int or a<=0 or b<=0:
        reason='CLOCK_TYPE_OR_VALUE_INVALID'
    elif a>b:reason='CLOCK_ORDER_INVALID'
    elif b>now:reason='FUTURE_CLOCK'
    elif now-a>MAX_AGE_MS:reason='SOURCE_STALE'
    elif type(count) is not int or count<=0:reason='COUNT_INVALID'
    elif type(v) not in (int,float) or not -1<=v<=1 or not math.isfinite(v):reason='IMBALANCE_INVALID'
    else:reason='VALID'
    return dict(out,status=reason)


def trade_flow_diagnostic_report(symbols,diagnostics,flow,now):
    """At the native nominal clock, report bounded parser and freshness facts only."""
    records=[]
    for sym in symbols:
        if type(sym) is not str or re.fullmatch(r'[A-Z0-9]{1,24}_USDT',sym) is None:continue
        if len(records)>=TRADE_FLOW_DIAGNOSTIC_CAP:break
        d=diagnostics.get(sym) or {};raw=flow.get(sym) or {}
        status=d.get('parse_status')
        if status not in ('PARSED','NO_QUALIFYING_TRADES','FETCH_ERROR','PARSE_ERROR'):
            status='NOT_COLLECTED'
        detail=trade_flow_preflight_diagnostic(raw,now)
        if status!='PARSED':nominal=status
        elif 'trade_ts' not in fresh(raw,now):nominal=detail['status']
        else:nominal='RETAINED' if detail['status']=='VALID' else 'RETAINED_'+detail['status']
        records.append(dict(symbol=sym,parse_status=status,nominal_status=nominal,
            rows_shape=d.get('rows_shape') if d.get('rows_shape') in ('LIST','NON_LIST') else None,
            rows_total=_diag_count(d.get('rows_total')),
            **{k:_diag_count(d.get(k)) for k in _TRADE_COUNTERS},
            trade_ts=_diag_clock(d.get('trade_ts')),trade_received_ts=_diag_clock(d.get('trade_received_ts')),
            trade_count=_diag_count(d.get('trade_count')),trade_window_ms=_diag_count(d.get('trade_window_ms')),
            collected_received_ts=_diag_clock(d.get('collected_received_ts'))))
    return dict(version=TRADE_FLOW_DIAGNOSTIC_VERSION,threshold_ms=MAX_AGE_MS,
                nominal_ms=_diag_clock(now),records=records)


def collect(symbols,base,fetcher,clock=lambda:int(time.time()*1000),*,kinds=('depth','deals'),deals_diagnostics=None):
    if kinds not in (('depth','deals'),('depth',),('deals',)):raise ValueError('invalid microstructure roster')
    result={s:{} for s in symbols}
    # Each worker owns one distinct diagnostic dict. No extra request, payload
    # storage or modification to the returned native flow.
    diag_rows={}
    if type(deals_diagnostics) is dict and 'deals' in kinds:
        deals_diagnostics.clear()
        for s in result:
            if len(diag_rows)>=TRADE_FLOW_DIAGNOSTIC_CAP:break
            if type(s) is str and re.fullmatch(r'[A-Z0-9]{1,24}_USDT',s):diag_rows[s]={}
        deals_diagnostics.update(diag_rows)
    # An explicitly opted-in private observer is carried across the existing workers.
    # This never adds a request or changes the native parser/result.
    try:
        from alfa_depth_receipt_provenance import active
        depth=active()
    except Exception:
        depth=None
    def witness(method,*args):
        if depth is None:return None
        try:return getattr(depth,method)(*args)
        except Exception:
            try:depth.failed=True
            except Exception:pass
            return None
    # Two batches and conservative depth spacing. Caller HTTP limiter also paces all requests.
    def request(sym,kind,queued=None):
        url=f'{base}/api/v1/contract/{kind}/{sym}?limit={10 if kind=="depth" else 100}'
        diagnostic=diag_rows.get(sym) if kind=='deals' else None
        stage='FETCH_ERROR'
        try:
            started=witness('stamp') if kind=='depth' and depth is not None else None
            data=fetcher(url);received=clock()
            stage='PARSE_ERROR'
            if diagnostic is not None:diagnostic['collected_received_ts']=received
            decoded=witness('stamp') if kind=='depth' and depth is not None else None
            parsed=(parse_deals(data,received,diagnostic=diagnostic) if diagnostic is not None
                    else (parse_depth if kind=='depth' else parse_deals)(data,received))
            if kind=='depth' and depth is not None:
                known=witness('stamp')
                witness('note',sym,url,data,parsed,queued,started,decoded,known)
            return parsed
        except Exception as exc:
            if diagnostic is not None:diagnostic['parse_status']=stage
            return {kind+'_error':type(exc).__name__}
    with ThreadPoolExecutor(max_workers=7) as pool:
        fs={}
        for k in kinds:
            for s in symbols:
                queued=witness('stamp') if k=='depth' and depth is not None else None
                fs[pool.submit(request,s,k,queued)]=(s,k)
        for f in as_completed(fs):
            s,k=fs[f];parsed=f.result()
            result[s].update(parsed)
            if k=='depth' and depth is not None:witness('applied',s,parsed)
    return result

def fresh(snapshot,now):
    s=dict(snapshot or {})
    for group,tskeys in (('depth',('depth_ts','depth_received_ts')),('trade',('trade_ts','trade_received_ts'))):
        if not all(isinstance(s.get(k),int) and 0<=now-s[k]<=MAX_AGE_MS for k in tskeys):
            for k in list(s):
                if k.startswith(group+'_') and not k.endswith('_error'):s.pop(k,None)
            if group=='depth':s.pop('best_bid',None);s.pop('best_ask',None)
    return s

def record(book,now,rows):
    # Store one compact JSON string per cycle rather than large raw books/trades.
    # Snapshot sample is NOT continuous order flow. Keep a rolling size budget.
    samples=book.setdefault('samples',[])
    if book.get('last_sample_ts',-1)>=now:return
    # Use the same fields once per journal, rather than repeating JSON keys on every scan.
    book['sample_fields']=list(SAMPLE_FIELDS)
    line=json.dumps([now,[[sym,*[round(row[k],7) if k in ('depth_count_imbalance','depth_qty_imbalance','trade_imbalance') and row.get(k) is not None else row.get(k) for k in SAMPLE_FIELDS]] for sym,row in rows.items()]],separators=(',',':'),allow_nan=False)
    samples.append(line);book['last_sample_ts']=now
    removed=max(0,len(samples)-MAX_SAMPLES)
    if removed:del samples[:removed]
    # JSON outer escaping and indentation counted with a conservative margin.
    sizes=[len(json.dumps(x))+12 for x in samples];total=sum(sizes);i=0
    while total>MAX_BYTES and i<len(sizes):total-=sizes[i];i+=1
    if i:del samples[:i]
    book['discarded_samples']=int(book.get('discarded_samples',0))+removed+i
    book['sample_bytes']=total
