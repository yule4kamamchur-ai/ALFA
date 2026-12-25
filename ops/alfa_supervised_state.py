"""Detached explicit 0012 supervision generation; no runtime writer/callsite.

The native full-scan timestamp/counter stays unchanged. The authoritative
detached generation has a distinct supervision timestamp and transition ID.
The existing full-cycle ledger guard is invoked on a validation-only view
whose timestamp is the *actual* supervised event time; its ordinary code is
not changed. Persisting or restoring such a generation requires a separate
verified supervisor writer and fence, not alfa_runtime.run_one().
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import re

from ops.alfa_ledger_guard import validate_pair, validate_existing_archive
from mexc_dashboard_events_v1717 import event_index
import alfa_active_lifecycle_watch as watch

PROFILE="V168_PROFIT_5_7"
KEY="alfa_supervision_transition_v1"
IDENTITY_FIELDS=("symbol","side","trade_id","signal_id","signal_event_key","placed_ts","order_type","entry","initial_stop","sizing","alpha_profile","risk","tick","primary_target_frozen","primary_target_origin","primary_alt_horizon_sha256","model_schema")
STATE_FIELDS=("main_summary","main_policy","defaults","portfolio","oil_slot","cm_slot","metal_slot","closed_history","instruments","top_pick","ready_count","watch_count")
HEX40=re.compile(r"[a-f0-9]{40}")
HEX64=re.compile(r"[a-f0-9]{64}")


def _need(ok,reason):
    if not ok:
        raise ValueError(reason)


def _digest(value):
    return sha256(json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def _book(memory):
    return memory["parallel_v164"]["books"][PROFILE]


def _replace_book(memory,book):
    # Do not copy or mutate unrelated research archives/books.
    out=dict(memory)
    par=dict(memory["parallel_v164"]);out["parallel_v164"]=par
    books=dict(par["books"]);par["books"]=books;books[PROFILE]=book
    return out


def _unrelated_memory_digest(memory):
    out={k:v for k,v in memory.items() if k!=KEY}
    par=dict(out["parallel_v164"]);out["parallel_v164"]=par
    par["books"]={k:v for k,v in par["books"].items() if k!=PROFILE}
    return _digest(out)


def _full_ts(state,memory):
    book=_book(memory)
    when=state.get("updated_ts")
    _need(type(when) is int and when>=10**12 and
          when==memory.get("last_run_ts")==book.get("last_run_ts")==book["last_summary"].get("asof_ts")==state["main_summary"].get("asof_ts"),
          "SUPERVISION_FULL_GENERATION_MISMATCH")
    return when


def _clock(state,memory):
    full=_full_ts(state,memory)
    stamp=state.get(KEY)
    # Separate full and supervised generations. Without a supervision marker,
    # no arbitrary future clock may be inserted.
    _need(memory.get(KEY)==stamp,"SUPERVISION_MARKER_MISMATCH")
    if stamp is None:return full
    _need(type(stamp) is dict and stamp.get("kind")=="NATIVE_PRIMARY_SUPERVISION" and
          stamp.get("full_scan_ts")==full and type(stamp.get("supervision_asof_ts")) is int and
          stamp["supervision_asof_ts"]>full and type(stamp.get("sequence")) is int and stamp["sequence"]>0 and
          isinstance(stamp.get("prior_runtime_sha"),str) and HEX40.fullmatch(stamp["prior_runtime_sha"]) and
          type(stamp.get("id")) is str and HEX64.fullmatch(stamp["id"]) and
          all(isinstance(stamp.get(k),str) and HEX64.fullmatch(stamp[k]) for k in ("prior_book_sha256","native_rows_sha256","source_receipts_sha256","native_book_sha256","public_state_sha256","unrelated_memory_sha256")) and
          book_marker_matches(_book(memory),stamp) and
          state["main_summary"].get("supervision_asof_ts")==stamp["supervision_asof_ts"],
          "SUPERVISION_MARKER_INVALID")
    _need(_digest({k:v for k,v in stamp.items() if k!="id"})==stamp["id"] and
          _digest({k:v for k,v in _book(memory).items() if k!=KEY})==stamp.get("native_book_sha256") and
          _digest({k:v for k,v in state.items() if k!=KEY})==stamp.get("public_state_sha256") and
          _unrelated_memory_digest(memory)==stamp.get("unrelated_memory_sha256"),
          "SUPERVISION_MARKER_DIGEST")
    return stamp["supervision_asof_ts"]


def book_marker_matches(book,stamp):
    return book.get(KEY)==stamp and book["last_summary"].get("supervision_asof_ts")==stamp["supervision_asof_ts"]


def supervision_events(state):
    result=event_index(state)
    stamp=state.get(KEY)
    if stamp is not None:
        result.update(generation_kind=stamp["kind"],supervision_asof_ts=stamp["supervision_asof_ts"],
                      supervision_transition_id=stamp["id"],revision=max(result["revision"],stamp["supervision_asof_ts"]))
    return result


def _validation_view(state,memory,when):
    # This is a verifier-only projection, NOT a persisted full scan or a fake
    # source candle clock. Full counters and raw full timestamp cannot change.
    s=dict(state);s["updated_ts"]=when
    s["main_summary"]={**state["main_summary"],"asof_ts":when}
    book=dict(_book(memory));book["last_run_ts"]=when
    book["last_summary"]={**book["last_summary"],"asof_ts":when}
    m=_replace_book(memory,book);m["last_run_ts"]=when
    return s,m


def validate_supervision_snapshot(state,memory,events,archive_dir):
    when=_clock(state,memory)
    _need(events==supervision_events(state),"SUPERVISION_EVENT_INDEX_MISMATCH")
    v,m=_validation_view(state,memory,when)
    book,summary,active,hot=validate_pair(v,m)
    validate_existing_archive(memory,_book(memory),archive_dir)
    return book,summary,active,hot


def prior_for_full_validation(state,memory,events,*,archive_dir,next_full_ts,verify_prior_transition):
    """Authenticated prior-micro view for a future ordinary full transition.

    The successor still must pass the existing full-cycle validate_transition
    including exact +1 scan cycle. The actual full scanner gets raw last-scan
    clocks and advanced native cursors; this view is only the guard input.
    """
    validate_supervision_snapshot(state,memory,events,archive_dir)
    prior=_clock(state,memory)
    _need(type(next_full_ts) is int and next_full_ts>prior,"SUPERVISION_NEXT_FULL_NOT_LATER")
    if state.get(KEY) is not None:
        _need(verify_prior_transition(state[KEY]) is True,"SUPERVISION_PRIOR_FENCE_UNVERIFIED")
    return _validation_view(state,memory,prior)


def _same_identity(a,b):
    return all(a.get(k)==b.get(k) for k in IDENTITY_FIELDS)


def _transition_rows(before,after,now):
    slots=before["_v167_slots"]
    _need(slots==after["_v167_slots"],"SUPERVISION_SLOT_INDEX_CHANGED")
    allowed=set()
    changes=[]
    for slot in slots:
        old=before.get(slot+"_active");new=after.get(slot+"_active")
        if old is None:
            _need(new is None,"SUPERVISION_NEW_ADMISSION")
            continue
        allowed.update(slot+x for x in ("_active","_history","_unfilled","_daily","_prior_daily"))
        effective=deepcopy(old)
        if old["phase"]=="PENDING_LIMIT":
            import mexc_profit_v168 as native
            native.gate.cap_pending_expiry([effective],now)
            native.cap_night_limit(effective)
        tails={}
        for suffix in ("_history","_unfilled","_prior_daily"):
            prev=before.get(slot+suffix,[]);post=after.get(slot+suffix,[])
            _need(type(prev) is list and type(post) is list and post[:len(prev)]==prev,
                  "SUPERVISION_HISTORY_PREFIX_CHANGED")
            tails[suffix]=post[len(prev):]
        hist,canc=tails["_history"],tails["_unfilled"]
        _need(len(hist)+len(canc)<=1,"SUPERVISION_DUPLICATE_TERMINAL")
        if new is not None:
            _need(not hist and not canc and _same_identity(old,new) and
                  (old["phase"],new["phase"]) in (("PENDING_LIMIT","PENDING_LIMIT"),("PENDING_LIMIT","OPEN"),("OPEN","OPEN")) and
                  type(new.get("processed_until_ts")) is int and old["processed_until_ts"]<=new["processed_until_ts"]<=now,
                  "SUPERVISION_ACTIVE_IDENTITY_CHANGED")
            if old["phase"]=="PENDING_LIMIT" and new["phase"]=="OPEN":
                _need(type(new.get("opened_ts")) is int and old["placed_ts"]<new["opened_ts"]<=now and
                      new["opened_ts"]<=effective["expires_ts"],"SUPERVISION_INVALID_FILL")
                changes.append({"kind":"OPEN","symbol":old["symbol"],"event":old["signal_event_key"],"opened_ts":new["opened_ts"]})
            elif old["phase"]=="OPEN":
                _need(old["opened_ts"]==new["opened_ts"],"SUPERVISION_OPENED_REWRITTEN")
            else:
                _need(new.get("opened_ts") is None and new["expires_ts"]<=effective["expires_ts"] and
                      all(new.get(k)==old.get(k) for k in ("stop","tp")),"SUPERVISION_PENDING_GEOMETRY_OR_TTL_CHANGED")
        else:
            _need(len(hist)+len(canc)==1,"SUPERVISION_ACTIVE_DISAPPEARED")
            if hist:
                row=hist[0]
                _need(row.get("trade_id")==old.get("trade_id") and row.get("signal_event_key")==old.get("signal_event_key") and
                      row.get("symbol")==old["symbol"] and row.get("side")==old["side"] and
                      type(row.get("opened_ts")) is int and type(row.get("closed_ts")) is int and
                      old["placed_ts"]<=row["opened_ts"]<=row["closed_ts"]<=now and
                      (row["opened_ts"]==old["opened_ts"] if old["phase"]=="OPEN" else old["placed_ts"]<row["opened_ts"]<=effective["expires_ts"]) and
                      all(row.get(k)==old.get(k) for k in ("entry","model_schema")) and
                      row.get("risk_usd")==old["sizing"].get("risk_usd") and
                      (old.get("alpha_limit_strict") is not True or
                       (row.get("initial_stop")==old.get("initial_stop") and
                        all(row.get(k)==old["sizing"].get(k) for k in ("contracts","contract_size","contract_step","portfolio_reserved_risk_usd")))),
                      "SUPERVISION_INVALID_CLOSE")
                changes.append({"kind":"CLOSE","symbol":old["symbol"],"event":old["signal_event_key"],"opened_ts":row["opened_ts"],"closed_ts":row["closed_ts"],
                    "closure_event_id":sha256(f"{row['trade_id']}:{row['closed_ts']}".encode()).hexdigest()})
            else:
                row=canc[0]
                _need(old["phase"]=="PENDING_LIMIT" and row.get("signal_event_key")==old.get("signal_event_key") and
                      row.get("signal_id")==old.get("signal_id") and row.get("symbol")==old["symbol"] and
                      all(row.get(k)==old.get(k) for k in ("side","entry","risk","placed_ts","model_schema")) and
                      str(row.get("reason","")).startswith("LIMIT_") and type(row.get("ts")) is int and
                      old["placed_ts"]<=row["ts"]<=now,"SUPERVISION_INVALID_CANCEL")
                changes.append({"kind":"CANCEL","symbol":old["symbol"],"event":old["signal_event_key"],"ts":row["ts"],"reason":row["reason"]})
    # Only native existing active slots are mutable before summarization.
    _need(all(before.get(k)==after.get(k) for k in set(before)|set(after) if k not in allowed),
          "SUPERVISION_UNRELATED_PRIMARY_STATE_CHANGED")
    return changes


def _financial_summary(book,now):
    """Refresh only native monetary/risk/session fields, not scanner audit."""
    import mexc_profit_v168 as p
    hist=p.rows(book,"_history")
    vals=[h["net_usd"] for h in hist];arc=book.get("archived",{})
    net=sum(vals)+arc.get("net",0);n=len(vals)+arc.get("trades",0)
    wins=sum(v>0 for v in vals)+arc.get("wins",0)
    gp=sum(v for v in vals if v>0)+arc.get("gross_profit",0)
    gl=-sum(v for v in vals if v<0)+arc.get("gross_loss",0)
    active=p.positions(book);bal,eq=p.account_equity(book)
    book["peak"]=max(book.get("peak",p.starting_balance(book)),eq)
    book["mdd"]=max(book.get("mdd",0),book["peak"]-eq)
    used,nom,margin=p.reservations(book,now);cap=p.budget(book);slots=p.risk_slots(book,now,cap)
    cut=now-7*p.DAY;covered=book.get("archived_last_closed_ts",0)<cut
    summary=deepcopy(book["last_summary"])
    summary.update(balance_usdt=bal,equity_usdt=eq,realised_usdt=net,
        policy_realised_usdt=net-float(book.get(p.CAPITAL_KEY,{}).get("pre_upgrade_realised_usdt",0.)),
        trades=n,wins=wins,wr_pct=100*wins/n if n else None,pf=gp/gl if gl else None,
        scan_mdd_usdt=book["mdd"],reserved_usdt=used,risk_budget_usdt=cap["risk_usd"],**slots,
        free_margin_usdt=max(0.,cap["deposit_usdt"]-margin),reserved_notional_usdt=nom,
        margin_used_usdt=margin,notional_cap_usdt=cap["notional_usd"],
        over_cap=slots["unprotected_count"]>p.MAX_UNPROTECTED or len(active)>p.MAX_POSITIONS or used>cap["risk_usd"]+1e-6 or nom>cap["notional_usd"]+1e-6 or margin>cap["deposit_usdt"]+1e-6,
        open_count=len(active),open_positions=[{**{k:a.get(k) for k in ("symbol","side","entry","stop","tp","phase","pnl_usd","v167_route","v167_expected","v168_tp_band","v168_barrier_count","v171_runner","v171_asset_class","v171_entry","v171_locked","v177_two_step_limit","v177_limit_stage","v177_distal_entry","v177_prox_entry","v177_prox_risk","v177_repriced_ts","v177_reversal_risk","v177_reversal_risk_ts")},"planned_loss_usd":p.exposure(a,now)[0],"locked_profit_usd":p.locked_profit(a,now),"net_tp_usd":a["sizing"]["v168_net_tp_usd"]} for a in active],
        recent_closed=sorted(hist,key=lambda h:h["closed_ts"],reverse=True)[:3],
        weekly_closed_usdt=sum(h["net_usd"] for h in hist if h["closed_ts"]>=cut) if covered else None,
        weekly_full=covered and book["started_ts"]<=cut,
        asset_stats=p.universe.asset_stats(book,hist),close_origin_stats=p.manual.origin_stats(book,hist,n,wins,net))
    # Native session finalizer subtracts original V2 baseline including cold
    # ledger history. It does not increment a cycle or change that baseline.
    p.paper_session.present(book,summary,hist,now)
    summary["quiet_hours_active"]=p.is_quiet_hours(now)
    if summary["quiet_hours_active"]:summary["allow_new"]=False
    return summary


def _public_projection(sc,state,book,summary,now):
    import mexc_profit_main_v1682 as native_main
    # Native publication operates on a private display projection at the
    # actual event time. Do not update detector data, market timestamp or
    # unrelated research memory in the authoritative state.
    display=deepcopy(state)
    display["main_summary"]=deepcopy(summary)
    active,_,by_sym=native_main.project_primary_groups(sc,display,book,now)
    native_main.project_primary_portfolio(display,book,summary,True,active)
    native_main.project_primary_rows(sc,display,book,now,True,by_sym,summary.get("v168",{}))
    out=dict(state)
    for k in STATE_FIELDS:out[k]=display[k]
    out["close_origin_stats"]=deepcopy(summary["close_origin_stats"])
    out["main_summary"]["asof_ts"]=state["updated_ts"]   # full scan clock
    out["parallel_v164"]=dict(state.get("parallel_v164",{}));accounts=dict(out["parallel_v164"].get("accounts",{}))
    out["parallel_v164"]["accounts"]=accounts;accounts[PROFILE]=deepcopy(out["main_summary"])
    return out


def prepare_supervision(sc, state, memory, events, *, prior_runtime_sha, rows, receipts, now, archive_dir, verify_fenced_owner, enabled_flag=None):
    """One detached native transition. Caller must atomically persist this exact
    generation, closure outbox and lease transition under prior_runtime_sha.
    Failed/unchanged input never becomes a new generation.
    """
    _need(isinstance(prior_runtime_sha,str) and HEX40.fullmatch(prior_runtime_sha),"SUPERVISION_PRIOR_REF_REQUIRED")
    validate_supervision_snapshot(state,memory,events,archive_dir)
    prev_clock=_clock(state,memory);full=_full_ts(state,memory)
    _need(type(now) is int and now>prev_clock,"SUPERVISION_REPLAY_OR_CLOCK")
    before=_book(memory);book=deepcopy(before)
    snap=watch.active_snapshot(book)
    previous_quote_events=state.get(KEY,{}).get("quote_events",{})
    for sym,row in rows.items():
        last=previous_quote_events.get(sym)
        if last is not None and type(row.get("quote_ts")) is int and row["quote_ts"]<=last["quote_ts"]:
            return {"status":"HOLD_DUPLICATE_SOURCE"}
    # Fence adapter must bind the complete restored primary book and exact
    # prior runtime generation, not just active order identities.
    result=watch.advance_detached_batch(sc,book,expected_snapshot=snap,rows=rows,receipts=receipts,now=now,
        verify_fenced_owner=lambda snap_,rows_,receipts_,clock_:verify_fenced_owner(
            prior_runtime_sha,_digest(before),snap_,rows_,receipts_,clock_),enabled_flag=enabled_flag)
    if result["status"]!="PREPARED_NATIVE_TRANSITION":
        return {"status":result["status"]}
    changes=_transition_rows(before,book,now)
    if before==book:return {"status":"UNCHANGED"}
    summary=_financial_summary(book,now)
    _need(summary["cycles"]==before["last_summary"]["cycles"] and summary["admissions"]==before["last_summary"]["admissions"],
          "SUPERVISION_SCAN_OR_ADMISSION_CHANGED")
    summary["supervision_asof_ts"]=now;book["last_summary"]=summary
    old=state.get(KEY,{})
    out_state=_public_projection(sc,state,book,summary,now)
    out_state["main_summary"]["supervision_asof_ts"]=now
    out_state["parallel_v164"]["accounts"][PROFILE]["supervision_asof_ts"]=now
    stamp={"kind":"NATIVE_PRIMARY_SUPERVISION","full_scan_ts":full,"supervision_asof_ts":now,
           "sequence":old.get("sequence",0)+1,"parent_id":old.get("id"),"prior_runtime_sha":prior_runtime_sha,
           "changes":changes,"prior_book_sha256":_digest(before),
           "quote_events":{**previous_quote_events,**{sym:{"quote_ts":row["quote_ts"],"quote_sha256":receipts[sym]["quote_sha256"]} for sym,row in rows.items()}},
           "native_book_sha256":_digest({k:v for k,v in book.items() if k!=KEY}),
           "public_state_sha256":_digest({k:v for k,v in out_state.items() if k!=KEY}),
           "unrelated_memory_sha256":_unrelated_memory_digest(memory),"native_rows_sha256":_digest(rows),"source_receipts_sha256":_digest(receipts)}
    stamp["id"]=_digest(stamp);book[KEY]=stamp
    out_memory=_replace_book(memory,book);out_memory[KEY]=stamp
    out_state[KEY]=stamp
    out_events=supervision_events(out_state)
    _need(_full_ts(out_state,out_memory)==full,"SUPERVISION_FULL_TIMESTAMP_CHANGED")
    validate_supervision_snapshot(out_state,out_memory,out_events,archive_dir)
    return {"status":"PREPARED","transition":stamp,"state":out_state,"memory":out_memory,"events":out_events}
