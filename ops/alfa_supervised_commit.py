"""0012 exact Git generation writer: production cutover is not authorized.

The actual writer and two-ref CAS are exercised against disposable local Git
repositories only. They create complete runtime children, append immutable
native closure records, and update runtime/lease in one forward-only atomic
push. Existing production scheduler, restore, branches and credentials are
untouched. A future production constructor must be approved after actual
protected-ref/old-workflow drain/controller authority proof -- not an env flag.
"""
from __future__ import annotations
from dataclasses import asdict
from contextvars import ContextVar
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from alfa_supervision_lease import Fence, Heads, Hold, Lease, Owner
from ops import alfa_state_branch as ordinary
from ops import alfa_supervised_state as micro
from mexc_dashboard_events_v1717 import event_index

CONTROL='supervision-control.json'
LEASE_FILE='lease.json'
RUNTIME_REF='refs/heads/alfa-runtime'
LEASE_REF='refs/heads/alfa-supervision-lease'
VERSION='ALFA_FENCED_GENERATION_V1'
_DISPOSABLE_AUTH=object()
_IO_BUDGET=ContextVar('ALFA_DISPOSABLE_GIT_IO_BUDGET',default=None)
HEX40=re.compile(r'[a-f0-9]{40}\Z')
HEX64=re.compile(r'[a-f0-9]{64}\Z')


def _need(ok,reason):
    if not ok:raise Hold(reason)


def _json_bytes(value):
    # Exact same compact ALFA state/outbox JSON encoding.
    return json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()


def _digest(value):
    return sha256(_json_bytes(value)).hexdigest()


def _obj(raw):
    obj=json.loads(raw)
    _need(type(obj) is dict,'GIT_JSON_OBJECT_REQUIRED')
    return obj


def _parent(raw):
    lines=raw.decode('ascii').split()
    _need(len(lines)==2 and all(HEX40.fullmatch(s) for s in lines),'DIRECT_PARENT_REQUIRED')
    return lines[1]


