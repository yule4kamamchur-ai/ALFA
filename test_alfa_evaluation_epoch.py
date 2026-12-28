import copy
import unittest
import alfa_evaluation_epoch as epoch

BASE = dict(trades=3,wins=1,net_usd=-4.25,gross_profit=5.,gross_loss=9.25)

def active(entry=100,stop=98,tp=104,net_rr=1.679):
    return dict(side=1,entry=entry,initial_stop=stop,tp=tp,sizing=dict(
        v168_net_rr_usd=net_rr,v168_net_tp_usd=(net_rr*7.15 if net_rr is not None else 12.),
        portfolio_reserved_risk_usd=7.15,v168_planned_loss_cost_usd=.4,
        v168_planned_tp_cost_usd=.3))

def book():
    return {'_v167_slots':['v168_apt_usdt'],'v168_apt_usdt_active':None,
            'cycles':7,'admissions':4,'archived':{'trades':2,'net':-2.},
            'v168_apt_usdt_history':[{'trade_id':'old','closed_ts':200,'net_usd':-2.25}],
            'v172_capital':{'starting_balance_usdt':500},'peak':505.,'mdd':12.}

def row(t=1100,trade='new',net=12.3,origin='BOT',item=None):
    return dict(trade_id=trade,closed_ts=t,opened_ts=1010,net_usd=net,close_origin=origin,
                alfa_rr_plan=epoch.rr_plan(item or active()))

def summary(equity=495.75,balance=495.75,now=1000):
    return dict(asof_ts=now,balance_usdt=balance,equity_usdt=equity,scan_mdd_usdt=12.,
                initial_deposit=500.,trades=3,wins=1,realised_usdt=-4.25,cycles=7,admissions=4)

