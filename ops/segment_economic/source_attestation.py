"""Verification of a private source-bound, short-lived GitHub Actions OIDC receipt.
Standard PyJWT verification only. No credential, signed assertion, URL query or frame is logged/persisted.
"""
import re
import time
ISSUER='https://token.actions.githubusercontent.com'
JWKS=ISSUER+'/.well-known/jwks'
REPO='yule4kamamchur-ai/ALFA'; OWNER='286479969'; ENV='shadow-log-solo-delivery'
class Invalid(ValueError):pass
def need(ok): 
    if not ok:raise Invalid('HOLD_NATIVE_SOURCE_ATTESTATION')
def audience(s):
    need(type(s) is str and re.fullmatch('[a-f0-9]{64}',s));return 'urn:alfa:shadow:native:v1:'+s
def attest(token,*,stage_sha256,run,reviewed_build,jwk_client=None):
    import jwt
    need(type(token) is str and 100<len(token)<=16384 and type(run) is int and 0<run<2**53
         and type(reviewed_build) is str and re.fullmatch('[0-9a-f]{40}',reviewed_build))
    try:
        header=jwt.get_unverified_header(token)
        need(header.get('alg')=='RS256' and type(header.get('kid')) is str and len(header['kid'])<=160 and 
             not any(k in header for k in ('jku','x5u','jwk','crit')))
        # Fixed HTTPS JWKS only: issuer, algorithm and audience never selected from token.
        client=jwk_client or jwt.PyJWKClient(JWKS,timeout=4)
        key=client.get_signing_key(header['kid']).key
        required=['iss','sub','aud','iat','exp','nbf','jti','repository','repository_id','repository_owner_id','repository_visibility',
                  'ref','ref_type','sha','workflow_ref','workflow_sha','run_id','run_attempt','event_name','environment','runner_environment']
        c=jwt.decode(token,key,algorithms=['RS256'],audience=audience(stage_sha256),issuer=ISSUER,leeway=4,
            options={'require':required,'strict_aud':True})
        expect={'sub':'repo:yule4kamamchur-ai@286479969/ALFA@1503999681:environment:'+ENV,'repository':REPO,'repository_id':'1503999681','repository_owner_id':OWNER,
                'repository_visibility':'public','ref':'refs/heads/main','ref_type':'branch','sha':reviewed_build,
                'workflow_ref':REPO+'/.github/workflows/alfa-paper.yml@refs/heads/main','workflow_sha':reviewed_build,
                'run_id':str(run),'run_attempt':'1','event_name':'workflow_dispatch','environment':ENV,'runner_environment':'github-hosted'}
        need(type(c.get('aud')) is str and c['aud']==audience(stage_sha256) and all(c.get(k)==v for k,v in expect.items()) and all(type(c.get(k)) is int for k in ('iat','nbf','exp')) and
             0<c['exp']-c['iat']<=600 and abs(c['iat']-int(time.time()))<=600 and isinstance(c['jti'],str) and 1<=len(c['jti'])<=160)
        return None
    except Exception:raise Invalid('HOLD_NATIVE_SOURCE_ATTESTATION') from None

