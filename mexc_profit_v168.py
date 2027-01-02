"""Independent PAPER money geometry 5/7. No private orders, no retroactive migration.
Two unprotected OPEN or PENDING_LIMIT risks at a time; protected OPENs retain margin.
Historical transfer is weak evidence; exact-policy shadow probes remain distinct.
"""
from __future__ import annotations
import math, os, json, hashlib, time
from decimal import Decimal
import alfa_primary_liquidation as liquidation
import alfa_primary_alt_horizon as alt_horizon
import mexc_universe_v1718 as universe
import mexc_manual_v17165 as manual
import mexc_paper_session_reset as paper_session
import alfa_clean_profile as clean_profile
import alfa_clean_path_diag as clean_diag
import alfa_high_freq_paper as hf
import alfa_hf_next_structural_tp as next_tp
import alfa_hf_owner_gates as hf_gates
import alfa_hf_long_btc_gate as hf_btc_gate
import alfa_hf_funded_margin as hf_margin
import alfa_evaluation_epoch as evaluation_epoch
import alfa_capital_adjustment400 as capital400
from mexc_risk_v172 import (MAX_LEVERAGE, MIN_LEVERAGE, MAX_RISK,
    REFERENCE_MAX_RISK, REFERENCE_BALANCE, RISK_SCALE, TRADE_ALLOCATION)
from copy import deepcopy
import mexc_profit_v167 as prev
import mexc_supertrend_v166 as st
import mexc_entry_v1683 as entries
import mexc_potential_v1684 as potential
import alfa_ict_paper as ict
import alfa_ict_reason_diag as ict_reason_diag
import mexc_setups_v1684 as setups
import mexc_shadow_quota_v1685 as quota
import mexc_smc_v1686 as smc
import mexc_confluence_v170 as confluence
import mexc_early_v1687 as early
import mexc_decision_v1688 as decision
import mexc_asset_dna_v171 as dna
import mexc_pending_priority as pending_priority
import mexc_signal_gate_v176 as gate
import mexc_btc_impulse_v175 as v175
import mexc_paired_entry_v178 as paired
import mexc_setup_optimizer_v179 as optimizer
import mexc_rehabilitation_v180 as rehab
from alfa_decision_audit import CycleAudit
import alfa_candidate_receipts_v2 as candidate_v2
import alfa_market_receipt_provenance as market_receipts
import alfa_alt_target_receipt_provenance as alt_receipts
import alfa_dna_pre_cap_receipts as dna_pre_cap
import alfa_funded_pre_cap_receipt as funded_pre_cap
import alfa_target_pre_ref_receipts as target_pre_ref
import alfa_relative_research as relative_research
import alfa_alt_trend_research as alt_trend
import alfa_alt_trend_pilot as alt_trend_pilot
import alfa_target10 as target10_audit
import alfa_target10_adaptive as adaptive
import alfa_target10_shadow as independent_shadow
import alfa_paper_entry_guards_cat_a as cat_a
from mexc_microstructure_v164 import fresh as flow_fresh
from mexc_direction import closed_prefix
from mexc_equity_v165 import equity
from mexc_geometry import POLICY, directional_round
from mexc_opportunity import MODEL_SCHEMA, cost_r, funding_accrual
from mexc_portfolio_intelligence import size as contract_size

PROFILE='V168_PROFIT_5_7'
ORIGINAL_ROUTES=('ST_M15_CONTROL','RETEST_12','MEMORY_RETEST','LIQUIDITY_SWEEP')
ROUTES=ORIGINAL_ROUTES+entries.ROUTES+smc.ROUTES+early.ROUTES+setups.ROUTES
RESEARCH_ROUTES=()
ALL_ROUTES=ROUTES+RESEARCH_ROUTES
# The original _1 schema mixed target policies in the supplied v16.8.1 patch.
# Keep it recognized for funding/settlement of existing positions, never as exact new evidence.
OLD_SCHEMAS=tuple('MEXC_V168_'+r+'_1' for r in ORIGINAL_ROUTES)
TP_BANDS=('BASE','EXT_30','EXT_35','EXT_40')

def _quiet_hours_window():
    enabled = os.getenv('BZU_QUIET_HOURS_ENABLED', 'true').lower() in ('true', '1', 'yes')
    try:
        start_h = int(os.getenv('BZU_QUIET_START_HOUR', '0')) % 24
        end_h = int(os.getenv('BZU_QUIET_END_HOUR', '7')) % 24
    except ValueError:
        start_h, end_h = 0, 7
    return enabled, start_h, end_h


def _bval(b, k_short, k_long, idx):
    if isinstance(b, dict):
        v = b.get(k_short)
        return v if v is not None else b.get(k_long)
    return b[idx]


def _bar_dir(bars, side, n=3):
    if not isinstance(bars, list) or len(bars) < n + 1:
        return None
    try:
        closes = [float(_bval(b, 'c', 'close', 4)) for b in bars[-(n + 1):]]
    except (TypeError, ValueError, IndexError):
        return None
    if not closes or closes[0] <= 0:
        return None
    move = (closes[-1] - closes[0]) / closes[0]
    opp_bars = sum(1 for i in range(1, len(closes)) if side * (closes[i] - closes[i - 1]) < 0)
    if side * move < -0.0015 and opp_bars >= max(2, n - 1):
        return -1
    if side * move < 0 or opp_bars >= max(2, n - 1):
        return 0
    return 1


def _bar_structure_break(bars, side, lookback=6):
    if not isinstance(bars, list) or len(bars) < lookback + 2:
        return 0
    try:
        prev = bars[-(lookback + 1):-1]
        last_c = float(_bval(bars[-1], 'c', 'close', 4))
        if side == 1:
            lvl = min(float(_bval(b, 'l', 'low', 3)) for b in prev)
            return 2 if last_c < lvl else (1 if last_c <= lvl * 1.002 else 0)
        lvl = max(float(_bval(b, 'h', 'high', 2)) for b in prev)
        return 2 if last_c > lvl else (1 if last_c >= lvl * 0.998 else 0)
    except (TypeError, ValueError, IndexError):
        return 0


