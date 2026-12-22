import copy
import json
import unittest
from alfa_market_observer import BASE, MAX_PACKET, Rejected, capture_pair

TS = 1797917060000
SYM = 'APT_USDT'
D = (BASE+'depth/'+SYM+'?limit=10', TS-6, {'success':True,'code':0,'data':{
    'asks':[['1.2','2',3],['1.3',4]],'bids':[[1.1,5,6]],'timestamp':TS-10,'version':321}})
T = (BASE+'deals/'+SYM+'?limit=100', TS-1, {'success':True,'code':0,'data':[
    {'p':'1.1','v':'1.7','T':2,'M':1,'O':2,'t':TS-9},
    {'p':'1.1','v':'1.7','T':2,'t':TS-9}]})

def raw(d=D,t=T,**extra):
    return capture_pair(enabled=True,symbol=SYM,now_ms=TS,depth_result=d,deals_result=t,**extra)

def out(d=D,t=T,**extra):
    return json.loads(raw(d,t,**extra))

class Cases(unittest.TestCase):
    def test_default_off_doesnt_read_anything(self):
        class Poison:
            def __bool__(self): raise AssertionError()
        self.assertIsNone(capture_pair(symbol=Poison(),depth_result=Poison(),deals_result=Poison()))
        self.assertIsNone(capture_pair(enabled=1,symbol=Poison()))

    def test_normal_partial_rows_clocks_and_labels(self):
        r=out(); self.assertEqual(r['depth']['bids'][0],['1.1','5',6])
        self.assertEqual(r['depth']['asks'][1],['1.3','4',None])
        self.assertEqual(r['depth']['version'],321); self.assertFalse(r['depth']['deltas_observed'])
        self.assertEqual(r['tape']['rows'][0][0:7],[0,TS-9,'1.1','1.7',2,1,2])
        self.assertEqual(r['tape']['rows'][1][5:7],[None,None])
        self.assertEqual(r['latest_print_minus_book_ms'],1)
        self.assertEqual(r['tape_receive_minus_depth_receive_ms'],5)
        self.assertFalse(r['full_footprint']);self.assertFalse(r['usable_as_live_chart'])
        self.assertFalse(r['transport_attested']);self.assertIsNone(r['tape']['complete_tape'])

    def test_rest_doesnt_prove_sequence_or_unique_prints(self):
        for prev,expected in ((('BTC_USDT',320,TS-20),'NO_COMPARABLE_PREVIOUS'),
                              ((SYM,319,TS-18),'INTERMEDIATE_VERSIONS_UNOBSERVED'),
                              ((SYM,321,TS-18),'SAME_VERSION'),((SYM,325,TS-18),'VERSION_REGRESSION'),
                              ((SYM,320,TS-18),'NEXT_VERSION_SNAPSHOT_ONLY')):
            r=out(previous_depth=prev);self.assertEqual(r['depth']['sequence_relation'],expected)
            self.assertFalse(r['depth']['deltas_observed']);self.assertFalse(r['full_footprint'])
        t=copy.deepcopy(T); t[2]['data'].append(t[2]['data'][0].copy())
        r=out(t=t);self.assertEqual([x[0] for x in r['tape']['rows']],[0,1,2])
        self.assertEqual(r['tape']['cross_window_dedup'],'UNPROVEN_NO_NATIVE_ID')

    def test_open_close_other_is_not_a_trade_side(self):
        t=copy.deepcopy(T)
        for side in (1,2):
            t[2]['data'][0].update(T=side,O=3)
            r=out(t=t)
            self.assertEqual(r['tape']['status'],'RECENT_TRADES_WINDOW')
            self.assertEqual(r['tape']['rows'][0][4:7],[side,1,3])
            self.assertEqual(r['tape']['rows'][1][6],None)
            self.assertFalse(r['full_footprint'])

    def test_out_of_schema_open_close_or_side_stays_unknown(self):
        for field,bad,why in [('O',4,'INVALID_OPEN_CLOSE_FLAG'),('O',True,'INVALID_OPEN_CLOSE_FLAG'),
                              ('T',3,'INVALID_TRADE_SIDE'),('T',None,'INVALID_TRADE_SIDE')]:
            t=copy.deepcopy(T); t[2]['data'][0].update(T=2,O=3);t[2]['data'][0][field]=bad
            r=out(t=t);self.assertEqual(r['tape'],dict(status='UNKNOWN',reason=why))
            self.assertEqual(r['depth']['status'],'SNAPSHOT_ONLY')

    def test_bound_to_exact_public_market_routes(self):
        for url in (D[0].replace('APT','LTC'),D[0]+'&token=X',D[0].replace('https','http'),
                    D[0].replace('api.mexc.com','proxy.invalid')):
            r=out((url,D[1],D[2]));self.assertEqual(r['depth']['reason'],'WRONG_ROUTE')
            self.assertNotIn('token',str(r));self.assertEqual(r['tape']['status'],'RECENT_TRADES_WINDOW')
        d=copy.deepcopy(D); d[2]['data']['symbol']='LTC_USDT';self.assertEqual(out(d)['depth']['reason'],'SYMBOL_MISMATCH')
        with self.assertRaises(Rejected): capture_pair(enabled=True,symbol='APT_USDT?x=',now_ms=TS)

    def test_chronology(self):
        for received in (TS-30001,TS+1):
            self.assertEqual(out((D[0],received,D[2]))['depth']['status'],'UNKNOWN')
        for stamp in (TS-40000,TS+100):
            d=copy.deepcopy(D);d[2]['data']['timestamp']=stamp
            self.assertEqual(out(d)['depth']['reason'],'DEPTH_CLOCK')
        t=copy.deepcopy(T);t[2]['data'][0]['t']=TS-40000
        self.assertEqual(out(t=t)['tape']['rows'][0][-1],'HISTORICAL')
        t[2]['data'][0]['t']=TS+2
        self.assertEqual(out(t=t)['tape']['reason'],'FUTURE_DEAL_CLOCK')

    def test_missing_empty_and_request_errors_separate(self):
        self.assertEqual(out(None,None)['depth']['reason'],'MISSING_INPUT')
        self.assertEqual(out(None,None)['tape']['status'],'UNKNOWN')
        t=copy.deepcopy(T);t[2]['data']=[];r=out(t=t)
        self.assertEqual(r['tape']['status'],'EMPTY_RETURNED_WINDOW');self.assertIsNone(r['latest_print_minus_book_ms'])
        for fields in ({'success':False,'code':0},{'success':True,'code':False},{'success':True,'code':403}):
            t[2].update(fields); self.assertEqual(out(t=t)['tape']['status'],'UNKNOWN')

    def test_bounds_no_truncation(self):
        d=copy.deepcopy(D);d[2]['data']['bids']*=11
        self.assertEqual(out(d)['depth']['reason'],'LEVEL_COUNT')
        t=copy.deepcopy(T);t[2]['data']*=51;self.assertEqual(out(t=t)['tape']['reason'],'DEAL_COUNT')
        t[2]['data']=t[2]['data'][:100];self.assertLess(len(raw(t=t)),MAX_PACKET+1)
        self.assertEqual(len(out(t=t)['tape']['rows']),100)

    def test_only_valid_public_projection_and_no_mutation(self):
        d=copy.deepcopy(D);t=copy.deepcopy(T)
        d[2]['data']['trace']='PRIVATE-OMIT';t[2]['data'][0]['unrelated']='PRIVATE-OMIT'
        original=copy.deepcopy((d,t)); b=raw(d,t);self.assertNotIn(b'PRIVATE-OMIT',b)
        self.assertEqual((d,t),original)
        for value in (True, 1e100, float('nan'),float('inf'), '0','0.0000000000000000000000000000000000000001','z'*5000):
            d=copy.deepcopy(D);d[2]['data']['bids'][0][1]=value
            self.assertEqual(out(d)['depth']['status'],'UNKNOWN')
        for col,v in ((2,True),(2,0),(0,'1.21')):
            d=copy.deepcopy(D);d[2]['data']['bids'][0][col]=v
            self.assertEqual(out(d)['depth']['status'],'UNKNOWN')
        d=copy.deepcopy(D);d[2]['data']['asks'].reverse()
        self.assertEqual(out(d)['depth']['reason'],'BOOK_ORDER')
        t=copy.deepcopy(T);t[2]['data'][0]['T']=0
        self.assertEqual(out(t=t)['tape']['status'],'UNKNOWN')

if __name__ == '__main__': unittest.main()
