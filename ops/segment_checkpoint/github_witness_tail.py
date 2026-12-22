"""Read-only GitHub witness tail adapter. Independent of the ledger ref.
Reads the repo-wide ascending-ID commit-comment endpoint (not an undocumented ordering
of the per-commit endpoint). The URL received in Link is never followed, even on same host.
Only for one isolated private repository/installation; unrelated comments HOLD.
"""
from datetime import datetime,timezone
from hashlib import sha256
from urllib.parse import urlsplit,parse_qs
from private_fence import *
REPO='/repos/yule4kamamchur-ai/ALFA-SHADOW-LOG'
def canon(d):return json.dumps(d,sort_keys=True,ensure_ascii=True,separators=(',',':'),allow_nan=False)
def pg(x):
    check(type(x) is str and re.fullmatch('[1-9][0-9]{0,6}',x),'HOLD_PAGINATION')
    return int(x)
def links(s,scope):
    check(type(s) is str and len(s)<=8192,'HOLD_PAGINATION')
    out={}
    if not s:return out
    for entry in s.split(','):
        m=re.fullmatch(r'\s*<([^>]+)>\s*;\s*rel="(first|prev|next|last)"\s*',entry)
        check(m and m[2] not in out,'HOLD_PAGINATION')
        u=urlsplit(m[1])
        check(u.scheme=='https' and u.netloc=='api.github.com' and not u.fragment and
              u.path in (REPO+'/comments',f'/repositories/{scope.repository_id}/comments'),'HOLD_PAGINATION')
        try:q=parse_qs(u.query,strict_parsing=True)
        except ValueError:raise Hold('HOLD_PAGINATION') from None
        check(set(q)=={'per_page','page'} and q['per_page']==['1'] and len(q['page'])==1,'HOLD_PAGINATION')
        out[m[2]]=pg(q['page'][0])
    return out
@dataclass(frozen=True)
class Baseline:
    first_id:int
    first_body_sha256:str
    def validate(self):
        check(index(self.first_id) and self.first_id>0 and hx(self.first_body_sha256,64),'HOLD_BASE_WITNESS')

def tail_reader(scope,base,get):
    scope.validate();base.validate()
    def low(path):
        status,item,link=get(path)
        check(status==200,'HOLD_COMMENT_READ')
        return item,links(link,scope)
    def p(n):
        obj,l=low(REPO+'/comments?per_page=1&page='+str(n))
        check(type(obj) is list and len(obj)==1,'HOLD_WITNESS_PAGE')
        return obj[0],l
    def common(x):
        check(type(x) is dict and index(x.get('id')) and x['id']>0 and x.get('commit_id')==scope.anchor and
              type(x.get('user')) is dict and x['user'].get('type')=='Bot' and type(x['user'].get('id')) is int and
              x['user']['id']==scope.actor_id and x.get('path') is None and type(x.get('body')) is str and
              len(x['body'])<=1024 and x.get('created_at')==x.get('updated_at') and type(x.get('created_at')) is str and
              re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z',x['created_at']),'HOLD_COMMENT_PROVENANCE')
        try:t=datetime.fromisoformat(x['created_at'].replace('Z','+00:00'));v=json.loads(x['body'])
        except (ValueError,TypeError):raise Hold('HOLD_COMMENT_PROVENANCE') from None
        check(t.utcoffset()==timezone.utc.utcoffset(t) and type(v) is dict and canon(v)==x['body'],'HOLD_COMMENT_ENVELOPE')
        return v
    def page_witness(x,n):
        v=common(x)
        if n==1:
            check(x['id']==base.first_id and sha256(x['body'].encode()).hexdigest()==base.first_body_sha256 and
                set(v)=={'v','synthetic','no_market_data','ordinal','seal'} and v['v']=='ALFA_PRIVATE_REF_FENCE_FIXTURE_V1'
                and v['synthetic'] is True and v['no_market_data'] is True and type(v['ordinal']) is int and v['ordinal']==1 and hx(v['seal'],64),'HOLD_BASE_WITNESS')
            return None
        check(set(v)=={'v','ordinal','seal'} and type(v['ordinal']) is int and
              v['ordinal']==scope.baseline_ordinal+n-1,'HOLD_WITNESS_COUNT_OR_ORDINAL')
        return witness(Witness(x['id'],x['user']['id'],x['commit_id'],(v['v'],v['ordinal'],v['seal']),True),scope)
    def first():
        x,l=p(1);page_witness(x,1)
        check('first' not in l and 'prev' not in l,'HOLD_FIRST_PAGE')
        if not l:
            # A proxy could strip Link even when rows exist; result must be truly singleton.
            empty,extra=low(REPO+'/comments?per_page=1&page=2')
            check(type(empty) is list and empty==[] and 'next' not in extra and 'last' not in extra
                  and all(z==1 for z in extra.values()),'HOLD_BASE_WITNESS_LOOKAHEAD')
            return x,1
        check(set(l)=={'next','last'} and l['next']==2 and l['last']>=2,'HOLD_LAST_PAGE_UNKNOWN')
        return x,l['last']
    start,n=first()
    last=start;w=None
    if n>1:
        last,l=p(n);check('next' not in l and 'last' not in l and l.get('prev')==n-1 and
                     (l.get('first',1)==1),'HOLD_LAST_PAGE_RACED')
        w=page_witness(last,n)
        pre=start if n==2 else p(n-1)[0]
        page_witness(pre,n-1)
        check(pre['id']<last['id'] and pre['created_at']<=last['created_at'],'HOLD_WITNESS_ORDER')
    readback,l=low(REPO+'/comments/'+str(last['id']))
    check(not l and page_witness(readback,n)==w and (readback['id'],readback['body'],readback['created_at'])==(last['id'],last['body'],last['created_at']),'HOLD_WITNESS_BY_ID')
    end,nn=first()
    check(start==end and n==nn,'HOLD_WITNESS_VIEW_CHANGED')
    return Tail(w,True,scope_tuple(scope))
