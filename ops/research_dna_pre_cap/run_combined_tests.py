"""Run only the frozen combined private-source fixture; no native scanner."""
import hashlib,textwrap,unittest
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent.parent
sys.path.insert(0,str(ROOT))
import test_alfa_dna_pre_cap_combined as test
p=(HERE/"alfa_dna_ordinal3_pinned_native_slices.json").read_bytes()
assert hashlib.sha256(p).hexdigest()=="1d22db2a7930a7a104d1e176bf1ad8963f5613f873b1a5159e0a9546d2a73af8"
raw=(ROOT/"mexc_profit_v168.py").read_bytes()
assert hashlib.sha256(raw).hexdigest()=="c25b0f29f65504485e747bdab3c36f53d8c2e10c6e657a60e5c5c92b58febf89"
s=raw.decode()
a="            if use_dna and dna.asset_class(sym)=='ALT':"
b="                market=dna.market_variant(c,series,now)"
assert s.count(a)==1 and s.count(b)==1
i=s.index(a);j=s.index(b,i)
test.PACK_BYTES=p
test.COMBINED_SEAM=compile(textwrap.dedent(s[i:j]),"<exact combined pre-cap seam>","exec")
suite=unittest.defaultTestLoader.loadTestsFromTestCase(test.Combined)
raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
