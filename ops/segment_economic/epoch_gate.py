"""One versioned, additive cutover after the one three-cycle pilot. No IO or trading changes.
The old private commit stays frozen: no dispositions, P&L inference, or migration of active positions.
"""
import json
import economic_source as e
from ops.segment_checkpoint import first_writer as f
MARKER='PRIVATE_APPROVED_PILOT_CAP_NO_MUTATION'
def exact_pin(raw):
 d=json.loads(raw);e.ok(raw==f.encode(d).decode() and type(d) is dict and set(d)=={'v','old_private_head','first_cap_source','first_cap_run','first_cap_job','cap_marker_binding_sha256'} and d['v']=='ALFA_PILOT_GAP_PIN_V1','HOLD_SUCCESSOR_CONFIG')
 e.ok(all(e.oid(d[k],40) for k in ('old_private_head','first_cap_source')) and all(e.exact_pos(d[k]) for k in ('first_cap_run','first_cap_job')) and
       d['cap_marker_binding_sha256']==e.h(['ALFA_NATIVE_PILOT_CAP_V1',d['first_cap_run'],d['first_cap_job'],d['first_cap_source'],MARKER]),'HOLD_CAP_ATTESTATION')
 return d
def anchors(g):
 pin=g.pin;old=g.old;state=g.payloads[old.head];p=state['prior'];s=g.s
 e.ok(old.head==pin['old_private_head'] and old.record.n==4 and p['ordinal']==3 and len(p['abc']['receipts'])==3 and
      p['segment']==g.initial[1]['prior']['segment'] and all(p['abc']['books'][a]['cycles']==3 for a in 'ABC') and
      type(state['d_checkpoint']) is dict and state['d_checkpoint']['ordinal']==3 and state['d_checkpoint']['ledger']['cursor']['source_commit']==p['source'],'HOLD_OLD_PILOT_NOT_THREE_COMPLETE')
 authority=e.h([s.repository_id,s.installation_id,s.actor_id,s.anchor]);seal=old.record.seal(s)
 sid=e.h(['ALFA_PILOT_TO_CONTINUOUS_DISTINCT_V1',authority,old.head,old.record.n,seal,p['source']])
 ids={k:e.h([sid,k]) for k in 'ABCD'};e.ok(sid!=p['segment'] and len(set(ids.values()))==4,'HOLD_SEGMENT_ID')
 return dict(v='ALFA_NONFLAT_PILOT_SUCCESSOR_V1',authority_sha256=authority,old_private_head=old.head,old_global_ordinal=4,
  old_seal=seal,old_source=p['source'],old_asof_ms=p['asof_ts'],old_book_sha256={**{k:e.h(p['abc']['books'][k]) for k in 'ABC'},'D':e.h(state['d_checkpoint'])},
  old_status='FROZEN_NO_DISPOSITION',previous_period_outcomes=None,new_segment_id=sid,model_ids=ids,
  initial_models={k:dict(book_id=ids[k],opening_usdt=100,ordinal=0,economic_results=None) for k in 'ABCD'},
  first_cap={'source':pin['first_cap_source'],'run':pin['first_cap_run'],'job':pin['first_cap_job'],'marker_binding_sha256':pin['cap_marker_binding_sha256']},trade_capability='SIMULATED_ONLY')
def verify_boundary(g,data):
 frozen=anchors(g);e.ok(type(data) is dict and set(data)==set(frozen)|{'gap','first_economic'} and
  all(e.encoded(data[k])==e.encoded(v) for k,v in frozen.items()),'HOLD_BOUNDARY_PINS')
 gap=data['gap'];new=data['first_economic']
 e.ok(type(gap) is dict and set(gap)=={'status','sources_between','unobserved_outcomes'} and gap['status']=='UNKNOWN_NOT_BACKFILLED' and gap['unobserved_outcomes'] is None and
      e.exact_pos(gap['sources_between']) and type(new) is dict and set(new)=={'source','parent','run','asof_ms'} and e.exact_pos(new['run']) and
      new['run']!=g.pin['first_cap_run'] and e.exact_pos(new['asof_ms']) and new['asof_ms']>frozen['old_asof_ms'] and all(e.oid(new[k],40) for k in ('source','parent'))
      and len(set([frozen['old_source'],frozen['first_cap']['source'],new['source']]))==3,'HOLD_BOUNDARY_INTERVAL')
 e.ok(new["parent"] not in (new["source"],frozen["old_source"]) and ((gap["sources_between"]==1)==(new["parent"]==g.pin["first_cap_source"])), "HOLD_CAP_ANCESTRY")
 return data
