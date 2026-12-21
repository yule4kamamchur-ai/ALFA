"""Default-off, three-cycle private GitHub pilot. No private bytes in public Git.
The source workflow calls prepare -> exactly one primary cycle -> public
persist -> deliver. Transport credential exists only in prepare/deliver steps.
"""
from __future__ import annotations
import base64
import contextlib
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError

from alfa_target10_shadow import (_validate, capture_feed, advance_ledger, archive_count,
    rotate_receipts, decode_archive, bind_receipt)

DEST='yule4kamamchur-ai/ALFA-SHADOW-LOG'
DEST_ID=1505167913
BRANCH='target10-abc-v1'
LEAF='target10/checkpoint.json'
PROOF='target10/permission-proof.json'
PROOF_BYTES=b'{"scope":"ALFA_TARGET10_PRIVATE_TRANSPORT_V1","synthetic":true}'
SOURCE='yule4kamamchur-ai/ALFA'
PILOT_LIMIT=3
MAX_PACK=750_000
MAX_RAW=32*1024*1024
VERSION='ALFA_TARGET10_PRIVATE_TRANSPORT_V1'

def encode(v):
    return json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False).encode()

def pack(ledger,source):
    _validate(ledger)
    if ledger['last_ts'] is None:
        if source is not None:raise ValueError('Initial binding')
    elif not isinstance(source,dict) or source.get('asof_ts')!=ledger['last_ts'] or not re.fullmatch('[0-9a-f]{40}',str(source.get('public_commit'))) or type(source.get('run_id')) is not int:
        raise ValueError('Source binding')
    if ledger['receipts'] and ledger['receipts'][-1].get('source') is not None and ledger['receipts'][-1]['source']!=source:
        raise ValueError('Receipt and checkpoint source mismatch')
    raw=encode(ledger)
    if len(raw)>MAX_RAW:raise ValueError('Ledger size')
    result=encode(dict(version=VERSION,source=source,sha256=hashlib.sha256(raw).hexdigest(),
                       ledger_gzip_b64=base64.b64encode(gzip.compress(raw,mtime=0)).decode()))
    if len(result)>MAX_PACK:raise ValueError('Pilot capacity')
    return result

def unpack(blob):
    try:
        if not 0<len(blob)<=MAX_PACK:raise ValueError('Pack size')
        v=json.loads(blob)
        if set(v)!={'version','source','sha256','ledger_gzip_b64'} or v['version']!=VERSION:raise ValueError('Pack shape')
        with gzip.GzipFile(fileobj=io.BytesIO(base64.b64decode(v['ledger_gzip_b64'],validate=True))) as f:raw=f.read(MAX_RAW+1)
        if len(raw)>MAX_RAW or hashlib.sha256(raw).hexdigest()!=v['sha256']:raise ValueError('Pack digest')
        ledger=json.loads(raw)
        pack(ledger,v['source'])  # validate source and ledger, not gzip implementation bytes
        if encode(v)!=blob or encode(ledger)!=raw:raise ValueError('Noncanonical pack')
        return ledger,v['source']
    except (TypeError,KeyError,OSError,ValueError,EOFError) as exc:
        raise ValueError('Invalid private checkpoint') from exc

def assert_destination(api):
    meta=api('GET','/repos/'+DEST)
    if (meta.get('id')!=DEST_ID or meta.get('full_name')!=DEST or meta.get('private') is not True or meta.get('visibility')!='private'):
        raise ValueError('Wrong destination')

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kw):return None

