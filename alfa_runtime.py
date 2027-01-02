"""ALFA PAPER entry point. No exchange account, manual orders, or notifier."""
from __future__ import annotations

import argparse
import fcntl
import json
import logging
import os
from pathlib import Path
import re
import shutil
from threading import Lock
import time
from urllib.parse import parse_qsl, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from ops.alfa_ledger_guard import allow_initial_bootstrap, validate_existing_archive, validate_pair, validate_transition
from mexc_dashboard_events_v1717 import event_index

BASE = Path(__file__).resolve().parent
STATE = 'multi_scanner_state.json'
MEMORY = 'multi_scanner_memory.json'
EVENTS = 'multi_scanner_events.json'
IDENTITY = {'project': 'ALFA', 'mode': 'PAPER', 'schema': 1}
PUBLIC_ORIGIN = 'https://api.mexc.com'
PROFILE = {
    'MEXC_FUTURES_BASE': PUBLIC_ORIGIN,
    'ALFA_PAPER_TARGET10_ADAPTIVE_OBSERVE': 'true',  # passive gated-pool planner only
    'ALFA_PAPER_TARGET10_OBSERVE': 'true',  # passive, only already admitted PAPER plans
    'ALFA_PAPER_TARGET10': 'false',  # disabled until independent PAPER pilot release
    'ALFA_ALT_TREND_PAPER_PILOT': 'true',  # owner-authorized PAPER only; never live orders
    'MEXC_SCAN_INTERVAL_SEC': '120',
    'MEXC_TAKER_FEE_RATE': '0.0002',
    'MEXC_MAKER_FEE_RATE': '0.0002',
    'MEXC_SLIPPAGE_RATE': '0.0001',
    'BZU_DEPOSIT_USDT': '100',
    'BZU_RISK_PCT': '3',
    'BZU_PORTFOLIO_RISK_PCT': '3',
    'BZU_MAX_LEVERAGE': '5',
    'BZU_H1_DEPOSIT_USDT': '100',
    'BZU_H1_RISK_PCT': '3',
    'BZU_ALLOW_M1_ENTRY': 'true',
    'BZU_QUIET_HOURS_ENABLED': 'true',
    'BZU_QUIET_START_HOUR': '0',
    'BZU_QUIET_END_HOUR': '7',
    'BZU_ALPHA_EXECUTION_V161': 'true',
    'BZU_V164_PAPER': 'true',
    'BZU_V164_FLOW': 'true',
    'BZU_V165_EQUITY_RISK': 'true',
    'BZU_V168_STRUCTURAL_PILOT': 'true',
    'BZU_V171_ASSET_DNA': 'true',
    'BZU_V1713_RETENTION': 'true',
    'BZU_V1715_POSITION_INTELLIGENCE': 'true',
    'BZU_V175_BTC_IMPULSE': 'false',
    'BZU_V174_GEOMETRY_TREND': 'false',
    'BZU_V173_QUALITY': 'false',
    'BZU_PAPER_FINANCIAL_RESET': 'false',
    'BZU_V172_LOCAL_EXIT_MODE': 'PAPER',
    'BZU_V172_1R_BE_LIVE': 'true',  # internal PAPER lifecycle mode, not exchange execution
    'BZU_V171_STRICT_RISK': 'false',
    'BZU_V170_CONFLUENCE': 'true',
    'BZU_V168_PAPER': 'true',
    'BZU_V168_H1_DRAIN': 'true',
    'BZU_V166_PAPER': 'true',
}
SYMBOL = re.compile(r'[A-Z0-9]{1,24}_USDT', re.ASCII)
PUBLIC_PATH = re.compile(r'/api/v1/contract/(kline|depth|deals)/([A-Z0-9]{1,24}_USDT)', re.ASCII)
SNAPSHOT = re.compile(r'[0-9]{13}-[0-9a-f]{12}')
SHADOW_ARCHIVE = re.compile(r'[A-Za-z0-9_.-]+\.json\.gz', re.ASCII)
_REQUEST_LOCK = Lock()
_next_request = 0.0


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _market_url(url: str) -> str:
    q = urlsplit(url)
    if q.scheme != 'https' or q.netloc != 'api.mexc.com' or q.fragment:
        raise ValueError('ALFA only accepts public MEXC HTTPS market data')
    params = parse_qsl(q.query, keep_blank_values=True, strict_parsing=True)
    allowed: set[str] = set()
    match = PUBLIC_PATH.fullmatch(q.path)
    if match:
        allowed = {'interval', 'start', 'end'} if match[1] == 'kline' else {'limit'}
    elif q.path == '/api/v1/contract/funding_rate/history':
        allowed = {'symbol', 'page_num', 'page_size'}
    elif q.path not in {'/api/v1/contract/ticker', '/api/v1/contract/detail', '/api/v1/contract/detail/country'}:
        raise ValueError('ALFA refused a non-market endpoint')
    if len(params) != len(allowed) or {k for k, _ in params} != allowed:
        raise ValueError('ALFA refused non-market request arguments')
    for k, v in params:
        if k == 'symbol':
            valid = SYMBOL.fullmatch(v) is not None
        elif k == 'interval':
            valid = v in {'Min1', 'Min5', 'Min15', 'Min30', 'Min60', 'Hour4', 'Hour8', 'Day1', 'Week1', 'Month1'}
        else:
            valid = bool(re.fullmatch('[0-9]{1,16}', v))
        if not valid:
            raise ValueError('ALFA refused an invalid market request argument')
    return url