def first(g,source,oldgap,caprun,capjob,capcommit,cap_public):
 p=g.payloads[g.old.head]['prior'];pin=g.pin;pre=anchors(g);r=pin['first_cap_run'];build=caprun.get('head_sha')
 e.ok(caprun.get('id')==r and caprun.get('status')=='completed' and caprun.get('conclusion')=='success' and caprun.get('run_attempt')==1 and caprun.get('head_branch')=='main' and
      caprun.get('path')=='.github/workflows/alfa-paper.yml' and caprun.get('event')=='workflow_dispatch' and
      all(caprun.get(k,{}).get('id')==1503999681 for k in ('repository','head_repository')) and caprun.get('actor',{}).get('id')==286479969 and
      capjob.get('id')==pin['first_cap_job'] and capjob.get('run_id')==r and capjob.get('run_attempt')==1 and capjob.get('name')=='paper' and capjob.get('conclusion')=='success' and capjob.get('status')=='completed' and capjob.get('head_sha')==build and build==p['source_build']
      and e.oid(build,40) and len([z for z in capjob['steps'] if z.get('name')=='Persist only after a successful, explicitly requested cycle' and z.get('conclusion')=='success'])==1 and
      len([z for z in capjob['steps'] if z.get('name')=='Attach private modeled receipt to exact successful ordinary persist' and z.get('conclusion')=='success'])==1,
      'HOLD_CAP_NATIVE_PRODUCER')
 oldsource=p['source'];cap=pin['first_cap_source'];h=cap_public.get('health',{})
 e.ok(capcommit['sha']==cap and [a['sha'] for a in capcommit['parents']]==[oldsource] and
      h.get('source')=='GITHUB_ACTIONS' and h.get('run_id')==str(r) and h.get('run_attempt')=='1' and
      cap_public.get('alfa_runtime',{}).get('mode')=='PAPER' and cap_public.get('alfa_runtime',{}).get('instance')=='87ce9395a35a493788c238a09162ebd1' and cap_public.get('main_status')=='OK' and
      p['asof_ts']<cap_public.get('updated_ts',0)<source['asof_ms'],'HOLD_CAP_SOURCE')
 e.ok(oldgap['direct_compare_verified'] is True and oldgap['merge_base']==oldgap['base']==oldsource and oldgap['head']==source['parent'] and oldgap['behind']==0 and
   source['lifetime']==[p['lifetime'][0],p['lifetime'][1]+oldgap['ahead']+1] and oldgap['ahead']>=1,'HOLD_LIFETIME_GAP')
 return verify_boundary(g,{**pre,'gap':dict(status='UNKNOWN_NOT_BACKFILLED',sources_between=oldgap['ahead'],unobserved_outcomes=None),
      'first_economic':dict(source=source['commit'],parent=source['parent'],run=source['run'],asof_ms=source['asof_ms'])})
def seed(g,b):
 import alfa_target10_shadow as n
 s=b['new_segment_id'];gen=dict(version='ALFA_NEW_INDEPENDENT_SEGMENT_GENESIS_V1',legacy_archive_digest=e.h(b['old_book_sha256']),
 settled_funding=None,funding_provenance='UNKNOWN_UNTIL_NATIVE_SETTLEMENT',d_activation='HOLD_PENDING_INDEPENDENT_NATIVE_FEED_AND_APPROVED_D_MODULE',segment_id=s,native_abc_genesis=n.new_ledger(),native_cycles=0,separate_from_prior_realized=True,
 models={k:dict(segment_book_id=b['model_ids'][k],opening_usdt=100,stage='NOT_ADVANCED',economic_results=None) for k in 'ABCD'})
 return e.seed(s,gen,b['old_source'],b['old_asof_ms'])
