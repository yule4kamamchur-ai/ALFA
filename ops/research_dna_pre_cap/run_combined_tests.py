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
assert hashlib.sha256(raw).hexdigest()=="e1ae2d840c0734f3c24ec851d6ef1ca940245bb697c1e27a0629c5f6b89398d5"
s=raw.decode()
a="            if use_dna and dna.asset_class(sym)=='ALT':"
b="                market,mkt_why=dna.market_variant_reason(c,series,now)"
assert s.count(a)==1 and s.count(b)==1
i=s.index(a);j=s.index(b,i)
# This target-source change leaves the exact generic pre-cap seam unchanged.
assert hashlib.sha256(s[i:j].encode()).hexdigest()=="23c6a5a557897957460be9f2d4da2559df7bf3350313021e628c1447d6a4a6b8"
test.PACK_BYTES=p
test.COMBINED_SEAM=compile(textwrap.dedent(s[i:j]),"<exact combined pre-cap seam>","exec")
suite=unittest.defaultTestLoader.loadTestsFromTestCase(test.Combined)
raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
