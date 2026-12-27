"""Explicit, candidate-bound Plan B authorization; no I/O or global age change."""
from dataclasses import dataclass

from alfa_primary_depth_gate import MAX_AGE_MS, _hash, variant_id

STANDARD = 'DEPTH_STANDARD_2000'
MARKET = 'DEPTH_FALLBACK_MARKET_3000'
LIMIT = 'DEPTH_FALLBACK_LIMIT_3500'
RECHECK_REQUIRED = 'JIT_DEPTH_FALLBACK_RECHECK_REQUIRED'
VERSION = 'ALFA_PR150_FRESH_BBO_RECHECK_V1'
NATIVE = ('NATIVE_DETECTOR', 'NATIVE_BASE')


def candidate_cap(c):
    if c.get('primary_target_origin') not in NATIVE:
        return MAX_AGE_MS
    return {'MARKET': 3000, 'LIMIT': 3500}.get(c.get('order_type'), MAX_AGE_MS)


def tag(c):
    return {'MARKET': MARKET, 'LIMIT': LIMIT}.get(c.get('order_type'))


@dataclass(frozen=True)
class Receipt:
    """Only the successful PR150 native recovery constructs this witness."""
    variant: str
    original_variant: str
    source: int
    receive: int
    decision: int
    quote: int
    snapshot_hash: str
    mark_hash: str

    def as_dict(self):
        return dict(version=VERSION,variant_sha256=self.variant,original_variant_sha256=self.original_variant,
                    source_ts=self.source,receive_ts=self.receive,decision_ms=self.decision,
                    ticker_source_ts=self.quote,snapshot_sha256=self.snapshot_hash,
                    mark_sha256=self.mark_hash)


def _digest_ok(x):
    return type(x) is str and len(x)==64 and all(ch in '0123456789abcdef' for ch in x)


def receipt_valid(c, receipt, actual, *, source, receive, decision, digest):
    """Check exact clocks, identity, fresh ticker mark and snapshot hash.
    The market-dependent predicates themselves remain in PR150 and JIT.
    """
    try:
        mark=c['liquidation_mark']
        v=variant_id(c)
        return bool(candidate_cap(c)>MAX_AGE_MS and type(receipt) is dict
                    and set(receipt)=={'version','variant_sha256','original_variant_sha256','source_ts','receive_ts',
                        'decision_ms','ticker_source_ts','snapshot_sha256','mark_sha256'}
                    and receipt['version']==VERSION and v is not None and receipt['variant_sha256']==v
                    and _digest_ok(receipt['original_variant_sha256']) and _digest_ok(digest)
                    and receipt['snapshot_sha256']==digest and receipt['mark_sha256']==_hash(mark)
                    and all(type(t) is int for t in (source,receive,decision,actual,mark['exchange_ts'],mark['received_ts']))
                    and (source,receive,decision)==(receipt['source_ts'],receipt['receive_ts'],receipt['decision_ms'])
                    and 0<source<=receive<=decision<=actual
                    and 0<mark['exchange_ts']<=mark['received_ts']==decision
                    and receipt['ticker_source_ts']==mark['exchange_ts']==c['quote_ts']
                    and mark['symbol']==c['symbol'] and mark['bid']==c['bid'] and mark['ask']==c['ask']
                    and 0<mark['bid']<mark['ask']
                    and decision//60000==actual//60000
                    and 0<=actual-mark['exchange_ts']<=MAX_AGE_MS
                    and MAX_AGE_MS<decision-source<=candidate_cap(c))
    except (KeyError,TypeError,ValueError,OverflowError):
        return False


def persisted_limit(c, proof):
    """Read-only verification of the later creation witness (diagnostics)."""
    try:
        if proof.get('depth_policy_tag')!=tag(c) or not receipt_valid(c,proof['fresh_bbo_recheck'],proof['checked_ms'],
                source=proof['source_ts'],receive=proof['receive_ts'],decision=proof['jit_decision_ms'],
                digest=proof['snapshot_sha256']):
            return MAX_AGE_MS
        return candidate_cap(c)
    except (KeyError,TypeError,ValueError):
        return MAX_AGE_MS
