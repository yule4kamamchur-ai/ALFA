"""Single normal scan; optional preflight import errors cannot prevent PAPER or trigger a retry."""
import sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parents[1])]
def main():
    # Choose the function before calling it; NEVER catch/retry an exception from a running scanner.
    from ops.alfa_shadow_transport import scan as fallback
    try:from ordinary_source import scan as run
    except Exception:run=fallback
    return run()
if __name__=='__main__':main()
