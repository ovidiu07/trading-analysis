"""Versioned Phase 4 event validation, technical snapshots and causal cohorts."""
import csv
import io
import json
import math
from collections import Counter
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from local_analyzer import store as st

PROFILE = "dt-ut-v7-features-v1"
SCHEMA_VERSION = 1
BAR_FIELDS = (
    "open_ms", "close_ms", "open", "high", "low", "close", "volume",
    "ha_open", "ha_high", "ha_low", "ha_close", "strategy_source",
    "atr", "atr_mean_50", "atr_3_bars_ago", "range_12", "range_24",
    "volume_preceding_20", "prior_bulls", "prior_bears", "close_3", "close_6", "close_12",
)
HTF_FIELDS = ("closed_ms", "open", "close", "ema_50", "ema_50_3_ago")
ENVIRONMENTS = ("tokyo", "london", "new_york")
BLOCKED = ("schedule", "busy", "invalid_risk", "expired", "invalid_flip")
MIGRATION = """
CREATE TABLE feature_lanes (
    dataset_id TEXT PRIMARY KEY REFERENCES datasets, producer TEXT NOT NULL
);
CREATE TABLE feature_events (
    dataset_id TEXT NOT NULL REFERENCES datasets,
    event_id TEXT NOT NULL, setup_key TEXT NOT NULL, kind TEXT NOT NULL,
    event_at INTEGER NOT NULL, recorded_at INTEGER NOT NULL,
    import_id INTEGER NOT NULL REFERENCES imports, payload TEXT NOT NULL,
    PRIMARY KEY(dataset_id, event_id)
);
CREATE INDEX feature_events_setup ON feature_events(dataset_id, setup_key, event_at);
CREATE TABLE feature_setups (
    setup_id INTEGER PRIMARY KEY REFERENCES setups,
    dataset_id TEXT NOT NULL REFERENCES datasets,
    setup_key TEXT NOT NULL, profile TEXT NOT NULL, producer TEXT NOT NULL,
    status TEXT NOT NULL, payload TEXT NOT NULL,
    UNIQUE (dataset_id, setup_key)
);
CREATE TABLE feature_results (
    setup_id INTEGER PRIMARY KEY REFERENCES setups,
    net_r TEXT, payload TEXT NOT NULL
);
CREATE TABLE feature_predictions (
    setup_id INTEGER PRIMARY KEY REFERENCES setups,
    cutoff INTEGER NOT NULL, captured_at INTEGER NOT NULL, threshold INTEGER NOT NULL,
    policy TEXT NOT NULL, payload TEXT NOT NULL
);
"""


def stamp(value, name):
    if type(value) is not int or value % 1000 or not 0 < value < 32_503_680_000_000:
        raise st.Invalid(f"{name} must be a whole-second UTC epoch in milliseconds")
    return value // 1000


def real(value, name, optional=True):
    if value is None and optional:
        return None
    if type(value) not in (int, float) or abs(value) > 10**12 or not math.isfinite(value):
        raise st.Invalid(f"Invalid numeric feature {name}")
    return value


def scalar(value):
    return "" if value is None else format(Decimal(str(value)).quantize(Decimal("0.000000000001")).normalize(), "f")


def vector(value, names, name):
    if not isinstance(value, list) or len(value) != len(names):
        raise st.Invalid(f"Expected {name} vector with {len(names)} fields")
    return {k: stamp(v, k) * 1000 if k.endswith("_ms") and v is not None else real(v, k)
            for k, v in zip(names, value)}


def ratio(numerator, denominator, scale=1):
    return numerator / denominator * scale if numerator is not None and denominator and denominator > 0 else None


def delta(a, b):
    return a - b if a is not None and b is not None else None


