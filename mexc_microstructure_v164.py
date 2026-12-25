"""Bounded public REST snapshot collector. No private endpoints or order execution."""
from __future__ import annotations
import math,time,json
from concurrent.futures import ThreadPoolExecutor,as_completed

MAX_SAMPLES=5040
MAX_BYTES=1_500_000
MAX_AGE_MS=30000
REST_DEPTH_LAYOUT='MEXC_CONTRACT_REST_PRICE_CONTRACTS_ORDERS_V1'
PB_DEPTH_LAYOUT='MEXC_CONTRACT_PB_ENGINE_PRICE_CONTRACTS_ORDERS_V1'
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
    return depth_projection(ts,received,a,b,REST_DEPTH_LAYOUT)

def depth_projection(ts,received,a,b,layout):
    if layout not in (REST_DEPTH_LAYOUT,PB_DEPTH_LAYOUT) or not a or not b or b[0][0]>=a[0][0]:raise ValueError('crossed/empty depth')
    # REST depth levels are [price, displayed contracts, order count]. Keep
    # the original aliases for V164's compact, unversioned sample history:
    # "count" stores contracts and "qty" stores orders. Only fresh REST
    # snapshots carry the layout tag; SAMPLE_FIELDS deliberately excludes it.
    contracts=imbalance(sum(x[1] for x in b),sum(x[1] for x in a))
    orders=imbalance(sum(x[2] for x in b),sum(x[2] for x in a))
    return {'depth_ts':ts,'depth_received_ts':received,'best_bid':b[0][0],'best_ask':a[0][0],
            'depth_count_imbalance':contracts,'depth_qty_imbalance':orders,'depth_layout':layout}

def parse_deals(payload,received):
    rows=payload['data'];buy=sell=0.;times=[]
    for x in rows:
        ts=int(x['t']);side=int(x['T'])
        if not 0<=received-ts<=MAX_AGE_MS or side not in (1,2) or int(x.get('M',2))==1:continue
        value=_positive(x['p'])*_positive(x['v']);times.append(ts)
        if side==1:buy+=value
        else:sell+=value
    return {'trade_received_ts':received,'trade_ts':max(times) if times else None,'trade_count':len(times),
            'trade_window_ms':max(times)-min(times) if times else None,'trade_imbalance':imbalance(buy,sell)}

def collect(symbols,base,fetcher,clock=lambda:int(time.time()*1000),*,kinds=('depth','deals')):
    if kinds not in (('depth','deals'),('depth',),('deals',)):raise ValueError('invalid microstructure roster')
    result={s:{} for s in symbols}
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
        try:
            started=witness('stamp') if kind=='depth' and depth is not None else None
            data=fetcher(url);received=clock()
            decoded=witness('stamp') if kind=='depth' and depth is not None else None
            parsed=(parse_depth if kind=='depth' else parse_deals)(data,received)
            if kind=='depth' and depth is not None:
                known=witness('stamp')
                witness('note',sym,url,data,parsed,queued,started,decoded,known)
            return parsed
        except Exception as exc:return {kind+'_error':type(exc).__name__}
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
