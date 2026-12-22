"""Offline integration-boundary fixture, no market fetches. Usage: python -B verify_native_parity.py /local/path/to/mexc_microstructure_v164.py"""
import copy, hashlib, importlib.util, json, pathlib, sys
from alfa_market_observer import capture_pair
from test_alfa_market_observer import TS, D, T, SYM
if len(sys.argv) != 2: raise SystemExit('Pass the exact pinned native MEXC public collector module.')
path=pathlib.Path(sys.argv[1]).resolve()
b=path.read_bytes()
if hashlib.sha256(b).hexdigest() != '9dea68e698c06d05f35aea5b4d01221b2c8ea5805bfb5d3400c1c18b6f3429e2':
    raise SystemExit('Unexpected native module SHA-256; do not load.')
spec=importlib.util.spec_from_file_location('pinned_native',path)
native=importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)
def run(observe):
    calls=[]; envs={}
    def already_fetched_fixture(url):
        is_depth='/depth/' in url
        reply=copy.deepcopy(D[2] if is_depth else T[2])
        if is_depth: reply['data']['asks'][1].append(1)
        if observe: envs['depth' if is_depth else 'tape']=(url, TS, reply)
        calls.append(url)
        return reply
    v=native.collect([SYM],'https://api.mexc.com',already_fetched_fixture,clock=lambda:TS)
    if observe:
        packet=json.loads(capture_pair(enabled=True,symbol=SYM,now_ms=TS,
                                       depth_result=envs['depth'],deals_result=envs['tape']))
        assert packet['full_footprint'] is False and packet['tape']['rows'][0][5]==1
    return sorted(calls),v
a,b=run(False),run(True)
assert a==b and len(a[0])==2 and a[1][SYM]['trade_count']==1
print('PASS: fixed native collector, 2 vs 2 synthetic fetches; exact aggregate parity; self-trade remains tagged; NO real fetches or PAPER cycles.')
