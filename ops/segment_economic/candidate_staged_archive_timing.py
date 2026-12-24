"""DRAFT only for independently reviewed protected archive timing lane.
No workflow dispatch, market scanner, reservation or write operations.
"""
from __future__ import annotations
import json, os, time
from datetime import datetime, timezone
from urllib.parse import urlencode,quote
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE),str(HERE.parents[1])]
import ordinary_source as src
import candidate_bounded_pilot as p
import candidate_bounded_reader as b
import candidate_only_verify as cv
import candidate_only_entrypoint as ce
import candidate_only_host as h
import candidate_only_pilot as old_p
import candidate_staged_source as st
import candidate_staged_archive_timing_harness as harness
import candidate_archive_permit_snapshot as permit_snapshot

REPO='yule4kamamchur-ai/ALFA'
API='https://api.github.com/repos/'+REPO
ENVIRONMENT='shadow-log-solo-delivery'
WORKFLOW=463515578
ACTIVE=('queued','in_progress','requested','waiting','pending')
SCOPE_KEYS=tuple(k for p1,p2,_ in permit_snapshot.PAIRS for k in (p1,p2))
METADATA_KEYS=SCOPE_KEYS+('ALFA_CONTROL_READ_TOKEN',)

HOLD_PHASES=frozenset(('LANE_GUARD','METADATA_AUTHORITY','PERMIT_SNAPSHOT','CONTROL_SNAPSHOT','DUPLICATE_GUARD','ARCHIVE_READER'))
class LaneHold(ValueError):
    def __init__(self,phase):
        self.phase=phase if phase in HOLD_PHASES else 'LANE_GUARD'
        super().__init__('HOLD_ARCHIVE_READONLY_TIMING')

