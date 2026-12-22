"""Optional OFF evidence annotation; no network, no scanner/strategy hooks, no state."""
from dataclasses import dataclass


@dataclass(frozen=True)
class ClockEvidence:
    kind: str
    source_ms: int | None = None
    age_ms: int | None = None
    source_equals_native: bool = False


def classify(*, enabled=False, wire=None, symbol=None, native_capture_ms=None, native_quote_ms=None):
    """Call ONLY with identity-bound wire row and native validator's original wall-clock argument.
    It is not a standalone receipt validator, price validation, or freshness threshold. If provenance
    or capture-time argument is unavailable pass no wire row; do not reconstruct it from public JSON.
    """
    if enabled is not True: return None
    if type(native_capture_ms) is not int or not 10**12<=native_capture_ms<10**13:
        return ClockEvidence('UNKNOWN_CAPTURE_CLOCK')
    if type(native_quote_ms) is not int or not 0<native_quote_ms<=native_capture_ms:
        return ClockEvidence('UNKNOWN_NATIVE_CLOCK')
    if type(wire) is not dict or type(symbol) is not str or wire.get('symbol')!=symbol:
        return ClockEvidence('UNKNOWN_WIRE_PROVENANCE')
    t=wire.get('timestamp')
    if t is None or type(t) is str and t=='' or type(t) is int and t==0:
        return ClockEvidence('SCANNER_FALLBACK_NO_EXCHANGE_CLOCK'
                             if native_quote_ms==native_capture_ms else 'MISMATCH_WITH_NATIVE')
    if type(t) is str:
        if not 1<=len(t)<=13 or not t.isascii() or not t.isdecimal():
            return ClockEvidence('UNKNOWN_INVALID_EXCHANGE_CLOCK')
        t=int(t)
    elif type(t) is not int:
        return ClockEvidence('UNKNOWN_INVALID_EXCHANGE_CLOCK')
    if not 0<t<10**13: return ClockEvidence('UNKNOWN_INVALID_EXCHANGE_CLOCK')
    if t<10**10: t*=1000
    if t>native_capture_ms:
        if t-native_capture_ms<=5000 and native_quote_ms==native_capture_ms:
            return ClockEvidence('FUTURE_EXCHANGE_CLAMPED',source_ms=t)
        return ClockEvidence('UNKNOWN_FUTURE_OR_MISMATCH',source_ms=t)
    if t!=native_quote_ms: return ClockEvidence('MISMATCH_WITH_NATIVE',source_ms=t)
    return ClockEvidence('DOCUMENTED_EXCHANGE_CLOCK',t,native_capture_ms-t,True)