def update_reversal_risk(a, btc_macro, now_ms, inst=None):
    if not isinstance(a, dict) or a.get('phase') == 'PENDING_LIMIT':
        return None
    m15_ts = (int(now_ms) // 900000) * 900000
    if a.get('v177_reversal_risk_ts') == m15_ts and a.get('v177_reversal_risk') is not None and a.get('v177_reversal_risk_v') == 2:
        return int(a['v177_reversal_risk'])
    s = int(a.get('side') or 1)
    dec = a.get('v1715_decision') or {}
    run = a.get('v1713_runner_state') or {}
    d5 = dec.get('m5_direction')
    d15 = dec.get('m15_direction')
    dh = dec.get('h1_direction')
    imp = str(dec.get('impulse') or run.get('impulse') or '')
    st = str(dec.get('state') or '')
    rsn = str(dec.get('reason') or '')

    # Fallback directly to closed M5/M15 candles when v1715_decision is absent
    c5 = (inst or {}).get('candles_5m') if isinstance(inst, dict) else None
    c15 = (inst or {}).get('candles_15m') if isinstance(inst, dict) else None
    if d5 is None:
        d5 = _bar_dir(c5, s, n=4)
    if d15 is None:
        d15 = _bar_dir(c15, s, n=3)

    score = 0
    # 1) Short-term momentum (M5, max 25)
    if d5 == -1 or imp in ('REVERSAL_RISK', 'EXHAUSTED'):
        score += 25
    elif d5 == 0 or imp == 'WEAKENING':
        score += 12
    # 2) Working TF structure (M15/H1, max 25)
    if d15 == -1:
        score += 25
    elif d15 == 0 and dh == -1:
        score += 18
    elif d15 == 0:
        score += 10
    # 3) Structure break / decision state (max 20)
    if st == 'EXIT' or rsn in ('STRUCTURE_BREAK', 'LOCAL_REVERSAL_CONFIRMED', 'THESIS_INVALIDATED'):
        score += 20
    elif st == 'REVIEW' and rsn == 'STRUCTURE_AT_RISK':
        score += 12
    else:
        brk = _bar_structure_break(c15, s, lookback=6)
        if brk == 2:
            score += 20
        elif brk == 1:
            score += 10
    # 4) Position drawdown from peak or entry (max 15)
    peak = float(a.get('peak_r') or 0.0)
    cur_r = float(a.get('pnl_r') or 0.0)
    if peak >= 0.7:
        lost = (peak - cur_r) / peak
        if lost >= 0.5:
            score += 15
        elif lost >= 0.3:
            score += 8
    elif cur_r <= -0.5:
        score += 15
    elif cur_r <= -0.2 or (peak >= 0.3 and cur_r < 0):
        score += 10
    elif cur_r < 0:
        score += 5
    # 5) BTC headwind (max 15) — read real btc_macro.pressure keys first
    bm = btc_macro if isinstance(btc_macro, dict) else {}
    bp = bm.get('pressure') if isinstance(bm.get('pressure'), dict) else {}
    r15 = bp.get('ret_15m')
    r1h = bp.get('ret_1h')
    if r15 is None:
        r15 = bm.get('btc_ret_15m_pct')
    if r1h is None:
        r1h = bm.get('btc_ret_1h_pct')
    if r15 is None and isinstance(bm.get('metrics'), dict):
        r15 = bm['metrics'].get('btc_ret_15m_pct')
        r1h = bm['metrics'].get('btc_ret_1h_pct')
    opp15 = isinstance(r15, (int, float)) and s * float(r15) < 0
    opp1h = isinstance(r1h, (int, float)) and s * float(r1h) < 0
    if opp15 and opp1h:
        score += 15
    elif opp15:
        score += 8
    val = int(max(0, min(100, round(score))))
    a['v177_reversal_risk'] = val
    a['v177_reversal_risk_ts'] = m15_ts
    a['v177_reversal_risk_v'] = 2
    hist = a.setdefault('v177_risk_history', [])
    if not hist or hist[-1].get('ts') != m15_ts:
        hist.append({'ts': m15_ts, 'risk': val})
        if len(hist) > 12:
            del hist[:-12]
    return val

def is_quiet_hours(now_ms):
    enabled, start_h, end_h = _quiet_hours_window()
    if not enabled or start_h == end_h:
        return False
    from datetime import datetime
    from zoneinfo import ZoneInfo
    h = datetime.fromtimestamp(int(now_ms) / 1000, tz=ZoneInfo('Europe/Kyiv')).hour
    if start_h < end_h:
        return start_h <= h < end_h
    return h >= start_h or h < end_h

def entry_quiet_hours(now_ms):
    # Do not change the general quiet-hours or existing-order expiry policy.
    import atlas_intraday as pilot
    return is_quiet_hours(now_ms) and not pilot.entry_24h(now_ms)

def cap_night_limit(active):
    """Expire an unfilled primary LIMIT strictly before the next quiet window.

    Use the placement time rather than the current scan: a delayed scanner
    must never replay a fill after midnight. A bar ending exactly at midnight
    has no precise execution timestamp and is conservatively not a fill.
    """
    from atlas_intraday import entry24_record
    if entry24_record(active):return
    enabled, start_h, end_h = _quiet_hours_window()
    if not enabled or start_h == end_h or active.get('phase') != 'PENDING_LIMIT' or active.get('opened_ts') is not None:
        return
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    placed, expires = active.get('placed_ts'), active.get('expires_ts')
    if type(placed) is not int:
        return
    if type(expires) is not int:
        expires = placed + 8 * 60000
    local = datetime.fromtimestamp(placed / 1000, tz=ZoneInfo('Europe/Kyiv'))
    if is_quiet_hours(placed):
        cutoff = placed
    else:
        start = local.replace(hour=start_h, minute=0, second=0, microsecond=0)
        if start <= local:
            start += timedelta(days=1)
        cutoff = int(start.timestamp() * 1000) - 1
    if expires >= cutoff:
        active['expires_ts'] = cutoff
        active['alfa_night_expiry_ts'] = cutoff


def schema_for(route,band):return 'MEXC_V168_'+route+'_2_'+band
DYNAMIC_BANDS=('EXT_50','EXT_60','EXT_80','EXT_120','EXT_TAIL')
SCHEMAS=tuple(schema_for(r,b) for b in TP_BANDS+DYNAMIC_BANDS for r in ALL_ROUTES)+OLD_SCHEMAS
# New policy variants do not borrow the original route/target history.
def potential_schema(route,band,variant='STRUCTURE'):
    return 'MEXC_V1684_'+route+'_'+band+'_'+variant
SCHEMAS+=tuple(potential_schema(r,b,v) for r in ALL_ROUTES for b in TP_BANDS+DYNAMIC_BANDS for v in ('STRUCTURE','LIMIT','M15','H1','H4','SMC_ORDER_BLOCK','SMC_FVG','SMC_ACCUMULATION','SMC_SWEEP_MSS','MEASURED_MOVE'))

SCHEMAS+=tuple(prefix+cls+"_"+r+"_"+b for prefix in ("MEXC_V171_",dna.SCHEMA_PREFIX) for cls in ("OIL","METAL","ALT") for r in ROUTES for b in TP_BANDS+DYNAMIC_BANDS)
# Retained native ICT positions keep their exact schema after flag rollback.
SCHEMAS+=tuple(dna.SCHEMA_PREFIX+'ALT_'+r+'_'+b for r in ict.ROUTES for b in TP_BANDS+DYNAMIC_BANDS)

DAY=86400000
MIN_RISK=0.0
INITIAL_BALANCE=100.  # default for a genuinely new ledger; never reset existing cash
MAX_POSITIONS=len(universe.ACTIVE_SYMBOLS)  # one position per active symbol
MAX_UNPROTECTED=2
PORTFOLIO_RISK=MAX_RISK
COLLATERAL_SLOTS=MAX_UNPROTECTED+1  # leave room for a replacement after profit lock
POSITION_MARGIN=33.33  # legacy/isolated allocation only; never primary adaptive
PRIMARY_ADAPTIVE_MARGIN=100.00  # upper bound; actual funded free collateral is binding
PRIMARY_ALLOCATION_MODE='PRIMARY_ADAPTIVE_FUNDED_COLLATERAL_V1'
TARGET10_MARGIN=65.00  # experimental collateral incl. stressed costs
TARGET10_NET_TP=10.00

def target10_enabled():
    policy=independent_shadow.current_policy()
    if policy is not None:return policy=='B'
    return os.getenv('ALFA_PAPER_TARGET10','false').lower() == 'true'

def position_margin_limit():
    if target10_enabled():return TARGET10_MARGIN
    return PRIMARY_ADAPTIVE_MARGIN if independent_shadow.current_policy() is None else POSITION_MARGIN
TRADE_RISK=PORTFOLIO_RISK/MAX_UNPROTECTED
ALLOCATION_POLICY='ALFA_TWO_RISK_SLOTS_V1'
CAPITAL_KEY='v172_capital' 
PRIMARY_MIN_NET_TP=10.  # Mandatory funded-position floor, independent of experimental margin pilot.
PRIMARY_MAX_NET_RR=5.00
PRIMARY_LEGACY_MAX_NET_RR=2.50
PRIMARY_MIN_GROSS_RR=2.00
PRIMARY_FUNDED_ECONOMICS_POLICY='ALFA_PRIMARY_ACTUAL_FUNDED_V1'
CLEAN_FUNDED_ECONOMICS_POLICY='ALFA_PRIMARY_CLEAN_TARGET_RISK_V1'
CLEAN_ECONOMICS_V2_POLICY='ALFA_PRIMARY_CLEAN_COST_ROUNDING_V2'

def _active_gross_reason(c):
    if _primary_budget_enabled() and clean_profile.structural_scope(c):
        return clean_profile.gross_reason(c)
    return _primary_final_gross_reason(c.get('entry'),c.get('stop'),c.get('tp'),c.get('side'))

def _exception_proof(c,z,strict,loss_cost,gain_cost):
    # Strict counterfactual uses identical native caps, margin and quantity step.
    # Never increase risk to get a larger profit once the floor is met.
    per=int(c['side'])*(float(c['tp'])-float(c['entry']))-gain_cost
    q=z['qty'];step=z['contract_step']*z['contract_size']
    strict_net=strict['qty']*per if strict else None
    if (strict is None or strict_net>=PRIMARY_MIN_NET_TP or z['risk_usd']>TRADE_RISK
            or not TRADE_RISK<z['reserve_usd']<=clean_profile.EXCEPTION_CAP_USD
            or q*per<PRIMARY_MIN_NET_TP or (q-step)*per>=PRIMARY_MIN_NET_TP):return None
    return dict(reason='MINIMAL_COST_OR_QUANTITY_STEP',gross_loss_usd=z['risk_usd'],
                loss_cost_usd=q*loss_cost,all_in_loss_usd=z['reserve_usd'],cap_usd=clean_profile.EXCEPTION_CAP_USD,
                strict_contracts=strict['contracts'],strict_net_tp_usd=strict_net)


def _primary_final_gross_reason(entry,stop,tp,side):
    # Exact native decimal geometry, not rounded/displayed RR or risk proxy.
    if type(side) is not int or side not in (-1,1) or not all(type(x) in (int,float) and math.isfinite(x) and x>0 for x in (entry,stop,tp)):
        return 'ALFA_PRIMARY_GROSS_RR_UNKNOWN'
    e,sl,t=map(lambda x:Decimal(str(x)),(entry,stop,tp));risk=side*(e-sl);gain=side*(t-e)
    if risk<=0 or gain<=0:return 'ALFA_PRIMARY_GROSS_RR_UNKNOWN'
    return 'ALFA_PRIMARY_GROSS_RR_LT_2_00' if gain<Decimal(str(PRIMARY_MIN_GROSS_RR))*risk else None

def _primary_final_rr_reason(planned,net_tp):
    if not all(type(x) in (int,float) and math.isfinite(x) and x>0 for x in (planned,net_tp)):
        return 'ALFA_PRIMARY_NET_RR_UNKNOWN'
    rr=net_tp/planned
    if not math.isfinite(rr) or rr<=0:return 'ALFA_PRIMARY_NET_RR_UNKNOWN'
    return 'ALFA_PRIMARY_NET_RR_GT_5_00' if rr>PRIMARY_MAX_NET_RR else None

def _observe_depth_target(counts, snapshot, actual_ms, *, symbol=None, nominal_ms=None):
    """Strict 2s aggregate and same-observation per-symbol age decomposition.
    Source-to-receive is not network RTT. No raw clock, price or ID is emitted.
    """
    counts['targets']+=1
    bucket=None
    if (type(symbol) is str and 5<len(symbol)<=29 and symbol.endswith('_USDT')
        and symbol[:-5].isascii() and symbol[:-5].isalnum() and symbol==symbol.upper()):
        by=counts.setdefault('by_symbol',{})
        if symbol in by or len(by)<10:
            bucket=by.setdefault(symbol,{'targets':0,'fresh':0,'stale':0,'unknown':0,'max_age_ms':None,
                'phase_observed':0,'phase_unknown':0,'worst_age_breakdown':None})
            bucket['targets']+=1
    snap=snapshot if type(snapshot) is dict else {}
    ts=snap.get('depth_ts');received=snap.get('depth_received_ts')
    if not all(type(x) is int for x in (ts,received,actual_ms)) or not 0<ts<=received<=actual_ms:
        counts['unknown']+=1
        if bucket is not None:bucket['unknown']+=1;bucket['phase_unknown']+=1
        return
    age=actual_ms-ts;status='fresh' if age<=2000 else 'stale'
    counts[status]+=1
    counts['max_age_ms']=max(counts['max_age_ms'] or 0,age)
    if bucket is None:return
    bucket[status]+=1
    known=type(nominal_ms) is int and received<=nominal_ms<=actual_ms
    bucket['phase_observed' if known else 'phase_unknown']+=1
    # Keep the breakdown for one identical worst-age observation, never
    # combine maxima from different targets or call this network RTT.
    if bucket['max_age_ms'] is None or age>bucket['max_age_ms']:
        bucket['max_age_ms']=age
        bucket['worst_age_breakdown']={'age_ms':age,'source_to_receive_ms':received-ts,
            'receive_to_target_ms':actual_ms-received,'age_at_nominal_ms':nominal_ms-ts if known else None,
            'target_minus_nominal_ms':actual_ms-nominal_ms if known else None}
OWNER_CANCEL_SUI_ID="SUI_USDT:1:SMC_ORDER_BLOCK:300000:1798010400000:LIMIT:DNA:0.5594"
OWNER_CANCEL_SUI_PLACED=1798010765529
OWNER_CANCEL_SUI_REQUESTED=1798010950000
REFERENCE_MIN_TP=7.
MIN_TP=REFERENCE_MIN_TP  # reference economics, NOT a new dollar target
MIN_STOP=.002
MAX_RR=4.0  # legacy helper only; current structural targets have no fixed R ceiling
EXTRA_SLIP=.0004  # planning reserve, not a guarantee
MIN_FUND=.0006
GOOD_FUND='FUNDING_SETTLED_RATE_MARK_PROXY'

def enabled():return os.getenv('BZU_V168_PAPER','false').lower() in ('true','1','yes')
def drain_h1():return os.getenv('BZU_V168_H1_DRAIN','false').lower() in ('true','1','yes')
def slot(sym):return 'v168_'+sym.lower()
def rows(b,suffix):return prev.rows(b,suffix)
def positions(b):
    slots=universe.slots(b,[slot(sym) for sym in universe.ACTIVE_SYMBOLS])
    return [b[k+'_active'] for k in slots if b.get(k+'_active')]
def route(c):
    if c.get('setup') in ict.ROUTES:return ict.canonical(c)
    if c.get('setup') in entries.ROUTES+smc.ROUTES+early.ROUTES+setups.ROUTES+RESEARCH_ROUTES:return c['setup']
    if c.get('setup')=='SUPERTREND_M15_M1_PULLBACK':return ROUTES[0]
    if c.get('research_variant') in ROUTES[1:3] and c.get('family')=='BREAKOUT_RETEST':return c['research_variant']
    if c.get('family')=='LIQUIDITY_SWEEP' and not c.get('research_variant'):return ROUTES[3]
    return None

# Owner-authorized PAPER-only pilot, frozen from the 2026-12-22 10:24
# Kyiv historical model snapshot. Not a validated forward profit claim.
WEAK_ROUTE_PAPER_V1=frozenset(('EARLY_TREND_M1','LOCAL_M1_IGNITION','SMC_ACCUMULATION','RETEST_12'))
WEAK_ROUTE_PAPER_REASON='ALFA_WEAK_ROUTE_PAPER_V1'

def weak_route_paper_pool(candidates, *, private_policy):
    """Veto new primary admissions only; leave isolated books and probes intact."""
    active=private_policy is None
    kept=[]; reasons={}; blocked={}
    for c in candidates:
        name=c.get('v167_route')
        if active and name in WEAK_ROUTE_PAPER_V1:
            reasons[id(c)]=WEAK_ROUTE_PAPER_REASON
            blocked[name]=blocked.get(name,0)+1
        else:
            kept.append(c)
    return kept,reasons,dict(version=WEAK_ROUTE_PAPER_REASON,
                             mode='PAPER_ENTRY_FILTER' if active else 'DISABLED_IN_SHADOW',
                             checked=len(candidates) if active else 0,
                             blocked=sum(blocked.values()),blocked_by_route=blocked,
                             admitted=0,excluded_routes=sorted(WEAK_ROUTE_PAPER_V1))

def starting_balance(book):
    return float(book.get(CAPITAL_KEY,{}).get('starting_balance_usdt',INITIAL_BALANCE))

def account_equity(book):
    # Old default $100, but do not create or erase cash in an already-established session.
    offset=float(book.get(CAPITAL_KEY,{}).get('pre_upgrade_realised_usdt',0.))
    session=book.get(paper_session.KEY)
    if isinstance(session,dict) and session.get('id')==paper_session.RESET_ID_V3:
        # Cancel the exactly matching all-time realized baseline before
        # adding the new seed. (500-offset)+realized can lose one ULP even
        # when the post-cutover realized delta and actual exposure are zero.
        # Preserve the strict zero-MDD guard; no rounding or loss suppression.
        cash_delta,marked_delta=equity(book,initial=-offset)
        seed=starting_balance(book)
        if capital400.KEY not in book:return seed+cash_delta,seed+marked_delta
        adjustment=capital400.offset(book)
        return seed+cash_delta+adjustment,seed+marked_delta+adjustment
    cash,marked=equity(book,initial=starting_balance(book)-offset)
    if capital400.KEY not in book:return cash,marked
    adjustment=capital400.offset(book)
    return cash+adjustment,marked+adjustment

PRIMARY_MAX_LEVERAGE=10
PRIMARY_LEVERAGE_POLICY='ALFA_PRIMARY_ADAPTIVE_LEVERAGE_1_10_V2'

def _primary_budget_enabled():
    return independent_shadow.current_policy() is None and not target10_enabled()

def budget(book,*,primary=None):
    # Portfolio collateral uses funded cash, capped by marked equity. Do not
    # spend unrealised gains; protected OPENs continue to reserve collateral.
    bal,mark=account_equity(book);capital=max(0.,min(bal,mark)) if math.isfinite(bal) and math.isfinite(mark) else 0.
    max_lev=PRIMARY_MAX_LEVERAGE if (primary if primary is not None else _primary_budget_enabled()) else MAX_LEVERAGE
    return dict(deposit_usdt=capital,equity_usdt=mark if math.isfinite(mark) else None,balance_usdt=bal if math.isfinite(bal) else None,risk_pct=100*PORTFOLIO_RISK/TRADE_ALLOCATION,risk_usd=min(MAX_RISK,capital),notional_usd=max_lev*capital,max_leverage=float(max_lev),min_leverage=MIN_LEVERAGE,max_positions=MAX_POSITIONS,position_margin_usdt=position_margin_limit(),max_trade_risk_usdt=TRADE_RISK,portfolio_risk_usdt=PORTFOLIO_RISK,collateral_slots=COLLATERAL_SLOTS,risk_scale=RISK_SCALE,initial_balance_usdt=starting_balance(book))

def funding_rate_reserve(c):
    f=float(c.get('funding_rate') or 0.)
    if not math.isfinite(f):return math.inf
    # Adverse funding stress: up to 18 hourly events over lifecycle's 18h horizon.
    return max(MIN_FUND,18*max(0.,int(c['side'])*f))

def price_cost(c,exit_price,fund_rate):
    return cost_r(c,exit_price,partial=False)*float(c['risk'])+EXTRA_SLIP*max(float(c['entry']),exit_price)+fund_rate*float(c['entry'])

def locked_profit(a,now):
    """Strictly positive modeled net at effective SL, verified in this scan.
    Entry-bar ambiguity is historical PAPER fill quality, not a new data gap.
    Never use an unobserved, stale, future or merely break-even stop to free risk.
    """
    try:
        if (a.get('phase')!='OPEN' or a.get('v168_checked_ts')!=now or
                a.get('funding_status')!=GOOD_FUND or a.get('data_gap') or
                a.get('quality') not in ('OBSERVED_M1','AMBIGUOUS_LIMIT_FILL','PARTIAL_ENTRY_BAR') or
                not a.get('be_armed') or a.get('tp1_hit')):return None
        opened=a['opened_ts'];effective=a['stop_effective_ts'];cursor=a['processed_until_ts'];qt=a['v168_checked_quote_ts']
        if not all(type(v) is int for v in (opened,effective,cursor,qt,now)) or not opened<effective<=cursor<=qt<=now or now-qt>60000 or now-cursor>120000:return None
        z=a['sizing'];e=float(a['entry']);stop=float(a['stop']);n=float(z['position_usdt']);quote=float(a['v168_checked_quote']);side=int(a['side']);fund=float(z['v168_funding_reserve_rate']);risk=float(a['risk']);accrued=float(a['funding_r'])
        if _primary_leverage_record_required(z) and not _valid_primary_leverage_record(a,z):return None
        if side not in (-1,1) or not all(math.isfinite(x) and x>0 for x in (e,stop,n,quote,risk)) or not all(math.isfinite(x) for x in (fund,accrued)) or fund<0 or side*(quote-stop)<=0:return None
        # Same stressed cost convention as admission, including accrued funding debits.
        # Funding credits do not count toward the proof of profit protection.
        net=n/e*(side*(stop-e)-price_cost(a,stop,fund)-max(0.,accrued)*risk)
        return net if math.isfinite(net) and net>1e-8 else None
    except (KeyError,TypeError,ValueError,OverflowError,ZeroDivisionError):return None


def _primary_leverage_record_required(z):
    try:
        proof=z.get('primary_liquidation_proof')
        return (float(z.get('v168_leverage',0.))>MAX_LEVERAGE or
            any(k in z for k in ('primary_leverage_policy','primary_leverage_witness','primary_leverage_witness_sha256')) or
            isinstance(proof,dict) and 'leverage_policy' in proof)
    except (TypeError,ValueError,OverflowError):return True


def _leverage_witness_digest(witness):
    return hashlib.sha256(json.dumps(witness,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _leverage_witness(c,z,lev,now,f,admission,*,min_funded_risk=None,clean=False,clean_v2=False,exception=None,funded_margin_policy=None):
    # Public contemporaneous venue/quote and original economic inputs only.
    # Preserve all data needed to replay the actual admitted tier, not just a
    # mutable "passed" assertion. Deep-copy to isolate the stored decision.
    keys=('symbol','side','entry','stop','tp','risk','order_type','bid','ask',
          'signal_id','signal_event_key','funding_rate','fee_rate','slippage_rate',
          'entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate',
          'spread_cost_rate',PRIMARY_TARGET_ORIGIN,PRIMARY_TARGET_FROZEN,
          'liquidation_metadata','liquidation_mark','contract_spec')
    candidate={k:deepcopy(c[k]) for k in keys if k in c}
    candidate.setdefault('funding_rate',0.)
    if c.get(PRIMARY_TARGET_ORIGIN)=='ALTERNATIVE_BASE':
        for k in (alt_horizon.PROOF,alt_horizon.DIGEST,'v167_route','signal_known_ts','tick','target_kind','v168_tp_band'):
            candidate[k]=deepcopy(c[k])
        if alt_horizon.JIT_ORIGIN in c:candidate[alt_horizon.JIT_ORIGIN]=deepcopy(c[alt_horizon.JIT_ORIGIN])
    quantity={k:z[k] for k in ('contracts','qty','contract_size','contract_step',
                              'notional','risk_usd','reserve_usd')}
    witness=dict(policy=PRIMARY_LEVERAGE_POLICY,selected_leverage=lev,verified_ts=now,
                candidate=candidate,quantity=quantity,funding_reserve_rate=f,admission=deepcopy(admission),
                max_net_rr=PRIMARY_MAX_NET_RR,min_gross_rr=PRIMARY_MIN_GROSS_RR)
    if min_funded_risk is not None:
        candidate['v171_runner']=bool(c.get('v171_runner'))
        witness.update(funded_economics_policy=CLEAN_FUNDED_ECONOMICS_POLICY if clean else PRIMARY_FUNDED_ECONOMICS_POLICY,min_funded_risk=min_funded_risk)
    if clean_v2:
        for k in ('setup','family','v167_route','research_variant','v167_variant','target_kind','alpha_exit_policy','v178_context'):
            if k in c:candidate[k]=deepcopy(c[k])
        # Exact breakout proof fields are part of the historical candidate.
        for k in ('entry_model','v168_market_break_retest','trigger_tf','trigger_ts','signal_known_ts','tick'):
            if k in c:candidate[k]=deepcopy(c[k])
        if hf.KEY in c:
            candidate[hf.KEY]=deepcopy(c[hf.KEY]);candidate['limit_ttl_min']=c.get('limit_ttl_min')
        if next_tp.KEY in c:
            candidate[next_tp.KEY]=deepcopy(c[next_tp.KEY]);candidate['tp_mode']=c['tp_mode']
        witness.update(funded_economics_policy=CLEAN_ECONOMICS_V2_POLICY,min_gross_rr=1.70,
                       cost_proof=clean_profile.cost_proof(c),risk_exception=deepcopy(exception))
    if funded_margin_policy is not None:
        if not clean_v2 or funded_margin_policy!=hf_margin.VERSION or not hf_margin.authorized(c,clean=True,primary_adaptive=True,research=False):
            raise ValueError('invalid HF funded margin authority')
        witness[hf_margin.KEY]=funded_margin_policy
    return witness


def _bind_leverage_proof(proof,c,z,lev,now):
    return {**proof,'leverage_policy':PRIMARY_LEVERAGE_POLICY,
        'selected_leverage':lev,'symbol':c['symbol'],'side':int(c['side']),
        'entry':float(c['entry']),'initial_stop':float(c['stop']),'original_tp':float(c['tp']),
        'contracts':z['contracts'],'contract_size':z['contract_size'],
        'contract_step':z['contract_step'],'verified_ts':now}


def _valid_primary_leverage_record(a,z):
    """Replay the source-bound historical planning receipt at its original
    decision time. No fresh market lookup or revaluation of an existing order.
    This checks persisted data consistency; it is not an adversarial signature
    against replacement of the entire mutable ledger and all its hashes.
    """
    try:
        if z.get('primary_leverage_policy')!=PRIMARY_LEVERAGE_POLICY or z.get('primary_allocation_mode')!=PRIMARY_ALLOCATION_MODE or z.get('allocation_policy')!=ALLOCATION_POLICY:return False
        proof=z['primary_liquidation_proof'];w=z['primary_leverage_witness'];lev=z['v168_leverage']
        if type(lev) is not int or not 1<=lev<=PRIMARY_MAX_LEVERAGE or type(w) is not dict or type(proof) is not dict:return False
        legacy_keys={'policy','selected_leverage','verified_ts','candidate','quantity','funding_reserve_rate','admission'}
        cap_keys=legacy_keys|{'max_net_rr','min_gross_rr'}
        v2_keys=cap_keys|{'funded_economics_policy','min_funded_risk','cost_proof','risk_exception'}
        v2_receipt=(set(w) in (v2_keys,v2_keys|{hf_margin.KEY}) and
                    w.get('funded_economics_policy')==CLEAN_ECONOMICS_V2_POLICY)
        if hf_margin.KEY in w and not v2_receipt:return False
        funded_policy=set(w)==cap_keys|{'funded_economics_policy','min_funded_risk'} or v2_receipt
        if set(w)==legacy_keys:legacy_rr=True
        elif (set(w)==cap_keys or funded_policy) and type(w['max_net_rr']) in (int,float) and w['max_net_rr'] in (PRIMARY_LEGACY_MAX_NET_RR,PRIMARY_MAX_NET_RR) and type(w['min_gross_rr']) in (int,float) and w['min_gross_rr']==(1.70 if v2_receipt else PRIMARY_MIN_GROSS_RR):legacy_rr=False
        else:return False
        clean_receipt=funded_policy and w.get('funded_economics_policy') in (CLEAN_FUNDED_ECONOMICS_POLICY,CLEAN_ECONOMICS_V2_POLICY)
        if funded_policy and not v2_receipt and w.get('funded_economics_policy')==CLEAN_ECONOMICS_V2_POLICY:return False
        if clean_receipt and (a.get('clean_profile')!=clean_profile.PROFILE or w.get('min_funded_risk')!=0.):return False
        if funded_policy and not (w['funded_economics_policy'] in (PRIMARY_FUNDED_ECONOMICS_POLICY,CLEAN_FUNDED_ECONOMICS_POLICY,CLEAN_ECONOMICS_V2_POLICY) and w['max_net_rr']==PRIMARY_MAX_NET_RR and type(w['min_funded_risk']) in (int,float) and w['min_funded_risk'] in (0.,dna.RISK_TARGET)):return False
        if w['policy']!=PRIMARY_LEVERAGE_POLICY or type(w['selected_leverage']) is not int or w['selected_leverage']!=lev:return False
        if z['primary_leverage_witness_sha256']!=_leverage_witness_digest(w):return False
        now=w['verified_ts'];c=w['candidate'];qz=w['quantity'];f=w['funding_reserve_rate'];ad=w['admission']
        if type(now) is not int or now!=a['placed_ts'] or type(c) is not dict or type(qz) is not dict:return False
        if funded_policy:
            runner=c.get('v171_runner')
            if type(runner) is not bool or runner!=bool(a.get('v171_runner')):return False
            if clean_receipt:
                if not runner:return False
            elif (not runner and w['min_funded_risk']!=0.) or (runner and dna.asset_class(c['symbol'])=='ALT' and w['min_funded_risk']!=dna.RISK_TARGET):return False
        if set(qz)!= {'contracts','qty','contract_size','contract_step','notional','risk_usd','reserve_usd'}:return False
        # Preserve the original native geometry even after a valid trailing stop
        # or runner target move. Never substitute current mutable stop/TP.
        for k in ('symbol','side','order_type','signal_id','signal_event_key'):
            if c.get(k)!=a.get(k):return False
        if c['entry']!=a['entry'] or c['stop']!=a['initial_stop']:return False
        if c[PRIMARY_TARGET_ORIGIN]!=a.get(PRIMARY_TARGET_ORIGIN):return False
        if any(k in x for x in (c,a) for k in (next_tp.KEY,'tp_mode')):
            if (not v2_receipt or c.get(next_tp.KEY)!=a.get(next_tp.KEY) or c.get('tp_mode')!=a.get('tp_mode')
                    or not next_tp.valid(c,historical=True)):return False
        if c[PRIMARY_TARGET_ORIGIN]=='ALTERNATIVE_BASE':
            if legacy_rr or c.get(alt_horizon.DIGEST)!=a.get(alt_horizon.DIGEST) or not alt_horizon.historical_verified(c,now,opposing_zone=True):return False
            depth=a.get('primary_depth_admission') or {}
            if (alt_horizon.JIT_ORIGIN in c or depth.get('source_kind')=='REST_SYSTEM_JIT'
                    or depth.get('version')=='ALFA_PRIMARY_FINAL_DEPTH_JIT_V1' or 'alt_t0_sha256' in depth or 'alt_t1_sha256' in depth):
                if not alt_horizon.retained_jit_verified(a,c,now):return False
        elif c[PRIMARY_TARGET_ORIGIN] not in ('NATIVE_DETECTOR','NATIVE_BASE'):return False
        frozen=[c.get(k) for k in PRIMARY_TARGET_ID_FIELDS]
        if c[PRIMARY_TARGET_FROZEN]!=frozen or a.get(PRIMARY_TARGET_FROZEN)!=frozen:return False
        def equal(x,y):
            return (not isinstance(x,bool) and not isinstance(y,bool) and isinstance(x,(int,float)) and isinstance(y,(int,float)) and
                math.isfinite(x) and math.isfinite(y) and math.isclose(float(x),float(y),rel_tol=1e-9,abs_tol=1e-8))
        q,cs,step,e,sl,tp=(float(qz['contracts']),float(qz['contract_size']),float(qz['contract_step']),
                           float(c['entry']),float(c['stop']),float(c['tp']))
        side=c['side'];qty=float(Decimal(str(q))*Decimal(str(cs)))
        if type(side) is not int or side not in (-1,1) or not all(math.isfinite(v) and v>0 for v in (q,cs,step,e,sl,tp,qty)):return False
        risk=side*(e-sl)
        if risk<=0 or side*(tp-e)<=0 or not equal(c['risk'],risk) or not equal(a['risk'],risk):return False
        if not math.isclose(q/step,round(q/step),rel_tol=0.,abs_tol=1e-7):return False
        if not equal(qz['qty'],qty) or not equal(f,funding_rate_reserve(c)) or not equal(z['v168_funding_reserve_rate'],f):return False
        if not _primary_native_cost_known(c) or not _primary_native_cost_known(a):return False
        # Current retained order cost configuration must still match the
        # original admitted cost model; realised funding accrual is separate.
        loss_unit=price_cost(c,sl,f);gain_unit=price_cost(c,tp,f)
        loss_cost=qty*loss_unit;tp_cost=qty*gain_unit
        if not equal(loss_cost,qty*price_cost(a,sl,f)) or not equal(tp_cost,qty*price_cost(a,tp,f)):return False
        de,ds,dq=map(lambda x:Decimal(str(x)),(e,sl,qty))
        notional=float(dq*de);raw_risk=float(dq*abs(de-ds));raw_tp=qty*side*(tp-e)
        # Match contract_size's exact decimal rounding, and its input cost ratio.
        planned=float(dq*(abs(de-ds)+Decimal(str(loss_unit/(e+sl)))*(de+ds)))
        net_tp=qty*(side*(tp-e)-gain_unit)
        margin=notional/lev;reserved_margin=max(margin+loss_cost,margin+(notional/e)*loss_unit)
        exception=w.get('risk_exception') if v2_receipt else None
        if v2_receipt:
            if c.get(hf.KEY)!=a.get(hf.KEY):return False
            if clean_profile.final_reason(c,historical=True) or clean_profile.cost_proof(c)!=w['cost_proof'] or clean_profile.gross_reason(c):return False
            if any(c.get(k)!=a.get(k) for k in ('setup','family','v167_route','target_kind','alpha_exit_policy')):return False
            if exception is not None and (raw_risk>TRADE_RISK or not TRADE_RISK<planned<=clean_profile.EXCEPTION_CAP_USD):return False
        receipt_cap=clean_profile.EXCEPTION_CAP_USD if exception is not None else TRADE_RISK
        original_margin_ceiling=hf_margin.retained_ceiling(w,c,ad,v2_receipt=v2_receipt)
        if not (0<planned<=receipt_cap+1e-8 and net_tp>=PRIMARY_MIN_NET_TP and 0<reserved_margin<=original_margin_ceiling+1e-8):return False
        if funded_policy and planned<w['min_funded_risk']-1e-8:return False
        if legacy_rr:
            if net_tp/planned<cat_a.APPROVED_MIN_NET_RR:return False
        elif ((clean_profile.gross_reason(c) if v2_receipt else _primary_final_gross_reason(e,sl,tp,side)) or not math.isfinite(net_tp/planned)
                or not 0<net_tp/planned<=w['max_net_rr']):return False
        ledger_checks=(('contracts',q),('contract_size',cs),('contract_step',step),('position_usdt',notional),
            ('risk_usd',raw_risk),('target_profit_usd',raw_tp),('portfolio_reserved_risk_usd',planned),
            ('v168_margin_usd',margin),('v168_reserved_margin_usd',reserved_margin),
            ('v168_planned_loss_cost_usd',loss_cost),('v168_planned_tp_cost_usd',tp_cost),
            ('v168_net_tp_usd',net_tp),('v168_net_rr_usd',net_tp/planned))
        if any(not equal(z[k],v) for k,v in ledger_checks):return False
        if any(not equal(qz[k],v) for k,v in (('notional',notional),('risk_usd',raw_risk),('reserve_usd',planned))):return False
        if not all(math.isfinite(float(z[k])) for k in ('reference_contracts','risk_scale','primary_funded_free_collateral_usdt')):return False
        if not (0<z['reference_contracts'] and equal(z['risk_scale'],q/z['reference_contracts']) and 0<z['risk_scale']<=3.+1e-8 and reserved_margin<=z['primary_funded_free_collateral_usdt']+1e-8):return False
        if type(ad) is not dict or set(ad)!= {'funded','risk_cap','notional_cap','used_risk','used_notional','used_margin','available','risk_limit','allocation','reference_contracts','reference_leverage','scale_target','side_heat_mult'}:return False
        if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0 for v in ad.values()):return False
        if not (equal(ad['available'],max(0.,ad['funded']-ad['used_margin'])) and
            equal(ad['allocation'],min(original_margin_ceiling,ad['available'])) and
            (equal(ad['risk_limit'],min(receipt_cap,max(0.,ad['risk_cap']-ad['used_risk']))) or
             (clean_receipt and equal(ad['risk_limit'],min(clean_profile.TARGET_RISK_USD,TRADE_RISK,max(0.,ad['risk_cap']-ad['used_risk']))))) and
            ad['risk_cap']<=PORTFOLIO_RISK+1e-8 and ad['notional_cap']<=PRIMARY_MAX_LEVERAGE*ad['funded']+1e-8 and
            planned<=ad['risk_limit']+1e-8 and planned+ad['used_risk']<=ad['risk_cap']+1e-8 and
            reserved_margin<=ad['allocation']+1e-8 and reserved_margin+ad['used_margin']<=ad['funded']+1e-8 and
            notional+ad['used_notional']<=ad['notional_cap']+1e-8 and
            q<=ad['reference_contracts']*ad['scale_target']+1e-8 and 1<=ad['scale_target']<=3 and 0<ad['side_heat_mult']<=1 and
            equal(z['primary_funded_free_collateral_usdt'],ad['available']) and equal(z['deposit_usdt'],ad['allocation']) and
            equal(z['reference_contracts'],ad['reference_contracts']) and equal(z['reference_leverage'],ad['reference_leverage']) and
            equal(ad['reference_leverage'],min(MAX_LEVERAGE,float(c['contract_spec']['maxLeverage']))) and
            equal(z['side_heat_mult'],ad['side_heat_mult'])):return False
        # Independently reproduce the frozen reference and the original native
        # pre-venue quantity ceiling, including the retained side-heat multiplier.
        spec=c['contract_spec'];ref_cap=min(REFERENCE_BALANCE,ad['funded'])
        rlev=ad['reference_leverage']
        ref_nb=min(MAX_LEVERAGE*ref_cap,ref_cap/(1/rlev+loss_unit/e))
        ref,why=contract_size(e,sl,min(REFERENCE_MAX_RISK,ad['risk_cap'],ref_cap),ref_nb,
            loss_unit/(e+sl),spec,require_contract=True,min_risk_budget=0.)
        if ref is None or not (equal(ref['contracts'],ad['reference_contracts']) and
            equal(z['reference_deposit_usdt'],ref_cap) and equal(z['reference_planned_loss_usd'],ref['reserve_usd']) and
            equal(z['reference_net_tp_usd'],ref['qty']*(side*(tp-e)-gain_unit))):return False
        nb=min(max(0.,ad['notional_cap']-ad['used_notional']),ad['allocation']/(1/lev+loss_unit/e))
        ceiling,why=contract_size(e,sl,ad['risk_limit'],nb,loss_unit/(e+sl),
            {**spec,'maxVol':min(float(spec.get('maxVol') or math.inf),ref['contracts']*ad['scale_target'])},
            require_contract=True,min_risk_budget=0.)
        if ceiling is None:return False
        if exception is not None:
            # Reconstruct the identical strict quantity ceiling; exceptions
            # are unavailable on the same-side reduced allocation.
            if ad['side_heat_mult']!=1.:return False
            strict,why=contract_size(e,sl,min(TRADE_RISK,max(0.,ad['risk_cap']-ad['used_risk'])),nb,loss_unit/(e+sl),
                {**spec,'maxVol':min(float(spec.get('maxVol') or math.inf),ref['contracts']*ad['scale_target'])},require_contract=True,min_risk_budget=0.)
            if _exception_proof(c,qz,strict,loss_unit,gain_unit)!=exception:return False
        qcap=ceiling['contracts']
        if ad['side_heat_mult']<1.-1e-12:qcap=math.floor(qcap*ad['side_heat_mult']/step+1e-9)*step
        if q>qcap+1e-8 or not equal(z['max_leverage'],PRIMARY_MAX_LEVERAGE) or not equal(z['primary_margin_ceiling_usdt'],original_margin_ceiling):return False
        # Re-run the real public-venue verifier from immutable historical
        # source data at the same placement timestamp. This checks tier caps,
        # country limit, quantity, IMR/MMR/fee, opening bid/ask, mark freshness,
        # stressed equity, maintenance and cushion, with no current mark.
        reason,recomputed=liquidation.verify(c,qz,lev,now,price_cost,f,primary_leverage_cap=PRIMARY_MAX_LEVERAGE)
        if reason or recomputed is None:return False
        return _leverage_witness_digest(proof)==_leverage_witness_digest(_bind_leverage_proof(recomputed,c,qz,lev,now))
    except (KeyError,TypeError,ValueError,OverflowError,ZeroDivisionError,ArithmeticError):return False


def exposure(a,now):
    """Protected stop releases loss budget only; collateral and notional remain reserved."""
    try:
        z=a.get('sizing') or {}; e=float(a['entry']); n=float(z['position_usdt']); lev=float(z['v168_leverage']); qty=n/e
        if not all(math.isfinite(x) and x>0 for x in (e,n,lev,qty)):return math.inf,math.inf,math.inf
        if _primary_leverage_record_required(z) and not _valid_primary_leverage_record(a,z):return math.inf,math.inf,math.inf
    except (KeyError,TypeError,ValueError,OverflowError,ZeroDivisionError):return math.inf,math.inf,math.inf
    base=float(z['portfolio_reserved_risk_usd']); margin=n/lev+qty*price_cost(a,float(a.get('initial_stop',a['stop'])),float(z['v168_funding_reserve_rate']))
    if a.get('phase')=='PENDING_LIMIT':return base,n,margin
    s=int(a['side']); stop=float(a['stop']); fund=float(z['v168_funding_reserve_rate']); accrued=max(0.,float(a.get('funding_r',0.)))*float(a['risk'])
    loss=max(0.,qty*(s*(e-stop)+price_cost(a,stop,fund)+accrued))
    return (0. if locked_profit(a,now) is not None else max(base,loss)),n,margin


def reservations(book,now):
    e=[exposure(a,now) for a in positions(book)]
    return sum(x[0] for x in e),sum(x[1] for x in e),sum(x[2] for x in e)


def risk_slots(book,now,cap=None):
    cap=cap or budget(book);active=positions(book)
    unprotected=sum(locked_profit(a,now) is None for a in active)
    used,nom,margin=reservations(book,now)
    room=(used<cap['risk_usd'] and nom<cap['notional_usd'] and margin<cap['deposit_usdt'])
    free=max(0,min(MAX_UNPROTECTED-unprotected,MAX_POSITIONS-len(active))) if room else 0
    return dict(protected_count=len(active)-unprotected,unprotected_count=unprotected,free_slots=free)


def mark_risk_check(a,base,now):
    """Fresh side quote after the processed stop, not the generic last price."""
    try:
        qt=base['quote_ts'];q=float(base['bid' if int(a['side'])==1 else 'ask']);cursor=a['processed_until_ts']
        if (base.get('quote_valid') and type(qt) is int and type(cursor) is int and
                0<=now-qt<=60000 and 0<=now-cursor<=120000 and cursor<=qt and
                math.isfinite(q) and q>0):
            a.update(v168_checked_ts=now,v168_checked_quote_ts=qt,v168_checked_quote=q)
    except (KeyError,TypeError,ValueError,OverflowError):pass


def recorded_scale(z):
    # A historical sizing without this marker is NOT retroactively a risk-15 trade.
    z=z or {};k=z.get('risk_scale',1.)
    # Reduced real quantities may fall below the frozen reference. Require
    # the explicit policy marker and the matching reference-contract ratio.
    if z.get('allocation_policy')==ALLOCATION_POLICY:
        try:
            ratio=float(z['contracts'])/float(z['reference_contracts'])
            if isinstance(k,(int,float)) and math.isfinite(k) and 0<k<=3.+1e-10 and math.isclose(k,ratio,rel_tol=1e-9):return float(k)
        except (KeyError,TypeError,ValueError,ZeroDivisionError,OverflowError):pass
        return 1.
    return float(k) if isinstance(k,(int,float)) and math.isfinite(k) and 1.-1e-10<=k<=3.+1e-10 else 1.


def reference_sizing(z):
    """Old economics for signal quality and all fixed-dollar research gates."""
    k=recorded_scale(z)
    out={**z,**{f:z[f]/k for f in ('position_usdt','risk_usd','target_profit_usd','portfolio_reserved_risk_usd','contracts','v168_net_tp_usd','v168_margin_usd') if f in z},'risk_scale':1.}
    if 'deposit_usdt' in z:out['deposit_usdt']=min(REFERENCE_BALANCE,float(z['deposit_usdt'])) if z.get('sizing_policy')=='FIXED_100_RISK_CEILING' else z['deposit_usdt']/k
    if z.get('allocation_policy')==ALLOCATION_POLICY:out['deposit_usdt']=float(z['reference_deposit_usdt'])
    if 'v171_risk_target' in z:out['v171_risk_target']=dna.RISK_TARGET
    if out.get('deposit_usdt',0)>0:
        out['effective_leverage']=out['position_usdt']/out['deposit_usdt']
        out['risk_pct']=100*out['portfolio_reserved_risk_usd']/out['deposit_usdt']
    for key,ref in (('contracts','reference_contracts'),('portfolio_reserved_risk_usd','reference_planned_loss_usd'),('v168_net_tp_usd','reference_net_tp_usd')):
        if ref in z:out[key]=z[ref]
    if z.get('primary_leverage_policy')==PRIMARY_LEVERAGE_POLICY:
        out['v168_leverage']=z['reference_leverage']
        out['max_leverage']=float(MAX_LEVERAGE)
        out['v168_margin_usd']=out['position_usdt']/out['v168_leverage']
        out['v168_planned_loss_cost_usd']=z['v168_planned_loss_cost_usd']/k
        out['v168_planned_tp_cost_usd']=z['v168_planned_tp_cost_usd']/k
        out['v168_reserved_margin_usd']=out['v168_margin_usd']+out['v168_planned_loss_cost_usd']
        # Reference is economics, not the actual selected leverage proof.
        for field in ('primary_liquidation_proof','primary_leverage_policy','primary_leverage_witness','primary_leverage_witness_sha256'):
            out.pop(field,None)
    if 'v171_risk_status' in out:out['v171_risk_status']='FULL' if out['portfolio_reserved_risk_usd']>=dna.RISK_TARGET-1e-8 else 'MARGIN_OR_CONTRACT_CAPPED'
    return out


def compatible_reservation(a):
    z=a.get('sizing') or {};k=recorded_scale(z)
    return 0<float(z.get('portfolio_reserved_risk_usd',0))<=min(MAX_RISK,REFERENCE_MAX_RISK*k)+1e-8


# --- v17.3 Side Heat Budget -------------------------------------------------
# Correlated alts opened in the SAME direction at the SAME time are one bet, not
# several. The budget is counted over CONCURRENTLY open same-side positions (not
# over a streak of trades in a row): 1st = full size, 2nd = half, 3rd+ = skipped.
# History (29 closed trades): the 2nd+ concurrent same-side entry won 3 of 13
# (avg -0.70R) vs 9 of 16 (avg +0.22R) for the first one. Counting a streak in a
# row instead would also halve the large winners that follow a series of stops.
# BZU_SIDE_HEAT=false disables it; BZU_SIDE_HEAT_STEPS="1,0.5" are multipliers
# for the 1st, 2nd ... same-side position, any further position gets 0.
def _env_on(name,default='true'):return os.getenv(name,default).lower() in ('true','1','yes')
def _heat_steps():
    try:
        v=tuple(float(x) for x in os.getenv('BZU_SIDE_HEAT_STEPS','1,0.5').split(',') if x.strip())
        return v if v and all(math.isfinite(x) and 0.<=x<=1. for x in v) and v[0]>0. else (1.,.5)
    except ValueError:return (1.,.5)
def side_heat(c,book):
    """(open same-side count, size multiplier). Own symbol is never counted."""
    if not _env_on('BZU_SIDE_HEAT'):return 0,1.
    try:s=int(c['side'])
    except (KeyError,TypeError,ValueError):return 0,1.
    n=sum(1 for a in positions(book) if a.get('symbol')!=c.get('symbol') and a.get('phase') in ('OPEN','PENDING_LIMIT') and int(a.get('side',0))==s)
    steps=_heat_steps()
    return n,(steps[n] if n<len(steps) else 0.)


PRIMARY_TARGET_ID_FIELDS=('symbol','signal_event_key','signal_id','side','entry','stop','tp','order_type')
PRIMARY_TARGET_ORIGIN='primary_target_origin'
PRIMARY_TARGET_FROZEN='primary_target_frozen'

def _primary_target_origin_reason(c,*,required=False):
    """Native targets or a cycle-issued BASE-only conditional price-path receipt.
    Never accept candidate booleans, inferred execution or ALT_EXT.
    """
    if independent_shadow.current_policy() is not None:return None
    if next_tp.required(c) and not next_tp.valid(c):return 'ALFA_HF_NEXT_STRUCTURAL_TARGET_PROOF_UNKNOWN'
    origin=c.get(PRIMARY_TARGET_ORIGIN)
    if c.get('v167_route') in ict.ROUTES and (not ict.registered(c) or origin!='NATIVE_DETECTOR'):
        return 'ICT_NATIVE_TARGET_PROOF_REQUIRED'
    if origin is None and c.get('v168_tp_band') is None and not required:
        # Legacy/synthetic direct fixtures lack generated target provenance.
        # All native produced target candidates are marked before eligibility.
        return None
    if origin not in ('NATIVE_DETECTOR','NATIVE_BASE') and not (origin=='ALTERNATIVE_BASE' and alt_horizon.live_verified(c)):
        return 'ALFA_PRIMARY_ALT_TARGET_HORIZON_UNKNOWN'
    frozen=c.get(PRIMARY_TARGET_FROZEN)
    if type(frozen) is not list or frozen!=[c.get(k) for k in PRIMARY_TARGET_ID_FIELDS]:
        return 'ALFA_PRIMARY_TARGET_IDENTITY_CHANGED'
    return None

def _primary_final_floor_reason(c,net_tp):
    """Only primary funded admissions; native sizing has computed stressed net TP."""
    if independent_shadow.current_policy() is not None:return None
    target_reason=_primary_target_origin_reason(c,required=True)
    if target_reason:return target_reason
    cost_reason=hf_gates.retained_quality_cost_reason(c)
    if cost_reason:return cost_reason
    if c.get('order_type')=='LIMIT' and c.get('v177_two_step_limit'):
        # Existing resting two-stage orders retain chronological management.
        # New repricing is not eligible until both funded geometries prove the floor.
        return 'ALFA_PRIMARY_DYNAMIC_LIMIT_NET_TP_UNVERIFIED'
    if not isinstance(net_tp,(int,float)) or isinstance(net_tp,bool) or not math.isfinite(net_tp):
        return 'ALFA_PRIMARY_NET_TP_UNKNOWN'
    if net_tp<PRIMARY_MIN_NET_TP:return 'ALFA_PRIMARY_NET_TP_LT_10'
    return None


def _primary_funded_preview_money_ok(c,z):
    """Funded economic preview only, never an admission or a reference label."""
    return bool(z is not None and z.get('primary_liquidation_proof') is not None and
        not _primary_final_floor_reason(c,z.get('v168_net_tp_usd')) and
        not _active_gross_reason(c) and
        not _primary_final_rr_reason(z.get('portfolio_reserved_risk_usd'),z.get('v168_net_tp_usd')))


def _primary_native_cost_known(c):
    # Native execution fee/slip fallback must itself be explicit, not default zero.
    def valid(x):return isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) and x>=0
    return all(valid(c.get(k,c.get(fallback))) for k,fallback in
               (('entry_fee_rate','fee_rate'),('exit_fee_rate','fee_rate'),('entry_slip_rate','slippage_rate'),('exit_slip_rate','slippage_rate'))) and valid(c.get('spread_cost_rate'))


def size(c,book,cap=None,*,research=False,target10_override=None,target10_contract_cap=None,primary_final=False):
    # Legacy, explicit TARGET10 and isolated Shadow retain their old leverage.
    is_primary=not research and target10_override is None and _primary_budget_enabled()
    clean=is_primary and clean_profile.enabled()
    if clean:
        why=('ALFA_CLEAN_BASELINE_OBSERVATION_ONLY' if c.get('_clean_v2_adaptive_baseline') is True else clean_profile.final_reason(c))
        if why:c['alpha_execution_reason']=why;return None
        if c.get(PRIMARY_TARGET_ORIGIN) is None:c['alpha_execution_reason']='ALFA_PRIMARY_TARGET_IDENTITY_CHANGED';return None
    observe_final=primary_final and not research and independent_shadow.current_policy() is None and candidate_v2.enabled()
    if observe_final:candidate_v2.begin(c,book.get('_v168_asof',0))
    if not is_primary or (not primary_final and c.get(PRIMARY_TARGET_ORIGIN) is None):
        return _size_at_leverage(c,book,cap,research=research,target10_override=target10_override,
            target10_contract_cap=target10_contract_cap,primary_final=primary_final)
    # Evaluate the *same* geometry and protected risk-sizing at each supported
    # leverage. Prefer the largest valid native quantity; lower leverage breaks
    # ties. Do not shrink quantity just to advertise a lower leverage.
    spec=c.get('contract_spec') or {}
    try:
        maximum=spec['maxLeverage']
        if isinstance(maximum,bool) or not isinstance(maximum,(int,float)) or not math.isfinite(maximum) or maximum<1:
            raise ValueError('invalid leverage')
        maximum=min(PRIMARY_MAX_LEVERAGE,math.floor(maximum))
    except (KeyError,TypeError,ValueError,OverflowError):
        c['alpha_execution_reason']=liquidation.UNKNOWN
        return None
    best=None; failures={};attempts={};best_trial=None
    for leverage in range(1,maximum+1):
        trial=dict(c)
        if observe_final:
            candidate_v2.leverage_trial(c,trial,leverage)
            attempts[leverage]=trial
        z=_size_at_leverage(trial,book,cap,research=research,target10_override=target10_override,
            target10_contract_cap=target10_contract_cap,primary_final=primary_final,selected_leverage=leverage,
            clean_tier='TARGET' if clean else None)
        if z is None:
            failures[leverage]=trial.get('alpha_execution_reason')
            continue
        if best is None or z['contracts']>best['contracts']:
            best=z;best_trial=trial
    # Only a known economic/contract-size failure at the target can justify
    # raising risk. Never retry missing source/geometry/liquidation as a bigger stake.
    if clean and best is None:
        economic={'ALFA_PRIMARY_NET_TP_LT_10','BELOW_MIN_CONTRACTS','BELOW_MIN_NOTIONAL','BELOW_MIN_ALLOCATED_RISK'}
        for leverage in range(1,maximum+1):
            if failures.get(leverage) not in economic:continue
            trial=dict(c)
            if observe_final:
                candidate_v2.leverage_trial(c,trial,leverage);attempts[leverage]=trial
            z=_size_at_leverage(trial,book,cap,research=research,target10_override=target10_override,
                target10_contract_cap=target10_contract_cap,primary_final=primary_final,selected_leverage=leverage,clean_tier='CAP')
            if z is None:
                failures[leverage]=trial.get('alpha_execution_reason');continue
            if best is None or z['contracts']<best['contracts']:
                best=z;best_trial=trial
    if clean and clean_profile.economics_v2() and best is None:
        # Strict ordinary funded sizing has failed for every leverage.
        # Only a known net floor shortfall can justify this small cost/step exception.
        for leverage in range(1,maximum+1):
            if failures.get(leverage)!='ALFA_PRIMARY_NET_TP_LT_10':continue
            trial=dict(c)
            if observe_final:
                candidate_v2.leverage_trial(c,trial,leverage);attempts[leverage]=trial
            z=_size_at_leverage(trial,book,cap,research=research,target10_override=target10_override,
                target10_contract_cap=target10_contract_cap,primary_final=primary_final,selected_leverage=leverage,clean_tier='EXCEPTION')
            if z is None:failures[leverage]=trial.get('alpha_execution_reason');continue
            if best is None or z['contracts']<best['contracts']:
                best=z;best_trial=trial
    if best is not None:
        if observe_final:candidate_v2.select_leverage_trial(c,best_trial)
        return best
    reasons=list(failures.values())
    # A real cost/geometry pass with unknown liquidation inputs is never
    # described as a quantity/floor failure. Preserve the precise reason.
    for reason in (liquidation.UNKNOWN,liquidation.RISK,'ALFA_PRIMARY_GROSS_RR_UNKNOWN','ALFA_PRIMARY_GROSS_RR_LT_2_00','ALFA_CLEAN_GROSS_RR_LT_1_70','ALFA_CLEAN_COST_R_UNKNOWN','ALFA_CLEAN_COST_R_GT_0_12','ALFA_CLEAN_STRUCTURAL_TARGET_UNKNOWN','ALFA_CLEAN_LOW_RR_TARGET_UNKNOWN','ALFA_PRIMARY_NET_RR_UNKNOWN','ALFA_PRIMARY_NET_RR_GT_5_00','ALFA_PRIMARY_NET_RR_GT_2_50','ALFA_PRIMARY_NET_RR_LT_1_93'):
        if reason in reasons:
            c['alpha_execution_reason']=reason
            if observe_final:
                origin=next((L for L,r in failures.items() if r==reason),None)
                candidate_v2.select_leverage_trial(c,attempts.get(origin))
            return None
    fallback=min(MAX_LEVERAGE,maximum)
    c['alpha_execution_reason']=failures.get(fallback) or next((r for r in reasons if r),'ALFA_PRIMARY_NET_TP_UNKNOWN')
    if observe_final:
        origin=fallback if failures.get(fallback)==c['alpha_execution_reason'] else next((L for L,r in failures.items() if r==c['alpha_execution_reason']),None)
        candidate_v2.select_leverage_trial(c,attempts.get(origin))
    return None


def _size_at_leverage(c,book,cap=None,*,research=False,target10_override=None,target10_contract_cap=None,primary_final=False,selected_leverage=None,clean_tier=None,clean_reference=False):
    """Evaluate the unchanged 100/5 reference economics, THEN size the same levels.
    New primary uses actual free funded collateral, capped at 100 USDT including
    stressed costs. Isolated Shadow and explicit TARGET10 override retain prior
    allocations and economics. Risk, geometry and same-side limits remain binding.
    A binding cap reduces quantity, never extends SL/TP.
    """
    def fail(reason):c['alpha_execution_reason']=reason;return None
    if c.get('target_kind')=='SMC_PLACEHOLDER':return fail('SMC_NO_STRUCTURAL_TARGET')
    if not research and c.get('retired_symbol'):return fail('V172_SYMBOL_RETIRED')
    if not research and c.get('v167_route') in RESEARCH_ROUTES:return fail('V1684_RECONSTRUCTED_RESEARCH')
    now=int(book.get('_v168_asof',0))
    target10=not research and (target10_enabled() if target10_override is None else target10_override is True)
    primary_adaptive=not research and independent_shadow.current_policy() is None and target10_override is None and not target10
    cap=cap or budget(book,primary=primary_adaptive)
    if not primary_adaptive:
        # A primary caller may supply its wider cap to passive research.
        # Keep the historical reference/isolated/legacy notional limit.
        cap={**cap,'notional_usd':min(cap['notional_usd'],MAX_LEVERAGE*cap['deposit_usdt']),'max_leverage':float(MAX_LEVERAGE)}
    if primary_adaptive:
        # A stale caller budget cannot create collateral or increase risk.
        funded=budget(book,primary=True)
        keys=('deposit_usdt','risk_usd','notional_usd')
        if not all(isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) and x>=0
                   for m in (cap,funded) for x in (m.get(k) for k in keys)):
            return fail('ALFA_PRIMARY_FUNDED_COLLATERAL_UNKNOWN')
        cap={**cap,**{k:min(cap[k],funded[k]) for k in keys}}
        target_reason=_primary_target_origin_reason(c,required=primary_final)
        if target_reason:return fail(target_reason)
    # Legacy/no-provenance direct previews retain their reference policy.
    # A source-validated primary target may use the actual funded plan instead.
    funded_money=primary_adaptive and c.get(PRIMARY_TARGET_ORIGIN) is not None
    clean=clean_tier in ('TARGET','CAP','EXCEPTION') and funded_money and clean_profile.enabled()
    clean_v2=clean and clean_profile.economics_v2()
    exception_tier=clean_v2 and clean_tier=='EXCEPTION'
    if clean_tier=='EXCEPTION' and not exception_tier:return fail('ALFA_CLEAN_EXCEPTION_SCOPE')
    exception=None
    if clean:
        why=clean_profile.final_reason(c) or (clean_profile.gross_reason(c) if clean_v2 else None)
        if why:return fail(why)
    min_funded_risk=(dna.RISK_TARGET if c.get('v171_runner') and dna.full_risk_required(c) and not clean else 0.) if funded_money else None
    used,nom,margin=reservations(book,now)
    if primary_final and not research:
        candidate_v2.fields(c,cash=cap.get('deposit_usdt'),funded_balance=(funded if primary_adaptive else cap).get('balance_usdt'),funded_equity=(funded if primary_adaptive else cap).get('equity_usdt'),portfolio_risk_cap=cap.get('risk_usd'),notional_cap=cap.get('notional_usd'),reserved_margin=margin,reserved_risk=used,reserved_notional=nom)
    if any(a['symbol']==c['symbol'] for a in positions(book)):return fail('V168_SYMBOL_BUSY')
    # Pending LIMITs reserve risk too. Protected positions keep margin/notional.
    if research:
        if len(positions(book))>=MAX_POSITIONS or any(locked_profit(a,now) is None for a in positions(book)) or used>1e-8:return fail('V168_ACTIVE_RISK_BUSY')
    else:
        slots=risk_slots(book,now,cap)
        if primary_final:candidate_v2.fields(c,used_slots=slots.get('unprotected_count'),free_slots=slots.get('free_slots'))
        if not slots['free_slots']:return fail('V168_ACTIVE_RISK_BUSY')
    e,stop,tp,d=map(float,(c['entry'],c['stop'],c['tp'],c['risk']));s=int(c['side'])
    if not all(math.isfinite(x) and x>0 for x in (e,stop,tp,d)) or s not in (-1,1) or abs(s*(e-stop)-d)>1e-8*e:return fail('V168_INVALID_GEOMETRY')
    try:
        tick=float(c['tick']);floor=stop_floor(c)
        if not math.isfinite(tick) or tick<=0:raise ValueError('invalid tick')
    except (KeyError,ValueError,TypeError,OverflowError):return fail('V168_INVALID_STOP_SPEC')
    if d+1e-12*e<max(floor*e,2*tick):return fail('V168_STOP_TOO_TIGHT')
    if primary_adaptive and primary_final:
        gross_reason=clean_profile.gross_reason(c) if clean_v2 else _primary_final_gross_reason(e,stop,tp,s)
        if gross_reason:return fail(gross_reason)
    rr=s*(tp-e)/d
    # Preserve the low-RR cost proof, and expose the real cause when the old
    # reference check would otherwise mask it as legacy TARGET_R_RANGE.
    owner_rr=(clean_v2 or (research and clean_reference is True)) and hf_gates.rr_scope(c)
    if owner_rr and rr<1.8-1e-8:
        why=clean_profile.gross_reason(c)
        if why:return fail(why)
    if not math.isfinite(rr) or (rr<1.8-1e-8 and not ((clean_v2 or (research and clean_reference is True and clean_profile.structural_scope(c))) and not clean_profile.gross_reason(c))):return fail('V168_TARGET_R_RANGE')
    if rr>MAX_RR+1e-8 and not (
            (c.get('target_kind') in ('V1684_CONFIRMED_ZONE','V1688_MEASURED_MOVE') and c.get('model_schema') in SCHEMAS
             and str(c.get('model_schema')).startswith(('MEXC_V1684_','MEXC_V171_',dna.SCHEMA_PREFIX)))
            or ((clean_v2 or (research and clean_reference is True)) and _clean_hf_native_high_rr(c)
                and c.get(PRIMARY_TARGET_ORIGIN)=='NATIVE_DETECTOR'
                and c.get('_clean_v2_primary_target') is True
                and not _primary_target_origin_reason(c,required=True))
            or (owner_rr and hf_gates.high_rr_ok(c))):
        return fail('V168_TARGET_R_RANGE')
    if primary_final and not research and independent_shadow.current_policy() is None and not _primary_native_cost_known(c):
        return fail('ALFA_PRIMARY_NET_TP_UNKNOWN')
    try:
        f=funding_rate_reserve(c); loss_cost=price_cost(c,stop,f); gain_cost=price_cost(c,tp,f)
    except (TypeError,ValueError,OverflowError,KeyError):
        return fail('ALFA_PRIMARY_NET_TP_UNKNOWN' if primary_final and not research and independent_shadow.current_policy() is None else 'V168_INVALID_COST')
    if not all(math.isfinite(x) and x>=0 for x in (f,loss_cost,gain_cost)):return fail('V168_INVALID_COST')
    spec=c.get('contract_spec') or {}
    try:ref_lev=min(float(MAX_LEVERAGE),float(spec.get('maxLeverage',MAX_LEVERAGE)))
    except (TypeError,ValueError,OverflowError):return fail('V168_CONTRACT_LEVERAGE')
    lev=ref_lev if selected_leverage is None else selected_leverage
    if not math.isfinite(lev) or lev<=0 or not math.isfinite(ref_lev) or ref_lev<=0:return fail('V168_CONTRACT_LEVERAGE')
    if selected_leverage is not None and (not primary_adaptive or type(selected_leverage) is not int or not 1<=selected_leverage<=PRIMARY_MAX_LEVERAGE or selected_leverage>float(spec.get('maxLeverage',0.))):return fail('V168_CONTRACT_LEVERAGE')
    if primary_final and not research:
        candidate_v2.fields(c,entry_fee=c.get('entry_fee_rate',c.get('fee_rate')),exit_fee=c.get('exit_fee_rate',c.get('fee_rate')),entry_slip=c.get('entry_slip_rate',c.get('slippage_rate')),exit_slip=c.get('exit_slip_rate',c.get('slippage_rate')),spread=c.get('spread_cost_rate'),funding_rate=c.get('funding_rate'),funding_reserve=f,loss_cost_per_unit=loss_cost,gain_cost_per_unit=gain_cost,contract_min=spec.get('minVol'),contract_max=spec.get('maxVol'),contract_leverage_max=spec.get('maxLeverage'),tick=c.get('tick'),leverage=lev)
    # Separate portfolio collateral from the standalone 100-USDT allocation.
    # Existing positions consume portfolio room, not this trade's own allowance.
    # Margin plus stressed costs must fit both caps; no unrealised profit is spent.
    room=max(0.,cap['deposit_usdt']-margin)
    if primary_final and not research and independent_shadow.current_policy() is None:
        if target10:return fail('ALFA_PRIMARY_EXPERIMENTAL_MARGIN_CONFLICT')
    if target10 and rehab.marker(c):return fail('ALFA_TARGET10_V180_SEPARATE')
    funded_margin_policy=None
    if primary_adaptive:
        # Funded cash/equity already conservatively limited by budget(); do not
        # manufacture a second collateral allocation merely because slots remain.
        if not all(isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) and x>=0
                   for x in (cap['deposit_usdt'],cap['risk_usd'],cap['notional_usd'],used,nom,margin)):
            return fail('ALFA_PRIMARY_FUNDED_COLLATERAL_UNKNOWN')
        margin_limit,funded_margin_policy=hf_margin.ceiling(c,clean=clean,primary_adaptive=primary_adaptive,research=research,available=room)
        allocation=min(margin_limit,room)
        risk_limit=min(clean_profile.EXCEPTION_CAP_USD if exception_tier else TRADE_RISK,max(0.,cap['risk_usd']-used))
        if clean and clean_tier=='TARGET':risk_limit=min(risk_limit,clean_profile.TARGET_RISK_USD)
    else:
        margin_limit=TARGET10_MARGIN if target10 else POSITION_MARGIN
        allocation=min(TRADE_ALLOCATION,room) if research else (min(margin_limit,room) if target10 else min(margin_limit,cap['deposit_usdt']/COLLATERAL_SLOTS,room))
        risk_limit=min(MAX_RISK,cap['risk_usd']) if research else min(TRADE_RISK,cap['risk_usd']/MAX_UNPROTECTED,max(0.,cap['risk_usd']-used))
    if primary_final and not research:candidate_v2.fields(c,allocation=allocation,risk_limit=risk_limit)
    if primary_adaptive and (allocation<=0. or risk_limit<=0.):return fail('ALFA_PRIMARY_FUNDED_COLLATERAL_UNAVAILABLE')
    nb=min(max(0.,cap['notional_usd']-nom),allocation/(1/lev+loss_cost/e))
    scale_target=float(cap.get('risk_scale',RISK_SCALE))
    if not math.isfinite(scale_target) or not 1.<=scale_target<=3.:return fail('INVALID_INPUT_OR_BUDGET')
    # Keep original reference quantity, costs and scale cap. The reference
    # dollar filters still govern legacy/Shadow/TARGET10, not funded primary.
    ref_cap=min(REFERENCE_BALANCE,allocation if research else cap['deposit_usdt'])
    ref_nb=min(nb if research else MAX_LEVERAGE*ref_cap,MAX_LEVERAGE*ref_cap,ref_cap/(1/ref_lev+loss_cost/e))
    ref,reason=contract_size(e,stop,min(REFERENCE_MAX_RISK,cap['risk_usd'],ref_cap),ref_nb,loss_cost/(e+stop),spec,require_contract=True,min_risk_budget=0.)
    if ref is None:return fail(reason)
    ref_planned=ref['reserve_usd'];ref_net_tp=ref['qty']*(s*(tp-e)-gain_cost)
    if ref_planned<=0 or ref_planned>REFERENCE_MAX_RISK+1e-8:return fail('V168_RISK_OVER_5')
    if not research and not funded_money:
        if c.get('v171_runner') and ref_net_tp<dna.minimum_tp(c)-1e-8:return fail('V171_NET_TP_LT_8' if dna.asset_class(c['symbol'])=='ALT' else 'V168_NET_TP_LT_7')
        if c.get('v171_runner') and dna.full_risk_required(c) and ref_planned<dna.RISK_TARGET-1e-8:return fail('V171_FULL_RISK_UNAVAILABLE')
        if ref_net_tp<REFERENCE_MIN_TP-1e-8:return fail('V168_NET_TP_LT_7')
    # No fallback to reference when the real slot cannot afford it.
    z,reason=contract_size(e,stop,risk_limit,nb,loss_cost/(e+stop),{**spec,'maxVol':min(float(spec.get('maxVol') or math.inf),ref['contracts']*scale_target)},require_contract=True,min_risk_budget=0.)
    if z is None:return fail(reason)
    if research and z['contracts']<ref['contracts']:z=ref
    heat_n,heat_m=(0,1.) if research else side_heat(c,book)
    if heat_m<=0.:return fail('V173_SIDE_HEAT_CAP')
    if heat_m<1.-1e-12:
        step=float(z['contract_step']);want=math.floor(z['contracts']*heat_m/step+1e-9)*step
        if want<=0:return fail('V173_SIDE_HEAT_CAP')
        z,reason=contract_size(e,stop,risk_limit,nb,loss_cost/(e+stop),{**spec,'maxVol':min(float(spec.get('maxVol') or math.inf),want)},require_contract=True,min_risk_budget=0.)
        if z is None:return fail(reason)
    # Optional read-only Adaptive planning clamp, after the original side heat.
    # It is unavailable to normal or primary trading callers.
    if target10_contract_cap is not None:
        if target10_override is not True or research or not isinstance(target10_contract_cap,(float,int)) or not math.isfinite(target10_contract_cap) or target10_contract_cap<=0:return fail('ADAPTIVE_INVALID_QUANTITY_CAP')
        if z['contracts']>target10_contract_cap:
            z,reason=contract_size(e,stop,risk_limit,nb,loss_cost/(e+stop),{**spec,'maxVol':min(float(spec.get('maxVol') or math.inf),target10_contract_cap)},require_contract=True,min_risk_budget=0.)
            if z is None:return fail(reason)
    if exception_tier and heat_m!=1.:return fail('V173_SIDE_HEAT_CAP')
    if clean and clean_tier in ('CAP','EXCEPTION'):
        # Increase risk only to the smallest exchange contract step yielding the
        # unchanged natural target's net floor; never widen price geometry.
        per=s*(tp-e)-gain_cost
        if per<=0 or z['qty']*per<PRIMARY_MIN_NET_TP:return fail('ALFA_PRIMARY_NET_TP_LT_10')
        step=Decimal(str(z['contract_step']));cs=Decimal(str(z['contract_size']))
        # Decimal ceil and verify the actual native floating economics.
        units=(Decimal(str(PRIMARY_MIN_NET_TP))/(Decimal(str(per))*cs*step)).to_integral_value(rounding='ROUND_CEILING')
        want=max(float(units*step),float(z['min_contracts']))
        if want<z['contracts']:
            chosen,why=contract_size(e,stop,risk_limit,nb,loss_cost/(e+stop),{**spec,'maxVol':want},require_contract=True,min_risk_budget=0.)
            if chosen is not None and chosen['qty']*per<PRIMARY_MIN_NET_TP:
                want=float(Decimal(str(want))+step)
                chosen,why=contract_size(e,stop,risk_limit,nb,loss_cost/(e+stop),{**spec,'maxVol':min(z['contracts'],want)},require_contract=True,min_risk_budget=0.)
            if chosen is None or chosen['qty']*per<PRIMARY_MIN_NET_TP:return fail(why or 'ALFA_PRIMARY_NET_TP_LT_10')
            z=chosen
    if exception_tier:
        strict,why=contract_size(e,stop,min(TRADE_RISK,max(0.,cap['risk_usd']-used)),nb,loss_cost/(e+stop),
            {**spec,'maxVol':min(float(spec.get('maxVol') or math.inf),ref['contracts']*scale_target)},require_contract=True,min_risk_budget=0.)
        exception=_exception_proof(c,z,strict,loss_cost,gain_cost)
        if exception is None:return fail('ALFA_CLEAN_EXCEPTION_UNPROVEN')
    if z['contracts']>ref['contracts']*scale_target+1e-8:return fail('BUDGET_ROUNDING_ERROR')
    k=z['contracts']/ref['contracts'];planned=z['reserve_usd'];net_tp=z['qty']*(s*(tp-e)-gain_cost)
    if primary_final and not research:
        candidate_v2.fields(c,contracts=z['contracts'],step=z['contract_step'],contract_size=z['contract_size'],qty=z['qty'],notional=z['notional'],side_heat=heat_m,planned_loss=planned,net_tp=net_tp,net_rr=net_tp/planned if planned>0 else None)
        final_reason=_primary_final_floor_reason(c,net_tp)
        if final_reason:return fail(final_reason)
        if primary_adaptive:
            rr_reason=_primary_final_rr_reason(planned,net_tp)
            if rr_reason:return fail(rr_reason)
    if clean:
        why=clean_profile.gross_reason(c) if clean_v2 else _primary_final_gross_reason(e,stop,tp,s)
        if net_tp<PRIMARY_MIN_NET_TP or why or _primary_final_rr_reason(planned,net_tp):
            return fail('ALFA_PRIMARY_NET_TP_LT_10' if net_tp<PRIMARY_MIN_NET_TP else why or _primary_final_rr_reason(planned,net_tp))
    if funded_money and planned<min_funded_risk-1e-8:return fail('ALFA_PRIMARY_FUNDED_FULL_RISK_UNAVAILABLE')
    if target10 and net_tp<TARGET10_NET_TP:return fail('ALFA_TARGET10_NET_TP_UNAVAILABLE')
    target_risk=clean_profile.TARGET_RISK_USD if clean else dna.RISK_TARGET*k
    if planned>risk_limit+1e-8 or planned+used>cap['risk_usd']+1e-8:return fail('V172_RISK_OVER_15')
    trade_margin=z['notional']/lev+z['qty']*loss_cost
    reserved_margin=max(trade_margin,z['notional']/lev+(z['notional']/e)*loss_cost)
    if primary_final and not research:candidate_v2.fields(c,reserved_new_margin=reserved_margin)
    if not research and reserved_margin>margin_limit:return fail('V168_MARGIN')
    if (reserved_margin if primary_adaptive else trade_margin)>allocation+1e-8 or z['notional']+nom>cap['notional_usd']+1e-8 or (reserved_margin if primary_adaptive else trade_margin)+margin>cap['deposit_usdt']+1e-8:return fail('V168_MARGIN')
    if spec.get('maxVol') is not None and z['contracts']>float(spec['maxVol'])+1e-8:return fail('BUDGET_ROUNDING_ERROR')
    liq_proof=None;witness=None;witness_hash=None
    if primary_adaptive and (primary_final or c.get(PRIMARY_TARGET_ORIGIN) is not None):
        liq_reason,liq_proof=liquidation.verify(c,z,lev,now,price_cost,f,
            primary_leverage_cap=PRIMARY_MAX_LEVERAGE if selected_leverage is not None else MAX_LEVERAGE)
        # Only when the maximum native quantity fails a known venue constraint,
        # find the largest smaller step that passes the same contemporaneous
        # tier/cushion proof. UNKNOWN is never searched through. The bound is
        # the already risk/margin/SideHeat-capped quantity, never a larger one.
        if liq_reason==liquidation.RISK and selected_leverage is not None and not exception_tier:
            step=z['contract_step'];lo=math.ceil(z['min_contracts']/step-1e-9)
            hi=math.floor(z['contracts']/step+1e-9)-1;safe=None
            while lo<=hi:
                mid=(lo+hi)//2
                trial_z,trial_reason=contract_size(e,stop,risk_limit,nb,loss_cost/(e+stop),
                    {**spec,'maxVol':min(float(spec.get('maxVol') or math.inf),mid*step)},
                    require_contract=True,min_risk_budget=0.)
                if trial_z is None:
                    if trial_reason in ('BELOW_MIN_NOTIONAL','BELOW_MIN_CONTRACTS','BELOW_MIN_ALLOCATED_RISK'):
                        lo=mid+1;continue
                    if primary_final and not research:
                        candidate_v2.clear_unknown_quantity(c)
                        candidate_v2.liquidation(c,liquidation.UNKNOWN,None)
                    return fail(liquidation.UNKNOWN)
                trial_error,trial_proof=liquidation.verify(c,trial_z,lev,now,price_cost,f,
                    primary_leverage_cap=PRIMARY_MAX_LEVERAGE)
                if trial_error==liquidation.UNKNOWN:
                    if primary_final and not research:
                        # This is the actual lower-step attempt that lost venue
                        # evidence, not the earlier known-risk upper quantity.
                        candidate_v2.attempted_quantity(c,trial_z,lev,s,e,tp,loss_cost,gain_cost,heat_m)
                        candidate_v2.liquidation(c,trial_error,None)
                    return fail(trial_error)
                if trial_error:
                    hi=mid-1
                    continue
                safe=(trial_z,trial_proof);lo=mid+1
            if safe:
                z,liq_proof=safe;liq_reason=None
                k=z['contracts']/ref['contracts'];planned=z['reserve_usd'];net_tp=z['qty']*(s*(tp-e)-gain_cost)
                trade_margin=z['notional']/lev+z['qty']*loss_cost
                reserved_margin=max(trade_margin,z['notional']/lev+(z['notional']/e)*loss_cost)
                target_risk=clean_profile.TARGET_RISK_USD if clean else dna.RISK_TARGET*k
                if primary_final and not research:
                    candidate_v2.fields(c,contracts=z['contracts'],step=z['contract_step'],contract_size=z['contract_size'],qty=z['qty'],notional=z['notional'],side_heat=heat_m,planned_loss=planned,net_tp=net_tp,net_rr=net_tp/planned if planned>0 else None,reserved_new_margin=reserved_margin)
                    candidate_v2.liquidation(c,liq_reason,liq_proof)
                if primary_final or clean:
                    final_reason=_primary_final_floor_reason(c,net_tp)
                    if final_reason:return fail(final_reason)
                    rr_reason=_primary_final_rr_reason(planned,net_tp)
                    if rr_reason:return fail(rr_reason)
                if funded_money and planned<min_funded_risk-1e-8:return fail('ALFA_PRIMARY_FUNDED_FULL_RISK_UNAVAILABLE')
                if planned>risk_limit+1e-8 or planned+used>cap['risk_usd']+1e-8:return fail('V172_RISK_OVER_15')
                if reserved_margin>allocation+1e-8 or reserved_margin+margin>cap['deposit_usdt']+1e-8 or z['notional']+nom>cap['notional_usd']+1e-8:return fail('V168_MARGIN')
        if primary_final and not research:candidate_v2.liquidation(c,liq_reason,liq_proof)
        if liq_reason:return fail(liq_reason)
        if selected_leverage is not None:
            try:
                witness=_leverage_witness(c,z,lev,now,f,dict(funded=cap['deposit_usdt'],risk_cap=cap['risk_usd'],notional_cap=cap['notional_usd'],
                    used_risk=used,used_notional=nom,used_margin=margin,available=room,risk_limit=risk_limit,allocation=allocation,
                    reference_contracts=ref['contracts'],reference_leverage=ref_lev,scale_target=scale_target,side_heat_mult=heat_m),min_funded_risk=min_funded_risk,clean=clean,clean_v2=clean_v2,exception=exception,funded_margin_policy=funded_margin_policy)
                witness_hash=_leverage_witness_digest(witness)
                liq_proof=_bind_leverage_proof(liq_proof,c,z,lev,now)
            except (KeyError,TypeError,ValueError,OverflowError):
                if primary_final and not research:candidate_v2.liquidation(c,liquidation.UNKNOWN,None)
                return fail(liquidation.UNKNOWN)
    activation=rehab.marker(c)
    if not research and activation and not rehab.matching_size({'contracts':z['contracts'],'contract_size':z['contract_size'],'risk_usd':z['risk_usd']},activation):return fail('V180_EXACT_QUANTITY_UNAVAILABLE')
    return dict(**({'primary_leverage_policy':PRIMARY_LEVERAGE_POLICY,'reference_leverage':ref_lev,'primary_leverage_witness':witness,'primary_leverage_witness_sha256':witness_hash} if selected_leverage is not None and liq_proof is not None else {}),
                    **({'primary_leverage_preview_only':True} if primary_adaptive and liq_proof is None else {}),
                    **({'primary_liquidation_proof':liq_proof} if liq_proof is not None else {}),**({'primary_allocation_mode':PRIMARY_ALLOCATION_MODE,'primary_margin_ceiling_usdt':margin_limit,
                    'primary_funded_free_collateral_usdt':room,'v168_reserved_margin_usd':reserved_margin,
                    'v168_planned_loss_cost_usd':z['qty']*loss_cost,'v168_planned_tp_cost_usd':z['qty']*gain_cost,
                    'v168_net_rr_usd':net_tp/planned} if primary_adaptive else {}),**({'alfa_target10_policy':'PAPER_TARGET10_V1','alfa_target10_min_net_tp_usd':TARGET10_NET_TP} if target10 else {}),**({'v171_risk_target':target_risk,'v171_risk_status':'FULL' if planned>=risk_limit*0.9-1e-8 else 'MARGIN_OR_CONTRACT_CAPPED'} if c.get('v171_runner') else {}),deposit_usdt=allocation,risk_pct=100*planned/allocation,max_leverage=float(PRIMARY_MAX_LEVERAGE if primary_adaptive else MAX_LEVERAGE),position_usdt=z['notional'],risk_usd=z['risk_usd'],effective_leverage=z['notional']/allocation,target_profit_usd=z['qty']*s*(tp-e),portfolio_reserved_risk_usd=planned,contracts=z['contracts'],contract_size=z['contract_size'],contract_step=z['contract_step'],portfolio_capped=True,risk_scale=k,sizing_policy='FIXED_100_RISK_CEILING',**({} if research else {'allocation_policy':ALLOCATION_POLICY,'reference_deposit_usdt':ref_cap}),reference_contracts=ref['contracts'],reference_planned_loss_usd=ref_planned,reference_net_tp_usd=ref_net_tp,v168_net_tp_usd=net_tp,v168_leverage=lev,v168_funding_reserve_rate=f,v168_margin_usd=z['notional']/lev,sl_pct=100*d/e,tp_pct=100*s*(tp-e)/e,side_heat_n=heat_n,side_heat_mult=heat_m)

