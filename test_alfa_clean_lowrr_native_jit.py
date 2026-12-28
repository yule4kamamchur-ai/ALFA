"""Independent generated source to native JIT admission: no exchange I/O."""
from copy import deepcopy
from unittest.mock import patch
from decimal import Decimal
import os
import alfa_clean_profile as clean,mexc_profit_v168 as p,mexc_asset_dna_v171 as dna,mexc_multi_scanner as sc
import alfa_primary_liquidation as liq,alfa_alt_trend_pilot as trend
import atlas_intraday as pilot
import test_atlas_two_phase as phase2_fixtures
from test_atlas_coexist_jit_deals import NOW
from test_alfa_alt_trend_pilot import candidate as trend_candidate,frame
from alfa_alt_trend_research import trend_verdict,STEP
import unittest

class NativeLowRRJIT(unittest.TestCase):
 def test_closed_m15_pivot_native_market_and_limit(self):
  for order in ('MARKET','LIMIT'):
   for side in (1,-1):
    fx=phase2_fixtures.Phase2Finalists(methodName='runTest');fx.setUp()
    fx.now=fx.fx.now=fx.fx.fx.NOW=NOW;fx.fx.fx.book['_v168_asof']=NOW
    c=fx.fx.candidate(order,side=side);c.update(setup='SMC_ORDER_BLOCK',family='BREAKOUT_RETEST',stop=100.-side*1.2,risk=1.2,tp=100.+side*1.2,target_kind='SMC_PLACEHOLDER',entry_fee_rate=.0002,exit_fee_rate=.0002,entry_slip_rate=0.,exit_slip_rate=.0001,spread_cost_rate=.0002,funding_rate=0.)
    c.pop(p.PRIMARY_TARGET_ORIGIN,None);c.pop(p.PRIMARY_TARGET_FROZEN,None)
    c['contract_spec'].update(contractSize=1.,maxLeverage=10)
    bid,ask=c['bid'],c['ask'];fx.fx.fx.liquidation_fixture(c);c['liquidation_metadata']['fields']['riskLimitCustom'][0]['maxLeverage']=10
    c.update(bid=bid,ask=ask,liquidation_mark=liq.capture_mark(dict(symbol=c['symbol'],timestamp=NOW-100,bid1=bid,ask1=ask,fairPrice=(bid+ask)/2),NOW-100))
    f=frame(side,side);f['asof']=NOW//STEP*STEP
    ctx=trend_candidate(sym=c['symbol'],side=side,f=f,z60=side,z240=side)['v178_context'];ctx['residual']['asof']=f['asof'];ctx['alt_trend_v1']=trend_verdict(f,side,ctx,NOW)
    c['v178_context']=ctx
    # Real closed M15 pivot, confirmed by one closed neighbour on each side.
    step=900000;first=(NOW//step-7)*step;tp=float(Decimal('100')+Decimal(side)*Decimal('2.04'))
    bars=[]
    for i in range(5):
     hi=tp if i==2 and side==1 else 100.4
     lo=tp if i==2 and side==-1 else 99.6
     bars.append(sc.Bar(first+i*step,100.,hi,lo,100.,1000.))
    # Source price at TP is unambiguously behind current decision timestamp.
    series=([],[],bars,[],[])
    b=deepcopy(fx.fx.fx.book)
    scope={'book':b,'issued':{},'coexistence':True,'exclusive':False,'nominal_ms':NOW,'two_phase':True,'jit_deals_refresh':True}
    token=pilot._SCOPE.set(scope)
    try:
     with clean.cycle(True),patch.dict(os.environ,{'ALFA_CLEAN_ECONOMICS_V2':'true','ALFA_PAPER_CAT_A_GUARDS':'true','ALFA_CAT_A_MIN_NET_RR':'disabled','ALFA_CAT_A_RELATIVE_OPPOSED':'false'}):
      targets=p.potential_targets(c,series,NOW,clean_primary=True); print('targets',order,side,[(q.get('tp'),q.get('rr'),q.get('primary_target_origin')) for q in targets])
      assert len(targets)==1 and targets[0]['tp']==tp and targets[0]['primary_target_origin']=='NATIVE_BASE'
      cand=dna.tag(targets[0]);trend.annotate_pass(cand,NOW)
      assert clean.gross_reason(cand) is None and pilot.phase_two_authorized(cand,NOW,NOW+300)
      cyc,calls=fx.cycle(cand,authority=pilot.phase_two_authorized)
      sel,b,rej=fx.fx.invoke(cand,cyc,old={},clock=NOW+310,book=b)
      print('selected',len(sel),'calls',len(calls),'reject',rej)
      assert len(sel)==1 and len(calls)==2
      a,=p.positions(b);assert p._valid_primary_leverage_record(a,a['sizing'])
      print('PASS',a['order_type'],a['side'],a['entry'],a['stop'],a['tp'],a['sizing']['v168_net_tp_usd'],a['sizing']['portfolio_reserved_risk_usd'])
    finally:pilot._SCOPE.reset(token);fx.doCleanups()
