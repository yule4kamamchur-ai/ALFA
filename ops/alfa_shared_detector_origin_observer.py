"""Detached PR102 observer bound to one existing native A and one local B."""
from contextlib import contextmanager
from copy import deepcopy
from unittest.mock import patch
from time import perf_counter_ns

ROUTES=frozenset({'ST_LIMIT_RETEST','SMC_ORDER_BLOCK','SMC_ACCUMULATION'})

class Observer:
    def __init__(self,p,proposal_module,deadline_ns):
        self.p=p;self.mod=proposal_module;self.deadline=deadline_ns
        self.pending=None;self.recorded=None;self.attempts=0;self.failed=False
        self._sealed=None;self._taken=False;self._finished=False
    def within(self):return type(self.deadline) is int and perf_counter_ns()<self.deadline
    @contextmanager
    def observe_existing_a(self):
        orig=self.p.prepare;orig_disp=self.p.dna.displaced
        def prepare(sc,base,raw,history,unfilled,consumed,now,m1,m5,m15,h1,spec):
            saved=None
            try:
                if self.recorded is None and self.pending is None and self.attempts<2 and self.within() and self.p.route(raw) in ROUTES:
                    self.attempts+=1
                    if type(base) is not dict or len(base)>512 or type(consumed) is not dict or len(consumed)>10000:raise ValueError('SOURCE_CAP')
                    saved=deepcopy((base,raw,consumed,spec))
            except Exception:self.failed=True
            c=orig(sc,base,raw,history,unfilled,consumed,now,m1,m5,m15,h1,spec)
            if saved is not None and type(c) is dict and self.within():self.pending=(c,sc,now,saved)
            return c
        def displaced(c,series,zones,when,**kw):
            result=orig_disp(c,series,zones,when,**kw)
            # A instrumentation cannot replace/raise from the original result.
            try:
                if not kw:self.record_displaced(c,series,zones,when,result)
            except Exception:self.failed=True;self.pending=None
            return result
        with patch.object(self.p,'prepare',side_effect=prepare),patch.object(self.p.dna,'displaced',side_effect=displaced):
            yield self
    def record_displaced(self,c,series,zones,when,result):
        if self.recorded is not None or self.pending is None or not self.within():return
        actual,sc,now,saved=self.pending
        if c is not actual or when!=now:return
        try:
            if len(series)<5 or len(series)>8 or any(len(rows)>4096 for rows in series) or len(zones)>256:raise ValueError('SOURCE_CAP')
            self.recorded=(sc,now,saved,deepcopy((c,series,zones,result)))
        except Exception:self.failed=True
        finally:self.pending=None
    def finish(self,*,exact_a_receipt_verified):
        summary=dict(status='UNKNOWN',proposal_matches=0,proposal_unknown=1,proposal_candidates=0)
        if self._finished:return summary
        self._finished=True
        try:
            if exact_a_receipt_verified is not True or self.failed or self.mod is None or not self.within():return summary
            if self.recorded is None:return {**summary,'status':'NO_ELIGIBLE_SOURCE' if not self.attempts else 'UNKNOWN'}
            sc,now,saved,data=self.recorded;base,raw,consumed,spec=saved;c,series,zones,actual=data
            name=c.get('v167_route');st=name=='ST_LIMIT_RETEST'
            if name not in ROUTES:return summary
            ck=self.mod._confirmed_st_detector_level if st else self.mod._confirmed_smc_proximal
            if ck(c,raw) is None:return summary
            fn=self.mod.detector_retest_origin_proposal if st else self.mod.detector_smc_origin_proposal
            proposed=fn(sc,deepcopy(c),deepcopy(series),deepcopy(zones),now,base=deepcopy(base),consumed=deepcopy(consumed),spec=deepcopy(spec))
            if not self.within() or (proposed['baseline'],proposed['baseline_reason'])!=actual:return summary
            extra=proposed['additional']
            if type(extra) is not list or len(extra)>4:return summary
            if proposed.get('status')=='NO_DISTINCT_VALID_NATIVE_GEOMETRY' and not extra:return dict(status='NO_ELIGIBLE_SOURCE',proposal_matches=1,proposal_unknown=0,proposal_candidates=0)
            if proposed.get('status')!='NATIVE_ORIGIN_CANDIDATE_ONLY' or not extra:return summary
            self._sealed=deepcopy(dict(candidate=c,series=series,zones=zones,now=now,
                baseline=actual[0],baseline_reason=actual[1],additional=extra))
            return dict(status='OBSERVED',proposal_matches=1,proposal_unknown=0,proposal_candidates=len(extra))
        except Exception:return summary
        finally:self.pending=None;self.recorded=None
    def take_native_b(self):
        if self._taken or not self._finished or not self.within():return None
        self._taken=True;seal=self._sealed;self._sealed=None
        return seal # internal owned object only; never returned as public result
    def discard(self):
        self.pending=None;self.recorded=None;self._sealed=None;self._taken=True;self._finished=True
