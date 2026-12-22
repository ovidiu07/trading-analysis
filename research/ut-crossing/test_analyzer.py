import csv
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from analyzer import Handler, backup, seed_demo
from local_analyzer import ingest, store as st, ui
from report import REQUIRED_COLUMNS, digest

EPOCH = "2025-01-03T00:00:00Z"


def csv_body(rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=sorted(ingest.REQUIRED | ingest.OPTIONAL))
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


class AnalyzerTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "analyzer.sqlite3"
        st.initialize(self.path)
        connection = st.connect(self.path)
        self.conn = connection.__enter__()
        self.addCleanup(connection.__exit__, None, None, None)
        with st.write(self.conn):
            self.scope = self.dataset("synthetic-v1")
            st.settings(self.conn, self.scope, 2)
        self.scope = st.dataset(self.conn, self.scope["id"])

    def dataset(self, name, preset=st.FROZEN, environment="replay", mode="reconstructed"):
        return st.register_dataset(self.conn, name, preset, name, "synthetic", environment,
                                   f"fixture-{name}", "Generated in unit test", "Synthetic", mode)

    def record(self, external="row-1", scope=None, day="2025-01-01", **changed):
        scope = scope or self.scope
        return {
            "dataset_id": scope["id"], "preset_id": scope["preset_id"], "environment": scope["environment"],
            "symbol": "OANDA:XAUUSD", "interval_minutes": "5", "trade_id": external,
            "setup_at": f"{day}T08:55:00Z", "fill_at": f"{day}T09:00:00Z",
            "side": "long", "precision": "bar", "fill_price": "2670.101", "quantity": "10",
            "fill_evidence": "Native fill identity fixture", "close_at": f"{day}T09:05:00Z",
            "available_at": f"{day}T09:06:00Z", "outcome": "TP", "net_usd": "149.50",
            "exit_price": "2685.1", "outcome_evidence": "Verified signed broker export fixture",
            **changed,
        }

    def ingest(self, rows, scope=None):
        with st.write(self.conn):
            identifier = ingest.preview_csv(self.conn, scope or self.scope, csv_body(rows), True)
        with st.write(self.conn):
            ingest.apply_import(self.conn, identifier)
        statuses = [r[0] for r in self.conn.execute(
            "SELECT status FROM import_rows WHERE import_id=? AND stage='apply' ORDER BY row_number", (identifier,))]
        return identifier, statuses

    def snapshot(self, setup):
        row = self.conn.execute("SELECT results FROM snapshots WHERE setup_id=?", (setup,)).fetchone()
        return json.loads(row["results"])

    def test_legacy_import_uses_exact_external_manifest(self):
        raw = io.StringIO(newline="")
        writer = csv.DictWriter(raw, fieldnames=sorted(REQUIRED_COLUMNS | {"Price USD"}))
        writer.writeheader()
        fields = {"Trade number": 1, "Size (qty)": "1", "Net PnL USD": "4.50",
                  "Cumulative PnL USD": "4.50", "Commission USD": ".50"}
        writer.writerow({**fields, "Type": "Entry long", "Date and time": "2025-01-02T09:00:00Z",
                         "Price USD": "2000", "Signal": "UT Long"})
        writer.writerow({**fields, "Type": "Exit long", "Date and time": "2025-01-02T09:05:00Z",
                         "Price USD": "2005", "Signal": "Long TP"})
        trade_export = self.path.with_name("synthetic.csv")
        trade_export.write_bytes(raw.getvalue().encode())
        manifest_path = self.path.with_name("synthetic-manifest.json")
        manifest_bytes = json.dumps({
            "schema_version": 1, "kind": "synthetic", "preset_id": st.FROZEN,
            "export_sha256": digest(trade_export.read_bytes()), "expected_closed_trades": 1,
            "expected_terminal_cumulative_pnl_usd": "4.50", "exported_at": "2025-01-02T09:06:00Z",
            "export_timezone": "UTC", "selected_start_date": "2025-01-02", "selected_end_date": "2025-01-02",
            "provenance": "Synthetic verification fixture",
        }).encode()
        manifest_path.write_bytes(manifest_bytes)
        with self.assertRaisesRegex(st.Invalid, "does not match"):
            ingest.preview_phase1(self.conn, trade_export, manifest_path)

        with patch.object(ingest, "PHASE1_MANIFEST_SHA256", digest(manifest_bytes)):
            with st.write(self.conn):
                batch = ingest.preview_phase1(self.conn, trade_export, manifest_path)
            with self.assertRaisesRegex(st.Invalid, "Configure the original local Phase 1 manifest"):
                ingest.apply_import(self.conn, batch)
            manifest_path.write_bytes(manifest_bytes + b" ")
            with self.assertRaisesRegex(st.Invalid, "does not match"):
                ingest.apply_import(self.conn, batch, manifest_path)
            manifest_path.write_bytes(manifest_bytes)
            with st.write(self.conn):
                ingest.apply_import(self.conn, batch, manifest_path)

        scope = st.dataset(self.conn, st.TV_DATASET)
        self.assertEqual(scope["estimate_mode"], "descriptive")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM outcomes").fetchone()[0], 1)
        self.assertEqual(st.eligible_before(self.conn, scope, st.now(), "bar"), [])

    def test_preview_commit_retry_and_mismatch(self):
        row = self.record()
        with st.write(self.conn):
            batch = ingest.preview_csv(self.conn, self.scope, csv_body([row]), True)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM setups").fetchone()[0], 0)
        with st.write(self.conn):
            ingest.apply_import(self.conn, batch)
            ingest.apply_import(self.conn, batch)
        self.assertEqual(self.ingest([row, {**row, "quantity": "9"}, {**row, "symbol": "OTHER:XAUUSD"},
                                      {**row, "trade_id": "different-id"}, {**row, "outcome": "SL"},
                                      {**row, "close_at": "2025-01-01T90:00:00Z"}])[1],
                         ["duplicate", "conflict", "conflict", "conflict", "conflict", "rejected"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM outcomes").fetchone()[0], 1)
        self.assertEqual(self.conn.execute("SELECT reason FROM outcomes").fetchone()[0], "TP")
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("UPDATE outcomes SET reason='SL'")

    def test_open_then_verified_close_on_manual_setup_and_review_is_independent(self):
        row = self.record()
        setup = {**row, "request_key": "safe-retry"}
        with st.write(self.conn):
            identifier = st.manual_setup(self.conn, self.scope, setup)
            self.assertEqual(st.manual_setup(self.conn, self.scope, setup), identifier)
            st.review(self.conn, identifier, "good", ["Risk placement"], "<script>unsafe</script>", 0)
        self.assertEqual(st.outcome_state(st.item(self.conn, identifier)), "unfilled")
        self.assertIn("&lt;script&gt;unsafe&lt;/script&gt;", ui.detail_page(
            self.conn, self.scope, st.item(self.conn, identifier), "token"))
        closed = {**row, "setup_id": str(identifier), "outcome": "SL", "net_usd": "-100.50"}
        open_row = {**closed, **dict.fromkeys(("close_at", "available_at", "outcome", "net_usd", "exit_price",
                                             "outcome_evidence"), "")}
        self.assertEqual(self.ingest([{**closed, "side": "short"}])[1], ["conflict"])
        self.assertEqual(self.ingest([open_row])[1], ["linked"])
        self.assertEqual(st.outcome_state(st.item(self.conn, identifier)), "open")
        self.assertEqual(self.ingest([closed, closed])[1], ["closed", "duplicate"])
        self.assertEqual(self.snapshot(identifier)["target"]["scope"], "insufficient")
        current = st.item(self.conn, identifier)
        self.assertEqual((current["verdict"], current["reason"]), ("good", "SL"))
        with st.write(self.conn):
            st.review(self.conn, identifier, "not_good", ["Rule adherence"], "Edited", 1)
            with self.assertRaises(st.Conflict):
                st.review(self.conn, identifier, "clear", [], "", 1)
            st.review(self.conn, identifier, "clear", [], "", 2)
        recovered = self.path.with_name("restored.sqlite")
        backup(self.path, recovered)
        st.initialize(recovered)
        with st.connect(recovered) as restored:
            revisions = restored.execute("SELECT verdict FROM reviews ORDER BY revision")
            self.assertEqual([r[0] for r in revisions], ["good", "not_good", None])
            self.assertEqual(st.item(restored, identifier)["reason"], "SL")

    def test_context_two_denominators_fallback_and_freeze(self):
        context = {"session": "W1", "atr_pct": "0.10", "flip_delay": "1",
                   "context_source": "Recorded decision context"}
        first = self.record("a", **context, context_at="2025-01-01T08:54:00Z", net_usd="-0.05")
        second = self.record("b", day="2025-01-02", **context, context_at="2025-01-02T08:54:00Z",
                             outcome="OTHER", net_usd="50")
        third = self.record("c", day="2025-01-03", outcome="SL", net_usd="-50", side="short")
        self.assertEqual(self.ingest([first, second, third])[1], ["imported"]*3)
        row = {"setup_at": "2025-01-05T09:00:00Z", "side": "long", "precision": "bar",
               **context, "context_at": "2025-01-05T08:59:00Z"}
        with st.write(self.conn):
            identifier = st.manual_setup(self.conn, self.scope, row)
            fallback = st.manual_setup(self.conn, self.scope, {**row, "side": "short", "atr_pct": "0.25"})
        frozen = self.snapshot(identifier)
        self.assertEqual((frozen["target"]["scope"], frozen["target"]["hits"], frozen["target"]["n"]),
                         ("pooled", 1, 2))
        self.assertEqual((frozen["net"]["scope"], frozen["net"]["hits"], frozen["net"]["n"]),
                         ("context", 1, 2))
        self.assertEqual(self.snapshot(fallback)["net"]["scope"], "pooled")
        self.assertEqual(st.context_bucket("W1", "0.10", 2), "W1/medium/1-2")
        self.assertEqual(st.context_bucket("W1", "0.25", 3), "W1/high/3+")
        self.ingest([self.record("backfill", day="2025-01-04", outcome="SL", net_usd="-100")])
        self.assertEqual(self.snapshot(identifier), frozen)

    def test_future_outcome_availability_and_same_bar(self):
        rows = [self.record("known", day="2025-01-01"),
                self.record("delayed", day="2025-01-02", available_at="2025-01-03T09:07:00Z"),
                self.record("closing", day="2025-01-03", available_at="2025-01-03T09:05:00Z")]
        self.assertEqual(self.ingest(rows)[1], ["imported"]*3)
        row = {"setup_at": "2025-01-03T09:07:00Z", "side": "long", "precision": "second"}
        with st.write(self.conn):
            exact = st.manual_setup(self.conn, self.scope, row)
            later = st.manual_setup(self.conn, self.scope, {**row, "setup_at": "2025-01-03T09:10:00Z"})
        self.assertEqual(self.snapshot(exact)["target"]["n"], 1)
        self.assertEqual(self.snapshot(later)["target"]["n"], 3)
        self.assertEqual(self.snapshot(exact)["target"]["scope"], "insufficient")

    def test_live_receipt_and_distinct_rr_lanes(self):
        with st.write(self.conn):
            live = self.dataset("live", environment="live", mode="live")
            base = st.get_preset(self.conn, st.FROZEN)
            two = st.register_preset(self.conn, st.with_rr(base, "2.0"))
            lane2 = self.dataset("lane-2r", preset=two)
        self.assertNotEqual(two, st.FROZEN)
        old_time = st.parse_stamp("2025-01-02T12:00Z", "old")
        with patch.object(st, "now", return_value=old_time):
            self.assertEqual(self.ingest([self.record(scope=live)], live)[1], ["imported"])
        act = {"setup_at": "2025-01-02T11:00:00Z", "side": "long", "precision": "second"}
        with st.write(self.conn):
            late = st.manual_setup(self.conn, live, act)
            separate = st.manual_setup(self.conn, lane2, act)
        self.assertEqual(self.snapshot(late)["net"]["n"], 0)
        self.assertEqual(self.snapshot(separate)["net"]["n"], 0)
        self.assertEqual(st.stats(self.conn, live, None)["known_net"], 1)
        self.assertEqual(st.stats(self.conn, lane2, None)["known_net"], 0)

    def test_bucharest_dst_and_missing_net_break_streak(self):
        for stamp in ("2026-03-29 03:15", "2026-10-25 03:15"):
            with self.assertRaisesRegex(st.Invalid, "ambiguous or nonexistent"):
                st.parse_stamp(stamp, "event")
        self.assertEqual(st.parse_stamp("2026-10-25 03:15+02:00", "event") -
                         st.parse_stamp("2026-10-25 03:15+03:00", "event"), 3600)
        with self.assertRaisesRegex(st.Invalid, "explicit UTC offset"):
            st.parse_stamp("2026-10-25 12:00", "verified", True)
        self.ingest([self.record("a", net_usd="-10", outcome="TP"),
                     self.record("b", day="2025-01-02", net_usd="", outcome="UNKNOWN"),
                     self.record("c", day="2025-01-03", net_usd="-20", outcome="SL")])
        s = st.stats(self.conn, self.scope, None)
        self.assertEqual((s["max"], s["current"], s["unknown_net"], s["profitable"]), (1, 1, 1, 0))

    def test_demo_cannot_seed_real_scopes_and_backup_no_overwrite(self):
        with st.write(self.conn):
            st.register_dataset(self.conn, "real", st.FROZEN, "Real", "attested", "historical",
                                "supplied", "Provenance", "Rights evidence", "descriptive")
        with self.assertRaisesRegex(st.Invalid, "without real datasets"):
            seed_demo(self.path)
        with self.assertRaises(FileExistsError):
            backup(self.path, self.path)

    def test_rejects_cross_origin_and_rebound_host_before_routing(self):
        class Fake:
            path = "/manual"
            def __init__(self, host, origin):
                self.server = type("Server", (), {"origin": "http://127.0.0.1:8765", "host": "127.0.0.1:8765"})()
                self.headers = type("Headers", (), {"get_all": lambda self, k: [dict(Host=host, Origin=origin)[k]],
                                                    "get": lambda self, k: None})()
            def send(self, body, status):
                self.status = status
            host_allowed = Handler.host_allowed
        for host, origin in [("127.0.0.1:8765", "https://example.com"),
                             ("rebind.test:8765", "http://127.0.0.1:8765")]:
            request = Fake(host, origin)
            Handler.do_POST(request)
            self.assertEqual(request.status, 403)


if __name__ == "__main__":
    unittest.main()