def stop_floor(c):
    # Exchange contract metadata normally does not contain strategy stop floors.
    # Use the instrument's detector configuration, never min(global, instrument).
    from mexc_multi_scanner import INSTRUMENTS
    spec=next((x for x in INSTRUMENTS if x['symbol']==c.get('symbol')), {})
    contract=c.get('contract_spec') or {}
    vals=[MIN_STOP,float(spec.get('min_stop_pct',MIN_STOP)),float(contract.get('min_stop_pct',MIN_STOP)),float(c.get('v168_min_stop_pct',MIN_STOP))]
    if not all(math.isfinite(v) and 0<v<1 for v in vals):raise ValueError('invalid stop floor')
    return max(vals)


def tp_band(rr):
    if not math.isfinite(rr) or rr<1.8-1e-8:return None
    for edge,name in zip((2.5,3.,3.5,4.,5.,6.,8.,12.),TP_BANDS+DYNAMIC_BANDS):
        if rr<=edge+1e-8:return name
    return 'EXT_TAIL'


def tag_target(c,barriers=0,*,clean_primary=False):
    out=dict(c);e,d,s=float(c['entry']),float(c['risk']),int(c['side'])
    rr=s*(float(c['tp'])-e)/d;band=tp_band(rr)
    if band is None and clean_primary and rr>=1.70-1e-10:band='BASE'
    out.update(rr=rr,net_rr=rr-cost_r(out,out['tp'],partial=False),v168_tp_band=band,v168_barrier_count=barriers,v168_barrier_class=str(min(2,barriers)))
    out['net_rr_estimate']=out['net_rr']
    if band:out['model_schema']=schema_for(out['v167_route'],band)
    return out


