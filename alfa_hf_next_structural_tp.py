"""Owner-authorized HF next structural target. Pure selection; cycle receipt.
Nearest RR already sufficient, costs, sizing and execution never cause a retry.
The existing ALT origin gate remains authoritative.
"""
from decimal import Decimal, InvalidOperation
from copy import deepcopy
import os, math, json
import alfa_high_freq_paper as hf

FLAG='ALFA_HF_NEXT_STRUCTURAL_TP_ENABLED'
MODE='NEXT_STRUCTURAL_RR'
KEY='tp_next_structural_receipt'
VERSION='ALFA_HF_NEXT_STRUCTURAL_RR_V1'
FIELDS=('symbol','signal_event_key','signal_id','side','entry','stop','tp','order_type')
MIN=Decimal('1.70')
MAX=Decimal('5.00')
BASE_MAX=Decimal('2.50')

def scope(c):
    import alfa_clean_profile as clean
    import atlas_intraday as pilot
    return (os.getenv(FLAG)=='true' and hf.active() and hf.registered(c)
            and c[hf.KEY].get('version')==hf.VERSION and clean.canonical_route(c) in clean.ROUTES
            and not pilot.marked(c) and not c.get('_clean_v2_adaptive_primary')
            and not c.get('_clean_v2_adaptive_baseline'))

def distance(c,tp):
    s=c['side'];e,sl,v=(Decimal(str(x)) for x in (c['entry'],c['stop'],tp))
    if type(s) is not int or s not in (-1,1) or not all(x.is_finite() and x>0 for x in (e,sl,v)):
        raise ValueError('geometry')
    d=s*(e-sl);g=s*(v-e)
    if min(d,g)<=0:raise ValueError('geometry')
    return g,d

def _item(c,row,source):
    g,d=distance(c,row['tp'])
    return dict(tp=row['tp'],gross_rr=str(g/d),target_kind=row['target_kind'],source=deepcopy(source))

def _seed_key(c,original_kind,original_tp):
    # Original detector/placeholder price and target kind bound at native M15
    # issuance, not inferred from a subsequent candidate mutation.
    identity=[c.get(k) for k in FIELDS if k!='tp']+[original_kind,original_tp]
    return VERSION+':seed:'+json.dumps(identity,separators=(',',':'),allow_nan=False)

def register_seed(c):
    if scope(c):
        try:hf._SCOPE.get().add(_seed_key(c,c.get('target_kind'),c.get('tp')))
        except (ValueError,TypeError):pass

def selection_scope(c):
    if not scope(c):return False
    try:return _seed_key(c,c.get('target_kind'),c.get('tp')) in hf._SCOPE.get()
    except (ValueError,TypeError):return False

def select(c,rows,sources,detector,now):
    """Return (choice, reason). Existing reachable distinct list only.

    All nearer sub-floor levels remain actual barriers; no monetary checks.
    An EXT destination is never promoted to native BASE.
    """
    if not rows:return None,None
    nearest=min(rows,key=lambda x:distance(c,x['tp'])[0])
    if not selection_scope(c):return nearest,None
    try:
        g,d=distance(c,nearest['tp'])
        if g>=MIN*d:return nearest,None
        distinct={}
        for row in sorted(rows,key=lambda x:distance(c,x['tp'])[0]):
            distinct.setdefault(Decimal(str(row['tp'])),row)
        skipped=[]
        for row in distinct.values():
            g,d=distance(c,row['tp'])
            source=sources.get(id(row))
            if source is None:return nearest,'NEXT_STRUCTURAL_SOURCE_UNKNOWN'
            entry=_item(c,row,source)
            if not _source_ok(entry,c,now):return nearest,'NEXT_STRUCTURAL_SOURCE_UNKNOWN'
            if g<MIN*d:
                skipped.append(entry);continue
            if g>MAX*d:return nearest,'NEXT_STRUCTURAL_RR_GT_5'
            original=row is detector
            if g>BASE_MAX*d and not original:return nearest,'NEXT_STRUCTURAL_EXT_BLOCKED'
            origin='NATIVE_DETECTOR' if original else ('NATIVE_BASE' if c.get('target_kind')=='SMC_PLACEHOLDER' else 'ALTERNATIVE_BASE')
            row[KEY]=dict(version=VERSION,decision_ms=now,identity=[row.get(k) for k in FIELDS],
                          original_kind=c.get('target_kind'),original_tp=c.get('tp'),
                          origin=origin,skipped=skipped,chosen=entry)
            row['tp_mode']=MODE
            return row,'NEXT_STRUCTURAL_RR_SELECTED'
        return nearest,'NEXT_STRUCTURAL_RR_NOT_FOUND'
    except (KeyError,TypeError,ValueError,InvalidOperation,OverflowError,ZeroDivisionError):
        return nearest,'NEXT_STRUCTURAL_SOURCE_UNKNOWN'