def candle(values, side, timeframe, event_at):
    raw = vector(values, BAR_FIELDS, "bar")
    start = stamp(raw["open_ms"], "Bar open")
    end = stamp(raw["close_ms"], "Bar close")
    if end > event_at or end - start != timeframe:
        raise st.Invalid("Snapshot uses an unfinished or incompatible chart bar")
    o, h, low, c = (real(raw[k], k, False) for k in ("open", "high", "low", "close"))
    if low <= 0 or h < max(o, c) or low > min(o, c) or h < low:
        raise st.Invalid("Invalid executable OHLC range")
    height, body, atr = h - low, abs(c - o), raw["atr"]
    row = {
        "range": height, "body": body, "body_pct": ratio(body, height, 100),
        "upper_wick_pct": ratio(h - max(o, c), height, 100),
        "lower_wick_pct": ratio(min(o, c) - low, height, 100),
        "close_location": ratio(c - low, height),
        "aligned_close_location": ratio((c - low) if side == 1 else (h - c), height),
        "range_atr": ratio(height, atr), "body_atr": ratio(body, atr),
        "atr_pct": ratio(atr, c, 100), "atr_relative_50": ratio(atr, raw["atr_mean_50"]),
        "atr_change_3": delta(atr, raw["atr_3_bars_ago"]),
        "range_12_atr": ratio(raw["range_12"], atr), "range_24_atr": ratio(raw["range_24"], atr),
        "relative_volume": ratio(raw["volume"], raw["volume_preceding_20"]),
    }
    for n in (3, 6, 12):
        row[f"return_{n}_pct"] = ratio(delta(c, raw[f"close_{n}"]), raw[f"close_{n}"], 100)
    return {**raw, **row}


def previous_htf(value, event_at):
    if value is None:
        return None
    data = vector(value, HTF_FIELDS, "M30 EMA")
    observed = stamp(data["closed_ms"], "M30 close")
    if observed > event_at:
        raise st.Invalid("An unfinished M30 candle cannot be used at decision time")
    if observed % 1800:
        raise st.Invalid("M30 context is not on its completed bar grid")
    return data


def distance(value, ref, atr, risk=None, side=1):
    cash = delta(value, ref)
    return {"usd": cash, "pct": ratio(cash, ref, 100), "atr": ratio(cash, atr),
            "r": ratio(cash, risk), "aligned_usd": side * cash if cash is not None else None,
            "aligned_pct": ratio(side * cash if cash is not None else None, ref, 100),
            "aligned_atr": ratio(side * cash if cash is not None else None, atr)}


def timing(at, planned_at, schedule):
    wall = datetime.fromtimestamp(at, st.BUCHAREST)
    projected = datetime.fromtimestamp(planned_at, ZoneInfo(schedule["timezone"])) if planned_at else None
    minute = projected.hour * 60 + projected.minute if projected else None
    windows = {}
    if projected is not None:
        for name, window in schedule["windows"].items():
            if not window["enabled"] or not schedule["time_filter_enabled"]:
                continue
            def minutes(s):
                h, m = map(int, s.split(":"))
                return h * 60 + m
            start, end = minutes(window["start"]), minutes(window["end"])
            if (start <= minute < end) if start < end else (minute >= start or minute < end):
                windows[name] = (minute - start) % 1440
    sessions = {}
    for key, zone, start, end in (
        ("tokyo", "Asia/Tokyo", 9, 15), ("london", "Europe/London", 8, 17),
        ("new_york", "America/New_York", 8, 17),
    ):
        clock = datetime.fromtimestamp(at, ZoneInfo(zone))
        sessions[key] = start <= clock.hour < end
    return {"utc": st.utc(at), "bucharest": st.local(at), "weekday": wall.weekday(), "day": wall.day,
            "month": wall.month, "hour": wall.hour, "minute": wall.minute, "windows": windows,
            "market_sessions": sessions, "overlap": sum(sessions.values()) > 1}


def envelope(event, scope):
    if not isinstance(event, dict) or type(event.get("v")) is not int or event["v"] != SCHEMA_VERSION or event.get("profile") != PROFILE:
        raise st.Invalid("Unsupported feature event schema/profile")
    source = event.get("source")
    if source not in ("tradingview", "authorized", "synthetic"):
        raise st.Invalid("Unknown feature producer")
    if source == "tradingview" and (scope["estimate_mode"] != "descriptive" or scope["id"] == st.TV_DATASET):
        raise st.Conflict("TradingView feature telemetry requires its own descriptive-only dataset")
    if source == "synthetic" and scope["source_kind"] != "synthetic":
        raise st.Conflict("Synthetic events require a disposable synthetic dataset")
    if source == "authorized" and scope["source_kind"] != "attested":
        raise st.Conflict("Authorized events require a provenance-attested dataset")
    chart = scope["config"]["chart"]
    seconds = chart["interval_minutes"] * 60
    if (event.get("preset"), event.get("symbol"), event.get("seconds")) != (scope["preset_id"], chart["symbol"], seconds):
        raise st.Conflict("Feature preset, symbol or timeframe differs from the dataset")
    return source, seconds