class EpochTest(unittest.TestCase):
    def start(self,b):
        return epoch.start(b,1000,495.75,BASE,operation_id='OWNER_ONCE',flat=True)

    def test_initial_actual_cash_and_no_native_mutation(self):
        b=book();before=copy.deepcopy(b)
        self.assertEqual(self.start(b)['status'],'STARTED')
        self.assertEqual({k:v for k,v in b.items() if k!=epoch.KEY},before)
        s=summary();self.assertEqual(epoch.present(b,s,BASE,1000)['status'],'OBSERVED')
        v=s['evaluation_epoch']
        self.assertEqual((v['starting_balance_usdt'],v['trades'],v['wins'],v['admissions'],v['cycles'],v['scan_mdd_usdt']),(495.75,0,0,0,0,0.))
        self.assertIsNone(v['wr_pct']);self.assertIsNone(v['pf'])
        self.assertEqual(s['initial_deposit'],500.);self.assertEqual(s['scan_mdd_usdt'],12.)
        self.assertEqual(s['trades'],3)

    def test_reject_nonflat_and_wrong_operation(self):
        b=book();b['v168_apt_usdt_active']={'phase':'PENDING_LIMIT'}
        with self.assertRaises(ValueError):self.start(b)
        b=book()
        with self.assertRaises(ValueError):epoch.start(b,1000,495.75,BASE,operation_id='OWNER_ONCE',flat=False)
        self.start(b);before=copy.deepcopy(b)
        self.assertEqual(self.start(b)['status'],'ALREADY_STARTED');self.assertEqual(b,before)
        with self.assertRaises(ValueError):epoch.start(b,1000,495.75,BASE,operation_id='DIFFERENT',flat=True)
        self.assertEqual(epoch.start(b,1001,495.75,BASE,operation_id='OWNER_ONCE',flat=True)['status'],'ALREADY_STARTED');self.assertEqual(b,before)

    def test_rr_exact_bands_and_missing_net(self):
        for tp,want in ((103.998,'GROSS_LT2'),(104,'GROSS_2_TO_LT3'),(105.998,'GROSS_2_TO_LT3'),(106,'GROSS_3_TO_5'),(110,'GROSS_3_TO_5'),(110.2,'GROSS_GT5')):
            value=epoch.rr_plan(active(tp=tp))
            self.assertEqual(value['gross_bucket'],want)
            self.assertEqual(value['planned_net_rr'],1.679)
        self.assertEqual(epoch.rr_plan(active(stop=100))['gross_bucket'],'UNKNOWN')
        self.assertEqual(epoch.rr_plan({'entry':100,'side':1,'stop':98,'tp':104})['gross_bucket'],'UNKNOWN')
        self.assertEqual(epoch.rr_plan(active(net_rr=None))['planned_net_rr'],None)
        s=active(entry=100,stop=101,tp=97,net_rr=2.1);s['side']=-1
        self.assertEqual(epoch.rr_plan(s)['gross_bucket'],'GROSS_3_TO_5')

    def test_frozen_rr_and_duplicate_ordinal(self):
        b=book();self.start(b);a=active();plan=epoch.rr_plan(a);a['tp']=110;a['initial_stop']=99
        r=row();r['alfa_rr_plan']=plan;r['tp']=110;r['final_stop']=101
        self.assertEqual(epoch.record_close(b,r,ordinal=4)['status'],'RECORDED')
        after=copy.deepcopy(b)
        self.assertEqual(epoch.record_close(b,r,ordinal=4)['status'],'DUPLICATE')
        self.assertEqual(b,after)
        altered={**r,'net_usd':0}
        self.assertEqual(epoch.record_close(b,altered,ordinal=4)['status'],'INCOMPLETE')
        self.assertEqual(b,after)
        t=dict(trades=4,wins=2,net_usd=8.05,gross_profit=17.3,gross_loss=9.25)
        s=summary(equity=508.05,balance=508.05,now=1100)
        b['cycles']=8;b['admissions']=5;epoch.present(b,s,t,1100)
        v=s['evaluation_epoch'];self.assertEqual(v['status'],'OBSERVED')
        self.assertEqual(v['rr_buckets']['GROSS_2_TO_LT3']['trades'],1)
        self.assertEqual(v['rr_buckets']['GROSS_3_TO_5']['trades'],0)
        self.assertEqual(v['rr_buckets']['GROSS_2_TO_LT3']['planned_net_rr_n'],1)
        self.assertAlmostEqual(v['realised_usdt'],12.3)

    def test_old_and_manual_actual_cash_but_separate_strategy_and_mdd(self):
        b=book();self.start(b)
        old=row(t=1000,trade='old');self.assertEqual(epoch.record_close(b,old,ordinal=3)['status'],'PRIOR_EPOCH')
        self.assertEqual(epoch.record_close(b,row(net=5.,origin='BOT'),ordinal=4)['status'],'RECORDED')
        t=dict(trades=4,wins=2,net_usd=.75,gross_profit=10.,gross_loss=9.25)
        s=summary(equity=503.,balance=500.75,now=1100);epoch.present(b,s,t,1100)
        self.assertEqual(s['evaluation_epoch']['scan_mdd_usdt'],0.)
        self.assertEqual(epoch.record_close(b,row(t=1200,trade='manual',net=-3.,origin='MANUAL'),ordinal=5)['status'],'RECORDED')
        t=dict(trades=5,wins=2,net_usd=-2.25,gross_profit=10.,gross_loss=12.25)
        s=summary(equity=497.75,balance=497.75,now=1200);epoch.present(b,s,t,1200)
        v=s['evaluation_epoch']
        self.assertEqual(v['trades'],2);self.assertEqual(v['wins'],1);self.assertEqual(v['wr_pct'],50.)
        self.assertAlmostEqual(v['pf'],5/3);self.assertEqual(v['realised_usdt'],2.)
        self.assertEqual(v['origins']['BOT']['trades'],1);self.assertEqual(v['origins']['MANUAL']['trades'],1)
        self.assertEqual(sum(z['trades'] for z in v['rr_buckets'].values()),1)
        self.assertEqual(v['scan_mdd_usdt'],5.25)
        self.assertEqual(s['scan_mdd_usdt'],12.)
        before=copy.deepcopy(b[epoch.KEY])
        # Canonical history moves cold: same totals, same cohort counts.
        b['archived']['trades']=3;b['v168_apt_usdt_history']=[]
        s2=summary(equity=497.75,balance=497.75,now=1200);epoch.present(b,s2,t,1200)
        self.assertEqual(b[epoch.KEY],before);self.assertEqual(s2['evaluation_epoch'],v)

    def test_incomplete_missing_or_out_of_order_receipt_and_cash_does_not_change(self):
        b=book();self.start(b);before=copy.deepcopy(b)
        self.assertEqual(epoch.record_close(b,row(),ordinal=5)['status'],'INCOMPLETE');self.assertEqual(b,before)
        t=dict(trades=4,wins=2,net_usd=8.05,gross_profit=17.3,gross_loss=9.25)
        s=summary(equity=508.05,balance=508.05,now=1100)
        self.assertEqual(epoch.present(b,s,t,1100)['status'],'INCOMPLETE')
        self.assertEqual(s['evaluation_epoch']['status'],'INCOMPLETE');self.assertEqual(b,before)
        self.assertEqual(epoch.record_close(b,row(),ordinal=4)['status'],'RECORDED')
        before=copy.deepcopy(b)
        s=summary(equity=508.05,balance=508.,now=1100)
        self.assertEqual(epoch.present(b,s,t,1100)['status'],'INCOMPLETE');self.assertEqual(b,before)

    def test_malformed_marker_and_aggregate_are_telemetry_only(self):
        b=book();b[epoch.KEY]=1;s=summary()
        self.assertEqual(epoch.present(b,s,BASE,1000)['status'],'INCOMPLETE')
        self.assertEqual(epoch.record_close(b,row(),ordinal=4)['status'],'INCOMPLETE')
        b=book();self.start(b);b[epoch.KEY]['origins']={}
        before=copy.deepcopy(b)
        self.assertEqual(epoch.record_close(b,row(),ordinal=4)['status'],'INCOMPLETE')
        self.assertEqual(b,before)

    def test_unknown_plan_only_and_zero_pnl(self):
        b=book();self.start(b);r=row(net=0.);r['alfa_rr_plan']=None
        self.assertEqual(epoch.record_close(b,r,ordinal=4)['status'],'RECORDED')
        t=dict(trades=4,wins=1,net_usd=-4.25,gross_profit=5.,gross_loss=9.25)
        s=summary(now=1100);epoch.present(b,s,t,1100)
        v=s['evaluation_epoch']
        self.assertEqual(v['rr_buckets']['UNKNOWN']['trades'],1)
        self.assertEqual(v['losses'],0);self.assertEqual(v['wins'],0)
        self.assertIsNone(v['pf'])


    def test_floor_bands_exact_boundaries_new_and_unknown(self):
        b=book();self.start(b)
        fixtures=[(103.399999999, 'GROSS_LT1_70', -3.),
                  (103.4, 'GROSS_1_70_TO_LT2', 5.),
                  (103.999999999, 'GROSS_1_70_TO_LT2', 0.),
                  (104., 'GROSS_GE2', 11.),
                  (110.2, 'GROSS_GE2', -2.),
                  (None,'UNKNOWN', -1.)]
        expected={}
        t=copy.deepcopy(BASE)
        for i,(tp,band,net) in enumerate(fixtures,4):
            r=row(t=1100+i,trade=str(i),net=net)
            r['alfa_rr_plan']=epoch.rr_plan(active(tp=tp)) if tp is not None else None
            before=copy.deepcopy(r)
            self.assertEqual(epoch.record_close(b,r,ordinal=i)['status'],'RECORDED')
            self.assertEqual(r,before)
            self.assertEqual(epoch.record_close(b,r,ordinal=i)['status'],'DUPLICATE')
            t['trades']+=1;t['wins']+=int(net>0);t['net_usd']+=net
            t['gross_profit']+=max(net,0.);t['gross_loss']+=max(-net,0.)
            expected.setdefault(band,[]).append(net)
        s=summary(balance=500.+t['net_usd'],equity=500.+t['net_usd'],now=1200)
        v=epoch.present(b,s,t,1200)
        self.assertEqual(v['status'],'OBSERVED')
        bands=v['rr_floor_bands']
        self.assertEqual(set(bands),set(expected)|{'LEGACY_LT2_UNSPLIT'})
        for band,values in expected.items():
            self.assertEqual(bands[band]['trades'],len(values))
            self.assertEqual(bands[band]['net_usd'],sum(values))
            self.assertEqual(bands[band]['wins'],sum(x>0 for x in values))
            self.assertEqual(bands[band]['losses'],sum(x<0 for x in values))
        self.assertEqual(bands['GROSS_GE2']['planned_gross_rr_n'],2)
        self.assertEqual(bands['LEGACY_LT2_UNSPLIT']['trades'],0)
        self.assertEqual(v['rr_buckets']['GROSS_LT2']['trades'],3)
        self.assertEqual(sum(z['trades'] for z in bands.values()),v['origins']['BOT']['trades'])

    def test_floor_band_legacy_unsplit_migration_and_exact_short(self):
        b=book();self.start(b)
        r=row(net=-2.,item=active(tp=103.8))
        self.assertEqual(epoch.record_close(b,r,ordinal=4)['status'],'RECORDED')
        del b[epoch.KEY]['rr_sub2']
        before=copy.deepcopy(b)
        self.assertEqual(epoch.record_close(b,r,ordinal=4)['status'],'DUPLICATE')
        self.assertEqual(b,before)
        t=dict(trades=4,wins=1,net_usd=-6.25,gross_profit=5.,gross_loss=11.25)
        s=summary(balance=493.75,equity=493.75,now=1100)
        bands=epoch.present(b,s,t,1100)['rr_floor_bands']
        self.assertEqual(bands['LEGACY_LT2_UNSPLIT']['trades'],1)
        self.assertEqual(bands['GROSS_1_70_TO_LT2']['trades'],0)
        # Legacy close digest and receipt remain untouched.
        item=active(entry=100,stop=110,tp=83);item['side']=-1
        r=row(t=1200,trade='short',net=5.,item=item)
        self.assertEqual(epoch.record_close(b,r,ordinal=5)['status'],'RECORDED')
        t=dict(trades=5,wins=2,net_usd=-1.25,gross_profit=10.,gross_loss=11.25)
        s=summary(balance=498.75,equity=498.75,now=1200)
        bands=epoch.present(b,s,t,1200)['rr_floor_bands']
        self.assertEqual(bands['LEGACY_LT2_UNSPLIT']['net_usd'],-2.)
        self.assertEqual(bands['GROSS_1_70_TO_LT2']['net_usd'],5.)
        self.assertEqual(bands['GROSS_1_70_TO_LT2']['planned_gross_rr_mean'],1.7)
        # A manual close in the low RR band never counts.
        r=row(t=1300,trade='manual',net=-1.,origin='MANUAL',item=item)
        self.assertEqual(epoch.record_close(b,r,ordinal=6)['status'],'RECORDED')
        t=dict(trades=6,wins=2,net_usd=-2.25,gross_profit=10.,gross_loss=12.25)
        s=summary(balance=497.75,equity=497.75,now=1300)
        self.assertEqual(epoch.present(b,s,t,1300)['rr_floor_bands'],bands)

    def test_floor_bands_corruption_does_not_poison_existing_epoch(self):
        b=book();self.start(b);b[epoch.KEY]['rr_sub2']={'GROSS_LT1_70':{'trades':99}}
        before=copy.deepcopy(b)
        s=summary()
        v=epoch.present(b,s,BASE,1000)
        self.assertEqual(v['status'],'OBSERVED')
        self.assertIsNone(v['rr_floor_bands'])
        r=row(item=active(tp=103.8))
        self.assertEqual(epoch.record_close(b,r,ordinal=4)['status'],'RECORDED')
        t=dict(trades=4,wins=2,net_usd=8.05,gross_profit=17.3,gross_loss=9.25)
        s=summary(balance=508.05,equity=508.05,now=1100)
        v=epoch.present(b,s,t,1100)
        self.assertEqual(v['status'],'OBSERVED')
        self.assertEqual(v['rr_buckets']['GROSS_LT2']['trades'],1)
        self.assertIsNone(v['rr_floor_bands'])
        self.assertEqual(b[epoch.KEY]['rr_sub2'],before[epoch.KEY]['rr_sub2'])


    def test_floor_band_semantically_impossible_plan_witness_unknown(self):
        # Corrupt only aggregate telemetry, while canonical money/counters and
        # receipt order still reconcile. Never publish an impossible RR band.
        fixtures=[(103.8,'GROSS_LT2','GROSS_1_70_TO_LT2',3.,1,False),
                  (103.2,'GROSS_LT2','GROSS_LT1_70',1.8,1,False),
                  (104.,'GROSS_2_TO_LT3',None,1.9,1,False),
                  (103.8,'GROSS_LT2',None,2.00000001,1,True),
                  (None,'UNKNOWN',None,1.8,1,False),
                  (103.8,'GROSS_LT2','GROSS_1_70_TO_LT2',0.,0,False)]
        for tp,oldband,subband,total,n,legacy in fixtures:
            with self.subTest(tp=tp,subband=subband,total=total,n=n,legacy=legacy):
                b=book();self.start(b)
                r=row(net=1.)
                r['alfa_rr_plan']=epoch.rr_plan(active(tp=tp)) if tp is not None else None
                self.assertEqual(epoch.record_close(b,r,ordinal=4)['status'],'RECORDED')
                state=b[epoch.KEY]
                raw=state['rr_buckets'][oldband]
                raw.update(planned_gross_rr_sum=total,planned_gross_rr_n=n)
                if subband:
                    state['rr_sub2'][subband].update(planned_gross_rr_sum=total,planned_gross_rr_n=n)
                if legacy:del state['rr_sub2']
                t=dict(trades=4,wins=2,net_usd=-3.25,gross_profit=6.,gross_loss=9.25)
                s=summary(balance=496.75,equity=496.75,now=1100)
                v=epoch.present(b,s,t,1100)
                self.assertEqual(v['status'],'OBSERVED')
                self.assertEqual(v['rr_buckets'][oldband]['trades'],1)
                self.assertIsNone(v['rr_floor_bands'])


    def test_floor_band_repeated_exact_boundary_roundoff_not_unknown(self):
        b=book();self.start(b)
        for i in range(13):
            r=row(t=1101+i,trade='boundary-'+str(i),net=1.,item=active(tp=103.4))
            self.assertEqual(r['alfa_rr_plan']['planned_gross_rr'],1.7)
            self.assertEqual(epoch.record_close(b,r,ordinal=4+i)['status'],'RECORDED')
        t=dict(trades=16,wins=14,net_usd=8.75,gross_profit=18.,gross_loss=9.25)
        s=summary(balance=508.75,equity=508.75,now=1200)
        v=epoch.present(b,s,t,1200)
        self.assertEqual(v['status'],'OBSERVED')
        self.assertEqual(v['rr_floor_bands']['GROSS_1_70_TO_LT2']['trades'],13)
        self.assertAlmostEqual(v['rr_floor_bands']['GROSS_1_70_TO_LT2']['planned_gross_rr_mean'],1.7)
        self.assertEqual(v['rr_floor_bands']['GROSS_LT1_70']['trades'],0)

if __name__=='__main__':unittest.main()