def fetch_public_market(url: str, timeout: float = 7.0) -> dict:
    global _next_request
    url = _market_url(url)
    with _REQUEST_LOCK:
        time.sleep(max(0., _next_request - time.monotonic()))
        _next_request = time.monotonic() + .14
    req = Request(url, method='GET', headers={'User-Agent': 'ALFA-PAPER/1', 'Accept': 'application/json'})
    with build_opener(_NoRedirect()).open(req, timeout=timeout) as res:
        payload = res.read(16_000_001)
        if len(payload) > 16_000_000:
            raise ValueError('ALFA market response exceeds the configured cap')
        data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError('ALFA market response is not an object')
    if data.get('success') is False:
        raise RuntimeError(f"MEXC API code {data.get('code', 'unknown')}")
    return data


def _paper_environment() -> None:
    for key in list(os.environ):
        if key.startswith(('BZU_', 'MEXC_', 'TELEGRAM_', 'GH_')) or key in {'GITHUB_TOKEN', 'GITHUB_PAT'}:
            os.environ.pop(key, None)
    os.environ.pop('ALFA_OWNER_SESSION_RESET', None)
    os.environ.pop('ALFA_OWNER_SESSION_RESET_V2_INTERNAL', None)
    os.environ.pop('ALFA_OWNER_SESSION_RESET_V3_INTERNAL', None)
    os.environ.pop('ALFA_OWNER_SESSION_RESET_V3_ARCHIVE', None)
    os.environ.update(PROFILE)


def _json(path: Path) -> dict:
    if not path.is_file() or path.is_symlink():
        raise ValueError(f'Invalid ALFA data file: {path.name}')
    value = json.loads(path.read_bytes())
    if not isinstance(value, dict):
        raise ValueError(f'Unexpected ALFA data root: {path.name}')
    return value


