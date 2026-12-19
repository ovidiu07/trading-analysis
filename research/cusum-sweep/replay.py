"""Reproduce the indicator's monthly default signal counts from XAUUSD 5m OHLC.

Usage: python3 replay.py 'OANDA_XAUUSD, 5.csv'
The CSV must have time, open, high, low, close columns and ordered closed bars.
"""
import argparse
import csv
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BUCHAREST = ZoneInfo("Europe/Bucharest")
INTERVAL = timedelta(minutes=5)
MODES = ("PriorFlipRequired", "VetoOnly", "Off")


@dataclass(frozen=True)
class Bar:
    opened_at: datetime
    open: float
    high: float
    low: float
    close: float

    @property
    def closed_at(self):
        return (self.opened_at.astimezone(timezone.utc) + INTERVAL).astimezone(BUCHAREST)


@dataclass(frozen=True)
class Pivot:
    index: int
    price: float


@dataclass(frozen=True)
class Sweep:
    index: int
    direction: int
    level: Pivot
    opposing: Pivot
    extreme: float

    @property
    def level_id(self):
        return self.level.index, self.direction


@dataclass(frozen=True)
class Confirmation:
    index: int
    sweep: Sweep
    top: float
    bottom: float
    stop: float

    @property
    def ce(self):
        return (self.top + self.bottom) / 2


def load_bars(path):
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        bars = [
            Bar(datetime.fromisoformat(row["time"]), *(float(row[key]) for key in ("open", "high", "low", "close")))
            for row in reader
        ]
    if not bars or any(bar.opened_at.utcoffset() is None for bar in bars):
        raise ValueError("Provide closed bars with timezone-aware ISO timestamps")
    if any(b.opened_at <= a.opened_at for a, b in zip(bars, bars[1:])):
        raise ValueError("Bar timestamps must be strictly increasing")
    return bars


def flip_states(bars):
    returns = [0.0]
    returns.extend(math.log(b.close / a.close) for a, b in zip(bars, bars[1:]))
    positive = negative = 0.0
    regime, flip = 0, None
    for index, value in enumerate(returns):
        if index >= 50:
            reference = returns[index - 50:index]
            z = (value - statistics.mean(reference)) / (statistics.pstdev(reference) or 1)
            positive = max(0, positive + z - 0.5)
            negative = max(0, negative - z - 0.5)
            if positive > 4 or negative > 4:
                regime, flip = (1 if positive > 4 else -1), index
                positive = negative = 0.0
        yield regime, flip


def latest_pivot(bars, index, high):
    length = 3
    if index < 2 * length:
        return None
    window = bars[index - 2 * length:index + 1]
    prices = [bar.high if high else -bar.low for bar in window]
    mid = prices[length]
    if mid >= max(prices[:length]) and mid > max(prices[length + 1:]):
        return Pivot(index - length, mid if high else -mid)
    return None