def _source_ok(item,c,now):
    from mexc_geometry import directional_round
    source=item['source'];kind=source['type'];known=source['known']
    if type(known) is not int or not 0<known<=now:return False
    p=source['price'];tp=item['tp'];s=c['side']
    if type(p) not in (int,float) or not math.isfinite(p) or p<=0:return False
    if not hf.target_ok(c,tp):return False
    if kind=='DETECTOR':
        return (set(source)=={'type','known','price','target_kind','signal_id'} and p==tp
                and source['signal_id']==c.get('signal_id') and known==c.get('signal_known_ts')
                and source['target_kind']==item['target_kind'] and item['target_kind'] in
                ('CONFIRMED_LIQUIDITY','V1684_CONFIRMED_ZONE','V168_CONFIRMED_SWING'))
    step=source['step']
    if step not in (300000,900000,3600000,14400000) or type(step) is not int or known%step:return False
    if item['target_kind']!='V1684_CONFIRMED_ZONE' or directional_round(p,c['tick'],-s)!=tp:return False
    if kind=='SWING':
        return (set(source)=={'type','step','price','center','known','crossed'}
                and type(source['center']) is int and source['center']>0 and source['center']%step==0
                and known==source['center']+step*(3 if step==300000 else 2) and type(source['crossed']) is bool)
    if kind=='OPPOSING_ZONE':
        return (set(source)=={'type','step','price','known','low','high','side','kind','touches'}
                and type(source['side']) is int and source['side']==-s
                and type(source['kind']) is str and bool(source['kind'])
                and type(source['touches']) is int and source['touches']>=0
                and all(type(source[k]) in (int,float) and math.isfinite(source[k]) for k in ('low','high'))
                and 0<source['low']<=source['high'] and p==(source['low'] if s==1 else source['high']))
    return False

def valid(c,*,historical=False):
    try:
        import alfa_clean_profile as clean
        m=c[KEY]
        if (c.get('tp_mode')!=MODE or type(m) is not dict or set(m)!={'version','decision_ms','identity','original_kind','original_tp','origin','skipped','chosen'}
                or m['version']!=VERSION or m['identity']!=[c.get(k) for k in FIELDS]
                or m['origin']!=c.get('primary_target_origin') or c[hf.KEY]['version']!=hf.VERSION
                or clean.canonical_route(c) not in clean.ROUTES or not hf.geometry_ok(c)):
            return False
        now=m['decision_ms']
        if type(now) is not int or now!=c[hf.KEY]['decision_ms']:return False
        skipped=m['skipped'];chosen=m['chosen']
        if type(skipped) is not list or not skipped or chosen['tp']!=c['tp'] or chosen['target_kind']!=c['target_kind']:return False
        last=Decimal(0)
        for i,row in enumerate(skipped+[chosen]):
            if set(row)!={'tp','gross_rr','target_kind','source'} or not _source_ok(row,c,now):return False
            if row['source']['type']=='DETECTOR' and (row['tp']!=m['original_tp'] or row['target_kind']!=m['original_kind']):return False
            g,d=distance(c,row['tp'])
            if g<=last or row['gross_rr']!=str(g/d):return False
            if i<len(skipped):
                if g>=MIN*d:return False
            elif not MIN*d<=g<=MAX*d:return False
            last=g
        g,d=distance(c,c['tp']);origin=m['origin']
        if chosen['source']['type']=='DETECTOR':
            if origin!='NATIVE_DETECTOR' or m['original_kind']=='SMC_PLACEHOLDER':return False
        elif g>BASE_MAX*d or origin!=('NATIVE_BASE' if m['original_kind']=='SMC_PLACEHOLDER' else 'ALTERNATIVE_BASE'):
            return False
        if not historical and (not scope(c) or _key(m) not in hf._SCOPE.get()
                or _seed_key(c,m['original_kind'],m['original_tp']) not in hf._SCOPE.get()):return False
        return True
    except (KeyError,TypeError,ValueError,InvalidOperation,OverflowError,ZeroDivisionError):
        return False

def _key(m):return VERSION+':'+json.dumps(m,sort_keys=True,separators=(',',':'),allow_nan=False)
def _identity_key(c):return VERSION+':identity:'+json.dumps([c.get(k) for k in FIELDS],separators=(',',':'),allow_nan=False)

def issue(c):
    """Called only after native origin classification and frozen identity."""
    if not scope(c) or not valid(c,historical=True):return False
    m=c[KEY]
    if _seed_key(c,m['original_kind'],m['original_tp']) not in hf._SCOPE.get():return False
    hf._SCOPE.get().add(_key(m))
    hf._SCOPE.get().add(_identity_key(c))
    return True

def required(c):
    if KEY in c or 'tp_mode' in c:return True
    try:return hf.active() and _identity_key(c) in hf._SCOPE.get()
    except (ValueError,TypeError):return False
