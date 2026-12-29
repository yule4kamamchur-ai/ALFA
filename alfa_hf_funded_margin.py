"""Versioned ordinary HF PAPER collateral allowance.

Uses actual funded cash/equity room after existing reservations, never
increases risk, changes sizing, or opens orders by itself. The old 100-USDT
witness remains independently replayable after flag changes.
"""
import math
import os

FLAG = "ALFA_HF_FUNDED_COLLATERAL_ENABLED"
VERSION = "ALFA_HF_FUNDED_COLLATERAL_V1"
KEY = "funded_margin_policy"
LEGACY_CEILING = 100.0
CLEAN_ECONOMICS = "ALFA_PRIMARY_CLEAN_COST_ROUNDING_V2"


def _number(v):
    if type(v) not in (int,float) or not math.isfinite(v) or v < 0:
        raise ValueError("funded collateral not known")
    return float(v)


def _equal(a,b):
    return math.isclose(_number(a),_number(b),rel_tol=1e-9,abs_tol=1e-8)


def authorized(candidate, *, clean, primary_adaptive, research):
    """Only a cycle-issued HF native candidate can use the new policy."""
    if (clean is not True or primary_adaptive is not True or research is not False
            or os.getenv(FLAG)!="true"):
        return False
    try:
        import alfa_clean_profile as clean_profile
        import alfa_high_freq_paper as hf
        return (clean_profile.economics_v2() is True
                and clean_profile.structural_scope(candidate) is True
                and hf.registered(candidate) is True
                and hf.reason(candidate) is None
                and candidate.get("primary_target_origin") in
                ("NATIVE_BASE","NATIVE_DETECTOR","ALTERNATIVE_BASE"))
    except (KeyError,TypeError,ValueError,ImportError,AttributeError):
        return False


def ceiling(candidate, *, clean, primary_adaptive, research, available):
    """(ceiling, optional receipt policy). Allocation remains min(ceiling, room)."""
    room=_number(available)
    if authorized(candidate,clean=clean,primary_adaptive=primary_adaptive,research=research):
        return room, VERSION
    return LEGACY_CEILING, None


def retained_ceiling(witness, candidate, admission, *, v2_receipt):
    """Pure historical allowance; independent of current flags and live registry.

    The caller must already verify witness digest, exact outer field set,
    candidate/active identity, and original native liquidation/economics.
    This helper only establishes original margin ceiling. It cannot extend an
    order's capacity or approve a new candidate.
    """
    if not isinstance(witness,dict):
        raise ValueError("margin witness")
    if KEY not in witness:
        return LEGACY_CEILING
    if (v2_receipt is not True or witness[KEY] != VERSION
            or witness.get("funded_economics_policy")!=CLEAN_ECONOMICS
            or not isinstance(candidate,dict) or not isinstance(admission,dict)):
        raise ValueError("margin policy unknown")
    import alfa_high_freq_paper as hf
    if not hf.geometry_ok(candidate) or hf.reason(candidate,historical=True) is not None:
        raise ValueError("HF original geometry unknown")
    if candidate.get("primary_target_origin") not in ("NATIVE_BASE","NATIVE_DETECTOR","ALTERNATIVE_BASE"):
        raise ValueError("target source unknown")
    funded,used,room,allocation=map(_number,(admission["funded"],admission["used_margin"],
                                             admission["available"],admission["allocation"]))
    if room<=0 or used>funded or not _equal(room,max(0.,funded-used)) or not _equal(allocation,room):
        raise ValueError("frozen room mismatch")
    return room