def _write_json(path: Path, value: dict) -> None:
    tmp = path.with_name(f'.{path.name}-{uuid4().hex}.tmp')
    try:
        with tmp.open('x', encoding='utf-8') as f:
            json.dump(value, f, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _identity(root: Path, bootstrap: bool) -> dict:
    marker = root / 'identity.json'
    if marker.exists():
        found = _json(marker)
        if any(found.get(k) != v for k, v in IDENTITY.items()) or not re.fullmatch('[a-f0-9]{32}', str(found.get('instance'))):
            raise ValueError('ALFA state identity does not match')
        return found
    if not bootstrap or any(p.name != '.lock' for p in root.iterdir()):
        raise ValueError('No ALFA identity; use --bootstrap only for an empty independent ALFA state')
    value = {**IDENTITY, 'instance': uuid4().hex}
    _write_json(marker, value)
    return value


def _current(root: Path, identity: dict) -> Path | None:
    link = root / 'current'
    if not link.is_symlink():
        if link.exists():
            raise ValueError('Invalid ALFA snapshot pointer')
        return None
    name = os.readlink(link)
    if not name.startswith('snapshots/') or not SNAPSHOT.fullmatch(name.removeprefix('snapshots/')):
        raise ValueError('ALFA snapshot pointer is not owned by the project')
    previous = root / name
    if previous.is_symlink() or not previous.is_dir():
        raise ValueError('Saved ALFA snapshot was lost')
    previous_state = _json(previous / STATE)
    if previous_state.get('alfa_runtime') != identity or not (previous / MEMORY).is_file() or (previous / MEMORY).is_symlink():
        raise ValueError('ALFA snapshot was mixed with foreign state or memory was lost')
    return previous


def _copy_previous(previous: Path, stage: Path) -> None:
    for name in (STATE, MEMORY):
        shutil.copyfile(previous / name, stage / name)
    old_archive = previous / 'research_archive'
    if not old_archive.exists():
        return
    if old_archive.is_symlink() or not old_archive.is_dir():
        raise ValueError('ALFA archive is not an owned directory')
    archive = stage / old_archive.name
    archive.mkdir()
    for src in old_archive.iterdir():
        if src.is_symlink() or not src.is_file() or not SHADOW_ARCHIVE.fullmatch(src.name):
            raise ValueError('ALFA archive contains an unexpected file')
        # Upstream chunks are content-addressed and replaced atomically, never mutated in place.
        os.link(src, archive / src.name)


def _reconcile_closures(root: Path, state: dict) -> None:
    """Private durable outbox. Notification delivery is a separate concern."""
    import hashlib

    outbox = root / 'closure_events'
    if outbox.is_symlink():
        raise ValueError('ALFA outbox must be an owned directory')
    outbox.mkdir(exist_ok=True)
    for row in state.get('closed_history', []):
        trade_id = row.get('trade_id') or row.get('signal_event_key')
        closed = row.get('closed_ts')
        if not isinstance(trade_id, str) or not trade_id or type(closed) is not int:
            continue
        digest = hashlib.sha256(f'{trade_id}:{closed}'.encode()).hexdigest()
        path = outbox / f'{digest}.json'
        if path.exists():
            continue
        fields = ('symbol','side','setup','v167_route','opened_ts','closed_ts','entry','exit','initial_stop','final_stop','tp','net_usd','net_r','reason','close_origin','financial_reset_id','reason_ua','atlas_passive_gate_audit','atlas_limit_tape_audit','atlas_24h_entry_v1')
        _write_json(path, {'schema': 1, 'event_id': digest, 'trade_id': trade_id,
                           'source': 'ALFA_PAPER', **{k: row[k] for k in fields if k in row}})


def _market_session():
    from alfa_public_market_session import MarketSession
    def set_next(value):
        global _next_request
        _next_request = value
    return MarketSession(_market_url, _REQUEST_LOCK, lambda: _next_request, set_next)


def _display_p1(state, previous, two_phase):
    """Best effort after ledger validation. Only the guarded Atlas PAPER path."""
    if two_phase is not True:
        return
    try:
        from research.p1_advisory import build
        payload = build(state, previous)
        if len(json.dumps(payload, allow_nan=False)) <= 65536:
            state['p1_advisory'] = payload
    except Exception:
        # Missing advice must never stop a scan or leave a previous warning.
        state.pop('p1_advisory', None)


# Owner-approved passive presentation only; a one-line OFF rollback.
LIMIT_TERMINAL_DISPLAY_ENABLED = True


def _display_limit_terminal(state, previous_state, previous_memory, staged_memory, two_phase):
    """Best effort, AFTER authoritative native ledger validation, never execution."""
    state.pop('limit_terminal_receipts', None)
    if two_phase is not True or LIMIT_TERMINAL_DISPLAY_ENABLED is not True or previous_state is None:
        return
    try:
        from alfa_limit_terminal_projection import build
        payload = build(previous_state, previous_memory, state, staged_memory, enabled=True)
        if len(json.dumps(payload, allow_nan=False)) <= 16384:
            state['limit_terminal_receipts'] = payload
    except Exception:
        # Missing passive diagnostics must never prevent state persistence.
        state.pop('limit_terminal_receipts', None)


def run_one(root: Path, *, bootstrap: bool = False, run=None, fetcher=fetch_public_market,
            keep_alive=False, jit_depth=False, opposing_zone=False, trade_flow_diagnostics=False, jit_deals_refresh=False, two_phase=False, depth_fallback=False) -> dict:
    # Strict Python boolean opt-in, no new environment switch or workflow
    # activation. Custom/initial bootstrap runs never select the experimental path.
    experimental = keep_alive is True or jit_depth is True or opposing_zone is True or two_phase is True or depth_fallback is True
    if experimental and (bootstrap or run is not None):
        raise ValueError('ALFA experimental market mode requires ordinary PAPER')
    if jit_depth is True and keep_alive is not True:
        raise ValueError('ALFA JIT requires the same cycle shared market transport/cooldown')
    if keep_alive is True and fetcher is not fetch_public_market:
        raise ValueError('ALFA keep-alive requires the native public market fetcher')
    if trade_flow_diagnostics is True:
        # This owner's passive observer is coupled only to the approved
        # ordinary combined release, never to a generic/detached JIT run.
        if not (keep_alive is True and jit_depth is True and opposing_zone is True):
            raise ValueError('ALFA trade flow diagnostics require the ordinary combined PAPER release')
        _ordinary_atlas_cli(root,bootstrap)
    if jit_deals_refresh is True:
        if not (keep_alive is True and jit_depth is True and opposing_zone is True
                and trade_flow_diagnostics is True):
            raise ValueError('ALFA JIT deals refresh requires explicit ordinary combined PAPER and tape diagnostics')
        _ordinary_atlas_cli(root,bootstrap)
    if two_phase is True or depth_fallback is True:
        if not (two_phase is True and keep_alive is True and jit_depth is True and opposing_zone is True and trade_flow_diagnostics is True):
            raise ValueError('ALFA phase2/fallback requires guarded native two-phase PAPER')
        _ordinary_atlas_cli(root,bootstrap)
    if root.is_symlink() or root.name != '.alfa-state':
        raise ValueError('Use only an independent .alfa-state directory')
    root.mkdir(mode=0o700, exist_ok=True)
    lock = root / '.lock'
    if lock.is_symlink():
        raise ValueError('ALFA lock must be an owned file')
    from contextlib import ExitStack
    with lock.open('a') as f, ExitStack() as contexts:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        identity = _identity(root, bootstrap)
        snapshots = root / 'snapshots'
        if snapshots.is_symlink():
            raise ValueError('ALFA snapshot directory must be owned')
        snapshots.mkdir(mode=0o700, exist_ok=True)
        previous = _current(root, identity)
        if experimental and previous is None:
            raise ValueError('ALFA experimental market mode requires existing PAPER')
        if previous is None and not allow_initial_bootstrap(root, snapshots, bootstrap):
            raise ValueError('Missing committed ALFA snapshot. Restore it; do not reset ALFA.')
        if previous is not None:
            previous_state, previous_memory = _json(previous / STATE), _json(previous / MEMORY)
            book, _, _, previous_hot = validate_pair(previous_state, previous_memory)
            validate_existing_archive(previous_memory, book, previous/'research_archive')
            from mexc_paper_session_reset import ARCHIVE_V2
            if ARCHIVE_V2 in book:
                from ops.alfa_capital500_guard import verify_archive_registry
                verify_archive_registry(book[ARCHIVE_V2],root/'closure_events')
            if _json(previous / EVENTS) != event_index(previous_state):
                raise ValueError('ALFA existing dashboard events do not match their generation')
            _reconcile_closures(root, {'closed_history':previous_hot})
        else:
            previous_state = previous_memory = None
        stage = snapshots / f'.stage-{uuid4().hex}'
        stage.mkdir(mode=0o700)
        pending_link = None
        v3_authorized = False
        clean_operation=None
        clean_drain=False
        manual_requests=()
        try:
            if previous:
                _copy_previous(previous, stage)
            if run is None:
                _paper_environment()
                import alfa_clean_profile as clean
                import alfa_evaluation_epoch as epoch
                raw_cutover=os.getenv('ALFA_CLEAN_PROFILE_CUTOVER','')
                permitted=clean.ordinary_authority(root,bootstrap,os.environ)
                if raw_cutover:
                    if not permitted or previous is None or experimental:
                        raise ValueError('Clean profile cutover requires exact ordinary protected native workflow')
                    from mexc_profit_v168 import positions as _positions
                    clean_operation=clean.cutover_request(raw_cutover,book,previous_state,_positions(book),os.environ,time.time_ns()//1000000)
                    manual_requests=clean_operation['requests']
                has_epoch=previous is not None and epoch.KEY in book
                profile_flag=os.getenv('ALFA_CLEAN_PROFILE_ENABLED')
                # Losing ordinary authority after cutover is not rollback. In
                # stale/rerun/private or malformed invocations, service existing
                # positions only. Only explicit guarded OFF restores old admissions.
                clean_drain=bool(has_epoch and (not permitted or profile_flag not in ('true','false')))
                clean_on=bool(has_epoch and permitted and profile_flag=='true')
                contexts.enter_context(clean.cycle(clean_on,clean_operation,drain=clean_drain))
                from mexc_paper_session_reset import (RESET_INSTANCE, RESET_ID_V2, KEY, flat_v2,
                    RESET_ID_V3, V3_PARENT_ENV, V3_INTERNAL, V3_ARCHIVE_ENV, flat_v3, archive_v2)
                if os.getenv(V3_PARENT_ENV):
                    from ops.alfa_capital500_guard import authorize,registry_snapshot
                    parent=authorize(os.environ,root,bootstrap=bootstrap,experimental=experimental)
                    if (previous is None or identity.get('instance')!=RESET_INSTANCE
                            or not flat_v3(book,previous_state.get('main_summary'),previous_state['updated_ts'])
                            or not flat_v3(book,book.get('last_summary'),previous_state['updated_ts'])):
                        raise ValueError('ALFA V3 reset requires confirmed flat V2')
                    archive=archive_v2(book,parent,registry_snapshot(root/'closure_events',book))
                    os.environ[V3_ARCHIVE_ENV]=json.dumps(archive,allow_nan=False,separators=(',',':'))
                    os.environ[V3_INTERNAL]=RESET_ID_V3
                    v3_authorized=True
                elif os.environ.pop('ALFA_OWNER_SESSION_RESET_V2_APPROVED','false')=='true':
                    if previous is None or identity.get('instance')!=RESET_INSTANCE:
                        raise ValueError('ALFA V2 reset wrong ledger')
                    if book.get(KEY,{}).get('id')!=RESET_ID_V2:
                        if not re.fullmatch('[a-f0-9]{40}',os.getenv('ALFA_RESET_PRIOR_RUNTIME_SHA','')) or not flat_v2(book,previous_state.get('main_summary'),previous_state['updated_ts']) or not flat_v2(book,book.get('last_summary'),previous_state['updated_ts']):
                            raise ValueError('ALFA V2 reset requires confirmed flat')
                        os.environ['ALFA_OWNER_SESSION_RESET_V2_INTERNAL']=RESET_ID_V2
                elif previous is not None and identity.get('instance') == RESET_INSTANCE and book.get(KEY) is None:
                    os.environ['ALFA_OWNER_SESSION_RESET']='true'
                if experimental and any(os.getenv(k) not in (None, '', 'false') for k in (
                        'ALFA_OWNER_SESSION_RESET', 'ALFA_OWNER_SESSION_RESET_V2_INTERNAL', 'ALFA_OWNER_SESSION_RESET_V3_INTERNAL',
                        'ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE', 'ALFA_PAPER_TARGET10',
                        'ALFA_STAGED_CAPTURE', 'ALFA_CANDIDATE_AUTO_CAPTURE',
                        'ALFA_CANDIDATE_ONLY_CAPTURE','ALFA_AUDITED_NEW_SEGMENT_CAPTURE',
                        'ALFA_STAGED_MARKET_RECEIPTS_CAPTURE','ALFA_STAGED_DEPTH_RECEIPTS_CAPTURE',
                        'ALFA_NATIVE_DNA_V2_REQUESTED','ALFA_NATIVE_DNA_V2_SUCCESSOR_REQUESTED')) or experimental and os.getenv('ALFA_SHADOW_PREPARE')=='success':
                    raise ValueError('ALFA experimental market mode incompatible with reset/replay')
                # HIGH_FREQ is a native entry policy, not a separate replay.
                # The approved combined CLI switches are deliberately called
                # "experimental" for transport/reset exclusion above; they
                # remain ordinary PAPER after both authority guards succeed.
                # Require the whole native Phase2 release, with Plan B optional.
                # Enter only AFTER all reset/replay checks; custom/partial
                # transports and the manual/drain path never gain HF authority.
                import alfa_high_freq_paper as high_freq
                combined_native=(fetcher is fetch_public_market and os.getenv('ALFA_PAPER_CAT_A_GUARDS')=='true'
                    and all(v is True for v in
                    (keep_alive,jit_depth,opposing_zone,trade_flow_diagnostics,jit_deals_refresh,two_phase)))
                contexts.enter_context(high_freq.cycle(clean_on and permitted and combined_native
                    and not clean_drain and clean_operation is None and not raw_cutover and not manual_requests))
                import alfa_capital_adjustment400 as cash400
                if (clean_on and permitted and combined_native and not clean_drain and clean_operation is None
                        and not manual_requests and os.getenv(cash400.FLAG)=='true' and previous is not None
                        and cash400.matches(book) and cash400.KEY not in book):
                    contexts.enter_context(cash400.scope(os.environ['ALFA_RESET_PRIOR_RUNTIME_SHA'],int(os.environ['GITHUB_RUN_ID'])))
                from atlas_roster import cycle as roster_cycle
                contexts.enter_context(roster_cycle(previous_state,jit_deals_refresh is True))
                from mexc_multi_scanner import run_cycle as run
            extra = {'jit_depth': True} if jit_depth is True else {}
            if clean_operation is not None:extra['allow_new']=False
            if opposing_zone is True:extra['opposing_zone']=True
            if trade_flow_diagnostics is True:extra['trade_flow_diagnostics']=True
            if jit_deals_refresh is True:extra['jit_deals_refresh']=True
            if two_phase is True:extra['two_phase']=True
            if depth_fallback is True:extra['depth_fallback']=True
            if clean_drain or clean_operation is not None:extra={'allow_new':False,'clean_drain_market':True}
            if keep_alive is True:
                with _market_session() as session:
                    try:
                        run(stage / STATE, stage / MEMORY, notify=False, fetcher=session, manual_requests=manual_requests, **extra)
                    finally:
                        report=session.report()
                        print("ATLAS_MARKET_TRANSPORT "+json.dumps({k:v for k,v in report.items() if k!='rows'},separators=(',',':')),flush=True)
            else:
                run(stage / STATE, stage / MEMORY, notify=False, fetcher=fetcher, manual_requests=manual_requests, **extra)
            state = _json(stage / STATE)
            memory = stage / MEMORY
            if not memory.is_file() or memory.is_symlink():
                raise ValueError('ALFA engine did not persist its memory')
            health = state.get('health') or {}
            summary = state.get('main_summary') or {}
            when = state.get('updated_ts')
            if health.get('status') not in {'OK', 'DEGRADED'} or not (health.get('fresh_quotes', 0) > 0 and health.get('fresh_analysis_count', 0) > 0):
                raise ValueError('Market data not ready; retained the previous ALFA snapshot')
            if state.get('main_status') != 'OK' or summary.get('mode') != 'PAPER_SEPARATE_ACCOUNT' or state.get('manual_control', {}).get('mode') != ('WORKFLOW_DISPATCH' if manual_requests else 'DISABLED'):
                raise ValueError('Engine did not confirm independent PAPER mode')
            # Exact session-bound deposit is independently enforced by validate_pair
            # on bootstrap and transition; never accept arbitrary seed here.
            if type(when) is not int or when < 10**12 or when <= (0 if previous is None else previous_state['updated_ts']) or summary.get('asof_ts') != when:
                raise ValueError('ALFA market state is stale or mismatched')
            staged_memory = _json(memory)
            if clean_operation is not None:
                new_book,_,_,_=validate_pair(state,staged_memory)
                new_epoch=new_book.get('alfa_evaluation_epoch') or {}
                view=summary.get('evaluation_epoch') or {}
                if (new_epoch.get('id')!=clean_operation['operation_id'] or new_epoch.get('started_ts')!=when
                        or summary.get('open_count')!=0 or view.get('trades')!=0 or view.get('scan_mdd_usdt')!=0
                        or new_epoch.get('starting_balance_usdt')!=summary.get('balance_usdt')):
                    raise ValueError('Clean native evaluation cutover did not confirm flat zero-stat epoch')
            if previous_state is None:
                _, initial, _, _ = validate_pair(state, staged_memory)
                if initial['cycles'] != 1 or initial['trades'] != 0 or initial['balance_usdt'] != 100:
                    raise ValueError('Bootstrap did not create a new independent ALFA PAPER ledger')
            else:
                validate_transition(previous_state, previous_memory, state, staged_memory, archive_dir=stage/'research_archive', prior_runtime_sha=os.getenv('ALFA_RESET_PRIOR_RUNTIME_SHA'), closure_dir=root/'closure_events', allow_v3=v3_authorized)
            # Detached optional native replay reads only the already-written
            # verified stage and prior snapshot. One ordinary atomic persist;
            # research failure is never a reason to block PAPER.
            try:
                from alfa_native_dna_ab_source import after_stage
                after_stage(previous,stage,state,previous_state)
            except Exception:
                if previous_state and 'native_dna_ab_replay' in previous_state:
                    state['native_dna_ab_replay']=previous_state['native_dna_ab_replay']
                elif os.getenv('ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE')=='true':
                    state['native_dna_ab_replay']={'version':'ALFA_NATIVE_DNA_AB_JOURNAL_V1','status':'HOLD_STAGE_ERROR','paired_complete':0,'pair_report_threshold':30}
            state['alfa_runtime'] = identity
            _display_p1(state, previous_state, two_phase)
            _display_limit_terminal(state, previous_state, previous_memory, staged_memory, two_phase)
            # Optional typed V2 ordinary proof, bound by the existing state
            # blob and sole public V1 persist receipt. No new I/O to markets;
            # already-loaded verified native memory, flat invariant only.
            try:
                from ops.alfa_v2_ordinary_proof import try_embed
                try_embed(root,previous_state,previous_memory,state,staged_memory)
            except Exception:
                state.pop('native_v2_ordinary_proof',None)
            _write_json(stage / STATE, state)
            _write_json(stage / EVENTS, event_index(state))
            dest = snapshots / f'{when}-{uuid4().hex[:12]}'
            stage.rename(dest)
            pending_link = root / f'.current-{uuid4().hex}.tmp'
            pending_link.symlink_to(Path('snapshots') / dest.name, target_is_directory=True)
            os.replace(pending_link, root / 'current')
            # The public session view hides pre-cutover rows; the durable outbox must not.
            primary=staged_memory['parallel_v164']['books']['V168_PROFIT_5_7']
            all_hot=[h for k in primary['_v167_slots'] for h in primary.get(k+'_history',[])]
            _reconcile_closures(root, {'closed_history':all_hot})
            # Keep current plus prior good snapshot. Never prune an unknown entry or the outbox.
            keep = {dest.name, previous.name if previous else ''}
            for older in snapshots.iterdir():
                if older.name not in keep and SNAPSHOT.fullmatch(older.name) and older.is_dir() and not older.is_symlink():
                    shutil.rmtree(older)
            return state
        finally:
            os.environ.pop('ALFA_OWNER_SESSION_RESET_V3_INTERNAL',None)
            os.environ.pop('ALFA_OWNER_SESSION_RESET_V3_ARCHIVE',None)
            if stage.exists():
                shutil.rmtree(stage)
            if pending_link is not None:
                pending_link.unlink(missing_ok=True)


def _ordinary_atlas_cli(root, bootstrap, *, shadow=False):
    """Explicit invocation only from ordinary, protected persisted main scan.
    The workflow is the activation authority, not an inherited env variable.
    """
    expected = Path(os.getenv('RUNNER_TEMP','/nonexistent'))/'alfa-private'/'.alfa-state'
    if (bootstrap or shadow or root.absolute()!=expected.absolute()
            or os.getenv('ALFA_ATLAS_NATIVE_ALLOWED')!='true'
            or os.getenv('GITHUB_ACTIONS')!='true'
            or os.getenv('GITHUB_REPOSITORY')!='yule4kamamchur-ai/ALFA'
            or os.getenv('GITHUB_REPOSITORY_ID')!='1503999681'
            or os.getenv('GITHUB_REF')!='refs/heads/main'
            or os.getenv('GITHUB_REF_PROTECTED')!='true'
            or os.getenv('GITHUB_EVENT_NAME')!='workflow_dispatch'
            or os.getenv('GITHUB_RUN_ATTEMPT')!='1'
            or os.getenv('ALFA_NEW_LEDGER')!='false'
            or os.getenv('ALFA_NATIVE_DNA_AB_SOURCE_CAPTURE')!='false'
            or not re.fullmatch('[0-9a-f]{40}',os.getenv('ALFA_RESET_PRIOR_RUNTIME_SHA',''))
            or os.getenv('ALFA_PRIMARY_DEPTH_LAST')!='true'
            or os.getenv('ALFA_SHADOW_PREPARE')=='success'
            or any(os.getenv(k) not in (None,'','false') for k in (
                'ALFA_OWNER_SESSION_RESET_V2_APPROVED','ALFA_OWNER_SESSION_RESET_V3_PARENT','ALFA_CANDIDATE_ONLY_REQUESTED',
                'ALFA_CANDIDATE_ONLY_CAPTURE','ALFA_CANDIDATE_AUTO_CAPTURE','ALFA_AUDITED_NEW_SEGMENT_CAPTURE',
                'ALFA_STAGED_CAPTURE','ALFA_STAGED_MARKET_RECEIPTS_CAPTURE','ALFA_STAGED_DEPTH_RECEIPTS_CAPTURE',
                'ALFA_NATIVE_DNA_V2_REQUESTED','ALFA_NATIVE_DNA_V2_SUCCESSOR_REQUESTED'))):
        raise ValueError('Atlas native release requires ordinary protected persisted PAPER')
    return {'keep_alive':True,'jit_depth':True,'opposing_zone':True,'trade_flow_diagnostics':True}


def main() -> int:
    parser = argparse.ArgumentParser(description='ALFA: independent PAPER-only market cycle')
    parser.add_argument('--bootstrap', action='store_true',
                        help='Initialize a genuinely empty ALFA state directory on its first cycle')
    parser.add_argument('--state-dir', type=Path, default=BASE / '.alfa-state',
                        help='Independent local ALFA state directory; basename must be .alfa-state')
    parser.add_argument('--shadow-dir', type=Path, help='Existing owner-only private Shadow directory, local host only')
    parser.add_argument('--init-shadow', action='store_true', help='Explicitly initialize NEW private A/B/C books; no primary scan')
    parser.add_argument('--atlas-native',action='store_true',help='Exact protected ordinary persisted PAPER release only')
    parser.add_argument("--atlas-depth-fallback-off",action="store_true",help="Keep two-phase active, strict 2000ms only")
    parser.add_argument("--atlas-two-phase-off",action="store_true",help="Rollback to original combined mode")
    args = parser.parse_args()
    os.umask(0o077)
    logging.basicConfig(level=logging.WARNING)
    try:
        opts=dict(_ordinary_atlas_cli(args.state_dir,args.bootstrap,shadow=bool(args.shadow_dir or args.init_shadow))) if args.atlas_native else {}
        # Owner-authorized Legacy PAPER capability. The guarded native
        # wrapper strips it outside the current daytime admission window and
        # authorizes each actual Legacy finalist.
        if args.atlas_native:
            opts['jit_deals_refresh']=True
            if not args.atlas_two_phase_off:
                opts['two_phase']=True
                if not args.atlas_depth_fallback_off:opts['depth_fallback']=True
        if args.init_shadow:
            if not args.shadow_dir:raise ValueError('--init-shadow needs --shadow-dir')
            from alfa_target10_shadow import initialize
            initialize(args.state_dir.absolute(),args.shadow_dir)
            print('ALFA private Shadow initialized (A/B/C, 100 USDT each)',flush=True)
            return 0
        if args.shadow_dir:
            from alfa_target10_shadow import run_shadow_cycle
            state,receipt=run_shadow_cycle(args.state_dir.absolute(),args.shadow_dir,bootstrap=args.bootstrap)
            print('ALFA private Shadow: '+receipt['status'],flush=True)
        else:
            # Passive first-passage observer follows the same protected CLI
            # authority; direct/detached run_one calls remain default OFF.
            from alfa_alt_first_passage_diag import capture
            with capture(args.atlas_native is True):
                state = run_one(args.state_dir.absolute(), bootstrap=args.bootstrap, **opts)
    except (OSError, ValueError) as exc:
        print(f'ALFA PAPER cycle failed: {exc}', flush=True)
        return 2
    print(f"ALFA PAPER committed: {state['updated_ts']} | {state['health']['status']} | fresh={state['health']['fresh_quotes']}", flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