def sweeps_and_confirmations(bars):
    latest_high = latest_low = None
    older_high = older_low = None
    used = set()
    pending = None
    atr = None
    true_ranges = []
    sweeps, confirmations, early_rejects = [], [], {}

    for index, bar in enumerate(bars):
        previous_close = bars[index - 1].close if index else bar.close
        true_range = max(bar.high - bar.low, abs(bar.high - previous_close), abs(bar.low - previous_close))
        if atr is None:
            true_ranges.append(true_range)
            if len(true_ranges) == 14:
                atr = statistics.mean(true_ranges)
        else:
            atr += (true_range - atr) / 14

        previous_high, previous_low = latest_high, latest_low
        new_high = latest_pivot(bars, index, high=True)
        new_low = latest_pivot(bars, index, high=False)
        if new_high:
            older_high, latest_high = latest_high, new_high
        if new_low:
            older_low, latest_low = latest_low, new_low
        if atr is None:
            continue

        bull_body = bar.close > bar.open and bar.close - bar.open >= 0.8 * atr
        bear_body = bar.close < bar.open and bar.open - bar.close >= 0.8 * atr
        new_sweep = None
        if (previous_high and latest_low and older_low and latest_low.price > older_low.price
                and bar.close > latest_high.price and previous_close <= previous_high.price and bull_body):
            new_sweep = Sweep(index, -1, latest_high, latest_low, bar.high)
        if (previous_low and latest_high and older_high and latest_high.price < older_high.price
                and bar.close < latest_low.price and previous_close >= previous_low.price and bear_body):
            new_sweep = Sweep(index, 1, latest_low, latest_high, bar.low)
        if new_sweep and (new_sweep.level_id in used or index - new_sweep.level.index > 150):
            new_sweep = None

        if pending and index - pending.index > 10:
            early_rejects[pending.index] = "expired_no_confirm"
            pending = None
        if new_sweep:
            if pending:
                early_rejects[pending.index] = "invalidated"
            used.add(new_sweep.level_id)
            sweeps.append(new_sweep)
            pending = new_sweep
            continue
        if pending is None:
            continue

        if pending.direction == 1:
            top, bottom = bar.low, bars[index - 2].high
            displacement = bull_body
            breaks_structure = previous_close <= pending.opposing.price < bar.close
        else:
            top, bottom = bars[index - 2].low, bar.high
            displacement = bear_body
            breaks_structure = previous_close >= pending.opposing.price > bar.close
        if displacement and breaks_structure and top > bottom and top - bottom >= 0.15 * atr:
            stop = pending.extreme - pending.direction * 0.10 * atr
            confirmations.append(Confirmation(index, pending, top, bottom, stop))
            pending = None

    assert len(sweeps) == len(confirmations) + len(early_rejects) + bool(pending)
    assert len(used) == len(sweeps)
    return sweeps, confirmations, early_rejects, pending


def in_session(closed_at):
    minute = closed_at.hour * 60 + closed_at.minute
    return 540 <= minute < 720 or 930 <= minute < 1110


def decisions(bars, confirmations, mode, flips):
    per_day = Counter()
    for candidate in confirmations:
        closed_at = bars[candidate.index].closed_at
        direction = candidate.sweep.direction
        regime, flip = flips[candidate.index]
        distance = direction * (bars[candidate.index].close - candidate.stop)
        day = closed_at.date()
        if mode != "Off" and regime == -direction:
            reason = "cusum_opposing"
        elif mode == "PriorFlipRequired" and (regime != direction or flip is None or candidate.index - flip > 12):
            reason = "cusum_stale"
        elif not in_session(closed_at):
            reason = "outside_session"
        elif per_day[day] >= 1:
            reason = "daily_cap"
        elif distance > 12:
            reason = "stop_too_wide"
        elif distance <= 0:
            reason = "invalidated"
        else:
            reason = "pass"
            per_day[day] += 1
        yield candidate, reason


def month_key(bar):
    return bar.closed_at.strftime("%Y-%m")


def report(bars):
    sweeps, confirmations, early_rejects, pending = sweeps_and_confirmations(bars)
    flips = list(flip_states(bars))
    counts = defaultdict(Counter)
    for bar in bars:
        counts[month_key(bar)]["bars"] += 1
    for sweep in sweeps:
        counts[month_key(bars[sweep.index])]["sweeps"] += 1
    for confirmation in confirmations:
        counts[month_key(bars[confirmation.index])]["confirmations"] += 1

    for mode in MODES:
        journal = Counter(early_rejects.values())
        for confirmation, reason in decisions(bars, confirmations, mode, flips):
            journal[reason] += 1
            if reason == "pass":
                counts[month_key(bars[confirmation.index])][mode] += 1
        assert sum(journal.values()) + bool(pending) == len(sweeps)
        print(f"{mode} journal: {dict(sorted(journal.items()))}, pending={int(bool(pending))}")

    print("month,bars,sweeps,confirmations," + ",".join(MODES))
    for month, values in sorted(counts.items()):
        keys = ("bars", "sweeps", "confirmations", *MODES)
        print(month + "," + ",".join(str(values[key]) for key in keys))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ohlc_csv", type=Path)
    report(load_bars(parser.parse_args().ohlc_csv))
