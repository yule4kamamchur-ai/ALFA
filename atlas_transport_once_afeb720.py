'''Bounded transport-only public observation. No scanner, orders, ledger or persistence.'''
import datetime as dt
from email.utils import parsedate_to_datetime
import hashlib,http.client,json,math,os,statistics,time,urllib.request
from pathlib import Path
import alfa_runtime as rt
from alfa_public_market_session import MarketSession,TimedConnection
from mexc_microstructure_v164 import parse_depth
BASE='afeb720a5f93bc34fab206e1c4162d3b78e41639'
CLIENT='2e8be29643deabcca317d02e678fe0d1bd72fa7563df3b2e3eaa35affe26c1fc'
SYMS=('LINK_USDT','SOL_USDT','LTC_USDT','SUI_USDT','APT_USDT','ORDI_USDT','NEAR_USDT')
RUNS='https://api.github.com/repos/yule4kamamchur-ai/ALFA/actions/workflows/alfa-paper.yml/runs?per_page=3&event=workflow_dispatch&branch=main'
ROSTER={ 'GITHUB_ACTIONS':'true','GITHUB_EVENT_NAME':'push','GITHUB_REPOSITORY':'yule4kamamchur-ai/ALFA','GITHUB_REF':'refs/heads/bench/atlas-transport-once-afeb720-20261226','GITHUB_RUN_ATTEMPT':'1'}
ROWS=[];SOCKETS=[];B_SEND={};TIMEOUT=1.5

def wall():return time.time_ns()//1_000_000
def utc():return dt.datetime.now(dt.timezone.utc).isoformat()
def iso(x):return dt.datetime.fromisoformat(x.replace('Z','+00:00')).timestamp()
def emit(x):print(json.dumps(x,sort_keys=True,allow_nan=False),flush=True)
def metadata(url):
    req=urllib.request.Request(url,headers={'Accept':'application/vnd.github+json','Cache-Control':'no-cache','User-Agent':'ALFA-PAPER-transport-once/1'})
    with urllib.request.build_opener(rt._NoRedirect()).open(req,timeout=1.) as res:
        if res.status!=200:raise ValueError('PAPER_METADATA_STATUS')
        raw=res.read(1_000_001)
        if len(raw)>1_000_000:raise ValueError('PAPER_METADATA_CAP')
        age=res.headers.get('Age','0');stamp=parsedate_to_datetime(res.headers['Date']).timestamp()
        if abs(time.time()-stamp)>5 or not age.isdigit() or int(age)>1:raise ValueError('PAPER_METADATA_CACHE_CLOCK')
        data=json.loads(raw)
    if type(data) is not dict:raise ValueError('PAPER_METADATA_SHAPE')
    return data

def paper_window(preflight=True):
    # One preflight, not polling. Status filters catch older reruns.
    if preflight:
        for status in ('queued','in_progress','requested','waiting','pending'):
            a=metadata(RUNS+'&status='+status)
            if type(a.get('total_count')) is not int or a['total_count']!=0 or a.get('workflow_runs')!=[]:raise ValueError('PAPER_ACTIVE_'+status)
    runs=metadata(RUNS).get('workflow_runs')
    if type(runs) is not list or len(runs)!=3:raise ValueError('PAPER_METADATA_SHAPE')
    if any(x.get('head_branch')!='main' or x.get('event')!='workflow_dispatch' or x.get('status')!='completed' or x.get('conclusion')!='success' for x in runs):raise ValueError('PAPER_ACTIVE_OR_UNKNOWN')
    c=[iso(x['created_at']) for x in runs];g=[c[i]-c[i+1] for i in range(2)]
    if any(not 100<=x<=150 for x in g):raise ValueError('PAPER_CADENCE_UNVERIFIED')
    now=time.time();finish=iso(runs[0]['updated_at']);lag=now-c[0];completion=now-finish;margin=c[0]+min(g)-now
    if not c[0]<=finish<=now or not 0<=lag<=(45 if preflight else 60) or (preflight and not 0<=completion<=15) or margin<(45 if preflight else 20):raise ValueError('PAPER_WINDOW_TOO_LATE_OR_CLOCK')
    return dict(run_id=runs[0]['id'],created_utc=runs[0]['created_at'],completed_utc=runs[0]['updated_at'],completed_age_s=round(completion,3),cadence_gaps_s=g,cadence_margin_s=round(margin,3),checked_utc=utc(),scope='OBSERVED_WINDOW_NOT_EXCLUSIVE_LOCK')

def tag(sock):
    if sock is None:return None
    for i,x in enumerate(SOCKETS):
        if x is sock:return i+1
    SOCKETS.append(sock);return len(SOCKETS)

class Observed(TimedConnection):
    def send(self,data):
        B_SEND.update(send_calls=B_SEND.get('send_calls',0)+1,socket_tag=tag(self.sock))
        return super().send(data)

class Failure(Exception):
    def __init__(self,row,cause):self.row=row;self.cause=cause

