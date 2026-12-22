"""Local Phase 4 synthetic fixture, explicit import, and chronological cohort audit."""
import argparse
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from local_analyzer import features as ft, ingest, store as st
from report import utc_timestamp
from verify_replay import compare, load

UTC = timezone.utc
D = Decimal


def ms(dt):
    return int(dt.timestamp()) * 1000


def bar(at, price=2000, zero_range=False):
    p = price
    high, low = (p, p) if zero_range else (p + 2, p - 4)
    return [at-300_000, at, p if zero_range else p-1, high, low, p, 500, p-1, p+2,
            p-4, p-.5, p-.5, 3.6, 3, 3.3, 18, 30, 400, 2, 0, p-4, p-7, p-12]


def setup_record(scope, at, side=1, delay=1, *, source="synthetic", status="submitted"):
    at = ms(at) if isinstance(at, datetime) else at
    cross = at - delay * 300_000
    price, stop = 2000, 2000 - side * 10
    rr = scope["config"]["inputs"]["reward_risk"]
    return {
        "v": 1, "profile": ft.PROFILE, "source": source, "kind": "setup",
        "preset": scope["preset_id"], "symbol": "OANDA:XAUUSD", "seconds": 300, "side": side,
        "id": ft.setup_key("OANDA:XAUUSD", 300, side, cross, at), "at": at, "status": status,
        "cross": bar(cross, 2000 - delay * side), "decision": bar(at), "delay": delay,
        "ema": [at - at % 1_800_000 - 1_800_000, 1994, 1999, 1993, 1990],
        "volume_type": "tick", "projected_ms": at,
        "ut": [1997, 1998, stop + side*.001, -side, 8, 2, 4, 9],
        "levels": [2010, 1950, 2012, 1980, 1995],
        "plan": [price, stop, price+side*rr*10, 10, rr, 1, .001, 100, 10000],
    }


def execution(setup, fill_at, close_at, outcome="TP", index=0, **overrides):
    basic = {key: setup[key] for key in ("v", "profile", "source", "preset", "symbol", "seconds", "side", "id")}
    entry, stop, target, qty = setup["plan"][:4]
    price = target if outcome == "TP" else stop if outcome == "SL" else entry + setup["side"]
    gross = (price - entry) * setup["side"] * qty
    fill = {**basic, "kind": "fill", "at": fill_at, "trade": index, "price": entry,
            "qty": qty, "stop": stop, "target": target, "risk_usd": abs(entry-stop)*qty}
    close = {**basic, "kind": "close", "at": close_at, "trade": index, "available": close_at+60_000,
             "price": price, "qty": qty, "outcome": outcome, "reason": "Synthetic ordered exit",
             "net": gross-.30, "gross": gross, "commission": .30, "mfe": 150, "mae": -80,
             "order_verified": True, **overrides}
    return fill, close


def seed(conn):
    if conn.execute("SELECT 1 FROM datasets WHERE source_kind!='synthetic' LIMIT 1").fetchone():
        raise st.Invalid("Feature demo requires a disposable database without real datasets")
    scope = st.register_dataset(conn, "demo-feature-v1", st.FROZEN, "Synthetic feature ledger · 1.5R", "synthetic",
                                "replay", "feature-demo-v1", "Deterministic generated fixtures", "Synthetic only",
                                "reconstructed")
    base = [(2021, 45), (2023, 18), (2025, 18)]
    events, index = [], 0
    for year, count in base:
        for i in range(count):
            at = datetime(year, 6, 1, 2, 15, tzinfo=UTC) + timedelta(days=i)
            setup = setup_record(scope, at, 1 if i % 8 else -1, 1 if i % 9 else 4)
            outcome = "TP" if i % 3 == 1 else "OTHER" if i % 9 == 0 else "SL"
            events.extend([setup, *execution(setup, ms(at), ms(at)+600_000, outcome, index)])
            index += 1
    events.append(setup_record(scope, datetime(2026, 8, 1, 2, 15, tzinfo=UTC)))
    text = "\n".join(st.canonical(row) for row in events)
    batch = ingest.preview_features(conn, scope, text, True)
    ingest.apply_import(conn, batch)
    summary = dict(conn.execute("SELECT status,COUNT(*) FROM import_rows WHERE import_id=? AND stage='apply' GROUP BY status",
                                (batch,)))
    if summary.keys() - {"imported", "linked", "closed", "duplicate"}:
        raise st.Invalid(f"Synthetic fixture failed: {summary}")
    return summary


def auc(terms):
    ordered = sorted(terms, key=lambda x: x[0])
    positives = sum(label for _, label in ordered)
    negatives = len(ordered) - positives
    if not positives or not negatives:
        return None
    # Mann-Whitney statistic with average ranks for tied empirical likelihoods.
    before, statistic = 0, 0.0
    groups = defaultdict(list)
    for score, target in ordered:
        groups[score].append(target)
    for targets in groups.values():
        hits = sum(targets)
        misses = len(targets)-hits
        statistic += hits*(before+.5*misses)
        before += misses
    return statistic/(positives*negatives)