def transfer_rows(books,ledger):
    control=books.get('ST_M15_CONTROL',{})
    return [(h,'CONTROL_PAPER') for k in ('oil','cm','metal') for h in control.get(k+'_history',[])]+[(h,'LEGACY_SHADOW') for h in ledger if h.get('source')=='SHADOW' and h.get('shadow_variant')=='CONTROL_EXIT']

def estimate(c,history,probes,transfers,unfilled,now,probe_unfilled=()):
    """Separate policy evidence and discounted transfers; never treat shadow as PAPER.
    Exact initial geometry, side, route, quality, settled funding and known past.
    """
    r=c['v167_route'];schema=c['model_schema'];side=c['side'];order=c['order_type'];groups={}
    band=tp_band(side*(float(c['tp'])-float(c['entry']))/float(c['risk']))
    is_new=str(schema).startswith('MEXC_V1684_')
    schema_matches=bool(band and (schema==schema_for(r,band) or schema==potential_schema(r,band,c.get('v1684_policy','STRUCTURE'))))
    extended=band not in (None,'BASE');barrier=c.get('v168_barrier_class','0')
    for h,src in [(x,'OWN_PAPER') for x in history]+[(x,'OWN_SHADOW') for x in probes]+list(transfers):
        end=h.get('closed_ts');start=h.get('opened_ts');v=h.get('net_r')
        cs=h.get('cost_status')
        if src.startswith('OWN') and cs!=GOOD_FUND:continue
        if not src.startswith('OWN') and cs not in (GOOD_FUND,'FUNDING_HISTORY_UNAVAILABLE','NOT_MODELED',None):continue
        if h.get('side')!=side or h.get('route')!=order or (h.get('quality')!='OBSERVED_M1' and not (is_new and order=='LIMIT' and src.startswith('OWN') and h.get('quality')=='AMBIGUOUS_LIMIT_FILL')) or not isinstance(start,int) or not isinstance(end,int) or not start<end<now or now-end>21*DAY or not isinstance(v,(int,float)) or not math.isfinite(v):continue
        if src.startswith('OWN'):
            if not schema_matches or h.get('model_schema')!=schema or h.get('v167_route')!=r or h.get('alpha_exit_policy')!='V168_STRUCTURAL':continue
            if h.get('v168_tp_band')!=band or ((extended or is_new) and h.get('v168_barrier_class')!=barrier):continue
            try:
                e=float(h['entry']);d=side*(e-float(h['initial_stop']));target=float(h['tp']);x=float(h['exit'])
                if e<=0 or d<=0 or x<=0 or not all(math.isfinite(q) for q in (e,d,target,x)) or tp_band(side*(target-e)/d)!=band:continue
                if is_new and abs(side*(target-e)/d-side*(float(c['tp'])-float(c['entry']))/float(c['risk']))>max(.25,.15*side*(float(c['tp'])-float(c['entry']))/float(c['risk'])):continue
                # Same stressed execution assumption for both own PAPER and own Shadow labels.
                v-=EXTRA_SLIP*max(e,x)/d
            except (KeyError,TypeError,ValueError,ZeroDivisionError):continue
            w=1. if src=='OWN_PAPER' else .35
            if h.get('quality')=='AMBIGUOUS_LIMIT_FILL':w*=.4
        else:
            if is_new or extended or band!='BASE' or h.get('model_schema')!=MODEL_SCHEMA or h.get('tp1_hit'):continue
            if src=='CONTROL_PAPER':
                if r!=ROUTES[0] or h.get('alpha_exit_policy')!='V166_STATIC' or h.get('alpha_profile')!='ST_M15_CONTROL':continue
                w=.35  # different structural protection and sizing; not exact-policy results
            else:
                variant=h.get('research_variant'); actual=variant if variant in ROUTES[1:3] else ROUTES[3] if variant=='ACTIVE_DETECTOR' and h.get('family')=='LIQUIDITY_SWEEP' else None
                if actual!=r or h.get('tp1_enabled') or h.get('time_stop_enabled') or h.get('idea_review_enabled') or set(h.get('rejection_codes') or [])-{'RESEARCH_ONLY','CLUSTER_BUSY','PORTFOLIO_BUDGET','SLOT_BUSY'}:continue
                w=.20
            try:
                e=float(h['entry']);d=side*(e-float(h['initial_stop']));target=float(h['tp']) if src=='LEGACY_SHADOW' or h.get('tp') is not None else e+side*2.5*d;x=float(h['exit'])
                # The old static control did not record TP in every row; its documented
                # target is 2.5R, rounded toward entry. Never transfer it to extended TP.
                if e<=0 or d<=0 or not all(math.isfinite(q) for q in (e,d,target,x)) or x<=0 or d/e+1e-12<stop_floor(h) or tp_band(side*(target-e)/d)!=band:continue
                v-= (EXTRA_SLIP+(st.EXTRA_SPREAD if src=='LEGACY_SHADOW' else 0.)+(MIN_FUND if cs!=GOOD_FUND else 0.))*max(e,x)/d
            except (KeyError,TypeError,ValueError,ZeroDivisionError):continue
        key=h.get('signal_event_key') or h.get('trade_id')
        if not key:continue
        w*=2**(-(now-end)/(7*DAY))*(1. if h.get('symbol')==c['symbol'] else .65)*(1. if h.get('regime')==c.get('regime') else .7)
        hit=(h.get('reason')=='TAKE_PROFIT') if src.startswith('OWN') and h.get('reason') else None
        # Prefer execution over probes of the same episode, even when recency weights differ.
        priority=(src=='OWN_PAPER',src=='OWN_SHADOW',w)
        if key not in groups or priority>groups[key][4]:groups[key]=(w,max(-4.,min(4.,v)),src,hit,priority)
    vals=list(groups.values());weight=sum(w for w,_,_,_,_ in vals);total=sum(w*v for w,v,_,_,_ in vals)
    hit_weight=sum(w for w,_,_,hit,_ in vals if hit is True);observed_weight=sum(w for w,_,_,hit,_ in vals if hit is not None)
    # Descriptive, shrunk target-hit rate, not a calibrated forecast. No label => unknown.
    p_target=(1+hit_weight)/(2+observed_weight) if observed_weight>0 else None
    # Eight zero-edge pseudo-observations; uncertainty is explicit, no fake edge.
    exp=total/(8+weight);n=len(vals)
    paper_fill=prev.estimate({**c,'alpha_exit_policy':'V168_STRUCTURAL'},[h for h in history if not extended or h.get('v168_barrier_class')==barrier],[h for h in unfilled if not extended or h.get('v168_barrier_class')==barrier],now)
    fill=paper_fill['p_fill']; shadow_fills=shadow_misses=0.
    if order=='LIMIT':
        # Do not double count a PAPER attempt and its parallel Shadow variant.
        seen=set()
        for h,filled in [(x,True) for x in history]+[(x,False) for x in unfilled]:
            end=h.get('closed_ts' if filled else 'ts');start=h.get('placed_ts');key=h.get('signal_event_key') or h.get('signal_id')
            if key and h.get('model_schema')==schema and h.get('side')==side and h.get('v167_route')==r and (not extended or h.get('v168_barrier_class')==barrier) and (h.get('route') if filled else h.get('order_type'))=='LIMIT' and isinstance(start,int) and isinstance(end,int) and start<end<now and now-end<=21*DAY and h.get('quality') in ('OBSERVED_M1','AMBIGUOUS_LIMIT_FILL','PARTIAL_ENTRY_BAR'):
                seen.add(key)
        for h,filled in [(x,True) for x in probes]+[(x,False) for x in probe_unfilled]:
            end=h.get('closed_ts' if filled else 'ts'); start=h.get('placed_ts');key=h.get('signal_event_key') or h.get('signal_id')
            if not key or key in seen or h.get('model_schema')!=schema or (extended and h.get('v168_barrier_class')!=barrier) or h.get('side')!=side or h.get('v167_route')!=r or (h.get('route') if filled else h.get('order_type'))!='LIMIT' or not isinstance(start,int) or not isinstance(end,int) or not start<end<now or now-end>21*DAY or h.get('quality') not in ('OBSERVED_M1','AMBIGUOUS_LIMIT_FILL','PARTIAL_ENTRY_BAR'):continue
            seen.add(key);w=.20*2**(-(now-end)/(7*DAY))*(1. if h.get('symbol')==c['symbol'] else .5)
            if filled:shadow_fills+=w
            else:shadow_misses+=w
        fill=(2+paper_fill['fill_weight']+shadow_fills)/(4+paper_fill['fill_weight']+paper_fill['miss_weight']+shadow_fills+shadow_misses)
    counts={src:sum(s==src for _,_,s,_,_ in vals) for src in ('OWN_PAPER','OWN_SHADOW','CONTROL_PAPER','LEGACY_SHADOW')}
    enough=schema_matches and n>=3 and weight>=.5 and (not extended or hit_weight>0 and observed_weight>=.5)
    # A changed target/entry policy needs its own observations; analogues are not execution evidence.
    if is_new:enough=enough and n>=12 and weight>=3 and hit_weight>0 and observed_weight>=3
    if r in RESEARCH_ROUTES:enough=False
    return dict(expected_r=exp,p_fill=fill,p_target=p_target,target_hit_weight=hit_weight,target_observed_weight=observed_weight,tp_band=band,barrier_class=barrier,n=n,effective_n=weight,source_counts=counts,shadow_fill_weight=shadow_fills,shadow_miss_weight=shadow_misses,uncertainty='HIGH' if weight<8 else 'UNVALIDATED',status='SHRUNK_COMPATIBLE_PRIOR' if enough else 'INSUFFICIENT_COMPATIBLE_PRIOR',eligible=enough and exp>0)


def structural_tp(c,m15,h1,now):
    """Return base and nearest confirmed structural target per extended R band.
    Closed, consecutive three-bar pivots only; merge nearby levels into zones.
    The caller sizes/ranks all variants by their own observed net expectancy.
    Unknown extended policies remain Shadow; never pick the farthest by default.
    """
    if c.get('status')!='READY':return []
    e,d,s,tick=float(c['entry']),float(c['risk']),int(c['side']),float(c['tick'])
    if not all(math.isfinite(v) and v>0 for v in (e,d,tick)) or s not in (-1,1):return []
    levels=[]
    for bars,step,keep in ((m15,900000,60),(h1,3600000,48)):
        rows=closed_prefix(bars or [],step,now)[-keep:]
        for a,b,z in zip(rows,rows[1:],rows[2:]):
            if b.ts-a.ts!=step or z.ts-b.ts!=step:continue
            x=float(b.high if s==1 else b.low);neighbors=(a.high,z.high) if s==1 else (a.low,z.low)
            if math.isfinite(x) and x>0 and s*(x-e)>tick and all(s*(x-y)>=tick*.5 for y in neighbors):
                levels.append(s*(x-e))
    # Use nearest edge of each zone; no lookahead or fabricated resistance levels.
    zones=[];tol=max(2*tick,.15*d)
    for dist in sorted(levels):
        if not zones or dist-zones[-1]>tol:zones.append(dist)
    def barriers(tp):return sum(dist+tol<s*(tp-e) for dist in zones)
    base=tag_target(c,barriers(c['tp']));out=[base];seen={base['v168_tp_band']}
    if c.get('setup')!='SUPERTREND_M15_M1_PULLBACK':return out
    # v1683 alternatives keep the first structural target; no new untested TP extension.
    for dist in zones:
        tp=directional_round(e+s*dist,tick,-s)
        rr=s*(tp-e)/d;band=tp_band(rr)
        if tp<=0 or band in (None,'BASE') or band in seen or s*(tp-c['tp'])<=tick*.5:continue
        seen.add(band)
        out.append(tag_target({**c,'tp':tp,'target_kind':'V168_CONFIRMED_SWING'},barriers(tp)))
    return out

def _clean_hf_native_high_rr(c):
    """Only registered ICT clean V2 observed detector target kinds.
    Never grants target identity, financial admission, or legacy/Shadow scope.
    """
    return (independent_shadow.current_policy() is None and _primary_budget_enabled()
            and clean_profile.structural_scope(c) and ict.registered(c)
            and c.get('target_kind') in ('CONFIRMED_LIQUIDITY','V168_CONFIRMED_SWING')
            and not clean_profile.gross_reason(c))


def potential_targets(c,series,now,smc_zones=(),*,clean_primary=False,high_freq=False):
    """Structural candidates for every route, with separate policy schemas.
    Retain the existing policy as control. All changed targets are new evidence.
    """
    out=[];seen=set();owner_extended=set()
    levels=(potential.levels(c,series,now,smc_zones,capture_alt=alt_horizon.active(),clean_primary=True,**({'high_freq':True} if high_freq is True else {})) if clean_primary else
            potential.levels(c,series,now,smc_zones,capture_alt=True) if alt_horizon.active() else potential.levels(c,series,now,smc_zones))
    for x in levels:
        x=tag_target(x,x.get('v1684_barriers',0),clean_primary=clean_primary);band=x['v168_tp_band']
        if clean_primary:clean_diag.observe_nearest(x)
        if band is None:
            clean_diag.note('NEAREST_TARGET_R_BAND_NONE')
            continue
        # Current path only allows >4R at an actual observed level.
        if x['rr']>4.0+1e-8 and x.get('target_kind') not in ('V1684_CONFIRMED_ZONE','V1688_MEASURED_MOVE') and not (
                clean_primary is True and high_freq is True and x.get('tp')==c.get('tp')
                and x.get('target_kind')==c.get('target_kind') and _clean_hf_native_high_rr(x)):
            # Defer ONLY this next-target detector kind check until its exact
            # original native identity and PR206 source receipt are issued.
            if (os.getenv(hf_gates.RR_FLAG)=='true' and clean_primary is True and high_freq is True
                    and next_tp.KEY in x and next_tp.scope(c) and x.get('tp')==c.get('tp')
                    and x.get('target_kind')==c.get('target_kind')):
                owner_extended.add(id(x))
            else:
                clean_diag.note('EXT_TARGET_KIND_BLOCKED')
                continue
        changed=x.get('target_kind') in ('V1684_CONFIRMED_ZONE','V1688_MEASURED_MOVE') or c.get('v1684_entry_optimizer') or c.get('v1684_reconstructed') or c.get('v1684_deferred_target')
        if changed:
            policy='MEASURED_MOVE' if x.get('target_kind')=='V1688_MEASURED_MOVE' else c.get('setup_timeframe','M15') if c.get('v1684_reconstructed') else 'SMC_'+x['v1686_target_zone'] if x.get('v1686_target_zone') else 'LIMIT' if c.get('v1684_entry_optimizer') and c.get('order_type')=='LIMIT' else 'STRUCTURE'
            x.update(v1684_policy=policy,model_schema=potential_schema(x['v167_route'],band,policy))
        # Keep multiple real zones in a band: the nearest may miss the $7 floor.
        key=(x['model_schema'],x['order_type'],x['tp'])
        if key in seen:continue
        seen.add(key);out.append(x)
    # Classify one natural target for this exact entry variant before any money
    # gate. Preserve other hypotheses for research, not primary TP expansion
    # merely to satisfy the dollar floor.
    if independent_shadow.current_policy() is None:
        placeholder=c.get('target_kind')=='SMC_PLACEHOLDER'
        native=None;kind=None
        if not placeholder:
            native=next((x for x in out if x['tp']==c['tp'] and x.get('target_kind')==c.get('target_kind')),None)
            kind='NATIVE_DETECTOR'
        else:
            bases=[x for x in out if x.get('target_kind')=='V1684_CONFIRMED_ZONE' and x.get('v168_tp_band')=='BASE']
            native=min(bases,key=lambda x:int(x['side'])*(float(x['tp'])-float(x['entry'])),default=None)
            kind='NATIVE_BASE'
        for x in out:
            x[PRIMARY_TARGET_ORIGIN]=kind if x is native else ('ALTERNATIVE_EXT' if x.get('v168_tp_band')!='BASE' else 'ALTERNATIVE_BASE')
            x[PRIMARY_TARGET_FROZEN]=[x.get(k) for k in PRIMARY_TARGET_ID_FIELDS]
            source=x.pop(alt_horizon.SOURCE,None)
            x.pop(alt_horizon.PROOF,None);x.pop(alt_horizon.DIGEST,None)
            if x[PRIMARY_TARGET_ORIGIN]=='ALTERNATIVE_BASE' and source is not None and isinstance(series,(tuple,list)) and len(series)>=4:
                alt_horizon.issue(x,series[2],series[3],now,source,
                    closed_h4=series[4] if len(series)>=5 else (),closed_m1=series[0])
            elif x[PRIMARY_TARGET_ORIGIN]=='ALTERNATIVE_BASE':
                alt_horizon.note_diagnostic(x,now,'NOT_ATTEMPTED_INPUT_CLOCK' if not alt_horizon.active() else
                    'NOT_ATTEMPTED_SOURCE_MISSING' if source is None else 'NOT_ATTEMPTED_FRAME_MISSING')
    if clean_primary:
        proved=[]
        for x in out:
            x['_clean_v2_primary_target']=True
            if next_tp.KEY in x and not next_tp.issue(x):
                clean_diag.note('NEXT_STRUCTURAL_TARGET_PROOF_UNKNOWN');continue
            if id(x) in owner_extended and not hf_gates.high_rr_ok(x):
                clean_diag.note('EXT_TARGET_KIND_BLOCKED');continue
            proved.append(x)
        out=proved
    return out


def prepare(sc,base,raw,history,unfilled,consumed,now,m1,m5,m15,h1,spec,*,clean_primary=False):
    name=route(raw)
    if not name:return None
    if name in ict.ROUTES and (not clean_primary or not ict.registered(raw)):return None
    if clean_primary and hf.active():raw=hf.bind_raw(raw,base)
    # Reuse existing safety, passive recovery, and causal detector geometry.
    clean_route={**raw,'v167_route':name}
    if early.is_break_retest_candidate(raw):clean_route['v178_context']={'entry_model':early.BREAK_RETEST}
    clean_args={'clean_primary':True} if clean_primary and _primary_budget_enabled() and clean_profile.structural_scope(clean_route) else {}
    c=prev.prepare(sc,base,raw,history,[],consumed,now,m1,m5,m15,h1,spec,{},supertrend_route=name in entries.ROUTES+smc.ROUTES+early.ROUTES+setups.ROUTES+RESEARCH_ROUTES+ict.ROUTES,defer_target=True,**clean_args)
    if c is None:
        clean_diag.note('PREPARE_NATIVE_REVALIDATION_NONE')
        return None
    if clean_primary and hf.active() and c.get('order_type')!=raw.get('order_type'):
        clean_diag.note('HIGH_FREQ_RAW_ORDER_CONVERSION_BLOCKED');return None
    c.update(v168=True,v167=False,model_schema=schema_for(name,'BASE'),v168_min_stop_pct=float(spec['min_stop_pct']),alpha_profile=PROFILE,v167_route=name,alpha_exit_policy='V168_STRUCTURAL',risk_multiplier=1.,geometry_policy=POLICY,trail_start_r=1.5,tp1_enabled=False,tp1=None,time_stop_enabled=False,idea_review_enabled=False,be_trigger=None)
    c=tag_target(c)
    # A TP change must not bypass LIMIT retry protections: include old and other
    # target variants of the same entry route when checking the previous attempt.
    relevant=[{**h,'model_schema':c['model_schema']} for h in unfilled if h.get('v167_route')==name]
    if not prev.recover_ok(c,relevant,now,m1,sc.atr,base['ask'] if c['side']==1 else base['bid']):
        clean_diag.note('PREPARE_ROUTE_RETRY_BLOCKED')
        return None
    return c

