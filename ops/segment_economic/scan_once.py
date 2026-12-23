"""Single normal scan; optional preflight import errors cannot prevent PAPER or trigger a retry."""
import sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parents[1])]
def main():
    # Choose the function before calling it; NEVER catch/retry an exception from a running scanner.
    if sys.argv[1:]==['candidate-only-v2']:
        # Choose before invoking primary. An optional private observer import
        # failure is primary-only, never legacy capture or a scanner retry.
        try:from candidate_only_entrypoint import scan as run
        except Exception:
            from ops.alfa_shadow_transport import scope
            from alfa_runtime import run_one
            _,state_root,_=scope()
            def run():return run_one(state_root)
        return run()
    if sys.argv[1:]:raise SystemExit(2)
    from ops.alfa_shadow_transport import scan as fallback
    try:from ordinary_source import scan as run
    except Exception:run=fallback
    return run()
if __name__=='__main__':main()