def score_report(terms):
    counts = defaultdict(list)
    for probability, label in terms:
        counts[min(4, math.floor(probability*5))].append((probability, label))
    n = len(terms)
    return {
        "n": n, "brier": sum((p-y)**2 for p, y in terms)/n if n else None, "auc": auc(terms),
        "reliability": [{"range": [i/5, (i+1)/5], "n": len(rows),
                         "estimate": sum(p for p, _ in rows)/len(rows),
                         "actual": sum(y for _, y in rows)/len(rows),
                         "wilson": st.wilson(sum(y for _, y in rows), len(rows))}
                        for i, rows in sorted(counts.items())],
    }


def evaluate(conn, scope):
    if scope["estimate_mode"] == "descriptive" or scope["source_kind"] not in ("attested", "synthetic"):
        raise st.Invalid("Evaluation requires a separately authorized or synthetic history; TradingView is excluded")
    if scope["environment"] == "live":
        raise st.Invalid("Historical evaluation requires a reconstructed evidence lane")
    producer = conn.execute("SELECT producer FROM feature_lanes WHERE dataset_id=?", (scope["id"],)).fetchone()
    if producer is None or producer["producer"] == "tradingview":
        raise st.Invalid("No eligible feature history for evaluation")
    train, validation, test, end = [int(datetime(y, 1, 1, tzinfo=UTC).timestamp()) for y in (2016, 2023, 2025, 2027)]
    results = {}
    for split, first, last in (("validation_walk_forward", validation, test), ("test_frozen_2025", test, end)):
        prepared = conn.execute("""
            SELECT s.activation_at,s.side,s.precision,fs.payload,o.reason,o.net_usd,o.close_at,fr.net_r
            FROM feature_setups fs JOIN setups s ON s.id=fs.setup_id
            JOIN outcomes o ON o.setup_id=s.id JOIN feature_results fr ON fr.setup_id=s.id
            WHERE s.dataset_id=? AND s.activation_at>=? AND s.activation_at<? AND o.available_at<?
            ORDER BY s.activation_at,s.id
        """, (scope["id"], first, last, last)).fetchall()
        scores = defaultdict(list)
        threshold = scope["min_sample"]
        # The frozen test uses only observations known before 2025. Validation walks
        # forward. The denominator uses only the declared historical dataset.
        for row in prepared:
            at = row["activation_at"] if first == validation else test
            facts = ft.facts_before(conn, scope, at, row["precision"], st.now(), from_time=train)
            full = ft.bins(json.loads(row["payload"]))
            no_ctx = dict.fromkeys(full)
            side = row["side"]
            arms = (("fixed_context", full, side, None), ("side_then_pooled", no_ctx, side, None),
                    ("pooled", no_ctx, None, None), ("context_plus_candle", full, side, "candle"),
                    ("context_plus_stop", full, side, "stop"), ("context_plus_ema", full, side, "ema"))
            for name, context, direction, refine in arms:
                estimate = ft.compare_cohorts(facts, direction, context, threshold, refine)["metrics"]
                for metric in ("target", "net"):
                    item = estimate[metric]
                    y = row["reason"] == "TP" if row["reason"] in ("TP", "SL") else None
                    if metric == "net":
                        y = D(row["net_usd"]) > 0 if row["net_usd"] is not None else None
                    if y is not None and item["scope"] != "insufficient":
                        scores[name, metric].append((item["value"]/item["n"], int(y)))
        net_pnl = [D(row["net_usd"]) for row in sorted(prepared, key=lambda r: r["close_at"]) if row["net_usd"] is not None]
        pnl = peak = drawdown = D(0)
        for amount in net_pnl:
            pnl += amount
            peak = max(peak, pnl)
            drawdown = max(drawdown, peak-pnl)
        gain = sum((x for x in net_pnl if x > 0), D(0))
        loss = sum((-x for x in net_pnl if x < 0), D(0))
        results[split] = {
            "eligible_verified_closes": len(prepared),
            "rates": {f"{arm}/{metric}": score_report(scores[arm, metric])
                      for arm in ("fixed_context", "side_then_pooled", "pooled", "context_plus_candle",
                                  "context_plus_stop", "context_plus_ema") for metric in ("target", "net")},
            "whole_sample_after_costs": {"net_usd": str(pnl), "net_count": len(net_pnl),
                "mean_net_usd": str(pnl/len(net_pnl)) if net_pnl else None,
                "profit_factor": str(gain/loss) if loss else None, "close_drawdown_usd": str(drawdown)},
        }
    return {"dataset": scope["id"], "producer": producer["producer"], "threshold": scope["min_sample"],
            "windows_utc": ["2016–2022 training seed", "2023–2024 validation", "2025–2026 frozen test"],
            "policy": "fixed feature-cohorts-v1, no fitting; no orders selected by scores", "split_results": results}