# Shadow probes have identical levels and lifecycle, but no portfolio capital.
# Retain bounded event IDs and model labels for cold-start learning only.
def probe_advance(sc,book,data,now):
    pending=book.setdefault('v168_probes',{});out=book.setdefault('v168_probe_history',[])
    for k,a in list(pending.items()):
        if a['symbol'] not in data:continue
        item=data[a['symbol']][0];res=sc.advance(a,item,now,round_price=sc.round_price,legacy_cursor=book.get('last_run_ts',0))
        if not res:
            if a.get('opened_ts') is not None:funding_accrual(a,item,now)
            continue
        del pending[k]
        if res['reason'].startswith('LIMIT_'):
            misses=book.setdefault('v168_probe_unfilled',[]);misses.append({**{f:a.get(f) for f in ('symbol','side','model_schema','v167_route','signal_event_key','signal_id','placed_ts','order_type','v168_tp_band','v168_barrier_class','v1684_policy')},'source':'SHADOW','quality':res['quality'],'ts':res['closed_ts'],'reason':res['reason'],**{f:a[f] for f in ('v1713_policy','v1715_policy','v175_btc_impulse') if f in a}});from mexc_storage_v1716 import stage;stage(book,'v168_probe_unfilled',misses[:-1200]);del misses[:-1200]
            continue
        fund,status=funding_accrual(a,item,res['closed_ts']);e=a['entry'];d=a['risk'];x=res['exit']
        net=a['side']*(x-e)/d-cost_r(a,x,partial=False)-fund
        out.append({**{f:a.get(f) for f in ('symbol','side','family','regime','model_schema','v167_route','signal_event_key','signal_id','opened_ts','placed_ts','alpha_exit_policy','entry','initial_stop','risk','tp','v168_tp_band','v168_barrier_count','v168_barrier_class','v1684_policy','v1684_predicted_tp','v1684_raw_tp','v1684_reject_reason','setup_timeframe','v1685_features','v1686_zone','v1686_target_zone','v171_runner','v171_asset_class','v171_entry','v178_origin','v178_context','v1713_policy','v1713_migrated','v1715_policy','v1715_migrated','v172_quality','v175_btc_impulse','spread_cost_rate','v1712_adaptive_lock','v172_local_exit','trail_reason')},'source':'SHADOW','route':a['order_type'],'exit':x,'reason':res['reason'],'net_r':net,'close_r':round(net,4),'peak_r':round(float(a.get('peak_r') or 0.),4),'be_trigger_reasons':list(a.get('be_trigger_reasons') or []),'be_target_net_r':a.get('be_target_net_r'),'quality':'AMBIGUOUS_OHLC' if a.get('ambiguous_ohlc') else res['quality'],'cost_status':status,'closed_ts':res['closed_ts']})
    from mexc_storage_v1716 import stage
    stage(book,'v168_probe_history',out[:-1800]);del out[:-1800]

def probe_start(book,c,now):
    k=c['symbol']+':'+c['model_schema']+':'+c['order_type']+':'+c.get('v168_barrier_class','0');pending=book.setdefault('v168_probes',{});seen=book.setdefault('v168_probe_seen',{})
    event=c.get('signal_event_key') or c.get('signal_id');identity=k+':'+str(event)
    ev=quota.event(c)
    if k in pending or not event or identity in seen:return
    # The same episode may not repeatedly consume capacity after a probe closes.
    prior={i for i in seen if i.split(':',4)[0]==ev[0] and len(i.split(':',4))==5 and i.split(':',4)[4]==ev[1]}
    if not quota.can_add(pending,ev,spent=len(prior)):return
    if c.get('v167_route') in RESEARCH_ROUTES and sum(a.get('v167_route') in RESEARCH_ROUTES for a in pending.values())>=100:return
    seen[identity]=now
    fields=('symbol','side','entry','stop','tp','risk','tick','order_type','signal_id','signal_event_key','family','regime','model_schema','alpha_exit_policy','v167_route','fee_rate','slippage_rate','entry_fee_rate','exit_fee_rate','entry_slip_rate','exit_slip_rate','spread_cost_rate','geometry_policy','trail_start_r','trail_atr_m5','alpha_limit_strict','funding_rate','v168_tp_band','v168_barrier_count','v168_barrier_class','v1684_policy','v1684_predicted_tp','v1684_raw_tp','v1684_reject_reason','setup_timeframe','v1685_features','v1686_zone','v1686_target_zone','v171_runner','v171_asset_class','v171_entry','v178_origin','v178_context')
    a={f:c[f] for f in fields if f in c};limit=c['order_type']=='LIMIT'
    a.update(v168_funding_reserve_rate=funding_rate_reserve(c),phase='PENDING_LIMIT' if limit else 'OPEN',opened_ts=None if limit else now,placed_ts=now,initial_stop=c['stop'],processed_until_ts=now,stop_effective_ts=now,trail_start_ts=now,expires_ts=now+int(c.get('limit_ttl_min') or 8)*60000,quality='OBSERVED_M1',peak_r=0.,be_armed=False,tp1_enabled=False,idea_review_enabled=False,time_stop_enabled=False)
    pending[k]=a

def research_review(history,now):
    """Research gate report, not automatic activation. Separate exact policies.
    Only observed, cost-complete, explicitly stressed records; first episode
    attempt per group, never choose the winning TP in hindsight.
    """
    groups={};seen=set()
    for h in sorted(history,key=lambda a:(a.get('placed_ts') or 0,str(a.get('signal_id') or ''),str(a.get('tp') or ''))):
        name=h.get('v167_route');end=h.get('closed_ts');start=h.get('opened_ts');v=h.get('net_r');spread=h.get('spread_cost_rate')
        if name not in RESEARCH_ROUTES or h.get('source')!='SHADOW' or h.get('quality')!='OBSERVED_M1' or h.get('cost_status')!=GOOD_FUND or not isinstance(start,int) or not isinstance(end,int) or not start<end<now or now-end>21*DAY:continue
        if not isinstance(v,(float,int)) or not math.isfinite(v) or not isinstance(spread,(float,int)) or not math.isfinite(spread) or spread<st.EXTRA_SPREAD:continue
        if not h.get('signal_event_key') or not h.get('model_schema') or h.get('alpha_exit_policy')!='V168_STRUCTURAL' or h.get('side') not in (-1,1) or h.get('route') not in ('MARKET','LIMIT'):continue
        key=(name,h['model_schema'],h['side'],h['route'],h.get('v168_barrier_class'))
        ev=(key,h.get('symbol'),h['signal_event_key'])
        if ev in seen:continue
        try:
            e=float(h['entry']);x=float(h['exit']);d=float(h['risk']);
            if not all(math.isfinite(a) and a>0 for a in (e,x,d)):continue
            net=v-EXTRA_SLIP*max(e,x)/d
        except (KeyError,TypeError,ValueError,ZeroDivisionError):continue
        seen.add(ev);groups.setdefault(key,[]).append(net)
    out={}
    for (name,schema,side,route,barrier),vals in groups.items():
        win=sum(v>0 for v in vals);loss=sum(v<0 for v in vals);gp=sum(v for v in vals if v>0);gl=-sum(v for v in vals if v<0);pf=gp/gl if gl else None
        out.setdefault(name,[]).append(dict(schema=schema,side=side,order=route,barrier=barrier,n=len(vals),wins=win,losses=loss,pf=pf,net_r=sum(vals),review_ready=len(vals)>=30 and win>0 and loss>0 and pf is not None and pf>1.15))
    return {'min_n':30,'min_pf_strict':1.15,'automatic_paper':False,'routes':out,'review_ready_routes':sum(any(v['review_ready'] for v in vals) for vals in out.values())}


def legacy_evidence_compatible(h):
    return not (manual.is_manual(h) or any(h.get(k) for k in ('v1713_policy','v1715_policy','v1713_migrated','v1715_migrated','v172_quality','v175_btc_impulse')) or any((h.get('v167_expected') or {}).get(k) for k in ('v175_btc_impulse','v174_geometry_trend','v172_quality')))

def old_evidence(h):
    # V180 outcomes remain independent of historical A-policy evidence.
    return not target10_audit.marked(h) and not rehab.marker(h) and legacy_evidence_compatible(h)

def pending_policy_reason(a):
    # Check persistence of an already admitted order, not eligibility to train
    # the legacy model. A valid V180 B/C receipt is not a legacy A label.
    try:
        z=a.get('sizing') or {}
        w=z.get('primary_leverage_witness') or {}
        new_policy=type(w) is dict and ('funded_economics_policy' in w or 'min_funded_risk' in w)
        if new_policy:
            # New receipts prove actual money at their original placement; a
            # scaled legacy threshold may otherwise cancel a valid new LIMIT.
            valid_money=(w.get('funded_economics_policy') in (PRIMARY_FUNDED_ECONOMICS_POLICY,CLEAN_FUNDED_ECONOMICS_POLICY,CLEAN_ECONOMICS_V2_POLICY) and
                         _valid_primary_leverage_record(a,z))
        else:
            valid_money=float(z.get('v168_net_tp_usd',0)) >= (dna.minimum_tp(a) if a.get('v171_runner') else REFERENCE_MIN_TP)*recorded_scale(z)-1e-8
        if (dna.enabled() and not a.get('v171_runner')) or not (compatible_reservation(a) and valid_money):
            return 'LIMIT_V168_POLICY_CHANGE'
        if not legacy_evidence_compatible(a) or a.get('v1715_thesis') or a['symbol'] not in universe.ACTIVE_SYMBOLS:
            return 'LIMIT_INCOMPATIBLE_POLICY'
        activation=rehab.marker(a)
        if activation:
            ts=[activation.get('trained_before'),activation.get('confirmed_ts'),a.get('placed_ts'),a.get('expires_ts'),activation.get('expires_ts')]
            counts=(activation.get('train_n'),activation.get('holdout_n'))
            if not (rehab.enabled() and a.get('v171_runner') and a.get('order_type')=='LIMIT'
                    and activation.get('version')==rehab.VERSION and activation.get('arm') in ('B','C')
                    and all(isinstance(activation.get(k),str) and activation[k] for k in ('key','identity'))
                    and all(type(t) is int for t in ts) and ts[0]<=ts[1]<=ts[2]<ts[3]<=ts[4]
                    and all(type(n) is int for n in counts) and counts[0]>=optimizer.MIN_TRAIN and counts[1]>=optimizer.MIN_VALID
                    and all(math.isfinite(float(activation[k])) and float(activation[k])>0 for k in ('contracts','contract_size','risk_usd'))
                    and rehab.matching_size(z,activation)):
                return 'LIMIT_INCOMPATIBLE_POLICY'
        return None
    except (KeyError,TypeError,ValueError,OverflowError,AttributeError):
        return 'LIMIT_INCOMPATIBLE_POLICY'

def cancel_pending(book,a,now,reason,**details):
    key=slot(a['symbol'])
    if book.get(key+'_active') is not a or a.get('phase')!='PENDING_LIMIT' or a.get('opened_ts') is not None:
        raise ValueError('Only the same unfilled LIMIT may be cancelled')
    with pending_priority.diagnostics_scope(_primary_budget_enabled()):
        record=pending_priority.cancel_record(a,now,reason,**details)
    book.setdefault(key+'_unfilled',[]).append(record)
    # Keep original consumed signal/event; never reopen the same expired idea.
    book[key+'_active']=None
    return record


def owner_cancel_exact_sui(book,data,now):
    """One owner-authorized pending-only cancellation; never rewind past fills."""
    if independent_shadow.current_policy() is not None or type(now) is not int or now<OWNER_CANCEL_SUI_REQUESTED:return None
    a=book.get(slot('SUI_USDT')+'_active')
    if not (isinstance(a,dict) and a.get('symbol')=='SUI_USDT' and a.get('phase')=='PENDING_LIMIT'
            and a.get('opened_ts') is None and a.get('placed_ts')==OWNER_CANCEL_SUI_PLACED
            and (a.get('trade_id') or a.get('signal_id'))==OWNER_CANCEL_SUI_ID
            and a.get('signal_id')==OWNER_CANCEL_SUI_ID and 'SUI_USDT' in data):
        return None
    # Native safe_pending enforces current M1 cursor/fresh quote/no data gap/no
    # ambiguous possible fill. Never manufacture a cancellation on missing data.
    if not pending_priority.safe_pending(a,data['SUI_USDT'][0],now):return None
    return cancel_pending(book,a,now,'LIMIT_OWNER_CANCEL_NET_TP_LT_10')


def replacement_book(book,a):
    # Shallow preview: all protected OPENs, collateral, history stay intact.
    # Only the unfilled LIMIT is removed from the hypothetical reservation.
    return {**book,slot(a['symbol'])+'_active':None}


def quality_rank(c):
    """The existing rank in old monetary units, independent of order type."""
    rank=decision.rank(c)
    if c.get('v171_runner') or (c.get('v167_expected') or {}).get('structural_pilot'):
        return rank
    return (rank[0],rank[1]/recorded_scale(c.get('sizing')),rank[2])


def ranked_candidates(pool):
    return sorted(pool,key=lambda c:(tuple(-v for v in quality_rank(c)),c.get('v1684_barrier_strength',0),c.get('v168_barrier_count',0),c['rr'],c['symbol']))


def market_beats_pending(pick,pending):
    if pick.get('order_type')!='MARKET':return False
    # A saved rank is a placement-time estimate, not a fresh recalibration.
    # For older unranked reservations compare only the fresh eligible pool.
    m=pending.get('v167_expected') or {}
    if not any(k in m and m[k] is not None for k in ('v171_rank','expected_usd','structural_pilot')):return True
    return quality_rank(pick)>quality_rank(pending)


def _cat_a_observation(book,pick,now,res):
    """Count distinct plan decisions at this source clock, not fills or trade PnL."""
    st=book.setdefault('cat_a_counts',{'gate_pass':0,'gate_reject':0,'atr_known':0,'atr_unknown':0,
        'by_reason':dict.fromkeys(('CAT_A_EXHAUSTED_IMPULSE','CAT_A_BREAK_ONLY_IN_TRANSITION',
                                    'CAT_A_HTF_NEUTRAL_BOTH_ZERO','CAT_A_LOW_NET_RR'),0)})
    cache=book.get('cat_a_cycle')
    if not cache or cache['ts']!=now:
        cache=book['cat_a_cycle']={'ts':now,'seen':{}}
    ids=('symbol','signal_event_key','signal_id','v167_route','model_schema','side','order_type','entry','stop','tp')
    k=json.dumps([pick.get(n) for n in ids],separators=(',',':'))
    if k in cache['seen']:return False
    cache['seen'][k]=True
    st['gate_pass' if res['allowed'] else 'gate_reject']+=1
    # A consumed duplicate never reached the ATR check: not the same as missing data.
    if res.get('atr_status') in ('KNOWN','UNKNOWN'):
        st['atr_known' if res['atr_status']=='KNOWN' else 'atr_unknown']+=1
    for reason in set(res.get('observed_triggered_guards',res['triggered_guards'])):
        st['by_reason'][reason]=st['by_reason'].get(reason,0)+1
    return True


def _cat_a_admit_check(book,pick,now,diag=None):
    """Category A entry-quality gate at the actual PAPER admission point.

    Applies to both MARKET and LIMIT entries on primary PAPER only.
    Never modifies Shadow books, SL/TP/BE, Profit Lock, Runner, or risk rules.
    """
    if independent_shadow.current_policy() is not None:return True,None
    # New-entry-only telemetry: never retain an injected or stale old tag.
    pick.pop('cat_a_status',None)
    if not cat_a.guards_enabled():
        return True,None
    # A misconfigured activation may hold new admissions only; management continues.
    if _primary_budget_enabled():
        cfg=cat_a.CatAGuardConfig(min_net_rr=None)
        approved=os.getenv('ALFA_CAT_A_MIN_NET_RR','disabled').strip().lower()=='disabled'
    else:
        # Existing separately configured TARGET10 policy remains legacy 1.93.
        cfg=cat_a.config_from_env()
        try:approved=float(os.getenv('ALFA_CAT_A_MIN_NET_RR','1.93').strip())==cat_a.APPROVED_MIN_NET_RR
        except (ValueError,OverflowError):approved=False
    if not approved or os.getenv('ALFA_CAT_A_RELATIVE_OPPOSED','false').strip().lower()!='false':
        res={'allowed':False,'primary_reason':'CAT_A_CONFIGURATION_HOLD','triggered_guards':['CAT_A_CONFIGURATION_HOLD']}
        _cat_a_observation(book,pick,now,res)
        if diag is not None and pick.get('symbol') in diag:
            diag[pick['symbol']].setdefault('entry_routes',{})[pick.get('v167_route','UNKNOWN')]=res['primary_reason']
        return False,res
    # Explicit duplicate-signal prevention
    sig_id=pick.get('signal_id')
    if any(x is not None and (x in book.get('consumed_signals',{}) or str(x) in book.get('consumed_signals',{})) for x in (sig_id,pick.get('signal_event_key'))):
        if diag is not None and pick.get('symbol') in diag:
            diag[pick['symbol']].setdefault('entry_routes',{})[pick.get('v167_route','UNKNOWN')]='CAT_A_DUPLICATE_SIGNAL'
        res={'allowed':False,'primary_reason':'CAT_A_DUPLICATE_SIGNAL','triggered_guards':['CAT_A_DUPLICATE_SIGNAL']}
        _cat_a_observation(book,pick,now,res)
        return False,res
    z=pick.get('sizing') or {}
    payload={
        'symbol':pick.get('symbol'),
        'side':pick.get('side'),
        'entry':pick.get('entry'),
        'stop':pick.get('stop'),
        'initial_stop':pick.get('initial_stop') if pick.get('initial_stop') is not None else pick.get('stop'),
        'tp':pick.get('tp'),
        'order_type':pick.get('order_type') or pick.get('entry_type') or pick.get('execution_type') or ('LIMIT' if pick.get('v177_two_step_limit') or pick.get('phase')=='PENDING_LIMIT' else 'MARKET'),
        'quote_ts':pick.get('quote_ts') if pick.get('quote_ts') is not None else pick.get('v168_checked_quote_ts'),
        'planned_net_tp_usd':z.get('v168_net_tp_usd') if z.get('v168_net_tp_usd') is not None else pick.get('planned_net_tp_usd'),
        'planned_loss_usd':z.get('portfolio_reserved_risk_usd') if z.get('portfolio_reserved_risk_usd') is not None else pick.get('planned_loss_usd'),
        'cost_model':pick.get('cost_model'),
        'round_trip_cost_bps':pick.get('round_trip_cost_bps'),
        'cost_complete':pick.get('cost_complete'),
        'cost_source':pick.get('cost_source'),
        'context':pick.get('context') or pick.get('v178_context') or {},
        'trade_count':pick.get('trade_count'),
        'executable_size':pick.get('executable_size'),
    }
    # Native fees and slip are configured planning assumptions, not exchange fills.
    if payload['cost_model'] is None and any(key in pick for key in cat_a.COST_COMPONENT_KEYS):
        if not (payload['cost_source']=='OBSERVED_SOURCE_COST' and payload['cost_complete'] is True and payload['round_trip_cost_bps'] is not None):
            payload['cost_model']={key:pick[key] for key in cat_a.COST_COMPONENT_KEYS if key in pick}
            payload['cost_source']='NATIVE_PLAN_ESTIMATE'
    facts=(diag or {}).get(pick.get('symbol'),{}).get('cat_a_source')
    if facts is not None:
        if payload['quote_ts'] is None:payload['quote_ts']=facts.get('quote_ts')
        if not facts['atr_valid']:payload['context']={**payload['context'],'local_move_atr':None}
    res=cat_a.evaluate_entry_cat_a(payload,now_ts=now,cfg=cfg)
    res=hf_gates.category(pick,res)
    fresh=_cat_a_observation(book,pick,now,res)
    if not res['allowed']:
        reason=res['primary_reason'] or 'CAT_A_BLOCKED'
        sym=pick.get('symbol')
        route=pick.get('v167_route','UNKNOWN')
        if diag is not None and sym in diag:
            diag[sym].setdefault('entry_routes',{})[route]=reason
            rj=diag[sym].setdefault('rejections',[])
            if reason not in rj:rj.append(reason)
        if not fresh:return False,res
        log=book.setdefault('cat_a_rejections',[])
        log.append({'ts':int(now),'symbol':sym,'route':route,'signal_id':sig_id,'signal_event_key':pick.get('signal_event_key'),'atr_status':res['atr_status'],'order_type':res['order_type'],'reason':reason,'triggers':list(res['triggered_guards']),'cost_source':res['rr_audit'].get('cost_source'),'net_rr':res['rr_audit'].get('net_rr')})
        if len(log)>200:del log[:-200]
        return False,res
    return True,res


def _record_final_rejection(final_rejections,pick,reason):
    # Local per-cycle Python object identity; never attribute a route-level
    # reason to its sibling target variant. Observability never gates trading.
    if final_rejections is not None:
        final_rejections[id(pick)]=reason if isinstance(reason,str) and reason else 'NATIVE_ADMISSION_NOT_OBSERVED'


def _observed_rejection_codes(candidate):
    codes=candidate.get('rejection_codes')
    return codes if isinstance(codes,(tuple,list)) else ()


def _phase2_cooling(book,c,now):
    from atlas_cooldown import cooling
    return cooling(book,c,now)


def admit_market_replacement(sc,book,a,pick,now,cap,diag=None,final_rejections=None,*,primary_depth_required=False,primary_depth_snapshot=None):
    """PAPER transaction: stage real scanner admission; commit cancellation
    only if an independently eligible MARKET actually opens. No global risk bypass.
    """
    if entry_quiet_hours(now):return None
    if clean_profile.enabled() and _primary_budget_enabled():
        why=clean_profile.final_reason(pick)
        if why:_record_final_rejection(final_rejections,pick,why);return None
    if book.get(slot(a['symbol'])+'_active') is not a or a.get('phase')!='PENDING_LIMIT' or a.get('opened_ts') is not None or not market_beats_pending(pick,a):return None
    trial=replacement_book(book,a);k=slot(pick['symbol'])
    if not risk_slots(trial,now,cap)['free_slots'] or trial.get(k+'_active'):return None
    staged=deepcopy(pick)
    import atlas_passive_gates as passive_gates
    passive_gates.bind_replacement(pick,staged,now)
    candidate_v2.replacement(pick,staged)
    try:actual=size(staged,trial,cap,primary_final=True)
    except (KeyError,ValueError,TypeError,OverflowError):actual=None
    final_reason=(staged.get('alpha_execution_reason') or 'ALFA_PRIMARY_NET_TP_UNKNOWN') if actual is None else _primary_final_floor_reason(staged,actual.get('v168_net_tp_usd'))
    if final_reason:
        if diag is not None and pick['symbol'] in diag:diag[pick['symbol']].setdefault('entry_routes',{})[pick['v167_route']]=final_reason
        _record_final_rejection(final_rejections,pick,final_reason)
        return None
    staged['sizing']=actual
    cat_ok,cat_result=_cat_a_admit_check(book,staged,now,diag)
    candidate_v2.category(staged,cat_result)
    if not cat_ok:
        _record_final_rejection(final_rejections,pick,(cat_result or {}).get('primary_reason') or 'CAT_A_BLOCKED')
        return None
    # Re-copy bookkeeping after the gate: do not restore an older cycle on commit.
    if 'cat_a_cycle' in book:trial['cat_a_cycle']=book['cat_a_cycle']
    trial['consumed_signals']=dict(book.get('consumed_signals',{}))
    # _advance_single_slot may roll the daily record; isolate those writes.
    for suf in ('_daily','_prior_daily'):
        if k+suf in trial:trial[k+suf]=deepcopy(trial[k+suf])
    old_reasons=len(_observed_rejection_codes(staged))
    candidate_v2.recheck(staged)
    with pending_priority.diagnostics_scope(_primary_budget_enabled()):
        sc._advance_single_slot(k,sc._slot_group(staged['cluster']),{'instruments':[staged]},trial,now_ms=now,budget=cap,
            **({'primary_depth_required':True,'primary_depth_snapshot':primary_depth_snapshot} if primary_depth_required else {}))
    if primary_depth_required and isinstance(staged.get('primary_depth_admission'),dict):
        pick['primary_depth_admission']=staged['primary_depth_admission']
    opened=trial.get(k+'_active')
    if not opened or opened.get('phase')!='OPEN' or opened.get('opened_ts')!=now:
        new=_observed_rejection_codes(staged)[old_reasons:]
        reason=new[-1] if new else 'NATIVE_ADMISSION_NOT_OBSERVED'
        if primary_depth_required and isinstance(pick.get('primary_depth_admission'),dict) and pick['primary_depth_admission'].get('reason') and diag is not None:
            diag.setdefault(pick['symbol'],{}).setdefault('entry_routes',{})[pick['v167_route']]=reason
        _record_final_rejection(final_rejections,pick,reason)
        return None
    used,nom,margin=reservations(trial,now)
    if risk_slots(trial,now,cap)['unprotected_count']>MAX_UNPROTECTED or used>cap['risk_usd']+1e-6 or nom>cap['notional_usd']+1e-6 or margin>cap['deposit_usdt']+1e-6:
        _record_final_rejection(final_rejections,pick,'NATIVE_REPLACEMENT_PORTFOLIO_CAP')
        return None
    with pending_priority.diagnostics_scope(_primary_budget_enabled()):
        record=pending_priority.cancel_record(a,now,pending_priority.MARKET,replacement_symbol=opened['symbol'],replacement_signal_id=opened.get('signal_id'))
    oldkey=slot(a['symbol'])+'_unfilled'
    trial[oldkey]=list(book.get(oldkey,[]))+[record]
    book.update(trial)
    pick['sizing']=deepcopy(staged['sizing'])
    candidate_v2.placed(pick,opened)
    return record


