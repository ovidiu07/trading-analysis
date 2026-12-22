"""Explicit, previewed imports with stable trade IDs and append-only evidence."""
import csv
import io
import json
from pathlib import Path

from report import analyze, digest, read_trades
from local_analyzer import store as st
from local_analyzer import features as ft

REQUIRED = {
    "dataset_id", "preset_id", "environment", "symbol", "interval_minutes", "trade_id",
    "setup_at", "side", "precision", "fill_at", "fill_price", "quantity", "fill_evidence",
    "close_at", "available_at", "outcome", "net_usd", "exit_price", "outcome_evidence",
}
OPTIONAL = {
    "setup_id", "planned_entry", "stop", "target", "session", "atr_pct", "flip_delay",
    "context_at", "context_source",
}
MAX_CSV = 5 * 1024 * 1024
PHASE1_MANIFEST_SHA256 = "d2cf226033e25cfe8977ec740bc7de741bbe810a23af0134faec8148445bdea7"


def phase1_records(path, manifest_path):
    if manifest_path is None:
        raise st.Invalid("Configure the original local Phase 1 manifest before importing or applying a preview")
    manifest_bytes = manifest_path.read_bytes()
    if digest(manifest_bytes) != PHASE1_MANIFEST_SHA256:
        raise st.Invalid("The local manifest does not match the original Phase 1 manifest")
    manifest = json.loads(manifest_bytes)
    preset = json.loads((st.ROOT / "preset-v1.json").read_text())
    raw = path.read_bytes()
    if digest(raw) != manifest["export_sha256"] or manifest["preset_id"] != st.FROZEN:
        raise st.Invalid("The CSV is not the exact Phase 1 matched export")
    trades = read_trades(raw, manifest, preset)
    checks = analyze(trades, manifest, preset)["execution_checks"]
    if checks["entries_during_prior_filled_position"]:
        raise st.Conflict("The phase 1 report shows overlapping fills")
    by_leg = {(int(row["Trade number"]), row["Type"].split()[0]): row for row in
              csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))}
    def record(trade):
        entry = by_leg[trade.number, "Entry"]
        close = by_leg.get((trade.number, "Exit"), {})
        result = {
            "dataset_id": st.TV_DATASET, "preset_id": st.FROZEN, "environment": "historical",
            "symbol": "OANDA:XAUUSD", "interval_minutes": "5", "trade_id": f"tv-{trade.number}",
            "setup_at": trade.entry.isoformat(), "fill_at": trade.entry.isoformat(),
            "side": trade.side, "precision": "bar", "fill_price": entry["Price USD"],
            "quantity": entry["Size (qty)"], "fill_evidence": f"Matched Strategy Tester trade {trade.number}",
        }
        if trade.close is not None:
            result.update({
                "close_at": trade.close.isoformat(), "outcome": trade.outcome.upper(),
                "available_at": manifest["exported_at"], "net_usd": str(trade.net),
                "exit_price": close["Price USD"], "outcome_evidence":
                    f"Native exit comment {close['Signal'] or '(blank)'} from matched export",
            })
        return result
    return manifest, [record(trade) for trade in trades]


def records_from_csv(body):
    reader = csv.DictReader(io.StringIO(body.removeprefix("\ufeff"), newline=""), strict=True)
    names = reader.fieldnames or []
    if not REQUIRED.issubset(names) or len(names) != len(set(names)) or set(names) - REQUIRED - OPTIONAL:
        raise st.Invalid("CSV columns differ from the documented verified trade schema")
    return list(reader)


def new_import(conn, dataset_id, source, sha, payload):
    cur = conn.execute("INSERT INTO imports(dataset_id,source,sha256,payload,created_at) VALUES (?,?,?,?,?)",
                       (dataset_id, source, sha, payload, st.now()))
    return cur.lastrowid


def check_bounds(scope, row):
    chart = scope["config"]["chart"]
    expected = (scope["id"], scope["preset_id"], scope["environment"], chart["symbol"], str(chart["interval_minutes"]))
    supplied = tuple(str(row.get(name, "")).strip() for name in
                     ("dataset_id", "preset_id", "environment", "symbol", "interval_minutes"))
    if supplied != expected:
        raise st.Conflict("Dataset, preset, environment, symbol or interval does not match the selected scope")


