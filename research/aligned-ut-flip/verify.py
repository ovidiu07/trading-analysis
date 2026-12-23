"""Audit DTAUF v1.0 Pine exports without dependencies.

Usage:
    python3 research/aligned-ut-flip/verify.py --logs pine-logs.csv --ohlc chart.csv --month 2026-11
    python3 research/aligned-ut-flip/verify.py --logs research/aligned-ut-flip/sample-logs.jsonl

OHLC CSV must be regular M5 with time,open,high,low,close and warm-up before the
audit month. This verifier is independent of TradingView's broker emulator.
"""
import argparse
import collections
import csv
import datetime as dt
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Bucharest")
UTC = dt.timezone.utc
BAR = dt.timedelta(minutes=5)


def close_enough(a, b):
    return math.isclose(a, b, rel_tol=0, abs_tol=1e-6)


def session(t, narrow=False):
    m = t.hour * 60 + t.minute
    return t.weekday() < 5 and (600 <= m < 780 or 990 <= m < 1170 if narrow else 600 <= m < 1170)


def geom(dist, atr):
    return ("stop_too_small" if dist < 4 else "stop_too_large" if dist > 25
            else "stop_atr_cap" if dist > 3 * atr else "none")


def open_valid(entry, sl, planned_tp, side):
    return side * (entry - sl) > 0 and side * (planned_tp - entry) > 0


def load_logs(path):
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    with path.open(newline="") as f:
        return [json.loads(row["Message"]) for row in csv.DictReader(f)]


def load_ohlc(path):
    with path.open(newline="") as f:
        return [(dt.datetime.fromisoformat(r["time"]).astimezone(TZ),
                 *(float(r[k]) for k in ("open", "high", "low", "close")))
                for r in csv.DictReader(f)]


def flips(rows, use_ha=True, key=3, period=14):
    """Wilder ATR and UT recurrence, only observations through each closed bar."""
    seed, atr, prev_close, prev_src, trail, state = [], None, None, None, None, 0
    for t, o, h, l, c in rows:
        true_range = h - l if prev_close is None else max(h-l, abs(h-prev_close), abs(l-prev_close))
        prev_close = c
        src = (o+h+l+c)/4 if use_ha else c
        if atr is None:
            seed.append(true_range)
            if len(seed) < period:
                prev_src = src
                continue
            atr = sum(seed) / period
        else:
            atr = (atr * (period-1) + true_range) / period
        prev = trail if trail is not None else 0
        loss = key * atr
        if src > prev and prev_src is not None and prev_src > prev:
            trail = max(prev, src-loss)
        elif src < prev and prev_src is not None and prev_src < prev:
            trail = min(prev, src+loss)
        else:
            trail = src-loss if src > prev else src+loss
        side = 1 if src > trail else -1 if src < trail else 0
        if state and side and side != state:
            yield t, side, trail
        if side:
            state = side
        prev_src = src


def simulate(rows, side, entry, sl, rr):
    """Known-open gaps, stop-first collision, and cutoff. No native order calls."""
    risk = abs(entry-sl)
    target = entry + side*rr*risk
    cutoff = rows[0][0].replace(hour=19, minute=30, second=0, microsecond=0)
    for t, o, h, l, c in rows:
        if t >= cutoff:
            return t, o, "time", False
        if side*(o-sl) <= 0:
            return t, o, "sl", False
        if side*(o-target) >= 0:
            return t, o, "tp", False
        stop_hit = l <= sl if side == 1 else h >= sl
        target_hit = h >= target if side == 1 else l <= target
        if stop_hit or target_hit:
            return t+BAR, sl if stop_hit else target, "sl" if stop_hit else "tp", stop_hit and target_hit
        if t+BAR >= cutoff:
            return t+BAR, c, "time", False
    return None