def setup_key(symbol, seconds, side, cross_ms, confirm_ms):
    return f"u4:{symbol}:{seconds}:{side}:{cross_ms}:{confirm_ms}"


def snapshot(event, scope, at, seconds):
    side = event.get("side")
    if type(side) is not int or side not in (-1, 1):
        raise st.Invalid("Invalid trade side")
    payload_cross = candle(event.get("cross"), side, seconds, at)
    payload = candle(event.get("decision"), side, seconds, at)
    if payload["close_ms"] != at * 1000:
        raise st.Invalid("Decision time does not equal the confirmation close")
    delay = event.get("delay")
    limit = scope["config"]["inputs"]["flip_delay_bars_inclusive"][1]
    wall_delay = payload["close_ms"] - payload_cross["close_ms"]
    if (type(delay) is not int or not 0 <= delay <= limit or wall_delay < seconds * 1000 * delay
            or (delay == 0) != (wall_delay == 0)):
        raise st.Invalid("Cross/confirmation chronology disagrees with the declared flip delay")
    key = setup_key(event["symbol"], seconds, side, payload_cross["close_ms"], payload["close_ms"])
    if event.get("id") != key:
        raise st.Conflict("Setup ID does not match cross and decision identity")
    plan = vector(event.get("plan"), ("entry", "stop", "target", "quantity", "rr", "point_value",
                                         "tick", "risk_budget", "initial_capital"), "planned geometry")
    cfg = scope["config"]
    if plan["rr"] != cfg["inputs"]["reward_risk"] or plan["initial_capital"] != cfg["execution"]["initial_capital_usd"]:
        raise st.Conflict("Risk geometry differs from the registered preset")
    result = event.get("status")
    if result not in ("submitted", *BLOCKED):
        raise st.Invalid("Unknown setup status")
    if not plan["entry"] or not plan["tick"] or not plan["point_value"] or plan["risk_budget"] is None:
        raise st.Invalid("Incomplete decision-time risk configuration")
    if abs(plan["risk_budget"] - plan["initial_capital"] * cfg["inputs"]["risk_pct_of_starting_capital"] / 100) > 1e-6:
        raise st.Conflict("Risk budget differs from the preset")
    signed_risk = delta(plan["entry"], plan["stop"])
    risk = side * signed_risk if signed_risk is not None else None
    if result == "submitted":
        if not (risk and risk > 0 and plan["target"] and plan["quantity"] and plan["quantity"] > 0
                and abs(plan["target"] - (plan["entry"] + side * risk * plan["rr"])) <= plan["tick"] / 2 + 1e-7):
            raise st.Conflict("Submitted planned brackets do not reconcile to side and preset RR")
    old, crossing, flipped, prior_side, trend, f12, f24, f48 = vector(
        event.get("ut"), ("old", "crossing", "flipped", "prior_side", "trend", "f12", "f24", "f48"), "UT").values()
    ema = previous_htf(event.get("ema"), at)
    atr, entry = payload["atr"], plan["entry"]
    if ema:
        d = delta(payload["close"], ema["ema_50"])
        ema.update({
            "price_distance": distance(payload["close"], ema["ema_50"], atr, risk, side),
            "slope_3": delta(ema["ema_50"], ema["ema_50_3_ago"]),
            "candle_direction": delta(ema["close"], ema["open"]),
            "alignment": "aligned" if d is not None and side*d > 0 else "opposed" if d is not None and side*d < 0 else "flat" if d == 0 else None,
        })
    levels = vector(event.get("levels"), ("prior_day_high", "prior_day_low", "window_high", "window_low", "utc_vwap"), "levels")
    htf_missing = {
        "confirmed_cisd": "Exact chart-linked M30 overlay semantics and event export were not verified",
        "pending_cisd": "Exact chart-linked M30 overlay semantics and event export were not verified",
        "ifvg": "No matched exact IFVG source and setup-time level export",
        "dxy_xagusd": "No synchronized authorized feed in this capture",
        "usd_news": "No authorized point-in-time event calendar",
        "spread": "No verified spread model or quote record",
        "opposing_technical_level_r": "No verified opposing CISD/IFVG level",
    }
    if ema is None:
        htf_missing["m30_ema"] = "Completed M30 bar or EMA warm-up unavailable"
    net_levels = {name: {"price": price, "distance_from_entry": distance(price, entry, atr, risk, side)}
                  for name, price in levels.items()}
    plan.update({
        "distance": distance(plan["target"], entry, atr, risk, side),
        "stop_distance_usd": risk, "stop_distance_pct": ratio(risk, entry, 100),
        "target_distance_ticks": ratio(abs(plan["target"] - entry) if plan["target"] is not None else None, plan["tick"]),
        "stop_distance_ticks": ratio(risk, plan["tick"]), "stop_atr": ratio(risk, atr),
        "target_distance_usd": abs(plan["target"] - entry) if plan["target"] is not None else None,
        "planned_cash_stop": plan["quantity"] * risk * plan["point_value"] if plan["quantity"] and risk and risk > 0 else None,
        "planned_cash_target": plan["quantity"] * abs(plan["target"] - entry) * plan["point_value"]
                               if plan["quantity"] and plan["target"] is not None else None,
        "commission_usd_two_sides": 2 * cfg["execution"]["commission_usd_per_contract_per_side"] * plan["quantity"]
                                    if plan["quantity"] else None,
        "spread_usd": None, "slippage_ticks": cfg["execution"]["slippage_ticks"], "currency": cfg["execution"]["currency"],
    })
    projected = stamp(event["projected_ms"], "Scheduled next open") if event.get("projected_ms") is not None else None
    if projected is not None and projected < at:
        raise st.Invalid("The projected next open precedes the decision")
    context = timing(at, projected, cfg["inputs"]["schedule"])
    window = "+".join(context["windows"]) or "outside"
    volume_type = event.get("volume_type")
    if volume_type not in ("tick", "base", "quote", "n/a"):
        raise st.Invalid("Unrecognized volume type")
    if volume_type == "n/a":
        for bar in (payload_cross, payload):
            bar["relative_volume"] = None
    return {
        "id": key, "status": result, "side": side, "delay": delay, "volume_type": volume_type,
        "cross": payload_cross, "decision": payload, "plan": plan, "timing": context,
        "window": window, "levels": net_levels, "ema": ema, "missing": htf_missing,
        "ut": {"old": old, "at_cross": crossing, "flipped": flipped, "prior_direction": prior_side,
               "prior_trend_bars": trend, "trailing_flips": [f12, f24, f48],
               "signed_cross_move": distance(payload["close"], payload_cross["close"], atr, risk, side),
               "confirmation_from_old": distance(payload["close"], old, atr, risk, side),
               "confirmation_from_flipped": distance(payload["close"], flipped, atr, risk, side)},
    }


