"""OFF-only V171 observer for ONE already-running detached native A.

No market requests, native gate mutation, production caller, or V2 state.
An independently proved exact A is required before the hash-only result can
leave the same runner. This observer compares input provenance, not admission.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import time
import math
from unittest.mock import patch

import alfa_decision_audit as audit
import alfa_v171_source_gate_off_ab as check
import mexc_asset_dna_v171 as dna

VERSION='ALFA_V171_EXISTING_A_OBSERVER_OFF_V1'
MAX_UNIQUE_OBSERVED=128
MAX_SAMPLE_EVENTS=3


def enabled():
    return False


class ExistingAObserver:
    def __init__(self, source_frame_sha256, deadline_s, max_events=MAX_SAMPLE_EVENTS):
        if (not check._is_sha(source_frame_sha256) or
                type(deadline_s) not in (int,float) or
                not math.isfinite(deadline_s) or
                type(max_events) is not int or not 1<=max_events<=MAX_SAMPLE_EVENTS):
            raise ValueError('EXISTING_A_SCOPE_UNKNOWN')
        self.frame_sha=source_frame_sha256
        self.deadline=deadline_s
        self.max_events=max_events
        self._series={}
        self._samples=[]
        self._events=set()
        self._sample_events=set()
        self._history=None
        self._history_sha=None
        self._opened=False
        self._closed=False
        self._consumed=False
        self.observations=0
        self.identity_unknown=0
        self.capture_unknown=0
        self.truncated=False
        self.deadline_hit=False

    def _time(self):
        if time.perf_counter()>=self.deadline:
            self.deadline_hit=True
            return False
        return True

    def _capture(self,c,z,history,now,htf,local,meta,btc_pressure,rel_alpha,btc_macro,
                 validated_challenger):
        if not isinstance(meta,dict) or meta.get('status') not in check.GATES:
            return
        self.observations+=1
        try:
            check._candidate(c)
            ev=check._hash(c['signal_event_key'])
        except Exception:
            self.identity_unknown+=1
            return
        if ev not in self._events:
            if len(self._events)>=MAX_UNIQUE_OBSERVED:
                self.truncated=True
                return
            self._events.add(ev)
        if ev in self._sample_events:
            return
        if len(self._sample_events)>=self.max_events:
            self.truncated=True
            return
        # Consume the fixed first event sample slot even if source is missing;
        # never search for a later more favorable candidate.
        self._sample_events.add(ev)
        if not self._time():
            return
        try:
            if validated_challenger is not False:
                raise ValueError('NATIVE_SCOPE_UNKNOWN')
            m5,m15,h1=self._series[c['symbol']]
            check._input_bounds(history,m5,m15,h1)
            observed_history_sha=check._hash(history)
            if self._history is None:
                self._history=deepcopy(history)
                self._history_sha=observed_history_sha
            elif observed_history_sha!=self._history_sha:
                raise ValueError('NATIVE_HISTORY_CHANGED')
            frozen=(deepcopy(c),deepcopy(z),self._history,now,
                    deepcopy(m5),deepcopy(m15),deepcopy(h1),deepcopy(htf),deepcopy(local))
            metadata=dict(btc_pressure=deepcopy(btc_pressure),rel_alpha=deepcopy(rel_alpha),
                          btc_macro=deepcopy(btc_macro),original_meta=deepcopy(meta))
            receipt=check.source_receipt(*frozen,metadata['btc_pressure'],metadata['rel_alpha'],
                                         metadata['btc_macro'],metadata['original_meta'],
                                         self.frame_sha)
            self._samples.append((ev,frozen,{**metadata,'receipt':receipt,
                'expected_receipt_sha256':check._hash(receipt),
                'verified_source_frame_sha256':self.frame_sha}))
        except Exception:
            self.capture_unknown+=1

    @contextmanager
    def observe_existing_a(self):
        if self._opened or self._consumed:
            raise ValueError('EXISTING_A_SCOPE_CONSUMED')
        self._opened=True
        original_symbol=audit.CycleAudit.symbol
        original_admission=dna.admission
        observer=self

        def symbol(cycle,sym,base,series,flow):
            result=original_symbol(cycle,sym,base,series,flow)
            # No raw copy of seven complete symbols; capture exact native
            # timeframe objects only when a fixed selected gate event occurs.
            try:observer._series[sym]=(series[1],series[2],series[3])
            except (TypeError,IndexError):pass
            return result

        def admission(c,z,history,now,htf=None,local=None,*,evidence_cache=None,
                      btc_pressure=None,rel_alpha=None,btc_macro=None,
                      validated_challenger=False):
            result=original_admission(c,z,history,now,htf,local,
                evidence_cache=evidence_cache,btc_pressure=btc_pressure,
                rel_alpha=rel_alpha,btc_macro=btc_macro,
                validated_challenger=validated_challenger)
            # Always return the exact native result object, even if observation
            # is incomplete. Observer errors cannot change the detached A.
            try:
                observer._capture(c,z,history,now,htf,local,result,btc_pressure,
                                  rel_alpha,btc_macro,validated_challenger)
            except Exception:
                observer.capture_unknown+=1
            return result

        try:
            with patch.object(audit.CycleAudit,'symbol',new=symbol),patch.object(dna,'admission',new=admission):
                yield self
            self._closed=True
        finally:
            self._series.clear()
            if not self._closed:
                self._samples.clear()
                self._history=None

    def discard(self):
        """Explicit upstream abort cleanup; no output or reuse."""
        self._consumed=True
        self._samples.clear();self._series.clear();self._history=None
        self._events.clear();self._sample_events.clear()

    def finish(self, *, exact_a_receipt_verified):
        """Call only after independent full actual A source/receipt/book parity.
        One use only; raw samples are always cleared, including failure.
        """
        if self._consumed:
            return dict(version=VERSION,status='UNKNOWN',reason='SCOPE_ALREADY_CONSUMED',
                        execution_evaluated=False,terminal_evaluated=False)
        self._consumed=True
        try:
            if exact_a_receipt_verified is not True or not self._closed:
                return dict(version=VERSION,status='UNKNOWN',reason='EXACT_A_NOT_VERIFIED',
                            execution_evaluated=False,terminal_evaluated=False)
            rows=[]
            for ev,args,kwargs in self._samples:
                if not self._time():break
                result=check.compare(*args,**kwargs)
                if not self._time():break
                status=result.get('status')
                if status not in ('MATCH_NO_INPUT_DEFECT','SOURCE_OR_CACHE_DISCREPANCY'):
                    rows.append(dict(event_sha256=ev,status='UNKNOWN'))
                    continue
                # Strictly fixed result schema. Never return full native gate
                # payload, raw data, arbitrary reason text, market values or IDs.
                rows.append(dict(event_sha256=ev,status=status,
                    candidate_sha256=result['candidate_sha256'],
                    original_gate=result['original_gate'],
                    native_a_receipt_sha256=result['native_a_receipt_sha256'],
                    native_b_receipt_sha256=result['native_b_receipt_sha256'],
                    native_context_same=result['native_context_same'],
                    native_cache_same=result['native_cache_same'],
                    native_gate_result_same=result['native_gate_result_same'],
                    recomputed_gate_sha256=check._hash(result['recomputed_gate'])))
            compared=sum(r['status']!='UNKNOWN' for r in rows)
            return dict(version=VERSION,status='OBSERVED' if compared else 'UNKNOWN',
                reason=None if compared else 'NO_COMPLETE_SOURCE_SAMPLE',
                source_frame_sha256=self.frame_sha,
                targeted_native_gate_observations=self.observations,
                known_unique_events_lower_bound=len(self._events),
                sampled_unique_events=len(self._sample_events),
                source_compared_unique_events=compared,
                unknown_sample_events=len(self._sample_events)-compared,
                identity_unknown_observations=self.identity_unknown,
                capture_unknown_observations=self.capture_unknown,
                scope_truncated=self.truncated,deadline_hit=self.deadline_hit,
                source_match_events=sum(r['status']=='MATCH_NO_INPUT_DEFECT' for r in rows),
                source_discrepancy_events=sum(r['status']=='SOURCE_OR_CACHE_DISCREPANCY' for r in rows),
                native_cache_match_events=sum(r.get('native_cache_same') is True for r in rows),
                native_context_match_events=sum(r.get('native_context_same') is True for r in rows),
                native_gate_result_match_events=sum(r.get('native_gate_result_same') is True for r in rows),
                original_gate_counts={gate:sum(r.get('original_gate')==gate for r in rows)
                                      for gate in check.GATES},
                observation_rows_sha256=check._hash(rows),final_admission_evaluated=False,
                execution_evaluated=False,terminal_evaluated=False)
        except Exception:
            return dict(version=VERSION,status='UNKNOWN',reason='SOURCE_OBSERVER_INCOMPLETE',
                        execution_evaluated=False,terminal_evaluated=False)
        finally:
            self.discard()
