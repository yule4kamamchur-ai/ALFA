"""Explicit 15-minute detached research TTL, never a PAPER policy switch."""
from __future__ import annotations

MAX_RESEARCH_LIMIT_TTL_MIN = 15


def validate_cap(max_ttl_min):
    if max_ttl_min is not None and (
            type(max_ttl_min) is not int or max_ttl_min != MAX_RESEARCH_LIMIT_TTL_MIN):
        raise ValueError('Research TTL cap must be None or integer 15')


def limit_ttl_minutes(candidate, *, max_ttl_min=None, limit=True):
    """Preserve legacy decoding with OFF; never extend a positive TTL."""
    validate_cap(max_ttl_min)
    original = int(candidate.get('limit_ttl_min') or 8)
    if max_ttl_min is None or not limit:
        return original
    if original <= 0:
        raise ValueError('Invalid detached LIMIT lifetime')
    return min(original, max_ttl_min)