def bins(data):
    atr, delay = data["decision"]["atr_pct"], data["delay"]
    base = st.context_bucket(data["window"], scalar(atr) if atr is not None else None, delay)
    loc, risk, ema = (data["decision"]["aligned_close_location"], data["plan"]["stop_atr"], data["ema"])
    dist = ema["price_distance"]["aligned_atr"] if ema else None
    return {
        "base": base,
        "candle": None if loc is None else "low" if loc < 1 / 3 else "mid" if loc < 2 / 3 else "high",
        "stop": None if risk is None or risk <= 0 else "under1" if risk < 1 else "1to2" if risk < 2 else "2plus",
        "ema": None if dist is None else "opposed" if dist < 0 else "near" if dist < 1 else "aligned1plus",
    }


def facts_before(conn, scope, cutoff, precision, freeze_time, from_time=0):
    if scope["estimate_mode"] == "descriptive":
        return []
    seconds = scope["config"]["chart"]["interval_minutes"] * 60
    live = scope["estimate_mode"] == "live"
    cutoff = min(cutoff, freeze_time) if live else cutoff
    # A decision is stamped at the end of its chart bar. With bar-only
    # outcome evidence, exclude the entire bar that ended at that decision.
    decision_bar = (cutoff - 1) // seconds
    rows = conn.execute("""
        SELECT s.side,fs.payload,fs.producer,o.reason,o.net_usd,fr.net_r
        FROM outcomes o JOIN setups s ON s.id=o.setup_id
        JOIN feature_setups fs ON fs.setup_id=s.id JOIN feature_results fr ON fr.setup_id=s.id
        WHERE s.dataset_id=? AND fs.profile=? AND fs.producer!='tradingview' AND s.activation_at>=?
        AND o.close_at<? AND o.available_at<? AND (?=0 OR o.recorded_at<?)
        AND ((s.precision='second' AND ?='second')
             OR (o.close_at/? < ? AND o.available_at/? < ? AND (?=0 OR o.recorded_at/? < ?)))
        ORDER BY o.close_at,s.id
    """, (scope["id"], PROFILE, from_time, cutoff, cutoff, live, cutoff, precision, seconds, decision_bar,
          seconds, decision_bar, live, seconds, decision_bar)).fetchall()
    return [{**dict(row), "bins": bins(json.loads(row["payload"]))} for row in rows]