def fixtures():
    strategy = (Path(__file__).resolve().parents[2] /
                "backend/src/main/resources/pine/strategies/DT-Aligned-UT-Flip.pine").read_text()
    security_calls = [line for line in strategy.splitlines() if "= request.security(" in line]
    assert len(security_calls) == 2 and all("lookahead=barmerge.lookahead_off" in line for line in security_calls)
    assert 'time_close == time_close("15") and rawEnd15 == time_close' in strategy
    assert 'time_close == time_close("30") and rawEnd30 == time_close' in strategy
    assert "float src = useHA ? ohlc4 : close" in strategy
    assert "process_orders_on_close=false" in strategy
    assert "calc_on_every_tick=false" in strategy
    assert "not fillPass" in strategy
    assert "float utKey = input.float(3.0" in strategy
    assert "int utATR = input.int(14" in strategy
    assert "float rr = input.float(1.5" in strategy
    assert "string canonicalSymbol = ticker.standard(syminfo.tickerid)" in strategy
    assert geom(3.99, 4) == "stop_too_small"
    assert geom(25.01, 10) == "stop_too_large"
    assert geom(12.01, 4) == "stop_atr_cap"
    assert geom(4, 4) == geom(25, 10) == geom(12, 4) == "none"
    for side in (1, -1):
        sl, tp = 100-side*5, 100+side*7.5
        assert open_valid(100, sl, tp, side)
        assert not open_valid(sl, sl, tp, side) and not open_valid(tp, sl, tp, side)
        t = dt.datetime(2026, 12, 2, 10, 5, tzinfo=TZ)
        assert simulate([(t, 100, 110, 90, 100)], side, 100, sl, 1.5) == (t+BAR, sl, "sl", True)
        t = t.replace(hour=19, minute=25)
        assert simulate([(t, 100, 101, 99, 100.5)], side, 100, sl, 1.5) == (t+BAR, 100.5, "time", False)
    for month in (1, 7):
        t = dt.datetime(2026, month, 5 if month == 1 else 6, 10, tzinfo=TZ)
        assert t.utcoffset() == dt.timedelta(hours=2 if month == 1 else 3)
        assert session(t) and not session(t-BAR)
        assert not session(t.replace(hour=19, minute=30))
        assert not session(t.replace(hour=13), narrow=True)
        assert session(t.replace(hour=16, minute=30), narrow=True)
    print("Synthetic geometry, gap cancellation, both-side SL-first, time exit, DST/window fixtures: PASS")