def admit_ranked(sc,book,eligible,now,diag,limit_cancellations,replaceable=None,final_rejections=None,*,primary_depth_required=False,primary_depth_snapshots=None,primary_depth_refresh=None,alpha_context=None,rank_context=None,primary_atr_pairs=None,primary_atr_prepare=None):
    if entry_quiet_hours(now):return []
    selected=[];depth_ordinal=0
    phase2=primary_depth_refresh is not None and getattr(primary_depth_refresh,'_two_phase',False) is True
    if primary_depth_required:
        # No candidate may inherit an earlier final check. Same native
        # per-symbol observation is carried to the actual creation boundary.
        for c in eligible:c.pop('primary_depth_admission',None)
    def record_depth(pick):
        nonlocal depth_ordinal
        r=pick.get('primary_depth_admission')
        if primary_depth_required and isinstance(r,dict):
            depth_ordinal+=1;r['attempt_ordinal']=depth_ordinal
    def snapshot(pick):
        return primary_depth_snapshots.get(pick['symbol']) if isinstance(primary_depth_snapshots,dict) else None
    queue=ranked_candidates(eligible)
    if hf_btc_gate.enabled():
        admitted=[]
        for c in queue:
            observation=hf_btc_gate.check(c,now)
            if observation is not None:
                d=diag.setdefault(c['symbol'],{}).setdefault('hf_long_btc_gate',{'counts':{},'examples':[]})
                status=observation['status'];d['counts'][status]=d['counts'].get(status,0)+1
                if len(d['examples'])<12:d['examples'].append({**observation,'route':c.get('v167_route'),'signal_id':c.get('signal_id'),'order_type':c.get('order_type')})
                if observation['reason']:
                    _record_final_rejection(final_rejections,c,observation['reason']);continue
            admitted.append(c)
        queue=admitted
    if phase2 and primary_depth_required and alpha_context is not None:
        import atlas_alpha_rank
        if atlas_alpha_rank.enabled():
            queue=atlas_alpha_rank.order(queue,*alpha_context)
    # Optional ranking never changes the candidate set or native checks.
    rank_switches=(False,False,False);rank_observations={};rankmod=None;rank_competing=set()
    if phase2 and primary_depth_required and rank_context is not None and alpha_context is not None and _primary_budget_enabled():
        import alfa_rank_modifiers as rankmod
        from atlas_intraday import _SCOPE as native_scope, phase_two_authorized
        scope=native_scope.get()
        if (scope is not None and scope.get('book') is book and scope.get('nominal_ms')==now
                and getattr(primary_depth_refresh,'_phase2_authority',None) is phase_two_authorized):
            rank_switches=rankmod.flags()
        ict_rank=any(ict.bonus(c) for c in queue)
        if any(rank_switches) or ict_rank:
            import atlas_alpha_rank
            by_symbol,flow_by_symbol=rank_context
            initial_cap=budget(book)
            free_now=risk_slots(book,now,initial_cap)['free_slots']
            possible=[i for i,c in enumerate(queue) if not book.get(slot(c['symbol'])+'_active')]
            # Do no additional gate evaluation if no potential competition.
            if len(possible)>free_now or len({queue[i]['symbol'] for i in possible})<len(possible):
                valid=[];seen_variants=set()
                for i in possible:
                    c=queue[i]
                    try:
                        identity=tuple(c.get(k) for k in ('symbol','side','signal_event_key','order_type','entry','stop','tp'))
                        # Same causal preconditions as the native first
                        # GET. These are rank eligibility only, never a new gate.
                        from alfa_jit_depth_refresh import _fresh_quote
                        known=c.get('signal_known_ts')
                        if (identity in seen_variants or clean_profile.final_reason(c) or _phase2_cooling(book,c,now)
                                or not phase_two_authorized(c,now,now) or not primary_depth_refresh.confirmed(c)
                                or not alt_horizon.jit_eligible(c,now) or snapshot(c)
                                or type(known) is not int or not 0<=now-known<sc.trigger_age_limit(c.get('trigger_tf'))
                                or c.get('quote_valid') is not True
                                or not _fresh_quote(c,{'best_bid':c.get('bid'),'best_ask':c.get('ask')},now)
                                or not gate.check(c,{},book,now,defer_flow=True)['ok']):
                            continue
                        staged=deepcopy(c)
                        trial=dict(book)
                        for key in ('cat_a_counts','cat_a_cycle','cat_a_rejections'):
                            if key in book:trial[key]=deepcopy(book[key])
                        actual=size(staged,trial,initial_cap,primary_final=True)
                        if actual is None:continue
                        staged['sizing']=actual
                        passed,_=_cat_a_admit_check(trial,staged,now,diag=deepcopy({c['symbol']:diag.get(c['symbol'],{})}))
                        if not passed or _primary_final_floor_reason(staged,actual.get('v168_net_tp_usd')):continue
                        valid.append(i);seen_variants.add(identity)
                    except Exception:
                        # A scoring/preflight error is neutral, not a gate.
                        continue
                if len(valid)>=2 and free_now>0:
                    original=list(queue)
                    try:
                        symbol_rows={r['symbol']:r for r in alpha_context[0] if isinstance(r,dict) and isinstance(r.get('symbol'),str)}
                        for i in valid:
                            c=queue[i];rank_observations[id(c)]=rankmod.observe(c,by_symbol.get(c['symbol'],()),{**flow_by_symbol.get(c['symbol'],{}),'symbol':c['symbol']},now,rank_switches)
                        points=[atlas_alpha_rank._score(c,symbol_rows.get(c['symbol'],{}),i+1)['rank_score']
                                if atlas_alpha_rank.enabled() else -float(i) for i,c in enumerate(queue)]
                        symbols={queue[i]['symbol'] for i in valid}
                        rank_competing={id(queue[i]) for i in valid
                            if len(symbols)>free_now or sum(queue[j]['symbol']==queue[i]['symbol'] for j in valid)>1}
                        original=list(queue)
                        if ict_rank:points=[p+ict.bonus(c) for p,c in zip(points,queue)]
                        queue=rankmod.order(queue,valid,free_now,rank_observations,points)
                        if ict_rank:
                            for chosen in queue:
                                if isinstance(chosen.get(ict.TAG),dict):
                                    chosen[ict.TAG]['rank']={'competing':id(chosen) in rank_competing,'bonus_points':ict.bonus(chosen) if id(chosen) in rank_competing else 0.}
                        alpha_context[1]['clean_rank_only']={'version':rankmod.VERSION,'eligible':len(valid),'free_slots':free_now,
                            'reordered':any(x is not y for x,y in zip(original,queue)),
                            'weights':{'sweep':.6,'delta':.6,'context':3.},'mode':'RANK_ONLY'}
                    except Exception:
                        queue=original
                        rank_observations.clear();rank_competing.clear()
    for pick in queue:
        if clean_profile.enabled() and _primary_budget_enabled():
            why=clean_profile.final_reason(pick)
            if why:_record_final_rejection(final_rejections,pick,why);continue
        k=slot(pick['symbol'])
        if phase2 and _phase2_cooling(book,pick,now):
            _record_final_rejection(final_rejections,pick,'PHASE2_SYMBOL_SIDE_COOLDOWN')
            continue
        cap=budget(book)
        free=risk_slots(book,now,cap)['free_slots']
        if not free:
            if replaceable is None or selected:break
            if phase2:
                # Adaptive currently cannot nominate with an active position.
                # Never introduce a delayed cancellation of another pending
                # order from a t0 observation without a causal fill recheck.
                _record_final_rejection(final_rejections,pick,'PHASE2_PENDING_REPLACEMENT_UNPROVEN')
                continue
            if not market_beats_pending(pick,replaceable):break
            record=admit_market_replacement(sc,book,replaceable,pick,now,cap,diag,final_rejections,
                **({'primary_depth_required':True,'primary_depth_snapshot':snapshot(pick)} if primary_depth_required else {}))
            record_depth(pick)
            if record is None:continue
            limit_cancellations[replaceable['symbol']]=record
            replaceable=None
        else:
            if book.get(k+'_active'):continue
            actual=size(pick,book,cap,primary_final=True)
            if actual is None:
                if pick.get('alpha_execution_reason'):
                    diag[pick['symbol']]['entry_routes'][pick['v167_route']]=pick['alpha_execution_reason']
                _record_final_rejection(final_rejections,pick,pick.get('alpha_execution_reason'))
                continue
            pick['sizing']=actual
            cat_ok,cat_result=_cat_a_admit_check(book,pick,now,diag=diag)
            candidate_v2.category(pick,cat_result)
            if not cat_ok:
                _record_final_rejection(final_rejections,pick,(cat_result or {}).get('primary_reason') or 'CAT_A_BLOCKED')
                continue
            final_reason=_primary_final_floor_reason(pick,actual.get('v168_net_tp_usd'))
            if final_reason:
                diag[pick['symbol']]['entry_routes'][pick['v167_route']]=final_reason
                _record_final_rejection(final_rejections,pick,final_reason)
                continue
            meta=pick.get('v167_expected') or {}
            meta.update(net_tp_usd=actual['v168_net_tp_usd'],planned_loss_usd=actual['portfolio_reserved_risk_usd'])
            if not pick.get('v171_runner') and isinstance(meta.get('p_fill'),(float,int)) and isinstance(meta.get('expected_r'),(float,int)):
                meta['expected_usd']=meta['p_fill']*actual['risk_usd']*meta['expected_r']
            def resize_for_jit(candidate,decision_ms):
                if entry_quiet_hours(decision_ms) or not _primary_funded_preview_money_ok(candidate,candidate.get('sizing')):
                    return None
                if decision_ms-candidate.get('signal_known_ts',0)>=sc.trigger_age_limit(candidate.get('trigger_tf')):
                    return None
                if phase2 and (_phase2_cooling(book,candidate,decision_ms) or not risk_slots(book,decision_ms,cap)['free_slots']):
                    return None
                # The primary leverage receipt historically binds verified_ts
                # to placed_ts. Re-run native sizing, not timestamp rewriting.
                trial={**book,'_v168_asof':decision_ms}
                for key in ('cat_a_counts','cat_a_cycle','cat_a_rejections'):
                    if key in book:trial[key]=deepcopy(book[key])
                staged=deepcopy(candidate)
                ref=staged.get('sizing') or {}
                with alt_horizon.jit_reissue(candidate,staged,now,decision_ms) as valid:
                    if not valid:return None
                    z=size(staged,trial,cap,primary_final=True)
                    if not _primary_funded_preview_money_ok(staged,z):
                        return None
                    comparable=('contracts','contract_size','contract_step','position_usdt','risk_usd',
                                'portfolio_reserved_risk_usd','v168_net_tp_usd','v168_net_rr_usd',
                                'v168_reserved_margin_usd','v168_leverage')
                    if any(z.get(f)!=ref.get(f) for f in comparable):
                        return None
                    staged['sizing']=z
                    ok,_r=_cat_a_admit_check(trial,staged,decision_ms,diag=deepcopy({staged["symbol"]:diag.get(staged["symbol"],{})}))
                    if not ok or _primary_final_floor_reason(staged,z.get('v168_net_tp_usd')):
                        return None
                    candidate.pop('cat_a_status',None)
                    if 'cat_a_status' in staged:candidate['cat_a_status']=deepcopy(staged['cat_a_status'])
                    return z
            # Optional ATR child. Only the baseline remains in the rank queue;
            # the child must independently pass actual funded economics/CatA.
            atr_pair=(primary_atr_pairs or {}).get(id(pick)) if primary_atr_pairs is not None else None
            try:
                if atr_pair is None and primary_atr_prepare is not None:
                    atr_pair=primary_atr_prepare(pick,cap)
                if atr_pair is not None:
                    alternate=atr_pair.adjusted
                    if (atr_pair.base is not pick or atr_pair.cycle is not primary_depth_refresh
                            or not phase2 or _phase2_cooling(book,alternate,now)):
                        atr_pair=None
                    else:
                        atr_z=size(alternate,book,cap,primary_final=True)
                        if not _primary_funded_preview_money_ok(alternate,atr_z):
                            atr_pair=None
                        else:
                            alternate['sizing']=atr_z
                            trial=dict(book)
                            for key in ('cat_a_counts','cat_a_cycle','cat_a_rejections'):
                                if key in book:trial[key]=deepcopy(book[key])
                            atr_ok,_r=_cat_a_admit_check(trial,alternate,now,diag=deepcopy({alternate['symbol']:diag.get(alternate['symbol'],{})}))
                            if not atr_ok:atr_pair=None
            except Exception:
                atr_pair=None
            atr_selected={}
            old_reasons=len(_observed_rejection_codes(pick))
            candidate_v2.recheck(pick)
            from contextlib import nullcontext
            rank_scope=nullcontext()
            if rankmod is not None and any(rank_switches):
                try:
                    by_symbol,flow_by_symbol=rank_context
                    series=by_symbol.get(pick['symbol'],());tape={**flow_by_symbol.get(pick['symbol'],{}),'symbol':pick['symbol']}
                    observation=rank_observations.get(id(pick))
                    if observation is None:observation=rankmod.observe(pick,series,tape,now,rank_switches)
                    observation=dict(observation,rank_competition_eligible=id(pick) in rank_competing,
                                     rank_bonus_points=rankmod.bonus(observation) if id(pick) in rank_competing else 0.)
                    rank_scope=rankmod.admission(pick,series,tape,now,rank_switches,observation)
                except Exception:
                    rank_scope=rankmod.admission(pick,(),{},now,rank_switches,
                                                 rankmod.unknown_observation(now,rank_switches))
            with rank_scope as rank_holder,pending_priority.diagnostics_scope(_primary_budget_enabled()):
                sc._advance_single_slot(k,sc._slot_group(pick['cluster']),{'instruments':[pick]},book,now_ms=now,budget=cap,
                    **({'primary_depth_required':True,'primary_depth_snapshot':snapshot(pick)} if primary_depth_required else {}),
                    **({'primary_depth_refresh':primary_depth_refresh,'primary_depth_resizer':resize_for_jit}
                       if primary_depth_required and primary_depth_refresh is not None else {}),
                    **({'primary_atr_pair':atr_pair,'primary_atr_selected':atr_selected} if atr_pair is not None else {}))
                if rankmod is not None and rank_holder is not None:
                    rankmod.finalize(book.get(k+'_active'),rank_holder)
            if atr_selected.get('candidate') is not None:pick=atr_selected['candidate']
            record_depth(pick)
            if not book.get(k+'_active'):
                new=_observed_rejection_codes(pick)[old_reasons:]
                reason=new[-1] if new else 'NATIVE_ADMISSION_NOT_OBSERVED'
                if primary_depth_required and isinstance(pick.get('primary_depth_admission'),dict) and pick['primary_depth_admission'].get('reason'):
                    diag.setdefault(pick['symbol'],{}).setdefault('entry_routes',{})[pick['v167_route']]=reason
                if reason==hf_btc_gate.REASON and isinstance(pick.get(hf_btc_gate.KEY),dict):
                    d=diag.setdefault(pick['symbol'],{}).setdefault('hf_long_btc_gate',{'counts':{},'examples':[]})
                    d['final_recheck_blocked']=d.get('final_recheck_blocked',0)+1
                    if len(d['examples'])<12:d['examples'].append({**pick[hf_btc_gate.KEY],'route':pick.get('v167_route'),'signal_id':pick.get('signal_id'),'order_type':pick.get('order_type'),'phase':'FINAL_RECHECK'})
                _record_final_rejection(final_rejections,pick,reason)
                continue
            cap_night_limit(book[k+'_active'])
            candidate_v2.placed(pick,book[k+'_active'])
        if primary_depth_required:
            import atlas_passive_gates as passive_gates
            passive_gates.stamp(pick,book[k+'_active'],now,book)
        selected.append(pick)
        book['admissions']=book.get('admissions',0)+1
        diag[pick['symbol']]['entry_routes'][pick['v167_route']]='SELECTED'
        # A refreshed order is actually decided later than the frozen scan.
        placed=book.get(k+'_active',{}).get('placed_ts',now) if primary_depth_refresh is not None else now
        gate.record_pick(book,pick,placed)
        if primary_depth_refresh is not None:
            from alfa_jit_depth_refresh import refreshed_pass
            # A later t1 commitment cannot causally fund a second t0 order.
            if refreshed_pass(pick):break
        if len(selected)>=MAX_UNPROTECTED:break
    return selected


def update(sc,book,state,inputs,transfers=(),allow_new=True,manual_requests=(),flow=None,*,opposing_zone=False,jit_depth_fetcher=None,jit_deals_refresh=False,two_phase=False,depth_fallback=False):
    with alt_horizon.cycle(state['updated_ts'],state['instruments'],_primary_budget_enabled(),opposing_zone=opposing_zone):
        return _update(sc,book,state,inputs,transfers,allow_new,manual_requests,flow,jit_depth_fetcher=jit_depth_fetcher,
                       **({'jit_deals_refresh':True} if jit_deals_refresh is True else {}),
                       **({'two_phase':True} if two_phase is True else {}),
                       **({'depth_fallback':True} if depth_fallback is True else {}))