class GitObjects:
    """Local disposable Git transport; no arbitrary network remote."""
    @classmethod
    def fixture_only(cls,repo,remote,root):
        return cls(repo,remote,root,_authority=_DISPOSABLE_AUTH)

    def __init__(self,repo,remote,root=None,*,_authority=None):
        _need(_authority is _DISPOSABLE_AUTH and root is not None,'DISPOSABLE_FACTORY_REQUIRED')
        self.fixture_root=Path(root).resolve()
        self.repo=Path(repo).resolve();self.remote=Path(remote).resolve()
        _need(self.fixture_root.name.startswith('alfa-disposable-git-') and self.fixture_root.is_dir()
            and not Path(root).is_symlink() and self.repo==self.fixture_root/'transport'
            and self.remote==self.fixture_root/'remote.git','DISPOSABLE_ROOT_SCOPE')
        _need(not Path(repo).is_symlink() and not Path(remote).is_symlink(),'DISPOSABLE_SYMLINK')
        _need(self.repo.is_dir() and self.remote.is_dir() and self.repo!=self.remote,'DISPOSABLE_GIT_REQUIRED')
        _need((self.remote/'HEAD').is_file() and (self.remote/'objects').is_dir(),'DISPOSABLE_BARE_REQUIRED')
        self.env={k:v for k,v in os.environ.items() if not k.startswith(('GIT_','GH_')) and k not in ('GITHUB_TOKEN','GITHUB_PAT')}
        self.env.update(GIT_AUTHOR_NAME='ALFA disposable supervision fixture',GIT_AUTHOR_EMAIL='fixture@example.invalid',
            GIT_COMMITTER_NAME='ALFA disposable supervision fixture',GIT_COMMITTER_EMAIL='fixture@example.invalid',
            GIT_TERMINAL_PROMPT='0',GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull,LC_ALL='C')
        self._assert_scope()

    def _assert_scope(self):
        _need(self.fixture_root.is_dir() and not self.fixture_root.is_symlink()
            and self.repo.is_dir() and not self.repo.is_symlink() and self.remote.is_dir() and not self.remote.is_symlink()
            and self.repo.resolve()==self.fixture_root/'transport' and self.remote.resolve()==self.fixture_root/'remote.git',
            'DISPOSABLE_ROOT_MOVED')
        for flags in (('--all',),('--push','--all')):
            _need(self._raw('remote','get-url',*flags,'origin').decode().splitlines()==[str(self.remote)],
                'REMOTE_SCOPE_MISMATCH')
        # Disposable fixtures never use URL rewriting, alternate object pools or hooks.
        _need(not (self.repo/'.git'/'objects'/'info'/'alternates').exists()
            and not (self.remote/'objects'/'info'/'alternates').exists(),'GIT_ALTERNATES_FORBIDDEN')
        hidden=self._raw('config','--local','--get-regexp',r'^(url\.|core\.hooks[Pp]ath|include[Ii]f\.|include\.)',ok=False)
        _need(hidden.returncode==1,'GIT_REWRITE_OR_INCLUDE_FORBIDDEN')

    def git(self,*args,input=None,env=None,ok=True):
        self._assert_scope()
        return self._raw(*args,input=input,env=env,ok=ok)

    def _raw(self,*args,input=None,env=None,ok=True):
        budget=_IO_BUDGET.get()
        timeout=20.0 if budget is None else min(20.0,budget()/1000.0)
        _need(timeout>0,'GIT_IO_DEADLINE_EXPIRED')
        try:
            p=subprocess.run(['git','-C',str(self.repo),*args],input=input,stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,env={**self.env,**(env or {})},timeout=timeout)
        except subprocess.TimeoutExpired as exc:raise Hold('GIT_IO_DEADLINE_AMBIGUOUS') from exc
        if ok:
            _need(p.returncode==0,'GIT_OPERATION_FAILED_'+args[0].upper().replace('-','_'))
            return p.stdout
        return p

    def refs(self):
        raw=self.git('ls-remote','--refs','origin',RUNTIME_REF,LEASE_REF).decode('ascii')
        rows={}
        for line in raw.splitlines():
            parts=line.split()
            _need(len(parts)==2 and HEX40.fullmatch(parts[0]) and parts[1] in (RUNTIME_REF,LEASE_REF)
                and parts[1] not in rows,'BAD_EXACT_REF_READ')
            rows[parts[1]]=parts[0]
        return rows

    def fetch_exact(self,sha):
        _need(isinstance(sha,str) and HEX40.fullmatch(sha),'INVALID_GIT_SHA')
        if self.git('cat-file','-e',sha+'^{commit}',ok=False).returncode:
            self.git('fetch','--quiet','--no-tags','origin',sha)
        _need(self.git('cat-file','-e',sha+'^{commit}',ok=False).returncode==0,'EXACT_GIT_OBJECT_MISSING')

    def parent(self,sha):
        return _parent(self.git('rev-list','--parents','-n','1',sha))

    def paths(self,sha):
        out={}
        for row in self.git('ls-tree','-r','-z','-l',sha).split(b'\0'):
            if not row:continue
            fields,name=row.split(b'\t',1);mode,typ,oid,size=fields.split()
            path=name.decode('ascii');n=int(size)
            _need(mode==b'100644' and typ==b'blob' and 0<n<=ordinary.FILE_LIMIT and path not in out,
                  'GIT_TREE_UNEXPECTED_ENTRY')
            out[path]=(oid.decode('ascii'),n)
        _need(sum(v[1] for v in out.values())<=ordinary.TOTAL_LIMIT,'GIT_TREE_SIZE_LIMIT')
        return out

    def read(self,sha,path):
        _need(path==CONTROL or path==LEASE_FILE or ordinary.allowed(path),'GIT_PATH_NOT_ALLOWED')
        raw=self.git('show',sha+':'+path)
        _need(0<len(raw)<=ordinary.FILE_LIMIT,'GIT_BLOB_SIZE_LIMIT')
        return raw

    def commit(self,parent,updates,message,*,lease=False):
        self.fetch_exact(parent)
        old=self.paths(parent)
        if lease:
            _need(set(updates)=={LEASE_FILE},'LEASE_TREE_SCOPE')
        else:
            _need(all(k==CONTROL or ordinary.allowed(k) for k in updates),'RUNTIME_PATH_SCOPE')
        with TemporaryDirectory(prefix='alfa-index-') as d:
            env={'GIT_INDEX_FILE':str(Path(d)/'index')}
            if lease:self.git('read-tree','--empty',env=env)
            else:self.git('read-tree',parent,env=env)
            for path,payload in sorted(updates.items()):
                _need(type(payload) is bytes and 0<len(payload)<=ordinary.FILE_LIMIT,'BAD_GIT_UPDATE')
                blob=self.git('hash-object','-w','--stdin',input=payload).decode().strip()
                _need(HEX40.fullmatch(blob),'BAD_GIT_BLOB')
                self.git('update-index','--add','--cacheinfo','100644,'+blob+','+path,env=env)
            tree=self.git('write-tree',env=env).decode().strip()
            _need(HEX40.fullmatch(tree),'BAD_GIT_TREE')
            sha=self.git('commit-tree',tree,'-p',parent,input=(message+' [skip ci]\n').encode()).decode().strip()
        _need(HEX40.fullmatch(sha) and self.parent(sha)==parent,'GIT_CHILD_PARENT_CHANGED')
        return sha

    def atomic_push(self,runtime,lease):
        _need(all(isinstance(x,str) and HEX40.fullmatch(x) for x in (runtime,lease)),'INVALID_ATOMIC_REFS')
        p=self.git('push','--atomic','origin',runtime+':'+RUNTIME_REF,lease+':'+LEASE_REF,ok=False)
        # Any error may have been a transport loss after provider acceptance.
        # No retry, force, rebase or blind success from an ambiguous result.
        _need(p.returncode==0,'ATOMIC_PUSH_REJECTED_OR_AMBIGUOUS_NO_RETRY')


