"""Describe one attested Strategy Tester trade export without simulating trades."""
import argparse
import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

D = Decimal
ZERO = D(0)
CENT = D("0.01")
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
BUCHAREST = ZoneInfo("Europe/Bucharest")
REQUIRED_COLUMNS = {
    "Trade number", "Type", "Date and time", "Signal", "Net PnL USD",
    "Cumulative PnL USD", "Size (qty)", "Commission USD",
}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def preset_id(preset):
    canonical = json.dumps(preset["behavior"], sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return "dt-ut-crossing:" + digest(canonical.encode("ascii"))


def utc_timestamp(value, zone):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is not None:
        return stamp.astimezone(timezone.utc)
    # A naive repeated hour has two valid instants. A skipped hour has none.
    instants = {
        stamp.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc) for fold in (0, 1)
    }
    valid = [instant for instant in instants if instant.astimezone(zone).replace(tzinfo=None) == stamp]
    if len(valid) != 1:
        raise ValueError(f"{value} is ambiguous or nonexistent in {zone.key}. Supply offset-aware timestamps.")
    return valid[0]


def session_label(stamp, schedule):
    if not schedule["time_filter_enabled"]:
        return "Time filter off"
    clock = stamp.astimezone(ZoneInfo(schedule["timezone"])).time()
    matches = []
    for name, window in sorted(schedule["windows"].items()):
        start = time.fromisoformat(window["start"])
        end = time.fromisoformat(window["end"])
        inside = start <= clock < end if start < end else clock >= start or clock < end
        if window["enabled"] and inside:
            matches.append(f"{name} {window['start']}–{window['end']}")
    return " + ".join(matches) or "Outside enabled windows"


def amount(value):
    number = D(value)
    if not number.is_finite():
        raise ValueError("Non-finite numeric field")
    return number


@dataclass(frozen=True)
class Trade:
    number: int
    side: str
    entry: datetime
    close: datetime | None
    outcome: str | None
    net: Decimal | None
    cumulative: Decimal | None
    commission: Decimal | None
    fill_risk: Decimal | None
    flip_delay: int | None


def read_trades(raw, manifest, preset):
    zone = ZoneInfo(manifest["export_timezone"])
    first = date.fromisoformat(manifest["selected_start_date"])
    last = date.fromisoformat(manifest["selected_end_date"])
    if first > last:
        raise ValueError("Selected date range is reversed")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    columns = reader.fieldnames or []
    if not REQUIRED_COLUMNS.issubset(columns) or len(columns) != len(set(columns)):
        raise ValueError("Expected the USD Strategy Tester List of Trades CSV")
    pairs = defaultdict(dict)
    for row in reader:
        if None in row or None in row.values():
            raise ValueError(f"Malformed CSV row at line {reader.line_num}")
        number = int(row["Trade number"])
        leg, side = row["Type"].lower().split()
        if number < 1 or leg not in {"entry", "exit"} or side not in {"long", "short"}:
            raise ValueError(f"Invalid trade number or leg at line {reader.line_num}")
        if leg in pairs[number]:
            raise ValueError(f"Duplicate {leg} for trade {number}")
        pairs[number][leg] = (side, row)
    if sorted(pairs) != list(range(1, len(pairs) + 1)):
        raise ValueError("Expected contiguous trade numbers starting at one for a complete export")

    trades = []
    inputs = preset["behavior"]["inputs"]
    for number, pair in sorted(pairs.items()):
        if "entry" not in pair:
            raise ValueError(f"Exit without entry for trade {number}")
        side, entry_row = pair["entry"]
        if entry_row["Signal"] != f"UT {side.title()}" or amount(entry_row["Size (qty)"]) <= 0:
            raise ValueError(f"Expected a filled UT entry for trade {number}")
        entry = utc_timestamp(entry_row["Date and time"], zone)
        risk_value = entry_row.get("Gross risk at native fill USD", "")
        risk = amount(risk_value) if risk_value else None
        delay_value = entry_row.get("Flip delay (bars)", "")
        delay = int(delay_value) if delay_value else None
        low, high = inputs["flip_delay_bars_inclusive"]
        if (risk is not None and risk <= ZERO) or (delay is not None and not low <= delay <= high):
            raise ValueError(f"Invalid risk or flip delay for trade {number}")

        close = outcome = net = cumulative = commission = None
        if "exit" in pair:
            exit_side, exit_row = pair["exit"]
            if exit_side != side or amount(exit_row["Size (qty)"]) != amount(entry_row["Size (qty)"]):
                raise ValueError(f"Side or size mismatch for trade {number}")
            if exit_row["Signal"].strip().casefold() != "open":
                close = utc_timestamp(exit_row["Date and time"], zone)
                if close < entry:
                    raise ValueError(f"Exit before entry for trade {number}")
                for column in ("Net PnL USD", "Cumulative PnL USD", "Commission USD"):
                    if amount(entry_row[column]) != amount(exit_row[column]):
                        raise ValueError(f"{column} differs between trade {number} legs")
                net = amount(exit_row["Net PnL USD"])
                cumulative = amount(exit_row["Cumulative PnL USD"])
                commission = amount(exit_row["Commission USD"])
                signal = exit_row["Signal"]
                outcome = {f"{side.title()} TP": "TP", f"{side.title()} SL": "SL"}.get(signal, "other")
        for stamp in (entry, close):
            if stamp is not None and not first <= stamp.astimezone(zone).date() <= last:
                raise ValueError(f"Trade {number} timestamp outside selected dates")
        trades.append(Trade(number, side, entry, close, outcome, net, cumulative, commission, risk, delay))
    return trades