def compare_cohorts(rows, side, context, minimum, refine=None):
    sided = [row for row in rows if row["side"] == side]
    relevant = [row for row in sided if context["base"] and row["bins"]["base"] == context["base"]]
    groups = [("context", relevant), (side, sided), ("pooled", rows)]
    if refine:
        groups.insert(0, (refine, [r for r in relevant if context[refine] is not None
                                  and r["bins"][refine] == context[refine]]))
    def describe(sample):
        targets = sum(row["reason"] == "TP" for row in sample)
        target_n = sum(row["reason"] in ("TP", "SL") for row in sample)
        net = [Decimal(row["net_usd"]) for row in sample if row["net_usd"] is not None]
        risks = [Decimal(row["net_r"]) for row in sample if row["net_r"] is not None]
        return {
            "target": (targets, target_n), "net": (sum(n > 0 for n in net), len(net)),
            "net_r": (str(sum(risks, Decimal(0))/len(risks)) if risks else None, len(risks)),
            "closed": len(sample), "other": sum(r["reason"] == "OTHER" for r in sample),
            "unknown_or_ambiguous": sum(r["reason"] == "UNKNOWN" for r in sample),
        }
    prepared = [(label, describe(group)) for label, group in groups]
    result = {"threshold": minimum, "bins": context, "metrics": {}, "single_feature_comparisons": {}}
    for metric in ("target", "net", "net_r"):
        chosen, info = next(((label, info) for label, info in prepared if info[metric][1] >= minimum),
                            ("insufficient", prepared[-1][1]))
        value, n = info[metric]
        result["metrics"][metric] = {
            "scope": chosen, "value": value, "n": n, "closed": info["closed"],
            "other": info["other"], "unknown_or_ambiguous": info["unknown_or_ambiguous"],
            "fallback_counts": {label: item[metric][1] for label, item in prepared},
            "interval": st.wilson(value, n) if n and metric != "net_r" else None,
        }
    for field in ("candle", "stop", "ema"):
        if context[field] is not None:
            result["single_feature_comparisons"][field] = describe(
                [row for row in relevant if row["bins"][field] == context[field]])
    return result


def freeze(conn, scope, setup_id, now):
    row = conn.execute("""
        SELECT s.*,fs.payload,fs.producer FROM setups s JOIN feature_setups fs ON fs.setup_id=s.id
        WHERE s.id=?
    """, (setup_id,)).fetchone()
    cutoff = row["activation_at"]
    data = json.loads(row["payload"])
    if row["producer"] == "tradingview" or scope["estimate_mode"] == "descriptive":
        report = {"unavailable": "This provenance lane is descriptive only. No eligible prediction history."}
    elif data["status"] != "submitted":
        report = {"unavailable": "The strategy did not submit this setup."}
    else:
        report = estimate(conn, scope, row["side"], data, cutoff, row["precision"], now)
    conn.execute("INSERT INTO feature_predictions VALUES (?,?,?,?,?,?)",
                 (setup_id, cutoff, now, scope["min_sample"], "feature-cohorts-v1", st.canonical(report)))