def _control(control):
    _need(type(control) is dict and set(control)=={'version','scope','legacy_runtime_sha','epoch','approved_build'}
        and control['version']==VERSION and control['scope']=='DISPOSABLE_LOCAL_FIXTURE'
        and all(isinstance(control.get(k),str) and HEX40.fullmatch(control[k]) for k in ('legacy_runtime_sha','approved_build'))
        and isinstance(control.get('epoch'),str) and HEX64.fullmatch(control['epoch']),'CUTOVER_AUTHORITY_UNAVAILABLE')
    return control


def _marker(control,kind,prior,transition_id,state,memory,events):
    return {'control':_control(control),'transition':{'kind':kind,'prior_runtime_sha':prior,'id':transition_id,
        'state_sha256':_digest(state),'memory_sha256':_digest(memory),'events_sha256':_digest(events)}}


def _read_manifest(git,sha,expected_control):
    paths=git.paths(sha)
    _need(CONTROL in paths and all(k==CONTROL or ordinary.allowed(k) for k in paths),'SUPERVISED_TREE_SCOPE')
    _need({'identity.json',*('state/'+n for n in ordinary.NAMES)}<=set(paths),'SUPERVISED_TREE_INCOMPLETE')
    mark=_obj(git.read(sha,CONTROL));_need(set(mark)=={'control','transition'} and mark['control']==_control(expected_control),'CUTOVER_MARKER_CHANGED')
    tr=mark['transition']
    _need(type(tr) is dict and set(tr)=={'kind','prior_runtime_sha','id','state_sha256','memory_sha256','events_sha256'}
        and tr.get('kind') in ('CUTOVER','MICRO','FULL')
        and all(type(tr.get(k)) is str and HEX64.fullmatch(tr[k]) for k in ('id','state_sha256','memory_sha256','events_sha256'))
        and tr.get('prior_runtime_sha')==git.parent(sha),'GENERATION_PARENT_OR_MARKER_INVALID')
    return mark,paths


def _raw_snapshot(git,sha):
    identity=_obj(git.read(sha,'identity.json'))
    state,memory,events=(_obj(git.read(sha,'state/'+n)) for n in ordinary.NAMES)
    _need((identity.get('project'),identity.get('mode'),identity.get('schema'))==ordinary.IDENTITY
        and ordinary.INSTANCE.fullmatch(str(identity.get('instance'))) and state.get('alfa_runtime')==identity,
        'SUPERVISION_WRONG_INSTANCE')
    _need(state.get('main_status')=='OK' and state.get('main_summary',{}).get('mode')=='PAPER_SEPARATE_ACCOUNT'
        and state['main_summary'].get('initial_deposit')==100 and state.get('manual_control',{}).get('mode')=='DISABLED',
        'SUPERVISION_WRONG_PAPER_STATE')
    return state,memory,events


def _archive_matches(git,paths,archive_dir):
    archive=Path(archive_dir)
    _need(not archive.is_symlink() and archive.is_dir(),'ARCHIVE_DIRECTORY_REQUIRED')
    expected={k.removeprefix('state/research_archive/'):oid for k,(oid,_) in paths.items() if k.startswith('state/research_archive/')}
    entries=list(archive.iterdir())
    _need(all(x.is_file() and not x.is_symlink() and ordinary.CHUNK.fullmatch(x.name) for x in entries)
        and {x.name for x in entries}==set(expected),'ARCHIVE_SCOPE_CHANGED')
    for x in entries:
        _need(git.git('hash-object','--',str(x.resolve())).decode().strip()==expected[x.name],'ARCHIVE_BLOB_CHANGED')