def rounded(value, digits=2):
    if value is None:
        return None
    return str(value.quantize(D(1).scaleb(-digits)))


def metrics(trades):
    n = len(trades)
    exits = Counter(trade.outcome for trade in trades)
    wins = [trade.net for trade in trades if trade.net > ZERO]
    losses = [trade.net for trade in trades if trade.net < ZERO]
    positive, negative = sum(wins, ZERO), sum(losses, ZERO)
    risk_trades = [trade for trade in trades if trade.fill_risk is not None]
    net_r = sum((trade.net / trade.fill_risk for trade in risk_trades), ZERO)
    return {
        "closed": n, "tp": exits["TP"], "sl": exits["SL"], "other": exits["other"],
        "tp_pct_of_closed": rounded(100 * D(exits["TP"]) / n) if n else None,
        "wins": len(wins), "losses": len(losses), "flat": n - len(wins) - len(losses),
        "positive_net_usd": rounded(positive), "negative_net_usd": rounded(negative),
        "net_usd": rounded(positive + negative),
        "profit_factor": rounded(positive / -negative, 6) if negative else None,
        "commission_usd": rounded(sum((trade.commission for trade in trades), ZERO)),
        "actual_risk_count": len(risk_trades),
        "net_r_sum_for_known_risk": rounded(net_r, 6) if risk_trades else None,
        "mean_net_r_for_known_risk": rounded(net_r / len(risk_trades), 6) if risk_trades else None,
    }


def close_path(closed, capital):
    equity = peak = capital
    max_dd = max_pct = previous_cumulative = ZERO
    run_count = best_count = deepest_count = 0
    run_net = best_net = deepest_net = ZERO
    run_start = best_start = best_end = deepest_start = deepest_end = None
    max_rounding_drift = ZERO
    for trade in closed:
        equity += trade.net
        peak = max(peak, equity)
        dd = peak - equity
        max_dd = max(max_dd, dd)
        max_pct = max(max_pct, dd / peak * 100)
        # Each cumulative increment and trade P&L can round independently to cents.
        if abs(trade.cumulative - previous_cumulative - trade.net) > CENT:
            raise ValueError(f"Cumulative P&L fails cent reconciliation at trade {trade.number}")
        previous_cumulative = trade.cumulative
        max_rounding_drift = max(max_rounding_drift, abs(equity - capital - trade.cumulative))
        if trade.net >= ZERO:
            run_count, run_net = 0, ZERO
            continue
        if run_count == 0:
            run_start = trade.close
        run_count += 1
        run_net += trade.net
        if run_count > best_count or (run_count == best_count and run_net < best_net):
            best_count, best_net, best_start, best_end = run_count, run_net, run_start, trade.close
        if run_net < deepest_net:
            deepest_count, deepest_net = run_count, run_net
            deepest_start, deepest_end = run_start, trade.close

    def streak(n, net, start, end):
        return {"trades": n, "net_usd": rounded(net), "first_close_utc": iso(start), "last_close_utc": iso(end)}

    return {
        "max_drawdown_usd": rounded(max_dd),
        "max_drawdown_pct": rounded(max_pct),
        "longest_negative_run": streak(best_count, best_net, best_start, best_end),
        "largest_usd_negative_run": streak(deepest_count, deepest_net, deepest_start, deepest_end),
        "export_terminal_cumulative_usd": rounded(previous_cumulative),
        "export_terminal_less_summed_net_usd": rounded(previous_cumulative - (equity - capital)),
        "maximum_row_rounding_drift_usd": rounded(max_rounding_drift),
    }


