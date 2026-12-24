"""New synthetic build-binding tests; no native sizing replay."""
import copy,unittest
from unittest.mock import patch
import alfa_native_economic_verified_build as v

def proof():
 return dict(scope="EXACT_NATIVE_DEPENDENCY_CLOSURE",source_build_sha="a"*40,engine_build_sha="b"*40,source_tree_sha="c"*40,engine_tree_sha="d"*40,source_native_closure_sha256="e"*64,engine_native_closure_sha256="e"*64,source_direct_blob_manifest=copy.deepcopy(v.PINNED_ENGINE_BLOBS),engine_direct_blob_manifest=copy.deepcopy(v.PINNED_ENGINE_BLOBS))
class Tests(unittest.TestCase):
 def test_missing_no_execution(self):
  with patch.object(v.dry,"observe_economics") as dry:
   r=v.observe_verified_economics(lambda *_:None,"opaque",123,source_build_sha="a"*40)
   self.assertEqual(r["reason"],"ENGINE_PARITY_UNKNOWN");dry.assert_not_called()
 def test_divergent_engine_no_execution(self):
  p=proof();p["engine_native_closure_sha256"]="f"*64
  with patch.object(v.dry,"observe_economics") as dry:
   r=v.observe_verified_economics(lambda *_:None,"opaque",123,source_build_sha="a"*40,verify_engine_parity=lambda _:p)
   self.assertEqual(r["reason"],"ENGINE_PARITY_MISMATCH");dry.assert_not_called()
 def test_verified_grant_delegates_exact_source_build(self):
  receipt=dict(build_sha="a"*40,source_sha="f"*40,derivation=None)
  fetch=lambda *_:receipt
  with patch.object(v.dry,"observe_economics",return_value={"admission":None}) as dry:
   r=v.observe_verified_economics(fetch,"opaque",123,source_build_sha="a"*40,verify_engine_parity=lambda _:proof())
   args,kwargs=dry.call_args;self.assertEqual(args[1:],("opaque",123));self.assertEqual(kwargs,{"build_sha":"a"*40});self.assertEqual(args[0]("opaque",123),receipt);self.assertIsNone(r["admission"])
 def test_zero_placeholder_source_not_forwarded(self):
  fetch=lambda *_:dict(build_sha="a"*40,source_sha="0"*40,derivation=None)
  with patch.object(v.dry,"observe_economics",return_value={"admission":None}) as dry:
   v.observe_verified_economics(fetch,"opaque",123,source_build_sha="a"*40,verify_engine_parity=lambda _:proof())
   self.assertIsNone(dry.call_args.args[0]("opaque",123))
if __name__=="__main__":unittest.main()
