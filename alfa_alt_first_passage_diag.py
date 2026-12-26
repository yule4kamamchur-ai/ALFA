"""Explicit default-OFF, same-native-pass historical trial diagnostics.

No data requests, replay, source selection, gate or proof changes. A prospective
record describes evaluated conditional paths, not executions/probabilities.
Only hashed event/variant/window identities and bounded counts leave the scope.
"""
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar

VERSION='ATLAS_ALT_FIRST_PASSAGE_DIAG_V1'
_REQUEST=ContextVar('atlas_alt_first_passage_requested',default=False)
MAX_VARIANTS=10000
MAX_RECORDS=64
M15=900000
HORIZON=16
MAX_FRAME=145
MAX_WINDOWS=8
EVALUATED=('VERIFIED_CONDITIONAL_PRICE_PATH','NO_TP_FIRST','NO_COMPATIBLE_WINDOWS')
WINDOW_OUTCOMES=('STOP_FIRST','TIMEOUT','TP_FIRST')
TF={900000:'M15',3600000:'H1',14400000:'H4'}
ZONE_KINDS=('ORDER_BLOCK','ACCUMULATION','FVG','SWEEP_MSS')


@contextmanager
def capture(enabled=False):
    """Caller-owned explicit scope; no environment or runtime switch."""
    token=_REQUEST.set(enabled is True)
    try:yield
    finally:_REQUEST.reset(token)


def requested():
    return _REQUEST.get() is True


def _source(source):
    if type(source) is not dict:return ('UNKNOWN','UNKNOWN',None)
    if source.get('source_type')=='OPPOSING_ZONE':
        zone=source.get('zone')
        if type(zone) is not dict:return ('UNKNOWN','UNKNOWN',None)
        return ('OPPOSING_ZONE',TF.get(zone.get('step'),'UNKNOWN'),zone.get('kind') if zone.get('kind') in ZONE_KINDS else None)
    if type(source.get('step')) is int and source['step'] in TF:return ('SWING',TF[source['step']],None)
    return ('UNKNOWN','UNKNOWN',None)


def _counts():
    return dict.fromkeys(WINDOW_OUTCOMES,0)


