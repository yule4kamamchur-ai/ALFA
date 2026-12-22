"""Append-only distinct cohort under the existing private fence. No mutation of pre-boundary paths."""
import json,re
import github_economic_sink as S,economic_source as e,economic_archive as a,epoch_gate as gate
# Consistency helpers imported by the existing writer must retain identical dataclass identity.
pf=S.pf
class Epoch(S.Private):
 def configure(self,pin):
    self.pin=pin
    self.old=super().immutable(pin['old_private_head'])
    self.original=gate.anchors(self);self.sid=self.original['new_segment_id']
    self.prefix='decision-observation/v1/segments/'+self.sid+'/'
    self.boundpath=self.prefix+'boundary.json'
    return self
 def path(self,k):
    e.ok(bool(re.fullmatch(S.PATH_RE,k)),'HOLD_LOGICAL_PATH')
    return self.prefix+'economic/'+k.removeprefix(a.BASE)
 def allownew(self,k):
    if k==self.boundpath:return True
    base=self.prefix+'economic/'
    return k.startswith(base) and bool(re.fullmatch(S.PATH_RE,a.BASE+k.removeprefix(base)))
 def leaf(self,head,path,*,allow_absent=False):
    if hasattr(self,'prefix') and self.allownew(path):return self._read_checked_leaf(head,path,allow_absent)
    return super().leaf(head,path,allow_absent=allow_absent)
 def set_boundary(self,b):
    gate.verify_boundary(self,b)
    if hasattr(self,'boundary'):e.ok(e.encoded(self.boundary)==e.encoded(b),'HOLD_FOREIGN_BOUNDARY')
    self.boundary=b;self.boundary_digest=e.h(b)
 def immutable(self,oid):
    if oid in self.checkpoints:return self.checkpoints[oid]
    parent,diff=self.commit_info(oid);rows={v['filename']:v for v in diff}
    ctrl,state=self.path(a.CTRL),self.path(a.STATE);first=parent==self.old.head
    e.ok(len(rows)==len(diff) and {ctrl,state}<=rows.keys() and len(rows) in (3,4) and (self.boundpath in rows)==first and
       all(self.allownew(k) and v['status']==('modified' if not first and k in (ctrl,state) else 'added') for k,v in rows.items()),'HOLD_SUCCESSOR_DIFF')
    bo,cb=self.leaf(oid,ctrl);c=json.loads(cb);st=pf.Step(**c['step']);st.validate(self.s)
    leafs=c['files'];e.ok(set(c)=={'v','step','seal','files','segment','namespace','boundary_sha256'} and bo==rows[ctrl]['sha'] and
       c['v']=='ALFA_SUCCESSOR_PRIVATE_FENCE_V1' and c['segment']==self.sid and c['namespace']==self.prefix and
       st.n>=5 and (st.n==5)==first and st.prev==parent and c['seal']==st.seal(self.s) and set(leafs)==rows.keys()-{ctrl} and e.h(leafs)==st.new_data_digest,'HOLD_SUCCESSOR_CONTROL')
    for k,proof in leafs.items():
        bo,raw=self.leaf(oid,k);e.ok(bo==rows[k]['sha'] and proof==[bo,e.digest(raw)],'HOLD_SUCCESSOR_READBACK')
    b=json.loads(self.leaf(oid,self.boundpath)[1]);self.set_boundary(b);e.ok(self.boundary_digest==c['boundary_sha256'],'HOLD_BOUNDARY_MISMATCH')
    ct=a.restore(self.leaf(oid,state)[1],leafs[state][1]);p=ct['prior'];rid=self.path(a.cpath(p['ordinal'],ct['private_journal']['last_record_sha256']))
    e.ok(st.n==4+p['ordinal'] and p['source']==st.source_commit and p['segment']==self.sid and p['source_identity']==st.source_cycle and
       p['last_observation_digest']==st.statement_digest and [k for k in leafs if '/records/' in k]==[rid],'HOLD_SUCCESSOR_CURSOR')
    rr=a.unzip(self.leaf(oid,rid)[1],a.MAX_RECEIPT)
    e.ok(rr['segment']==self.sid and rr['ordinal']==p['ordinal'] and rr['source']['commit']==p['source'] and rr['source']['run']==p['run'] and
       rr['stage_sha256']==st.statement_digest==e.digest(e.encoded(rr['ordinary_native_stage'])),'HOLD_SUCCESSOR_RECORD')
    if first:
        n=b['first_economic'];e.ok((p['source'],p['run'],p['asof_ts'],rr['source']['parent'])==(n['source'],n['run'],n['asof_ms'],n['parent']) and
         st.prev_seal==self.old.record.seal(self.s) and st.old_data_digest==self.old.data_digest,'HOLD_FIRST_SUCCESSOR_RECORD')
    cp=pf.Checkpoint(oid,parent,st.new_data_digest,st);self.payloads[oid]=ct;self.checkpoints[oid]=cp;return cp
 def checked_files(self,files,st):
    first=st.prev==self.old.head
    e.ok(len(files) in (3,4) and self.path(a.CTRL) in files and self.path(a.STATE) in files and (self.boundpath in files)==first and
         all(self.allownew(k) for k in files) and sum(map(len,files.values()))<=13_000_000,'HOLD_SUCCESSOR_MUTATION_SCOPE')
 def send(self,expected,st,files):
    self.checked_files(files,st);e.ok(st is self.fresh and st.prev==expected,'HOLD_SUCCESSOR_PARENT')
    return self._send_approved(expected,st,files)
 def deliver(self,cp,logical,full,frame):
    first=cp.head==self.old.head;self.set_boundary(self.boundary)
    e.ok(self.fresh is None and full['ordinal']+4==cp.record.n+1 and (full['ordinal']==1)==first and full['segment']==self.sid,'HOLD_SUCCESSOR_NEXT')
    changes={self.path(k):v for k,v in logical.items()}
    if first:changes[self.boundpath]=e.encoded(self.boundary)
    for k in changes:
        if first or k!=self.path(a.STATE):e.ok(self.leaf(cp.head,k,allow_absent=True)==(None,None),'HOLD_SUCCESSOR_ALREADY_EXISTS')
    if first:e.ok(self.leaf(cp.head,self.path(a.CTRL),allow_absent=True)==(None,None),'HOLD_SUCCESSOR_ALREADY_EXISTS')
    if full['ordinal']%a.BATCH==0:
        ct=a.restore(logical[a.STATE],e.digest(logical[a.STATE]));desc=ct['private_journal']['archives'][-1]
        def rd(k,oid):
            v=logical[k] if k in logical else self.leaf(cp.head,self.path(k))[1];e.ok(a.git_blob(v)==oid,'HOLD_ARCHIVE_BINDING');return v
        a.reconstruct_archive(desc,self.sid,rd)
    leafs={k:[a.git_blob(v),e.digest(v)] for k,v in changes.items()}
    st=pf.Step(cp.record.n+1,cp.head,cp.record.seal(self.s),full['source_identity'],full['source'],e.digest(frame.sealed_bytes),cp.data_digest,e.h(leafs));st.validate(self.s)
    files={**changes,self.path(a.CTRL):e.encoded(dict(v='ALFA_SUCCESSOR_PRIVATE_FENCE_V1',step=st.__dict__,seal=st.seal(self.s),files=leafs,segment=self.sid,namespace=self.prefix,boundary_sha256=self.boundary_digest))}
    self.checked_files(files,st);self.fresh=st
    return pf.dispatch(self,self.s,st,lambda expected,one:self.send(expected,one,files))
