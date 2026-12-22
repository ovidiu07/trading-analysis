"""Compare complete Strategy Tester fill lists and audit chart-local dashboard values."""
import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

from report import amount, digest, utc_timestamp

FILL_COLUMNS = ("Type", "Date and time", "Signal", "Price USD", "Size (qty)")
REALIZED_COLUMNS = ("Net PnL USD", "Commission USD", "Cumulative PnL USD")


def pair_rows(rows):
    pairs = defaultdict(dict)
    for row in rows:
        number = int(row["Trade number"])
        leg, side = row["Type"].lower().split()
        if leg not in ("entry", "exit") or side not in ("long", "short") or leg in pairs[number]:
            raise ValueError(f"Invalid or duplicate leg for trade {number}")
        pairs[number][leg] = row
    if sorted(pairs) != list(range(1, len(pairs) + 1)):
        raise ValueError("Noncontiguous trade numbers")
    result = []
    for number, pair in sorted(pairs.items()):
        entry, exit_ = pair.get("entry"), pair.get("exit")
        if entry is None:
            raise ValueError(f"Trade {number} has no entry")
        if exit_ and (entry["Type"].split()[-1] != exit_["Type"].split()[-1]
                      or amount(entry["Size (qty)"]) != amount(exit_["Size (qty)"])):
            raise ValueError(f"Trade {number} side or size differs between legs")
        closed = exit_ is not None and exit_["Signal"] != "Open"
        fields = FILL_COLUMNS + REALIZED_COLUMNS if closed else FILL_COLUMNS
        entry_fill = tuple(entry[field] for field in fields)
        exit_fill = tuple(exit_[field] for field in fields) if closed else None
        result.append((number, entry_fill, exit_fill))
    return result


def compare(reference, candidate):
    if len(reference) != len(candidate):
        raise ValueError(f"Different entry counts ({len(reference)} vs {len(candidate)})")
    for left, right in zip(reference, candidate):
        if left != right:
            raise ValueError(f"Fill or realized result differs at trade {left[0]}")


def classify(exit_fill):
    side = exit_fill[0].split()[-1]
    if exit_fill[2] == f"{side.title()} TP":
        return side, "TP"
    if exit_fill[2] == f"{side.title()} SL":
        return side, "SL"
    return side, "other"


def bar_start(stamp):
    # This audit operates on the same standard five-minute chart as the Pine preset.
    return stamp.replace(minute=stamp.minute // 5 * 5, second=0, microsecond=0)


def prior_share(closed, entry, direction, threshold):
    """Reference calculation from completed exit records for one visible entry."""
    counts = Counter(classify(fill) for _, stamp, fill in closed if bar_start(stamp) < bar_start(entry))
    side_tp = counts[direction, "TP"]
    side_n = side_tp + counts[direction, "SL"]
    pooled_tp = counts["long", "TP"] + counts["short", "TP"]
    pooled_n = pooled_tp + counts["long", "SL"] + counts["short", "SL"]
    if side_n >= threshold:
        return direction, side_tp, side_n
    return ("pooled" if pooled_n >= threshold else "not enough data"), pooled_tp, pooled_n


def describe(pairs, zone, threshold):
    coverage = []
    closed = []
    last_close = None
    overlap = same_boundary = 0
    open_seen = False
    for number, entry_fill, exit_fill in pairs:
        entry = utc_timestamp(entry_fill[1], zone)
        if coverage and entry < coverage[-1]:
            raise ValueError(f"Trade {number} is out of entry order for the one-position preset")
        coverage.append(entry)
        overlap += open_seen or (last_close is not None and entry < last_close)
        same_boundary += last_close is not None and entry == last_close
        if exit_fill is None:
            open_seen = True
            continue
        close = utc_timestamp(exit_fill[1], zone)
        if close < entry:
            raise ValueError(f"Trade {number} exits before entry")
        closed.append((number, close, exit_fill))
        if last_close is None or close > last_close:
            last_close = close
    closed.sort(key=lambda trade: (trade[1], trade[0]))
    exits = Counter(classify(fill)[1] for _, _, fill in closed)
    running = longest = 0
    for _, _, fill in closed:
        net = amount(fill[5])
        running = running + 1 if net < 0 else 0
        longest = max(running, longest)
    latest = None
    if pairs:
        _, entry_fill, _ = pairs[-1]
        entry = utc_timestamp(entry_fill[1], zone)
        side = entry_fill[0].split()[-1]
        scope, targets, n = prior_share(closed, entry, side, threshold)
        latest = {
            "side": side, "entry": entry.astimezone(zone).isoformat(),
            "fill_price_usd": entry_fill[3], "prior_scope": scope,
            "prior_tp": targets, "prior_classified": n,
        }
    return {
        "entry_fills": len(pairs),
        "closed": len(closed),
        "open": len(pairs) - len(closed),
        "tp": exits["TP"], "sl": exits["SL"], "other": exits["other"],
        "consecutive_negative_net_current": running,
        "consecutive_negative_net_max": longest,
        "entry_during_previous_trade": overlap,
        "entry_at_previous_exit_timestamp": same_boundary,
        "same_bar_round_trips": sum(
            bar_start(utc_timestamp(entry[1], zone)) == bar_start(utc_timestamp(exit_[1], zone))
            for _, entry, exit_ in pairs if exit_ is not None
        ),
        "first_entry": min(coverage).astimezone(zone).isoformat() if coverage else None,
        "last_closed_exit": closed[-1][1].astimezone(zone).isoformat() if closed else None,
        "closed_net_usd_sum": str(sum((amount(fill[5]) for _, _, fill in closed), amount("0.00"))),
        "latest_activation": latest,
    }


def load(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return pair_rows(csv.DictReader(handle))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--enabled", type=Path, required=True)
    parser.add_argument("--disabled", type=Path, required=True)
    parser.add_argument("--two-r", type=Path)
    parser.add_argument("--timezone", default="Europe/Bucharest")
    args = parser.parse_args()
    zone = ZoneInfo(args.timezone)
    paths = {"reference": args.reference, "enabled": args.enabled, "disabled": args.disabled}
    if args.two_r:
        paths["two_r"] = args.two_r
    try:
        runs = {name: load(path) for name, path in paths.items()}
        compare(runs["reference"], runs["enabled"])
        compare(runs["reference"], runs["disabled"])
        results = {name: {"export": paths[name].name, "sha256": digest(paths[name].read_bytes()),
                          **describe(trades, zone, 30)} for name, trades in runs.items()}
    except (ValueError, KeyError, OSError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
