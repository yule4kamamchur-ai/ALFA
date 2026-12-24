"""OFF-only STAGED_V1 source custody primitives; NOT a CLI or deployment.
The caller MUST be the later reviewed protected source/sealer host. No scanner,
model execution, journal append, public market-data publication or retries.
Private data is returned only in-process. All refs are new create-only scoped
stage reservations. Any ambiguous mutation is terminal for this stage/permit.
"""
import base64
import re,time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from urllib.request import Request, build_opener

import candidate_bounded_pilot as p
import candidate_bounded_reader as r
import candidate_staged_pilot as s
import economic_source as e
import economic_archive as a
import ordinary_source as src
from native_observer import validate_stage_v2
import candidate_only_host as _stage_host_base

PREFIX='staged-source-v1/'
MAX_MEMORY=112*1024*1024


# Parallelize only independent read-only provider GETs inside a single
# existing freshness barrier. No writes, cache, retries or work across barriers.
READ_WORKERS=4

def read_barrier(checks):
    checks=tuple(checks)
    if not checks:return ()
    with ThreadPoolExecutor(max_workers=min(READ_WORKERS,len(checks))) as pool:
        pending=[pool.submit(check) for check in checks]
        # Context manager awaits ALL running/queued reads even on failure.
        # Exceptions propagate; the caller cannot enter the next mutation.
        return tuple(f.result() for f in pending)

def checked_refs(host,checks):
    return read_barrier(lambda base=base,ref=ref,token=token,want=want:
                        p.exact(host._ref(base,ref,token),want)
                        for base,ref,token,want in checks)

class StageHost(_stage_host_base.Host):
    """Staging-only host; preserve legacy Host and its sequential scope checks.

    All seven scope reads are independent authenticated GETs using the same
    per-call token, immutable path, no transport cache and unchanged deadline.
    Only data validation is parallelized; reservations/CAS remain serial.
    """
    def _scope(self,pin):
        h=_stage_host_base
        def repo_public():
            x=self._get(h.PUB,self.pub)
            h.req(x.get('id')==1503999681 and x.get('full_name')=='yule4kamamchur-ai/ALFA' and x.get('private') is False and x.get('archived') is False)
        def repo_private(tok):
            x=self._get(h.PRIVATE,tok)
            # Match the existing Host._scope identity/privacy/archived checks.
            h.req(type(x) is dict and x.get('id')==h.f.OLD_REPO and x.get('full_name')==h.f.FULL and x.get('private') is True and x.get('archived') is False)
        def install(tok):
            x=self._get('/installation/repositories?per_page=100',tok)
            h.req(type(x) is dict and x.get('total_count')==1 and type(x.get('repositories')) is list and len(x['repositories'])==1 and
                x['repositories'][0].get('id')==h.f.OLD_REPO and x['repositories'][0].get('private') is True and x['repositories'][0].get('full_name')==h.f.FULL)
        read_barrier((repo_public,
            lambda:h.req(self._ref(h.PUB,'refs/heads/main',self.pub)==pin.build),
            lambda:repo_private(self.w),lambda:install(self.w),
            lambda:repo_private(self.r),lambda:install(self.r),
            lambda:h.req(self._ref(h.PRIVATE,h.OLD_REF,self.r)==pin.old_head)))
        h.req(self.clock()<self.deadline and (self.expires is None or self.wall()<self.expires))


def stage_refs(scope,ordinal,number):
    key=s.stage_once(scope,ordinal,number)
    return ('refs/tags/alfa-staged-source-once-'+key,
            'refs/tags/alfa-staged-private-once-'+key,
            'refs/heads/alfa-staged-source-'+key)


def paths(scope,ordinal,receipt_digest):
    p.oid(scope);p.oid(receipt_digest)
    p.need(type(ordinal) is int and 2<=ordinal<=4)
    base=PREFIX+scope+'/ordinal-'+str(ordinal)+'/'
    return base+'manifest.json',base+'receipt-'+receipt_digest+'.json.gz'