def baseline(url):
    row=dict(reused=False,status=None,dns_tcp_ms=None,tls_plus_overhead_ms=None,limiter_wait_ms=None,wire_ms=None,decode_ms=None,source_to_body_ms=None,source_to_receive_ms=None,send_calls=0,socket_tag=None,error=None)
    saved=rt.build_opener;cls=http.client.HTTPSConnection;loads0=rt.json.loads;q=time.monotonic_ns()
    class Measured(cls):
        def __init__(self,*a,**kw):
            super().__init__(*a,**kw);old=self._create_connection
            def tcp(*x,**y):
                t=time.monotonic_ns()
                try:return old(*x,**y)
                finally:row['dns_tcp_ms']=(time.monotonic_ns()-t)/1e6
            self._create_connection=tcp
        def connect(self):
            t=time.monotonic_ns();super().connect()
            if not self._tunnel_host and row['dns_tcp_ms'] is not None:row['tls_plus_overhead_ms']=max(0.,(time.monotonic_ns()-t)/1e6-row['dns_tcp_ms'])
        def send(self,data):
            if self.sock is None and self.auto_open:self.connect()
            row['send_calls']+=1;row['socket_tag']=tag(self.sock);row.setdefault('send_ns',time.monotonic_ns())
            return super().send(data)
    class Response:
        def __init__(self,o):self.o=o
        def __enter__(self):self.o.__enter__();return self
        def __exit__(self,*a):return self.o.__exit__(*a)
        def read(self,*a,**kw):
            out=self.o.read(*a,**kw);row['body_wall_ms']=wall()
            row['wire_ms']=(time.monotonic_ns()-row['send_ns'])/1e6 if 'send_ns' in row else None
            return out
        def __getattr__(self,k):return getattr(self.o,k)
    class Opener:
        def __init__(self,o):self.o=o
        def open(self,*a,**kw):
            row['limiter_wait_ms']=(time.monotonic_ns()-q)/1e6;res=self.o.open(*a,**kw);row['status']=res.status;return Response(res)
    def loads(*a,**kw):
        t=time.monotonic_ns();out=loads0(*a,**kw);row['decode_ms']=(time.monotonic_ns()-t)/1e6;row['receive_wall_ms']=wall();return out
    try:
        http.client.HTTPSConnection=Measured;rt.build_opener=lambda *a,**kw:Opener(saved(*a,**kw));rt.json.loads=loads
        data=rt.fetch_public_market(url,timeout=TIMEOUT);d=data.get('data');ts=d.get('timestamp') if isinstance(d,dict) else None
        if type(ts) is int and type(row.get('body_wall_ms')) is int and 0<ts<=row['body_wall_ms']<=row.get('receive_wall_ms',-1):row.update(source_to_body_ms=row['body_wall_ms']-ts,source_to_receive_ms=row['receive_wall_ms']-ts)
        return data,row
    except Exception as e:
        row.update(error=type(e).__name__,status=getattr(e,'code',row['status']));raise Failure(row,e) from e
    finally:
        http.client.HTTPSConnection=cls;rt.build_opener=saved;rt.json.loads=loads0;row.pop('send_ns',None)

def validate(data,sym,received):
    if type(data) is not dict or data.get('success') is not True or type(data.get('code')) is not int or data['code']!=0:raise ValueError('MEXC_ENVELOPE')
    d=data.get('data')
    if type(d) is not dict or d.get('symbol',sym)!=sym or type(d.get('timestamp')) is not int or not 10**12<=d['timestamp']<=received or type(d.get('version')) is not int or d['version']<=0:raise ValueError('INVALID_SOURCE')
    for side in ('bids','asks'):
        levels=d.get(side)
        if type(levels) is not list or not 0<len(levels)<=10:raise ValueError('BAD_LEVELS')
        prices=[]
        for lv in levels:
            if type(lv) is not list or len(lv)!=3 or any(type(x) not in (int,float,str) for x in lv):raise ValueError('BAD_LEVEL')
            vals=[float(x) for x in lv]
            if not all(math.isfinite(x) and x>0 for x in vals) or not vals[2].is_integer():raise ValueError('BAD_VOLUME')
            prices.append(vals[0])
        if len(set(prices))!=len(prices):raise ValueError('DUPLICATE_PRICE')
    parse_depth(data,received);return d['timestamp']

def quant(xs):
    if not xs:return None
    xs=sorted(xs);return dict(p50=statistics.median(xs),p95=xs[math.ceil(.95*len(xs))-1],p99=xs[math.ceil(.99*len(xs))-1])

def summary():
    out={}
    for arm in ('A','B'):
        rs=[r for r in ROWS if r['arm']==arm];vs=[r for r in rs if r['valid']];f=sum(r['fresh_at_receipt'] for r in vs)
        out[arm]=dict(attempted=len(rs),native_valid=len(vs),fresh_receipt=f,fresh_receipt_pct=100*f/len(vs) if vs else None,fresh_attempted_pct=100*f/len(rs) if rs else None,source_to_receive_ms=quant([r['source_to_receive_ms'] for r in vs]),source_to_body_ms=quant([r['source_to_body_ms'] for r in vs]),wire_ms=quant([r['wire_ms'] for r in vs if r.get('wire_ms') is not None]),actual_request_send_called=sum(r.get('send_calls',0)>0 for r in rs),valid_http_responses=sum(r.get('status')==200 for r in rs),socket_reuse=sum(bool(r.get('reused')) for r in vs),http403=sum(r.get('status')==403 for r in rs),http429=sum(r.get('status')==429 for r in rs))
    return out

