"""Cross-check native and ML exports over identical default decision intervals."""
import argparse
import csv
from datetime import datetime
from math import floor

from export import TZ, audit, load, parse, require


def check(ml, trade):
    rows = load(ml)
    audit(rows)
    expected = {data["seq"]: (data, raw) for data, raw, _ in rows if data["pass"] == "1"}
    seen, dates, flips = set(), set(), set()
    distances = []
    with open(trade, newline="", encoding="utf-8-sig") as src:
        for record in csv.DictReader(src):
            if not record["Type"].startswith("Entry"):
                continue
            e = parse(record["Signal"])
            seq = e["seq"]
            require(seq in expected and seq not in seen, f"Unexpected native seq {seq}")
            outcome, signal = expected[seq]
            require(record["Signal"] == signal, f"Decision mismatch {seq}")
            day = datetime.fromtimestamp(int(e["decision_time"])/1000, TZ).date()
            require(day not in dates and e["flip_time"] not in flips, f"Cap or lock {seq}")
            require(record["Type"].lower().endswith("long" if e["dir"]=="1" else "short"),
                    f"Direction {seq}")
            require(abs(float(record["Price USD"]) - float(outcome["entry"])) <= .001,
                    f"Fill {seq}")
            dist = float(e["stop_dist_usd"])
            qty = float(record["Size (qty)"])
            require(4.80 <= dist <= 12 and qty > 0 and
                    floor(5000/(dist+.000051)) <= round(qty*100) <= floor(5000/(dist-.000051)),
                    f"Stop or sizing {seq}")
            distances.append(dist)
            seen.add(seq)
            dates.add(day)
            flips.add(e["flip_time"])
    require(seen == set(expected), "Missing native entries")
    if distances:
        print(f"{len(seen)} native fills on {len(dates)} days and {len(flips)} flips, "
              f"stop USD {min(distances):.4f} to {max(distances):.4f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ml")
    parser.add_argument("trade")
    args = parser.parse_args()
    check(args.ml, args.trade)