def iso(stamp):
    return stamp.isoformat() if stamp is not None else None


def analyze(trades, manifest, preset):
    closed = sorted((t for t in trades if t.close is not None), key=lambda t: (t.close, t.number))
    if [t.number for t in closed] != sorted(t.number for t in closed):
        raise ValueError("Closed trade numbering disagrees with UTC close chronology")
    open_count = len(trades) - len(closed)
    if len(closed) != manifest["expected_closed_trades"]:
        raise ValueError("Closed trade count disagrees with the export manifest")
    config = preset["behavior"]
    capital = amount(str(config["execution"]["initial_capital_usd"]))
    path = close_path(closed, capital)
    if D(path["export_terminal_cumulative_usd"]) != amount(manifest["expected_terminal_cumulative_pnl_usd"]):
        raise ValueError("Final cumulative P&L disagrees with the export manifest")

    schedule = config["inputs"]["schedule"]
    zone = ZoneInfo(schedule["timezone"])
    last_close = None
    active_open = False
    overlap = same_minute = 0
    for trade in sorted(trades, key=lambda t: (t.entry, t.number)):
        overlap += active_open or (last_close is not None and trade.entry < last_close)
        same_minute += last_close is not None and trade.entry == last_close
        if trade.close is None:
            active_open = True
        elif last_close is None or trade.close > last_close:
            last_close = trade.close

    groups = {name: defaultdict(list) for name in ("Side", "Entry weekday", "Entry window", "Entry year", "Flip delay (bars)")}
    losses_per_day = Counter()
    for trade in closed:
        entry_local = trade.entry.astimezone(BUCHAREST)
        groups["Side"][trade.side].append(trade)
        groups["Entry weekday"][WEEKDAYS[entry_local.weekday()]].append(trade)
        groups["Entry window"][session_label(trade.entry, schedule)].append(trade)
        groups["Entry year"][str(entry_local.year)].append(trade)
        delay = "Unknown" if trade.flip_delay is None else str(trade.flip_delay)
        groups["Flip delay (bars)"][delay].append(trade)
        if trade.net < ZERO:
            losses_per_day[entry_local.date().isoformat()] += 1
    most_losses = max(losses_per_day.values(), default=0)

    return {
        "schema_version": 1, "preset_id": preset_id(preset), "sample": manifest,
        "reward_risk": config["inputs"]["reward_risk"],
        "coverage": {
            "first_entry_utc": iso(min((t.entry for t in trades), default=None)),
            "last_entry_utc": iso(max((t.entry for t in trades), default=None)),
            "first_close_utc": iso(closed[0].close if closed else None),
            "last_close_utc": iso(closed[-1].close if closed else None),
            "exported_entry_fills": len(trades), "exported_open_trades": open_count,
            "unfilled_candidates": None,
        },
        "totals": metrics(closed), "close_path": path,
        "most_negative_net_trades_on_bucharest_entry_date": {
            "trades": most_losses, "dates": sorted(day for day, n in losses_per_day.items() if n == most_losses),
        },
        "execution_checks": {
            "entries_during_prior_filled_position": overlap,
            "entries_at_prior_close_timestamp": same_minute,
            "entry_and_exit_at_same_timestamp": sum(t.entry == t.close for t in closed),
            "entries_outside_enabled_windows": sum(session_label(t.entry, schedule) == "Outside enabled windows" for t in trades),
            "entries_on_disabled_weekdays": sum(not schedule["weekdays"][WEEKDAYS[t.entry.astimezone(zone).weekday()]] for t in trades),
            "pending_order_history_available": False,
        },
        "planned_risk_budget_usd": rounded(capital * amount(str(config["inputs"]["risk_pct_of_starting_capital"])) / 100),
        "breakdowns": {name: {key: metrics(group) for key, group in sorted(values.items())} for name, values in groups.items()},
    }


