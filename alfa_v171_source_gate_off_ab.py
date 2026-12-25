"""OFF-only detached comparison of three V171 source gates.

No production caller, market I/O, entry/order mutation, or gate relaxation.
The caller must use an already verified immutable source frame and original native
admission receipt. A changed gate result is an input discrepancy, not admission.
"""
from __future__ import annotations

import hashlib
import json
import math
from copy import deepcopy

import mexc_asset_dna_v171 as dna
import mexc_early_v1687 as early
import mexc_supertrend_v166 as st
from mexc_direction import signal_event_key

VERSION = 'ALFA_V171_SOURCE_GATE_OFF_AB_V1'
MAX_HISTORY_ROWS = 8192
MAX_SERIES_ROWS = 2048
MAX_HASH_BYTES = 16 * 1024 * 1024
GATES = ('V171_MEMORY_RETEST_NEEDS_TREND', 'V1711_FLAT_WITHOUT_BREAK',
         'V171_NONPREF_MARKET_NEEDS_PROOF')


def enabled():
    return False


def _hash(value):
    # Bounded streaming serialization; exact ordered compact JSON hash.
    digest = hashlib.sha256()
    byte_count = 0
    encoder = json.JSONEncoder(ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    for piece in encoder.iterencode(value):
        chunk = piece.encode()
        byte_count += len(chunk)
        if byte_count > MAX_HASH_BYTES:
            raise ValueError('SOURCE_INPUT_CAP')
        digest.update(chunk)
    return digest.hexdigest()


def _input_bounds(history, five, fifteen, hour):
    if (not isinstance(history, (list, tuple)) or len(history) > MAX_HISTORY_ROWS or
            any(not isinstance(rows, (list, tuple)) or len(rows) > MAX_SERIES_ROWS
                for rows in (five, fifteen, hour))):
        raise ValueError('SOURCE_INPUT_CAP')


def _is_sha(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _closed(rows, step, asof, minimum):
    # No source repair, sorting, filling, or future labels.
    closed = [b for b in rows if type(b.ts) is int and b.ts + step <= asof]
    if (not closed or len(closed) < minimum or
            not st.valid_series(closed[-minimum:], step, minimum) or
            not st.contiguous(closed, step, minimum) or
            not 0 <= asof - closed[-1].ts - step < step):
        return None
    return closed


def _bars(rows):
    return [[b.ts, b.open, b.high, b.low, b.close] for b in rows]


def _candidate(c):
    fields = ('symbol', 'signal_event_key', 'signal_id', 'signal_known_ts',
              'v167_route', 'model_schema', 'side', 'order_type',
              'entry', 'stop', 'tp', 'tick')
    if not all(k in c for k in fields):
        raise ValueError('CANDIDATE_IDENTITY_UNKNOWN')
    if (not all(isinstance(c[k], str) and c[k] for k in fields[:3] + fields[4:6])
            or type(c['side']) is not int or c['side'] not in (-1, 1)
            or c['order_type'] not in ('MARKET', 'LIMIT')
            or type(c['signal_known_ts']) is not int
            or not all(_number(c[k]) and c[k] > 0 for k in fields[-4:])
            or c['signal_known_ts'] <= 0
            or c['signal_event_key'] != signal_event_key(c['symbol'], c['side'], c['signal_known_ts'])
            or c['side'] * (c['entry'] - c['stop']) <= 0
            or c['side'] * (c['tp'] - c['entry']) <= 0):
        raise ValueError('CANDIDATE_IDENTITY_UNKNOWN')
    return [c[k] for k in fields]


def _overlap(c, htf, local):
    # Exact native predicate shapes; NEVER used to change admission.
    side = c['side']
    expansion = (local.get('side') == side and
                 float(local.get('er') or 0) >= .55 and
                 float(local.get('move_atr') or 0) >= 1.)
    route = c['v167_route']
    regime = htf.get('state', 'UNKNOWN')
    return {
        GATES[0]: route == 'MEMORY_RETEST' and not (
            htf.get('side') == side and (regime == 'TREND' or expansion)),
        GATES[1]: regime == 'FLAT' and not (expansion or route in dna.SWEEP_ROUTES),
        # NONPREF includes native historical proof and moderate BTC/relative
        # exception. Don't infer a hidden predicate from first-reason output.
        GATES[2]: None,  # filled only by the validated diagnostic mirror
    }


def _nonpref_diagnostic(c, history, asof, meta, btc_pressure, rel_alpha, btc_macro):
    # Diagnostic mirror of the native NONPREF predicate, not an admission path.
    # Preserve first placement / exact route/source/quality/cost and grouping.
    cls = dna.asset_class(c['symbol'])
    sh_mkt = {}
    causal_observations = 0
    for h in history:
        if h.get('v167_route') != c['v167_route']:
            continue
        end = h.get('closed_ts')
        start = h.get('placed_ts') or h.get('opened_ts')
        value = h.get('net_r')
        key = h.get('signal_event_key') or h.get('trade_id')
        if (not h.get('symbol') or not key or not isinstance(end, int) or
                not isinstance(start, int) or not start < end < asof or
                asof-end > 21*86400000 or h.get('quality') not in (
                    'OBSERVED_M1', 'AMBIGUOUS_LIMIT_FILL', 'PARTIAL_ENTRY_BAR',
                    'QUOTE_EXIT_UNOBSERVED_INTRABAR') or
                h.get('close_origin') == 'MANUAL' or
                h.get('cost_status') != 'FUNDING_SETTLED_RATE_MARK_PROXY' or
                not isinstance(value, (int, float)) or not math.isfinite(value)):
            continue
        if (h.get('alpha_exit_policy') != dna.POLICY or
                not str(h.get('model_schema') or '').startswith(dna.SCHEMA_PREFIX) or
                h.get('source') != 'SHADOW' or
                (h.get('order_type') or h.get('route')) != 'MARKET'):
            continue
        causal_observations += 1
        k = (h['symbol'], key)
        order = (start, str(h.get('model_schema')), str(h.get('signal_id')), end)
        row = (order, max(-4., min(6., value)),
               .4 if h.get('quality') == 'AMBIGUOUS_LIMIT_FILL' else 1., end, h)
        if k not in sh_mkt or order < sh_mkt[k][0]:
            sh_mkt[k] = row
    matched = [x for x in sh_mkt.values() if x[4].get('side') == c['side']
               and dna.asset_class(x[4]['symbol']) == cls]
    ev = meta['v171_evidence']
    exact_proven = ev['route_exact_effective_n'] >= 3 and (ev['route_exact_mean_r'] or 0) > 0
    shadow_proven = sum(x[2] for x in matched) >= 10 and sum(x[1]*x[2] for x in matched) > 0
    pr = btc_pressure if isinstance(btc_pressure, dict) else {}
    rel = rel_alpha if isinstance(rel_alpha, dict) else {}
    macro = btc_macro if isinstance(btc_macro, dict) else {}
    if not pr and isinstance(macro.get('pressure'), dict):
        pr = macro['pressure']
    p_level = int(pr.get('level') or 0) if isinstance(pr.get('level'), (int,float)) else 0
    p_side = int(pr.get('pressure_side') or 0) if isinstance(pr.get('pressure_side'), (int,float)) else 0
    z15 = pr.get('z_15m')
    z15_ok = isinstance(z15,(int,float)) and abs(float(z15)) < 2.5
    side = c['side']
    moderate = c['order_type'] == 'MARKET' and p_level == 1 and z15_ok and (
        (side == 1 and p_side == 1 and rel.get('label') == 'LEADER') or
        (side == -1 and p_side == -1 and rel.get('label') == 'LAGGARD'))
    predicate = (not meta['v171_preferred'] and c['order_type'] == 'MARKET' and
                 not exact_proven and not shadow_proven and not moderate)
    return {'predicate': predicate, 'route_exact_proven': exact_proven,
            'shadow_proven': shadow_proven, 'moderate_market_exception': moderate,
            'causal_shadow_market_observations': causal_observations,
            'native_shadow_market_dedup_keys': len(sh_mkt),
            'duplicate_shadow_market_observations': causal_observations-len(sh_mkt),
            'verified_shadow_event_keys': sum(dna._native_recovery_event(x[4]) is not None
                                              for x in sh_mkt.values()),
            'shadow_trade_id_fallback_keys': sum(not x[4].get('signal_event_key')
                                                 for x in sh_mkt.values()),
            'same_side_class_native_dedup_keys': len(matched),
            'same_side_class_verified_event_keys': sum(dna._native_recovery_event(x[4]) is not None
                                                        for x in matched),
            'same_side_class_weight': sum(x[2] for x in matched)}


def _unknown(reason):
    return {'version': VERSION, 'status': 'UNKNOWN', 'reason': reason,
            'execution_evaluated': False, 'terminal_evaluated': False}


def source_receipt(c, z, history, asof, five, fifteen, hour, observed_htf,
                   observed_local, btc_pressure, rel_alpha, btc_macro,
                   original_meta, source_frame_sha256):
    """Create hash-only binding in an isolated exact native fixture/capture.
    Its digest must be independently bound to the original verified frame;
    a digest generated after the fact is NOT live provenance.
    """
    _input_bounds(history, five, fifteen, hour)
    if not _is_sha(source_frame_sha256):
        raise ValueError('SOURCE_FRAME_UNKNOWN')
    return {
        'version': VERSION, 'asof': asof, 'source_frame_sha256': source_frame_sha256,
        'candidate_sha256': _hash(_candidate(c)),
        'event_sha256': _hash(c['signal_event_key']),
        'candidate_payload_sha256': _hash(c),
        'reference_sizing_sha256': _hash(z),
        'history_sha256': _hash(history),
        'closed_series_sha256': _hash([_bars([b for b in rows if b.ts + step <= asof])
                                       for rows, step in ((five, 300000),
                                                          (fifteen, 900000),
                                                          (hour, 3600000))]),
        'native_context_sha256': _hash([observed_htf, observed_local]),
        'market_context_sha256': _hash([btc_pressure, rel_alpha, btc_macro]),
        'native_admission_sha256': _hash(original_meta),
    }


def compare(c, z, history, asof, five, fifteen, hour, observed_htf,
            observed_local, *, btc_pressure=None, rel_alpha=None, btc_macro=None,
            original_meta, receipt, expected_receipt_sha256,
            verified_source_frame_sha256, validated_challenger=False):
    """A: original native context/cached evidence.
    B: same native admission with independent closed source context/direct evidence.
    Both are detached. No threshold, route, geometry, market or finance changes.
    Neither arm can claim final gate admission, fills or P&L.
    """
    try:
        _input_bounds(history, five, fifteen, hour)
        if (type(asof) is not int or asof <= 0 or
                type(validated_challenger) is not bool or validated_challenger or
                not _is_sha(expected_receipt_sha256) or
                not _is_sha(verified_source_frame_sha256) or
                _hash(receipt) != expected_receipt_sha256):
            return _unknown('ORIGINAL_RECEIPT_UNKNOWN')
        if not 0 < c.get('signal_known_ts', 0) <= asof:
            return _unknown('SIGNAL_CLOCK_UNKNOWN')
        expected = source_receipt(c, z, history, asof, five, fifteen, hour,
                                  observed_htf, observed_local, btc_pressure,
                                  rel_alpha, btc_macro, original_meta,
                                  verified_source_frame_sha256)
        if receipt != expected:
            return _unknown('ORIGINAL_SOURCE_MISMATCH')
        if not isinstance(original_meta, dict) or original_meta.get('status') not in GATES:
            return _unknown('NOT_SCOPED_GATE')
        f = _closed(five, 300000, asof, 16)
        m = _closed(fifteen, 900000, asof, st.WARMUP)
        h = _closed(hour, 3600000, asof, 9)
        if f is None or m is None or h is None:
            out = _unknown('CLOSED_SOURCE_INCOMPLETE_OR_STALE')
            out['unknown_timeframes'] = [label for label, rows in (
                ('M5', f), ('M15', m), ('H1', h)) if rows is None]
            return out
        native_htf = st.context(m, h, asof)
        native_local = early.local_context(f, m, h, asof)
        if (not native_htf or native_htf.get('recent_session_gap') or
                not _number(native_local.get('atr')) or native_local['atr'] <= 0):
            return _unknown('NATIVE_CONTEXT_UNKNOWN')
        owned_c, owned_z, owned_history = deepcopy(c), deepcopy(z), deepcopy(history)
        cache = dna.EvidenceCache(owned_history, asof)
        args = dict(btc_pressure=deepcopy(btc_pressure), rel_alpha=deepcopy(rel_alpha),
                    btc_macro=deepcopy(btc_macro), validated_challenger=False)
        a = dna.admission(owned_c, owned_z, owned_history, asof, observed_htf,
                          observed_local, evidence_cache=cache, **args)
        if _hash(a) != receipt['native_admission_sha256']:
            return _unknown('BASELINE_NATIVE_RECEIPT_MISMATCH')
        # Compare the same original context with cache removed before changing context.
        cold = dna.admission(owned_c, owned_z, owned_history, asof, observed_htf,
                             observed_local, evidence_cache=None, **args)
        b = dna.admission(owned_c, owned_z, owned_history, asof, native_htf,
                          native_local, evidence_cache=None, **args)
        if (_hash(owned_c)!=receipt['candidate_payload_sha256'] or
                _hash(owned_z)!=receipt['reference_sizing_sha256'] or
                _hash(owned_history)!=receipt['history_sha256']):
            return _unknown('NATIVE_INPUT_MUTATION')
        context_same = _hash([native_htf, native_local]) == receipt['native_context_sha256']
        cache_same = _hash(a) == _hash(cold)
        result_same = _hash(a) == _hash(b)
        overlaps_a = _overlap(c, observed_htf or {}, observed_local or {})
        overlaps_b = _overlap(c, native_htf, native_local)
        proof_a = _nonpref_diagnostic(c, history, asof, a, btc_pressure, rel_alpha, btc_macro)
        proof_b = _nonpref_diagnostic(c, history, asof, b, btc_pressure, rel_alpha, btc_macro)
        # Diagnostic predicate can be masked by earlier native rejection; it is
        # not another blocked event. If observed native reason contradicts it, HOLD.
        for meta, proof in ((a, proof_a), (b, proof_b)):
            if ((meta.get('status') == GATES[2] and not proof['predicate']) or
                    (meta.get('eligible') is True and proof['predicate'])):
                return _unknown('NONPREF_DIAGNOSTIC_NATIVE_MISMATCH')
        overlaps_a[GATES[2]] = proof_a['predicate']
        overlaps_b[GATES[2]] = proof_b['predicate']
        return {
            'version': VERSION, 'status': 'MATCH_NO_INPUT_DEFECT' if context_same and
                 cache_same and result_same else 'SOURCE_OR_CACHE_DISCREPANCY',
            'source_frame_sha256': verified_source_frame_sha256,
            'decision_asof': asof,
            'signal_age_ms': asof-c['signal_known_ts'],
            'closed_source_age_ms': {'M5':asof-f[-1].ts-300000,
                                     'M15':asof-m[-1].ts-900000,
                                     'H1':asof-h[-1].ts-3600000},
            'candidate_sha256': receipt['candidate_sha256'],
            'event_sha256': receipt['event_sha256'],
            'original_gate': a.get('status'), 'recomputed_gate': b.get('status'),
            'native_context_same': context_same, 'native_cache_same': cache_same,
            'native_gate_result_same': result_same,
            'native_a_receipt_sha256': _hash(a), 'native_b_receipt_sha256': _hash(b),
            'scope_observations_a': overlaps_a, 'scope_observations_b': overlaps_b,
            'market_proof_a': proof_a, 'market_proof_b': proof_b,
            'geometry_unchanged': True, 'reference_sizing_unchanged': True,
            'execution_evaluated': False, 'terminal_evaluated': False,
        }
    except ValueError as error:
        return _unknown('SOURCE_INPUT_CAP' if str(error) == 'SOURCE_INPUT_CAP'
                        else 'SOURCE_CONTRACT_INVALID')
    except (KeyError, TypeError, OverflowError, AttributeError, RecursionError):
        return _unknown('SOURCE_CONTRACT_INVALID')