def native_seconds(timestamp_ms):
    # Scanner updated_ts is epoch milliseconds; provider/permit clocks are UTC seconds.
    # Raw exact millis stay in the sealed native frame, never relabelled.
    ms=p.num(timestamp_ms);return p.num(ms//1000)


DNA_CAPS={'dna_pre_cap_v1':1024*1024,'dna_funded_pre_cap_v1':524288,'dna_pre_cap_join_v1':4096}
DNA_UNKNOWN_LINK={'version':'ALFA_PRIVATE_DNA_PRE_CAP_LINKAGE_V1','status':'UNKNOWN','reason':'FUNDED_LINKAGE_UNKNOWN'}


def validate_optional_dna_siblings(provenance,ident,asof):
    """Private source-only receiver bound; legacy provenance unchanged.
    A missing/failed optional sibling is not a completed source or trade.
    Do not apply a new whitelist to the older market/ALT payloads.
    """
    if type(provenance) is not dict or not any(k in provenance for k in DNA_CAPS):return
    p.need('dna_funded_pre_cap_v1' in provenance and 'dna_pre_cap_join_v1' in provenance)
    dna=provenance.get('dna_pre_cap_v1');funded=provenance['dna_funded_pre_cap_v1'];join=provenance['dna_pre_cap_join_v1']
    for k,obj in (('dna_pre_cap_v1',dna),('dna_funded_pre_cap_v1',funded),('dna_pre_cap_join_v1',join)):
        if obj is not None:p.need(type(obj) is dict and len(e.encoded(obj))<=DNA_CAPS[k])
    if dna is not None:
        p.exact(dna.get('version'),'ALFA_PRIVATE_DNA_PRE_CAP_V1')
        p.exact(dna.get('source_build'),ident['build']);p.exact(dna.get('source_run'),ident['run'])
        p.need(dna.get('status') in ('UNKNOWN','NO_PRE_CAP_CALLS','OBSERVED_PRE_CAP_OBJECTS'))
        rows=dna.get('rows');p.need(type(rows) is dict and len(rows)<=32)
        p.need(all(type(r) is dict and type(r.get('native_asof')) is int and r['native_asof']==asof for r in rows.values()))
        for k in ('series','zones','unfilled'):
            if k in dna:p.need(type(dna[k]) is dict and len(dna[k])<=32)
    if funded is not None:
        p.exact(funded.get('version'),'ALFA_PRIVATE_DNA_PRECAP_FUNDED_V2')
        p.need(funded.get('status') in ('INCOMPLETE','OBSERVED_SOURCE_ONLY'))
        rows=funded.get('rows');books=funded.get('books')
        p.need(type(rows) is list and len(rows)<=8 and type(books) is dict and len(books)<=8)
        p.need(all(type(r) is dict and type(r.get('asof')) is int and r['asof']==asof for r in rows))
    p.need(type(join) is dict)
    # Host failures are explicitly UNKNOWN; any claimed complete linkage must
    # be reproduced with the exact existing source-only join implementation.
    if join==DNA_UNKNOWN_LINK:return
    from alfa_dna_pre_cap_join import link
    p.exact(e.encoded(join),e.encoded(link(dna,funded)))


TARGET_SOURCE_ROUTES=('SMC_ACCUMULATION','ST_M15_CONTROL','SMC_ORDER_BLOCK')
TARGET_SOURCE_CAP=2*1024*1024


def validate_optional_target_source(provenance,ident,asof,decisions):
    """Source-only private route witness; never certify execution or funding."""
    if type(provenance) is not dict or 'target_pre_ref_v1' not in provenance:return
    v=provenance['target_pre_ref_v1'];p.need(type(v) is dict and len(e.encoded(v))<=TARGET_SOURCE_CAP)
    p.exact(v.get('version'),'ALFA_PRIVATE_TARGET_PRE_REF_V1')
    p.exact(v.get('source_build'),ident['build']);p.exact(v.get('source_run'),ident['run'])
    status=v.get('status');p.need(status in ('UNKNOWN','NO_TARGET_SOURCE_CALLS','OBSERVED_TARGET_SOURCE_OBJECTS'))
    rows=v.get('rows');p.need(type(rows) is dict and len(rows)<=256)
    if 'missing_fields_status' in v or 'missing_fields_histogram' in v:
        from alfa_target_pre_ref_receipts import missing_summary
        summary=missing_summary(status,rows,v.get('calls_by_route'))
        p.need(all(k in v for k in summary))
        for k,x in summary.items():p.exact(e.encoded(v[k]),e.encoded(x))
    if status!='OBSERVED_TARGET_SOURCE_OBJECTS':
        p.need(not rows)
        if 'first_failure' in v:
            from alfa_target_pre_ref_receipts import FAILURE_PHASES,FAILURE_REASONS
            f=v['first_failure'];counts=v.get('calls_by_route')
            p.need(status=='UNKNOWN' and v.get('reason')=='TARGET_SOURCE_CAPTURE_UNKNOWN'
                 and type(counts) is dict and set(counts)==set(TARGET_SOURCE_ROUTES)
                 and all(type(n) is int and 0<=n<=10000 for n in counts.values()))
            p.need(type(f) is dict and set(f)=={'phase','reason','route','call_index','rows_before_failure','charged_bytes_capped','byte_cap_exceeded'})
            p.need(f['phase'] in FAILURE_PHASES and f['reason'] in FAILURE_REASONS and f['route'] in TARGET_SOURCE_ROUTES
                 and counts[f['route']]>0 and type(f['call_index']) is int and 1<=f['call_index']<=sum(counts.values())
                 and type(f['rows_before_failure']) is int and 0<=f['rows_before_failure']<=256 and f['rows_before_failure']<f['call_index']
                 and type(f['charged_bytes_capped']) is int and 0<=f['charged_bytes_capped']<=TARGET_SOURCE_CAP+1
                 and type(f['byte_cap_exceeded']) is bool
                 and f['byte_cap_exceeded']==(f['charged_bytes_capped']==TARGET_SOURCE_CAP+1)
                 and f['byte_cap_exceeded']==(f['reason']=='BYTE_CAP'))
        return
    p.need('first_failure' not in v)
    counts=v.get('calls_by_route');p.need(type(counts) is dict and set(counts)==set(TARGET_SOURCE_ROUTES)
         and all(type(n) is int and 0<=n<=10000 for n in counts.values()) and sum(counts.values())==len(rows))
    stores={}
    for k in ('values','books','costs','caps','envs','origins'):
        store=v.get(k);p.need(type(store) is dict and len(store)<=(32768 if k=='values' else 256))
        for d,x in store.items():p.exact(d,e.digest(e.encoded(x)))
        stores[k]=store
    targets={t['id']:t for t in decisions['targets']}
    receipts={r['target_id']:r for r in decisions['candidate_receipts']['rows']}
    bound=0;by_route=dict.fromkeys(TARGET_SOURCE_ROUTES,0)
    bar=provenance.get("bar_receipts_v1") or {}
    for key,r in rows.items():
        p.need(type(r) is dict and type(r.get('native_asof')) is int and r['native_asof']==asof and r.get('route') in TARGET_SOURCE_ROUTES)
        by_route[r['route']]+=1
        p.exact(r.get('predicted_target_id'),key);p.exact(r.get('row_sha256'),e.digest(e.encoded({k:x for k,x in r.items() if k!='row_sha256'})))
        for x in ('actual_final_quantity','economic_result','admission','execution','pnl','bbo_event_clock','executable_size','settled_funding',
                  'detector_trigger_receipt_ids','entry_anchor_receipt_ids','recognition_clock'):
            p.need(x in r and r[x] is None)
        inline=r.get('prepared_inline_refs');p.need(type(inline) is dict and all(d in stores['values'] for d in inline.values()))
        for field,store in (('actual_book_sha256','books'),('candidate_book_sha256','books'),('native_cap_sha256','caps'),
                            ('cost_quote_sha256','costs'),('native_env_sha256','envs'),('target_source_id','origins')):
            p.need(r.get(field) is None or r[field] in stores[store])
        if r.get('actual_binding_status')=='BOUND_ACTUAL_NATIVE_TARGET':
            p.exact(r.get('actual_target_id'),key);p.need(key in targets and key in receipts)
            t=targets[key];n=receipts[key]
            p.exact(r['raw_id'],t['raw_id']);p.exact(r['raw_index'],n['raw_index']);p.exact(r['symbol'],t['symbol'])
            p.exact(r['route'],t['route']);p.exact(r['event_id'],n['event_id']);p.exact(r['actual_variant_id'],n['variant_id'])
            p.exact(e.encoded(r['native_identity']),e.encoded(n['identity']))
            p.exact(e.encoded(r['frozen']),e.encoded(n['frozen']))
            p.exact(r['origin'],n['source']['primary_target_origin']);p.exact(r['target_kind'],n['source']['target_kind'])
        else:p.need(r.get('actual_target_id') is None and r.get('actual_variant_id') is None and r.get('status')=='UNKNOWN')
        if r.get('target_source_status')=='OBSERVED_SOURCE_FIELDS_ONLY':
            p.need(type(bar) is dict and bar.get('source_build')==ident['build'] and bar.get('source_run')==ident['run'] and bar.get('native_asof')==asof)
            oid=r.get('target_source_id');p.need(oid in stores['origins'])
            level=stores['origins'][oid];p.exact(level.get('symbol'),r['symbol'])
            p.exact(level.get('source_id'),e.digest(e.encoded({k:v for k,v in level.items() if k!='source_id'})))
            observed=level.get('observed_clock');pre=r.get('pre_reference_clock')
            p.need(type(observed) is list and type(pre) is list and len(observed)==len(pre)==2
                 and all(type(z) is int and z>0 for z in observed+pre)
                 and observed[0]<=pre[0] and observed[1]<=pre[1] and asof<=pre[0])
            p.need(type(level.get('input_receipt_ids')) is list and bool(level['input_receipt_ids'])
                 and all(x in bar.get('records',{}) for x in level['input_receipt_ids']))
        if r.get('status')=='BOUND_PRE_REFERENCE_SOURCE_FIELDS_ONLY':
            p.need(r.get('actual_binding_status')=='BOUND_ACTUAL_NATIVE_TARGET' and r.get('book_scope')=='DIRECT_PRE_REF_SOURCE'
                   and r.get('actual_book_sha256') is not None and r.get('candidate_book_sha256')==r.get('actual_book_sha256')
                   and all(r.get(x) is not None for x in ('native_cap_sha256','cost_quote_sha256','native_env_sha256'))
                   and r.get('target_source_status')=='OBSERVED_SOURCE_FIELDS_ONLY' and r.get('missing_source_fields')==[])
            bound+=1
        else:p.exact(r.get('status'),'UNKNOWN')
    p.exact(v.get('bound_source_fields_count'),bound);p.exact(by_route,counts)


def validate_optional_depth(stage,run):
    provenance=stage['market_provenance']
    if type(provenance) is not dict or 'depth_receipts_v1' not in provenance:
        return
    from alfa_depth_receipt_provenance import verify_stage_depth
    result=verify_stage_depth(stage,run['build'],run['id'])
    p.need(type(result) is dict and result.get('status') in ('VERIFIED_DISPLAYED_SOURCE_ONLY','UNKNOWN'))


def source_identity(source,run,stage):
    p.obj(source,'repo_id ref run run_attempt build commit parent git_blob bytes_sha256 memory_blob lifetime run_completed_success persisted_exact_commit job')
    for k,v in dict(repo_id=p.REPO,ref=e.SOURCE,run=run['id'],run_attempt=1,build=run['build'],
                    run_completed_success=False,persisted_exact_commit=True).items():p.exact(source[k],v)
    for k in ('commit','parent','git_blob','memory_blob'):p.oid(source[k],40)
    p.oid(source['bytes_sha256']);p.num(source['job']);p.need(source['commit']!=source['parent'])
    p.need(type(source['lifetime']) is list and len(source['lifetime'])==2)
    for x in source['lifetime']:p.num(x)
    p.obj(stage,'kind ident ts profile_sha256 public_state_sha256 frame decisions d_typed_inputs market_provenance')
    p.exact(stage['kind'],e.KIND);p.need(e.legal_identity(stage['ident']))
    p.exact(stage['ident']['run'],run['id']);p.exact(stage['ident']['build'],run['build'])
    native_seconds(stage['ts']);validate_stage_v2(stage['decisions'])
    validate_optional_dna_siblings(stage['market_provenance'],stage['ident'],stage['ts'])
    validate_optional_target_source(stage['market_provenance'],stage['ident'],stage['ts'],stage['decisions'])
    validate_optional_depth(stage,run)


def build_stage(permit,scope,run,frame,source,state_bytes,memory_bytes,captured):
    """Freeze existing attested native source; never invoke scanner/attestation."""
    s.permit_scope(permit,scope,captured)
    number=p.num(run['number']);ordinal=number-permit['first_number']+2
    p.need(2<=ordinal<=4)
    p.run(run,run_id=p.num(run['id']),number=number,build=permit['build'],
          workflow=p.WORKFLOW,path=p.PATH,completed=False)
    p.need(type(frame) is e.VerifiedFrame and frame.complete is False and
           frame.source_sha256==e.digest(e.encoded(source)))
    native=e.only_safely(frame.sealed_bytes);source_identity(source,run,native)
    known=native_seconds(native['ts'])
    p.need(permit['issued']<=run['created']<=known<=captured<permit['expiry'] and captured-run['created']<=600)
    p.need(type(state_bytes) is bytes and 0<len(state_bytes)<=e.LIMIT and
           a.git_blob(state_bytes)==source['git_blob'] and e.digest(state_bytes)==source['bytes_sha256'])
    p.need(type(memory_bytes) is bytes and 0<len(memory_bytes)<=MAX_MEMORY and
           a.git_blob(memory_bytes)==source['memory_blob'])
    stage_sha=e.digest(frame.sealed_bytes)
    # Exact old source-only receipt vocabulary, no economic account mutation.
    receipt=dict(version=s.VERSION,scope=scope,ordinal=ordinal,source=source,
                 stage_sha256=stage_sha,ordinary_native_stage=native,
                 model_executions=None,financial_results=None)
    rb=a.z(receipt,a.MAX_RECEIPT)
    manifest=dict(version=s.VERSION,scope=scope,ordinal=ordinal,run=run['id'],
                  number=number,build=run['build'],source=source['commit'],parent=source['parent'],
                  state_sha256=e.digest(state_bytes),memory_sha256=e.digest(memory_bytes),
                  stage_sha256=stage_sha,receipt_sha256=r.digest(rb),known=known,captured=captured)
    mp,rp=paths(scope,ordinal,manifest['receipt_sha256'])
    return manifest,{mp:p.enc(manifest).encode(),rp:rb}


def read_stage(g,head,genesis_head,scope,ordinal):
    """Private immutable Git commit readback: exact parent, two additions, bytes."""
    p.need(g.clock()<g.deadline)
    p.oid(head,40);p.oid(genesis_head,40);p.need(head!=genesis_head)
    parent,diff=g.commit_info(head);p.exact(parent,genesis_head)
    p.need(type(diff) is list and len(diff)==2 and
           all(type(d) is dict and d.get('status')=='added' for d in diff))
    mp,_=paths(scope,ordinal,'0'*64)
    mo,mb=g._read_checked_leaf(head,mp,False);p.exact(mo,r.blob(mb))
    manifest=r.parse_json(mb)
    p.obj(manifest,'version scope ordinal run number build source parent state_sha256 memory_sha256 stage_sha256 receipt_sha256 known captured')
    p.exact(mb,p.enc(manifest).encode())
    for k,v in dict(version=s.VERSION,scope=scope,ordinal=ordinal).items():p.exact(manifest[k],v)
    for k in ('state_sha256','memory_sha256','stage_sha256','receipt_sha256'):p.oid(manifest[k])
    mp,rp=paths(scope,ordinal,manifest['receipt_sha256'])
    ro,rb=g._read_checked_leaf(head,rp,False)
    p.exact(ro,r.blob(rb));p.exact(r.digest(rb),manifest['receipt_sha256'])
    p.exact({d['filename']:d['sha'] for d in diff},{mp:mo,rp:ro})
    rec=a.unzip(rb,a.MAX_RECEIPT);p.exact(a.z(rec,a.MAX_RECEIPT),rb)
    p.obj(rec,'version scope ordinal source stage_sha256 ordinary_native_stage model_executions financial_results')
    for k,v in dict(version=s.VERSION,scope=scope,ordinal=ordinal,stage_sha256=manifest['stage_sha256'],
                    model_executions=None,financial_results=None).items():p.exact(rec[k],v)
    native=rec['ordinary_native_stage'];source=rec['source']
    source_identity(source,dict(id=manifest['run'],build=manifest['build']),native)
    for k,v in dict(source=source['commit'],parent=source['parent'],state_sha256=source['bytes_sha256'],
                    known=native_seconds(native['ts']),stage_sha256=e.digest(e.encoded(native))).items():p.exact(manifest[k],v)
    p.need(g.clock()<g.deadline)
    return manifest,rec,{mp:mb,rp:rb}


def marker_shape(log,prefix,job):
    """Cheap pre-mint guard: canonical single timestamped opaque marker only."""
    p.need(type(log) is str and len(log)<=r.MAX_LOG)
    rows=[x for x in log.splitlines() if prefix in x];p.need(len(rows)==1)
    match=re.fullmatch('('+r.STAMP+') '+re.escape(prefix)+'([0-9a-f]{64})',rows[0])
    p.need(match is not None)
    stamp=r.utc(match.group(1));p.need(job['started']<=stamp<=job['completed'])
    return p.oid(match.group(2)),stamp


def marker_from_log(log,prefix,expected,job):
    """Match exact independently derived private-byte commitment after readback."""
    value,stamp=marker_shape(log,prefix,job);p.exact(value,expected)
    return prefix+expected,stamp


def writer_evidence(public,token,run,manifest,receipt,seal,now):
    # Obtain exact source paper job by persisted source job id, never select
    # whichever successful job happens to contain an echoed marker.
    job=public.job(p.num(receipt['source']['job']))
    s.job_done(job,run,'paper',s.STAGE_STEP,now)
    persist='Persist only after a successful, explicitly requested cycle'
    names=[step['name'] for step in job['steps']]
    p.exact([step for step in job['steps'] if step['name']==persist],
            [dict(name=persist,status='completed',conclusion='success')])
    p.need(names.index(persist)<names.index(s.STAGE_STEP) and
           job['started']<=manifest['captured']<=job['completed']<=run['updated'])
    listing=public.get('/actions/runs/'+str(run['id'])+'/attempts/1/jobs?per_page=100')
    p.need(type(listing['total_count']) is int and 0<listing['total_count']==len(listing['jobs'])<=100)
    candidates=[r.normalize_job(x) for x in listing['jobs'] if x.get('name')=='paper']
    p.exact(candidates,[job])
    marker,stamp=marker_from_log(r.download_log(token,job['id']),s.STAGE_MARK,seal,job)
    p.exact(public.job(job['id']),job)
    return job,marker,stamp


def read_memory(source):
    # Source is public by immutable audited commit; never send credentials to raw host.
    p.oid(source['commit'],40);p.oid(source['memory_blob'],40)
    url='https://raw.githubusercontent.com/'+e.REPO+'/'+source['commit']+'/state/'+src.MEMORY
    with build_opener(src.NoRedirect()).open(Request(url,headers={'User-Agent':'ALFA-staged-memory-verification'}),timeout=7) as response:
        p.exact(response.status,200);data=response.read(MAX_MEMORY+1)
    p.need(type(data) is bytes and 0<len(data)<=MAX_MEMORY and a.git_blob(data)==source['memory_blob'])
    return data


def completed_material(cv,env,run,manifest,receipt,*,memory_reader=read_memory):
    """Independent immutable source readback, using original strict completed_source.
    Called by separate after-completion sealer only, never by live primary scanner.
    """
    frame,source=cv.completed_source(SimpleNamespace(run=manifest['run'],build=manifest['build']),receipt,env)
    p.exact(source,receipt['source']);p.exact(frame.source_sha256,e.digest(e.encoded(source)))
    p.exact(e.digest(frame.sealed_bytes),manifest['stage_sha256'])
    p.exact(source['bytes_sha256'],manifest['state_sha256'])
    p.exact(run['id'],manifest['run']);p.exact(run['build'],manifest['build'])
    memory=memory_reader(source)
    p.need(type(memory) is bytes and 0<len(memory)<=MAX_MEMORY and a.git_blob(memory)==source['memory_blob'])
    p.exact(e.digest(memory),manifest['memory_sha256'])


def verify_stage_refs(host,h,permit,scope,run,old_pin,genesis,now):
    """Fresh existing narrow transport checks, no scoped mutation."""
    s.permit_scope(permit,scope,now)
    p.exact(p.tip_commitment(genesis),permit['genesis_tip_commitment'])
    host._scope(SimpleNamespace(build=permit['build'],old_head=p.BASELINE))
    # Staging-only: exact existing immutable anchor, not an old archive proof.
    # The separate sealer and all journal appends still require full proof.
    checked_refs(host,[(h.PRIVATE,old_pin.ref(),host.r,genesis['head']),
                       (h.PUB,h.public_tag(old_pin),host.pub,p.GEN_BUILD)]+
                      [(h.PRIVATE,tag,host.r,p.BASELINE) for tag in old_pin.tags(p.GEN_SOURCE)])
    p.need(callable(getattr(host,'verify_original',None)));host.verify_original()
    actual=r.normalize_run(host._get(h.PUB+'/actions/runs/'+str(run['id']),host.pub))
    p.run(actual,run_id=run['id'],number=run['number'],build=permit['build'],
          workflow=p.WORKFLOW,path=p.PATH,completed=False)


def eligible_source(public,permit,run_id,run_number):
    # Only this exact source number, no repeated run/rerun selection. Future
    # source creation is NOT a HOLD: captures do not mutate the journal.
    rows=public.listing(p.WORKFLOW,permit['issued'])
    run=public.checked_number(rows,run_number)[0]
    p.exact(run['id'],run_id)
    p.run(run,run_id=run_id,number=run_number,build=permit['build'],
          workflow=p.WORKFLOW,path=p.PATH,completed=False)
    return run,rows


def current_source_job(public,run,job_id,now):
    """Strict in-progress paper job reader, NOT the completed-job normalizer.
    The provider completion clock MUST be null only in this active branch.
    Reconcile exact detail with exact run/attempt jobs listing and persist
    success before the stage writer may inspect/consume a new reservation.
    """
    p.num(job_id)
    p.run(run,run_id=run['id'],number=run['number'],build=run['build'],
          workflow=p.WORKFLOW,path=p.PATH,completed=False)
    persist='Persist only after a successful, explicitly requested cycle'
    def normalize(raw):
        p.need(type(raw) is dict and type(raw.get('steps')) is list)
        for k,v in dict(id=job_id,run_id=run['id'],run_attempt=1,head_sha=run['build'],
                        name='paper',status='in_progress',conclusion=None,completed_at=None).items():
            p.need(k in raw);p.exact(raw[k],v)
        started=r.utc(raw['started_at']);p.need(run['created']<=started<=now)
        steps=[dict(name=x['name'],status=x['status'],conclusion=x['conclusion']) for x in raw['steps']]
        names=[x['name'] for x in steps];p.need(all(type(x) is str for x in names) and len(set(names))==len(names))
        p.exact([x for x in steps if x['name']==persist],
                [dict(name=persist,status='completed',conclusion='success')])
        p.exact([x for x in steps if x['name']==s.STAGE_STEP],
                [dict(name=s.STAGE_STEP,status='in_progress',conclusion=None)])
        p.need(names.index(persist)<names.index(s.STAGE_STEP))
        return dict(id=job_id,run_id=run['id'],attempt=1,build=run['build'],name='paper',
                    status='in_progress',conclusion=None,started=started,
                    persist_step=steps[names.index(persist)],stage_step=steps[names.index(s.STAGE_STEP)])
    listing=public.get('/actions/runs/'+str(run['id'])+'/attempts/1/jobs?per_page=100')
    p.need(type(listing['total_count']) is int and 0<listing['total_count']==len(listing['jobs'])<=100)
    rows=[j for j in listing['jobs'] if j.get('name')=='paper'];p.need(len(rows)==1)
    listed=normalize(rows[0]);actual=normalize(public.get('/actions/jobs/'+str(job_id)))
    p.exact(listed,actual);return actual


def stage_commit_once(host,h,permit,scope,frame,source,state_bytes,memory_bytes,old_pin,
                      genesis,public,run_number):
    """One stage-only create reservation + CAS on virgin private branch.
    Does not mutate existing journal/head/books or create a public seal.
    The trusted caller binds protected env, actual native source and original
    genesis proof before entering; any exception is terminal, no retry.
    """
    try:
        p.need(not host.started);host.started=True;host.expires=permit['expiry']
        now=int(host.wall());run,listing=eligible_source(public,permit,source['run'],run_number)
        ordinal=run_number-permit['first_number']+2;p.need(2<=ordinal<=4)
        manifest,files=build_stage(permit,scope,run,frame,source,state_bytes,memory_bytes,now)
        expected=genesis['head'];pubtag,privtag,ref=stage_refs(scope,ordinal,run_number)
        verify_stage_refs(host,h,permit,scope,run,old_pin,genesis,now)
        p.exact(host._ref(h.PUB,'refs/heads/alfa-runtime',host.pub),source['commit'])
        prev_source=genesis['source'];prior_refs=[];prior_manifest=None;prior_job=None
        # If an earlier source stage was incomplete/ambiguous/missing, no new
        # stage mutations. A later sealer ACK may still be pending: not needed
        # to capture; no journal appends occur here.
        for i in range(2,ordinal):
            number=permit['first_number']+i-2
            prior=public.checked_number(listing,number)[0]
            p.run(prior,run_id=prior['id'],number=number,build=permit['build'],
                  workflow=p.WORKFLOW,path=p.PATH,completed=True)
            pub0,priv0,ref0=stage_refs(scope,i,number)
            p.exact(host._ref(h.PUB,pub0,host.pub),permit['build'])
            p.exact(host._ref(h.PRIVATE,priv0,host.r),expected)
            head0=p.oid(host._ref(h.PRIVATE,ref0,host.r),40)
            m0,c0,_=read_stage(host.reader,head0,expected,scope,i)
            md0=s.manifest_identity(m0,scope,prior,i,now)
            seal0=s.stage_seal(scope,i,prior,head0,md0)
            j0,_,_=writer_evidence(public,host.pub,prior,m0,c0,seal0,now)
            if i>2:
                p.exact(m0['parent'],prev_source)
                p.need(prior_manifest['known']<m0['known'] and prior_manifest['captured']<m0['captured'] and
                       prior_job['completed']<=j0['started'])
            prev_source=m0['source'];prior_manifest=m0;prior_job=j0
            prior_refs.append((pub0,priv0,ref0,head0))
        if ordinal>2:
            p.exact(source['parent'],prev_source)
            current_job=current_source_job(public,run,source['job'],now)
            p.need(prior_manifest['known']<manifest['known'] and prior_manifest['captured']<manifest['captured'] and
                   prior_job['completed']<=current_job['started'])
        else:
            # Explicit UNKNOWN historical gap, not a simulated continuous segment.
            r.ancestry(genesis['source'],source,public)
        def check_prior_refs():
            checks=[]
            for pub0,priv0,ref0,head0 in prior_refs:
                checks.extend(((h.PUB,pub0,host.pub,permit['build']),
                               (h.PRIVATE,priv0,host.r,expected),
                               (h.PRIVATE,ref0,host.r,head0)))
            checked_refs(host,checks)
        checked_refs(host,((h.PUB,pubtag,host.pub,None),
                           (h.PRIVATE,privtag,host.r,None),(h.PRIVATE,ref,host.r,None)))
        for path in files:p.exact(host.reader._read_checked_leaf(expected,path,True),(None,None))
        # Exclusive public once reservation BEFORE first private mutation.
        check_prior_refs()
        host._create(h.PUB,pubtag,permit['build'],host.pub,host.pub)
        verify_stage_refs(host,h,permit,scope,run,old_pin,genesis,int(host.wall()))
        checked_refs(host,((h.PUB,pubtag,host.pub,permit['build']),
                           (h.PRIVATE,privtag,host.r,None),(h.PRIVATE,ref,host.r,None)))
        host._create(h.PRIVATE,privtag,expected,host.w,host.r)
        host._create(h.PRIVATE,ref,expected,host.w,host.r)
        # Fresh scope/source/parent proof just before CAS; never overwrite.
        verify_stage_refs(host,h,permit,scope,run,old_pin,genesis,int(host.wall()))
        checked_refs(host,((h.PUB,'refs/heads/alfa-runtime',host.pub,source['commit']),
                           (h.PUB,pubtag,host.pub,permit['build']),
                           (h.PRIVATE,privtag,host.r,expected),(h.PRIVATE,ref,host.r,expected)))
        check_prior_refs()
        mid=p.h([s.VERSION,'STAGE_CAS',scope,ordinal,source['run'],source['commit'],expected,
                 [r.digest(files[k]) for k in sorted(files)]])
        body={'query':h.Q,'variables':{'input':{'branch':{'repositoryNameWithOwner':h.f.FULL,
              'branchName':ref.removeprefix('refs/heads/')},'expectedHeadOid':expected,
              'message':{'headline':'Immutable staged source-only receipt'},'clientMutationId':mid,
              'fileChanges':{'additions':[{'path':k,'contents':base64.b64encode(files[k]).decode('ascii')}
                                          for k in sorted(files)]}}}}
        reply=host._call('POST','/graphql',host.w,body,200)
        p.need(not reply.get('errors'));v=reply['data']['createCommitOnBranch'];rf=v['ref'];head=p.oid(v['commit']['oid'],40)
        p.exact(v['clientMutationId'],mid);p.exact(rf['prefix']+rf['name'],ref);p.exact(rf['target']['oid'],head)
        repo=rf['repository'];p.exact(repo['databaseId'],h.f.OLD_REPO);p.exact(repo['nameWithOwner'],h.f.FULL);p.exact(repo['isPrivate'],True)
        m,_,actual=read_stage(host.reader,head,expected,scope,ordinal)
        p.exact(actual,files);p.exact(m,manifest)
        verify_stage_refs(host,h,permit,scope,run,old_pin,genesis,int(host.wall()))
        checked_refs(host,((h.PUB,pubtag,host.pub,permit['build']),
                           (h.PRIVATE,privtag,host.r,expected),(h.PRIVATE,ref,host.r,head)))
        check_prior_refs()
        md=p.h([s.VERSION,'manifest',manifest]);seal=s.stage_seal(scope,ordinal,run,head,md)
        # Only opaque public marker, never raw source/private head or receipt.
        return s.STAGE_MARK+seal
    except Exception:raise p.Hold('HOLD_CANDIDATE_STAGED_SOURCE_NO_RETRY') from None


def independent_stage_readback(cv,h,env,g,pin,genesis,public,permit,scope,source_run,now):
    """Read-only independent source sealer. No App writer/public write token.
    This function is also reusable by final delivery after authoritative
    completed sealer workflow/job marker; no retry or source reconstruction.
    """
    p.need(not any(env.get(k) for k in ('PRIVATE_REF_TOKEN','WRITER_INSTALLATION_ID',
          'GH_TOKEN','GITHUB_TOKEN','ACTIONS_ID_TOKEN_REQUEST_TOKEN','ACTIONS_ID_TOKEN_REQUEST_URL')))
    s.permit_scope(permit,scope,now)
    p.exact(p.tip_commitment(genesis),permit['genesis_tip_commitment'])
    n=p.num(source_run['number']);ordinal=n-permit['first_number']+2;p.need(2<=ordinal<=4)
    p.run(source_run,run_id=source_run['id'],number=n,build=permit['build'],
          workflow=p.WORKFLOW,path=p.PATH,completed=True)
    pub,priv,ref=stage_refs(scope,ordinal,n)
    pubtok=env['PUBLIC_SOURCE_READ_TOKEN'];rd=env['PRIVATE_WITNESS_TOKEN']
    p.need(type(pubtok) is str and type(rd) is str and pubtok!=rd)
    def fresh(head):
        p.need(g.clock()<g.deadline and int(time.time())<permit['expiry'])
        p.exact(cv.ref(h.PUB,'refs/heads/main',pubtok),permit['build'])
        p.exact(cv.ref(h.PRIVATE,h.OLD_REF,rd),p.BASELINE)
        p.exact(cv.ref(h.PRIVATE,pin.ref(),rd),genesis['head'])
        p.exact(cv.ref(h.PUB,h.public_tag(pin),pubtok),p.GEN_BUILD)
        for t in pin.tags(p.GEN_SOURCE):p.exact(cv.ref(h.PRIVATE,t,rd),p.BASELINE)
        p.exact(cv.ref(h.PUB,pub,pubtok),permit['build'])
        p.exact(cv.ref(h.PRIVATE,priv,rd),genesis['head'])
        p.exact(cv.ref(h.PRIVATE,ref,rd),head)
        p.exact(public.run(source_run['id']),source_run)
    head=p.oid(cv.ref(h.PRIVATE,ref,rd),40);fresh(head)
    manifest,receipt,_=read_stage(g,head,genesis['head'],scope,ordinal)
    md=s.manifest_identity(manifest,scope,source_run,ordinal,now)
    seal=s.stage_seal(scope,ordinal,source_run,head,md)
    job,marker,stamp=writer_evidence(public,pubtok,source_run,manifest,receipt,seal,now)
    completed_material(cv,env,source_run,manifest,receipt)
    fresh(head)
    # Private handoff object; caller never prints raw metadata/bytes.
    return dict(source=source_run,manifest=manifest,manifest_digest=md,head=head,
                stage_parent=genesis['head'],stage_ref_head=head,
                stage_reservation=dict(key=s.stage_once(scope,ordinal,n),target=permit['build']),
                seal_commitment=seal,writer=job,writer_log=marker,writer_marker_ts=stamp)


def fast_stage_anchor(env,public,cv,ce,h,old_p,permit,now):
    """STAGING ONLY original immutable anchor read, no archive walk.
    Never used by the read-only sealer or any journal append authorization.
    Independently verified protected original 1/1 tip and ACK are the authority
    for this virgin staging branch parent; full old archive proof remains a
    mandatory separate sealer and delivery prerequisite.
    """
    ident=dict(repo_id=p.REPO,repo=r.REPO,ref='refs/heads/main',workflow=r.REPO+'/'+p.PATH+'@refs/heads/main',
               build=p.GEN_BUILD,run=p.GEN_RUN,attempt=1)
    pin,_,rid=ce.exact_pin(env['ALFA_CANDIDATE_ONLY_PINS'],ident)
    ce.permit_policy(env,pin,rid,completed=True)
    g,verify_old=ce.old_reader(env,pin,reviewed_reader_build=permit['build'])
    pub,rd=env['PUBLIC_SOURCE_READ_TOKEN'],env['PRIVATE_WITNESS_TOKEN']
    p.exact(cv.ref(h.PUB,'refs/heads/main',pub),permit['build'])
    p.exact(cv.ref(h.PRIVATE,h.OLD_REF,rd),p.BASELINE)
    p.exact(cv.ref(h.PUB,h.public_tag(pin),pub),p.GEN_BUILD)
    for tag in pin.tags(p.GEN_SOURCE):p.exact(cv.ref(h.PRIVATE,tag,rd),p.BASELINE)
    head=p.oid(cv.ref(h.PRIVATE,pin.ref(),rd),40)
    parent,diff=g.commit_info(head);p.exact(parent,p.BASELINE)
    p.need(type(diff) is list and len(diff)==2 and all(x.get('status')=='added' for x in diff))
    prefix=old_p.PREFIX+pin.commitment()+'/'
    cp=prefix+'control.json';co,cb=g._read_checked_leaf(head,cp,False)
    p.exact(co,r.blob(cb));ctrl=r.parse_json(cb);p.exact(cb,p.enc(ctrl).encode())
    p.obj(ctrl,'version scope_commitment ordinal expected_parent record record_sha256 record_git_blob source_commit stage_sha256 run_binding_sha256 reservation_tags')
    for k,v in dict(version=old_p.VERSION,scope_commitment=pin.commitment(),ordinal=1,expected_parent=p.BASELINE,
                    source_commit=p.GEN_SOURCE,run_binding_sha256=pin.run_commitment(p.GEN_SOURCE),
                    reservation_tags=list(pin.tags(p.GEN_SOURCE))).items():p.exact(ctrl[k],v)
    rh=p.oid(ctrl['record_sha256']);rp=prefix+'receipt-'+rh+'.json.gz';p.exact(ctrl['record'],rp)
    ro,rb=g._read_checked_leaf(head,rp,False)
    p.exact(ro,r.blob(rb));p.exact(ro,ctrl['record_git_blob']);p.exact(r.digest(rb),rh)
    p.exact({d['filename']:d['sha'] for d in diff},{cp:co,rp:ro})
    tip=p.tip(dict(head=head,control=r.digest(cb),receipt=rh,source=p.GEN_SOURCE,ordinal=1,
                   source_run=p.GEN_RUN,source_number=p.GEN_NUMBER,build=p.GEN_BUILD,anchor=p.BASELINE))
    p.exact(p.tip_commitment(tip),permit['genesis_tip_commitment'])
    p.exact(p.h([old_p.VERSION,pin.commitment(),head,tip['control']]),permit['genesis_ack'])
    p.exact(env['ALFA_CANDIDATE_ONLY_ACK'],permit['genesis_ack'])
    source=public.run(p.GEN_RUN);reader=public.run(p.GEN_READER);job=public.job(p.GEN_READER_JOB)
    p.run(source,run_id=p.GEN_RUN,number=p.GEN_NUMBER,build=p.GEN_BUILD,workflow=p.WORKFLOW,path=p.PATH,completed=True)
    p.run(reader,run_id=p.GEN_READER,number=p.num(reader['number']),build=p.GEN_BUILD,
          workflow=p.GEN_READER_WF,path=p.GEN_READER_PATH,completed=True)
    p.check_job(job,reader,step=p.GEN_STEP,job_id=p.GEN_READER_JOB)
    p.need(source['updated']<=reader['created']<=reader['updated']<=now)
    p.exact(cv.ref(h.PRIVATE,pin.ref(),rd),head);p.exact(cv.ref(h.PRIVATE,h.OLD_REF,rd),p.BASELINE)
    r.check_original_bytes(g,tip,pin,old_p)
    return tip,g,pin,verify_old
