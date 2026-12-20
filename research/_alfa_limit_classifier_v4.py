"""ALFA v4 placement-clock replay. This module has no terminal classifier."""
import json
import re

_MINUTE = 60_000
_MISSING = "OBSERVATION_MISSING"
_MAX_RECEIPT_BYTES = 4_096
_SOURCE_REF = re.compile(r"[0-9a-f]{40}\Z")
_RUN_ID = re.compile(r"[1-9][0-9]*\Z")
_PLACEMENT_FIELDS = frozenset({
    "arm", "canonical_observation", "cursor_at_placement_ms", "episode_id",
    "evaluated", "expiry_ms", "feed", "observed_decision", "original_order_type",
    "pending_fill_scan_observed", "placed_ms", "quote_ms", "run_id", "scan_ms",
    "source_ref", "stop_clock_at_placement_ms",
})


def _ms(value):
    return type(value) is int and 0 <= value <= 2**63 - 1


def detached_bytes(row):
    """Serialize for byte comparison only; this does not attest provenance."""
    try:
        return json.dumps(row, sort_keys=True, separators=(",", ":"),
                          allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, RecursionError):
        return None


def classify_placement(row=None, *, expected_attempt_bytes=None):
    """Report clock eligibility only; caller must independently attest any expected bytes."""
    result = dict(observation=_MISSING, disposition=_MISSING, m1=_MISSING,
                  next_m1_close_ms=None, quote_clock=_MISSING,
                  terminal="UNKNOWN_UNSUPPORTED")
    if type(row) is not dict or row.get("observed_decision") != "PLACED":
        return result
    if set(row) != _PLACEMENT_FIELDS or row.get("original_order_type") != "LIMIT":
        return result
    if row["evaluated"] is not True or row["pending_fill_scan_observed"] is not False:
        return result
    if row["feed"] == "MISSING":
        result["observation"] = "SCAN_NO_FEED"
        return result
    if row["feed"] != "PRESENT" or row["canonical_observation"] is not True:
        return result
    if (type(row["episode_id"]) is not str or not row["episode_id"]
            or row["arm"] not in ("A", "B", "C")
            or type(row["source_ref"]) is not str
            or not _SOURCE_REF.fullmatch(row["source_ref"])
            or row["source_ref"] == "0" * 40
            or type(row["run_id"]) is not str or not _RUN_ID.fullmatch(row["run_id"])):
        return result
    p, t, d = (row[k] for k in ("placed_ms", "scan_ms", "expiry_ms"))
    c, s, q = (row[k] for k in ("cursor_at_placement_ms", "stop_clock_at_placement_ms", "quote_ms"))
    if (not all(_ms(v) for v in (p, t, d, c, s))
            or p != t or p >= d or max(c, s) > p
            or (q is not None and (not _ms(q) or q > p))):
        return result
    if (type(expected_attempt_bytes) is not bytes
            or not 0 < len(expected_attempt_bytes) <= _MAX_RECEIPT_BYTES
            or detached_bytes(row) != expected_attempt_bytes):
        return result
    close = (p // _MINUTE + 1) * _MINUTE
    result.update(observation="OBSERVED", disposition="PLACED",
                  next_m1_close_ms=close,
                  m1="M1_BAR_CLOCK_ELIGIBLE" if close <= d else "PLACED_NO_CLOSABLE_M1")
    # No later scan, quote-clock decision, terminal status, or fill inference.
    return result
