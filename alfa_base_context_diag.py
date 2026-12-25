"""Bounded, passive native PAPER BASE context observations (0008 corrected).

Per-cycle records persist only in the existing primary decision summary. No
network, market calculations, order decisions, history/probe mutation, or
runtime database. Missing native facts remain null/UNKNOWN. Derived ALT-trend
context is separately labelled, never substituted for native H1/M15.
"""
import math
import os
import hashlib
from copy import deepcopy

from mexc_supertrend_v166 import valid_bars
from mexc_direction import signal_event_key

VERSION='ALFA_BASE_CONTEXT_DIAG_V1'
MAX_RECORDS=64
ID_FIELDS=('symbol','signal_event_key','signal_id','side','entry','stop','tp','order_type')
ORIGINS=('NATIVE_BASE','NATIVE_DETECTOR','ALTERNATIVE_BASE')
TF={60000:'M1',300000:'M5',900000:'M15',3600000:'H1',14400000:'H4'}


def enabled():
    # Constructor exists only on primary PAPER. Explicit false is rollback.
    return os.getenv('ALFA_BASE_CONTEXT_DIAG_ENABLED','true').strip().lower() in ('1','true','yes')


def _text(x,limit=256):
    return x if type(x) is str and 0<len(x)<=limit and x.isprintable() else None


def _number(x):
    return x if type(x) in (float,int) and math.isfinite(x) else None


def _clock(x):
    return type(x) is int and x>0


def _direction(v,source=None,asof=None):
    known=type(v) is int and v in (-1,0,1) and source is not None and _clock(asof)
    return dict(status='OBSERVED' if known else 'UNKNOWN',side=v if known else None,
                source=source if known else None,asof_ms=asof if known else None)


def _fresh(bars,step,now,n):
    return bool(bars and valid_bars(bars,step,n) and 0<=now-bars[-1].ts-step<step)


