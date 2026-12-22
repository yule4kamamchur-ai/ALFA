"""Private per-cycle economic storage, append-only receipts; no network/permissions/PAPER.
One regular private record per source, a mutable head holding only compact book state, and one immutable
manifest covering each completed batch of exactly 20 receipts. Old receipts/books never removed.
"""
import base64,copy,gzip,hashlib,io,json,math,re
import economic_source as e
BASE='decision-observation/v1/economic/'
STATE=BASE+'checkpoint.json.gz'
CTRL=BASE+'control.json'
BATCH=20
MAX_RECEIPT=8_000_000;MAX_STATE=8_000_000
def z(obj,limit):
    data=e.encoded(obj);b=gzip.compress(data,compresslevel=5,mtime=0)
    e.ok(0<len(b)<=limit,'HOLD_PRIVATE_CAPACITY');return b
def unzip(b,limit):
    e.ok(type(b) is bytes and 0<len(b)<=limit,'HOLD_COMPRESSED_BOUNDS')
    with gzip.GzipFile(fileobj=io.BytesIO(b)) as f:row=f.read(e.LIMIT+1)
    return e.only_safely(row)
def git_blob(b):return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
def zeros():return {'records':0,'last_record_sha256':None,'archives':[],'hot':[]}
def cpath(n,d):return BASE+'batches/%09d/records/%09d-%s.json.gz'%((n-1)//BATCH,n,d)
def mpath(n,d):return BASE+'batches/%09d/manifest-%s.json.gz'%(n,d)
def compact_abc(abc):
    from alfa_target10_shadow import _validate
    _validate(abc)
    comp={**abc,'receipts':[{'asof_ts':r['asof_ts'],'previous_ts':r['previous_ts']} for r in abc['receipts']]}
    _validate(comp);return comp
def settled_view(before,after,account):
    # The native P&L estimate survives unchanged. Settlement completeness is independent and fail closed.
    import mexc_profit_v168 as p
    b=p.rows(before,'_history');a=p.rows(after,'_history')
    def key(x):
        # One canonical native ID; timestamps identify content that may not be edited, never a replacement key.
        k=x.get('trade_id') or x.get('signal_id');sym=x.get('symbol')
        return (sym,k) if type(k) is str and k and type(sym) is str and sym else None
    def total(book,rows):
        ar=book.get('archived') or {};v=ar.get('trades',0)
        return len(rows)+v if type(v) is int and v>=0 else None
    bk=list(map(key,b));ak=list(map(key,a));old={key(x):x for x in b};new={key(x):x for x in a};visible=[x for x in a if key(x) is None or key(x) not in old]
    tb,ta=total(before,b),total(after,a)
    reliable=(None not in bk and None not in ak and len(set(bk))==len(bk) and len(set(ak))==len(ak) and
        tb is not None and ta is not None and ta>=tb and ta-tb==len(visible) and
        all(new[k]==old[k] for k in set(old)&set(new)) and all(type(x.get('opened_ts')) is int and type(x.get('closed_ts')) is int and x['opened_ts']<=x['closed_ts'] for x in visible))
    # A PAPER cost status is not a venue confirmation. Never expose a falsely settled economic result.
    return {'native_modeled_realized_usdt':account.get('realised_usdt'),'new_model_closed_count':len(visible) if reliable else None,
      'native_closures_seen':len(visible),'coverage':'COMPLETE_NATIVE_IDS' if reliable else 'UNKNOWN_ID_ARCHIVE_OR_HISTORY_CHANGED',
      'uncertain_native_cost_count':sum(x.get('cost_status')!=p.GOOD_FUND for x in visible) if reliable else None,
      'unverified_cash_count':len(visible) if reliable else None,'confirmed_settled_funding_usdt':None,'net_all_settled_usdt':None,
      'paired_settled_outcomes':0,'external_execution_or_balance_verified':False,'scope':'MODELED_ONLY_NO_VENUE_SETTLEMENT'}

def link_coverage(trace):
    ids={x.get('id') for x in trace.get('raw_candidates',[]) if x.get('id')}
    targ=trace.get('targets',[])
    unlinked=sum(not x.get('raw_id') or x['raw_id'] not in ids for x in targ)
    return {'implemented_hooks_only':True,'raw':len(trace.get('raw_candidates',[])),'targets':len(targ),'unlinked_targets':unlinked,
      'paired_metrics_eligible':bool(targ) and not unlinked,'full_market_opportunity_coverage':None}
def make_receipt(prior,full,frame,source,d_summary,provenance=None):
    n=full['ordinal'];r=full['abc']['receipts'][-1]
    e.ok(n==prior['ordinal']+1 and r['asof_ts']==full['asof_ts'] and source['run']==full['run'],'HOLD_WRONG_RECEIPT')
    return {'v':'ALFA_PRIVATE_NORMAL_ECONOMIC_RECEIPT_V1','segment':full['segment'],'ordinal':n,'source':dict(source),
       'stage_sha256':e.digest(frame.sealed_bytes),'clock':full['asof_ts'],'stable_cycle_key':full['source_identity'],
       'evidence':'SIMULATED_ACCOUNT_TRANSITION_ON_ORDINARY_INPUT','source_completion_at_capture':full['source_confirmation'],
       'first_gap':full['first_gap'] if n==1 else None,'ordinary_native_stage':e.only_safely(frame.sealed_bytes),
       'market_provenance':provenance or {'quote_clock':'NATIVE_NORMALIZED_NOT_PROOF_OF_EXCHANGE_CLOCK','raw_funding':'UNKNOWN','venue_settlements':'UNKNOWN'},
       'candidate_coverage':link_coverage(e.only_safely(frame.sealed_bytes)['decisions']),
       'ranked_lineage':__import__('market_wire').ranking_lineage(e.only_safely(frame.sealed_bytes)['decisions'],provenance or {},enabled=True),
       'abc_native_receipt':r,'valuations':{k:settled_view(prior['abc']['books'][k],full['abc']['books'][k],r['accounts'][k]) for k in 'ABC'},
       'd':d_summary,'actual_money_or_exchange_fills':False}
def validate_journal(index,n,segment):
    e.ok(type(index) is dict and set(index)=={'records','last_record_sha256','archives','hot'} and type(n) is int and
         0<=n<=365*24*30 and type(index['records']) is int and index['records']==n and e.oid(segment,64) and
         type(index['archives']) is list and len(index['archives'])==n//BATCH and type(index['hot']) is list and len(index['hot'])==n%BATCH and
         ((n==0 and index['last_record_sha256'] is None) or (n>0 and e.oid(index['last_record_sha256'],64))),'HOLD_ARCHIVE_INDEX')
    prior=None
    for i,a in enumerate(index['archives']):
        e.ok(type(a) is dict and set(a)=={'batch','from','to','previous_record','last_record','path','git_blob','sha256'} and a['batch']==i and
             a['from']==i*BATCH+1 and a['to']==(i+1)*BATCH and a['previous_record']==prior and e.oid(a['last_record'],64) and
             a['path']==mpath(i,a['sha256']) and e.oid(a['sha256'],64) and e.oid(a['git_blob'],40),'HOLD_ARCHIVE_CHAIN')
        prior=a['last_record']
    for i,q in enumerate(index['hot'],len(index['archives'])*BATCH+1):
        prior=check_row(q,i,prior)
    e.ok(prior==index['last_record_sha256'],'HOLD_ARCHIVE_PARENT')
def check_row(q,i,prev):
    e.ok(type(q) is dict and set(q)=={'ordinal','previous_record','path','git_blob','sha256','source','run','candidate_clock'} and
         type(q['ordinal']) is int and q['ordinal']==i and q['previous_record']==prev and e.oid(q['sha256'],64) and e.oid(q['git_blob'],40) and
         q['path']==cpath(i,q['sha256']) and e.oid(q['source'],40) and e.exact_pos(q['run']) and e.exact_pos(q['candidate_clock']),'HOLD_RECORD_INDEX')
    return q['sha256']
def reconstruct_archive(descriptor,segment,read_verified):
    b=read_verified(descriptor['path'],descriptor['git_blob'])
    e.ok(e.digest(b)==descriptor['sha256'] and git_blob(b)==descriptor['git_blob'],'HOLD_ARCHIVE_BYTES')
    a=unzip(b,MAX_RECEIPT);i=descriptor['batch'];prior=descriptor['previous_record'];rows=a['receipts']
    e.ok(a['v']=='ALFA_ECONOMIC_BATCH_INDEX_V1' and a['segment']==segment and a['batch']==i and len(rows)==BATCH,'HOLD_ARCHIVE_HEADER')
    last_time=None
    for n,r in enumerate(rows,i*BATCH+1):
        prior=check_row(r,n,prior)
        rb=read_verified(r['path'],r['git_blob']);e.ok(e.digest(rb)==r['sha256'] and git_blob(rb)==r['git_blob'],'HOLD_ARCHIVE_RECORD_BYTES')
        rec=unzip(rb,MAX_RECEIPT);e.ok(rec['segment']==segment and rec['ordinal']==n and rec['source']['commit']==r['source'] and
            rec['source']['run']==r['run'] and rec['clock']==r['candidate_clock'] and (last_time is None or rec['clock']>last_time),'HOLD_ARCHIVE_RECORD_PROVENANCE')
        last_time=rec['clock']
    e.ok(prior==descriptor['last_record'],'HOLD_ARCHIVE_FINAL');return rows
def append(prior_index,full,rec,d_checkpoint=None):
    n=full['ordinal'];seg=full['segment'];validate_journal(prior_index,n-1,seg);index=copy.deepcopy(prior_index)
    e.ok(rec['segment']==seg and rec['ordinal']==n and rec['clock']==full['asof_ts'] and rec['source']['commit']==full['source']
         and rec['source']['run']==full['run'],'HOLD_NEW_RECEIPT')
    rb=z(rec,MAX_RECEIPT);rh=e.digest(rb);path=cpath(n,rh);changes={path:rb}
    row={'ordinal':n,'previous_record':index['last_record_sha256'],'path':path,'git_blob':git_blob(rb),'sha256':rh,
         'source':full['source'],'run':full['run'],'candidate_clock':full['asof_ts']}
    index['hot'].append(row);index['records']=n;index['last_record_sha256']=rh
    if len(index['hot'])==BATCH:
        bi=len(index['archives']);rows=index['hot']
        ab=z({'v':'ALFA_ECONOMIC_BATCH_INDEX_V1','batch':bi,'segment':seg,'receipts':rows},MAX_RECEIPT)
        ah=e.digest(ab);ap=mpath(bi,ah);changes[ap]=ab
        index['archives'].append({'batch':bi,'from':rows[0]['ordinal'],'to':n,'previous_record':rows[0]['previous_record'],
                                  'last_record':rh,'path':ap,'git_blob':git_blob(ab),'sha256':ah});index['hot']=[]
    validate_journal(index,n,seg)
    p={**full,'abc':compact_abc(full['abc'])}
    checkpoint={'v':'ALFA_SEGMENT_ECONOMIC_CHECKPOINT_V1','prior':p,'private_journal':index,'d_checkpoint':d_checkpoint}
    cb=z(checkpoint,MAX_STATE);changes[STATE]=cb
    return changes,checkpoint
def restore(checkpoint_bytes,expected_data_sha256):
    e.ok(e.digest(checkpoint_bytes)==expected_data_sha256,'HOLD_CHECKPOINT_DIGEST')
    ct=unzip(checkpoint_bytes,MAX_STATE);p=ct['prior'];a=p['abc']
    e.ok(ct.get('v')=='ALFA_SEGMENT_ECONOMIC_CHECKPOINT_V1' and p.get('kind')==e.RCPT and a==compact_abc(a) and len(a['receipts'])==p['ordinal'],'HOLD_NATIVE_CHECKPOINT')
    validate_journal(ct['private_journal'],p['ordinal'],p['segment']);return ct