class GitHubSink:
    def __init__(self,token):
        if not token:raise ValueError('Missing scoped credential')
        self.token=token
        self.opener=build_opener(NoRedirect())
    def api(self,method,path,payload=None):
        # Fixed GitHub API host, fixed paths supplied only by methods below.
        req=Request('https://api.github.com'+path,method=method,
                    data=None if payload is None else encode(payload),
                    headers={'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json',
                             'Content-Type':'application/json','User-Agent':'ALFA-private-ABC-pilot',
                             'X-GitHub-Api-Version':'2022-11-28'})
        with self.opener.open(req,timeout=8) as r:
            data=r.read(2_000_001)
        if len(data)>2_000_000:raise ValueError('API response bound')
        return json.loads(data)
    def check_scope(self):
        assert_destination(self.api)
        # Installation tokens expose only repositories selected for this App.
        # Verify the exact allow-list instead of using the user-token /user/repos API.
        result=self.api('GET','/installation/repositories?per_page=100')
        repos=result.get('repositories') if isinstance(result,dict) else None
        if (not isinstance(repos,list) or result.get('total_count')!=1 or len(repos)!=1
                or repos[0].get('id')!=DEST_ID or repos[0].get('full_name')!=DEST
                or repos[0].get('private') is not True):
            raise ValueError('GitHub App installation repository scope is not isolated')
    def prove_write(self):
        assert_destination(self.api)
        path='/repos/'+DEST+'/contents/'+PROOF
        try:v=self.api('GET',path+'?ref='+BRANCH)
        except HTTPError as exc:
            if exc.code!=404:raise
            self.api('PUT',path,dict(message='ALFA synthetic private permission proof [skip ci]',branch=BRANCH,content=base64.b64encode(PROOF_BYTES).decode()))
            v=self.api('GET',path+'?ref='+BRANCH)
        if v.get('type')!='file' or v.get('path')!=PROOF or base64.b64decode(v.get('content',''))!=PROOF_BYTES:raise ValueError('Permission proof mismatch')
    def read(self,ref=BRANCH):
        assert_destination(self.api)
        if ref!=BRANCH and not re.fullmatch('[0-9a-f]{40}',ref):raise ValueError('Ref')
        v=self.api('GET','/repos/'+DEST+'/contents/'+LEAF+'?ref='+ref)
        if v.get('type')!='file' or v.get('path')!=LEAF or v.get('encoding')!='base64' or type(v.get('size')) is not int or v['size']>MAX_PACK:raise ValueError('Checkpoint metadata')
        blob=base64.b64decode(v['content'])
        sha=hashlib.sha1(b'blob '+str(len(blob)).encode()+b'\0'+blob,usedforsecurity=False).hexdigest()
        if sha!=v.get('sha') or len(blob)!=v['size']:raise ValueError('Blob mismatch')
        unpack(blob)
        return blob,sha
    def write(self,prior,blob):
        assert_destination(self.api)
        v=self.api('PUT','/repos/'+DEST+'/contents/'+LEAF,
                   dict(message='ALFA private A/B/C checkpoint [skip ci]',branch=BRANCH,sha=prior,
                        content=base64.b64encode(blob).decode()))
        commit=v['commit']['sha']
        if not re.fullmatch('[0-9a-f]{40}',commit):raise ValueError('Commit receipt')
        if self.read(commit)[0]!=blob:raise ValueError('Immutable readback mismatch')

    def archive_read(self,ref,commit=BRANCH):
        assert_destination(self.api)
        if not re.fullmatch(r'target10-receipts-[0-9]{12}-[0-9a-f]{64}\.json\.gz',ref['file']):raise ValueError('Archive filename')
        if commit!=BRANCH and not re.fullmatch('[0-9a-f]{40}',commit):raise ValueError('Archive ref')
        path='target10/archive/'+ref['file']
        v=self.api('GET','/repos/'+DEST+'/contents/'+path+'?ref='+commit)
        if v.get('type')!='file' or v.get('path')!=path or v.get('encoding')!='base64' or type(v.get('size')) is not int or v['size']>MAX_PACK:
            raise ValueError('Archive metadata/capacity')
        blob=base64.b64decode(v['content'])
        sha=hashlib.sha1(b'blob '+str(len(blob)).encode()+b'\0'+blob,usedforsecurity=False).hexdigest()
        if sha!=v.get('sha') or len(blob)!=v['size']:raise ValueError('Archive blob mismatch')
        decode_archive(ref,blob)
        return blob
    def archive_write(self,ref,blob):
        assert_destination(self.api)
        if len(blob)>MAX_PACK:raise ValueError('Archive exceeds transport capacity; hold')
        decode_archive(ref,blob)
        try:
            existing=self.archive_read(ref)
            if existing!=blob:raise ValueError('Immutable archive collision')
            return
        except HTTPError as exc:
            if exc.code!=404:raise
        path='target10/archive/'+ref['file']
        try:
            v=self.api('PUT','/repos/'+DEST+'/contents/'+path,
                       dict(message='ALFA immutable private receipt batch [skip ci]',branch=BRANCH,
                            content=base64.b64encode(blob).decode()))
        except (OSError,HTTPError,ValueError):
            if self.archive_read(ref)==blob:return
            raise
        commit=v['commit']['sha']
        if not re.fullmatch('[0-9a-f]{40}',commit) or self.archive_read(ref,commit)!=blob:
            raise ValueError('Immutable archive readback mismatch')