def reconcile(capture, enabled, disabled, reference=None):
    events, coverage = ft.log_capture(capture.read_text(encoding="utf-8-sig"))
    pairs = load(enabled)
    compare(pairs, load(disabled))
    zone = ZoneInfo("Europe/Bucharest")
    matched, raw_links = Counter(), set()
    setups = {item["id"] for item in events if item["kind"] == "setup" and item["status"] == "submitted"}
    for item in events:
        kind = item["kind"]
        if kind not in ("fill", "close"):
            continue
        index = item["trade"]
        if not 0 <= index < len(pairs) or (index, kind) in raw_links:
            raise st.Invalid(f"Invalid or duplicate native {kind} index {index}")
        raw_links.add((index, kind))
        fill = pairs[index][1 if kind == "fill" else 2]
        if fill is None:
            raise st.Invalid(f"Native trade {index+1} is missing the reported {kind}")
        side = "long" if item["side"] == 1 else "short"
        mismatch = (int(utc_timestamp(fill[1], zone).timestamp()) // 60 != item["at"] // 60_000
                    or D(fill[3]) != D(str(item["price"])) or D(fill[4]) != D(str(item["qty"]))
                    or not fill[0].lower().endswith(side))
        if kind == "close":
            mismatch |= (item["reason"] != "Other native exit" and fill[2] != item["reason"])
            if item.get("net") is not None:
                mismatch |= abs(D(fill[5]) - D(str(item["net"]))) > D("0.00501")
            mismatch |= abs(D(fill[6]) - D(str(item["commission"]))) > D("0.00501")
        if mismatch:
            raise st.Invalid(f"Trade Tester differs from log on trade {index+1} {kind}")
        matched[kind] += 1
        if item["id"] not in setups:
            matched["outside_setup_window"] += 1
    expected = None
    if coverage:
        expected = {(index, kind) for index, (_, entry, exit_) in enumerate(pairs)
                    for kind, leg in (("fill", entry), ("close", exit_))
                    if leg and coverage["start"] <= int(utc_timestamp(leg[1], zone).timestamp())*1000 < coverage["end"]}
        if expected != raw_links:
            raise st.Invalid(f"Sealed window fill/close coverage differs by {len(expected ^ raw_links)} records")
    reference_evidence = None
    if reference:
        baseline = load(reference)
        if len(pairs) != len(baseline) or any(row[1][:5] != other[1][:5] for row, other in zip(pairs, baseline)):
            raise st.Invalid("Frozen reference entry fills differ")
        reference_closed = [i for i, row in enumerate(baseline) if row[2] is not None]
        if any(baseline[i] != pairs[i] for i in reference_closed):
            raise st.Invalid("A closed frozen-reference trade differs")
        reference_evidence = {"same_entries": len(pairs), "same_reference_closes": len(reference_closed),
                              "open_in_reference": len(pairs) - len(reference_closed)}
    return {"capture": capture.name, "seal": coverage, "event_counts": dict(Counter(e["kind"] for e in events)),
            "matched_log_legs": dict(matched), "enabled_disabled_equivalent_entries": len(pairs),
            "full_native_window_coverage": expected is not None, "reference": reference_evidence}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("demo")
    evaluate_args = actions.add_parser("evaluate")
    evaluate_args.add_argument("dataset")
    ingest_args = actions.add_parser("import")
    ingest_args.add_argument("dataset")
    ingest_args.add_argument("capture", type=Path)
    ingest_args.add_argument("--apply", action="store_true")
    audit = actions.add_parser("reconcile")
    audit.add_argument("capture", type=Path)
    audit.add_argument("enabled", type=Path)
    audit.add_argument("disabled", type=Path)
    audit.add_argument("--reference", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "reconcile":
            print(json.dumps(reconcile(args.capture, args.enabled, args.disabled, args.reference), indent=2))
            return
        if args.db is None:
            parser.error("--db is required for this action")
        st.initialize(args.db)
        with st.connect(args.db) as conn, st.write(conn):
            if args.action == "demo":
                result = seed(conn)
            elif args.action == "evaluate":
                result = evaluate(conn, st.dataset(conn, args.dataset))
            else:
                scope = st.dataset(conn, args.dataset)
                batch = ingest.preview_features(conn, scope, args.capture.read_text(encoding="utf-8-sig"), True)
                if args.apply:
                    ingest.apply_import(conn, batch)
                stage = "apply" if args.apply else "preview"
                result = {"batch": batch, "stage": stage, "counts": dict(conn.execute(
                    "SELECT status,COUNT(*) FROM import_rows WHERE import_id=? AND stage=? GROUP BY status", (batch, stage)))}
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (ValueError, OSError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