def utc(value):
    p.need(type(value) is str and len(value)==20)
    return int(datetime.strptime(value,'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc).timestamp())

class ControlPlane:
    """Only exact official GETs. Dedicated token is ALFA-only variables/env read;
    existing public workflow token is used for repo/main and Actions reads.
    """
    def __init__(self,env):
        cv.verify_lane(env)
        p.need(not any(env.get(k) or os.environ.get(k) for k in harness.FORBIDDEN_CREDS))
        self.control=env['ALFA_CONTROL_READ_TOKEN'];self.public=env['PUBLIC_SOURCE_READ_TOKEN']
        p.need(all(type(t) is str and 12<=len(t)<=4096 for t in (self.control,self.public,env['PRIVATE_WITNESS_TOKEN'])) and
               len({self.control,self.public,env['PRIVATE_WITNESS_TOKEN']})==3)
        self.build=p.oid(env['GITHUB_SHA'],40);self.own=p.num(int(env['GITHUB_RUN_ID']))
        try:
            self.run_binding=self._run_identity()
            self.job_binding=self._job()
            p.need(self.run_binding[1]<=self.job_binding[1])
            self.variable_versions=None
            self.secret_versions=self._secret_versions(self.job_binding[1])
        except Exception:raise LaneHold('METADATA_AUTHORITY') from None
        try:
            status=permit_snapshot.validate_expired_job_start_permits(env,self.job_binding[1])
            p.exact(status,{'status':'PROTECTED_JOB_START_ALL_THREE_EXPIRED','current_scope_authority':'UNKNOWN'})
        except Exception:raise LaneHold('PERMIT_SNAPSHOT') from None
    def _get(self,path,token):
        # All callers below provide fixed, reviewed ALFA-only GET path families.
        return src.once(API+path,headers={'Authorization':'Bearer '+token})
    def _run_identity(self):
        r=b.normalize_run(self._get('/actions/runs/'+str(self.own),self.public))
        p.run(r,run_id=self.own,number=p.num(r['number']),build=self.build,workflow=WORKFLOW,
              path='.github/workflows/alfa-private-economic.yml',completed=False)
        p.need(r['created']<=int(time.time()))
        return r['number'],r['created']
    def _job(self):
        row=self._get('/actions/runs/'+str(self.own)+'/attempts/1/jobs?per_page=100',self.public)
        jobs=row.get('jobs');n=row.get('total_count')
        p.need(type(n) is int and 0<n<=100 and type(jobs) is list and len(jobs)==n)
        match=[j for j in jobs if j.get('name')=='archive_readonly_timing']
        p.exact(len(match),1);j=match[0]
        p.exact(j.get('run_id'),self.own);p.exact(j.get('run_attempt'),1)
        p.exact(j.get('head_sha'),self.build);p.exact(j.get('status'),'in_progress')
        p.exact(j.get('conclusion'),None)
        start=utc(j['started_at']);p.need(start<=int(time.time()))
        return p.num(j['id']),start
    def _secret_metadata(self,name,job_started):
        p.need(name in METADATA_KEYS)
        row=self._get('/environments/'+quote(ENVIRONMENT,safe='')+'/secrets/'+name,self.control)
        p.obj(row,'name created_at updated_at');p.exact(row['name'],name)
        created=utc(row['created_at']);updated=utc(row['updated_at'])
        # GitHub documents environment secrets read at job start. Strictly
        # older second prevents same-second replacement ambiguity.
        p.need(0<created<=updated<job_started)
        return name,created,updated
    def _secret_versions(self,job_started):
        rows=st.read_barrier([lambda key=key:self._secret_metadata(key,job_started) for key in METADATA_KEYS])
        p.exact([row[0] for row in rows],list(METADATA_KEYS))
        return tuple(rows)
    def _var(self,name,protected=False):
        p.need(name in harness.CONTROL_DISABLED)
        path=('/environments/'+quote(ENVIRONMENT,safe='')+'/variables/' if protected else '/actions/variables/')+name
        row=self._get(path,self.control)
        p.obj(row,'name value created_at updated_at');p.exact(row['name'],name)
        p.need(type(row['value']) is str)
        created=utc(row['created_at']);updated=utc(row['updated_at'])
        p.need(0<created<=updated<self.job_binding[1])
        return name,row['value'],created,updated
    def _active(self,status):
        # Repository-wide list covers AUTO plus all other writers, without guessing
        # an AUTO workflow id. Exclude only this exact authorized verifier run.
        p.need(status in ACTIVE)
        row=self._get('/actions/runs?'+urlencode(dict(status=status,per_page=100)),self.public)
        total=row.get('total_count');runs=row.get('workflow_runs')
        p.need(type(total) is int and 0<=total<=100 and type(runs) is list and len(runs)==total)
        seen=set();other=0
        for run in runs:
            rid=p.num(run['id']);p.need(rid not in seen);seen.add(rid)
            p.exact(run.get('status'),status)
            if rid==self.own:
                p.exact(run.get('workflow_id'),WORKFLOW);p.exact(run.get('event'),'workflow_dispatch')
                p.exact(run.get('head_sha'),self.build);p.exact(run.get('run_attempt'),1)
            else:other+=1
        return other
    def snapshot(self):
        repo=self._get('',self.public)
        p.exact(repo.get('id'),1503999681);p.exact(repo.get('full_name'),REPO)
        p.exact(repo.get('private'),False);p.exact(repo.get('archived'),False)
        head=self._get('/git/ref/heads/main',self.public)
        p.exact(head.get('ref'),'refs/heads/main');p.exact(head['object']['type'],'commit');p.exact(head['object']['sha'],self.build)
        # Explicit OFF required, including repo-level economic mode; no 404,
        # empty variable or vars-context snapshot is recast as OFF.
        rnames=enames=tuple(harness.CONTROL_DISABLED)
        results=st.read_barrier(
            [lambda name=name:self._var(name) for name in rnames]+
            [lambda name=name:self._var(name,True) for name in enames]+
            [lambda status=status:self._active(status) for status in ACTIVE])
        repo_rows=results[:len(rnames)];env_rows=results[len(rnames):len(rnames)+len(enames)]
        p.exact([x[0] for x in repo_rows],list(rnames));p.exact([x[0] for x in env_rows],list(enames))
        versions=tuple(repo_rows+env_rows)
        if self.variable_versions is None:self.variable_versions=versions
        else:p.exact(versions,self.variable_versions)
        rv={x[0]:x[1] for x in repo_rows};ev={x[0]:x[1] for x in env_rows}
        counts=results[len(rnames)+len(enames):]
        p.exact(len(counts),len(ACTIVE))
        head2=self._get('/git/ref/heads/main',self.public);p.exact(head2,head)
        # Re-read the exact job and metadata versions after this control wave.
        # Pre/post snapshots are not an atomic global lock; the read-only lane
        # never authorizes future writes or grants a live permit.
        try:
            p.exact(self._run_identity(),self.run_binding)
            p.exact(self._job(),self.job_binding)
            p.exact(self._secret_versions(self.job_binding[1]),self.secret_versions)
        except Exception:raise LaneHold('METADATA_AUTHORITY') from None
        return dict(source='OFFICIAL_AUTHENTICATED_CONTROL_PLANE',repository_id=1503999681,
                    protected_main_sha=self.build,observed_ms=int(time.time()*1000),
                    repo_flags=rv,protected_flags=ev,active_other_workflow_runs=sum(counts),
                    scope_authority='SAMPLED_PROTECTED_JOB_CONTEXT')

def unique_readonly_benchmark(env,public):
    # Job concurrency serializes reviewed manual attempts. Completed or
    # non-skipped earlier benchmark job in this workflow is terminal.
    own=p.num(int(env['GITHUB_RUN_ID']))
    rows=public.listing(WORKFLOW,harness.ARCHIVE_EXPIRY)
    matches=[r for r in rows if r['id']==own];p.exact(len(matches),1)
    for r in rows:
        if r['id']==own or r.get('event')!='workflow_dispatch':continue
        jobs=public.get('/actions/runs/'+str(r['id'])+'/attempts/1/jobs?per_page=100')
        p.need(type(jobs.get('total_count')) is int and jobs['total_count']==len(jobs.get('jobs',[]))<=100)
        p.need(not any(j.get('name')=='archive_readonly_timing' and j.get('conclusion')!='skipped' for j in jobs['jobs']))

def main():
    env=os.environ;phase='LANE_GUARD'
    try:
        cv.verify_lane(env)
        p.exact(env['GITHUB_JOB'],'archive_readonly_timing')
        control=ControlPlane(env)
        # Remove all current permit values from the process environment before
        # any archive/helper call. Retain only validated in-memory metadata.
        for key in METADATA_KEYS:env.pop(key,None)
        phase='CONTROL_SNAPSHOT'
        harness.require_authoritative_off(control.snapshot,env,int(time.time()*1000))
        phase='DUPLICATE_GUARD'
        public=b.Public(env['PUBLIC_SOURCE_READ_TOKEN'],src.once)
        unique_readonly_benchmark(env,public)
        # Existing reviewed proof and read-only factory. Reopen only once
        # before archive timing, just as ordinary independent reader setup;
        # no live delivery deadline reset or new permit.
        phase='ARCHIVE_READER'
        genesis,_,pin,reopen=b.read_genesis(env,public,cv,ce,h,old_p,time.time,retain_reader=True)
        g,verify_old=reopen()
        result=harness.measure_archived_stage_fresh_only(genesis=genesis,g=g,pin=pin,
                  verify_old=verify_old,env=env,read_control_plane=control.snapshot)
    except LaneHold as e:
        result=dict(status='HOLD_ARCHIVE_READONLY_TIMING',phase=e.phase,full_chain_65s_proven=False)
    except Exception:
        result=dict(status='HOLD_ARCHIVE_READONLY_TIMING',phase=phase,full_chain_65s_proven=False)
    print(json.dumps(result,sort_keys=True,separators=(',',':')),flush=True)
    return 0 if result.get('status')=='ARCHIVED_READ_ONLY_PARTIAL_TIMING' else 2

if __name__=='__main__':raise SystemExit(main())
