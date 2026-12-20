"""Optional owner-only local persistence for an already committed PAPER trace.

Not wired into GitHub Actions: no private destination or credentials configured.
A trusted local caller may use run_private_cycle with its existing PAPER root.
"""
import json
import os
from pathlib import Path
import stat
from uuid import uuid4
from alfa_decision_audit import capture_private

MAX_BYTES=5*1024*1024

def _directory(path,state_root):
    if os.getenv('GITHUB_ACTIONS','').lower()=='true':
        raise ValueError('Private trace local sink is disabled in GitHub Actions')
    p=Path(path)
    if not p.is_absolute() or p.resolve()!=p or not p.is_dir():
        raise ValueError('Use an existing canonical absolute private directory')
    project=Path(__file__).resolve().parent
    root=Path(state_root).resolve()
    if any(p==x or x in p.parents or p in x.parents for x in (project,root)):
        raise ValueError('Private directory must be separate from repository and state')
    if any((x/'.git').exists() for x in (p,*p.parents)):
        raise ValueError('Private directory must not be inside Git')
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    info=os.fstat(fd)
    if info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
        os.close(fd);raise ValueError('Private directory must be owned by caller, mode 0700')
    return fd

def persist_committed_trace(trace,state_root,state,destination):
    """Write once, only with a verified matching committed snapshot. Never log content."""
    from alfa_runtime import STATE, IDENTITY
    now=state.get('updated_ts')
    ident=state.get('alfa_runtime') or {}
    if type(now) is not int or any(ident.get(k)!=v for k,v in IDENTITY.items()):
        raise ValueError('Not a committed ALFA PAPER snapshot')
    root=Path(state_root).resolve()
    current=(root/'current').resolve(strict=True)
    if current.parent!=root/'snapshots' or not current.is_dir():
        raise ValueError('Invalid committed snapshot path')
    committed=json.loads((current/STATE).read_text(encoding='utf-8'))
    if committed!=state or len(trace)!=1 or trace[0].get('asof_ts')!=now:
        raise ValueError('Trace does not match committed snapshot')
    obs=state.get('main_summary',{}).get('decision_audit') or {}
    if obs.get('status')!='OBSERVED'or obs.get('asof_ts')!=now:
        raise ValueError('Incomplete private observation')
    payload=json.dumps({'project':'ALFA','mode':'PAPER','asof_ts':now,'trace':trace[0]},
                       ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
    if len(payload)>MAX_BYTES:raise ValueError('Trace exceeds local size bound')
    fd=_directory(destination,root)
    name=f'alfa-decision-{now}.json';tmp=f'.alfa-{uuid4().hex}.tmp'
    try:
        file_fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
        with os.fdopen(file_fd,'wb') as f:
            f.write(payload);f.flush();os.fsync(f.fileno())
        # No overwrite of any prior observation, even if a second invocation races.
        os.link(tmp,name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
        os.fsync(fd)
        return name
    finally:
        try:os.unlink(tmp,dir_fd=fd)
        except FileNotFoundError:pass
        os.close(fd)

def run_private_cycle(state_root,destination,**kwargs):
    """Trusted local use: return committed state and distinct trace-write status.
    A post-commit sink failure must not be treated as a reason to repeat a cycle.
    """
    from alfa_runtime import run_one
    fd=_directory(destination,state_root);os.close(fd)
    with capture_private() as trace:
        state=run_one(Path(state_root),**kwargs)
    try:
        persist_committed_trace(trace,state_root,state,destination)
    except (OSError,ValueError,TypeError):
        return state,'COMMITTED_PRIVATE_TRACE_FAILED'
    return state,'COMMITTED_PRIVATE_TRACE_SAVED'
