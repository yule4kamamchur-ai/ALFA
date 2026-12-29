"""Native synthetic gate and retained receipt regression. No market I/O."""
import os, unittest
from copy import deepcopy
from unittest.mock import patch
import alfa_clean_profile as clean
import alfa_high_freq_paper as hf
import alfa_hf_funded_margin as margin
import mexc_profit_v168 as p
import test_alfa_clean_rr_policy as rr_fixtures
from alfa_primary_liquidation import capture_mark

class FundedMarginNativeTests(unittest.TestCase):
    def setUp(self):
        self.fx=rr_fixtures.CleanRRPolicy(methodName="runTest");self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.book=self.fx.book;self.now=self.fx.now
        self.book[p.CAPITAL_KEY]={"starting_balance_usdt":500.0}

    def candidate(self,side=1,dist=.6,gain=1.2):
        c=self.fx.candidate(side=side,gain=gain,distance=dist)
        c.update(order_type="LIMIT",alpha_limit_strict=True,limit_ttl_min=60,
                 risk=dist,tick=.01,spread_cost_rate=.00045,
                 structural_stop=100.-side*(dist-.1),
                 signal_id="hf-margin:"+str(side)+":"+str(dist),signal_event_key="hf-margin-event:"+str(side)+":"+str(dist))
        c["contract_spec"].update(contractSize=.1,maxLeverage=10)
        self.fx.fx.fx.fx.native_target(c)
        c["liquidation_metadata"]["fields"]["riskLimitCustom"][0]["maxLeverage"]=10
        bid,ask=(100.01,100.02) if side==1 else (99.98,99.99)
        c.update(bid=bid,ask=ask,liquidation_mark=capture_mark(
            dict(symbol=c["symbol"],timestamp=self.now-100,bid1=bid,ask1=ask,fairPrice=(bid+ask)/2),self.now-100))
        anchor=100.-side*(dist-.1)
        hf.issue(c,anchor,self.now-900000,.1,anchor,self.now)
        self.assertTrue(hf.registered(c))
        return c

    def test_native_old_ceiling_vs_full_room_and_rollback(self):
        env={"HIGH_FREQ_PAPER":"true","ALFA_CLEAN_ECONOMICS_V2":"true",margin.FLAG:"false"}
        with patch.dict(os.environ,env),clean.cycle(True),hf.cycle(True):
            old_candidate=self.candidate(dist=.8,gain=2.5)
            old_z=p.size(old_candidate,self.book,primary_final=True)
            self.assertIsNotNone(old_z,old_candidate.get("alpha_execution_reason"))
            old_a=self.fx.fx.fx.fx.put(old_candidate,"PENDING_LIMIT",sizing=old_z)
            old_a.update(placed_ts=self.now,expires_ts=self.now+hf.TTL_MS,clean_profile=clean.PROFILE)
            self.assertTrue(p._valid_primary_leverage_record(old_a,old_z))
            self.assertNotIn(margin.KEY,old_z["primary_leverage_witness"])
            self.book[p.slot(old_candidate["symbol"])+"_active"]=None
            for side in (1,-1):
                c=self.candidate(side)
                off=deepcopy(c)
                self.assertIsNone(p.size(off,self.book,primary_final=True),"OLD100 should bind")
                self.assertEqual(off.get("alpha_execution_reason"),"ALFA_PRIMARY_NET_TP_LT_10")
                with patch.dict(os.environ,{margin.FLAG:"true"}):
                    original=deepcopy(self.book);z=p.size(c,self.book,primary_final=True)
                    self.assertIsNotNone(z,c.get("alpha_execution_reason"))
                    self.assertEqual(self.book,original)
                    self.assertGreater(z["v168_reserved_margin_usd"],100.)
                    self.assertLessEqual(z["v168_reserved_margin_usd"],500.)
                    self.assertEqual(z["primary_margin_ceiling_usdt"],500.)
                    self.assertLessEqual(z["risk_usd"],7.5)
                    self.assertGreater(z["portfolio_reserved_risk_usd"],7.5)
                    self.assertLessEqual(z["portfolio_reserved_risk_usd"],8.25)
                    self.assertGreaterEqual(z["v168_net_tp_usd"],10.)
                    self.assertLessEqual(z["v168_net_rr_usd"],5.)
                    self.assertLessEqual(z["v168_leverage"],10)
                    self.assertLessEqual(z["contracts"],3*z["reference_contracts"])
                    w=z["primary_leverage_witness"]
                    self.assertEqual(w[margin.KEY],margin.VERSION)
                    self.assertEqual(w["risk_exception"]["reason"],"MINIMAL_COST_OR_QUANTITY_STEP")
                    self.assertGreater(w["risk_exception"]["all_in_loss_usd"],7.5)
                    self.assertLess(w["risk_exception"]["strict_net_tp_usd"],10.)
                    self.assertTrue(p._valid_primary_leverage_record(old_a,old_z))
                    print("NATIVE_MARGIN_FIXTURE",side,"qty",z["contracts"]*z["contract_size"],"leverage",z["v168_leverage"],"reserved_margin",z["v168_reserved_margin_usd"],"gross_loss",z["risk_usd"],"all_in",z["portfolio_reserved_risk_usd"],"net_tp",z["v168_net_tp_usd"],"net_rr",z["v168_net_rr_usd"],"old",off.get("alpha_execution_reason"))
                    # Force native risk and same-side cap to bind independently.
                    with patch.object(p,"reservations",return_value=(0.,0.,450.)):
                        self.assertIsNone(p.size(deepcopy(c),self.book,primary_final=True))
                    with patch.object(p,"reservations",return_value=(7.2,0.,0.)):
                        self.assertIsNone(p.size(deepcopy(c),self.book,primary_final=True))
                    with patch.object(p,"side_heat",return_value=(1,.5)):
                        self.assertIsNone(p.size(deepcopy(c),self.book,primary_final=True))
                    a=self.fx.fx.fx.fx.put(c,"PENDING_LIMIT",sizing=z)
                    a.update(placed_ts=self.now,expires_ts=self.now+hf.TTL_MS,clean_profile=clean.PROFILE)
                    self.assertTrue(p._valid_primary_leverage_record(a,z))
                # OFF does not alter existing valid pending witness.
                saved=deepcopy(a)
                self.assertTrue(p._valid_primary_leverage_record(a,a["sizing"]))
                self.assertTrue(hf.retained_limit(a))
                self.assertIsNone(p.pending_policy_reason(a))
                self.assertEqual(a,saved)
                bad=deepcopy(a);bw=bad["sizing"]["primary_leverage_witness"];bw[margin.KEY]="unknown"
                bad["sizing"]["primary_leverage_witness_sha256"]=p._leverage_witness_digest(bw)
                self.assertFalse(p._valid_primary_leverage_record(bad,bad["sizing"]))
                bad=deepcopy(a);bw=bad["sizing"]["primary_leverage_witness"];bw["admission"]["available"]+=1
                bad["sizing"]["primary_leverage_witness_sha256"]=p._leverage_witness_digest(bw)
                self.assertFalse(p._valid_primary_leverage_record(bad,bad["sizing"]))
                self.book[p.slot(c["symbol"])+"_active"]=None
        self.assertTrue(p._valid_primary_leverage_record(old_a,old_z))


    def test_non_hf_native_policy_off_on_identical(self):
        c=self.fx.candidate(gain=2.04,distance=1.2)
        env={"HIGH_FREQ_PAPER":"false","ALFA_CLEAN_ECONOMICS_V2":"true",margin.FLAG:"false"}
        with patch.dict(os.environ,env),clean.cycle(True),hf.cycle(True):
            a=p.size(deepcopy(c),self.book,primary_final=True)
            self.assertIsNotNone(a)
            with patch.dict(os.environ,{margin.FLAG:"true"}):
                b=p.size(deepcopy(c),self.book,primary_final=True)
                self.assertEqual(a,b)
                self.assertEqual(b["primary_margin_ceiling_usdt"],100.)
                self.assertNotIn(margin.KEY,b["primary_leverage_witness"])


    def test_native_phase2_same_geometry_two_gets_and_retained_after_off(self):
        from decimal import Decimal
        import mexc_asset_dna_v171 as dna
        import mexc_multi_scanner as sc
        import atlas_intraday as pilot
        import alfa_alt_trend_pilot as trend
        import test_atlas_two_phase as phase2_fixtures
        from test_atlas_coexist_jit_deals import NOW
        from test_alfa_alt_trend_pilot import candidate as trend_candidate,frame
        from alfa_alt_trend_research import trend_verdict,STEP
        for side in (-1,1):
            fx=phase2_fixtures.Phase2Finalists(methodName="runTest");fx.setUp()
            fx.now=fx.fx.now=fx.fx.fx.NOW=NOW;fx.fx.fx.book["_v168_asof"]=NOW
            c=fx.fx.candidate("LIMIT",side=side)
            c.update(setup="SMC_ORDER_BLOCK",family="BREAKOUT_RETEST",stop=100.-side*.6,
                     risk=.6,tp=100.+side*.6,structural_stop=100.-side*.5,target_kind="SMC_PLACEHOLDER",
                     entry_fee_rate=.0002,exit_fee_rate=.0002,entry_slip_rate=0.,exit_slip_rate=.0001,
                     spread_cost_rate=.00045,funding_rate=0.,limit_ttl_min=60)
            c.pop(p.PRIMARY_TARGET_ORIGIN,None);c.pop(p.PRIMARY_TARGET_FROZEN,None)
            c["contract_spec"].update(contractSize=.1,maxLeverage=10)
            bid,ask=c["bid"],c["ask"];fx.fx.fx.liquidation_fixture(c)
            c["liquidation_metadata"]["fields"]["riskLimitCustom"][0]["maxLeverage"]=10
            c.update(bid=bid,ask=ask,liquidation_mark=capture_mark(
                dict(symbol=c["symbol"],timestamp=NOW-100,bid1=bid,ask1=ask,fairPrice=(bid+ask)/2),NOW-100))
            f=frame(side,side);f["asof"]=NOW//STEP*STEP
            ctx=trend_candidate(sym=c["symbol"],side=side,f=f,z60=side,z240=side)["v178_context"]
            ctx["residual"]["asof"]=f["asof"];ctx["alt_trend_v1"]=trend_verdict(f,side,ctx,NOW)
            c["v178_context"]=ctx
            step=900000;first=(NOW//step-7)*step
            tp=float(Decimal("100")+Decimal(side)*Decimal("1.2"))
            bars=[sc.Bar(first+i*step,100.,tp if i==2 and side==1 else 100.4,
                         tp if i==2 and side==-1 else 99.6,100.,1000.) for i in range(5)]
            series=([],[],bars,[],[])
            b=deepcopy(fx.fx.fx.book);b[p.CAPITAL_KEY]={"starting_balance_usdt":500.}
            scope={"book":b,"issued":{},"coexistence":True,"exclusive":False,
                   "nominal_ms":NOW,"two_phase":True,"jit_deals_refresh":True}
            token=pilot._SCOPE.set(scope)
            try:
                env={"HIGH_FREQ_PAPER":"true","ALFA_CLEAN_ECONOMICS_V2":"true",margin.FLAG:"true",
                     "ALFA_PAPER_CAT_A_GUARDS":"true","ALFA_CAT_A_MIN_NET_RR":"disabled",
                     "ALFA_CAT_A_RELATIVE_OPPOSED":"false"}
                with clean.cycle(True),patch.dict(os.environ,env),hf.cycle(True):
                    hf.issue(c,100.-side*.5,NOW-900000,.1,100.-side*.5,NOW)
                    self.assertTrue(hf.registered(c))
                    targets=p.potential_targets(c,series,NOW,clean_primary=True,high_freq=True)
                    self.assertEqual(len(targets),1,targets)
                    cand=dna.tag(targets[0]);self.assertEqual(cand["tp"],tp)
                    self.assertEqual(cand[p.PRIMARY_TARGET_ORIGIN],"NATIVE_BASE")
                    trend.annotate_pass(cand,NOW)
                    self.assertIsNone(clean.gross_reason(cand))
                    self.assertTrue(pilot.phase_two_authorized(cand,NOW,NOW+300))
                    with patch.dict(os.environ,{margin.FLAG:"false"}):
                        # Unfunded preview cannot consume network, even if
                        # caller supplied detached fixture authority.
                        old=deepcopy(cand);self.assertIsNone(p.size(old,b,primary_final=True))
                        self.assertFalse(p.positions(b))
                    cyc,calls=fx.cycle(cand,authority=pilot.phase_two_authorized)
                    sel,book,rej=fx.fx.invoke(cand,cyc,old={},clock=NOW+310,book=b)
                    self.assertEqual(len(sel),1,(rej,cyc.report(),cand))
                    self.assertEqual(len(calls),2)
                    self.assertIn("/deals/",calls[0]);self.assertIn("/depth/",calls[1])
                    a,=p.positions(book);z=a["sizing"]
                    self.assertEqual(a["entry_profile"],hf.VERSION)
                    self.assertEqual(a["expires_ts"]-a["placed_ts"],hf.TTL_MS)
                    self.assertEqual(z["primary_leverage_witness"][margin.KEY],margin.VERSION)
                    self.assertGreater(z["v168_reserved_margin_usd"],100.)
                    self.assertLessEqual(z["v168_reserved_margin_usd"],500.)
                    self.assertLessEqual(z["portfolio_reserved_risk_usd"],8.25)
                    self.assertTrue(p._valid_primary_leverage_record(a,z))
                # Current runtime and margin flags no longer provide authority;
                # original settled margin witness remains valid after OFF.
                self.assertTrue(p._valid_primary_leverage_record(a,z))
                self.assertTrue(hf.retained_limit(a))
                self.assertIsNone(p.pending_policy_reason(a))
            finally:
                pilot._SCOPE.reset(token);fx.doCleanups()