def _restore(git,sha,control,archive_dir):
    mark,paths=_read_manifest(git,sha,control)
    state,memory,events=_raw_snapshot(git,sha);tr=mark['transition']
    _need((_digest(state),_digest(memory),_digest(events))==(tr['state_sha256'],tr['memory_sha256'],tr['events_sha256']),
          'GENERATION_CONTENT_HASH_MISMATCH')
    _archive_matches(git,paths,archive_dir)
    parent=tr['prior_runtime_sha'];git.fetch_exact(parent)
    if tr['kind']=='CUTOVER':
        before=git.paths(parent)
        _need(parent==control['legacy_runtime_sha'] and tr['id']==_digest({'kind':'CUTOVER','control':control,'prior_runtime_sha':parent})
            and set(paths)==set(before)|{CONTROL} and all(paths[k]==x for k,x in before.items()),'CUTOVER_BARRIER_CHANGED')
    else:
        previous=_obj(git.read(parent,CONTROL))
        _need(previous.get('control')==control,'GENERATION_EPOCH_CHANGED')
    if tr['kind']=='MICRO':
        _need(state.get(micro.KEY,{}).get('id')==tr['id'] and state[micro.KEY].get('prior_runtime_sha')==tr['prior_runtime_sha'],
              'MICRO_TRANSITION_UNBOUND')
        ps,pm,_=_raw_snapshot(git,parent);stamp=state[micro.KEY];old_stamp=ps.get(micro.KEY) or {}
        _need(stamp.get('prior_book_sha256')==micro._digest(micro._book(pm))
            and stamp.get('parent_id')==old_stamp.get('id') and stamp.get('sequence')==old_stamp.get('sequence',0)+1,
            'MICRO_PARENT_PROOF_CHANGED')
        micro.validate_supervision_snapshot(state,memory,events,archive_dir)
        closes={x['closure_event_id'] for x in state[micro.KEY]['changes'] if x['kind']=='CLOSE'}
        _need(not _closure_updates(git,sha,micro._book(memory),paths,only_ids=closes),'MICRO_CLOSURE_OUTBOX_MISSING')
    else:
        _need(state.get(micro.KEY) is None and memory.get(micro.KEY) is None and micro._book(memory).get(micro.KEY) is None,'FULL_MARKER_NOT_CLEARED')
        micro.validate_supervision_snapshot(state,memory,events,archive_dir)
        if tr['kind']=='FULL':
            from ops.alfa_ledger_guard import validate_transition
            import mexc_profit_v168 as p
            ps,pm,pe=_raw_snapshot(git,parent)
            before=git.paths(parent)
            archive_prefix='state/research_archive/'
            closure_prefix='closure_events/'
            _need(all(paths.get(k)==v for k,v in before.items() if k.startswith((archive_prefix,closure_prefix))),
                'FULL_IMMUTABLE_PREFIX_CHANGED')
            new_archive={k:sha256(git.read(sha,k)).hexdigest() for k in sorted(paths)
                if k.startswith(archive_prefix) and k not in before}
            expected=_digest({'kind':'FULL','prior_runtime_sha':parent,'state_sha256':_digest(state),
                'memory_sha256':_digest(memory),'events_sha256':_digest(events),'new_archive_sha256':new_archive})
            _need(expected==tr['id'],'FULL_TRANSITION_HASH_CHANGED')
            # Restore the exact parent archive view, not the child's appended files.
            with TemporaryDirectory(prefix='alfa-parent-archive-') as d:
                for k in before:
                    if k.startswith(archive_prefix):
                        (Path(d)/k.removeprefix(archive_prefix)).write_bytes(git.read(parent,k))
                vs,vm=micro.prior_for_full_validation(ps,pm,pe,archive_dir=d,next_full_ts=state['updated_ts'],
                    verify_prior_transition=lambda st:previous['transition']['id']==st['id'])
                validate_transition(vs,vm,state,memory,archive_dir=archive_dir)
            prior_ids={_closure_event_id(r) for r in p.rows(micro._book(pm),'_history')}
            added={_closure_event_id(r) for r in p.rows(micro._book(memory),'_history')}-prior_ids
            _need(len(added)==state['main_summary']['trades']-ps['main_summary']['trades']
                and len([k for k in paths if k.startswith(closure_prefix) and k not in before])==len(added)
                and not _closure_updates(git,sha,micro._book(memory),paths,only_ids=added),'FULL_CLOSURE_PREFIX_CHANGED')
    return state,memory,events,mark,paths


def _lease_value(lease):
    lease.validate()
    return asdict(lease)


def _load_lease(raw):
    d=_obj(raw)
    _need(set(d)=={'generation','runtime_sha','owner','nonce','issued_ms','expires_ms','last_transition_id','owner_high_water'},'LEASE_SCHEMA')
    owner=Owner(**d['owner']) if d['owner'] is not None else None
    obj=Lease(**{**d,'owner':owner});obj.validate();return obj


