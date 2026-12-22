"""Only a separately approved private epoch may start continuous recording. Primary PAPER is not invoked."""
import json,os,re
from urllib.request import Request,build_opener
import entrypoint as ep, epoch_gate as gate,epoch_sink as S
e=ep.e;A=ep.arc;P=S.pf;src=ep.src
def connect(env,mode):
    build,seed=ep.get_approved(env);e.ok(env['ALFA_SHADOW_ECONOMIC_MODE']=='CONTINUOUS','HOLD_CONTINUOUS_NOT_APPROVED')
    raw=env.get('ALFA_ECONOMIC_CUTOVER');e.ok(type(raw) is str and 0<len(raw)<=1500,'HOLD_SUCCESSOR_PIN_MISSING')
    pin=gate.exact_pin(raw);cfg=S.S.f.exact_config(env['ALFA_SEGMENT_EPOCH_PINS']);inst=env['WITNESS_INSTALLATION_ID']
    e.ok(inst==str(cfg['installation_id']) and (mode=='readonly' or inst==env['WRITER_INSTALLATION_ID']),'HOLD_PRIVATE_SCOPE')
    rd=env['PRIVATE_WITNESS_TOKEN'];wr=rd if mode=='readonly' else env['PRIVATE_REF_TOKEN']
    return S.Epoch(cfg,seed,wr,rd,int(inst),mode=mode).initialize().configure(pin)
def cap_state(cap,commit,env):
    # Pull only the ALFA public PAPER state for the immutable, owner-pinned first missed tick.
    prefix='/repos/'+e.REPO;oid=commit['tree']['sha']
    for name,mode,kind in [('state','040000','tree'),('multi_scanner_state.json','100644','blob')]:
        e.ok(e.oid(oid,40),'HOLD_CAP_TREE')
        d=src.once('https://api.github.com'+prefix+'/git/trees/'+oid,headers={'Authorization':'Bearer '+env['PUBLIC_SOURCE_READ_TOKEN']})
        rows=[k for k in d.get('tree',[]) if k.get('path')==name]
        e.ok(d.get('sha')==oid and d.get('truncated') is False and len(rows)==1 and rows[0].get('type')==kind and rows[0].get('mode')==mode,'HOLD_CAP_TREE')
        oid=rows[0]['sha']
    e.ok(e.oid(oid,40) and e.oid(cap,40),'HOLD_CAP_GIT_ID')
    url='https://raw.githubusercontent.com/'+e.REPO+'/'+cap+'/state/multi_scanner_state.json'
    with build_opener(src.NoRedirect()).open(Request(url,headers={'User-Agent':'ALFA-source-verification'}),timeout=7) as r:
        e.ok(r.status==200,'HOLD_CAP_PUBLIC_STATE');raw=r.read(e.LIMIT+1)
    e.ok(0<len(raw)<=e.LIMIT and A.git_blob(raw)==oid,'HOLD_CAP_PUBLIC_BLOB')
    return json.loads(raw) # Exact immutable Git blob checked; public JSON is not private canonical JSON.
def verify_old_public(g,source,v,env):
    old=g.payloads[g.old.head]['prior'];cap=g.pin['first_cap_source'];base='/repos/'+e.REPO
    oldgap=ep.firstgap({'source':old['source'],'ordinal':0},source,env)
    e.ok(type(oldgap) is dict and oldgap['ahead']>=1,'HOLD_FIRST_MISSING_CAP')
    capgap=ep.firstgap({'source':cap,'ordinal':0},source,env)
    e.ok((capgap['ahead'] if capgap else 0)+1==oldgap['ahead'],'HOLD_CAP_ANCESTRY')
    cc=ep.public_get(base+'/git/commits/'+cap,env)
    r=ep.public_get(base+'/actions/runs/'+str(g.pin['first_cap_run']),env)
    j=ep.public_get(base+'/actions/jobs/'+str(g.pin['first_cap_job']),env)
    meta={**source,'asof_ms':e.only_safely(v.sealed_bytes)['ts']}
    b=gate.first(g,meta,oldgap,r,j,cc,cap_state(cap,cc,env))
    return b,oldgap
def publish(env=os.environ):
    ep.get_approved(env);ep.pin_oidc_wheel(env);v,source=src.read_verified_current()
    g=connect(env,'economic');cp,n,_=P.consistent(g,g.s)
    if cp.head==g.old.head:
        ep.confirm(g.payloads[g.old.head]['prior'],env) # last old native source must have finished successfully
        b,ancestry=verify_old_public(g,source,v,env);g.set_boundary(b)
        prior=gate.seed(g,b);ct={'prior':prior,'private_journal':A.zeros(),'d_checkpoint':None};confirmation=None
    else:
        ct=g.payloads[cp.head];prior=ct['prior']
        e.ok(prior['ordinal']+4==n and prior['segment']==g.sid and source['parent']==prior['source'],'HOLD_LATER_UNOBSERVED_ECONOMIC_GAP')
        confirmation=ep.confirm(prior,env);ancestry=None
    full=e.advance_abc(prior,expected_prior_sha256=e.digest(e.encoded(prior)),verified_stage=v,source=source,initial_ancestry=ancestry,previous_confirmation=confirmation)
    try:dm,dc=ep.db.adapt(g,ct,full,v,source,ancestry)
    except Exception:
        dc=ct.get('d_checkpoint');dm={'status':'D_HOLD_NOT_EVALUATED','ordinal':(dc or {}).get('ordinal',0),'cash':None}
    receipt=A.make_receipt(prior,full,v,source,dm,e.only_safely(v.sealed_bytes).get('market_provenance'))
    files,nxt=A.append(ct['private_journal'],full,receipt,dc);oid=g.deliver(cp,files,full,v)
    e.ok(g.payloads[oid]==nxt and g.boundary_digest==e.h(g.boundary),'HOLD_EXACT_PRIVATE_READBACK')
    return 'PRIVATE_NORMAL_MODEL_SOURCE_PENDING_FRESH_PUBLIC_COMPLETION'
def verify(env=os.environ):
    g=connect(env,'readonly');cp,n,_=P.consistent(g,g.s);p=g.payloads[cp.head]['prior']
    e.ok(cp.head!=g.old.head and p['ordinal']+4==n and p['segment']==g.sid,'HOLD_NO_SUCCESSOR_OBSERVATION')
    curr=cp;child=None
    for _ in range(min(3,p['ordinal'])):
        k=g.payloads[curr.head]['prior'];ep.confirm(k,env)
        if child is not None:
            e.ok(child['ordinal']==k['ordinal']+1 and child['run']!=k['run'] and child['asof_ts']>k['asof_ts'] and child['lifetime']==[k['lifetime'][0],k['lifetime'][1]+1] and
              ep.public_get('/repos/'+e.REPO+'/git/commits/'+child['source'],env)['parents'][0]['sha']==k['source'],'HOLD_FRESH_CONFIRMATION_GAP')
        child=k
        if k['ordinal']>1:curr=g.immutable(curr.git_parent)
    e.ok(g.target(S.S.NEW)==cp.head and g.tail().latest.marker==cp.record.marker(g.s),'HOLD_FRESH_READ_BACK_DRIFT')
    return 'PRIVATE_NORMAL_MODEL_SOURCE_CONFIRMED_READ_ONLY'
