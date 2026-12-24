"""Explicit reviewed STAGED_V1 CLI; no default action, scheduler or dispatch."""
import os,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parents[1])]

def main():
    if len(sys.argv)!=2:raise ValueError('HOLD')
    op=sys.argv[1]
    if op=='scan':
        os.umask(0o077)
        for key in ('PRIVATE_REF_TOKEN','PRIVATE_WITNESS_TOKEN','GH_TOKEN','GITHUB_TOKEN','ALFA_SHADOW_SINK_TOKEN',
                    'ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL','ALFA_SHADOW_APP_PRIVATE_KEY'):
            os.environ.pop(key,None)
        from alfa_runtime import run_one
        state_root=Path(os.environ['RUNNER_TEMP'])/'alfa-private'/'.alfa-state'
        try:import candidate_staged_adapter as adapter
        except Exception:
            run_one(state_root)
            return 'PRIMARY_ONLY_STAGED_HOLD'
        # Primary errors are never caught/retried inside adapter.scan.
        return adapter.scan()
    if op in ('source-preflight','stage','seal-preflight','seal'):
        import candidate_staged_adapter as ad
        return {'source-preflight':ad.preflight,'stage':ad.publish_stage,'seal-preflight':ad.sealer_preflight,
                'seal':ad.seal_stage}[op]()
    if op in ('write-preflight','verify-preflight','write','verify'):
        import candidate_staged_delivery as delivery
        role=op.removesuffix('-preflight')
        if op.endswith('-preflight'):return delivery.delivery_preflight(role,os.environ)
        return delivery.run_delivery(role,os.environ)
    raise ValueError('HOLD')

if __name__=='__main__':
    try:print(main())
    except Exception:
        print('HOLD_STAGED_V1_NO_RETRY',file=sys.stderr);raise SystemExit(2) from None