class GitSupervisionBackend:
    """Actual forward-only atomic two-ref backend on a disposable local remote.

    Production activation is deliberately unavailable until separately verified
    provider rules and disabled/drained old controller authority are supplied.
    The implementation never invokes prod Git refs or a public remote.
    """
    def __init__(self,git,control):
        _need(type(git) is GitObjects,'DISPOSABLE_BACKEND_REQUIRED')
        self.git=git;self.control=_control(control)

    @classmethod
    def cutover_fixture(cls,git,control,archive_dir):
        backend=cls(git,control)
        refs=git.refs()
        prior=control['legacy_runtime_sha']
        _need(refs=={RUNTIME_REF:prior},'CUTOVER_REF_NOT_PRISTINE')
        git.fetch_exact(prior);ordinary.verify_tree(git.repo,prior)
        state,memory,events=_raw_snapshot(git,prior)
        micro.validate_supervision_snapshot(state,memory,events,archive_dir)
        prior_paths=git.paths(prior)
        _archive_matches(git,prior_paths,archive_dir)
        _need(not _closure_updates(git,prior,micro._book(memory),prior_paths),'CUTOVER_CLOSURE_OUTBOX_INCOMPLETE')
        transition=_digest({'kind':'CUTOVER','control':control,'prior_runtime_sha':prior})
        marker=_marker(control,'CUTOVER',prior,transition,state,memory,events)
        # Same old state bytes/tree plus exactly one barrier file. Historical
        # restore's allowed() rejects this file before any native scan.
        runtime=git.commit(prior,{CONTROL:_json_bytes(marker)},'ALFA supervision cutover fixture')
        before=git.paths(prior);after=git.paths(runtime)
        _need(set(after)==set(before)|{CONTROL} and all(after[k]==v for k,v in before.items()),'CUTOVER_TREE_NOT_PRESERVED')
        lease=Lease(0,runtime,last_transition_id=transition)
        lease_sha=git.commit(prior,{LEASE_FILE:_json_bytes(_lease_value(lease))},'ALFA supervision lease genesis fixture',lease=True)
        git.atomic_push(runtime,lease_sha)
        heads=backend.read()
        _need(heads==Heads(lease_sha,runtime,lease),'CUTOVER_READBACK_MISMATCH')
        return backend,heads

    def read(self):
        refs=self.git.refs();_need(set(refs)=={RUNTIME_REF,LEASE_REF},'FENCED_REFS_MISSING')
        runtime,lease_sha=refs[RUNTIME_REF],refs[LEASE_REF]
        self.git.fetch_exact(runtime);self.git.fetch_exact(lease_sha)
        _need(set(self.git.paths(lease_sha))=={LEASE_FILE},'LEASE_TREE_SCOPE')
        lease=_load_lease(self.git.read(lease_sha,LEASE_FILE))
        heads=Heads(lease_sha,runtime,lease);heads.validate()
        marker,_=_read_manifest(self.git,runtime,self.control)
        _need(marker['transition']['id']==lease.last_transition_id,'LEASE_TRANSITION_UNBOUND')
        return heads

    def read_owned(self,io_budget):
        token=_IO_BUDGET.set(io_budget)
        try:return self.read()
        finally:_IO_BUDGET.reset(token)

    def cas_owned(self,expected,next_lease,new_runtime_sha,io_budget,reserve_ms,*,before_atomic=None):
        token=_IO_BUDGET.set(io_budget)
        try:
            _need(io_budget()>reserve_ms,'FENCE_CAS_IO_BUDGET')
            def preflight():
                _need(io_budget()>reserve_ms,'FENCE_PRE_ATOMIC_IO_BUDGET')
                if before_atomic is not None:before_atomic()
            return self.cas(expected,next_lease,new_runtime_sha,before_atomic=preflight)
        finally:_IO_BUDGET.reset(token)

    def cas(self,expected,next_lease,new_runtime_sha,*,before_atomic=None):
        expected.validate();next_lease.validate()
        if next_lease.owner is not None:
            _need(next_lease.owner.attempt==1 and next_lease.owner.build_sha==self.control['approved_build'],'OWNER_BUILD_OR_ATTEMPT_MISMATCH')
        _need(next_lease.generation==expected.lease.generation+1 and next_lease.runtime_sha==new_runtime_sha,
              'LEASE_GENERATION_MISMATCH')
        old=expected.lease
        if next_lease.owner==old.owner:
            _need(next_lease.owner_high_water==old.owner_high_water and next_lease.nonce==old.nonce,
                'LEASE_OWNER_REWRITTEN')
            same_clock=(next_lease.issued_ms,next_lease.expires_ms)==(old.issued_ms,old.expires_ms)
            renewal=(old.owner is not None and new_runtime_sha==expected.runtime_sha and
                next_lease.last_transition_id==old.last_transition_id and
                old.issued_ms<next_lease.issued_ms<old.expires_ms and next_lease.expires_ms>old.expires_ms)
            _need(same_clock or renewal,'LEASE_OWNER_REWRITTEN')
        elif next_lease.owner is None:
            _need(old.owner is not None and next_lease.owner_high_water==old.owner_high_water,'LEASE_RELEASE_HIGH_WATER_CHANGED')
        else:
            _need(next_lease.owner_high_water==next_lease.owner.run_id>old.owner_high_water,'LEASE_STALE_OWNER')
        if self.read()!=expected:return None
        self.git.fetch_exact(new_runtime_sha)
        marker,_=_read_manifest(self.git,new_runtime_sha,self.control)
        _need(marker['transition']['id']==next_lease.last_transition_id,'LEASE_TRANSITION_UNBOUND')
        if new_runtime_sha!=expected.runtime_sha:
            _need(self.git.parent(new_runtime_sha)==expected.runtime_sha,'RUNTIME_NOT_DIRECT_CHILD')
        lease_sha=self.git.commit(expected.lease_sha,{LEASE_FILE:_json_bytes(_lease_value(next_lease))},
            'ALFA fenced supervision lease fixture',lease=True)
        if before_atomic is not None:before_atomic()
        self.git.atomic_push(new_runtime_sha,lease_sha)
        out=self.read();_need(out==Heads(lease_sha,new_runtime_sha,next_lease),'CAS_READBACK_MISMATCH')
        return out

    def recover_archive_owned(self,fence,archive_dir):
        token=_IO_BUDGET.set(fence.remaining_io_ms)
        try:return self._recover_archive_owned(fence,archive_dir)
        finally:_IO_BUDGET.reset(token)

    def _recover_archive_owned(self,fence,archive_dir):
        """Recover exact immutable archive chunks after a lost full-commit ACK."""
        _need(type(fence) is Fence and fence.backend is self and not fence.dead,'WRITER_FENCE_REQUIRED')
        actual=self.read();_need(actual==fence.heads,'RESTORE_FENCE_MOVED')
        archive=Path(archive_dir)
        _need(archive.is_dir() and not archive.is_symlink(),'ARCHIVE_DIRECTORY_REQUIRED')
        paths=self.git.paths(actual.runtime_sha)
        expected={k.removeprefix('state/research_archive/'):k for k in paths if k.startswith('state/research_archive/')}
        have={x.name for x in archive.iterdir()}
        _need(have<=set(expected),'ARCHIVE_UNEXPECTED_LOCAL_FILE')
        for name,path in expected.items():
            target=archive/name
            if name in have:
                _need(target.is_file() and not target.is_symlink() and self.git.git('hash-object','--',str(target.resolve())).decode().strip()==paths[path][0],
                    'ARCHIVE_BLOB_CHANGED')
            else:
                raw=self.git.read(actual.runtime_sha,path)
                _need(self.read()==actual,'RESTORE_FENCE_MOVED')
                # Only fixture-owned archive directory; exclusive creation
                # prevents overwriting evidence from any preceding owner.
                with target.open('xb') as out:out.write(raw)
        _archive_matches(self.git,paths,archive)

    def restore_owned(self,fence,archive_dir):
        token=_IO_BUDGET.set(fence.remaining_io_ms)
        try:return self._restore_owned(fence,archive_dir)
        finally:_IO_BUDGET.reset(token)

    def _restore_owned(self,fence,archive_dir):
        _need(type(fence) is Fence and fence.backend is self and not fence.dead and fence.heads.lease.owner is not None
            and fence.heads.lease.owner.attempt==1 and fence.heads.lease.owner.build_sha==self.control['approved_build'],'WRITER_FENCE_REQUIRED')
        actual=self.read();_need(actual==fence.heads,'RESTORE_FENCE_MOVED')
        return _restore(self.git,actual.runtime_sha,self.control,archive_dir)