def order_match(setup, order, context, activation, attach_manual=False):
    side, precision, planned, stop, target = order
    if (setup["side"], setup["precision"], setup["activation_at"]) != (side, precision, activation):
        raise st.Conflict("Existing setup side, activation timestamp or precision differs")
    for field, value in (("planned_entry", planned), ("stop", stop), ("target", target),
                         *zip(("session", "atr_pct", "flip_delay", "context_at", "context_source", "context_key"), context)):
        if attach_manual and value is None:
            continue
        if setup[field] != value:
            raise st.Conflict(f"Existing setup {field} differs; evidence cannot rewrite known-at-entry values")


def import_record(conn, scope, row, import_id, received, trusted_tv=False, feature_link=False, paired_close=None):
    if None in row or None in row.values():
        raise st.Invalid("CSV row has extra or missing cells")
    check_bounds(scope, row)
    if not feature_link and conn.execute("SELECT 1 FROM feature_lanes WHERE dataset_id=?", (scope["id"],)).fetchone():
        raise st.Conflict("Feature datasets accept execution evidence through UT4 events only")
    external_id = st.key(row.get("trade_id"), "Stable source trade ID")
    activation = st.parse_stamp(row.get("setup_at"), "Setup timestamp", True)
    fill_at = st.parse_stamp(row.get("fill_at"), "Fill timestamp", True)
    order = st.order_fields(row)
    side, precision, *_ = order
    st.check_precision(activation, precision, scope)
    if not feature_link:
        st.check_precision(fill_at, precision, scope)
    if fill_at < activation or fill_at > received:
        raise st.Invalid("Fill must be at or after the setup and already have occurred")
    context = st.context_fields(row, scope, activation, fill_at, True)
    fill = (fill_at, st.number(row.get("fill_price"), "Fill price", True),
            st.number(row.get("quantity"), "Quantity", True),
            st.clean(row.get("fill_evidence"), "Fill evidence", 1000, True))
    close_at = None
    outcome = None
    if row.get("close_at", "").strip():
        close_at = st.parse_stamp(row["close_at"], "Close timestamp", True)
        availability = st.parse_stamp(row.get("available_at"), "Outcome available timestamp", True)
        if not feature_link:
            st.check_precision(close_at, precision, scope)
        if not fill_at <= close_at <= availability <= received:
            raise st.Invalid("Expected fill ≤ close ≤ evidence available ≤ receipt")
        reason = row.get("outcome", "").strip().upper()
        if reason not in st.EXIT_REASONS:
            raise st.Invalid("Closed outcome must be TP, SL, OTHER or UNKNOWN")
        outcome = (close_at, availability, reason, st.number(row.get("net_usd"), "After-cost net USD"),
                   st.price(row.get("exit_price"), "Exit price"),
                   st.clean(row.get("outcome_evidence"), "Outcome verification evidence", 1000, True))
    elif any(row.get(k, "").strip() for k in ("outcome", "available_at", "net_usd", "exit_price", "outcome_evidence")):
        raise st.Invalid("Open fill cannot carry outcome fields")

    attached = row.get("setup_id", "").strip()
    manual_id = st.integer(attached, "Manual setup ID", 1, 2**63-1) if attached else None
    existing = conn.execute("SELECT * FROM fills WHERE dataset_id=? AND source_trade_id=?",
                            (scope["id"], external_id)).fetchone()
    setup_id = None
    if existing is not None:
        setup_id = existing["setup_id"]
        if manual_id is not None and manual_id != setup_id:
            raise st.Conflict("This source trade ID is already bound to another setup")
        if tuple(existing[k] for k in ("fill_at", "fill_price", "quantity", "evidence")) != fill:
            raise st.Conflict("Conflicting fill or fill evidence for this stable source trade ID")
        known = conn.execute("SELECT * FROM setups WHERE id=?", (setup_id,)).fetchone()
        order_match(known, order, context, activation, attach_manual=known["origin"] == "manual")
        saved = conn.execute("SELECT * FROM outcomes WHERE setup_id=?", (setup_id,)).fetchone()
        if saved is not None and outcome is not None:
            if tuple(saved[k] for k in ("close_at", "available_at", "reason", "net_usd", "exit_price", "evidence")) != outcome:
                raise st.Conflict("Conflicting terminal outcome or evidence; original retained")
        if saved is not None or outcome is None:
            return ("duplicate", "Identical evidence already recorded" if saved or outcome else "Open fill already recorded"), None
    elif manual_id is not None:
        known = conn.execute("SELECT * FROM setups WHERE id=?", (manual_id,)).fetchone()
        if known is None or known["dataset_id"] != scope["id"] or (known["origin"] != "manual" and not feature_link):
            raise st.Conflict("The explicit link does not identify a manual setup in this dataset")
        if conn.execute("SELECT 1 FROM fills WHERE setup_id=?", (manual_id,)).fetchone():
            raise st.Conflict("The manual setup is already linked to another fill")
        order_match(known, order, context, activation, attach_manual=True)
        if known["context_at"] is not None and known["context_at"] >= fill_at:
            raise st.Conflict("The registered decision context was not captured strictly before the fill")
        setup_id = manual_id

    if not trusted_tv:
        # Same-timestamp alternative IDs cannot safely be treated as independent fills.
        interval_end = close_at if paired_close is None else paired_close
        if conn.execute("""
            SELECT 1 FROM fills f LEFT JOIN outcomes o USING(setup_id) WHERE f.dataset_id=?
            AND f.setup_id!=? AND (f.fill_at=? OR (
                (? IS NULL OR f.fill_at<?) AND (o.close_at IS NULL OR o.close_at>?)
            )) LIMIT 1
        """, (scope["id"], setup_id or 0, fill_at, interval_end, interval_end, fill_at)).fetchone():
            raise st.Conflict("Ambiguous same-timestamp fill or overlap in this one-position dataset")

    created = None
    if setup_id is None:
        setup_id = created = st.create_setup(conn, scope, row, "import", activation, received)
    if existing is None:
        conn.execute("INSERT INTO fills VALUES (?,?,?,?,?,?,?,?,?)", (setup_id, scope["id"], external_id, *fill, received, import_id))
    if outcome is not None:
        conn.execute("INSERT INTO outcomes VALUES (?,?,?,?,?,?,?,?,?)", (setup_id, *outcome, received, import_id))
    if existing is not None:
        status = "closed", "Added verified outcome to existing fill"
    elif manual_id is not None:
        status = "linked", "Explicit manual setup linked to verified " + ("closed trade" if outcome else "open fill")
    elif outcome is not None:
        status = "imported", "Added verified fill and closed outcome"
    else:
        status = "open", "Added verified fill without an exit"
    return status, created