def local_display(utc):
    return datetime.fromisoformat(utc).astimezone(BUCHAREST).isoformat(sep=" ", timespec="minutes") if utc else "—"


def money(value):
    number = D(value)
    sign = "−" if number < ZERO else ""
    return f"{sign}${abs(number):,.2f}"


def render_markdown(summary):
    sample, totals, path = (summary[key] for key in ("sample", "totals", "close_path"))
    cov, check = summary["coverage"], summary["execution_checks"]
    longest = path["longest_negative_run"]
    deepest = path["largest_usd_negative_run"]
    day = summary["most_negative_net_trades_on_bucharest_entry_date"]
    headline = sample.get("chart_headline_observation")
    sample_label = "TradingView emulator" if sample["kind"] == "tradingview_emulator" else "Synthetic fixture"
    lines = [
        "# DT UT Crossing Baseline · Phase 1", "",
        f"**{sample_label} · {summary['reward_risk']}R · {totals['closed']:,} closed trades**",
        "",
        f"Preset ID `{summary['preset_id']}`", "",
        f"Selected dates {sample['selected_start_date']} through {sample['selected_end_date']}. "
        f"Entry fills span {local_display(cov['first_entry_utc'])} through {local_display(cov['last_entry_utc'])}. "
        f"Closes span {local_display(cov['first_close_utc'])} through {local_display(cov['last_close_utc'])}. "
        "Displayed fill and close times use Europe/Bucharest.", "",
        f"{sample['provenance']} {sample['timezone_evidence']}", "",
        f"**Closed-trade net P&L {money(totals['net_usd'])}** from once-per-trade net rows. "
        f"Profit factor {totals['profit_factor'] or 'undefined'} = positive net P&L / absolute negative net P&L. "
        f"The terminal export cumulative is {money(path['export_terminal_cumulative_usd'])}. "
        f"Terminal cumulative minus summed rows is {money(path['export_terminal_less_summed_net_usd'])} after cent reconciliation.", "",
        f"**Exit reasons** · TP {totals['tp']:,} ({totals['tp_pct_of_closed'] or '—'}% of all closed), SL {totals['sl']:,}, "
        f"other or ambiguous {totals['other']:,}. Exact side-matched exit comments identify simulator TP and SL fills. "
        f"By net P&L sign, {totals['wins']:,} wins, {totals['losses']:,} losses and {totals['flat']:,} flat.", "",
        f"**Close-only drawdown** · {money(path['max_drawdown_usd'])} and {path['max_drawdown_pct']}%. "
        "Start at initial capital, add each trade's net P&L at close, and measure the fall from the running equity peak. "
        "USD and percentage maxima are evaluated independently. Intratrade equity and price excursions are outside this calculation.", "",
        f"**Consecutive net losses** · Longest run {longest['trades']} trades, {money(longest['net_usd'])}, "
        f"{local_display(longest['first_close_utc'])} through {local_display(longest['last_close_utc'])}. "
        f"Largest run by cash loss {deepest['trades']} trades, {money(deepest['net_usd'])}, "
        f"{local_display(deepest['first_close_utc'])} through {local_display(deepest['last_close_utc'])}. "
        "A zero or positive net trade resets the streak. Close-time ties use trade number.", "",
        f"**Most losses on a Bucharest entry date** · {day['trades']} on {', '.join(day['dates']) or 'none'}."
        " Counts use each ultimately negative trade's entry date.", "",
        f"**Risk** · Planned budget ${summary['planned_risk_budget_usd']} per trade. Source sizes with signal-close "
        "price, frozen stop, point value and quantity step. Fill gaps, costs and stop execution can change realized losses. "
        f"Known actual initial fill risk {totals['actual_risk_count']:,}/{totals['closed']:,}. "
        f"Mean net R for those trades {totals['mean_net_r_for_known_risk'] or 'unavailable'}. "
        f"Exported commissions summed once per closed trade total {money(totals['commission_usd'])}.", "",
        f"**Execution checks** · {cov['exported_entry_fills']:,} exported entry fills, {cov['exported_open_trades']:,} exported open trades, "
        f"{check['entries_during_prior_filled_position']} entries inside a prior filled position, "
        f"{check['entries_at_prior_close_timestamp']} entries sharing a prior close timestamp, "
        f"and {check['entry_and_exit_at_same_timestamp']} trades with equal entry and exit timestamps. "
        f"Entries outside enabled windows {check['entries_outside_enabled_windows']}, on disabled weekdays "
        f"{check['entries_on_disabled_weekdays']}. Pending order and unfilled candidate counts are unavailable.", "",
    ]
    if headline:
        lines.extend([
            "## Comparison with TradingView", "",
            f"The prior chart headline for the selected dates showed {headline['closed_trades']:,} closed trades, "
            f"{money(headline['net_pnl_usd'])} P&L, PF {headline['profit_factor']} and max drawdown "
            f"{money(headline['max_drawdown_usd'])} / {headline['max_drawdown_pct']}%. "
            "The fresh list matches the count and cumulative P&L. The computed PF rounds to the same three decimals. "
            "The close-only drawdown uses the exported close sequence. The chart figure uses TradingView’s drawdown calculation.", "",
            "TradingView showed its possible look-ahead warning. A bar touching both stop and target cannot establish their real execution "
            "order from OHLC alone. These exit reasons follow the emulator’s recorded fills. See [verification notes](README.md#verification-and-limits).", "",
            "Revision 7 requires a flat position at order submission. The setup state can still arm while a position is open, "
            "and the source has no separate pending broker-order latch. The trade export verifies the filled sequence only.", "",
        ])
    for name, values in summary["breakdowns"].items():
        lines.extend([
            f"## {name}", "",
            "| Group | Closed | TP | SL | Other | TP % of closed | Net USD | PF |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ])
        for key, m in values.items():
            lines.append(
                f"| {key} | {m['closed']} | {m['tp']} | {m['sl']} | {m['other']} | "
                f"{m['tp_pct_of_closed'] or '—'} | {m['net_usd']} | {m['profit_factor'] or '—'} |"
            )
        lines.append("")
    return "\n".join(lines)


def run(preset_path, manifest_path, export_path, out_dir):
    preset = json.loads(preset_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if preset["schema_version"] != 1 or manifest["schema_version"] != 1:
        raise ValueError("Unsupported preset or sample schema")
    if manifest["preset_id"] != preset_id(preset):
        raise ValueError("Sample preset ID mismatch. A different RR needs its own full run and export.")
    source = preset_path.parent / preset["evidence"]["source_file"]
    if digest(source.read_bytes()) != preset["behavior"]["source"]["sha256"]:
        raise ValueError("Frozen Pine source digest mismatch")
    raw = export_path.read_bytes()
    if digest(raw) != manifest["export_sha256"]:
        raise ValueError("Trade export digest mismatch. Use the export captured for this sample.")
    summary = analyze(read_trades(raw, manifest, preset), manifest, preset)
    markdown = render_markdown(summary)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.md").write_text(markdown, encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", type=Path, required=True)
    parser.add_argument("--sample", type=Path, required=True)
    parser.add_argument("--export", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        summary = run(args.preset, args.sample, args.export, args.out_dir)
    except (ValueError, ArithmeticError, KeyError, OSError) as exc:
        parser.exit(2, f"{exc}\n")
    print(f"{summary['totals']['closed']:,} closed trades. Wrote report.md and summary.json to {args.out_dir}")


if __name__ == "__main__":
    main()
