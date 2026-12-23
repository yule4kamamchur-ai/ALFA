"""One-time, public-only MEXC schema evidence. No scanner, orders, state or secrets."""
from __future__ import annotations
import json,sys,time
from pathlib import Path
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import alfa_primary_liquidation as l
SYMBOLS=('SOL_USDT','LINK_USDT','LTC_USDT','APT_USDT','ORDI_USDT','SUI_USDT','NEAR_USDT')
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kw):return None

def fetch(path):
    if path not in (l.DETAIL_SOURCE,l.COUNTRY_SOURCE,l.MARK_SOURCE):raise ValueError("public endpoint only")
    req=Request('https://api.mexc.com'+path,headers={'Accept':'application/json','User-Agent':'ALFA-PAPER-public-schema-proof'})
    try:
        with build_opener(NoRedirect()).open(req,timeout=8) as r:
            if r.status!=200:return {},None,'HTTP_'+str(r.status)
            raw=r.read(4*1024*1024+1)
            if len(raw)>4*1024*1024:return {},None,'OVERSIZE'
            d=json.loads(raw);rows=d.get('data') if isinstance(d,dict) else None
            if not isinstance(rows,list) or d.get('success') is not True:return {},None,'SCHEMA_UNKNOWN'
            result={}
            for x in rows:
                if type(x) is dict and x.get('symbol') in SYMBOLS:
                    sym=x['symbol']
                    if sym in result:return {},None,'DUPLICATE_SYMBOL'
                    result[sym]=x
            return result,int(time.time()*1000),'HTTP_200'
    except HTTPError as exc:return {},None,'HTTP_'+str(exc.code)
    except Exception:return {},None,'UNAVAILABLE'

def probe(load=fetch):
    detail,ts,status=load(l.DETAIL_SOURCE)
    metas={s:l.capture_detail(detail[s],ts,l.DETAIL_SOURCE) for s in SYMBOLS if s in detail}
    missing={s for s in SYMBOLS if not l.required_fields_present(metas.get(s))}
    status2='NOT_NEEDED'
    if missing and status=='HTTP_200':
        country,cts,status2=load(l.COUNTRY_SOURCE)
        for s in missing:
            if s in country:
                d=l.capture_detail(country[s],cts,l.COUNTRY_SOURCE)
                if l.required_fields_present(d):metas[s]=d
    tickers,tickts,status3=load(l.MARK_SOURCE);out=[]
    for s in SYMBOLS:
        meta=metas.get(s);mark=l.capture_mark(tickers.get(s),tickts)
        row=dict(symbol=s,tier_inputs='UNKNOWN',mark_age_ms=None,mark='UNKNOWN',candidate_evaluation='NOT_RUN')
        if l.required_fields_present(meta):
            f=meta['fields']
            try:
                minimum=l.dec(f['minVol']);level=[l.tier(f,minimum,side) for side in (1,-1)]
                if all(x is not None for x in level):
                    # Check actual required fields can be parsed, no fabricated trade/SL.
                    for k in ('liquidationFeeRate','countryConfigContractMaxLeverage'):
                        l.dec(f[k],zero=True)
                    for k in ('contractSize','volUnit','maxVol','limitMaxVol','minLeverage','maxLeverage'):l.dec(f[k])
                    row.update(tier_inputs='PARSED_MIN_CONTRACT_BOTH_SIDES',mode=f['riskLimitMode'],type=f['riskLimitType'],detail_source=meta['source'])
            except Exception:pass
        if mark is not None:row.update(mark='OBSERVED_EXCHANGE_TIMESTAMP',mark_age_ms=mark['received_ts']-mark['exchange_ts'])
        out.append(row)
    print(json.dumps(dict(proof='PUBLIC_MEXC_SCHEMA_ONLY',detail=status,country=status2,ticker=status3,symbols=out,
                          ready=sum(x['tier_inputs']!='UNKNOWN' and x['mark']!='UNKNOWN' for x in out)),sort_keys=True))
    return 0 if all(x['tier_inputs']!='UNKNOWN' and x['mark']!='UNKNOWN' for x in out) else 3
if __name__=='__main__':raise SystemExit(probe())