def run():
    origin_wall=wall();origin_mono=time.monotonic_ns()
    deadline=time.monotonic()+9.0 # hard shell timeout 12s, reserve final metadata check
    if any(os.getenv(k)!=v for k,v in ROSTER.items()):emit(dict(status='HOLD',reason='OUTSIDE_EXACT_ONCE_WORKFLOW',market_attempts=0));return
    if any(k in urllib.request.getproxies() for k in ('https','all')):emit(dict(status='HOLD',reason='HTTPS_PROXY_PRESENT_NO_DIRECT_COMPARISON',market_attempts=0));return
    if hashlib.sha256(Path('alfa_public_market_session.py').read_bytes()).hexdigest()!=CLIENT:raise ValueError('WRONG_TRANSPORT_BYTES')
    emit(dict(scope='HOSTED_TRANSPORT_ONLY',candidate=BASE,transport_sha256=CLIENT,start_utc=utc(),max_attempts=14,source_clock_offset_ms=None,source_age_kind='APPARENT_REST_SYSTEM_TIMESTAMP_AGE',native_decision='NOT_EVALUATED'))
    try:before=paper_window()
    except Exception as e:emit(dict(status='HOLD',reason=str(e),market_attempts=0));return
    emit(dict(preflight=before));stop=None
    with MarketSession(rt._market_url,rt._REQUEST_LOCK,lambda:rt._next_request,lambda x:setattr(rt,'_next_request',x),connection_factory=Observed) as session:
        for i,sym in enumerate(SYMS):
            for arm in ('B','A') if i%2==0 else ('A','B'):
                if time.monotonic()+TIMEOUT>=deadline:stop='TIME_BUDGET';break
                if abs((wall()-origin_wall)-(time.monotonic_ns()-origin_mono)/1e6)>50:
                    stop='WALL_MONO_DISCONTINUITY';break
                url=rt._market_url('https://api.mexc.com/api/v1/contract/depth/'+sym+'?limit=10');w0=wall();q0=time.monotonic_ns();B_SEND.clear()
                row=dict(arm=arm,symbol=sym,ordinal=len(ROWS)+1,utc_start=utc(),valid=False);ROWS.append(row)
                try:
                    if arm=='A':data,m=baseline(url)
                    else:
                        try:data=session(url,timeout=TIMEOUT)
                        except Exception as e:raise Failure(session.report()['rows'][-1],e) from e
                        m=session.report()['rows'][-1]
                    row.update(m);rx=wall();ts=validate(data,sym,rx)
                    if row.get('source_to_receive_ms') is None or row['source_to_receive_ms']<0:raise ValueError('UNKNOWN_SOURCE_RECEIVE')
                    row.update(valid=True,source_ts=ts,validated_at_ms=rx,source_to_validation_ms=rx-ts,fresh_at_receipt=row['source_to_receive_ms']<=2000)
                except Failure as e:row.update(e.row,error_type=type(e.cause).__name__,error_detail=str(e.cause)[:180]);stop=type(e.cause).__name__
                except Exception as e:row.update(error_type=type(e).__name__,error_detail=str(e)[:180]);stop='INVALID_RESPONSE'
                finally:
                    if arm=='B':row.update(B_SEND)
                    row['total_elapsed_ms']=(time.monotonic_ns()-q0)/1e6
                    row['wall_minus_monotonic_delta_ms']=wall()-w0-row['total_elapsed_ms']
                    row['cumulative_wall_minus_monotonic_delta_ms']=wall()-origin_wall-(time.monotonic_ns()-origin_mono)/1e6
                    if abs(row['wall_minus_monotonic_delta_ms'])>50 or abs(row['cumulative_wall_minus_monotonic_delta_ms'])>50:
                        row['valid']=False;row.pop('fresh_at_receipt',None);row['error_type']='WALL_MONO_DISCONTINUITY';stop='WALL_MONO_DISCONTINUITY'
                    emit(row)
                    with rt._REQUEST_LOCK:rt._next_request=max(rt._next_request,time.monotonic()+.14)
                if stop:break
            if stop:break
    try:after=paper_window(False);same=after['run_id']==before['run_id']
    except Exception as e:after={'reason':str(e)};same=False
    emit(dict(status='OBSERVED' if same and not stop and len(ROWS)==14 else 'HOLD',stop_reason=stop,postflight=after,schedule_window_unchanged=same,schedule_exclusive_lock=False,attempts=len(ROWS),withheld=14-len(ROWS),summary=summary(),end_utc=utc(),source_clock_offset_ms=None,source_age_kind='APPARENT_REST_SYSTEM_TIMESTAMP_AGE',actual_final_decision_age_ms=None,native_orders=0,persisted=False))

if __name__=='__main__':run()
