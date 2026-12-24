"""OFF private pre-cap structural/funded sibling linkage, not source auth.
No economics, admission, order, fill or financial results. The independent
sealed stage verifier must still authenticate build/run/clock and full inputs.
"""
import hashlib,json,re
VERSION="ALFA_PRIVATE_DNA_PRE_CAP_LINKAGE_V1"
def _digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def _sha(v):return type(v) is str and re.fullmatch("[a-f0-9]{64}",v) is not None and any(x!="0" for x in v)
def _key(r,clock):
    a=r.get(clock);k=r.get("raw_id");s=r.get("symbol");p=r.get("prepared_candidate_sha256")
    if type(a) is not int or a<=0 or type(k) is not str or type(s) is not str or not _sha(p):raise ValueError("LINK_KEY")
    if not re.fullmatch(re.escape(str(a))+":"+re.escape(s)+r":raw:[1-9][0-9]*",k):raise ValueError("RAW_ID")
    return k,a,s,p
def link(dna,funded):
    out=dict(version=VERSION,status="UNKNOWN",reason="SIBLING_SOURCE_UNKNOWN",
        structural_rows=None,funded_rows=None,unique_structural_events=None,bound_source_rows=0,
        economic_outcomes=None,admissions=None,execution=None,pnl=None)
    try:
        if (type(dna) is not dict or type(funded) is not dict or dna.get("version")!="ALFA_PRIVATE_DNA_PRE_CAP_V1"
            or funded.get("version")!="ALFA_PRIVATE_DNA_PRECAP_FUNDED_V2"):return out
        ds=dna["rows"];fs=funded["rows"];books=funded["books"]
        if type(ds) is not dict or type(fs) is not list or type(books) is not dict:return out
        out.update(structural_rows=len(ds),funded_rows=len(fs))
        if len(ds)>32 or len(fs)>8:return out
        dmap={};fmap={}
        for k,r in ds.items():
            key=_key(r,"native_asof")
            if k!=key[0] or key in dmap or _digest({x:v for x,v in r.items() if x!="row_sha256"})!=r.get("row_sha256"):
                raise ValueError("STRUCTURAL_LINK")
            dmap[key]=r
        out["unique_structural_events"]=len({(r["symbol"],r["side"],r["event_id"]) for r in dmap.values()})
        for k,b in books.items():
            if not _sha(k) or _digest(b)!=k:raise ValueError("BOOK_HASH")
        for r in fs:
            key=_key(r,"asof")
            if key in fmap or r.get("book_sha256") not in books:raise ValueError("FUNDED_LINK")
            fmap[key]=r
        if set(dmap)!=set(fmap):
            out["reason"]="SIBLING_KEY_SET_MISMATCH";return out
        if (dna.get("status")=="NO_PRE_CAP_CALLS" and dna.get("observed_pre_cap_calls")==0
            and not dmap and funded.get("status")=="OBSERVED_SOURCE_ONLY" and not fmap):
            out.update(status="NO_PRE_CAP_CALLS_OBSERVED",reason=None);return out
        if (dna.get("status")!="OBSERVED_PRE_CAP_OBJECTS" or dna.get("observed_pre_cap_calls")!=len(dmap)
            or funded.get("status")!="OBSERVED_SOURCE_ONLY"
            or dna.get("source_fields_complete_count")!=len(dmap)
            or not dmap or any(r.get("status")!="OBSERVED_PREPARED_SOURCE_FIELDS_ONLY" for r in dmap.values())
            or any(r.get("status")!="OBSERVED_SOURCE_ONLY" or r.get("book_scope")!="DIRECT_PRECAP_PREVIEW" for r in fmap.values())):
            out["reason"]="SIBLING_SOURCE_INCOMPLETE";return out
        out.update(status="BOUND_SOURCE_FIELDS_ONLY",reason=None,bound_source_rows=len(dmap))
        return out
    except (ValueError,TypeError,AttributeError,KeyError,ArithmeticError):
        out.update(status="UNKNOWN",reason="SIBLING_LINK_INVALID",bound_source_rows=0)
        return out