def process(conn, scope, import_id, records, trusted_tv):
    received = st.now()
    results, created = [], []
    for index, row in enumerate(records, 1):
        record = str(row.get("trade_id", ""))[:120]
        conn.execute("SAVEPOINT import_row")
        try:
            (status, detail), created_id = import_record(conn, scope, row, import_id, received, trusted_tv)
        except st.Invalid as exc:
            conn.execute("ROLLBACK TO import_row")
            status = "conflict" if isinstance(exc, st.Conflict) else "rejected"
            detail, created_id = str(exc), None
        finally:
            conn.execute("RELEASE import_row")
        if created_id is not None:
            created.append(created_id)
        results.append((index, record, status, detail))
    # A matched batch is one reconstruction. Only prior-available closes qualify for
    # each new record. Existing activation snapshots are never recomputed on retry.
    for setup_id in created:
        st.freeze(conn, scope, setup_id, received)
    return results


def store_results(conn, import_id, stage, results):
    conn.executemany("INSERT INTO import_rows VALUES (?,?,?,?,?,?)",
                     ((import_id, stage, *row) for row in results))


def preview_csv(conn, scope, body, verified):
    if scope["source_kind"] not in ("attested", "synthetic"):
        raise st.Invalid("Use the exact Phase 1 manifest import for TradingView")
    if not verified:
        raise st.Invalid("Confirm the CSV lineage, outcome evidence, timestamps and usage rights")
    if len(body.encode("utf-8")) > MAX_CSV:
        raise st.Invalid("Maximum CSV size is 5 MiB")
    try:
        records = records_from_csv(body)
    except csv.Error as exc:
        raise st.Invalid(f"Malformed CSV: {exc}") from exc
    if not records:
        raise st.Invalid("The CSV contains no records")
    identifier = new_import(conn, scope["id"], "verified_csv", digest(body.encode("utf-8")), body)
    preview_records(conn, scope, identifier, records, False)
    return identifier