def audit(rows, candles=None, month=None):
    candidates = [r for r in rows if r["event"] == "candidate"]
    outcomes = [r for r in rows if r["event"] == "outcome"]
    cs, os = ({r["candidate_id"]: r for r in rs} for rs in (candidates, outcomes))
    assert len(cs) == len(candidates) and len(os) == len(outcomes), "Duplicate event IDs"
    assert set(os) <= set(cs), "Orphan outcomes; check export/date filter"
    missing = set(cs)-set(os)
    if missing:
        print(f"Unresolved candidate IDs (right censoring or incomplete export): {len(missing)}")
    assert all(r["taken"] in (True, False) for r in outcomes)
    assert all(r["version"] == "DTAUF-v1.0" for r in rows)
    # Strictly separate feature-time fields and labels.
    for c in candidates:
        assert not {"gross_R", "net_R_018", "entry_price", "exit_price"} & c.keys()
        assert c["signal_time_unix"] - c["signal_bar_open_unix"] == 300000
        assert c["spread_proxy_note"] == "not_available_in_pine"
        assert abs(c["signal_high"]-c["signal_low"]-c["signal_range"]) < 1e-6
    taken = [o for o in outcomes if o["taken"]]
    days = collections.Counter()
    for o in taken:
        c = cs[o["candidate_id"]]
        t = dt.datetime.fromisoformat(o["entry_time"]).astimezone(TZ)
        assert o["entry_time_unix"] == c["signal_time_unix"]
        assert o["entry_time_unix"] == c["signal_bar_open_unix"] + 300000
        assert session(t, c["session_mode"] == "Narrow")
        assert geom(o["stop_distance_usd"], c["atr14_5m"]) == "none"
        side = 1 if c["direction"] == "long" else -1
        assert open_valid(o["entry_price"], o["sl_price"], c["tp_price_planned"], side)
        assert close_enough(o["qty"] * o["stop_distance_usd"], c["risk_usd"])
        for cost, k in ((0.18, "018"), (0.48, "048")):
            assert close_enough(o[f"net_R_{k}"], o["gross_R"]-cost/o["stop_distance_usd"])
        assert not o["ambiguous_exit"] or o["exit_reason"] == "sl"
        days[t.date()] += 1
    assert max(days.values(), default=0) <= 1
    print(f"JSON rows={len(rows)}, candidates={len(cs)}, outcomes={len(os)}, taken={len(taken)}, rejected={len(outcomes)-len(taken)}")
    print("Reject reasons:", dict(collections.Counter(o["reject_reason"] for o in outcomes)))
    print("Valid hypothetical controls:", sum(o["hypo_gross_R"] is not None for o in outcomes))
    print("Gross/net018/net048:", *(round(sum(o[k] for o in taken), 8) for k in ("gross_R", "net_R_018", "net_R_048")))
    if candles and month:
        expected = {(int((t+BAR).timestamp()*1000), "long" if d == 1 else "short"): v
                    for t,d,v in flips(candles) if session(t) and t.strftime("%Y-%m") == month}
        logged = {(c["signal_time_unix"],c["direction"]):c for c in candidates
                  if c["signal_time_iso_bucharest"].startswith(month)}
        assert expected.keys() == logged.keys(), (expected.keys()-logged.keys(), logged.keys()-expected.keys())
        for k, v in expected.items():
            assert close_enough(v, logged[k]["ut_line"]), (k,v,logged[k]["ut_line"])
        # Prefix reruns compare earlier flips unchanged as later candles are appended.
        midpoint = len(candles)//2
        prefix = list(flips(candles[:midpoint]))
        assert prefix == [f for f in flips(candles) if f[0] <= candles[midpoint-1][0]]
        index = {int(t.timestamp()*1000): i for i,(t,*_) in enumerate(candles)}
        audited = 0
        for c in logged.values():
            o = os[c["candidate_id"]]
            direction = 1 if c["direction"] == "long" else -1
            if o["taken"] or o["hypo_gross_R"] is not None:
                i = index[c["signal_time_unix"]]
                entry = candles[i][1]
                assert close_enough(entry, o["entry_price"] if o["taken"] else o["hypo_entry_price"])
                actual = simulate(candles[i:], direction, entry, c["sl_price"], c["rr_planned"])
                assert actual is not None
                et, ep, why, ambiguous = actual
                assert close_enough(ep, o["exit_price"] if o["taken"] else o["hypo_exit_price"])
                assert et == dt.datetime.fromisoformat(o["exit_time"] if o["taken"] else o["hypo_exit_time"])
                assert why == (o["exit_reason"] if o["taken"] else o["hypo_exit_reason"])
                assert ambiguous == o["ambiguous_exit"]
                audited += 1
        print(f"{month}: {len(logged)} logged flips = {len(expected)} independent UT flips; {audited} executable taken/control outcomes match OHLC. Prefix invariance: PASS")
    return candidates, outcomes


def compare_replay(normal, replay):
    """Compare immutable event keys and decisions in overlapping loaded history."""
    def partition(rows):
        return {r["candidate_id"]: r for r in rows if r["event"] == "candidate"}
    a, b = partition(normal), partition(replay)
    first = max(min(c["signal_time_unix"] for c in r.values()) for r in (a, b))
    last = min(max(c["signal_time_unix"] for c in r.values()) for r in (a, b))
    overlap = [{k for k,c in r.items() if first <= c["signal_time_unix"] <= last} for r in (a,b)]
    assert overlap[0] == overlap[1], "Different UT signal IDs within overlapping history"
    a, b = [{(r["candidate_id"],r["event"]): r for r in run} for run in (normal,replay)]
    differences = collections.Counter()
    for k in a.keys() & b.keys():
        x,y = a[k],b[k]
        for field in x:
            v,w=x[field],y[field]
            if isinstance(v,(int,float)) and not isinstance(v,bool) and isinstance(w,(int,float)):
                differs=not math.isclose(v,w,rel_tol=0,abs_tol=1e-5)
            else:
                differs=v!=w
            if differs:
                assert k[1] == "candidate", (k,field,v,w)
                assert field not in {"taken","reject_reason","direction","signal_time_unix","structure_15m","sl_price","tp_price_planned"}, (k,field,v,w)
                differences[field] += 1
    print(f"Replay: {len(overlap[0])} common candidates; all matching decisions and outcomes equal within tolerance; warm-up feature differences: {dict(differences)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--logs", type=Path)
    parser.add_argument("--ohlc", type=Path)
    parser.add_argument("--month")
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    fixtures()
    if args.logs:
        normal = load_logs(args.logs)
        audit(normal, load_ohlc(args.ohlc) if args.ohlc else None, args.month)
        if args.replay:
            compare_replay(normal, load_logs(args.replay))
