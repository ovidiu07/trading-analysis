import copy
import csv
import io
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from report import (
    REQUIRED_COLUMNS, analyze, close_path, digest, preset_id, read_trades,
    session_label, utc_timestamp,
)

HERE = Path(__file__).parent
PRESET = json.loads((HERE / "preset-v1.json").read_text())
SAMPLE = {
    "schema_version": 1, "kind": "synthetic",
    "preset_id": preset_id(PRESET), "expected_closed_trades": 4,
    "expected_terminal_cumulative_pnl_usd": "-5",
    "export_timezone": "UTC", "selected_start_date": "2026-03-29",
    "selected_end_date": "2026-10-25",
    "provenance": "Synthetic fixture", "timezone_evidence": "Offset-aware UTC",
}
FIELDS = sorted(REQUIRED_COLUMNS) + ["Gross risk at native fill USD", "Flip delay (bars)"]


def legs(number, side, entry, exit_, signal, net, cumulative, risk="", delay=""):
    shared = {
        "Trade number": number, "Size (qty)": "1.5",
        "Net PnL USD": net, "Cumulative PnL USD": cumulative, "Commission USD": ".05",
    }
    entry_row = {
        **shared, "Type": f"Entry {side}", "Date and time": entry, "Signal": f"UT {side.title()}",
        "Gross risk at native fill USD": risk, "Flip delay (bars)": delay,
    }
    if exit_ is None:
        return [entry_row]
    return [
        {**shared, "Type": f"Exit {side}", "Date and time": exit_, "Signal": signal},
        entry_row,
    ]


def fixture():
    # UTC timestamps straddle local midnight and both DST transitions.
    return [
        *legs(1, "long", "2026-03-29T01:00+00:00", "2026-03-29T05:10+00:00", "Long TP", "-2", "-2", "8", "0"),
        *legs(2, "short", "2026-03-29T20:00+00:00", "2026-03-30T00:00+00:00", "Short SL", "-3", "-5", "10", "5"),
        *legs(3, "long", "2026-10-25T01:05+00:00", "2026-10-25T01:20+00:00", "Long exit", "5", "0"),
        *legs(4, "short", "2026-10-25T10:00+00:00", "2026-10-25T10:05+00:00", "Long TP", "-5", "-5"),
        *legs(5, "long", "2026-10-25T14:30+00:00", "2026-10-25T16:30+00:00", "Open", "12", "7"),
    ]