def preview_phase1(conn, path, manifest_path):
    manifest, records = phase1_records(path, manifest_path)
    scope = st.register_dataset(conn, st.TV_DATASET, st.FROZEN, "TradingView · Phase 1 entire history",
                                "tradingview", "historical", manifest["export_sha256"], manifest["provenance"],
                                "Local descriptive reporting and manual audit only. No predictive training, tuning or testing.",
                                "descriptive")
    identifier = new_import(conn, scope["id"], "phase1_manifest", manifest["export_sha256"], str(path.resolve()))
    preview_records(conn, scope, identifier, records, True)
    return identifier


def preview_features(conn, scope, body, verified):
    if not verified:
        raise st.Invalid("Confirm the feature run, preset, evidence and usage rights")
    if len(body.encode("utf-8")) > MAX_CSV:
        raise st.Invalid("Maximum feature upload is 5 MiB. Use shorter capture windows.")
    records, coverage = ft.log_capture(body)
    if not records:
        raise st.Invalid("The capture contains no feature events")
    identifier = new_import(conn, scope["id"], "feature_events_v1", digest(body.encode("utf-8")), body)
    conn.execute("SAVEPOINT feature_preview")
    try:
        results = feature_batch(conn, scope, identifier, records)
    finally:
        conn.execute("ROLLBACK TO feature_preview")
        conn.execute("RELEASE feature_preview")
    store_results(conn, identifier, "preview", results)
    st.audit(conn, scope["id"], "feature_previewed", identifier, {"records": len(results), "coverage": coverage})
    return identifier


def preview_records(conn, scope, identifier, records, tv):
    conn.execute("SAVEPOINT preview")
    try:
        results = process(conn, scope, identifier, records, tv)
    finally:
        conn.execute("ROLLBACK TO preview")
        conn.execute("RELEASE preview")
    store_results(conn, identifier, "preview", results)
    st.audit(conn, scope["id"], "import_previewed", identifier, {"records": len(results)})


def apply_import(conn, identifier, phase1_manifest=None):
    batch = conn.execute("SELECT * FROM imports WHERE id=?", (identifier,)).fetchone()
    if batch is None:
        raise st.Invalid("Import not found")
    if batch["applied_at"] is not None:
        return
    scope = st.dataset(conn, batch["dataset_id"])
    tv = batch["source"] == "phase1_manifest"
    if tv:
        manifest, records = phase1_records(Path(batch["payload"]), phase1_manifest)
        if batch["sha256"] != manifest["export_sha256"]:
            raise st.Conflict("Phase 1 import no longer matches its preview")
    else:
        if digest(batch["payload"].encode("utf-8")) != batch["sha256"]:
            raise st.Conflict("CSV payload no longer matches its preview")
        records = (ft.log_records(batch["payload"]) if batch["source"] == "feature_events_v1"
                   else records_from_csv(batch["payload"]))
    results = (feature_batch(conn, scope, identifier, records) if batch["source"] == "feature_events_v1"
               else process(conn, scope, identifier, records, tv))
    store_results(conn, identifier, "apply", results)
    conn.execute("UPDATE imports SET applied_at=?,payload=NULL WHERE id=?", (st.now(), identifier))
    st.audit(conn, scope["id"], "import_applied", identifier, {"records": len(results)})


def feature_batch(conn, scope, batch, events):
    received = st.now()
    results, setups = {}, []
    closes = {}
    for index, event in enumerate(events):
        if isinstance(event, dict) and event.get("kind") == "close" and isinstance(event.get("id"), str):
            closes.setdefault(event["id"], index)
    for index, event in enumerate(events):
        if index in results:
            continue
        pairing = closes.get(event.get("id")) if (isinstance(event, dict) and event.get("kind") == "fill"
                                                   and isinstance(event.get("id"), str)) else None
        paired = pairing is not None and pairing > index and pairing not in results
        conn.execute("SAVEPOINT feature_event")
        try:
            end = ft.stamp(events[pairing].get("at"), "Paired close time") if paired else None
            status, detail, setup_id = feature_event(conn, scope, batch, received, event, paired_close=end)
            if paired:
                close_status, close_detail, _ = feature_event(conn, scope, batch, received, events[pairing])
                if close_status not in ("duplicate", "closed"):
                    raise st.Conflict(close_detail)
                results[pairing] = (close_status, close_detail)
        except st.Invalid as exc:
            conn.execute("ROLLBACK TO feature_event")
            status = "conflict" if isinstance(exc, st.Conflict) else "rejected"
            detail, setup_id = str(exc), None
            if paired:
                results[pairing] = (status, "Paired evidence rejected atomically. " + detail)
        finally:
            conn.execute("RELEASE feature_event")
        if setup_id is not None:
            setups.append(setup_id)
        results[index] = (status, detail)
    for setup_id in setups:
        st.freeze(conn, scope, setup_id, received)
        ft.freeze(conn, scope, setup_id, received)
    return [(index + 1, str(event.get("id", ""))[:120] if isinstance(event, dict) else "", *results[index])
            for index, event in enumerate(events)]


