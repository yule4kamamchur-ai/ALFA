"""Pinned public receipt bridge; no private transport, writes or activation."""
from dataclasses import dataclass
from types import MappingProxyType
from pathlib import Path
import hashlib,json
import verify_public_receipt as public
from research import target10_economic_proposal as economic
from custody_protocol import require,oid,positive
VERIFIER_SHA256='5b7d7081c74f7ff4c6f8401cb6913676d6d4302c4a49111c7472d4c0a502e776'

@dataclass(frozen=True)
class SourceRequest:
    source_sha:str
    source_build:str
    source_run:int
    source_ts:int
    def validate(self):
        require(oid(self.source_sha) and oid(self.source_build) and
                positive(self.source_run) and positive(self.source_ts),'HOLD_SOURCE_REQUEST')
    def key(self):return self.source_run,self.source_build

_PROOF_KEY=object()

@dataclass(frozen=True,init=False)
class ReceiptLookup:
    """Only constructed by protected trusted caller after signature and raw Git verification.
    The bound lookup itself performs no I/O; the native verifier rechecks all identity fields.
    """
    _key:object
    _rows:MappingProxyType
    def __init__(self,key,rows):
        require(key is _PROOF_KEY,'HOLD_RECEIPT_CAPABILITY')
        mapping={r.key():bytes(raw) for r,raw in rows}
        require(len(mapping)==len(rows) and bool(mapping),'HOLD_DUPLICATE_SOURCE_RECEIPT')
        object.__setattr__(self,'_key',key)
        object.__setattr__(self,'_rows',MappingProxyType(mapping))
    def __call__(self,run,build):
        raw=self._rows.get((run,build))
        return json.loads(raw) if raw is not None else None

def require_verified_reader(reader,source_build):
    require(type(reader) is ReceiptLookup and reader._key is _PROOF_KEY and
            bool(reader._rows) and all(k[1]==source_build and
            any((pin.source_run(),pin.source_build())==k and raw==pin.raw_receipt and
                public.sha(raw)==pin.receipt_digest for pin in public.APPROVED_PINS)
            for k,raw in reader._rows.items()),
            'HOLD_ECONOMIC_RECEIPT_READER_REQUIRED')

def preflight(source_repo,pins,requests):
    """Read-only; no custody token or private API. Exactly the two reviewed pins.
    Each receipt must independently verify before the lookup becomes usable;
    arbitrary workflow-job inputs or source receipts are not accepted.
    """
    pins.validate()
    require(type(requests) is tuple and 1<=len(requests)<=2,'HOLD_SOURCE_REQUEST_COUNT')
    for r in requests:
        require(type(r) is SourceRequest,'HOLD_SOURCE_REQUEST')
        r.validate()
        require(r.source_build==pins.source_build,'HOLD_SOURCE_BUILD_PIN')
    require(len({r.key() for r in requests})==len(requests) and
            len({r.source_sha for r in requests})==len(requests),'HOLD_DUPLICATE_SOURCE_RECEIPT')
    runner=economic.runner
    if len(requests)==2:
        old,new=requests
        require(old.source_ts<new.source_ts and
                runner._run_git(source_repo,['show','-s','--format=%P',new.source_sha]).split()==[old.source_sha],
                'HOLD_SOURCE_GAP_OR_REPLAY')
    # Reject unsupported pins before any signature-network request.
    public.require_pair(public.APPROVED_PINS)
    require(hashlib.sha256(Path(public.__file__).read_bytes()).hexdigest()==VERIFIER_SHA256,
            'HOLD_VERIFIER_BUILD')
    matches=[]
    for r in requests:
        found=[pin for pin in public.APPROVED_PINS if
               (r.source_run,r.source_build,r.source_sha,r.source_ts)==
               (pin.source_run(),pin.source_build(),pin.receipt()['runtime_sha'],pin.receipt()['updated_ts'])]
        require(len(found)==1,'HOLD_UNSIGNED_SOURCE_PIN')
        matches.append((r,found[0]))
    rows=[]
    for r,pin in matches:
        raw=public.verify_receipt_bytes(pin)
        require(type(raw) is bytes and public.sha(raw)==pin.receipt_digest and raw==pin.raw_receipt,
                'HOLD_SIGNED_RECEIPT_BYTES')
        rows.append((r,raw))
    lookup=ReceiptLookup(_PROOF_KEY,rows)
    for r in requests:
        mem=json.loads(runner._run_git(source_repo,['show',f'{r.source_sha}:{runner.DEFAULT_MEMORY_PATH}']))
        require(mem['last_run_ts']==r.source_ts and
                runner._verified_native_terminal(source_repo,runner.DEFAULT_REF,r.source_sha,mem,receipt_lookup=lookup),
                'HOLD_NATIVE_RECEIPT')
    return lookup

