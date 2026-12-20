"""Detached diagnostic envelope for the ALFA v4 replay. No production imports."""
import argparse
import hashlib
import json
import re
import sys

MAX_BYTES=1_048_576
MAX_RECORDS=250
HEX64=re.compile(r"[a-f0-9]{64}\Z")
HEX40=re.compile(r"[a-f0-9]{40}\Z")

class Rejected(ValueError):
    pass

def require(ok,message):
    if not ok:
        raise Rejected(message)

def obj(pairs):
    out={}
    for k,v in pairs:
        require(k not in out,"DUPLICATE_KEY")
        out[k]=v
    return out

def no_constant(_):
    raise Rejected("NON_FINITE_JSON")

def read_document(stream,expected_sha):
    raw=stream.read(MAX_BYTES+1)
    require(0<len(raw)<=MAX_BYTES,"INPUT_BYTE_LIMIT")
    digest=hashlib.sha256(raw).hexdigest()
    require(digest==expected_sha,"INPUT_SHA_MISMATCH")
    try:
        doc=json.loads(raw,object_pairs_hook=obj,parse_constant=no_constant)
    except Rejected:
        raise
    except (UnicodeError,json.JSONDecodeError,RecursionError,ValueError):
        raise Rejected("INVALID_INPUT_JSON") from None
    require(type(doc) is dict,"INVALID_ENVELOPE")
    return doc,digest

def emit(stream,value):
    print(json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(",",":"),sort_keys=True),file=stream)

PUBLIC_SOURCE={"kind":"PUBLIC_ALFA_RUNTIME","repository":"yule4kamamchur-ai/ALFA",
               "ref":"refs/heads/alfa-runtime","path":"state/multi_scanner_state.json"}

REVIEWED_SOURCE={**PUBLIC_SOURCE,
    "commit":"0968ba1334c6a5236429eaf1aff1803cfc301faa",
    "state_blob":"8042a08f7f06d677945f1af3d2826ea8875fc15f",
    "memory_blob":"e60328112b22d7181e6a3ec9c2a42eca9fcd8650"}
REVIEWED_PROJECTION_SHA256="4058e0680b35413f14033577de5d9552c36bca36fb654f2af4cdbb5c9c021a72"

def reviewed_placement(document,digest):
    require(set(document)=={"schema","source","placement"} and type(document["schema"]) is int
            and document["schema"]==1 and document["source"]==REVIEWED_SOURCE,
            "UNVERIFIED_RECEIPT")
    row=document["placement"]
    require(type(row) is dict and row.get("observed_decision")=="PLACED","UNSUPPORTED_TERMINAL_OR_RECEIPT")
    from research._alfa_limit_classifier_v4 import classify_placement, detached_bytes
    raw=detached_bytes(row)
    require(type(raw) is bytes and hashlib.sha256(raw).hexdigest()==REVIEWED_PROJECTION_SHA256,
            "REVIEWED_PROJECTION_MISMATCH")
    outcome=classify_placement(row,expected_attempt_bytes=raw)
    require(outcome["disposition"]=="PLACED","UNVERIFIED_RECEIPT")
    return {"mode":"DETACHED_REPLAY_V4","source_kind":"REVIEWED_PUBLIC_HISTORICAL_PLACEMENT",
            "source_binding":"REVIEWED_CANONICAL_PROJECTION_MATCHED","input_bytes_sha256":digest,
            "source":dict(REVIEWED_SOURCE),"reviewed_placement_count":1,
            "synthetic_cases":0,"verified_empirical_terminal_cases":0,
            "result":{"disposition":"PLACED","m1_eligibility":outcome["m1"],
                      "next_m1_close_ms":outcome["next_m1_close_ms"],
                      "quote_eligibility":outcome["quote_clock"],"terminal":"UNKNOWN_UNSUPPORTED"}}