def feature_event(conn, scope, batch, received, event, paired_close=None):
    producer, seconds = ft.envelope(event, scope)
    at = ft.stamp(event.get("at"), "Event time")
    if at > received:
        raise st.Invalid("Cannot import an event from the future")
    key = st.key(event.get("id"), "Stable feature ID")
    kind = event.get("kind")
    if kind not in ("cross", "drop", "setup", "fill", "close", "orphan"):
        raise st.Invalid("Unknown feature event kind")
    lane = conn.execute("SELECT producer FROM feature_lanes WHERE dataset_id=?", (scope["id"],)).fetchone()
    if lane is not None and lane["producer"] != producer:
        raise st.Conflict("Feature producers cannot be mixed in one dataset")
    if lane is None and conn.execute("SELECT 1 FROM fills WHERE dataset_id=?", (scope["id"],)).fetchone():
        raise st.Conflict("Register a new feature dataset instead of mixing earlier imports and UT4 events")
    event_id = f"{kind}:{key}"
    payload = st.canonical(event)
    prior = conn.execute("SELECT payload FROM feature_events WHERE dataset_id=? AND event_id=?",
                         (scope["id"], event_id)).fetchone()
    if prior is not None:
        if prior["payload"] != payload:
            raise st.Conflict("Immutable feature event differs for this ID")
        return "duplicate", "Identical feature event already recorded", None

    setup_id = None
    if kind in ("cross", "drop"):
        side = event.get("side")
        cross_at = ft.stamp(event.get("cross_ms"), "Cross time")
        if side not in (-1, 1) or key != ft.setup_key(event["symbol"], seconds, side, cross_at*1000, 0):
            raise st.Conflict("Cross ID and crossing time differ")
        if kind == "cross":
            bar = ft.candle(event.get("bar"), side, seconds, at)
            if bar["close_ms"] != at*1000 or cross_at != at:
                raise st.Invalid("Cross event requires its actual completed crossing bar")
        elif at < cross_at or event.get("reason") not in ("expired", "invalid_flip"):
            raise st.Invalid("Unknown cross expiry or invalidation")
        status, detail = "imported", "Recorded candidate " + kind
    elif kind == "orphan":
        if producer != "tradingview" or type(event.get("trade")) is not int:
            raise st.Invalid("Unlinked closure requires a native source trade index")
        status, detail = "unmatched", "Native closure lacks an observed linked fill. No outcome inserted."
    elif kind == "setup":
        data = ft.snapshot(event, scope, at, seconds)
        cross_id = ft.setup_key(event["symbol"], seconds, data["side"], data["cross"]["close_ms"], 0)
        captured_cross = conn.execute("SELECT payload FROM feature_events WHERE dataset_id=? AND event_id=?",
                                      (scope["id"], f"cross:{cross_id}")).fetchone()
        if captured_cross and json.loads(captured_cross["payload"])["bar"] != event["cross"]:
            raise st.Conflict("Confirmation's crossing candle disagrees with the original capture")
        side = "long" if data["side"] == 1 else "short"
        plan = data["plan"]
        setup_id = st.create_setup(conn, scope, {
            "side": side, "precision": "bar", "planned_entry": ft.scalar(plan["entry"]),
            "stop": ft.scalar(plan["stop"]), "target": ft.scalar(plan["target"]),
        }, "import", at, received, "Versioned feature capture")
        conn.execute("INSERT INTO feature_setups VALUES (?,?,?,?,?,?,?)",
                     (setup_id, scope["id"], key, ft.PROFILE, producer, data["status"], st.canonical(data)))
        status, detail = "imported", "Recorded closed-bar confirmation and crossing snapshot"
    else:
        status, detail = feature_execution(conn, scope, batch, received, event, key, kind, at, paired_close)
        if status == "unmatched":
            # Keep the attempt in import_rows, so a preceding capture can unlock a retry.
            return status, detail, None
    conn.execute("INSERT OR IGNORE INTO feature_lanes VALUES (?,?)", (scope["id"], producer))
    conn.execute("INSERT INTO feature_events VALUES (?,?,?,?,?,?,?,?)",
                 (scope["id"], event_id, key, kind, at, received, batch, payload))
    return status, detail, setup_id