def estimate(conn, scope, side, data, cutoff, precision, receipt):
    observations = facts_before(conn, scope, cutoff, precision, receipt)
    report = compare_cohorts(observations, side, bins(data), scope["min_sample"])
    run = longest = unknown = 0
    for observation in observations:
        net = observation["net_usd"]
        unknown += net is None
        run = run + 1 if net is not None and Decimal(net) < 0 else 0
        longest = max(longest, run)
    report["negative_net_streak"] = {"current": run, "max": longest, "missing_net": unknown}
    return report


def log_capture(body):
    """Paste a single UT4 line, JSONL, or the native Pine Logs CSV."""
    if body.lstrip().startswith(("{", "UT4|")):
        messages = [line.strip() for line in body.splitlines() if line.strip()]
    else:
        reader = csv.reader(io.StringIO(body.removeprefix("\ufeff"), newline=""), strict=True)
        try:
            messages = [cell[cell.index("UT4|"):] for row in reader for cell in row if "UT4|" in cell]
        except csv.Error as exc:
            raise st.Invalid("Invalid Pine Logs CSV. Re-export it from TradingView.") from exc
    events = []
    for message in messages:
        try:
            value = json.loads(message.removeprefix("UT4|"), parse_constant=lambda x: None)
        except (ValueError, RecursionError):
            value = None
        events.append(value)
    if not events:
        raise st.Invalid("No UT4 feature records found")
    coverage = [row for row in events if isinstance(row, dict) and row.get("kind") == "coverage"]
    if coverage:
        if len(coverage) != 1 or coverage[0].get("count") != len(events) - 1:
            raise st.Invalid("Coverage count differs from the export. Check the Pine Logs range and cap.")
        note = coverage[0]
        start, end = stamp(note.get("start"), "Coverage start"), stamp(note.get("end"), "Coverage end")
        if not stamp(note.get("chart_left"), "Loaded chart start") <= start < end <= stamp(note.get("sealed_at"), "Coverage seal"):
            raise st.Invalid("The chart does not cover the claimed capture window")
        for event in events:
            if event is not note and (not isinstance(event, dict) or not start <= stamp(event.get("at"), "Event time") < end):
                raise st.Invalid("Feature row falls outside the sealed capture window")
    return ([event for event in events if not isinstance(event, dict) or event.get("kind") != "coverage"],
            coverage[0] if coverage else None)


def log_records(body):
    return log_capture(body)[0]


def close_path(conn, scope, setup_id, close_at):
    """Receipt-time closed equity path for the audited realized trade."""
    rows = conn.execute("""
        SELECT s.id,f.fill_at,o.close_at,o.net_usd FROM outcomes o JOIN setups s ON s.id=o.setup_id
        JOIN fills f ON f.setup_id=s.id
        WHERE s.dataset_id=? AND (o.close_at<? OR (o.close_at=? AND s.id<=?))
        ORDER BY o.close_at,s.id
    """, (scope["id"], close_at, close_at, setup_id)).fetchall()
    cap = Decimal(str(scope["config"]["execution"]["initial_capital_usd"]))
    equity = peak = cap
    largest, current, longest, unknown = Decimal(0), 0, 0, 0
    by_day = Counter()
    before = 0
    trade_day = None
    for row in rows:
        day = datetime.fromtimestamp(row["fill_at"], st.BUCHAREST).date()
        if row["id"] == setup_id:
            before, trade_day = current, day
        if row["net_usd"] is None:
            current = 0
            unknown += 1
            continue
        pnl = Decimal(row["net_usd"])
        equity += pnl
        peak = max(peak, equity)
        largest = max(largest, peak-equity)
        current = current + 1 if pnl < 0 else 0
        longest = max(longest, current)
        if pnl < 0:
            by_day[day] += 1
    return {"pre_trade_negative_run": before, "post_trade_negative_run": current,
            "max_run_through_exit": longest, "unknown_net_count": unknown,
            "close_equity_usd": str(equity), "close_drawdown_usd": str(peak-equity),
            "max_close_drawdown_usd": str(largest), "entry_day_losses_through_exit": by_day[trade_day]}