def _closure_event_id(row):
    trade_id=row.get('trade_id') or row.get('signal_event_key');closed=row.get('closed_ts')
    _need(type(trade_id) is str and bool(trade_id) and type(closed) is int,'NATIVE_CLOSURE_ID_UNKNOWN')
    return sha256(f'{trade_id}:{closed}'.encode()).hexdigest()


def _closure_updates(git,prior,book,paths,*,only_ids=None):
    # Reuse the ordinary native serializer exactly, but on a staging-only
    # directory so an existing mismatched immutable event cannot be skipped.
    from alfa_runtime import _reconcile_closures
    import mexc_profit_v168 as p
    rows=p.rows(book,'_history')
    if only_ids is not None:
        if not only_ids:return {}
        rows=[row for row in rows if _closure_event_id(row) in only_ids]
        _need(len(rows)==len(only_ids) and {_closure_event_id(r) for r in rows}==only_ids,'CLOSURE_HOT_ROW_MISSING')
    with TemporaryDirectory(prefix='alfa-closure-stage-') as d:
        _reconcile_closures(Path(d),{'closed_history':rows})
        out={}
        for x in sorted((Path(d)/'closure_events').iterdir()):
            _need(ordinary.CLOSE.fullmatch(x.name) and not x.is_symlink() and x.is_file(),'CLOSURE_FILE_INVALID')
            name='closure_events/'+x.name;raw=x.read_bytes()
            if name in paths:_need(git.read(prior,name)==raw,'CLOSURE_IMMUTABLE_CONFLICT')
            else:out[name]=raw
        return out