def feature_execution(conn, scope, batch, received, event, key, kind, at, paired_close=None):
    saved = conn.execute("""
        SELECT s.*,fs.status,fs.payload,fs.producer FROM feature_setups fs JOIN setups s ON s.id=fs.setup_id
        WHERE fs.dataset_id=? AND fs.setup_key=?
    """, (scope["id"], key)).fetchone()
    if saved is None and kind == "close" and event["source"] == "tradingview":
        return "unmatched", "Closure has no setup in this capture. Import the preceding window, then retry."
    if saved is None or saved["status"] != "submitted" or saved["producer"] != event["source"]:
        raise st.Conflict("Execution requires the exact submitted setup in this source lane")
    data = json.loads(saved["payload"])
    if event.get("side") != data["side"]:
        raise st.Conflict("Execution side disagrees with the setup")
    serial = event.get("trade")
    if type(serial) is not int or serial < 0:
        raise st.Invalid("Execution requires the source trade index")
    assert kind in ("fill", "close")
    initial = event
    if kind == "close":
        lookup = conn.execute("SELECT payload FROM feature_events WHERE dataset_id=? AND event_id=?",
                              (scope["id"], f"fill:{key}")).fetchone()
        if lookup is None:
            raise st.Conflict("Close has no matching fill event")
        initial = json.loads(lookup["payload"])
        if initial["trade"] != serial:
            raise st.Conflict("Close has a different native trade index")
    entry_price = ft.real(initial.get("price"), "Fill price", False)
    quantity = ft.real(initial.get("qty"), "Fill size", False)
    if entry_price <= 0 or quantity <= 0:
        raise st.Invalid("Fill price and size must be positive")
    risk = ft.real(initial.get("risk_usd"), "Actual initial cash risk")
    if risk is not None and risk <= 0:
        raise st.Invalid("Actual initial cash risk must be positive")
    actual_stop = ft.real(initial.get("stop"), "Actual stop")
    actual_target = ft.real(initial.get("target"), "Actual target")
    plan = data["plan"]
    if actual_stop is not None and abs(actual_stop-plan["stop"]) > plan["tick"]/2 + 1e-8:
        raise st.Conflict("The actual initial stop conflicts with the frozen bracket")
    if risk is not None:
        if actual_stop is None:
            raise st.Invalid("A fill-risk denominator needs the initial stop")
        expected = data["side"] * (entry_price-actual_stop) * quantity * plan["point_value"]
        if expected <= 0 or abs(risk-expected) > max(.01, 1e-6 * expected):
            raise st.Conflict("Actual fill-stop risk does not reconcile to fill, size and point value")
    if actual_target is not None and (actual_stop is None or
            abs(actual_target - (entry_price + plan["rr"]*(entry_price-actual_stop))) > plan["tick"]/2 + 1e-8):
        raise st.Conflict("Actual target disagrees with the fill-derived RR bracket")

    fill_at = ft.stamp(initial["at"], "Actual fill time")
    linked = {
        "dataset_id": scope["id"], "preset_id": scope["preset_id"], "environment": scope["environment"],
        "symbol": initial["symbol"], "interval_minutes": str(initial["seconds"]//60), "trade_id": key,
        "setup_id": str(saved["id"]), "setup_at": st.utc(saved["activation_at"]),
        "side": saved["side"], "precision": "bar", "fill_at": st.utc(fill_at),
        "fill_price": ft.scalar(entry_price), "quantity": ft.scalar(quantity),
        "planned_entry": saved["planned_entry"] or "", "stop": saved["stop"] or "", "target": saved["target"] or "",
        "fill_evidence": f"{initial['source']} · verified event {serial}",
    }
    details = None
    if kind == "close":
        close_px = ft.real(event.get("price"), "Exit price", False)
        if close_px <= 0 or ft.real(event.get("qty"), "Exit quantity", False) != quantity:
            raise st.Conflict("Exit price or size cannot close the recorded position")
        available = (received if event["source"] == "tradingview"
                     else ft.stamp(event.get("available"), "Outcome availability"))
        native = st.clean(event.get("reason"), "Exit evidence", 120, True)
        if event["source"] == "tradingview":
            reason = {f"{saved['side'].title()} TP": "TP", f"{saved['side'].title()} SL": "SL"}.get(native, "OTHER")
        else:
            reason = event.get("outcome")
            if reason not in st.EXIT_REASONS:
                raise st.Invalid("Authorized outcome needs TP, SL, OTHER or UNKNOWN")
        ambiguous = event.get("both_touched") is True and event.get("order_verified") is not True
        if ambiguous:
            reason = "UNKNOWN"
        gross = ft.real(event.get("gross"), "Gross P&L")
        net = ft.real(event.get("net"), "After-cost net P&L")
        fees = ft.real(event.get("commission"), "Commission")
        extra = ft.real(event.get("explicit_other_cost"), "Additional explicit execution cost")
        if fees is not None and fees < 0 or extra is not None and extra < 0:
            raise st.Invalid("Explicit costs must be nonnegative")
        if gross is not None:
            theoretical = data["side"] * (close_px - entry_price) * plan["point_value"] * quantity
            if abs(gross-theoretical) > max(.02, abs(theoretical)*1e-6):
                raise st.Conflict("Gross USD disagrees with executed prices and size")
        if all(x is not None for x in (net, gross, fees)) and abs(net - gross + fees + (extra or 0)) > .02:
            raise st.Conflict("After-cost net USD fails gross and explicit-cost reconciliation")
        mfe, mae = (ft.real(event.get(name), name) for name in ("mfe", "mae"))
        mfe = abs(mfe) if mfe is not None else None
        mae = abs(mae) if mae is not None else None
        milestones = {}
        for tag in ("hit_05r", "hit_1r"):
            observed = event.get(tag)
            if observed is not None:
                seconds_to_hit = ft.stamp(observed, tag) - fill_at
                if event.get("order_verified") is not True or not 0 <= seconds_to_hit < at - fill_at:
                    raise st.Invalid("Excursion milestones need ordered evidence strictly before exit")
                milestones[tag] = seconds_to_hit
        linked.update({"close_at": st.utc(at), "available_at": st.utc(available), "outcome": reason,
                       "net_usd": ft.scalar(net), "exit_price": ft.scalar(close_px),
                       "outcome_evidence": native + (" · unresolved TP/SL order" if ambiguous else "")})
        details = {
            "execution": "emulator" if event["source"] == "tradingview" else event["source"],
            "gross_usd": gross, "net_usd": net, "commission_usd": fees,
            "additional_explicit_cost_usd": extra, "spread_usd": ft.real(event.get("spread_usd"), "Spread"),
            "slippage_usd": ft.real(event.get("slippage_usd"), "Slippage"),
            "actual_stop": actual_stop, "actual_target": actual_target,
            "initial_risk_usd": risk, "net_r": ft.ratio(net, risk), "duration_s": at - fill_at,
            "gap_from_planned_entry_usd": entry_price - plan["entry"],
            "risk_minus_plan_usd": ft.delta(risk, plan["planned_cash_stop"]),
            "mfe_usd": mfe, "mae_usd": mae, "mfe_r": ft.ratio(mfe, risk), "mae_r": ft.ratio(mae, risk),
            "excursion_evidence": "Native closed-trade excursion; intrabar execution is emulator-dependent"
                if event["source"] == "tradingview" else event.get("excursion_evidence") or "Not supplied",
            "milestones_elapsed_s": milestones, "same_bar_unresolved": ambiguous,
        }
    result, _ = import_record(conn, scope, linked, batch, received, feature_link=True, paired_close=paired_close)
    if details is not None:
        details["close_path_at_receipt"] = ft.close_path(conn, scope, saved["id"], at)
        conn.execute("INSERT INTO feature_results VALUES (?,?,?)",
                     (saved["id"], ft.scalar(details["net_r"]) or None, st.canonical(details)))
    return result