class BaseContextDiagObserver:
    def __init__(self,now):
        self.now=now
        self.frames={}
        self.records=[]
        self.ids={}
        self.observations=0
        self.omitted=0
        self.missing_identity=0
        self.errors=0

    def register(self,symbol,htf,local,series,btc_macro):
        """Use already-produced native contexts; verify inputs that otherwise default to zero."""
        try:
            if len(self.frames)>=10 and symbol not in self.frames:return
            _,m5,m15,h1,_=series
            htf=htf if type(htf) is dict else {}
            local=local if type(local) is dict else {}
            h=_direction(None);m=_direction(None);f=_direction(None)
            if htf and _fresh(h1,3600000,self.now,9):
                h=_direction(htf.get('h1_side'),'NATIVE_ST_H1_EFFICIENCY',h1[-1].ts+3600000)
            # Native st.context output itself proves valid/fresh M15 warmup.
            if htf and _fresh(m15,900000,self.now,2):
                m=_direction(htf.get('side'),'NATIVE_ST_M15_SUPERTREND',m15[-1].ts+900000)
            if local and _fresh(m5,300000,self.now,5) and (_number(local.get('atr')) or 0)>0:
                f=_direction(local.get('side'),'NATIVE_M5_LOCAL_WAVE',m5[-1].ts+300000)
            pressure=(btc_macro or {}).get('pressure') if type(btc_macro) is dict else None
            pressure=pressure if type(pressure) is dict else {}
            self.frames[symbol]={'H1':h,'M15':m,'M5':f,'M1':_direction(None),
                'btc_pressure':{'level':_number(pressure.get('level')),
                                'side':pressure.get('pressure_side') if type(pressure.get('pressure_side')) is int and pressure.get('pressure_side') in (-1,0,1) else None,
                                'source':'NATIVE_BTC_PRESSURE_CONTEXT' if pressure else None}}
        except Exception:
            self.errors+=1

    def record(self,candidate,*,horizon_status=None):
        try:
            if candidate.get('v168_tp_band')!='BASE' or candidate.get('primary_target_origin') not in ORIGINS:
                return
            self.observations+=1
            if len(self.records)>=MAX_RECORDS:
                self.omitted+=1;return
            sym=_text(candidate.get('symbol'),32);event=_text(candidate.get('signal_event_key'));sig=_text(candidate.get('signal_id'))
            known=candidate.get('signal_known_ts');side=candidate.get('side')
            side=side if type(side) is int and side in (-1,1) else None
            known=known if _clock(known) and known<=self.now else None
            e,sl,tp=(_number(candidate.get(k)) for k in ('entry','stop','tp'))
            order=candidate.get('order_type');order=order if order in ('MARKET','LIMIT') else None
            identity=[sym,event,sig,side,e,sl,tp,order]
            frozen=candidate.get('primary_target_frozen')
            valid=all(x is not None for x in identity) and known is not None and event==signal_event_key(sym,side,known) and type(frozen) is list and frozen==identity and all(type(a) is type(b) for a,b in zip(frozen,identity))
            # Do not synthesize event ID or infer absent source timestamps.
            if not valid:self.missing_identity+=1
            frame=deepcopy(self.frames.get(sym,{'H1':_direction(None),'M15':_direction(None),'M5':_direction(None),'M1':_direction(None),'btc_pressure':{'level':None,'side':None,'source':None}}))
            ctx=candidate.get('v178_context');ctx=ctx if type(ctx) is dict else {}
            alt=ctx.get('alt_trend_v1');alt=alt if type(alt) is dict else {}
            alt_asof=alt.get('asof')
            if alt.get('status') in ('OWN_OBSERVED','OBSERVED') and type(alt_asof) is int and alt_asof==self.now//900000*900000:
                derived={'H1':_direction(alt.get('h1_side'),'ALT_M15_AGGREGATE_H1',alt_asof),
                         'M15':_direction(alt.get('m15_side'),'ALT_M15_STRUCTURE',alt_asof),
                         'confirmation':_text(alt.get('confirmation'),48)}
            else:derived={'H1':_direction(None),'M15':_direction(None),'confirmation':None}
            trigger_tf=candidate.get('trigger_tf')
            trigger_tf=trigger_tf if trigger_tf in ('M1','M5','M15','H1','H4') else None
            structural=candidate.get('v1686_zone');entry_zone=structural.get('kind') if type(structural) is dict else structural
            proof=candidate.get('primary_alt_horizon_proof')
            source=proof.get('source') if type(proof) is dict and horizon_status=='VERIFIED_CONDITIONAL_PRICE_PATH' else None
            source=source if type(source) is dict else {}
            source_tf=TF.get(source.get('step'),'UNKNOWN')
            row={'symbol':sym,'signal_event_key':event if valid else None,'signal_id_sha256':hashlib.sha256(sig.encode()).hexdigest() if valid else None,'signal_known_ts':known,
                 'asof_ts':self.now,'identity_status':'OBSERVED' if valid else 'UNKNOWN',
                 'side':side,'route':_text(candidate.get('v167_route'),96),'model_schema':_text(candidate.get('model_schema')),
                 'order_type':order,'entry':e,'stop':sl,'tp':tp,
                 'target_origin':candidate['primary_target_origin'],'target_kind':_text(candidate.get('target_kind'),96),
                 'entry_zone':_text(entry_zone,96),'target_zone':_text(candidate.get('v1686_target_zone'),96),
                 'setup_timeframe':_text(candidate.get('setup_timeframe'),16),'trigger_tf':trigger_tf,
                 'trigger_signal_known_ts':known if trigger_tf else None,
                 'target_source_tf':source_tf,'target_source_confirmed_ms':source.get('confirmed_ms') if _clock(source.get('confirmed_ms')) and source['confirmed_ms']<=(known or 0) else None,
                 'v171_entry':_text(candidate.get('v171_entry'),96),'htf_state':_text(ctx.get('htf_state'),48),
                 'native_context':frame,'derived_alt_context':derived,'horizon_status':_text(horizon_status,96),
                 'outcome':'NOT_EVALUATED'}
            self.ids[id(candidate)]=len(self.records);self.records.append(row)
        except Exception:self.errors+=1

    def outcome(self,candidate,reason):
        try:
            idx=self.ids.get(id(candidate))
            if idx is not None:self.records[idx]['outcome']=_text(reason,128) or 'UNKNOWN'
        except Exception:self.errors+=1

    def report(self):
        known=[r for r in self.records if r['identity_status']=='OBSERVED']
        return {'version':VERSION,'mode':'PASSIVE_PRIMARY_ONLY','asof_ts':self.now,
            'status':'INCOMPLETE' if self.errors else 'OBSERVED',
            'eligible_base_observations':self.observations,'recorded':len(self.records),
            'omitted':self.omitted,'truncated':self.omitted>0,'missing_recorded_identity':self.missing_identity,
            'known_recorded_unique_events':len({r['signal_event_key'] for r in known}),
            'unknown_direction_records':{tf:sum(r['native_context'][tf]['status']=='UNKNOWN' for r in self.records) for tf in ('H1','M15','M5','M1')},
            'observer_errors':self.errors,'max_records':MAX_RECORDS,'records':deepcopy(self.records)}
