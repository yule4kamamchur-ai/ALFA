"""OFF verified-build wrapper, no candidate economics of its own.
An external independent repository verifier must bind the exact source build
and the exact isolated engine build to the complete native dependency closure,
not merely assert a code SHA. The inner module separately checks on-disk direct
native blob pins/module origin before invoking native sizing on detached data.
"""
from __future__ import annotations
from alfa_native_authoritative_recompute import PINNED_ENGINE_BLOBS
import alfa_native_economic_dryrun as dry

def _hex(v,n):return type(v) is str and len(v)==n and any(ch!="0" for ch in v) and all(ch in "0123456789abcdef" for ch in v)
def observe_verified_economics(authenticated_source,candidate_id,decision_ts,*,source_build_sha,verify_engine_parity=None):
    """Parity verifier is keyed only by immutable source build, and must return
    independently verified exact Git trees+source/native closure digest+direct
    blob manifest, not a caller's assertion. Missing closure attribution HOLD.
    """
    if not _hex(source_build_sha,40) or not callable(verify_engine_parity) or not callable(authenticated_source):return dry.unknown("ENGINE_PARITY_UNKNOWN")
    try:
        p=verify_engine_parity(source_build_sha)
        if type(p) is not dict or set(p)!={"scope","source_build_sha","engine_build_sha","source_tree_sha","engine_tree_sha","source_native_closure_sha256","engine_native_closure_sha256","source_direct_blob_manifest","engine_direct_blob_manifest"}:
            return dry.unknown("ENGINE_PARITY_UNKNOWN")
        if p["scope"]!="EXACT_NATIVE_DEPENDENCY_CLOSURE" or p["source_build_sha"]!=source_build_sha:
            return dry.unknown("ENGINE_PARITY_MISMATCH")
        if not all(_hex(p[k],40) for k in ("engine_build_sha","source_tree_sha","engine_tree_sha")) or not all(_hex(p[k],64) for k in ("source_native_closure_sha256","engine_native_closure_sha256")):
            return dry.unknown("ENGINE_PARITY_UNKNOWN")
        if p["source_native_closure_sha256"]!=p["engine_native_closure_sha256"] or p["source_direct_blob_manifest"]!=PINNED_ENGINE_BLOBS or p["engine_direct_blob_manifest"]!=PINNED_ENGINE_BLOBS:
            return dry.unknown("ENGINE_PARITY_MISMATCH")
    except Exception:return dry.unknown("ENGINE_PARITY_UNKNOWN")
    # Final exact source callback and local pinned native engine checks are in dry.
    def lookup(cid,ts):
        s=authenticated_source(cid,ts)
        if type(s) is not dict or s.get("build_sha")!=source_build_sha or not _hex(s.get("source_sha"),40):return None
        d=s.get("derivation")
        if d is not None and (type(d) is not dict or not _hex(d.get("prepared_scope_sha256"),64) or not _hex(d.get("tagged_full_candidate_sha256"),64)):return None
        return s
    return dry.observe_economics(lookup,candidate_id,decision_ts,build_sha=source_build_sha)
