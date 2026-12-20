import unittest
from copy import deepcopy
from alfa_relative_research import relative_verdict, early_checkpoint
from research.relative_execution_study import strict_label, compare, optimize
from mexc_relative_alpha_v176 import assign_cross_sectional_alpha

T=1_800_000_000_000
M15=900000

def context(side=-1,label='LEADER',z=2.5,turn=.5):
    return {'relative_label':label,'relative_absolute_label':'NEUTRAL',
            'residual':{'asof':T,'corr_btc':.6,'beta':.9,'z30':z,'z60':z,
                        'z240':z,'turn':turn}}

def row(i=0,side=-1,net=-1.,quality='OBSERVED_M1',status='closed'):
    t=T+i*M15
    ctx=context(side);ctx['residual']['asof']=t
    arm=dict(status=status,net_r=net,quality=quality,opened_ts=t if status=='closed' else None,
        end_ts=t+60000,reason='STOP' if status=='closed' else 'LIMIT_EXPIRED')
    return dict(identity=f'ep{i}',symbol='X_USDT',side=side,source='INDEPENDENT',route='TEST',
        placed_ts=t,end_ts=t+60000,original_order_type='MARKET',context=ctx,
        arms={'A':deepcopy(arm),'B':deepcopy(arm),'C':deepcopy(arm)})

class RelativeTests(unittest.TestCase):
    def test_rank_label_and_absolute_label_not_conflated(self):
        rows=[{'symbol':f'ALT{i}_USDT','relative_alpha':{'available':True,'label':'NEUTRAL','rank_alpha':i,'corr_btc':.7}} for i in range(7)]
        assign_cross_sectional_alpha(rows)
        self.assertEqual(rows[-1]['relative_alpha']['label'],'LEADER')
        self.assertEqual(rows[-1]['relative_alpha']['absolute_label'],'NEUTRAL')
        assign_cross_sectional_alpha(rows)
        self.assertEqual(rows[-1]['relative_alpha']['absolute_label'],'NEUTRAL')
    def test_symmetric_relative_veto_requires_fresh_residual(self):
        short=relative_verdict(-1,context(),T)
        self.assertEqual(short['rank'],'COUNTER')
        self.assertEqual(short['persistent'],'COUNTER')
        self.assertTrue(short['shadow_veto'])
        self.assertTrue(relative_verdict(1,context(1,'LAGGARD',-2.5,-.5),T)['shadow_veto'])
        self.assertFalse(relative_verdict(1,context(1,'LEADER',2.5,.5),T)['shadow_veto'])
        self.assertFalse(relative_verdict(-1,context(),T+M15)['shadow_veto'])
        self.assertEqual(relative_verdict(-1,context(),T-1)['residual'],'UNKNOWN')
    def test_rank_only_not_sufficient(self):
        self.assertFalse(relative_verdict(-1,context(z=-2.,turn=-1.),T)['shadow_veto'])
        ctx=context();ctx['residual']['turn']=None
        self.assertEqual(relative_verdict(-1,ctx,T)['residual'],'UNKNOWN')
    def test_early_exit_never_changes_position_and_requires_complete_bars(self):
        a={'phase':'OPEN','symbol':'X_USDT','side':-1,'opened_ts':T-4*M15,'processed_until_ts':T,
           'entry':100.,'stop':103.,'risk':3.,'peak_r':.15,'be_armed':False}
        bars=[{'t':(T-i*M15)//1000,'o':100.,'h':101.,'l':99.,'c':100.} for i in range(4,0,-1)]
        item={'quote_valid':True,'quote_ts':T,'ask':100.5,'bid':100.4,'candles_15m':bars}
        before=deepcopy(a)
        self.assertEqual(early_checkpoint(a,item,context(),T),'SHADOW_EARLY_EXIT')
        self.assertEqual(a,before)
        self.assertEqual(early_checkpoint(a,{**item,'candles_15m':bars[:-1]},context(),T),'MISSING_CHECKPOINT_DATA')
        self.assertEqual(early_checkpoint({**a,'be_armed':True},item,context(),T),'PROTECTED')
        self.assertEqual(early_checkpoint(a,item,context(),T+181000),'OUTSIDE_CHECKPOINT')

class StudyTests(unittest.TestCase):
    def test_strict_label_rejects_ambiguous_partial_and_fake_expiry(self):
        r=row(quality='PARTIAL_ENTRY_BAR')
        self.assertIsNone(strict_label(r,'A',T+60000))
        r=row(net=0.,status='expired')
        self.assertEqual(strict_label(r,'A',T+60000),('expired',0.))
        r['arms']['A']['opened_ts']=T
        self.assertIsNone(strict_label(r,'A',T+60000))
    def test_same_opportunity_masks_and_no_duplicate(self):
        rows=[row(0),row(1,net=1.),row(2)]
        rows[2]['arms']['B']['quality']='PARTIAL_ENTRY_BAR'
        r=compare(rows,T+4*M15)
        self.assertEqual(r['rules']['persistent']['n'],3)
        self.assertEqual(r['rules']['persistent']['candidate_net_r'],0.)
        self.assertEqual(r['entry_pairs']['MARKET_A_vs_B']['n'],2)
        with self.assertRaises(ValueError):compare(rows+[rows[0]],T+4*M15)
    def test_optuna_evidence_gate(self):
        result=optimize([row(i) for i in range(32)],T+40*M15)
        self.assertEqual(result['status'],'BLOCKED_INSUFFICIENT_EVIDENCE')
        self.assertEqual(result['trials'],0)

    def test_frozen_optuna_grid_does_not_choose_from_final_days(self):
        import optuna
        optuna.logging.set_verbosity(optuna.logging.WARNING)
        base=T//86400000*86400000
        rows=[]
        for day in range(6):
            for j in range(24):
                n=day*24+j; adverse=j%4==0
                r=row(n,side=-1 if adverse else 1,net=-1. if adverse else .5)
                t=base+day*86400000+j*M15
                r.update(placed_ts=t,end_ts=t+60000)
                r['context']['residual']['asof']=t
                for a in r['arms'].values():a.update(opened_ts=t,end_ts=t+60000)
                rows.append(r)
        asof=base+6*86400000
        first=optimize(rows,asof)
        self.assertEqual(first['status'],'RESEARCH_ONLY_HOLDOUT_EVALUATED')
        self.assertEqual(first['trials'],4)
        # Poison only the frozen test period: calibration choice and validation
        # trial scores cannot change. Holdout metrics must change.
        changed=deepcopy(rows)
        for r in changed[4*24:]:r['arms']['A']['net_r']=-5.*r['arms']['A']['net_r']
        second=optimize(changed,asof)
        self.assertEqual(first['chosen'],second['chosen'])
        self.assertEqual(first['trial_log'],second['trial_log'])
        self.assertNotEqual(first['holdout'],second['holdout'])

if __name__=='__main__':unittest.main()