def _update(sc,book,state,inputs,transfers=(),allow_new=True,manual_requests=(),flow=None,*,jit_depth_fetcher=None,jit_deals_refresh=False,two_phase=False,depth_fallback=False):
    private_policy=independent_shadow.current_policy()
    clean_cutover=clean_profile.cutover() if private_policy is None else None
    if clean_cutover is not None:allow_new=False
    if private_policy is None:independent_shadow.observe_feed(sc,book,state,inputs,flow)
    elif manual_requests:raise ValueError('Manual requests forbidden in independent Shadow')
    now=int(state['updated_ts']);book.setdefault('started_ts',now)
    jit_cycle=None;phase2=False
    if (jit_depth_fetcher is not None and private_policy is None and _primary_budget_enabled()
            and allow_new and not manual_requests and not candidate_v2.enabled()):
        from alfa_jit_depth_refresh import Cycle
        tape_report=(state.get('health') or {}).get('trade_flow_diagnostics')
        from mexc_microstructure_v164 import TRADE_FLOW_DIAGNOSTIC_VERSION
        import atlas_intraday as pilot
        native_scope=pilot._SCOPE.get()
        phase2=(two_phase is True and native_scope is not None and native_scope.get('book') is book
                and native_scope.get('two_phase') is True and native_scope.get('nominal_ms')==now
                and (state.get('health') or {}).get('microstructure_schedule')=='TWO_PHASE')
        deals=(jit_deals_refresh is True and native_scope is not None
               and native_scope.get('book') is book and native_scope.get('jit_deals_refresh') is True
               and native_scope.get('coexistence') is True and native_scope.get('nominal_ms')==now)
        jit_cycle=Cycle(jit_depth_fetcher,now,**({'trade_flow_diagnostics':True}
            if type(tape_report) is dict and tape_report.get('version')==TRADE_FLOW_DIAGNOSTIC_VERSION else {}),
            **({'jit_deals_refresh':True,'candidate_authority':pilot.legacy_deals_authorized} if deals else {}),
            **({'two_phase':True,'phase2_authority':pilot.phase_two_authorized} if phase2 else {}),
            **({'depth_fallback':True} if phase2 and depth_fallback is True else {}))
    audit=CycleAudit(now,origin_diagnostics=_primary_budget_enabled(),market_diagnostics=_primary_budget_enabled(),base_context_diagnostics=_primary_budget_enabled(),
        native_ab_session=(book.get(paper_session.KEY) or {}).get('id') if private_policy is None and _primary_budget_enabled() else None,
        native_ab_build=os.getenv('GITHUB_SHA'))
    clean_diag_requested=(os.getenv(clean_diag.FLAG)=='true' and private_policy is None and _primary_budget_enabled()
        and audit.private is None and clean_profile.economics_v2() and not candidate_v2.enabled()
        and allow_new and not manual_requests)
    clean_path=clean_diag.make_cycle(now,ordinary=True,clean_scope=True) if clean_diag_requested else None
    import alfa_h1_atr_dual as atr_dual
    atr_native=atr_dual.enabled(jit_cycle,book,now,audit)
    atr_sources={};atr_final_sources={};atr_pairs={};atr_outcomes={}
    depth_target_counts={'threshold_ms':2000,'targets':0,'fresh':0,'stale':0,'unknown':0,'max_age_ms':None,'by_symbol':{}}
    measure_depth=_primary_budget_enabled() and (state.get('health') or {}).get('source')=='GITHUB_ACTIONS' and (state.get('health') or {}).get('microstructure_schedule')=='DEPTH_LAST'
    if book.get('last_run_ts',-1)>=now:raise ValueError('Non-monotonic v16.8 time')
    specs={s['symbol']:s for s in sc.INSTRUMENTS};specs.update({r['symbol']:sc.instrument_spec(r['symbol']) for r in state['instruments'] if r['symbol'] not in specs});book['_v167_slots']=universe.slots(book,[slot(s['symbol']) for s in sc.INSTRUMENTS]);book['_v168_asof']=now
    book['consumed_signals']={k:v for k,v in book.get('consumed_signals',{}).items() if 0<=now-v<DAY}
    book['v168_probe_seen']={k:v for k,v in book.get('v168_probe_seen',{}).items() if 0<=now-v<quota.TTL}
    data={};diag={}
    row_keys=('candles_1m','candles_5m','candles_15m','_trend_h1','_trend_h4','contract_spec','liquidation_metadata','liquidation_mark','quote_valid','analysis_fresh','trend_tick_valid','quote_ts','bid','ask','price','relative_alpha','v178_relative')
    for row in state['instruments']:
        sym=row['symbol'];raw=deepcopy(inputs.get(sym) or {})
        row_seed={k:(None if k in row_keys else v) for k,v in row.items()}
        base={**deepcopy(row_seed),**{k:v for k,v in raw.items() if k!='_alpha_candidates' and not k.startswith('_v164_')}}
        for k in row_keys:
            if k in row:base[k]=deepcopy(row[k])
        fund=raw.get('_v164_funding_fields')
        if fund is not None:
            for k in ('funding_events','funding_data_status','funding_history_incomplete'):base.pop(k,None)
            base.update(fund)
        data[sym]=(base,raw.get('_alpha_candidates',[]),*[closed_prefix(prev.bars(sc,row.get('_potential_series',{}).get(tf,row.get(k,[]))),step,now) for k,step,tf in (('candles_1m',60000,'Min1'),('candles_5m',300000,'Min5'),('candles_15m',900000,'Min15'),('_trend_h1',3600000,'Min60'),('_trend_h4',14400000,'Hour4'))])
    # Carry legitimate OPENs and LIMITs into the next chronological scan.
    # Never discard an admitted reservation merely because a second slot exists.
    existing=positions(book)
    # v17.6: an already resting LIMIT is only ever shortened to the lifetime cap (chronological fills are kept).
    gate.cap_pending_expiry(existing,now)
    for active in existing:
        cap_night_limit(active)
    # v17.6: fresh public order-flow snapshots (spread / book / trade imbalance), same freshness rule as the research flow.
    flow_snaps={sym:flow_fresh((flow or {}).get(sym),now) for sym in data}
    # No fabricated spread history for deferred symbols. Only actual phase2
    # BBOs can enter the rolling history, after their decision is complete.
    if not phase2:gate.observe(book,flow_snaps,now)
    selected_manual,manual_results=manual.prepare_requests(book,manual_requests,now,positions(book),rows(book,'_history')) if manual_requests else ({},{})
    # Advance OPENs before PENDING_LIMIT, regardless of symbol order.
    for sym in sorted(data,key=lambda sym:bool((book.get(slot(sym)+'_active') or {}).get('phase')=='PENDING_LIMIT')):
        base=data[sym][0];k=slot(sym)
        a=book.get(k+'_active')
        if book.get(k+'_active'):
            req_for_sym=selected_manual.get(sym)
            with pending_priority.diagnostics_scope(_primary_budget_enabled()):
                sc._advance_single_slot(k,sc._slot_group(base['cluster']),{'instruments':[deepcopy(base)]},book,now_ms=now,advance_only=True,manual_request=req_for_sym if (req_for_sym and req_for_sym.get('kind')!='CANCEL_PENDING') else None)
            a=book.get(k+'_active')
            if a:mark_risk_check(a,base,now)
    # Owner-authorized cash movement after normal lifecycle, before new sizing.
    # No change to active positions or their own recorded economics.
    if capital400.eligible(book) and private_policy is None and clean_cutover is None and not manual_requests:
        bal,eq=account_equity(book)
        capital400.apply(book,bal,eq,reservations(book,now)[2],now)
    # Chronological fills and expiry were resolved before these decisions.
    # Administrative cancellation is not a closed trade or a historical fill label.
    limit_cancellations={}
    owner_cancelled=owner_cancel_exact_sui(book,data,now)
    if owner_cancelled is not None:limit_cancellations['SUI_USDT']=owner_cancelled
    # Cancel only excess, provably still-unfilled reservations after advancement.
    # If a verified lock lapses, already filled positions continue to be managed.
    for a in sorted(positions(book),key=lambda a:(a.get('placed_ts',0),a['symbol']),reverse=True):
        if a.get('phase')!='PENDING_LIMIT' or a['symbol'] not in data:continue
        reason=pending_policy_reason(a)
        excess=risk_slots(book,now)['unprotected_count']>MAX_UNPROTECTED
        if (reason or excess) and pending_priority.safe_pending(a,data[a['symbol']][0],now):
            limit_cancellations[a['symbol']]=cancel_pending(book,a,now,reason or 'LIMIT_RISK_SLOTS_CAP',**({'sizing':deepcopy(a.get('sizing'))} if reason=='LIMIT_V168_POLICY_CHANGE' else {}))
    for a in positions(book):
        if a.get('phase')!='PENDING_LIMIT':continue
        req_for_sym=selected_manual.get(a['symbol'])
        if req_for_sym and req_for_sym.get('kind')=='CANCEL_PENDING' and manual.same_trade(a,req_for_sym):
            limit_cancellations[a['symbol']]=cancel_pending(book,a,now,'LIMIT_MANUAL_CANCEL',manual_request_id=req_for_sym['issue'],manual_requested_ts=req_for_sym['requested_ts'],manual_actor=req_for_sym['actor'])
            continue
        if a['symbol'] not in data:continue
        current_cap=budget(book);used_now,nom_now,margin_now=reservations(book,now)
        if (used_now>current_cap['risk_usd']+1e-8 or nom_now>current_cap['notional_usd']+1e-8 or margin_now>current_cap['deposit_usdt']+1e-8) and pending_priority.safe_pending(a,data[a['symbol']][0],now):
            limit_cancellations[a['symbol']]=cancel_pending(book,a,now,'LIMIT_ALLOCATION_CAP')
            continue
        info=pending_priority.departure(a,data[a['symbol']][0],now)
        if info:
            reason=info.pop('reason')
            limit_cancellations[a['symbol']]=cancel_pending(book,a,now,reason,**info)
    # One owner-authorized ALFA session cutover; never admit in the cutover cycle.
    reset_status=None
    if private_policy is None and paper_session.requested_v3():
        allow_new=False
        reset_status=paper_session.attempt_v3(book,now)
        if reset_status['status']!='RESET_DONE':
            raise ValueError('ALFA V3 reset requires confirmed flat')
    elif private_policy is None and paper_session.requested_v2():
        allow_new=False
        reset_status=paper_session.attempt_v2(book,now)
        if reset_status['status']!='RESET_DONE':
            raise ValueError('ALFA V2 reset requires confirmed flat')
    elif private_policy is None and paper_session.requested() and book.get(paper_session.KEY) is None:
        allow_new=False
        reset_status=paper_session.attempt(sc,book,data,now)
        if reset_status['status']!='RESET_DONE':
            raise ValueError('ALFA clean start awaiting confirmed market evidence: '+str(reset_status))
    replaceable=None;candidate_book=book
    remaining=[a for a in positions(book) if a.get('phase')=='PENDING_LIMIT']
    if allow_new and len(remaining)==1 and not risk_slots(book,now)['free_slots']:
        a=remaining[0]
        if a['symbol'] in data and pending_priority.safe_pending(a,data[a['symbol']][0],now):
            trial=replacement_book(book,a)
            if risk_slots(trial,now,budget(book))['free_slots']:
                replaceable=a;candidate_book=trial
    # Prune retired R24_* routes from live shadow memory so only the 4 promoted R24 routes remain.
    for _pk in ('v168_probe_history','v168_probe_unfilled'):
        if isinstance(book.get(_pk),list):
            book[_pk]=[h for h in book[_pk] if not (str(h.get('v167_route') or h.get('route') or '').startswith('R24_') and (h.get('v167_route') or h.get('route')) not in setups.ROUTES)]
    if isinstance(book.get('v168_probes'),dict):
        for _k in [k for k,v in book['v168_probes'].items() if str(v.get('v167_route') or v.get('route') or '').startswith('R24_') and (v.get('v167_route') or v.get('route')) not in setups.ROUTES]:
            book['v168_probes'].pop(_k,None)
    probe_advance(sc,book,data,now)
    paired.advance(sc,book,data,now)
    rehab.record_failures(book,rows(book,'_history'),now)
    # Rebuild the dedup index from recent real attempts before administrative pruning.
    # This also protects migrated books whose seen index is missing/incomplete.
    for a in list(book.get('v168_probes',{}).values())+book.get('v168_probe_history',[])+book.get('v168_probe_unfilled',[]):
        ev=a.get('signal_event_key') or a.get('signal_id');placed=a.get('placed_ts')
        if ev and isinstance(placed,int) and 0<=now-placed<quota.TTL and a.get('model_schema') and a.get('symbol'):
            key=':'.join((a['symbol'],a['model_schema'],a.get('order_type') or a.get('route') or '',a.get('v168_barrier_class') or '0',str(ev)))
            book['v168_probe_seen'].setdefault(key,placed)
    quota.retire(book,book.setdefault('v168_probes',{}),book.get('v168_probe_history',[]),now,field='v168_quota_cancelled')
    import atlas_passive_gates as passive_gates
    import alfa_limit_tape_absence as tape_absence
    history=[h for h in rows(book,'_history') if old_evidence(h)];unfilled=[h for h in rows(book,'_unfilled') if h.get('quality')!='ADMIN_CANCEL' and 0<float((h.get('sizing') or {}).get('portfolio_reserved_risk_usd',REFERENCE_MAX_RISK))<=REFERENCE_MAX_RISK*recorded_scale(h.get('sizing'))+1e-8];pool=[];watch_pool=[];cap=budget(book)
    # Incompatible newer-policy shadow outcomes remain stored, not exact old-policy labels.
    learning_unfilled=[h for h in unfilled if not target10_audit.marked(h)]
    probe_history=[h for h in book.get('v168_probe_history',[]) if old_evidence(h)]
    probe_unfilled=[h for h in book.get('v168_probe_unfilled',[]) if old_evidence(h)]
    transfers=[(h,source) for h,source in transfers if old_evidence(h)]
    relative_prepared=[]
    alt_trend_frames={}
    evidence_history=history+probe_history
    dna_cache=dna.EvidenceCache(evidence_history,now) if dna.enabled() else None
    for sym,(base,raw,m1,m5,m15,h1,h4) in data.items():
        series=(m1,m5,m15,h1,h4)
        audit.symbol(sym,base,series,flow_snaps[sym])
        event_index=None
        d=diag[sym]=dict(disposition='WATCH',candidates=0,rejections=[],target_options=[],entry_routes={},detected=0)
        advice=ict.position_advice(book.get(slot(sym)+'_active'),series,now)
        if advice is not None:d['ict_propulsion_advice']=advice
        # Observe each symbol even while new entries are disabled; stale data
        # stays explicitly UNKNOWN. Exceptions cannot affect the trading path.
        alt_trend_frames[sym]={'status':'UNKNOWN'}
        try:
            if (not base.get('retired_symbol') and sym not in universe.RETIRED_SYMBOLS
                and base.get('analysis_fresh') and base.get('quote_valid')
                and base.get('trend_tick_valid') and 0<=now-base.get('quote_ts',0)<=60000):
                alt_trend_frames[sym]=alt_trend.market_frame(m15,now)
                if private_policy is None:market_receipts.context_frame(sym,m15,now,alt_trend_frames[sym])
        except Exception:
            pass
        if base.get('retired_symbol') or sym in universe.RETIRED_SYMBOLS or not allow_new or not (base.get('analysis_fresh') and base.get('quote_valid') and base.get('trend_tick_valid') and base.get('contract_spec') and 0<=now-base.get('quote_ts',0)<=60000):
            d['entry_routes']=dict.fromkeys(ALL_ROUTES,'DATA_UNAVAILABLE' if allow_new else 'DRAIN_ONLY');continue
        if not 0<float(base['bid'])<=float(base['ask']) or not math.isfinite(float(base['ask'])):
            d['entry_routes']=dict.fromkeys(ALL_ROUTES,'DATA_UNAVAILABLE');continue
        stc=st.select(sc,base,[],book['consumed_signals'],now,'ST_M15_CONTROL',m1=m1,m15=m15,h1=h1,contract=base['contract_spec'],spec=specs[sym]);d['st_reason']=stc.get('st166',{}).get('reason')
        new,route_reasons=entries.select(sc,base,book['consumed_signals'],now,m1=m1,m5=m5,m15=m15,h1=h1,spec=specs[sym],defer_target=True)
        smc_zones=smc.structure_map(series,now,float(base['tick']),symbol=sym)
        early_new,early_reasons,local=early.select(sc,base,book['consumed_signals'],now,m1=m1,m5=m5,m15=m15,h1=h1,spec=specs[sym],market_break_retest=(_primary_budget_enabled() and dna.enabled() and dna.asset_class(sym)=='ALT' and cat_a.guards_enabled() and early.market_break_retest_enabled() and replaceable is None and not book.get(slot(sym)+'_active')))
        smc_new,smc_reasons=smc.select(sc,base,series,specs[sym],now,book['consumed_signals'],smc_zones,local=local)
        if private_policy is None and cat_a.guards_enabled():
            # Native wave() returns 0 for insufficient/gapped/stale bars or zero scale.
            # Retain its value for legacy algorithms; mark only Category A evidence.
            f=potential.complete(m5,300000,now)
            d['cat_a_source']={'quote_ts':base.get('quote_ts'),'atr_valid':bool(f and
                0<=now-f[-1].ts-300000<300000 and early.contiguous(f,300000,5)
                and math.isfinite(local.get('atr') or 0.) and (local.get('atr') or 0.)>0)}
        d['local_structure']=local
        d['smc_zones']=[{k:z[k] for k in ('kind','side','low','high','known','step','touches')} for z in sorted(smc_zones,key=lambda z:abs((z['low']+z['high'])/2-float(base['price'])))[:16]] if base.get('price') else []
        rebuilt,research_diag=setups.select(sc,base,series,specs[sym],now,book['consumed_signals'])
        d['research24']=research_diag
        # A WATCH returned by ST is diagnostics only. Its base copy may
        # carry a Legacy family and event from the scanner's display thesis;
        # route() must never count that inherited identity as another raw setup.
        candidates=[r for r in raw if route(r) and route(r) not in entries.ROUTES]
        if stc.get('status')=='READY' and stc.get('setup')=='SUPERTREND_M15_M1_PULLBACK':
            candidates.append(stc)
        alternatives=[];hf_converted=set()
        d['entry_routes']={**dict.fromkeys(ROUTES[1:4],'NO_PATTERN'),ROUTES[0]:d['st_reason'] or 'NO_PATTERN',**route_reasons,**smc_reasons,**early_reasons,**research_diag}
        for r in candidates:
            name=route(r)
            if name and name!=ROUTES[0]:d['entry_routes'][name]='DETECTED'
        # Existing passive recovery applies only to legacy retest/sweep candidates.
        for r in candidates:
            if not route(r) or r.get('order_type')!='MARKET' or route(r)==ROUTES[0]:continue
            x={**base,**r};x['rejection_codes']=[v for v in x.get('rejection_codes',[]) if v!='RESEARCH_ONLY']
            a=prev.passive(sc,x,base,specs[sym],m1,m5,m15,h1,now,force_alt=True)
            if a is not None:
                alternatives.append(a)
                if hf.active():hf_converted.add(id(a))
        seen=set();seen_clean=set()
        # New model receipts never enter legacy/Shadow or confluence pools.
        ict_new,ict_reasons=ict.nominate_observed(base,series,now,smc_zones) if private_policy is None and phase2 and hf.active() else ([],None)
        if ict_reasons is not None:d['ict_reason_diagnostics']=ict_reasons
        if hf.active() and private_policy is None:
            d['entry_routes'].update({r:('READY' if any(x['setup']==r for x in ict_new) else 'NO_ICT_CAUSAL_GEOMETRY') for r in ict.ROUTES if ict.enabled(r)})
        htf_ctx = st.context(m15, h1, now) if confluence.enabled() or dna.enabled() or paired.enabled() else None
        if audit.base_context_cycle is not None:audit.base_context(sym,htf_ctx,local,series,state.get('btc_macro'))
        # New MARKET nomination must not act as legacy confluence evidence.
        # Its own native DNA admission does not consult the confluence map.
        raw_dir_pool = [{'side': r.get('side'), 'v167_route': route(r)} for r in candidates + alternatives + new + smc_new + early_new + rebuilt if r.get('_clean_v2_adaptive_primary') is not True and not early.is_break_retest_candidate(r) and route(r) and route(r) not in RESEARCH_ROUTES and r.get('side') in (1, -1) and r.get('status') in ('READY', 'WATCH')]
        agree_map, oppose_map = confluence.direction_map(raw_dir_pool) if confluence.enabled() else ({1: set(), -1: set()}, {1: set(), -1: set()})
        for rawc in candidates+alternatives+new+smc_new+early_new+rebuilt+ict_new:
            name=route(rawc)
            if not name:continue
            route_diag=d['research24'] if name in RESEARCH_ROUTES else d['entry_routes']
            rejections=[] if name in RESEARCH_ROUTES else d['rejections']
            key=(name,rawc.get('signal_id'),rawc.get('order_type'),rawc.get('entry'),rawc.get('stop'),rawc.get('tp'),rawc.get('_clean_v2_adaptive_primary') is True)
            audit_id=audit.candidate(sym,name,rawc,primary_route=name not in RESEARCH_ROUTES)
            clean_record=clean_diag.begin(clean_path,audit_id,sym,name,rawc)
            if private_policy is None:alt_receipts.raw_signal(audit_id,rawc,sym)
            if key in seen:
                clean_diag.mark(clean_path,clean_record,scope='DUPLICATE_RAW')
                clean_diag.classify(clean_path,clean_record)
                audit.raw_result(audit_id,'DUPLICATE');continue
            seen.add(key);d['detected']+=1
            baseline_c=prepare(sc,base,rawc,history,unfilled,book['consumed_signals'],now,m1,m5,m15,h1,specs[sym])
            clean_route={**(hf.bind_raw(rawc,base) if hf.active() else rawc),'v167_route':name}
            if early.is_break_retest_candidate(rawc):clean_route['v178_context']={'entry_model':early.BREAK_RETEST}
            clean_geom=private_policy is None and _primary_budget_enabled() and clean_profile.structural_scope(clean_route)
            clean_diag.route_scope(clean_path,clean_record,clean_route,clean_geom)
            with clean_diag.scope(clean_path,clean_record,'prepare'):
                primary_c=(prepare(sc,base,rawc,history,unfilled,book['consumed_signals'],now,m1,m5,m15,h1,specs[sym],clean_primary=True)
                    if clean_geom and rawc.get('_clean_v2_adaptive_baseline') is not True and id(rawc) not in hf_converted else None)
            clean_diag.mark(clean_path,clean_record,prepare=('READY' if primary_c is not None else
                'ADAPTIVE_BASELINE_OBSERVATION_ONLY' if rawc.get('_clean_v2_adaptive_baseline') is True else
                'CLEAN_PREPARE_FAILED' if clean_geom else 'NOT_EVALUATED'))
            baseline_ready=baseline_c is not None and rawc.get('_clean_v2_adaptive_primary') is not True
            c=baseline_c if baseline_ready else primary_c
            if c is None:
                clean_diag.classify(clean_path,clean_record)
                audit.raw_result(audit_id,'V168_ROUTE_REVALIDATION')
                rejections.append('V168_ROUTE_REVALIDATION');
                if route_diag.get(name) not in ('GEOMETRY_OK','SHADOW','ELIGIBLE'):route_diag[name]='V168_ROUTE_REVALIDATION'
                continue
            if route_diag.get(name) not in ('SHADOW','ELIGIBLE'):route_diag[name]='GEOMETRY_OK'
            c["v178_origin"]=paired.origin(c)
            c["v178_context"]=paired.context(htf_ctx,local,base.get("relative_alpha"),base.get("v178_relative"),c["side"],state.get("btc_macro"))
            if early.is_break_retest_candidate(c):c['v178_context']['entry_model']=early.BREAK_RETEST
            try:
                c["v178_context"]["alt_trend_v1"]=alt_trend.trend_verdict(alt_trend_frames.get(sym),c["side"],c["v178_context"],now)
            except Exception:
                pass
            if baseline_ready:relative_prepared.append({"side":c["side"],"v178_context":c["v178_context"]})
            entry_variants=[c] if baseline_ready else []
            native_use_dna=dna.enabled() and name not in RESEARCH_ROUTES
            use_dna=native_use_dna and baseline_ready
            if use_dna and dna.asset_class(sym)=='ALT':
                dna_source_ref=None
                if private_policy is None:
                    dna_source_ref=dna_pre_cap.record(audit,audit_id,rawc,c,series,smc_zones,unfilled,state['instruments'],now)
                    if dna_source_ref is not None:
                        funded_pre_cap.record_funding(dna_source_ref['raw_id'],c,book,candidate_book,cap,replaceable,now,prepared_candidate_sha256=dna_source_ref['prepared_candidate_sha256'])
                entry_variants,why=dna.displaced(c,series,smc_zones,now)
                market,mkt_why=dna.market_variant_reason(c,series,now)
                # This native BOS submodel has only a confirmed MARKET
                # intent; do not send displaced LIMIT variants to targets.
                # Keep the protected native DNA pre-cap seam byte-identical.
                if name==early.BOS:
                    is_retest=early.is_break_retest_candidate(c)
                    if is_retest:entry_variants,why=[],mkt_why
                    if market is not None:
                        # Native H1 sizing may collapse distinct raw stops
                        # onto an identical MARKET geometry for one BOS.
                        # Preserve the earlier native original, not a clone.
                        mk=('BOS_MARKET_GEOMETRY',market.get('signal_event_key'),market['side'],
                            market['entry'],market['stop'],market['tp'],market.get('target_kind'))
                        if is_retest and mk in seen:market=None;mkt_why=why='SAME_EVENT_NATIVE_MARKET_GEOMETRY'
                        else:seen.add(mk)
                # Native detector-owned LIMIT alternative only. The frozen
                # generic pre-cap seam above is unchanged; never replace its
                # baseline, reuse the private B scope, or bypass final gates.
                if (name==early.CONTINUATION and c.get('order_type')=='LIMIT'
                        and any(rawc is r for r in early_new)
                        and _primary_budget_enabled() and cat_a.guards_enabled()
                        and dna.detector_continuation_retest_enabled()
                        and replaceable is None and not book.get(slot(sym)+'_active')):
                    proposal=dna.detector_continuation_retest_proposal(sc,c,series,smc_zones,now,
                        base=base,consumed=book['consumed_signals'],spec=specs[sym])
                    if (proposal['status']=='NATIVE_ORIGIN_CANDIDATE_ONLY'
                            and proposal['baseline']==entry_variants and proposal['baseline_reason']==why):
                        entry_variants=entry_variants+[{**x,'v178_context':{
                            **(x.get('v178_context') or {}),'entry_model':dna.CONTINUATION_RETEST_MODEL}}
                            for x in proposal['additional']]
                if audit.market_cycle is not None:audit.dna_variant(audit_id,entry_variants,market,mkt_why)
                if market is not None:entry_variants.append(market)
                if not entry_variants and not (private_policy is None and _primary_budget_enabled() and clean_profile.structural_scope(c)):
                    clean_diag.mark(clean_path,clean_record,pre_clean_reason=why)
                    clean_diag.classify(clean_path,clean_record)
                    audit.raw_result(audit_id,why)
                    route_diag[name]=why;rejections.append(why);continue
                entry_variants=[x for x in entry_variants if prev.recover_ok(x,[{**h,'model_schema':x['model_schema']} for h in unfilled if h.get('v167_route')==name],now,m1,sc.atr,base['ask'] if x['side']==1 else base['bid'])]
            passive=None if use_dna or not baseline_ready else potential.passive_alternative(c,base,m1,m5,specs[sym],now)
            if passive is not None:
                relevant=[{**h,'model_schema':passive['model_schema']} for h in unfilled if h.get('v167_route')==name]
                if prev.recover_ok(passive,relevant,now,m1,sc.atr,base['ask'] if passive['side']==1 else base['bid']):entry_variants.append(passive)
            targets=[v for x in entry_variants for v in potential_targets(x,series,now,smc_zones)]
            clean_diag.mark(clean_path,clean_record,baseline_targets=len(targets))
            use_dna=native_use_dna
            if clean_geom:
                # A baseline-only target-money rejection cannot prevent the
                # independently prepared natural primary candidate. All other
                # preparation checks remain identical.
                if primary_c is not None:
                    primary_c['v178_origin']=deepcopy(c['v178_origin'])
                    primary_c['v178_context']=deepcopy(c['v178_context'])
                    clean_entries=[]
                    if name in ict.ROUTES:
                        if ict.registered(primary_c):clean_entries=[primary_c]
                        clean_diag.mark(clean_path,clean_record,dna_path='ICT_MODEL_INVALIDATION',limit_entries=int(primary_c['order_type']=='LIMIT' and bool(clean_entries)),market_entries=int(primary_c['order_type']=='MARKET' and bool(clean_entries)))
                    elif dna.asset_class(sym)=='ALT' and use_dna:
                        clean_diag.mark(clean_path,clean_record,dna_path='ACTIVE')
                        with clean_diag.scope(clean_path,clean_record,'limit'):
                            clean_entries,limit_why=dna.displaced(primary_c,series,smc_zones,now,clean_primary=True,**({'high_freq':True} if hf.active() and not hf.adaptive_allowed(primary_c) else {}))
                        with clean_diag.scope(clean_path,clean_record,'market'):
                            clean_market,market_why=dna.market_variant_reason(primary_c,series,now,clean_primary=True,**({'high_freq':True} if hf.active() and not hf.adaptive_allowed(primary_c) else {}))
                        clean_diag.mark(clean_path,clean_record,limit_reason=limit_why,market_reason=market_why,
                            limit_entries=len(clean_entries),market_entries=int(clean_market is not None))
                        if name==early.BOS and early.is_break_retest_candidate(primary_c):
                            clean_diag.mark(clean_path,clean_record,bos_limit_suppressed=len(clean_entries))
                            clean_entries=[]
                        if clean_market is not None:clean_entries.append(clean_market)
                    else:clean_diag.mark(clean_path,clean_record,dna_path='NOT_APPLICABLE')
                    # Same retry barrier; no manufactured event identity.
                    clean_diag.mark(clean_path,clean_record,entries_before_retry=len(clean_entries))
                    clean_entries=[x for x in clean_entries if prev.recover_ok(x,[{**h,'model_schema':x['model_schema']} for h in unfilled if h.get('v167_route')==name],now,m1,sc.atr,base['ask'] if x['side']==1 else base['bid'])]
                    clean_diag.mark(clean_path,clean_record,entries_after_retry=len(clean_entries))
                    n_returned=n_duplicate=n_clean=0
                    for source_entry in clean_entries:
                        with clean_diag.scope(clean_path,clean_record,'target'):
                            clean_target_rows=potential_targets(source_entry,series,now,smc_zones,clean_primary=True,**({'high_freq':True} if hf.active() and not hf.adaptive_allowed(source_entry) else {}))
                        for x in clean_target_rows:
                            if name in ict.ROUTES and (not ict.registered(x) or x.get(PRIMARY_TARGET_ORIGIN)!='NATIVE_DETECTOR'):
                                clean_diag.note('ICT_NATIVE_TARGET_PROOF_REQUIRED');continue
                            n_returned+=1
                            k=(x['signal_event_key'],x['signal_id'],x['order_type'],x['entry'],x['stop'],x['tp'])
                            if k in seen_clean:
                                n_duplicate+=1
                                continue
                            seen_clean.add(k);targets.append(x);n_clean+=1
                            if atr_native and not hf.active():atr_sources[id(x)]=(source_entry,primary_c,series,smc_zones,base,htf_ctx,local)
                    clean_diag.mark(clean_path,clean_record,targets_returned=n_returned,duplicate_targets=n_duplicate,clean_targets=n_clean)
            clean_diag.classify(clean_path,clean_record)
            if not targets:
                route_diag[name]='SMC_NO_STRUCTURAL_TARGET' if name in smc.ROUTES+early.ROUTES else 'V168_TARGET_R_RANGE'
                rejections.append(route_diag[name])
            audit.raw_result(audit_id,'TARGET_VARIANTS' if targets else route_diag[name])
            for c in targets:
                atr_source=atr_sources.pop(id(c),None) if atr_native else None
                if use_dna:c=dna.tag(c)
                c=gate.apply_ttl(c)
                if atr_source is not None:atr_final_sources[id(c)]=(dict(c),*atr_source)
                clean_ref=bool(c.get('_clean_v2_primary_target') is True and private_policy is None and clean_profile.structural_scope(c))
                clean_diag.reference(clean_path,clean_record,c.get('_clean_v2_primary_target') is True,clean_ref)
                target_source_ref=None
                if private_policy is None:
                    target_source_ref=target_pre_ref.record_before(audit,audit_id,rawc,c,book,candidate_book,cap,replaceable,state['instruments'],now)
                # Each structural variant is sized on its actual target; no stretching SL.
                z=(_size_at_leverage(c,{'_v168_asof':now,'_v167_slots':[]},cap,research=True,clean_reference=True)
                   if clean_ref else size(c,{'_v168_asof':now,'_v167_slots':[]},cap,research=True))
                option=dict(route=c['v167_route'],rr=c['rr'],tp=c['tp'],entry=c['entry'],stop=c['stop'],side=c['side'],order_type=c['order_type'],band=c.get('v168_tp_band'),barriers=c.get('v168_barrier_count',0),barrier_levels=c.get('v1684_barrier_levels',[])[:20],entry_zone=c.get('v1686_zone'),target_zone=c.get('v1686_target_zone'),target_kind=c.get('target_kind'),projection=c.get('v1688_projection'),stop_pct=100*c['risk']/c['entry'],research_only=name in RESEARCH_ROUTES,eligible=False,money_ok=False)
                if PRIMARY_TARGET_ORIGIN in c:option[PRIMARY_TARGET_ORIGIN]=c[PRIMARY_TARGET_ORIGIN]
                if next_tp.KEY in c:option.update(tp_mode=c['tp_mode'],**{next_tp.KEY:deepcopy(c[next_tp.KEY])})
                d['target_options'].append(option)
                audit.target(audit_id,c,option)
                if private_policy is None:
                    if target_source_ref is not None:target_pre_ref.bind_target(audit,c,target_source_ref)
                    market_receipts.target(audit,c)
                    alt_receipts.target(audit,c)
                # The existing target/source bind stays byte-identical.
                if measure_depth:
                    _observe_depth_target(depth_target_counts,(flow or {}).get(sym),time.time_ns()//1000000,symbol=sym,nominal_ms=now)
                # Learn on economically rejected, but structurally and contract-valid, ideas.
                c['v1685_features']=potential.features(c,series,now)
                if use_dna:
                    if z is None:
                        option['reason']=c.get('alpha_execution_reason');rejections.append(option['reason']);continue
                    d['candidates']+=1
                    meta=dna.admission(c,z,evidence_history,now,htf_ctx,local,evidence_cache=dna_cache,btc_pressure=(state.get('btc_macro') or {}).get('pressure'),rel_alpha=base.get('relative_alpha'),btc_macro=state.get('btc_macro'));c['v167_expected']=meta
                    option.update(v171_asset_class=c['v171_asset_class'],v171_entry=c.get('v171_entry'),v171_evidence=meta['v171_evidence'],v171_preferred=meta['v171_preferred'],net_tp_usd=z['v168_net_tp_usd'],planned_loss_usd=z['portfolio_reserved_risk_usd'],risk_status=z.get('v171_risk_status'),expected_usd=None)
                    if not clean_ref:watch_pool.append(c)
                    if clean_geom and not clean_ref:
                        reference_money_ok=reference_sizing(z)['v168_net_tp_usd']>=dna.minimum_tp(c)-1e-8 and (reference_sizing(z)['portfolio_reserved_risk_usd']>=dna.RISK_TARGET-1e-8 or not dna.full_risk_required(c))
                        option.update(reference_money_ok=reference_money_ok,money_ok=False,reason='ALFA_CLEAN_BASELINE_OBSERVATION_ONLY')
                        if reference_money_ok:c['_v178_pair_sizing']=z
                        continue
                    actual=size(c,candidate_book,cap)
                    if private_policy is None and actual is None:alt_receipts.rejection(c)
                    reference_money_ok=reference_sizing(z)['v168_net_tp_usd']>=dna.minimum_tp(c)-1e-8 and (reference_sizing(z)['portfolio_reserved_risk_usd']>=dna.RISK_TARGET-1e-8 or not dna.full_risk_required(c))
                    option['money_ok']=reference_money_ok
                    if reference_money_ok and not clean_ref:c['_v178_pair_sizing']=z
                    if _primary_budget_enabled():
                        option['reference_money_ok']=reference_money_ok
                        option['money_ok']=_primary_funded_preview_money_ok(c,actual)
                    option.update(v1711_regime=meta['v1711_regime'],v1711_local_expansion=meta['v1711_local_expansion'])
                    if actual is not None:
                        option.update(net_tp_usd=actual['v168_net_tp_usd'],planned_loss_usd=actual['portfolio_reserved_risk_usd'],risk_status=actual.get('v171_risk_status'))
                        if actual.get('primary_liquidation_proof') is not None:option['primary_liquidation_proof']=actual['primary_liquidation_proof']
                    # V180 B/C may continue in Shadow, but there is no independent
                    # release receipt for a fresh primary nomination. Fail closed here,
                    # not in rehab.enabled(): existing reservations still need servicing.
                    if reference_money_ok and meta['status'] in rehab.LEGACY_REASONS and risk_slots(book,now,cap)['free_slots']:
                        option['v180_primary_gate']='HOLD_NO_INDEPENDENT_RELEASE'
                    # Preserve the native baseline observation for Shadow. Re-run only
                    # the exact authorized blocker, continuing through every later gate.
                    if private_policy is None and passive_gates.scope(now,book):
                        blocked=meta['status']==passive_gates.PROBATION_REASON
                        bypass=blocked and actual is not None and passive_gates.enabled(passive_gates.PROBATION,now,book)
                        passive_gates.observe(c,now,passive_gates.PROBATION,passive_gates.BLOCK if blocked else
                            passive_gates.PASS if meta['eligible'] else passive_gates.UNKNOWN,
                            meta['status'] if not meta['eligible'] else None,bypassed=bypass)
                        if bypass:
                            passive_gates.isolate_watch(c,watch_pool)
                            meta=dna.admission(c,z,evidence_history,now,htf_ctx,local,evidence_cache=dna_cache,
                                btc_pressure=(state.get('btc_macro') or {}).get('pressure'),rel_alpha=base.get('relative_alpha'),
                                btc_macro=state.get('btc_macro'),passive_probation=True);c['v167_expected']=meta
                    if private_policy is None:c.pop('v171_quarantine_status',None)
                    if 'v171_quarantine_status' in meta:
                        c['v171_quarantine_status']=deepcopy(meta['v171_quarantine_status']);option['v171_quarantine_status']=deepcopy(meta['v171_quarantine_status'])
                    if actual is None or not meta['eligible']:
                        reason=c.get('alpha_execution_reason') if actual is None else meta['status'];option['reason']=reason;rejections.append(reason)
                        if route_diag.get(name) not in ('ELIGIBLE','V180_CHALLENGER_ELIGIBLE'):route_diag[name]=reason
                        continue
                    c['sizing']=actual;meta.update(net_tp_usd=actual['v168_net_tp_usd'],planned_loss_usd=actual['portfolio_reserved_risk_usd']);c['rank_score']=meta['v171_rank'];option.update(eligible=True,admission=meta['status'],decision_rank=list(quality_rank(c)))
                    if jit_cycle is not None and option['money_ok'] is True:
                        jit_cycle.preview_pass(c)
                    if private_policy is None and hf.active() and name not in ict.ROUTES:ict.annotate(c,series,now)
                    pool.append(c);route_diag[name]='ELIGIBLE';d['expected']=meta;continue
                forecast=potential.analogues(c,series,now)
                option['horizons']=forecast
                option['forecast_features']=c['v1685_features']
                f=forecast.get('1080')
                c['v1684_raw_tp']=f['p_tp'] if f and c['v1685_features'] else None
                c['v1684_predicted_tp'],cal_n=potential.calibrate(c,c['v1684_raw_tp'],evidence_history,now)
                option.update(analogue_p_tp=c['v1684_raw_tp'],forecast_p_tp=c['v1684_predicted_tp'],calibration_n=cal_n)
                option['barrier_strength']=c.get('v1684_barrier_strength',0)
                if z is None:
                    option['reason']=c.get('alpha_execution_reason');rejections.append(option['reason']);
                    if route_diag.get(name) not in ('SHADOW','ELIGIBLE'):route_diag[name]=option['reason']
                    continue
                d['candidates']+=1;meta=estimate(c,history,probe_history,transfers,learning_unfilled,now,probe_unfilled)
                meta.update(expected_usd=meta['p_fill']*z['risk_usd']*meta['expected_r'],net_tp_usd=z['v168_net_tp_usd'],planned_loss_usd=z['portfolio_reserved_risk_usd']);c['v167_expected']=meta
                option.update(expected_usd=meta['expected_usd'],p_target=meta['p_target'],net_tp_usd=meta['net_tp_usd'],effective_n=meta['effective_n'],planned_loss_usd=z['portfolio_reserved_risk_usd'],eligible=False)
                if name not in RESEARCH_ROUTES and ('expected' not in d or meta['expected_usd']>d['expected']['expected_usd']):d['expected']=meta
                watch_pool.append(c)
                money_reason='V168_NET_TP_LT_7' if reference_sizing(z)['v168_net_tp_usd']<REFERENCE_MIN_TP-1e-8 else None
                option['money_ok']=money_reason is None
                if option['money_ok']:c['_v178_pair_sizing']=z
                primary_money=_primary_budget_enabled() and name not in RESEARCH_ROUTES and c.get(PRIMARY_TARGET_ORIGIN) is not None
                if primary_money:
                    option['reference_money_ok']=option['money_ok']
                    option['money_ok']=False # funded preview not evaluated yet
                if money_reason and not primary_money:
                    c['v1684_reject_reason']=money_reason;option.update(reason=money_reason,eligible=False);rejections.append(money_reason)
                    if route_diag.get(name) not in ('SHADOW','ELIGIBLE'):route_diag[name]=money_reason
                    continue
                if route_diag.get(name)!='ELIGIBLE':route_diag[name]='SHADOW'
                if name in RESEARCH_ROUTES:
                    option.update(reason='V1684_RECONSTRUCTED_RESEARCH',eligible=False);route_diag[name]='SHADOW';continue
                if confluence.enabled() and not meta['eligible']:
                    ev=confluence.route_evidence(name,int(c['side']),history,probe_history,now)
                    conf=confluence.score_candidate(c,reference_sizing(z),htf_ctx,agree_map.get(int(c['side']),set()),oppose_map.get(int(c['side']),set()),ev)
                    option['confluence']=conf
                    if not conf['eligible']:
                        option['reason']=conf['reason'];rejections.append(conf['reason']);continue
                    meta.update(expected_r=conf['expected_r'],expected_usd=conf['expected_usd'],confluence=conf,status='V170_UNIFIED_CONFLUENCE',eligible=True)
                    option.update(expected_usd=conf['expected_usd'],admission='V170_UNIFIED_CONFLUENCE',confluence_score=conf['score'])
                if not meta['eligible']:
                    pilot=smc.analogue_edge(forecast,reference_sizing(z),meta,c['v1685_features'])
                    if pilot is None:
                        trial=None
                        if decision.enabled():
                            if event_index is None:event_index=decision.event_index(sc,series,now,float(base['tick']))
                            ref_z=reference_sizing(z)
                            conditional=decision.conditioned(c,event_index,ref_z,now)
                            trial=decision.structural_pilot(c,ref_z,meta,conditional)
                        if trial is None:
                            if decision.enabled():
                                reason=('V1688_NEGATIVE_POLICY' if meta['n']>=12 and meta['effective_n']>=3 and meta['expected_r']<=0 else 'V1688_UNGROUNDED_TARGET' if c.get('target_kind') not in decision.TARGET_KINDS else 'V1688_INVALID_STRUCTURAL_PILOT')
                            else:reason='V168_NEGATIVE_EVIDENCE' if meta['n']>=3 and meta['effective_n']>=.5 and meta['expected_r']<=0 else 'V168_FORECAST_UNCERTAIN'
                            option['reason']=reason;rejections.append(reason);continue
                        # Exploratory PAPER is not a calibrated positive forecast.
                        meta.update(structural_pilot=trial,status='PAPER_STRUCTURAL_EXPLORATION',eligible=True)
                        option.update(structural_pilot=trial,p_target=None,expected_usd=None,admission='PAPER_STRUCTURAL_EXPLORATION')
                    else:
                        meta.update(expected_r=pilot['expected_r'],expected_usd=pilot['expected_usd'],paper_analogue=pilot,status='PAPER_ANALOGUE_LOWER_BOUND',eligible=True)
                        option.update(expected_usd=pilot['expected_usd'],paper_analogue=pilot,p_target=pilot['p_lower'])
                actual=size(c,candidate_book,cap)
                if primary_money:option['money_ok']=_primary_funded_preview_money_ok(c,actual)
                if actual is None:
                    option['reason']=c.get('alpha_execution_reason');rejections.append(option['reason']);
                    if route_diag.get(name) not in ('SHADOW','ELIGIBLE'):route_diag[name]=option['reason']
                    continue
                option['eligible']=True
                c['sizing']=actual;meta.update(expected_usd=meta['p_fill']*actual['risk_usd']*meta['expected_r'],net_tp_usd=actual['v168_net_tp_usd'],planned_loss_usd=actual['portfolio_reserved_risk_usd']);c['rank_score']=quality_rank(c)[1];option['decision_rank']=list(quality_rank(c));pool.append(c);route_diag[name]='ELIGIBLE'
                if jit_cycle is not None and primary_money and option['money_ok'] is True:
                    jit_cycle.preview_pass(c)
            d['target_options']=sorted(d['target_options'],key=lambda o:(bool(o.get('research_only')),not bool(o.get('eligible') and o.get('money_ok')),not bool(o.get('money_ok')),tuple(-v for v in decision.option_rank(o)),o.get('rr') or math.inf))[:64]
        d['rejections']=list(dict.fromkeys(d['rejections']))[:12]
    # Fill up to two available risk slots. Order type never precedes quality.
    free=bool(risk_slots(book,now,cap)['free_slots'])
    _,_q_start,_q_end=_quiet_hours_window()
    quiet_hours=is_quiet_hours(now)
    entry_quiet=entry_quiet_hours(now)
    eligible=[c for c in pool if c.get('symbol') in universe.ACTIVE_SYMBOLS and (free or replaceable is not None)] if (allow_new and not entry_quiet) else []
    if allow_new and entry_quiet:
        for _c in pool:
            _sym=_c.get('symbol')
            if _sym in diag:
                _rj=diag[_sym].setdefault('rejections',[])
                if 'QUIET_HOURS_00_07' not in _rj:_rj.append('QUIET_HOURS_00_07')
    unavailable={}
    if pool and private_policy is None and _primary_budget_enabled():
        available_ids={id(c) for c in eligible}
        for c in pool:
            if id(c) in available_ids:
                continue
            if not allow_new:
                reason='NEW_ENTRIES_DISABLED'
            elif entry_quiet:
                reason='QUIET_HOURS'
            elif c.get('symbol') not in universe.ACTIVE_SYMBOLS:
                reason='SYMBOL_NOT_ACTIVE'
            else:
                reason='NO_FREE_RISK_SLOT_OR_REPLACEMENT'
            unavailable[id(c)]=reason
    audit_available=list(eligible);audit_after_gate=list(eligible)
    # v17.6: signal freshness + order-flow veto, main account only. Shadow probes keep the unfiltered candidates.
    if eligible:
        eligible,gate_report=gate.filter_pool(eligible,flow_snaps,book,now,**({'defer_flow':True} if phase2 else {}))
        for sym,items in gate_report.items():diag.setdefault(sym,{})['v176_gate']=items
        audit_after_gate=list(eligible)
        eligible,p_report=v175.filter_pool(eligible,state.get('btc_macro'),book,now)
        for sym,items in p_report.items():diag.setdefault(sym,{})['v175_pressure']=items
    # Only new PAPER orders: all entry routes and MARKET replacements traverse
    # the same extra filter; existing OPEN/PENDING_LIMITs advanced above.
    # Shadow baseline watch_pool stays eligible for unfiltered experiments.
    audit_after_pressure=list(eligible)
    pilot_active=alt_trend_pilot.enabled()
    eligible,pilot_reasons,pilot_report=alt_trend_pilot.filter_pool(
        eligible,alt_trend_frames,now,active=pilot_active)
    if pilot_active:
        alt_trend_pilot.apply_diagnostics(audit_after_pressure,eligible,pilot_reasons,diag)
        for c in eligible:
            if passive_gates.overridden(c,now):passive_gates.isolate_watch(c,watch_pool)
            alt_trend_pilot.annotate_pass(c,now)
    before_weak=list(eligible)
    eligible,weak_reasons,weak_report=weak_route_paper_pool(eligible,private_policy=private_policy)
    if weak_reasons:
        alt_trend_pilot.apply_diagnostics(before_weak,eligible,weak_reasons,diag)
        pilot_reasons.update(weak_reasons)
    adaptive_plan=None
    adaptive_report={'version':adaptive.VERSION,'mode':'PASSIVE_FINAL_ELIGIBLE_POOL','status':'DISABLED','promotion_evidence':False}
    if private_policy=='C':
        try:
            bars={sym:row[4] for sym,row in data.items()}
            adaptive_report=independent_shadow.assess([c for c in watch_pool if c.get('v167_route') not in RESEARCH_ROUTES and (c.get('v167_expected') or {}).get('eligible')],book,bars,now)
            adaptive_report.update(mode='INDEPENDENT_C_BASELINE_COLLECTION',status='COLLECTING_WITHOUT_ADAPTIVE_EXECUTION',promotion_evidence=False)
            adaptive_report['proposal']=adaptive.plan(eligible,book,independent_shadow.baseline_history(),bars,now,shadow=True)['report']
        except Exception:
            adaptive_report={'mode':'INDEPENDENT_C_BASELINE_COLLECTION','status':'OBSERVER_ERROR','promotion_evidence':False}
    elif private_policy is None and adaptive.enabled():
        try:
            # Final baseline-gated pool and real pre-admission portfolio. No
            # virtual replacement or mutation of candidate/order/ledger state.
            adaptive_plan=adaptive.plan(eligible,book,rows(book,'_history'),{sym:row[4] for sym,row in data.items()},now)
        except Exception:
            adaptive_report['status']='OBSERVER_ERROR'
    final_rejections={} if private_policy is None else None
    native_depth_required=private_policy is None and _primary_budget_enabled()
    alpha_report={}
    rank_args={}
    if phase2 and native_depth_required:
        import alfa_rank_modifiers
        if any(alfa_rank_modifiers.flags()):
            rank_args['rank_context']=({sym:tuple(row[2:]) for sym,row in data.items()},flow_snaps)
    def native_atr_prepare(baseline,actual_cap):
        src=atr_final_sources.get(id(baseline))
        if src is None:return None
        if 60000-time.time_ns()//1000000%60000<2000:return None
        pair,reason=atr_dual.prepare_pair(jit_cycle,baseline,src,book,actual_cap,now,
            btc_macro=state.get('btc_macro'),trend_frames=alt_trend_frames,flow=flow_snaps,
            history=evidence_history,unfilled=unfilled,atr_function=sc.atr)
        atr_outcomes[id(baseline)]=reason
        if pair is not None:atr_pairs[id(baseline)]=pair
        return pair
    selected=admit_ranked(sc,book,eligible,now,diag,limit_cancellations,replaceable,final_rejections,
        **({'alpha_context':(state['instruments'],alpha_report)} if phase2 and native_depth_required else {}),
        **({'primary_depth_required':True,'primary_depth_snapshots':flow_snaps} if native_depth_required else {}),
        **({'primary_depth_refresh':jit_cycle} if native_depth_required and jit_cycle is not None else {}),**rank_args,
        **({'primary_atr_prepare':native_atr_prepare} if atr_native else {}))
    # Selected alternate owns the actual native receipt. Keep rank-time
    # baseline objects untouched and replace only the cycle-local audit
    # identity aliases, preserving one opportunity / one selected count.
    atr_alias={}
    if atr_native:
        for ident,pair in atr_pairs.items():
            if any(x is pair.adjusted for x in selected):
                atr_alias[ident]=pair.adjusted
                atr_outcomes[ident]='ATR_APPLIED_NATIVE'
                audit.atr_selected(pair.base,pair.adjusted,pair)
            elif any(x is pair.base for x in selected):
                atr_outcomes[ident]='ATR_FALLBACK_BASELINE'
            else:
                atr_outcomes[ident]='ATR_NO_NATIVE_ADMISSION'
    def atr_audit_rows(items):
        return [atr_alias.get(id(x),x) for x in items] if atr_alias else items
    if phase2:jit_cycle.finish_phase2(book)
    if adaptive_plan is not None:
        try:
            if jit_cycle is not None:
                from alfa_jit_depth_refresh import refreshed_pass
                ordinary_selected=[c for c in selected if not refreshed_pass(c)]
            else:ordinary_selected=selected
            adaptive_report=adaptive.attach(adaptive_plan,ordinary_selected,book)
        except Exception:
            adaptive_report['status']='RECEIPT_ERROR'

    for sym,record in limit_cancellations.items():
        diag.setdefault(sym,{})['limit_cancelled']={k:record[k] for k in ('reason','ts','entry','replacement_symbol','distance_r','distance_atr') if k in record}

    # Only the verified new-market model is excluded from fresh legacy
    # hypothetical enrollment. Keep actual native orders/history and the
    # ordinary legacy probe/pair policy unchanged; filter before quota rank.
    def legacy_enrollment(c):
        if c.get('_clean_v2_primary_target') is True:return False
        if jit_cycle is not None:
            from alfa_jit_depth_refresh import refreshed_pass
            # Never pair a t1 actual selected order with a t0 hypothetical
            # cursor. Other pre-JIT nominees retain their ordinary cohorts.
            if refreshed_pass(c):return False
        return (c.get('v178_context') or {}).get('entry_model') not in (early.BREAK_RETEST,dna.CONTINUATION_RETEST_MODEL)
    import atlas_intraday as entry_policy
    # Do not auto-enroll new night-only primary candidates in legacy research.
    legacy_watch_pool=[] if (entry_policy.entry_24h(now) and entry_policy.persistent_admission_end(now) is None) else [c for c in watch_pool if legacy_enrollment(c)]
    # Fair bounded probe allocation: one per policy per symbol and no duplicate episode.
    for c in quota.fair_candidates(legacy_watch_pool,RESEARCH_ROUTES):
        if all(c is not pick for pick in selected):probe_start(book,c,now)
    if allow_new and not quiet_hours and paired.enabled() and (not entry_policy.entry_24h(now) or entry_policy.persistent_admission_end(now) is not None):
        paired.register_candidates(book,[c for c in selected if legacy_enrollment(c) and not passive_gates.overridden(c,now)],quota.fair_candidates(legacy_watch_pool,RESEARCH_ROUTES),now)
    book['last_run_ts']=now;book['cycles']=book.get('cycles',0)+1
    cancelled=book.get('v1712_restore_cancelled',[])
    if len(cancelled)>240:
        from mexc_storage_v1716 import stage
        stage(book,'v1712_restore_cancelled',cancelled[:-240]);del cancelled[:-240]
    for k in book['_v167_slots']:
        h=book.get(k+'_history',[])
        if len(h)>180:
            old=h[:-180];manual.archive_manual(book,old);from mexc_storage_v1716 import stage
            universe.add_stats(book.setdefault('v1718_archived_asset_stats',{}),old)
            stage(book,k+'_history',old);book[k+'_history']=h[-180:];arc=book.setdefault('archived',{});vals=[x['net_usd'] for x in old]
            for name,v in dict(net=sum(vals),trades=len(vals),wins=sum(x>0 for x in vals),gross_profit=sum(x for x in vals if x>0),gross_loss=-sum(x for x in vals if x<0)).items():arc[name]=arc.get(name,0)+v
            book['archived_last_closed_ts']=max(book.get('archived_last_closed_ts',0),max(x['closed_ts'] for x in old))
        for suffix,n in (('_unfilled',240),('_prior_daily',60)):
            if k+suffix in book:
                if suffix=='_unfilled':
                    from mexc_storage_v1716 import stage
                    evicted=book[k+suffix][:-n]
                    def existing_archive(h):return target10_audit.marked(h) or target10_audit.OBS in h or adaptive.OBS in h or adaptive.COHORT in h or entry_policy.entry24_record(h)
                    stage(book,k+'_target10_unfilled',[h for h in evicted if existing_archive(h)])
                    stage(book,k+'_atlas_passive_unfilled',[h for h in evicted if passive_gates.KEY in h and not existing_archive(h)])
                    stage(book,k+'_atlas_limit_tape_unfilled',[h for h in evicted if tape_absence.KEY in h and passive_gates.KEY not in h and not existing_archive(h)])
                book[k+suffix]=book[k+suffix][-n:]
    hist=rows(book,'_history');vals=[h['net_usd'] for h in hist];arc=book.get('archived',{});net=sum(vals)+arc.get('net',0);n=len(vals)+arc.get('trades',0);wins=sum(v>0 for v in vals)+arc.get('wins',0);gp=sum(v for v in vals if v>0)+arc.get('gross_profit',0);gl=-sum(v for v in vals if v<0)+arc.get('gross_loss',0)
    active=positions(book);bal,eq=account_equity(book);book['peak']=max(book.get('peak',starting_balance(book)),eq);book['mdd']=max(book.get('mdd',0),book['peak']-eq);used,nom,margin=reservations(book,now);cap=budget(book);cut=now-7*DAY;covered=book.get('archived_last_closed_ts',0)<cut
    slots=risk_slots(book,now,cap)
    for a in active:
        if a.get('phase')!='PENDING_LIMIT':update_reversal_risk(a,state.get('btc_macro'),now,inst=next((x for x in (state.get('instruments') or []) if x.get('symbol')==a.get('symbol')),None))
        diag.setdefault(a['symbol'],{}).update(disposition='PENDING_LIMIT' if a['phase']=='PENDING_LIMIT' else 'IN_TRADE',route=a.get('v167_route'),expected=a.get('v167_expected'))
    from alfa_rank_modifiers import copy_receipt as rank_receipt
    summary=dict(mode='PAPER_SEPARATE_ACCOUNT',started_ts=book['started_ts'],asof_ts=now,cycles=book['cycles'],initial_deposit=starting_balance(book),balance_usdt=bal,equity_usdt=eq,realised_usdt=net,policy_realised_usdt=net-float(book.get(CAPITAL_KEY,{}).get('pre_upgrade_realised_usdt',0.)),capital_migration=dict(book.get(CAPITAL_KEY,{})),trades=n,wins=wins,wr_pct=100*wins/n if n else None,pf=gp/gl if gl else None,scan_mdd_usdt=book['mdd'],reserved_usdt=used,risk_budget_usdt=cap['risk_usd'],risk_policy='V168_TWO_RISK_SLOTS',max_positions=MAX_POSITIONS,max_unprotected=MAX_UNPROTECTED,position_margin_usdt=position_margin_limit(),max_trade_risk_usdt=TRADE_RISK,portfolio_risk_usdt=PORTFOLIO_RISK,**slots,free_margin_usdt=max(0.,cap['deposit_usdt']-margin),reserved_notional_usdt=nom,margin_used_usdt=margin,notional_cap_usdt=cap['notional_usd'],over_cap=slots['unprotected_count']>MAX_UNPROTECTED or len(active)>MAX_POSITIONS or used>cap['risk_usd']+1e-6 or nom>cap['notional_usd']+1e-6 or margin>cap['deposit_usdt']+1e-6,open_count=len(active),open_positions=[{**rank_receipt(a),**passive_gates.copy_tag(a),**tape_absence.copy_tag(a),**hf_gates.copy_tags(a),**{k:a.get(k) for k in ('symbol','side','entry','stop','tp','phase','pnl_usd','v167_route','v167_expected','v168_tp_band','v168_barrier_count','v171_runner','v171_asset_class','v171_entry','v171_locked','v177_two_step_limit','v177_limit_stage','v177_distal_entry','v177_prox_entry','v177_prox_risk','v177_repriced_ts','v177_reversal_risk','v177_reversal_risk_ts')},'planned_loss_usd':exposure(a,now)[0],'locked_profit_usd':locked_profit(a,now),'net_tp_usd':a['sizing']['v168_net_tp_usd']} for a in active],recent_closed=sorted(hist,key=lambda h:h['closed_ts'],reverse=True)[:3],weekly_closed_usdt=sum(h['net_usd'] for h in hist if h['closed_ts']>=cut) if covered else None,weekly_full=covered and book['started_ts']<=cut,v168=diag,shadow_open=len(book.get('v168_probes',{})),shadow_closed=len(book.get('v168_probe_history',[])),allow_new=allow_new and not entry_quiet,quiet_hours_active=quiet_hours,quiet_hours_window=f'{_q_start:02d}:00-{_q_end:02d}:00 Europe/Kyiv',admissions=book.get('admissions',0),extra_spread_bps=4)
    if capital400.KEY in book:summary[capital400.KEY]=deepcopy(book[capital400.KEY])
    if _primary_budget_enabled():summary.update(max_leverage=PRIMARY_MAX_LEVERAGE,primary_leverage_policy=PRIMARY_LEVERAGE_POLICY)
    pilot_report['admitted']=len(selected) if pilot_active else 0
    try:
        pilot_report['actual_paper']=alt_trend_pilot.paper_results(paper_session.session_history(book,hist),active)
    except Exception:
        pilot_report['actual_paper']={'status':'INCOMPLETE'}
    summary['alt_trend_paper_pilot']=pilot_report
    passive_report=passive_gates.report(book,active,hist,rows(book,'_unfilled'),now) if private_policy is None else None
    if passive_report is not None:summary[passive_gates.KEY]=passive_report
    if private_policy is None:weak_report['admitted']=len(selected)
    if private_policy is None and cat_a.guards_enabled():
        cfg=cat_a.CatAGuardConfig(min_net_rr=None) if _primary_budget_enabled() else cat_a.config_from_env()
        summary['cat_a_entry_audit']={'version':cat_a.VERSION,'enabled':True,'min_net_rr':cfg.min_net_rr,
            'relative_opposed':cfg.enable_relative_opposed_guard,'counts':deepcopy(book.get('cat_a_counts',{}))}
        if _primary_budget_enabled():summary['cat_a_entry_audit'].update(max_net_rr=PRIMARY_MAX_NET_RR,min_gross_rr=PRIMARY_MIN_GROSS_RR)
        if _primary_budget_enabled():summary['cat_a_entry_audit'].update(ict_reason_diag.conditional_rr_fields(PRIMARY_MIN_GROSS_RR))
    if measure_depth:summary['depth_target_freshness']=depth_target_counts
    if (state.get('health') or {}).get('microstructure_schedule')=='TWO_PHASE':
        summary['two_phase_scan']={**(state['health'].get('two_phase_scan') or {}),
            'stage1_targets':len(audit.targets),'stage1_funded_pool':len(pool),
            'stage1_ranked_pool':len(eligible),'stage2_enabled':phase2,
            'stage2':jit_cycle.phase2_report(selected) if phase2 else {'status':'NO_AUTHORIZED_FINALISTS_OR_DRAIN'}}
        if private_policy is None:summary['two_phase_scan'].update(ict_reason_diag.target_lane_counts(audit.targets))
        if alpha_report:summary['two_phase_scan']['alpha_ranking']=alpha_report
    if native_depth_required:
        from alfa_primary_depth_gate import report as final_depth_report
        summary['primary_depth_final_gate']=final_depth_report(atr_audit_rows(eligible),selected)
        if jit_cycle is not None:summary['primary_depth_final_gate'].update(jit_cycle.report(selected))
    summary['weak_route_paper_filter']=weak_report
    if hf_btc_gate.enabled():
        summary['hf_long_btc_gate']={'enabled':True,'version':hf_btc_gate.VERSION,'by_symbol':{sym:d['hf_long_btc_gate'] for sym,d in diag.items() if 'hf_long_btc_gate' in d}}
    summary['decision_audit']=audit.finish(diag,atr_audit_rows(pool),atr_audit_rows(audit_available),atr_audit_rows(audit_after_gate),atr_audit_rows(audit_after_pressure),selected,after_pilot=atr_audit_rows(eligible),pilot_reasons=pilot_reasons,final_rejections=final_rejections,native_active=active,unavailable_reasons=unavailable) or {'version':'ALFA_DECISION_COVERAGE_1','status':'INCOMPLETE'}
    ict_observed={sym:d['ict_reason_diagnostics'] for sym,d in diag.items() if 'ict_reason_diagnostics' in d}
    if ict_observed:summary['ict_reason_diagnostics']=ict_observed
    if clean_diag_requested:
        summary[clean_diag.KEY]=(clean_path.report(audit.targets,audit.target_horizons,audit_errors=audit.errors,native_raw_count=audit.counts['raw_candidates']) if clean_path is not None else None) or {'version':clean_diag.VERSION,'status':'INCOMPLETE'}
    if atr_native:
        from collections import Counter
        summary['atr_buffer']={'version':'ALFA_NATIVE_H1_ATR_BUFFER_V1','mode':'SAFE_NATIVE_FALLBACK',
            'evaluated':len(atr_outcomes),'applied':len(atr_alias),'outcomes':dict(Counter(atr_outcomes.values()))}
    # Continue measuring the unfiltered research challengers alongside the explicit PAPER pilot.
    try:
        summary['relative_research']=relative_research.summarize(relative_prepared,selected,active,{sym:row[0] for sym,row in data.items()},now)
    except Exception:
        summary['relative_research']={'mode':'OBSERVATION_ONLY','status':'INCOMPLETE'}
    try:
        summary['alt_trend_research']=alt_trend.summarize(relative_prepared,selected,alt_trend_frames,{sym:row[0] for sym,row in data.items()},now)
        summary['alt_trend_research']['prospective']=alt_trend.prospective_summary((book.get('v178_pairs') or {}).get('results',[]),now)
    except Exception:
        summary['alt_trend_research']={'mode':'OBSERVATION_ONLY','status':'INCOMPLETE'}
    summary['v178_paired_entry']=paired.summary(book)
    summary['v179_setup_optimizer']=optimizer.summary(book,ROUTES,now)
    summary['v180_rehabilitation']=rehab.summary(book,ROUTES,rows(book,'_history'),now)
    summary['potential_calibration']=potential.calibration([h for h in hist+book.get('v168_probe_history',[]) if not target10_audit.marked(h)],now)
    summary['alfa_target10']=target10_audit.summary(hist,active,rows(book,'_unfilled'))
    summary['alfa_target10_adaptive']=adaptive_report
    try:
        summary['alfa_target10_adaptive']['matched_outcomes']=adaptive.matched_summary(hist,active,rows(book,'_unfilled'))
        summary['alfa_target10_adaptive']['cohorts']=adaptive.cohort_summary(hist,active,rows(book,'_unfilled'))
    except Exception:
        summary['alfa_target10_adaptive']['matched_outcomes']={'status':'INCOMPLETE','promotion_evidence':False}

    summary['potential_policy']='V1711_ASSET_DNA_PAPER' if dna.enabled() else 'V170_UNIFIED_CONFLUENCE_PAPER' if confluence.enabled() else 'V1688_CONDITIONED_STRUCTURE_PAPER'
    summary['structural_pilot_enabled']=decision.enabled()
    summary['structural_pilot_closed']=sum(h.get('v167_expected',{}).get('status')=='PAPER_STRUCTURAL_EXPLORATION' for h in hist)
    summary['shadow_quota']={'per_event':quota.PER_EVENT,'per_symbol':quota.PER_SYMBOL,'admin_cancelled_total':book.get('v168_quota_cancelled_total',0)}
    summary['research24_count']=len(RESEARCH_ROUTES)
    summary['research24_validation']=research_review(book.get('v168_probe_history',[]),now)
    summary['asset_stats']=universe.asset_stats(book,hist)
    summary['close_origin_stats']=manual.origin_stats(book,hist,n,wins,net)
    summary['manual_results']=manual.finalize_requests(book,manual_requests,manual_results,rows(book,'_history'),now,unfilled=rows(book,'_unfilled')) if manual_requests else []
    summary['strategy_version']='V1712_TWO_RISK_SLOTS'
    summary['v176_gate']=gate.summary(book)
    summary['v175_pressure']=v175.summary(book,state.get('btc_macro'),now)
    summary['money_scale']=RISK_SCALE
    summary['selection_policy']='QUALITY_FIRST_MARKET_LIMIT'
    if reset_status:
        book[paper_session.KEY]['prior_cycles']=book['cycles']
    paper_session.present(book,summary,hist,now)
    if reset_status:summary['session_reset_receipt']=reset_status
    if private_policy is None:
        totals=paper_session._totals(book,hist)
        if clean_cutover is not None:
            expected={r['issue'] for r in clean_cutover['requests']}
            receipts=summary['manual_results']
            if positions(book) or {r['issue'] for r in receipts}!=expected or any(r['status'] not in ('EXECUTED','ALREADY_CLOSED') for r in receipts):
                raise ValueError('Clean evaluation cutover requires exact terminal native closures and flat account')
            evaluation_epoch.start(book,now,bal,totals,operation_id=clean_cutover['operation_id'],flat=True)
            from ops.alfa_clean_cutover_guard import RECEIPT,record
            receipt=record(clean_cutover,now)
            book[evaluation_epoch.KEY][RECEIPT]=deepcopy(receipt)
            summary[RECEIPT]=receipt
        if evaluation_epoch.KEY in book:evaluation_epoch.present(book,summary,totals,now)
        if clean_profile.enabled():
            summary['clean_profile']={'version':clean_profile.PROFILE,'allowed_routes':sorted(clean_profile.ROUTES|{r for r in ict.ROUTES if ict.enabled(r)}),'target_risk_usd':clean_profile.TARGET_RISK_USD,'max_risk_usd':clean_profile.MAX_RISK_USD}
            if clean_profile.economics_v2():
                summary['clean_profile']['economics_policy']=CLEAN_ECONOMICS_V2_POLICY
                summary['clean_profile']['gross_rr_floor_low_cost']=1.70
                summary['clean_profile']['max_native_cost_r']=.12
                summary['clean_profile']['exception_max_all_in_usd']=clean_profile.EXCEPTION_CAP_USD
                if hf.active() and os.getenv(hf_margin.FLAG)=='true':
                    summary['clean_profile']['hf_funded_collateral_policy']={'version':hf_margin.VERSION,'scope':'REGISTERED_HF_ONLY','legacy_margin_ceiling_usdt':PRIMARY_ADAPTIVE_MARGIN,'current_funded_room_usdt':max(0.,cap['deposit_usdt']-margin)}
    book['last_summary']=summary;return summary