class MemorySink:
    """Offline transport fixture only."""
    def __init__(self):self.writes=0;self.archives={}
    def seed(self,blob):self.blob=blob
    def read(self):return self.blob,hashlib.sha256(self.blob).hexdigest()
    def write(self,prior,blob):
        if self.read()[1]!=prior:raise ValueError('CAS')
        self.blob=blob;self.writes+=1
    def archive_read(self,ref):
        blob=self.archives[ref['file']]
        decode_archive(ref,blob)
        return blob
    def archive_write(self,ref,blob):
        decode_archive(ref,blob)
        if self.archives.setdefault(ref['file'],blob)!=blob:raise ValueError('Immutable archive collision')

def deliver(sink,prior,blob,archives=None):
    new,source=unpack(blob)
    current,sha=sink.read()
    if current==blob:
        for ref in new.get('archives',[])[-1:]:sink.archive_read(ref)
        return 'ALREADY_SAVED_READBACK'
    if sha!=prior:raise ValueError('Concurrent or wrong checkpoint')
    old,old_source=unpack(current)
    old_refs=old.get('archives',[]);new_refs=new.get('archives',[])
    if (archive_count(old)>=PILOT_LIMIT or archive_count(new)!=archive_count(old)+1
            or new_refs[:len(old_refs)]!=old_refs or new['last_ts'] is None
            or (old['last_ts'] is not None and new['last_ts']<=old['last_ts'])):
        raise ValueError('Invalid successor')
    # Old hot receipts may have rotated into a new immutable archive. Validate
    # their exact prefix before any write. Never rewrite older archive refs.
    added=new_refs[len(old_refs):]
    archives=archives or {}
    if set(archives)!=set(ref['file'] for ref in added):raise ValueError('Archive batch set mismatch')
    moved=[]
    for ref in added:
        data=archives[ref['file']]
        if len(data)>MAX_PACK:raise ValueError('Archive exceeds transport capacity; hold')
        moved.extend(decode_archive(ref,data)['receipts'])
    receipts=moved+new['receipts']
    if len(receipts)!=len(old['receipts'])+1 or receipts[:-1]!=old['receipts']:
        raise ValueError('Prior private receipts altered')
    if receipts[-1].get('source')!=source or not isinstance(source,dict):
        raise ValueError('Receipt source mismatch or missing binding')
    if old_source is not None and old_source['public_commit']!=source.get('public_parent'):
        raise ValueError('Public source gap')
    for ref in added:
        sink.archive_write(ref,archives[ref['file']])
        if sink.archive_read(ref)!=archives[ref['file']]:raise ValueError('Archive readback mismatch')
    try:sink.write(prior,blob)
    except (OSError,HTTPError,ValueError):
        # Ambiguous acknowledgment: never issue a second PUT blindly.
        if sink.read()[0]==blob:return 'ALREADY_SAVED_READBACK'
        raise
    if sink.read()[0]!=blob:raise ValueError('Readback mismatch')
    return 'SAVED_READBACK'

def scope():
    if not all(os.getenv(k)==v for k,v in {'GITHUB_ACTIONS':'true','GITHUB_REPOSITORY':SOURCE,
        'GITHUB_REPOSITORY_ID':'1503999681','GITHUB_REF':'refs/heads/main',
        'GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_RUN_ATTEMPT':'1',
        'GITHUB_WORKFLOW_REF':SOURCE+'/.github/workflows/alfa-paper.yml@refs/heads/main'}.items()):
        raise ValueError('Not ordinary ALFA main')
    if not re.fullmatch('[1-9][0-9]*',os.getenv('GITHUB_RUN_ID','')):raise ValueError('Run')
    temp=Path(os.environ['RUNNER_TEMP']).resolve(strict=True)
    return temp/'alfa-target10-private',temp/'alfa-private'/'.alfa-state',temp/'alfa-transport'

def save(path,data):
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())

