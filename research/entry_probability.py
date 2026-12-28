"""OFF research-only entry probability engine.

No scanner imports, orders, exchange I/O, production flags or persistence. A
caller must independently verify receipts and freeze the eligible population
before labeling it. IDs/booleans here encode that contract, not authentication.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from math import ceil, floor, isfinite
from statistics import mean
import re

TTL_MS = 900_000
MINUTE = 60_000
DAY = 86_400_000
RECEIPT_BUFFER_MS = 120_000
HORIZONS = (60, 240, 720)
POPULATIONS = ("NATIVE_PAPER", "VERIFIED_EXECUTABLE_REPLAY")
ARMS = ("MARKET", "LIMIT")
TERMINALS = ("TP", "SL", "TIMEOUT")
MILESTONES = (0.5, 1.0, 1.5, 2.0)
CATEGORICAL = ("symbol", "side", "setup", "regime", "btc_regime", "time_bucket")
NUMERIC = ("atr_pct", "sl_distance_atr", "tp_distance_atr", "relative_strength",
           "fee_frac", "funding_frac", "spread_frac", "slippage_frac")
FEATURES = CATEGORICAL + NUMERIC
SCOPE_FIELDS = ("population", "venue", "policy_id", "order_type", "horizon_min")
SEED = 20261228
MODEL_NAMES = ("empirical", "bayes", "logistic", "boost")
# Fixed budget: two frequency baselines and two fixed supervised models.
# No Optuna or holdout-driven changes. A different budget requires a new study.
MIN_EVENTS = 300
MIN_DAYS = 30
MIN_SPLIT_EVENTS = (150, 40, 40)
MIN_FILLED = (75, 20, 20)
MIN_CLASS_TRAIN = 8
MIN_CLASS_EVAL = 3
BOOTSTRAP_REPS = 200

def _clock(x):
    # UTC milliseconds within year 9999; protects int64 conversion and
    # horizon arithmetic. A research validation bound, not a market rule.
    return type(x) is int and 0 <= x <= 253402300799999

def _finite(x):
    # Compare before conversion: arbitrary JSON integers can overflow float.
    # Finite research numbers outside this generous envelope are unsupported.
    return type(x) in (int, float) and -1e12 <= x <= 1e12 and isfinite(x)

def _token(x):
    return type(x) is str and bool(x.strip()) and len(x) <= 256

def _digest(x):
    return type(x) is str and re.fullmatch(r"[0-9a-f]{64}", x) is not None

def _scope(x):
    if type(x) is not dict or set(x) != set(SCOPE_FIELDS):
        raise ValueError("exact_scope_required")
    if (x["population"] not in POPULATIONS or x["order_type"] not in ARMS or
            type(x["horizon_min"]) is not int or x["horizon_min"] not in HORIZONS or
            not _token(x["venue"]) or not _token(x["policy_id"])):
        raise ValueError("scope_invalid")
    if x["population"] == "NATIVE_PAPER" and x["venue"] != "MEXC_FUTURES":
        raise ValueError("native_venue_mismatch")
    return tuple(x[k] for k in SCOPE_FIELDS)

def _candidate(x):
    req = {"event_id", "variant_id", "decision_ms", "candidate_ref",
           "candidate_sha256", "eligibility_verified", "features", "known_ms"}
    if type(x) is not dict or set(x) != req:
        raise ValueError("candidate_schema")
    if (not all(_token(x[k]) for k in ("event_id", "variant_id", "candidate_ref")) or
            not _digest(x["candidate_sha256"]) or not _clock(x["decision_ms"]) or
            x["eligibility_verified"] is not True):
        raise ValueError("candidate_identity_or_eligibility")
    f, known, decision = x["features"], x["known_ms"], x["decision_ms"]
    if type(f) is not dict or type(known) is not dict or set(f) != set(FEATURES) or set(known) != set(FEATURES):
        raise ValueError("feature_allowlist")
    if any(not _clock(known[k]) or known[k] > decision for k in FEATURES):
        raise ValueError("feature_clock")
    if any(not _token(f[k]) for k in CATEGORICAL) or f["side"] not in ("LONG", "SHORT"):
        raise ValueError("feature_category")
    if any(not _finite(f[k]) for k in NUMERIC):
        raise ValueError("feature_number")
    if any(f[k] < 1e-12 for k in ("atr_pct", "sl_distance_atr", "tp_distance_atr")):
        raise ValueError("feature_geometry")
    if f["tp_distance_atr"] < 2*f["sl_distance_atr"]:
        raise ValueError("gross_rr_below_two")
    if any(f[k] < 0 for k in ("fee_frac", "spread_frac", "slippage_frac")):
        raise ValueError("feature_cost")
    return x

def _label(x, c, scope, received):
    req = {"label_ref", "label_sha256", "fill", "fill_ms", "fill_known_ms",
           "terminal", "terminal_ms", "path_known_ms", "max_r", "net_usdt",
           "cost_known_ms", "complete_execution", "complete_path", "complete_costs"}
    if type(x) is not dict or set(x) != req:
        raise ValueError("label_schema")
    if not _token(x["label_ref"]) or not _digest(x["label_sha256"]):
        raise ValueError("label_source")
    if x["complete_execution"] is not True or x["complete_costs"] is not True:
        raise ValueError("execution_or_cost_unknown")
    d = c["decision_ms"]
    fill, close, known = x["fill_ms"], x["terminal_ms"], x["fill_known_ms"]
    cost = x["cost_known_ms"]
    if not all(_clock(t) and d <= t <= received for t in (known, cost)):
        raise ValueError("label_clock")
    if not _finite(x["net_usdt"]):
        raise ValueError("net_unknown")
    arm, horizon = scope[3], scope[4] * MINUTE
    if x["fill"] == "EXPIRED":
        if (arm != "LIMIT" or known < d + TTL_MS or cost < d+TTL_MS or
                x["net_usdt"] != 0 or x["complete_path"] is not False or
                any(x[k] is not None for k in ("fill_ms", "terminal", "terminal_ms",
                                               "path_known_ms", "max_r"))):
            raise ValueError("unverified_costless_expiry")
        return x
    if x["fill"] != "FILLED" or x["complete_path"] is not True:
        raise ValueError("path_unknown")
    if not all(_clock(t) for t in (fill, close, x["path_known_ms"])):
        raise ValueError("path_clock")
    if not d <= fill <= known <= received or not fill <= close <= x["path_known_ms"] <= received or not close <= cost:
        raise ValueError("label_order")
    if (arm == "LIMIT" and not d < fill < d + TTL_MS) or (arm == "MARKET" and fill > d+RECEIPT_BUFFER_MS):
        raise ValueError("fill_clock")
    if x["terminal"] not in TERMINALS or close > fill + horizon:
        raise ValueError("terminal_invalid")
    if x["terminal"] == "TIMEOUT" and close != fill+horizon:
        raise ValueError("timeout_clock")
    if not _finite(x["max_r"]) or x["max_r"] < 0:
        raise ValueError("reach_unknown")
    target_r = c["features"]["tp_distance_atr"]/c["features"]["sl_distance_atr"]
    if ((x["terminal"] == "TP" and x["max_r"] + 1e-9 < target_r) or
            (x["terminal"] != "TP" and x["max_r"] + 1e-9 >= target_r)):
        raise ValueError("target_and_mfe_conflict")
    # MFE up to frozen terminal, not any price after the position closes. The
    # upstream adapter is responsible for partial-bar order and full costs.
    return x

def prepare(rows, scope, asof_ms):
    """Fail closed on matured unknowns; future receipts cannot alter a prefix.

    One frozen candidate/arm/horizon per causal event. Multiple observations
    allowed only for identical candidates; complete label receipt can follow
    a pending (label=None) receipt. Conflicting complete labels are excluded.
    Provenance refs and completion flags are externally verified contracts.
    """
    s = _scope(scope)
    if not _clock(asof_ms):
        raise ValueError("asof_clock")
    groups = {}
    errors = Counter()
    future = outside = repeated = 0
    for row in rows:
        if type(row) is not dict or not _clock(row.get("received_ms")):
            # No clock means the receipt cannot safely be assigned to prefix.
            raise ValueError("receipt_clock_unknown")
        received = row["received_ms"]
        if received > asof_ms:
            future += 1
            continue
        try:
            if set(row) != {"received_ms", "scope", "candidate", "label"}:
                raise ValueError("row_schema")
            if _scope(row["scope"]) != s:
                outside += 1
                continue
            c = _candidate(row["candidate"])
            if c["decision_ms"] > received:
                raise ValueError("candidate_after_receipt")
        except (ValueError, TypeError):
            # The study cannot establish that an invalid known candidate
            # would not belong to its frozen denominator.
            errors["invalid_candidate"] += 1
            continue
        key = c["event_id"]
        g = groups.setdefault(key, dict(candidate=c, label=None, receipt=None, conflict=False))
        if c != g["candidate"]:
            g["conflict"] = True
            continue
        if row["label"] is None:
            continue
        try:
            label = _label(row["label"], c, s, received)
        except (ValueError, TypeError) as exc:
            g["conflict"] = True
            errors[str(exc)] += 1
            continue
        if g["label"] is None:
            g["label"], g["receipt"] = label, received
        elif g["label"] != label:
            g["conflict"] = True
        else:
            repeated += 1
            g["receipt"] = min(received, g["receipt"])

    usable = []
    immature = pending = conflict = 0
    for key, g in groups.items():
        c, label = g["candidate"], g["label"]
        # Eligibility fixed without observing the outcome. Wait for the
        # maximum fill/horizon window, not just fast-winning labels.
        ready_at = c["decision_ms"] + (TTL_MS if s[3] == "LIMIT" else RECEIPT_BUFFER_MS) + s[4]*MINUTE + RECEIPT_BUFFER_MS
        if g["conflict"]:
            conflict += 1
        elif ready_at > asof_ms:
            immature += 1
        elif label is None:
            pending += 1
        else:
            usable.append(dict(event_id=key, decision_ms=c["decision_ms"],
                               available_ms=max(g["receipt"], ready_at), features=dict(c["features"]),
                               fill=label["fill"], terminal=label["terminal"],
                               max_r=label["max_r"], net_usdt=label["net_usdt"],
                               duration_ms=(label["terminal_ms"]-label["fill_ms"]
                                            if label["fill"] == "FILLED" else None)))
    usable.sort(key=lambda r: (r["decision_ms"], r["event_id"]))
    coverage = dict(unique_events=len(groups), usable=len(usable), immature=immature,
                    mature_unknown=pending, conflict=conflict, errors=dict(errors),
                    duplicate_labels=repeated, other_scope=outside, future_receipts=future)
    # An invalid known row, conflict or a mature unknown means the complete
    # opportunity cohort is not proven. Do not estimate on survivors.
    coverage["complete"] = not (errors or conflict or pending)
    return usable, coverage

def _targets(rows):
    filled = [r for r in rows if r["fill"] == "FILLED"]
    return {
        "fill": ([int(r["fill"] == "FILLED") for r in rows], rows, (0, 1)),
        "terminal": ([r["terminal"] for r in filled], filled, TERMINALS),
        "reach": ([sum(r["max_r"] >= x for x in MILESTONES) for r in filled], filled, tuple(range(5))),
    }

def common_split_plan(events):
    """Freeze one time boundary for multiple arms/horizons from candidate-only
    manifest records {event_id, decision_ms}. No labels or outcome fields.
    Same causal event must have same decision across scopes; otherwise the
    study cannot promise event-group separation.
    """
    seen = {}
    for r in events:
        if (type(r) is not dict or set(r) != {"event_id", "decision_ms"} or
                not _token(r["event_id"]) or not _clock(r["decision_ms"])):
            raise ValueError("plan_candidate_identity")
        e,t = r["event_id"],r["decision_ms"]
        if e in seen and seen[e] != t:
            raise ValueError("plan_event_cross_clock")
        seen[e] = t
    groups = sorted(set(seen.values()))
    n = len(groups)
    n_final = max(1, ceil(n*.2))
    n_val = max(1, ceil(n*.2))
    if n <= n_final+n_val:
        raise ValueError("plan_short")
    return dict(validation_start_ms=groups[-n_final-n_val],
                holdout_start_ms=groups[-n_final])

def _split(rows, plan=None):
    """Use repo quality helper to keep equal clocks and purge mature labels."""
    from research.quality import reserve_holdout
    d = [r["decision_ms"] for r in rows]
    a = [r["available_ms"] for r in rows]
    groups = sorted(set(d))
    n = len(groups)
    if plan is None:
        plan = common_split_plan([{k:r[k] for k in ("event_id","decision_ms")} for r in rows])
    if (type(plan) is not dict or set(plan) != {"validation_start_ms","holdout_start_ms"}
            or not all(_clock(x) for x in plan.values())
            or plan["validation_start_ms"] >= plan["holdout_start_ms"]):
        raise ValueError("invalid_frozen_boundaries")
    start_val,start_test = plan["validation_start_ms"],plan["holdout_start_ms"]
    n_hold = sum(t>=start_test for t in groups)
    pre_i,test_i = reserve_holdout(d,a,holdout_groups=n_hold)
    # Validation is a fixed original time interval. A maturity purge may
    # delete all rows at its beginning; never shift the boundary backwards.
    train = [rows[i] for i in pre_i if d[i] < start_val and a[i] < start_val]
    val = [rows[i] for i in pre_i if start_val <= d[i] < start_test and a[i] < start_test]
    test = [rows[i] for i in test_i]
    return train, val, test, dict(validation_start_ms=start_val, holdout_start_ms=start_test,
                                  purged=len(rows)-len(train)-len(val)-len(test))

def _minimum(rows, splits, scope):
    if len(rows) < MIN_EVENTS or rows[-1]["decision_ms"]-rows[0]["decision_ms"] < MIN_DAYS*DAY:
        return "too_few_events_or_days"
    for i, block in enumerate(splits):
        if len(block) < MIN_SPLIT_EVENTS[i]:
            return "too_few_per_split"
        if len({r["decision_ms"]//DAY for r in block}) < 5:
            return "too_few_time_blocks"
        # Test outcomes are not inspected for readiness before model freeze.
        if i == 2:
            continue
        t = _targets(block)
        if len(t["terminal"][0]) < MIN_FILLED[i]:
            return "too_few_per_split"
        for head, (y, _, classes) in t.items():
            # MARKET historical admitted executions may be all filled;
            # constant fill is descriptive only, not market fill evidence.
            if head == "fill" and scope[3] == "MARKET" and set(y) == {1}:
                continue
            minimum = MIN_CLASS_TRAIN if i == 0 else MIN_CLASS_EVAL
            if min(Counter(y)[k] for k in classes) < minimum:
                return "too_few_class_" + head
    return None

class _Head:
    def __init__(self, name, y, rows, classes):
        self.classes = classes
        self.estimator = None
        n, counts = len(y), Counter(y)
        if not n:
            raise ValueError("empty_head")
        smooth = .5 if name == "bayes" else 0.
        self.frequency = [(counts[k]+smooth)/(n+len(classes)*smooth) for k in classes]
        # Constant categories are not fitted or treated as executable proof.
        if name in ("empirical", "bayes") or len(counts) == 1:
            return
        import pandas as pd
        from sklearn.compose import ColumnTransformer
        from sklearn.preprocessing import OneHotEncoder, StandardScaler
        from sklearn.pipeline import Pipeline
        from sklearn.linear_model import LogisticRegression
        from sklearn.ensemble import HistGradientBoostingClassifier
        transformer = ColumnTransformer([
            ("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), list(CATEGORICAL)),
            ("num", StandardScaler(), list(NUMERIC)),
        ])
        estimator = (LogisticRegression(C=1., max_iter=300, random_state=SEED)
                     if name == "logistic" else
                     HistGradientBoostingClassifier(max_iter=100, max_leaf_nodes=7,
                                                     learning_rate=.05,
                                                     l2_regularization=1., random_state=SEED))
        self.estimator = Pipeline([("features", transformer), ("model", estimator)])
        self.estimator.fit(pd.DataFrame([r["features"] for r in rows]), y)

    def predict(self, rows):
        if self.estimator is None:
            return [list(self.frequency) for _ in rows]
        import pandas as pd
        x = pd.DataFrame([r["features"] for r in rows])
        profile = self.estimator.predict_proba(x)
        labels = list(self.estimator.classes_)
        aligned = [[float(p[labels.index(k)]) if k in labels else 0. for k in self.classes] for p in profile]
        if any(any(not _finite(v) or not 0.<=v<=1. for v in a) or abs(sum(a)-1.)>1e-8 for a in aligned):
            raise FloatingPointError("model_probability_invalid")
        return aligned

def _fit(name, rows):
    return {head: _Head(name, y, r, classes) for head, (y, r, classes) in _targets(rows).items()}

def _loss(y, p, classes):
    # Binary Brier standard; multiclass normalized by two for equal 0..1 range.
    return sum((float(k == y)-v)**2 for k, v in zip(classes, p))/2.

def _bootstrap(values):
    # Cluster by UTC day, not IID trades. Interval reports sampling
    # uncertainty of observed OOS Brier, not a profitability guarantee.
    import random
    blocks = defaultdict(list)
    for t, score in values:
        blocks[t//DAY].append(score)
    keys = sorted(blocks)
    if len(keys) < 5:
        return None
    rng = random.Random(SEED)
    sims = []
    for _ in range(BOOTSTRAP_REPS):
        sample = [x for k in rng.choices(keys, k=len(keys)) for x in blocks[k]]
        sims.append(mean(sample))
    sims.sort()
    return [sims[floor(.025*(len(sims)-1))], sims[ceil(.975*(len(sims)-1))]]

def _reliability(y, p, classes):
    bins = {}
    for j, cls in enumerate(classes):
        groups = [[] for _ in range(5)]
        for obs, prob in zip(y, p):
            z = prob[j]
            groups[min(4, floor(z*5))].append((z, int(obs == cls)))
        bins[str(cls)] = [dict(n=len(g), expected=mean(a for a, _ in g) if g else None,
                               observed=mean(b for _, b in g) if g else None) for g in groups]
    return bins

def _score(models, rows, *, detail=False):
    result = {}
    for head, (y, r, classes) in _targets(rows).items():
        p = models[head].predict(r) if r else []
        vals = [_loss(v, a, classes) for v, a in zip(y, p)]
        obj = dict(n=len(y), brier=mean(vals) if vals else None,
                   class_counts={str(k):Counter(y)[k] for k in classes})
        if detail:
            obj["brier_ci_day_blocks"] = _bootstrap([(a["decision_ms"], z) for a, z in zip(r, vals)])
            obj["reliability"] = _reliability(y, p, classes)
            if head == "reach":
                obj["milestone_brier"] = {
                    str(level): mean((int(v >= i+1)-sum(prob[i+1:]))**2
                                     for v,prob in zip(y,p)) if y else None
                    for i,level in enumerate(MILESTONES)}
        result[head] = obj
    scores = [x["brier"] for x in result.values()]
    result["mean_brier"] = mean(scores) if all(x is not None for x in scores) else None
    return result

def _economics(rows):
    filled = [r for r in rows if r["fill"] == "FILLED"]
    return {t: dict(n=len(g), positive=mean(max(0., r["net_usdt"]) for r in g),
                    negative=mean(max(0., -r["net_usdt"]) for r in g),
                    duration_min=mean(r["duration_ms"]/MINUTE for r in g))
            for t in TERMINALS
            for g in [[r for r in filled if r["terminal"] == t]]}

def _forecasts(models, rows, economic):
    p = {h: m.predict(rows) for h,m in models.items()}
    out = []
    for i, row in enumerate(rows):
        f = p["fill"][i][1]
        a = dict(zip(TERMINALS, p["terminal"][i]))
        bins = p["reach"][i]
        gain = f*sum(a[t]*economic[t]["positive"] for t in TERMINALS)
        loss = f*sum(a[t]*economic[t]["negative"] for t in TERMINALS)
        out.append(dict(event_id=row["event_id"], decision_ms=row["decision_ms"], p_fill=f,
                        p_terminal_given_fill=a, p_unfilled=1-f,
                        p_terminal_unconditional={t:f*a[t] for t in TERMINALS},
                        p_reach_given_fill={str(x):sum(bins[j+1:]) for j,x in enumerate(MILESTONES)},
                        p_reach_unconditional={str(x):f*sum(bins[j+1:]) for j,x in enumerate(MILESTONES)},
                        expected_positive_usdt=gain, expected_loss_usdt=loss,
                        expected_net_usdt=gain-loss,
                        expected_duration_given_fill_min=sum(a[t]*economic[t]["duration_min"] for t in TERMINALS)))
    return out

def evaluate(rows, scope, asof_ms, *, frozen_split_plan=None):
    """Chronological offline study; no live caller or automatic selection.

    Test is accessed only after selection by validation Brier. Two empirical
    baselines and the single chosen algorithm are evaluated OOS for comparison.
    Selection must not change after seeing holdout. Bounds and coverage are
    returned as UNKNOWN when the predeclared readiness gates fail.
    """
    s = _scope(scope)
    cohort, coverage = prepare(rows, scope, asof_ms)
    result = dict(status="UNKNOWN", scope=dict(scope), coverage=coverage,
                  probabilities=None, test_metrics=None, validation=None,
                  deployment="PROHIBITED_RESEARCH_ONLY")
    if not coverage["complete"]:
        result["reason"] = "incomplete_frozen_population"
        return result
    if len(cohort) < MIN_EVENTS or cohort[-1]["decision_ms"]-cohort[0]["decision_ms"] < MIN_DAYS*DAY:
        result["reason"] = "too_few_events_or_days"
        return result
    try:
        train,val,test,split = _split(cohort,frozen_split_plan)
    except ValueError:
        result["reason"] = "chronology_or_purge_unavailable"
        return result
    result["split"] = dict(split, train=len(train), validation=len(val), holdout=len(test))
    reason = _minimum(cohort, (train,val,test), s)
    if reason:
        result["reason"] = reason
        return result
    # Fixed templates only. Do not alter feature or model choices during test.
    try:
        fitted = {name:_fit(name,train) for name in MODEL_NAMES}
        validation = {name:_score(m,val) for name,m in fitted.items()}
        if any(not _finite(x["mean_brier"]) for x in validation.values()):
            raise FloatingPointError("validation_brier")
        winner = min(MODEL_NAMES, key=lambda name: (validation[name]["mean_brier"], MODEL_NAMES.index(name)))
        reported = tuple(dict.fromkeys(("empirical", "bayes", winner)))
        evaluation = {name:_score(fitted[name],test,detail=True) for name in reported}
    except (ValueError, OverflowError, FloatingPointError):
        result["reason"] = "model_numeric_failure"
        return result
    test_targets = _targets(test)
    test_classes = {head:{str(k):Counter(y)[k] for k in classes}
                    for head,(y,_,classes) in test_targets.items()}
    # Report even a sparse or all-negative holdout after freezing winner;
    # no re-selection or concealment due to holdout class frequencies.
    inferential_ready = len(test_targets["terminal"][0]) >= MIN_FILLED[2]
    for head,(y,_,classes) in test_targets.items():
        if head == "fill" and s[3] == "MARKET" and set(y)=={1}:
            continue
        inferential_ready &= all(Counter(y)[k]>=MIN_CLASS_EVAL for k in classes)
    economic = _economics(train)
    try:
        forecasts = _forecasts(fitted[winner], test, economic) if inferential_ready else None
    except (ValueError, OverflowError, FloatingPointError):
        result["reason"] = "model_numeric_failure"
        return result
    result.update(status="OOS_RESEARCH_ONLY" if inferential_ready else "OOS_SPARSE_HOLDOUT",
                  reason=None if inferential_ready else "insufficient_holdout_outcomes",
                  selected_on_validation=winner, validation=validation,
                  test_metrics=evaluation, probabilities=forecasts if inferential_ready else None,
                  diagnostic_oos_predictions=None,
                  holdout_class_counts=test_classes, holdout_inferential_ready=bool(inferential_ready),
                  split_class_counts={name:{head:{str(k):Counter(y)[k] for k in classes}
                      for head,(y,_,classes) in _targets(block).items()}
                      for name,block in (("train",train),("validation",val))},
                  market_fill_is_conditional_on_admission=s[3]=="MARKET",
                  cost_estimator="training_terminal_conditional_mean",
                  outcome_net_source=s[0], economic_training_counts={k:v["n"] for k,v in economic.items()},
                  observed_holdout_net_usdt=sum(r["net_usdt"] for r in test),
                  expected_holdout_net_usdt=(sum(r["expected_net_usdt"] for r in forecasts) if forecasts is not None else None))
    return result