def inspect_public(document,digest):
    require(set(document)=={"schema","source","records"} and type(document["schema"]) is int
            and document["schema"]==1,"INVALID_ENVELOPE")
    source=document["source"]
    require(type(source) is dict and set(source)==(set(PUBLIC_SOURCE)|{"commit"}) and
            all(source.get(k)==v for k,v in PUBLIC_SOURCE.items()) and
            isinstance(source.get("commit"),str) and HEX40.fullmatch(source["commit"]),
            "UNVERIFIED_SOURCE")
    records=document["records"]
    require(type(records) is list and 0<len(records)<=MAX_RECORDS,"RECORD_LIMIT")
    outcomes=[]
    for i,row in enumerate(records):
        require(type(row) is dict and set(row)<={"attempt","coverage"} and type(row.get("attempt")) is dict,
                "INVALID_RECORD")
        # Neither a caller flag nor a local byte match can attest an exchange
        # episode, cursor, full time window, or a no-scan receipt.
        reason="MISSING_COVERAGE" if type(row.get("coverage")) is not dict else "UNVERIFIED_RECEIPT"
        outcomes.append({"index":i,"status":"UNKNOWN","reason":reason})
    return {"mode":"DETACHED_REPLAY_V4","source_kind":"PUBLIC_ALFA_RUNTIME_DECLARED",
            "source_authenticated":False,"input_bytes_sha256":digest,
            "synthetic_cases":0,"verified_empirical_terminal_cases":0,"results":outcomes}

def command(argv=None,*,stream=None,out=None,err=None):
    out=sys.stdout if out is None else out
    err=sys.stderr if err is None else err
    parser=argparse.ArgumentParser(description=__doc__)
    action=parser.add_mutually_exclusive_group()
    action.add_argument("--synthetic-demo",action="store_true",help="Run code-owned synthetic fixtures only")
    action.add_argument("--inspect-public-envelope",action="store_true",help="Inspect a bounded stdin envelope without claiming attestation")
    action.add_argument("--reviewed-placement",action="store_true",help="Match one reviewed historical placement only")
    parser.add_argument("--expected-byte-sha256")
    args=parser.parse_args(argv)
    if not args.synthetic_demo and not args.inspect_public_envelope and not args.reviewed_placement:
        emit(out,{"status":"DISABLED"})
        return 0
    try:
        if args.synthetic_demo:
            require(args.expected_byte_sha256 is None,"INVALID_ARGUMENTS")
            results=synthetic_demo()
            emit(out,{"mode":"DETACHED_REPLAY_V4","source_kind":"SYNTHETIC_FIXTURE",
                      "source_authenticated":False,"synthetic_cases":len(results),
                      "verified_empirical_terminal_cases":0,"results":results})
            return 0
        require(args.expected_byte_sha256 is not None and HEX64.fullmatch(args.expected_byte_sha256),
                "UNVERIFIED_RECEIPT")
        doc,digest=read_document(sys.stdin.buffer if stream is None else stream,args.expected_byte_sha256)
        emit(out,reviewed_placement(doc,digest) if args.reviewed_placement else inspect_public(doc,digest))
    except (Rejected,OSError) as e:
        emit(err,{"status":"REJECTED","reason":str(e) if isinstance(e,Rejected) else "INPUT_READ_FAILED"})
        return 2
    return 0


def synthetic_demo():
    # Fabricated local example only. Nothing from a caller envelope feeds
    # classifier evidence; terminal decisions are never passed to the core.
    from research._alfa_limit_classifier_v4 import classify_placement, detached_bytes
    t=1_800_000_010_000
    key="SYNTHETIC_LINK|-1|LIMIT_FIXTURE|EPISODE-01"
    placed={"episode_id":key,"arm":"C","original_order_type":"LIMIT",
            "evaluated":True,"feed":"PRESENT","observed_decision":"PLACED",
            "scan_ms":t,"expiry_ms":t+30_000,"placed_ms":t,
            "cursor_at_placement_ms":t,"stop_clock_at_placement_ms":t,
            "pending_fill_scan_observed":False,"quote_ms":t-2_000,
            "canonical_observation":True,"source_ref":"a"*40,"run_id":"101"}
    eligible={**placed,"episode_id":key+"-2","expiry_ms":t+110_000}
    wait={**placed,"episode_id":key+"-MISSING","arm":"B","feed":"MISSING"}
    def pin(r):
        return detached_bytes(r)
    def safe_projection(label,result):
        return {"case":label,"observation":result["observation"],
                "disposition":result["disposition"] if result["disposition"]=="PLACED" else "UNKNOWN",
                "m1_eligibility":result["m1"],"terminal":"UNKNOWN_UNSUPPORTED"}
    cases=(("short_window",placed,pin(placed)),("later_bar_eligible",eligible,pin(eligible)),
           ("same_pin_altered_cursor",{**placed,"cursor_at_placement_ms":t-1},pin(placed)),
           ("missing_feed",wait,None),("unknown_coverage",None,None))
    return [safe_projection(label,classify_placement(attempt,expected_attempt_bytes=proof)) for label,attempt,proof in cases]


if __name__ == "__main__":
    raise SystemExit(command())