def prepare():
    root,_,_=scope()
    root.mkdir(mode=0o700)
    sink=GitHubSink(os.environ.get('ALFA_SHADOW_SINK_TOKEN'))
    sink.check_scope()
    raw,sha=sink.read()
    ledger,_=unpack(raw)
    if archive_count(ledger)>=PILOT_LIMIT:
        print('SHADOW_PILOT_LIMIT_REACHED');return
    for ref in ledger.get('archives',[])[-1:]:sink.archive_read(ref)
    sink.prove_write()
    save(root/'prior',raw);save(root/'sha',sha.encode())
    print('SHADOW_PRIVATE_RESTORE_VERIFIED')

def scan():
    # Credentials MUST NOT be inherited by this step.
    if os.getenv('ALFA_SHADOW_SINK_TOKEN'):raise ValueError('Credential in scanner environment')
    root,state_root,_=scope()
    from alfa_runtime import run_one
    active=(root/'prior').is_file() and (root/'sha').is_file()
    if not active:
        state=run_one(state_root);print('PRIMARY_COMMITTED_SHADOW_OFF');return
    with capture_feed() as feed:
        state=run_one(state_root)
    try:
        ledger,_=unpack((root/'prior').read_bytes())
        # Private scanner diagnostics must not reach the public workflow log.
        with open(os.devnull,'w') as null,contextlib.redirect_stdout(null),contextlib.redirect_stderr(null):
            advance_ledger(ledger,feed,state['updated_ts'])
        _validate(ledger)
        save(root/'staged',encode(ledger))
        print('PRIMARY_COMMITTED_SHADOW_STAGED')
    except Exception:
        print('PRIMARY_COMMITTED_SHADOW_STAGE_FAILED')

def publish():
    root,state_root,git_root=scope()
    if not (root/'staged').is_file():
        print('SHADOW_NO_STAGE');return
    # Existing primary persist step must already have finished successfully.
    # Bind the private successor to its exact public Git tree and state bytes.
    head=subprocess.check_output(['git','-C',str(git_root),'rev-parse','HEAD'],text=True).strip()
    remote=subprocess.check_output(['git','-C',str(git_root),'ls-remote','--exit-code','--refs','https://github.com/'+SOURCE+'.git','refs/heads/alfa-runtime'],text=True,timeout=10,stderr=subprocess.DEVNULL).strip()
    if remote!=head+'\trefs/heads/alfa-runtime':raise ValueError('Public remote ref mismatch')
    local=(state_root/'current'/'multi_scanner_state.json').read_bytes()
    published=subprocess.check_output(['git','-C',str(git_root),'show',head+':state/multi_scanner_state.json'])
    if local!=published:raise ValueError('Primary tree mismatch')
    state=json.loads(local);ts=state['updated_ts'];health=state.get('health') or {}
    if (state.get('main_status')!='OK' or health.get('source')!='GITHUB_ACTIONS' or health.get('run_id')!=os.environ['GITHUB_RUN_ID'] or health.get('run_attempt')!='1'
        or (state.get('alfa_runtime') or {}).get('instance')!='87ce9395a35a493788c238a09162ebd1'):
        raise ValueError('Primary identity or run mismatch')
    ledger=json.loads((root/'staged').read_bytes())
    previous,_source=unpack((root/'prior').read_bytes())
    parent=subprocess.check_output(['git','-C',str(git_root),'rev-parse','HEAD^'],text=True).strip()
    if _source is not None and _source['public_commit']!=parent:raise ValueError('Nonconsecutive primary persist; hold pilot')
    source=dict(asof_ts=ts,public_commit=head,public_parent=parent,run_id=int(os.environ['GITHUB_RUN_ID']))
    bind_receipt(ledger,source)
    archives={}
    rotate_receipts(ledger,lambda ref,blob:archives.setdefault(ref['file'],blob))
    raw=pack(ledger,source)
    sink=GitHubSink(os.environ.get('ALFA_SHADOW_SINK_TOKEN'))
    sink.check_scope()
    note=deliver(sink,(root/'sha').read_text(),raw,archives)
    print('SHADOW_'+note)

if __name__=='__main__':
    os.umask(0o077)
    try:
        {'prepare':prepare,'scan':scan,'publish':publish}[sys.argv[1]]()
    except Exception:
        print('ALFA_SHADOW_TRANSPORT_HOLD',file=sys.stderr)
        raise SystemExit(2)