def commit_microstate(sc,backend,fence,*,rows,receipts,now,archive_dir,reserve_ms):
    _need(type(backend) is GitSupervisionBackend and type(fence) is Fence and fence.backend is backend,'WRITER_FENCE_REQUIRED')
    token=_IO_BUDGET.set(fence.remaining_io_ms)
    try:return _commit_microstate(sc,backend,fence,rows=rows,receipts=receipts,now=now,
        archive_dir=archive_dir,reserve_ms=reserve_ms)
    finally:_IO_BUDGET.reset(token)


def _commit_microstate(sc,backend,fence,*,rows,receipts,now,archive_dir,reserve_ms):
    """Native existing-position reducer, complete atomic state/outbox commit."""
    _need(type(backend) is GitSupervisionBackend and type(fence) is Fence and fence.backend is backend,'WRITER_FENCE_REQUIRED')
    fence.before_fetch(reserve_ms=reserve_ms)
    prior=fence.heads.runtime_sha
    state,memory,events,mark,paths=backend.restore_owned(fence,archive_dir)
    before=micro._book(memory);owned_sha=micro._digest(before)
    def authority(prior_sha,book_sha,snap,actual_rows,actual_receipts,actual_now):
        fence.before_fetch(reserve_ms=reserve_ms)
        return (prior_sha==prior and book_sha==owned_sha and snap==micro.watch.active_snapshot(before)
            and actual_rows==rows and actual_receipts==receipts and actual_now==now and fence.heads.runtime_sha==prior)
    result=micro.prepare_supervision(sc,state,memory,events,prior_runtime_sha=prior,rows=rows,receipts=receipts,
        now=now,archive_dir=archive_dir,verify_fenced_owner=authority,enabled_flag=True)
    if result['status']!='PREPARED':return {'status':result['status']}
    ns,nm,ne,st=(result[k] for k in ('state','memory','events','transition'))
    _need(st['prior_runtime_sha']==prior and st['id']!=fence.heads.lease.last_transition_id,'MICRO_TRANSITION_UNBOUND')
    marker=_marker(backend.control,'MICRO',prior,st['id'],ns,nm,ne)
    updates={CONTROL:_json_bytes(marker),**{'state/'+k:_json_bytes(v) for k,v in zip(ordinary.NAMES,(ns,nm,ne))}}
    close_ids={change['closure_event_id'] for change in st['changes'] if change['kind']=='CLOSE'}
    closure_updates=_closure_updates(backend.git,prior,micro._book(nm),paths,only_ids=close_ids)
    _need(len(closure_updates)==len(close_ids),'MICRO_DUPLICATE_CLOSURE_OUTBOX')
    for change in st['changes']:
        if change['kind']=='CLOSE':
            name='closure_events/'+change['closure_event_id']+'.json'
            _need(name in paths or name in closure_updates,'NATIVE_CLOSURE_OUTBOX_MISSING')
    updates.update(closure_updates)
    candidate=backend.git.commit(prior,updates,'ALFA native supervision microstate fixture')
    def verify(p,c,tid):
        if (p,c,tid)!=(prior,candidate,st['id']):return False
        rs,rm,re,rmark,rpaths=_restore(backend.git,c,backend.control,archive_dir)
        if (rs,rm,re,rmark)!=(ns,nm,ne,marker):return False
        # Every untouched archive, identity and previously committed closure
        # retains exact blob SHA. Only verified append-only closure files added.
        if any(rpaths.get(k)!=v for k,v in paths.items() if k not in updates):return False
        return set(rpaths)==set(paths)|set(updates)
    heads=fence.commit_transition(expected_runtime_sha=prior,new_runtime_sha=candidate,transition_id=st['id'],
        validate_detached_transition=verify,reserve_ms=reserve_ms)
    return {'status':'COMMITTED_NATIVE_MICROSTATE_FIXTURE','runtime_sha':heads.runtime_sha,
        'transition_id':st['id'],'closure_events_added':len(closure_updates)}


def prior_for_full_scan(backend,fence,archive_dir,next_full_ts):
    """Owned authenticated restoration view; ordinary validator unchanged."""
    state,memory,events,marker,_=backend.restore_owned(fence,archive_dir)
    return micro.prior_for_full_validation(state,memory,events,archive_dir=archive_dir,next_full_ts=next_full_ts,
        verify_prior_transition=lambda st:marker['transition']['id']==st['id']==fence.heads.lease.last_transition_id)


def commit_fullstate(backend,fence,*,state,memory,events,prior_archive_dir,archive_dir,reserve_ms):
    _need(type(backend) is GitSupervisionBackend and type(fence) is Fence and fence.backend is backend,'WRITER_FENCE_REQUIRED')
    token=_IO_BUDGET.set(fence.remaining_io_ms)
    try:return _commit_fullstate(backend,fence,state=state,memory=memory,events=events,
        prior_archive_dir=prior_archive_dir,archive_dir=archive_dir,reserve_ms=reserve_ms)
    finally:_IO_BUDGET.reset(token)


