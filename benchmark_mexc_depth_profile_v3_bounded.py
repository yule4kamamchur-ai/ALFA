"""Exactly one bounded hosted endpoint A/B; no scanner cycle or orders."""
from concurrent.futures import ThreadPoolExecutor
import json, math
from alfa_http_keepalive_v2 import Gate, Hold, SYMBOLS, BASE, wall_ms
from mexc_multi_scanner import _pace_request
from mexc_microstructure_v164 import parse_depth

def pct(vals,p):
    if not vals:return None
    vals=sorted(vals);return round(vals[math.ceil(len(vals)*p)-1],2)
def percentiles(vals):return {f"p{int(p*100)}":pct(vals,p) for p in (.5,.95,.99)}
def main():
    gate=Gate(_pace_request,stop_forever=True)
    results={}
    for mode in ("A","B"):
        def task(sym):
            url=f"{BASE}/api/v1/contract/depth/{sym}?limit=10"
            try:
                payload=gate.fetch(mode,url,bounded=True)
                row=next(r for r in gate.rows if r["mode"]==mode and r["url"]==url)
                parse_depth(payload,row["receive_ms"])
                return True
            except Exception:return False
        with ThreadPoolExecutor(max_workers=7) as pool:good=list(pool.map(task,SYMBOLS))
        barrier=wall_ms()
        rows=[r for r in gate.rows if r["mode"]==mode]
        valid=[r for r in rows if r["result"]=="VALID" and good[SYMBOLS.index(r["url"].split("/")[-1].split("?")[0])]]
        recv=[r["receive_ms"]-r["source_ms"] for r in valid]
        ages=[barrier-r["source_ms"] for r in valid]
        results[mode]={"planned":7,"opener_or_request_attempts":len(rows),"responses":sum(r["received"] for r in rows),
            "native_valid":len(valid),"withheld":7-len(rows),"connects_success":sum(r["connects"] for r in rows),
            "reuse_with_socket_witness":sum(r["reuse"] for r in rows),
            "HTTP429":sum(r["status"]==429 for r in rows),"API429":sum(r["result"]=="API_429" for r in rows),
            "HTTP403":sum(r["status"]==403 for r in rows),"timeout":sum("Timeout" in str(r["result"]) for r in rows),
            "latency_ms":percentiles([r["latency_ms"] for r in valid]),
            "queue_ms":percentiles([r["queue_ms"] for r in rows]),
            "source_to_receive_ms":percentiles(recv),"source_to_batch_barrier_ms":percentiles(ages),
            "fresh_receipt_le2000":sum(0<=x<=2000 for x in recv),"fresh_barrier_le2000":sum(0<=x<=2000 for x in ages),
            "fresh_denominator_attempted":len(rows),"fresh_denominator_native_valid":len(valid),
            "native_decision_age_ms":None,"native_cycle_latency_ms":None,"open_management_latency_ms":None}
    gate.close_all()
    print(json.dumps({"scope":"ENDPOINT_ONLY_SERIALIZED_GATE_BOTH_ARMS","planned_max":14,"pace_sec":.25,
       "stop_reason":gate.reason,"results":results,"native_performance":"NOT_EVALUATED",
       "note":"No packet-level physical wire timing; request attempt can fail before send. No native scanner or account. Header/body lock serializes both arms."},sort_keys=True))
if __name__=="__main__":main()