class Observer:
    def __init__(self,now):
        self.now=now
        self.rows={}
        self.cap_omissions=0
        self.errors=0

    def _note(self,key,kind,value):
        if key not in self.rows:
            if len(self.rows)>=MAX_VARIANTS:
                self.cap_omissions+=1;return
            self.rows[key]={}
        row=self.rows[key]
        if kind not in row:row[kind]=value
        elif row[kind]!=value:row['conflict']=True

    def offer(self,key,source):
        try:self._note(key,'source',_source(source))
        except Exception:self.errors+=1

    def status(self,key,reason):
        try:self._note(key,'status',reason)
        except Exception:self.errors+=1

    def paths(self,key,m15_count,h1_count,cutoff,paths):
        """Observe the original native loop's output, never rerun it."""
        try:
            from alfa_primary_depth_gate import _hash
            if (type(m15_count) is not int or not HORIZON+16<=m15_count<=MAX_FRAME
                    or type(h1_count) is not int or not 15<=h1_count<=MAX_FRAME
                    or type(cutoff) is not int or not 0<cutoff<=self.now
                    or type(paths) is not tuple):
                raise ValueError('PATH_COVERAGE')
            possible=len(range(m15_count-HORIZON-1,14,-HORIZON))
            if not 0<=len(paths)<=possible<=MAX_WINDOWS:raise ValueError('WINDOW_COUNT')
            tally=_counts();prior_start=None
            for path in paths:
                if type(path) is not tuple or len(path)!=4:raise ValueError('WINDOW_SHAPE')
                start,end,event,result=path
                if (not all(type(t) is int and t%M15==0 for t in (start,end,event))
                        or not 0<start<event<=end<cutoff or end-start!=HORIZON*M15
                        or result not in ('STOP','TP','TIMEOUT') or (result=='TIMEOUT' and event!=end)
                        or (prior_start is not None and end>prior_start)):
                    raise ValueError('WINDOW_CAUSALITY')
                prior_start=start;tally[{'STOP':'STOP_FIRST','TIMEOUT':'TIMEOUT','TP':'TP_FIRST'}[result]]+=1
            # The native outcome clocks are input to an opaque receipt hash
            # only, not retained/exported raw. Counts are actual evaluated
            # distinct nonoverlapping trials for this one frozen variant.
            path_receipt=_hash([key,m15_count,h1_count,cutoff,paths])
            self._note(key,'paths',dict(m15_frame_bars=m15_count,h1_frame_bars=h1_count,
                possible_native_windows=possible,compatible_windows=len(paths),window_outcomes=tally,
                window_receipt_sha256=path_receipt))
        except Exception:self.errors+=1

    def report(self,targets,snapshots,statuses,key_for):
        """Join exact original audit snapshot, never infer identity or outcomes."""
        from alfa_primary_depth_gate import _hash,variant_id
        observed=duplicates=unknown_id=missing=0;variants={};seen_keys=set()
        if not len(targets)==len(snapshots)==len(statuses)<=MAX_VARIANTS:
            return dict(version=VERSION,status='INCOMPLETE',reason='TARGET_COVERAGE_UNKNOWN')
        for (_,c,_),snap,status in zip(targets,snapshots,statuses):
            if c.get('primary_target_origin')!='ALTERNATIVE_BASE':continue
            observed+=1
            # The original stable event/variant fields have already been
            # validated in the native audit. Do not repair missing identity.
            if (snap is None or snap[0]!='ALTERNATIVE_BASE' or snap[4] is None or snap[5] is None):
                unknown_id+=1;continue
            vid=variant_id(c)
            if vid is None or vid!=_hash(list(snap[5])):unknown_id+=1;continue
            key=key_for(c);seen_keys.add(key);native=self.rows.get(key)
            path=None;path_class='NOT_EVALUATED';source=('UNKNOWN','UNKNOWN',None)
            if native is not None:source=native.get('source',source)
            if (native is None or native.get('conflict') or native.get('status')!=status):
                path_class='UNKNOWN';missing+=1
            elif status in EVALUATED:
                data=native.get('paths')
                if data is None or source[0]=='UNKNOWN' or source[1]=='UNKNOWN':
                    path_class='UNKNOWN';missing+=1
                else:
                    outcomes=data['window_outcomes'];count=data['compatible_windows']
                    expected=('VERIFIED_CONDITIONAL_PRICE_PATH' if outcomes['TP_FIRST'] else
                              'NO_TP_FIRST' if count else 'NO_COMPATIBLE_WINDOWS')
                    if status!=expected:
                        path_class='UNKNOWN';missing+=1
                    else:
                        path=data
                        if expected=='VERIFIED_CONDITIONAL_PRICE_PATH':path_class='TP_FIRST_PRESENT'
                        elif expected=='NO_COMPATIBLE_WINDOWS':path_class='NO_COMPATIBLE_WINDOWS'
                        elif outcomes['STOP_FIRST'] and outcomes['TIMEOUT']:path_class='MIXED_STOP_TIMEOUT'
                        elif outcomes['STOP_FIRST']:path_class='STOP_ONLY'
                        else:path_class='TIMEOUT_ONLY'
            elif native.get('paths') is not None:
                path_class='UNKNOWN';missing+=1
            row=dict(event_sha256=_hash(snap[4]),variant_sha256=vid,source_type=source[0],source_tf=source[1],zone_kind=source[2],
                     side=c.get('side'),order_type=c.get('order_type'),horizon_status=status,path_class=path_class,
                     m15_frame_bars=None,h1_frame_bars=None,possible_native_windows=None,
                     compatible_windows=None,window_outcomes=None,window_receipt_sha256=None)
            if path is not None:row.update(path)
            if vid in variants:
                duplicates+=1
                if variants[vid]!=row:variants[vid]=None
            else:variants[vid]=row
        by_source={};records=[];conflicts=sum(v is None for v in variants.values())
        for row in variants.values():
            if row is None:continue
            records.append(row)
            source=row['source_type'];tf=row['source_tf']
            # OPPOSING_ZONE roll-up remains separate from source-TF grouping.
            keys=(source+'_'+tf,source+'_ALL')
            for key in keys:
                a=by_source.setdefault(key,dict(unique_variants=0,events=set(),path_evaluated_variants=0,
                    path_unknown_variants=0,path_not_evaluated_variants=0,no_tp_first_variants=0,
                    compatible_windows=0,window_outcomes=_counts(),no_tp_first_compatible_windows=0,
                    no_tp_first_windows=_counts(),no_tp_first_classes=Counter(),horizon_status=Counter(),
                    m15_frame_bars=Counter()))
                a['unique_variants']+=1;a['events'].add(row['event_sha256'])
                a['horizon_status'][row['horizon_status'] or 'UNKNOWN']+=1
                cls=row['path_class']
                if cls=='UNKNOWN':a['path_unknown_variants']+=1
                elif cls=='NOT_EVALUATED':a['path_not_evaluated_variants']+=1
                else:
                    a['path_evaluated_variants']+=1
                    a['compatible_windows']+=row['compatible_windows']
                    a['m15_frame_bars'][str(row['m15_frame_bars'])]+=1
                    for k in WINDOW_OUTCOMES:a['window_outcomes'][k]+=row['window_outcomes'][k]
                    if cls in ('STOP_ONLY','TIMEOUT_ONLY','MIXED_STOP_TIMEOUT'):
                        a['no_tp_first_variants']+=1;a['no_tp_first_classes'][cls]+=1
                        a['no_tp_first_compatible_windows']+=row['compatible_windows']
                        for k in WINDOW_OUTCOMES:a['no_tp_first_windows'][k]+=row['window_outcomes'][k]
        for a in by_source.values():
            a['unique_events']=len(a.pop('events'))
            for k in ('no_tp_first_classes','horizon_status','m15_frame_bars'):a[k]=dict(a[k])
        # Unjoined source-phase variants are explicit; they cannot contribute
        # to exact final-roster counts. Display cap does not truncate totals.
        unjoined=len(self.rows.keys()-seen_keys)
        records.sort(key=lambda r:(r['horizon_status']!='NO_TP_FIRST',r['variant_sha256']))
        return dict(version=VERSION,status='OBSERVED' if not (self.errors or self.cap_omissions or unknown_id or missing or conflicts or unjoined) else 'INCOMPLETE',
                    observed_base_rows=observed,unique_variants=len(records),unique_events=len({r['event_sha256'] for r in records}),
                    duplicate_observations=duplicates,unknown_identity_observations=unknown_id,
                    conflicting_variant_records=conflicts,missing_path_observations=missing,
                    unjoined_source_rows=unjoined,observer_errors=self.errors,scope_cap_omissions=self.cap_omissions,
                    omitted=max(0,len(records)-MAX_RECORDS),records=records[:MAX_RECORDS],
                    by_source=by_source,source_group_rollups_overlap=True,window_unit='DISTINCT_NONOVERLAPPING_PER_FROZEN_VARIANT',
                    historical_market_windows_may_overlap_across_variants=True,actual_execution_or_profit='NOT_MEASURED')