def encode(rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


class ReportTests(unittest.TestCase):
    def test_pairing_metrics_labels_and_open_trade(self):
        trades = read_trades(encode(reversed(fixture())), SAMPLE, PRESET)
        report = analyze(trades, SAMPLE, PRESET)
        total = report["totals"]
        self.assertEqual((total["tp"], total["sl"], total["other"]), (1, 1, 2))
        self.assertEqual((total["wins"], total["losses"], total["net_usd"]), (1, 3, "-5.00"))
        self.assertEqual(total["profit_factor"], "0.500000")
        self.assertEqual(total["actual_risk_count"], 2)
        self.assertEqual(total["mean_net_r_for_known_risk"], "-0.275000")
        self.assertEqual(report["coverage"]["exported_open_trades"], 1)
        self.assertIsNone(report["coverage"]["unfilled_candidates"])
        path = report["close_path"]
        self.assertEqual(path["max_drawdown_usd"], "5.00")
        self.assertEqual(path["longest_negative_run"]["trades"], 2)
        self.assertEqual(path["longest_negative_run"]["net_usd"], "-5.00")
        self.assertEqual(report["most_negative_net_trades_on_bucharest_entry_date"], {
            "trades": 2, "dates": ["2026-03-29"],
        })
        breakdown = report["breakdowns"]["Flip delay (bars)"]
        self.assertEqual({key: value["closed"] for key, value in breakdown.items()}, {"0": 1, "5": 1, "Unknown": 2})

    def test_dst_offsets_and_session_boundaries(self):
        schedule = PRESET["behavior"]["inputs"]["schedule"]
        for stamp, expected in {
            "2026-03-29T00:55+00:00": "Outside enabled windows",
            "2026-03-29T01:00+00:00": "W1 04:00–07:15",
            "2026-03-29T04:14+00:00": "W1 04:00–07:15",
            "2026-03-29T04:15+00:00": "Outside enabled windows",
            "2026-10-25T02:00+00:00": "W1 04:00–07:15",
            "2026-10-25T09:00+00:00": "W3 11:00–13:15",
            "2026-10-25T11:15+00:00": "Outside enabled windows",
            "2026-10-25T14:30+00:00": "W2 16:30–23:00",
            "2026-10-25T18:00+00:00": "W2 16:30–23:00",
            "2026-10-25T21:00+00:00": "Outside enabled windows",
        }.items():
            with self.subTest(stamp=stamp):
                self.assertEqual(session_label(datetime.fromisoformat(stamp), schedule), expected)
        zone = ZoneInfo("Europe/Bucharest")
        self.assertEqual(utc_timestamp("2026-10-25 03:15+03:00", zone).hour, 0)
        self.assertEqual(utc_timestamp("2026-10-25 03:15+02:00", zone).hour, 1)
        for ambiguous_or_skipped in ("2026-10-25 03:15", "2026-03-29 03:15"):
            with self.assertRaisesRegex(ValueError, "ambiguous or nonexistent"):
                utc_timestamp(ambiguous_or_skipped, zone)

    def test_duplicate_bad_pair_and_impossible_chronology(self):
        rows = fixture()
        with self.assertRaisesRegex(ValueError, "Duplicate entry"):
            read_trades(encode(rows + [rows[1]]), SAMPLE, PRESET)
        with self.assertRaisesRegex(ValueError, "Exit without entry"):
            read_trades(encode(rows[:1] + rows[2:]), SAMPLE, PRESET)
        cases = (
            ("Type", "Exit short", "Side or size mismatch"),
            ("Net PnL USD", "0", "differs between"),
            ("Date and time", "2026-03-29 00:00", "Exit before entry"),
            ("Date and time", "2026-10-26 00:00", "outside selected dates"),
        )
        for field, value, error in cases:
            with self.subTest(field=field, value=value):
                changed = [{**rows[0], field: value}, *rows[1:]]
                with self.assertRaisesRegex(ValueError, error):
                    read_trades(encode(changed), SAMPLE, PRESET)

    def test_overlap_and_close_ties(self):
        rows = fixture()
        rows[3]["Date and time"] = "2026-03-29T05:09+00:00"
        rows[5]["Date and time"] = "2026-03-30T00:00+00:00"
        report = analyze(read_trades(encode(rows), SAMPLE, PRESET), SAMPLE, PRESET)
        self.assertEqual(report["execution_checks"]["entries_during_prior_filled_position"], 1)
        self.assertEqual(report["execution_checks"]["entries_at_prior_close_timestamp"], 1)
        rows[2]["Date and time"] = "2026-03-29T05:08+00:00"
        rows[3]["Date and time"] = "2026-03-29T05:07+00:00"
        rows[5]["Date and time"] = "2026-03-30T00:00+00:00"
        with self.assertRaisesRegex(ValueError, "UTC close chronology"):
            analyze(read_trades(encode(rows), SAMPLE, PRESET), SAMPLE, PRESET)

    def test_prefix_and_rounding_reconciliation(self):
        rows = fixture()
        prefix = read_trades(encode(rows[:4]), SAMPLE, PRESET)
        self.assertEqual(close_path(prefix, 10000)["longest_negative_run"]["net_usd"], "-5.00")
        for row in rows[4:6]:
            row["Net PnL USD"] = "500"
            row["Cumulative PnL USD"] = "495"
        later = read_trades(encode(rows), SAMPLE, PRESET)
        self.assertEqual(close_path(later[:2], 10000), close_path(prefix, 10000))
        rows[0]["Cumulative PnL USD"] = rows[1]["Cumulative PnL USD"] = "-1.95"
        with self.assertRaisesRegex(ValueError, "cent reconciliation"):
            close_path(read_trades(encode(rows[:4]), SAMPLE, PRESET), 10000)

    def test_cli_and_export_isolation(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            out = folder / "out"
            trade_file = folder / "test.csv"
            trade_file.write_bytes(encode(fixture()))
            sample = folder / "sample.json"
            sample.write_text(json.dumps({**SAMPLE, "export_sha256": digest(trade_file.read_bytes())}))
            preset_file = folder / "preset.json"
            preset = copy.deepcopy(PRESET)
            preset["evidence"]["source_file"] = str(HERE / preset["evidence"]["source_file"])
            preset["appearance"]["show_ut_line"] = not preset["appearance"]["show_ut_line"]
            preset_file.write_text(json.dumps(preset))
            command = [
                sys.executable, str(HERE / "report.py"), "--preset", str(preset_file),
                "--sample", str(sample), "--export", str(trade_file), "--out-dir", str(out),
            ]
            subprocess.run(command, check=True, capture_output=True)
            machine = json.loads((out / "summary.json").read_text())
            self.assertEqual(machine["preset_id"], SAMPLE["preset_id"])
            self.assertIn("Synthetic fixture", (out / "report.md").read_text())
            preset["behavior"]["inputs"]["reward_risk"] = 2
            preset_file.write_text(json.dumps(preset))
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("preset ID mismatch", result.stderr)
            preset_file.write_text(json.dumps(PRESET | {"evidence": preset["evidence"]}))
            trade_file.write_bytes(trade_file.read_bytes() + b"\n")
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("export digest mismatch", result.stderr)
            self.assertEqual(json.loads((out / "summary.json").read_text()), machine)


if __name__ == "__main__":
    unittest.main()
