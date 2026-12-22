"""Loopback-only DT UT analyzer for macOS and other Python 3.10+ systems."""
import argparse
import csv
import io
import json
import os
import re
import secrets
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from local_analyzer import ingest, store as st, ui

DEFAULT_DB = Path.home() / "Library/Application Support/DT UT Analyzer/analysis.sqlite3"
FORM_LIMIT = ingest.MAX_CSV * 3 + 16_384


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, db, phase1_export, phase1_manifest=None):
        self.db = db
        self.phase1_export = phase1_export
        self.phase1_manifest = phase1_manifest
        self.csrf = secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host


class Handler(BaseHTTPRequestHandler):
    server_version = "DT-UT-Local/1"

    def log_message(self, fmt, *args):
        # Raw queries sometimes contain trade IDs. Keep them out of terminal logs.
        return

    def send(self, body, status=200, mime="text/html; charset=utf-8", headers=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        # Chromium can use Origin: null for HTML form navigation with no-referrer.
        # Keep same-origin form provenance while suppressing cross-origin referrers.
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if data:
            self.wfile.write(data)

    def redirect(self, location):
        self.send("", 303, headers={"Location": location})

    def host_allowed(self):
        return self.headers.get_all("Host") == [self.server.host] and self.path.startswith("/") and not self.path.startswith("//")

    def unexpected(self):
        self.send(ui.error_page("The request failed. The write transaction was rolled back."), 500)

    def do_GET(self):
        if not self.host_allowed():
            self.send(ui.error_page("Open the analyzer at its exact loopback URL."), 403)
            return
        try:
            target = urlsplit(self.path)
            params = {k: v[0] for k, v in parse_qs(target.query, max_num_fields=40).items()}
            with st.connect(self.server.db) as conn:
                conn.execute("BEGIN")
                self.get_route(conn, target.path, params)
        except st.Invalid as exc:
            self.send(ui.error_page(str(exc)), 400)
        except ValueError:
            self.send(ui.error_page("Malformed request."), 400)
        except sqlite3.Error:
            self.unexpected()

    def do_POST(self):
        if (not self.host_allowed() or self.headers.get_all("Origin") != [self.server.origin]
                or self.headers.get("Sec-Fetch-Site") not in (None, "same-origin")):
            self.send(ui.error_page("Writes require a form from the same loopback origin."), 403)
            return
        try:
            if self.headers.get_content_type() != "application/x-www-form-urlencoded" or self.headers.get("Transfer-Encoding"):
                self.send(ui.error_page("Unsupported form encoding."), 415)
                return
            sizes = self.headers.get_all("Content-Length") or []
            if len(sizes) != 1 or not sizes[0].isdigit() or len(sizes[0]) > 10:
                self.send(ui.error_page("A valid form length is required."), 411)
                return
            size = int(sizes[0])
            if not 0 < size <= FORM_LIMIT:
                self.send(ui.error_page("Form exceeds the allowed size."), 413)
                return
            form = parse_qs(self.rfile.read(size).decode("utf-8"), keep_blank_values=True,
                            max_num_fields=100, errors="strict")
            token = form.get("csrf", [""])[0]
            if not secrets.compare_digest(token.encode(), self.server.csrf.encode()):
                self.send(ui.error_page("Invalid form token. Reload the analyzer page."), 403)
                return
            values = {k: v[0] for k, v in form.items()}
            with st.connect(self.server.db) as conn, st.write(conn):
                location = self.post_route(conn, urlsplit(self.path).path, values, form)
            self.redirect(location)
        except st.Conflict as exc:
            self.send(ui.error_page(str(exc)), 409)
        except st.Invalid as exc:
            self.send(ui.error_page(str(exc)), 400)
        except (UnicodeError, ValueError):
            self.send(ui.error_page("Malformed form."), 400)
        except (OSError, sqlite3.Error):
            self.unexpected()

    def get_route(self, conn, path, values):
        if path in ("/assets/style.css", "/assets/import.js"):
            file = ui.ASSETS / path.rsplit("/", 1)[1]
            self.send(file.read_bytes(), mime="text/css; charset=utf-8" if file.suffix == ".css" else "text/javascript; charset=utf-8")
            return
        if match := re.fullmatch(r"/trade/(\d{1,15})", path):
            row = st.item(conn, int(match[1]))
            scope = st.dataset(conn, row["dataset_id"])
            self.send(ui.detail_page(conn, scope, row, self.server.csrf))
            return
        if match := re.fullmatch(r"/import/(\d{1,15})", path):
            self.send(ui.batch_page(conn, int(match[1]), self.server.csrf))
            return
        if path not in ("/", "/datasets", "/stats", "/import", "/manual", "/audit.json", "/template.csv", "/features"):
            self.send(ui.error_page("Page not found."), 404)
            return
        all_scopes = conn.execute("""
            SELECT d.*,p.config FROM datasets d JOIN presets p ON p.id=d.preset_id
            ORDER BY CASE d.source_kind WHEN 'tradingview' THEN 0 WHEN 'attested' THEN 1 ELSE 2 END, d.id
        """).fetchall()
        current = values.get("dataset") or (all_scopes[0]["id"] if all_scopes else None)
        scope = st.dataset(conn, current) if current else None
        if path == "/import":
            self.send(ui.import_page(conn, scope, self.server.csrf, self.server.phase1_export is not None))
        elif path == "/datasets" or scope is None:
            self.send(ui.datasets_page(conn, all_scopes, scope, self.server.csrf))
        elif path == "/":
            self.send(ui.list_page(conn, scope, values, self.server.csrf))
        elif path == "/stats":
            self.send(ui.stats_page(conn, scope, values, self.server.csrf))
        elif path == "/features":
            self.send(ui.feature_page(conn, scope, values))
        elif path == "/manual":
            self.send(ui.manual_page(scope, self.server.csrf))
        elif path == "/audit.json":
            exported = json.dumps(st.export_audit(conn, scope), ensure_ascii=False, indent=2)
            self.send(exported, mime="application/json; charset=utf-8",
                      headers={"Content-Disposition": f'attachment; filename="{scope["id"]}-audit.json"'})
        elif path == "/template.csv":
            fields = ",".join(sorted(ingest.REQUIRED) + sorted(ingest.OPTIONAL))
            self.send(fields + "\n", mime="text/csv; charset=utf-8",
                      headers={"Content-Disposition": 'attachment; filename="verified-trade-template.csv"'})

    def post_route(self, conn, path, values, form):
        if path == "/datasets":
            if values.get("attested") != "1":
                raise st.Invalid("Confirm provenance and usage rights")
            scope = st.register_dataset(conn, values.get("id"), values.get("preset_id"), values.get("title"),
                                        "attested", values.get("environment"), values.get("source_ref"),
                                        values.get("provenance"), values.get("rights"), values.get("estimate_mode"))
            return ui.url("/", dataset=scope["id"])
        if path == "/presets":
            config = st.with_rr(st.get_preset(conn, values.get("preset_id")), values.get("ratio"))
            st.register_preset(conn, config)
            return "/datasets"
        if path == "/import/phase1" and self.server.phase1_export is not None:
            batch = ingest.preview_phase1(conn, self.server.phase1_export, self.server.phase1_manifest)
            return f"/import/{batch}"
        if match := re.fullmatch(r"/import/(\d{1,15})/apply", path):
            identifier = int(match[1])
            ingest.apply_import(conn, identifier, self.server.phase1_manifest)
            return f"/import/{identifier}"
        if match := re.fullmatch(r"/trade/(\d{1,15})/review", path):
            identifier = int(match[1])
            revision = st.integer(values.get("revision"), "Review revision", 0, 10**9)
            st.review(conn, identifier, values.get("verdict"), form.get("tag", []), values.get("notes"), revision)
            return f"/trade/{identifier}"
        scope = st.dataset(conn, values.get("dataset"))
        if path == "/manual":
            return f"/trade/{st.manual_setup(conn, scope, values)}"
        if path == "/minimum":
            st.settings(conn, scope, values.get("minimum"))
            return ui.url("/stats", dataset=scope["id"])
        if path == "/import":
            batch = ingest.preview_csv(conn, scope, values.get("body", ""), values.get("verified") == "1")
            return f"/import/{batch}"
        if path == "/import/features":
            batch = ingest.preview_features(conn, scope, values.get("body", ""), values.get("verified") == "1")
            return f"/import/{batch}"
        raise st.Invalid("Unknown write action")


def seed_demo(path):
    if path.expanduser().resolve() == DEFAULT_DB.resolve():
        raise st.Invalid("Choose a separate disposable database for the demo")
    st.initialize(path)
    with st.connect(path) as conn, st.write(conn):
        if conn.execute("SELECT 1 FROM datasets WHERE source_kind!='synthetic' LIMIT 1").fetchone():
            raise st.Invalid("The demo requires a disposable database without real datasets")
        base = st.get_preset(conn, st.FROZEN)
        for ratio, dataset_id in (("1.5", "demo-replay-15r"), ("2", "demo-replay-2r")):
            config = base if ratio == "1.5" else st.with_rr(base, ratio)
            preset = st.register_preset(conn, config)
            scope = st.register_dataset(conn, dataset_id, preset, f"Synthetic Replay · {ratio}R", "synthetic",
                                        "replay", f"fixture-{ratio}", "Deterministic generated fixtures, no market data.",
                                        "Locally generated for functional testing.", "reconstructed")
            stream = io.StringIO()
            writer = csv.DictWriter(stream, fieldnames=sorted(ingest.REQUIRED | ingest.OPTIONAL))
            writer.writeheader()
            start = datetime(2025, 6, 1, 2, tzinfo=timezone.utc)
            for index in range(54 if ratio == "1.5" else 38):
                entry = start + timedelta(days=index)
                after = entry + timedelta(minutes=10)
                short = index % 6 == 5
                reason = "TP" if index % (3 if ratio == "1.5" else 4) == 1 else "SL"
                net = "-0.03" if index % 12 == 1 else "150" if reason == "TP" else "-100"
                writer.writerow({
                    "dataset_id": dataset_id, "preset_id": preset, "environment": "replay",
                    "symbol": "OANDA:XAUUSD", "interval_minutes": 5, "trade_id": f"example-{index+1}",
                    "setup_at": (entry-timedelta(minutes=5)).isoformat(), "fill_at": entry.isoformat(),
                    "precision": "bar", "side": "short" if short else "long",
                    "planned_entry": "2000", "fill_price": "2000.1", "quantity": "10",
                    "stop": "2010" if short else "1990",
                    "target": 2000 + (-1 if short else 1) * int(float(ratio)*10),
                    "close_at": after.isoformat(), "available_at": (after+timedelta(minutes=1)).isoformat(),
                    "outcome": reason, "net_usd": net, "fill_evidence": "Synthetic fill fixture",
                    "outcome_evidence": "Synthetic verified outcome fixture",
                    "session": "W3" if short else "W1", "atr_pct": "0.36" if short else "0.18",
                    "flip_delay": "4" if short else "1", "context_source": "Synthetic observation fixture",
                    "context_at": (entry-timedelta(minutes=6)).isoformat(),
                })
            batch = ingest.preview_csv(conn, scope, stream.getvalue(), True)
            ingest.apply_import(conn, batch)


def backup(source, destination):
    if not source.is_file():
        raise st.Invalid("Source database does not exist")
    uri = source.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as origin:
        if not 1 <= origin.execute("PRAGMA user_version").fetchone()[0] <= st.SCHEMA_VERSION:
            raise st.Invalid("Source is not a supported analyzer database")
        if origin.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise st.Invalid("Source failed SQLite integrity check")
        destination.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        try:
            with closing(sqlite3.connect(destination)) as output:
                origin.backup(output)
                if output.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise st.Invalid("Copy failed SQLite integrity check")
        except BaseException:
            destination.unlink()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="Local SQLite path")
    sub = parser.add_subparsers(dest="action", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--phase1-export", type=Path, help="Local original Phase 1 CSV")
    serve.add_argument("--phase1-manifest", type=Path, help="Local original manifest for the Phase 1 CSV")
    sub.add_parser("demo", help="Seed synthetic examples into a disposable database")
    phase1 = sub.add_parser("import-phase1", help="Preview the exact frozen descriptive export")
    phase1.add_argument("export", type=Path)
    phase1.add_argument("--manifest", type=Path, required=True, help="Local original Phase 1 manifest")
    phase1.add_argument("--apply", action="store_true", help="Explicitly apply after validation")
    save = sub.add_parser("backup")
    save.add_argument("destination", type=Path)
    restore = sub.add_parser("restore")
    restore.add_argument("backup_file", type=Path)
    args = parser.parse_args()
    if args.action == "serve" and bool(args.phase1_export) != bool(args.phase1_manifest):
        parser.error("--phase1-export and --phase1-manifest must be supplied together")
    args.db = args.db.expanduser().resolve()
    # Restrict auxiliary SQLite journals and other files created by this process.
    os.umask(0o077)
    try:
        if args.action == "demo":
            seed_demo(args.db)
            print(f"Synthetic datasets ready in {args.db}")
        elif args.action == "backup":
            backup(args.db, args.destination.expanduser().resolve())
            print(f"SQLite backup written to {args.destination}")
        elif args.action == "restore":
            backup(args.backup_file.expanduser().resolve(), args.db)
            st.initialize(args.db)
            print(f"Restored analyzer database at {args.db}")
        elif args.action == "import-phase1":
            st.initialize(args.db)
            with st.connect(args.db) as conn, st.write(conn):
                batch = ingest.preview_phase1(conn, args.export, args.manifest)
                if args.apply:
                    ingest.apply_import(conn, batch, args.manifest)
                stage = "apply" if args.apply else "preview"
                counts = dict(conn.execute("""
                    SELECT status,COUNT(*) FROM import_rows WHERE import_id=? AND stage=? GROUP BY status
                """, (batch, stage)))
                print(json.dumps({"batch": batch, "stage": stage, "counts": counts}))
        else:
            st.initialize(args.db)
            with LocalServer(args.port, args.db, args.phase1_export, args.phase1_manifest) as server:
                print(f"{server.origin}/ · SQLite {args.db}", flush=True)
                server.serve_forever()
    except KeyboardInterrupt:
        return
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
