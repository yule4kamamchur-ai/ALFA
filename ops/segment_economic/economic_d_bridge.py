"""Private optional Adaptive D, driven only by the NEW independent A prior, never same-tick A labels."""
import copy
import economic_source as e,economic_archive as a
def feed(row):
    import mexc_multi_scanner as sc
    state,raw,flow=row['frame'];typed=row.get('d_typed_inputs')
    if typed is None:return [(sc,state,raw,flow)],False
    e.ok(type(raw) is dict and type(typed) is dict and set(typed)==set(raw),'HOLD_TYPED_FEED_SYMBOLS')
    for k in raw:
        e.ok(type(raw[k]) is dict and type(typed[k]) is dict and '_v164_d_wire_funding' not in raw[k] and
             e.encoded({n:v for n,v in typed[k].items() if n!='_v164_d_wire_funding'})==e.encoded(raw[k]),'HOLD_CHANGED_NATIVE_INPUT')
    return [(sc,state,typed,flow)],True
def _offline_adapt(g,ct,full,v,source,initial_ancestry):
    # Wrapper called only after independent private seed+previous checkpoint+source were verified.
    # D HOLD never causes A/B/C or PAPER to stop; partial D cannot be called 3/3.
    import alfa_target10_d_offline as d,alfa_target10_d_segment as seg
    old=ct.get('d_checkpoint');prior=ct['prior'];gen,obs,catalog=g.seed_material;s=g.s
    if hasattr(g,'boundary'):
        import epoch_d_control as seg
        ctrl=seg.from_epoch_boundary(g.boundary,expected_boundary_sha256=g.boundary_digest,expected_issuer_sha256=e.h([s.repository_id,s.installation_id,s.actor_id,s.anchor]))
    else:
        writer=(g.genesis,s.fields(),gen,obs,catalog)
        ctrl=seg.from_writer(s.fields(),gen,obs,catalog=catalog,private_commit=g.genesis,
          expected_packet_sha256=e.h(list(writer)),expected_authority_sha256=e.h([s.repository_id,s.installation_id,s.actor_id,s.anchor]))
    root=seg.h(ctrl)
    if old is None:
        e.ok(prior['ordinal']==0,'HOLD_D_REPLAY_FROM_OWN_GENESIS_REQUIRED');old=seg.genesis(ctrl,expected_control_sha256=root,offline=True)
    f,typed=feed(e.only_safely(v.sealed_bytes));e.ok(typed,'HOLD_D_RAW_MARKET_PROVENANCE_UNAVAILABLE')
    fd=d.feed_digest(f);n=full['ordinal'];time=full['asof_ts']
    tr=dict(kind='VERIFIED_NEW_ABC_TRANSITION',segment_id=ctrl['new_segment_id'],model_ids={arm:ctrl['model_ids'][arm] for arm in 'ABC'},
          source_sha=source['commit'],asof_ms=time,native_feed_sha256=fd,before_sha256=d.digest(prior['abc']),after_sha256=d.digest(a.compact_abc(full['abc'])))
    mf=dict(kind=seg.SOURCE,scope='NEW_SEGMENT_ECONOMIC_CYCLE',trade_capability='SIMULATED_ONLY',legacy_gap='UNKNOWN_UNOBSERVED',source_repo_id=1503999681,source_ref=e.SOURCE,
      segment_id=ctrl['new_segment_id'],model_ids=ctrl['model_ids'],control_sha256=root,prior_d_wrapper_sha256=seg.h(old),reviewed_runtime_profile_sha256=e.runtime_profile(),
      source_sha=source['commit'],source_parent_sha=source['parent'],previous_manifest_sha256=old['previous_anchor'],ordinal=n,cycle_id='ordinary-'+str(source['run']),
      asof_ms=time,native_feed_sha256=fd,prior_abc_sha256=d.digest(prior['abc']),abc_segment_id=ctrl['new_segment_id'],baseline_a_model_id=ctrl['model_ids']['A'],abc_transition=tr)
    gap=None
    if n==1 and source['parent']!=ctrl['source_sha']:
        x=initial_ancestry
        e.ok(type(x) is dict and x['direct_compare_verified'] is True,'HOLD_D_FIRST_ANCESTRY')
        gap=dict(schema='AUDITED_INITIAL_SOURCE_ONLY_TO_ECONOMIC_BOUNDARY_V1',status='UNKNOWN_NOT_BACKFILLED',intervening_trades=None,intervening_net_usdt=None,
          missing_economic_ticks=None,segment_id=ctrl['new_segment_id'],writer_control_sha256=root,source_repo_id=1503999681,source_ref=e.SOURCE,
          from_source_only_sha=ctrl['source_sha'],from_asof_ms=ctrl['source_asof_ms'],to_parent_sha=source['parent'],to_first_economic_sha=source['commit'],
          to_asof_ms=time,verified_merge_base=x['merge_base'],ahead_by=x['ahead'],behind_by=x['behind'],immutable_ancestry_receipt_sha256=x['receipt_sha256'])
        mf['initial_source_gap']=gap
    with e.use_reviewed_profile():
        nxt=seg.step(old,f,prior['abc'],ctrl,mf,expected_control_sha256=root,expected_manifest_sha256=seg.h(mf),expected_runtime_profile_sha256=e.runtime_profile(),
              expected_abc_transition_sha256=seg.h(tr),expected_initial_gap_sha256=seg.h(gap) if gap else None,offline=True)
    e.ok(nxt['ordinal']==n and nxt['next_abc_sha256']==tr['after_sha256'],'HOLD_D_TRANSITION')
    return {'status':'D_MODEL_EVALUATED','ordinal':n,'A_labels_before_tick_only':True,'model_cash_not_venue_cash':True,
            'new_receipt':nxt['ledger']['receipts'][-1],'native_proxy_metrics_only':True,'actual_settled_pnl_usdt':None,'settled_cash':None,'actual_execution':False},nxt


def adapt(g,ct,full,v,source,initial_ancestry):
    # ALFA primary and ABC keep their ORIGINAL policy module; D uses 4 isolated, independently
    # tested variant modules in a fresh subprocess, without GH/exchange credentials or native IO.
    import subprocess,sys
    from pathlib import Path
    f=Path(__file__).resolve().parent/'d_worker.py'
    row=dict(scope=g.s.fields(),gen=g.genesis,material=list(g.seed_material),ct=ct,full=full,
             stage=e.only_safely(v.sealed_bytes),source=source,gap=initial_ancestry)
    if hasattr(g,"boundary"):row["epoch"]=[g.boundary,g.boundary_digest]
    inp=e.encoded(row)
    child=subprocess.run([sys.executable,'-I','-B',str(f)],input=inp,stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,timeout=12,close_fds=True,check=False,env={'LANG':'C.UTF-8'},cwd=str(f.parent))
    e.ok(child.returncode==0 and 0<len(child.stdout)<=e.LIMIT,'HOLD_D_ISOLATED_REPLAY')
    out=e.only_safely(child.stdout)
    e.ok(type(out) is list and len(out)==2 and out[0]['ordinal']==out[1]['ordinal']==full['ordinal'] and
         out[1]['next_abc_sha256']==__import__('alfa_target10_d_offline').digest(a.compact_abc(full['abc'])) and out[0]['settled_cash'] is None,'HOLD_D_WORKER_OUTPUT')
    return out