def _commit_fullstate(backend,fence,*,state,memory,events,prior_archive_dir,archive_dir,reserve_ms):
    """Commit an already native-generated full successor under the same fence.

    Native scanner receives the raw restored prior; the original ordinary
    transition validator receives only the authenticated actual prior-micro
    view. This method never runs another scanner or requests market data.
    """
    from ops.alfa_ledger_guard import validate_transition
    _need(type(backend) is GitSupervisionBackend and type(fence) is Fence and fence.backend is backend,'WRITER_FENCE_REQUIRED')
    fence.before_fetch(reserve_ms=reserve_ms)
    prior=fence.heads.runtime_sha
    ps,pm,pe,mark,paths=backend.restore_owned(fence,prior_archive_dir)
    _need(state.get('alfa_runtime')==ps.get('alfa_runtime') and state.get(micro.KEY) is None
        and memory.get(micro.KEY) is None and micro._book(memory).get(micro.KEY) is None
        and events==event_index(state),'FULL_SUCCESSOR_IDENTITY_OR_MARKER')
    vs,vm=micro.prior_for_full_validation(ps,pm,pe,archive_dir=prior_archive_dir,next_full_ts=state.get('updated_ts'),
        verify_prior_transition=lambda st:mark['transition']['id']==st['id']==fence.heads.lease.last_transition_id)
    validate_transition(vs,vm,state,memory,archive_dir=archive_dir)
    # Native full-counter +1 must come from the existing guard. Preserve all
    # old archive object bytes; only exact new ordinary archive chunks append.
    updates={}
    archive=Path(archive_dir)
    _need(archive.is_dir() and not archive.is_symlink(),'FULL_ARCHIVE_REQUIRED')
    old={k.removeprefix('state/research_archive/'):oid for k,(oid,_) in paths.items() if k.startswith('state/research_archive/')}
    entries=list(archive.iterdir())
    _need(all(x.is_file() and not x.is_symlink() and ordinary.CHUNK.fullmatch(x.name) for x in entries)
        and set(old)<= {x.name for x in entries},'FULL_ARCHIVE_PREFIX_CHANGED')
    for x in entries:
        if x.name in old:
            _need(backend.git.git('hash-object','--',str(x.resolve())).decode().strip()==old[x.name],'FULL_ARCHIVE_BLOB_CHANGED')
        else:
            _need(0<x.stat().st_size<=ordinary.FILE_LIMIT,'FULL_ARCHIVE_FILE_SIZE')
            updates['state/research_archive/'+x.name]=x.read_bytes()
    full_id=_digest({'kind':'FULL','prior_runtime_sha':prior,'state_sha256':_digest(state),
        'memory_sha256':_digest(memory),'events_sha256':_digest(events),
        'new_archive_sha256':{k:sha256(v).hexdigest() for k,v in sorted(updates.items())}})
    marker=_marker(backend.control,'FULL',prior,full_id,state,memory,events)
    updates.update({CONTROL:_json_bytes(marker),**{'state/'+k:_json_bytes(v) for k,v in zip(ordinary.NAMES,(state,memory,events))}})
    import mexc_profit_v168 as p
    previous_ids={_closure_event_id(r) for r in p.rows(micro._book(pm),'_history')}
    added_ids={_closure_event_id(r) for r in p.rows(micro._book(memory),'_history')}-previous_ids
    _need(len(added_ids)==state['main_summary']['trades']-ps['main_summary']['trades'],'FULL_NEW_CLOSURE_OUTBOX_UNKNOWN')
    closure_updates=_closure_updates(backend.git,prior,micro._book(memory),paths,only_ids=added_ids)
    _need(len(closure_updates)==len(added_ids),'FULL_DUPLICATE_CLOSURE_OUTBOX')
    updates.update(closure_updates)
    candidate=backend.git.commit(prior,updates,'ALFA native full successor fixture')
    def verify(p,c,tid):
        if (p,c,tid)!=(prior,candidate,full_id):return False
        rs,rm,re,rmark,rpaths=_restore(backend.git,c,backend.control,archive_dir)
        if (rs,rm,re,rmark)!=(state,memory,events,marker):return False
        if any(rpaths.get(k)!=v for k,v in paths.items() if k not in updates):return False
        return set(rpaths)==set(paths)|set(updates)
    heads=fence.commit_transition(expected_runtime_sha=prior,new_runtime_sha=candidate,transition_id=full_id,
        validate_detached_transition=verify,reserve_ms=reserve_ms)
    return {'status':'COMMITTED_NATIVE_FULL_SUCCESSOR_FIXTURE','runtime_sha':heads.runtime_sha,'transition_id':full_id,
        'closure_events_added':len(closure_updates)}
