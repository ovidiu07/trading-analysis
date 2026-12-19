"""Audit one default TradingView DTRR ML run, then write one row per decision."""
import argparse
import csv
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

VERSION = "DTRR-v1.0"
MONTHS = {"train": 84, "val": 24, "test": 24}
TZ = ZoneInfo("Europe/Bucharest")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def parse(text):
    parts = text.split(";")
    require("," not in text and all(s.count("=") == 1 for s in parts), "Malformed Signal")
    data = dict(s.split("=") for s in parts)
    require(len(parts) == len(data) and data.get("v") == VERSION, "Duplicate key or wrong version")
    return data


def load(path):
    entries, exits = {}, {}
    with open(path, encoding="utf-8-sig", newline="") as src:
        for record in csv.DictReader(src):
            entry = record["Type"].startswith("Entry")
            signal = record["Signal"]
            if not entry and signal in ("Open", ""):
                continue
            data = parse(signal)
            seq = int(data["seq"])
            side = entries if entry else exits
            require(seq not in side, f"Duplicate seq {seq}")
            require(("pass" in data) == entry, f"Wrong Signal type {seq}")
            require(float(record["Size (qty)"]) == 1 and float(record["Commission USD"]) == 0,
                    f"Check qty and tester commission {seq}")
            side[seq] = (record["Trade number"], signal, data)
    require(entries and set(entries) == set(exits), "Unmatched rows. Check open trades and extend end date")
    require(max(entries)-min(entries)+1 == len(entries), "Sequence gaps")
    rows = []
    for seq in sorted(entries):
        trade, raw, features = entries[seq]
        partner, labels, outcome = exits[seq]
        require(trade == partner, f"Trade number mismatch {seq}")
        require(set(features) & set(outcome) == {"v", "seq"}, f"Overlapping fields {seq}")
        require(len(features) == len(next(iter(entries.values()))[2]) and
                len(outcome) == len(next(iter(exits.values()))[2]), f"Inconsistent schema {seq}")
        rows.append((features | outcome, raw, labels))
    return rows


def audit(rows):
    counts, passes, fails = Counter(), Counter(), Counter()
    daily = Counter()
    seen_flips = set()
    previous, direction = 0, 0
    ambiguous = unfilled = 0
    for data, _, _ in rows:
        def check(ok, name):
            require(ok, f"{name} at seq {data['seq']}")
        stamp = int(data["decision_time"])
        check(stamp > previous, "Non-increasing decision time")
        previous = stamp
        dt = datetime.fromtimestamp(stamp/1000, TZ)
        part = data["split"]
        check(part == ("other" if dt.year < 2016 or dt.year >= 2027 else
                       "train" if dt.year < 2023 else "val" if dt.year < 2025 else "test"), "Split")
        counts[part] += 1
        fails[data["fail"]] += 1
        passed = data["pass"] == "1"
        check(passed == (data["fail"] == "0"), "Fail code")
        if data["kind"] == "flip":
            check(int(data["dir"]) != direction and data["window_index"] == "0", "Flip")
            direction = int(data["dir"])
        if data["kind"] == "no_trigger":
            check(data["fail"] == "8" and data["window_index"] == "12", "Expiry")
        dist = float(data["stop_dist_usd"])
        check(abs(dist-max(4.8,1.5*float(data["atr"]))) < .0002, "Stop")
        check(abs(float(data["score"])-sum(float(data[k]) for k in ("rs","ms","ds"))) < .0003, "Score")
        if passed:
            passes[part] += 1
            daily[dt.date()] += 1
            check(daily[dt.date()] <= 1 and data["flip_time"] not in seen_flips, "Daily cap or lock")
            seen_flips.add(data["flip_time"])
            check(4.8 <= dist <= 12 and float(data["score"]) >= 70 and data["trigger"] == "1"
                  and data["session"] != "0" and data["regime"] == data["dir"]
                  and all(data[k] == "0" for k in ("locked","cooldown","busy","qty_zero")), "Pass")
        check(abs(float(data["net_R_primary"])-float(data["net_R_at_15"])) < .0002, "Primary race")
        if data["ambiguous"] == "1":
            ambiguous += 1
            check(data["outcome_primary"] == "-1" and data["hit_15"] == "0", "Ambiguous primary")
        if data["filled_b"] == "0":
            unfilled += 1
            check(all(v == "NA" for k,v in data.items() if k.endswith("_b") and k not in
                      ("filled_b","limit_price_b")), "Unfilled B labels")
        else:
            check(1 <= int(data["fill_bars_b"]) <= 6, "B expiry")
        for suffix in ("", "_b"):
            for level in ("05","10","15","20","25","30"):
                tail = level+suffix
                check((data["hit_"+tail]=="1") == (data["bars_to_"+tail]!="NA"), "Race timing")
                check((data["net_R_at_"+tail]=="NA") == (suffix=="_b" and data["filled_b"]=="0"),
                      "Race return")
    print(f"{len(rows)} paired, {sum(passes.values())} pass, {ambiguous} ambiguous, {unfilled} unfilled B")
    print("Fail counts", sorted(fails.items()))
    for part in counts:
        print(part, counts[part], passes[part])
    return counts, passes


def write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as dest:
        writer = csv.DictWriter(dest, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--expected", type=int, help="Dashboard candidate count")
    parser.add_argument("--compare", type=Path, help="Same range exported after reload")
    args = parser.parse_args()
    rows = load(args.csv)
    if args.expected is not None:
        require(args.expected == len(rows), "Dashboard / CSV mismatch")
    if args.compare:
        require(rows == load(args.compare), "Reload mismatch")
    audit(rows)
    args.out.mkdir(parents=True, exist_ok=True)
    by_split = defaultdict(list)
    monthly = defaultdict(Counter)
    for data, raw, labels in rows:
        part = data["split"]
        if part in MONTHS:
            by_split[part].append(data)
            month = datetime.fromtimestamp(int(data["decision_time"])/1000, TZ).strftime("%Y-%m")
            monthly[part,month]["candidates"] += 1
            monthly[part,month]["passes"] += int(data["pass"])
    for part, records in by_split.items():
        write_csv(args.out / f"{part}.csv", records)
    if monthly:
        write_csv(args.out / "monthly.csv", [dict(split=k[0], month=k[1], **v) for k,v in sorted(monthly.items())])
    # TradingView exposes ONE Signal column. These two fields demonstrate how
    # Pine supplied it. Do not claim two independently exported columns.
    _, raw, labels = next((r for r in rows if r[0]["pass"]=="1" and r[0]["split"] in MONTHS),rows[0])
    write_csv(args.out / "sample.csv", [dict(entry_id=raw, entry_comment=raw, exit_comment=labels)])


if __name__ == "__main__":
    main()
