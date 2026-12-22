"""Run successor D suite in its own pristine interpreter, matching the existing A/B/C/D separation."""
from pathlib import Path
import subprocess,sys,unittest
class DOverlay(unittest.TestCase):
 def test_five_independent_d_controls_in_separate_interpreter(self):
    p=Path(__file__).resolve().parent
    script="import sys,unittest;from pathlib import Path;p=Path(sys.argv[1]);sys.path[:0]=[str(p/'d_model_only'),str(p),str(p.parents[1])];unittest.main(module='epoch_d_control_fixture',argv=['fixture','-v'])"
    x=subprocess.run([sys.executable,'-I','-B','-c',script,str(p)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30,text=True)
    self.assertEqual(x.returncode,0,x.stderr);self.assertIn('Ran 5 tests',x.stderr)
