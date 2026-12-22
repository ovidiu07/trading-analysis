"""SQLite storage and time-scoped descriptive analytics."""
import copy
import json
import math
import os
import re
import sqlite3
import time
from collections import Counter, defaultdict
from contextlib import contextmanager, closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

from report import BUCHAREST, WEEKDAYS, digest, preset_id, session_label, utc_timestamp

ROOT = Path(__file__).resolve().parents[1]
FROZEN = "dt-ut-crossing:2054e7fd35df70287086e49181fa1fedd43909568ea8736ee943659b01f62105"
TV_DATASET = "tv-v7-15r-entire-20261221"
SCHEMA_VERSION = 3
EXIT_REASONS = ("TP", "SL", "OTHER", "UNKNOWN")
TAG_CHOICES = (
    "Setup quality", "Schedule context", "Risk placement", "Execution quality",
    "Market context", "Rule adherence", "Data issue", "Other",
)
CONTEXT_SESSIONS = ("W1", "W2", "W3", "W4", "outside")
STAMP = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?")
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9:_.-]{0,119}")

SCHEMA = """
CREATE TABLE presets (
    id TEXT PRIMARY KEY, config TEXT NOT NULL, created_at INTEGER NOT NULL
);
CREATE TABLE datasets (
    id TEXT PRIMARY KEY, preset_id TEXT NOT NULL REFERENCES presets,
    title TEXT NOT NULL, source_kind TEXT NOT NULL
        CHECK (source_kind IN ('tradingview', 'synthetic', 'attested')),
    environment TEXT NOT NULL CHECK (environment IN ('historical', 'replay', 'live')),
    source_ref TEXT NOT NULL, provenance TEXT NOT NULL, rights_evidence TEXT NOT NULL,
    estimate_mode TEXT NOT NULL CHECK (estimate_mode IN ('descriptive', 'reconstructed', 'live')),
    created_at INTEGER NOT NULL,
    UNIQUE (preset_id, environment, source_kind, source_ref)
);
CREATE TABLE preferences (
    dataset_id TEXT PRIMARY KEY REFERENCES datasets,
    min_sample INTEGER NOT NULL CHECK (min_sample BETWEEN 1 AND 100000)
);
CREATE TABLE imports (
    id INTEGER PRIMARY KEY, dataset_id TEXT NOT NULL REFERENCES datasets,
    source TEXT NOT NULL, sha256 TEXT NOT NULL, payload TEXT,
    created_at INTEGER NOT NULL, applied_at INTEGER
);
CREATE TABLE import_rows (
    import_id INTEGER NOT NULL REFERENCES imports, stage TEXT NOT NULL CHECK (stage IN ('preview', 'apply')),
    row_number INTEGER NOT NULL, record_key TEXT NOT NULL, status TEXT NOT NULL,
    detail TEXT NOT NULL, PRIMARY KEY (import_id, stage, row_number)
);
CREATE TABLE setups (
    id INTEGER PRIMARY KEY, dataset_id TEXT NOT NULL REFERENCES datasets,
    origin TEXT NOT NULL CHECK (origin IN ('manual', 'import')),
    captured_at INTEGER NOT NULL, activation_at INTEGER NOT NULL,
    side TEXT NOT NULL CHECK (side IN ('long', 'short')),
    precision TEXT NOT NULL CHECK (precision IN ('bar', 'second')),
    planned_entry TEXT, stop TEXT, target TEXT, setup_context TEXT NOT NULL,
    session TEXT, atr_pct TEXT, flip_delay INTEGER, context_at INTEGER, context_source TEXT,
    context_key TEXT
);
CREATE INDEX setup_scope ON setups(dataset_id, activation_at DESC, id DESC);
CREATE TABLE fills (
    setup_id INTEGER PRIMARY KEY REFERENCES setups, dataset_id TEXT NOT NULL REFERENCES datasets,
    source_trade_id TEXT NOT NULL, fill_at INTEGER NOT NULL,
    fill_price TEXT NOT NULL, quantity TEXT NOT NULL, evidence TEXT NOT NULL,
    recorded_at INTEGER NOT NULL, import_id INTEGER REFERENCES imports,
    UNIQUE (dataset_id, source_trade_id)
);
CREATE TABLE outcomes (
    setup_id INTEGER PRIMARY KEY REFERENCES fills(setup_id), close_at INTEGER NOT NULL,
    available_at INTEGER NOT NULL CHECK (available_at >= close_at),
    reason TEXT NOT NULL CHECK (reason IN ('TP', 'SL', 'OTHER', 'UNKNOWN')),
    net_usd TEXT, exit_price TEXT, evidence TEXT NOT NULL,
    recorded_at INTEGER NOT NULL, import_id INTEGER REFERENCES imports
);
CREATE TABLE snapshots (
    setup_id INTEGER PRIMARY KEY REFERENCES setups, frozen_at INTEGER NOT NULL,
    cutoff INTEGER NOT NULL, threshold INTEGER NOT NULL, results TEXT NOT NULL, policy TEXT NOT NULL
);
CREATE TABLE reviews (
    setup_id INTEGER NOT NULL REFERENCES setups, revision INTEGER NOT NULL,
    recorded_at INTEGER NOT NULL, verdict TEXT CHECK (verdict IN ('good','not_good')),
    tags TEXT NOT NULL, notes TEXT NOT NULL, PRIMARY KEY (setup_id, revision)
);
CREATE TABLE audit (
    id INTEGER PRIMARY KEY, recorded_at INTEGER NOT NULL,
    dataset_id TEXT REFERENCES datasets, event TEXT NOT NULL, subject TEXT NOT NULL, detail TEXT NOT NULL
);
"""


class Invalid(ValueError):
    pass


class Conflict(Invalid):
    pass


def now():
    return int(time.time())


def canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def prepare_file(path):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return
    os.close(fd)


@contextmanager
def connect(path):
    with closing(sqlite3.connect(path, isolation_level=None, timeout=15)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn


@contextmanager
def write(conn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def initialize(path):
    prepare_file(path)
    with connect(path) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        # Use the same writer lock for version checks and migration.
        with write(conn):
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        conn.execute(statement)
                for table in ("presets", "datasets", "setups", "fills", "outcomes", "snapshots", "reviews", "audit", "import_rows"):
                    for action in ("UPDATE", "DELETE"):
                        conn.execute(f"""
                            CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table}
                            BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END
                        """)
                conn.execute("PRAGMA user_version = 1")
                version = 1
            if version == 1:
                conn.execute("""
                    CREATE TABLE manual_requests (
                        dataset_id TEXT NOT NULL REFERENCES datasets,
                        request_key TEXT NOT NULL, sha256 TEXT NOT NULL,
                        setup_id INTEGER NOT NULL REFERENCES setups,
                        PRIMARY KEY(dataset_id,request_key)
                    )
                """)
                conn.execute("CREATE INDEX fills_scope_time ON fills(dataset_id,fill_at)")
                conn.execute("PRAGMA user_version = 2")
                version = 2
            if version == 2:
                from local_analyzer.features import MIGRATION
                for statement in MIGRATION.split(";"):
                    if statement.strip():
                        conn.execute(statement)
                for table in ("feature_lanes", "feature_events", "feature_setups", "feature_results", "feature_predictions"):
                    for action in ("UPDATE", "DELETE"):
                        conn.execute(f"""
                            CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table}
                            BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END
                        """)
                conn.execute("PRAGMA user_version = 3")
            elif version != SCHEMA_VERSION:
                raise Invalid(f"Unsupported database schema version {version}")
            frozen = json.loads((ROOT / "preset-v1.json").read_text())
            source = ROOT / frozen["evidence"]["source_file"]
            if preset_id(frozen) != FROZEN or digest(source.read_bytes()) != frozen["behavior"]["source"]["sha256"]:
                raise Invalid("The Phase 1 preset or frozen Pine fails its digest check")
            register_preset(conn, frozen["behavior"])
            register_preset(conn, with_rr(frozen["behavior"], "2"))


def register_preset(conn, config):
    identifier = preset_id({"behavior": config})
    conn.execute("INSERT OR IGNORE INTO presets VALUES (?,?,?)", (identifier, canonical(config), now()))
    return identifier


def with_rr(config, value):
    rr = number(value, "RR", positive=True)
    if not Decimal("0.1") <= Decimal(rr) <= 100:
        raise Invalid("RR must be between 0.1 and 100")
    ratio = float(rr)
    if Decimal(str(ratio)) != Decimal(rr):
        raise Invalid("RR precision cannot be represented in the preset")
    changed = copy.deepcopy(config)
    changed["inputs"]["reward_risk"] = int(ratio) if ratio.is_integer() else ratio
    return changed


def get_preset(conn, identifier):
    row = conn.execute("SELECT config FROM presets WHERE id=?", (identifier,)).fetchone()
    if row is None:
        raise Invalid("Unknown preset")
    return json.loads(row["config"])


def dataset(conn, identifier):
    row = conn.execute("""
        SELECT d.*, p.config, pref.min_sample FROM datasets d JOIN presets p ON p.id=d.preset_id
        JOIN preferences pref ON pref.dataset_id=d.id WHERE d.id=?
    """, (identifier,)).fetchone()
    if row is None:
        raise Invalid("Unknown dataset")
    result = dict(row)
    result["config"] = json.loads(result["config"])
    return result


def audit(conn, dataset_id, event, subject, detail):
    conn.execute("INSERT INTO audit(recorded_at,dataset_id,event,subject,detail) VALUES (?,?,?,?,?)",
                 (now(), dataset_id, event, str(subject), canonical(detail)))


def register_dataset(conn, identifier, preset, title, source_kind, environment, source_ref, provenance, rights_evidence, mode):
    identifier = key(identifier, "Dataset ID")
    get_preset(conn, preset)
    title = clean(title, "Dataset title", 100, required=True)
    source_ref = clean(source_ref, "Unique source reference", 250, required=True)
    provenance = clean(provenance, "Provenance", 2000, required=True)
    rights_evidence = clean(rights_evidence, "Usage rights evidence", 2000, required=True)
    if environment not in ("historical", "replay", "live"):
        raise Invalid("Invalid environment")
    if mode not in ("descriptive", "reconstructed", "live") or (mode == "live") != (
        environment == "live" and mode != "descriptive"
    ):
        raise Invalid("Choose live estimates only in the live environment, or reconstructed in historical/replay")
    if source_kind == "tradingview":
        if preset != FROZEN or identifier != TV_DATASET or environment != "historical" or mode != "descriptive":
            raise Invalid("TradingView imports are limited to the matched Phase 1 descriptive lane")
    elif source_kind not in ("attested", "synthetic"):
        raise Invalid("Invalid source type")
    values = (identifier, preset, title, source_kind, environment, source_ref, provenance, rights_evidence, mode)
    existing = conn.execute("""
        SELECT id,preset_id,title,source_kind,environment,source_ref,provenance,rights_evidence,estimate_mode
        FROM datasets WHERE id=? OR (preset_id=? AND environment=? AND source_kind=? AND source_ref=?)
    """, (identifier, preset, environment, source_kind, source_ref)).fetchall()
    if existing:
        if len(existing) == 1 and tuple(existing[0]) == values:
            return dataset(conn, identifier)
        raise Conflict("Dataset ID or source lineage is already registered with different details")
    conn.execute("INSERT INTO datasets VALUES (?,?,?,?,?,?,?,?,?,?)", (*values, now()))
    conn.execute("INSERT INTO preferences VALUES (?,30)", (identifier,))
    audit(conn, identifier, "dataset_registered", identifier, {"preset": preset, "mode": mode})
    return dataset(conn, identifier)


def settings(conn, scope, min_sample):
    threshold = integer(min_sample, "Minimum sample", 1, 100000)
    if scope["min_sample"] != threshold:
        conn.execute("UPDATE preferences SET min_sample=? WHERE dataset_id=?", (threshold, scope["id"]))
        audit(conn, scope["id"], "minimum_changed", scope["id"], {"from": scope["min_sample"], "to": threshold})


def clean(value, label, limit, required=False):
    value = str(value or "").strip()
    if len(value) > limit or "\x00" in value or (required and not value):
        raise Invalid(f"{label} must contain {'1–' if required else 'at most '}{limit} characters")
    return value


def key(value, label):
    value = clean(value, label, 120, True)
    if not KEY.fullmatch(value):
        raise Invalid(f"{label} must use letters, numbers, colon, dot, dash or underscore")
    return value


def integer(value, label, low, high):
    try:
        parsed = int(value)
    except (ValueError, TypeError) as exc:
        raise Invalid(f"{label} must be a whole number") from exc
    if not low <= parsed <= high:
        raise Invalid(f"{label} must be between {low} and {high}")
    return parsed


def number(value, label, positive=False):
    value = str(value or "").strip()
    if not value:
        if positive:
            raise Invalid(f"{label} must be positive")
        return None
    if len(value) > 40 or not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", value):
        raise Invalid(f"Invalid decimal for {label}")
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise Invalid(f"Invalid decimal for {label}") from exc
    if abs(parsed) > 10**12 or parsed.as_tuple().exponent < -12 or (positive and parsed <= 0):
        raise Invalid(f"{label} out of range")
    return format(parsed.normalize(), "f") if parsed else "0"


def price(value, label):
    return number(value, label, positive=True) if str(value or "").strip() else None


def parse_stamp(value, label, require_offset=False):
    value = str(value or "").strip()
    if not STAMP.fullmatch(value):
        raise Invalid(f"{label} needs YYYY-MM-DD HH:MM[:SS] with an optional UTC offset")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise Invalid(f"{label} is not a valid date/time") from exc
    if require_offset and parsed.tzinfo is None:
        raise Invalid(f"{label} in a verified CSV requires an explicit UTC offset or Z")
    try:
        instant = utc_timestamp(parsed.isoformat(), BUCHAREST)
    except ValueError as exc:
        raise Invalid(f"{label}: {exc}") from exc
    return int(instant.timestamp())


def local(epoch):
    return datetime.fromtimestamp(epoch, BUCHAREST).isoformat(sep=" ", timespec="seconds") if epoch is not None else "—"


def utc(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds") if epoch is not None else None


def day_bound(value, next_day=False):
    try:
        day = date.fromisoformat(value) + timedelta(days=next_day)
        return int(datetime.combine(day, datetime.min.time(), BUCHAREST).timestamp())
    except (ValueError, OverflowError) as exc:
        raise Invalid("Invalid Bucharest calendar date") from exc


def order_fields(row):
    side = str(row.get("side", "")).lower()
    if side not in ("long", "short"):
        raise Invalid("Side must be long or short")
    precision = row.get("precision")
    if precision not in ("bar", "second"):
        raise Invalid("Timing precision must be bar or second")
    return side, precision, *(price(row.get(k), k.replace("_", " ")) for k in ("planned_entry", "stop", "target"))


def check_precision(epoch, precision, scope):
    if precision == "bar" and epoch % (60 * scope["config"]["chart"]["interval_minutes"]):
        raise Invalid("A bar-precision activation/fill/close must be on the preset bar grid")


def context_bucket(session, atr, delay):
    if session is None or atr is None or delay is None:
        return None
    vol = Decimal(atr)
    vol_bin = "low" if vol < Decimal(".10") else "medium" if vol < Decimal(".25") else "high"
    delay_bin = "0" if delay == 0 else "1-2" if delay <= 2 else "3+"
    return f"{session}/{vol_bin}/{delay_bin}"


def context_fields(row, scope, activation=None, fill=None, require_offset=False):
    session = (row.get("session") or "").strip() or None
    atr = number(row.get("atr_pct"), "ATR percent")
    raw_delay = (row.get("flip_delay") or "").strip()
    low, high = scope["config"]["inputs"]["flip_delay_bars_inclusive"]
    delay = integer(raw_delay, "UT flip delay", low, high) if raw_delay else None
    stamp = (row.get("context_at") or "").strip()
    source = clean(row.get("context_source"), "Context source", 500)
    if session is not None and session not in CONTEXT_SESSIONS:
        raise Invalid("Choose a known decision-time session")
    if atr is not None and not Decimal(0) <= Decimal(atr) <= 100:
        raise Invalid("ATR percent must be between 0 and 100")
    context_at = None
    has_fields = any(value is not None for value in (session, atr, delay))
    if activation is not None and has_fields:
        context_at = parse_stamp(stamp, "Context timestamp", require_offset)
        if not source or context_at > activation or (fill is not None and context_at >= fill):
            raise Invalid("Context needs provenance and must be known by setup time and strictly before a fill")
        if scope["source_kind"] == "tradingview":
            raise Invalid("The Phase 1 export contains no verified setup context")
    elif stamp or source:
        raise Invalid("Context provenance requires at least one decision-time field")
    return session, atr, delay, context_at, source or None, context_bucket(session, atr, delay)


def create_setup(conn, scope, row, origin, activation, captured_at, context=""):
    side, precision, *fields = order_fields(row)
    check_precision(activation, precision, scope)
    decision = context_fields(row, scope, activation, require_offset=origin == "import")
    cur = conn.execute("""
        INSERT INTO setups(dataset_id,origin,captured_at,activation_at,side,precision,planned_entry,stop,target,setup_context,
                           session,atr_pct,flip_delay,context_at,context_source,context_key)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (scope["id"], origin, captured_at, activation, side, precision, *fields, context, *decision))
    return cur.lastrowid


def eligible_before(conn, scope, cutoff, precision, freeze_time=None):
    if scope["estimate_mode"] == "descriptive" or not cutoff:
        return []
    bar_seconds = 60 * scope["config"]["chart"]["interval_minutes"]
    live = scope["estimate_mode"] == "live"
    cutoff = min(cutoff, freeze_time or now()) if live else cutoff
    bar = cutoff // bar_seconds
    rows = conn.execute("""
        SELECT s.side,s.context_key,
               SUM(CASE WHEN o.reason='TP' THEN 1 ELSE 0 END) AS tp,
               SUM(CASE WHEN o.reason IN ('TP','SL') THEN 1 ELSE 0 END) AS targets_n,
               SUM(CASE WHEN CAST(o.net_usd AS REAL)>0 THEN 1 ELSE 0 END) AS profitable,
               COUNT(o.net_usd) AS net_n
        FROM outcomes o JOIN setups s ON s.id=o.setup_id
        WHERE s.dataset_id=? AND o.close_at<? AND o.available_at<?
        AND (? IS NULL OR o.recorded_at<?)
        AND ((s.precision='second' AND ?='second')
             OR (o.close_at/? < ? AND o.available_at/? < ? AND (? IS NULL OR o.recorded_at/? < ?)))
        GROUP BY s.side,s.context_key
    """, (scope["id"], cutoff, cutoff, cutoff if live else None, cutoff, precision,
          bar_seconds, bar, bar_seconds, bar, cutoff if live else None, bar_seconds, bar))
    return rows.fetchall()


def rates(rows, side, threshold, context_key=None):
    results = {}
    side_rows = [r for r in rows if r["side"] == side]
    context_rows = [r for r in side_rows if context_key and r["context_key"] == context_key]
    for metric, successes, denominator in (
        ("target", "tp", "targets_n"), ("net", "profitable", "net_n"),
    ):
        cohorts = [(label, sum(r[successes] for r in cohort), sum(r[denominator] for r in cohort))
                   for label, cohort in (("context", context_rows), (side, side_rows), ("pooled", rows))]
        scope, hits, sample = next(((label, hits, n) for label, hits, n in cohorts if n >= threshold),
                                   ("insufficient", cohorts[-1][1], cohorts[-1][2]))
        results[metric] = {"scope": scope, "hits": hits, "n": sample, "context_key": context_key,
                           "context_n": cohorts[0][2], "side_n": cohorts[1][2], "pooled_n": cohorts[2][2]}
    return results


def wilson(tp, n):
    if not n:
        return None
    p = tp / n
    z = 1.959963984540054
    den = 1 + z*z/n
    center = (p + z*z/(2*n)) / den
    margin = z * math.sqrt(p*(1-p)/n + z*z/(4*n*n)) / den
    return max(0, center-margin), min(1, center+margin)


def freeze(conn, scope, setup_id, captured_at):
    setup = conn.execute("SELECT activation_at,side,precision,origin,context_key FROM setups WHERE id=?", (setup_id,)).fetchone()
    if scope["estimate_mode"] == "descriptive":
        obs = {name: {"scope": "disabled"} for name in ("target", "net")}
    elif scope["estimate_mode"] == "live" and setup["origin"] == "import":
        # An after-the-fact import is not a recorded activation-time estimate.
        obs = {name: {"scope": "not_captured"} for name in ("target", "net")}
    else:
        rows = eligible_before(conn, scope, setup["activation_at"], setup["precision"], captured_at)
        obs = rates(rows, setup["side"], scope["min_sample"], setup["context_key"])
    conn.execute("INSERT INTO snapshots VALUES (?,?,?,?,?,?)",
                 (setup_id, captured_at, setup["activation_at"], scope["min_sample"],
                  canonical(obs), "empirical-cohorts-v1"))


def manual_setup(conn, scope, row):
    captured = now()
    activation = parse_stamp(row.get("setup_at"), "Setup timestamp")
    if scope["environment"] != "historical" and activation > captured:
        raise Invalid("Setup events cannot be later than the current clock")
    if scope["source_kind"] == "tradingview":
        raise Invalid("Register manual Replay setups in a separate Replay dataset")
    context = clean(row.get("context"), "Known setup context", 2000)
    request_key = row.get("request_key")
    if request_key:
        request_key = key(request_key, "Manual request key")
        sha = digest(canonical((activation, order_fields(row), context,
                               context_fields(row, scope, activation))).encode("utf-8"))
        prior = conn.execute("SELECT setup_id,sha256 FROM manual_requests WHERE dataset_id=? AND request_key=?",
                             (scope["id"], request_key)).fetchone()
        if prior is not None:
            if prior["sha256"] != sha:
                raise Conflict("This registration was already used. Open a new setup form.")
            return prior["setup_id"]
    identifier = create_setup(conn, scope, row, "manual", activation, captured, context)
    freeze(conn, scope, identifier, captured)
    if request_key:
        conn.execute("INSERT INTO manual_requests VALUES (?,?,?,?)", (scope["id"], request_key, sha, identifier))
    audit(conn, scope["id"], "manual_setup", identifier, {"activation_utc": utc(activation)})
    return identifier


def review(conn, setup_id, verdict, tags, notes, expected_rev):
    instance = conn.execute("SELECT dataset_id FROM setups WHERE id=?", (setup_id,)).fetchone()
    if instance is None:
        raise Invalid("Setup not found")
    if verdict not in ("good", "not_good", "clear"):
        raise Invalid("Choose Good, Not good or clear")
    tags = sorted(set(tags))
    if not set(tags).issubset(TAG_CHOICES):
        raise Invalid("Unrecognized reason tag")
    notes = clean(notes, "Review notes", 4000)
    latest = conn.execute("SELECT COALESCE(MAX(revision),0) FROM reviews WHERE setup_id=?", (setup_id,)).fetchone()[0]
    if latest != expected_rev:
        raise Conflict("This review was edited elsewhere. Reload the trade before saving.")
    revision = latest + 1
    conn.execute("INSERT INTO reviews VALUES (?,?,?,?,?,?)",
                 (setup_id, revision, now(), None if verdict == "clear" else verdict,
                  canonical([] if verdict == "clear" else tags), "" if verdict == "clear" else notes))
    audit(conn, instance["dataset_id"], "review", setup_id, {"revision": revision, "action": verdict})


ITEM_SQL = """
    SELECT s.*,f.source_trade_id,f.fill_at,f.fill_price,f.quantity,f.evidence AS fill_evidence,
           o.close_at,o.available_at,o.reason,o.net_usd,o.exit_price,o.evidence AS outcome_evidence,
           o.recorded_at AS outcome_recorded_at,
           r.revision,r.verdict,r.tags,r.notes
    FROM setups s LEFT JOIN fills f ON f.setup_id=s.id LEFT JOIN outcomes o ON o.setup_id=s.id
    LEFT JOIN reviews r ON r.setup_id=s.id AND r.revision=(SELECT MAX(revision) FROM reviews WHERE setup_id=s.id)
"""


def item(conn, identifier):
    trade = conn.execute(ITEM_SQL + " WHERE s.id=?", (identifier,)).fetchone()
    if trade is None:
        raise Invalid("Setup not found")
    return trade


def items(conn, scope, filters, page):
    where = ["s.dataset_id=?"]
    params = [scope["id"]]
    if filters.get("side") in ("long", "short"):
        where.append("s.side=?")
        params.append(filters["side"])
    status = filters.get("status")
    if status in EXIT_REASONS:
        where.append("o.reason=?")
        params.append(status)
    elif status == "open":
        where.append("f.setup_id IS NOT NULL AND o.setup_id IS NULL")
    elif status == "unfilled":
        where.append("f.setup_id IS NULL")
    state = filters.get("review")
    if state == "unreviewed":
        where.append("r.verdict IS NULL")
    elif state == "reviewed":
        where.append("r.verdict IS NOT NULL")
    elif state in ("good", "not_good"):
        where.append("r.verdict=?")
        params.append(state)
    if filters.get("from"):
        where.append("s.activation_at>=?")
        params.append(day_bound(filters["from"]))
    if filters.get("to"):
        where.append("s.activation_at<?")
        params.append(day_bound(filters["to"], True))
    if q := filters.get("q", "").strip()[:120]:
        where.append("(CAST(s.id AS TEXT)=? OR instr(lower(f.source_trade_id),lower(?))>0)")
        params.extend((q, q))
    selector = " WHERE " + " AND ".join(where)
    count = conn.execute("SELECT COUNT(*) FROM (" + ITEM_SQL + selector + ")", params).fetchone()[0]
    rows = conn.execute(ITEM_SQL + selector + " ORDER BY s.activation_at DESC,s.id DESC LIMIT 50 OFFSET ?",
                        (*params, (page-1)*50)).fetchall()
    return rows, count


def outcome_state(row):
    return row["reason"] or ("open" if row["source_trade_id"] else "unfilled")


def stats(conn, scope, cutoff, context_key=None):
    # Descriptive counts can include this lane's verified history but respect the chosen cutoff.
    as_of = now() if cutoff is None else cutoff
    observed = conn.execute("""
        SELECT s.side,s.activation_at,f.fill_at,o.reason,o.net_usd,o.close_at,s.id
        FROM outcomes o JOIN fills f ON f.setup_id=o.setup_id JOIN setups s ON s.id=o.setup_id
        WHERE f.dataset_id=? AND o.close_at<? AND (?='tradingview' OR o.available_at<?)
        AND (?!='live' OR o.recorded_at<? OR ? IS NULL)
        ORDER BY o.close_at,s.id
    """, (scope["id"], as_of, scope["source_kind"], as_of, scope["environment"], as_of, cutoff)).fetchall()
    counts = Counter(row["reason"] for row in observed)
    net = Decimal(0)
    current = longest = unknown_net = profitable = 0
    by_day = Counter()
    groups = {name: defaultdict(Counter) for name in ("Side", "Entry weekday", "Entry year", "Entry window")}
    schedule = scope["config"]["inputs"]["schedule"]
    for row in observed:
        entry = datetime.fromtimestamp(row["fill_at"], BUCHAREST)
        buckets = (row["side"], WEEKDAYS[entry.weekday()], str(entry.year), session_label(entry, schedule))
        for groups_by_name, group in zip(groups.values(), buckets):
            groups_by_name[group][row["reason"]] += 1
        if row["net_usd"] is None:
            unknown_net += 1
            current = 0
        else:
            amount = Decimal(row["net_usd"])
            net += amount
            profitable += amount > 0
            current = current + 1 if amount < 0 else 0
            longest = max(longest, current)
            if amount < 0:
                by_day[entry.date().isoformat()] += 1
    worst = max(by_day.values(), default=0)
    eligible = eligible_before(conn, scope, as_of, "second")
    return {"counts": counts, "net": str(net), "unknown_net": unknown_net, "current": current,
            "profitable": profitable, "known_net": len(observed) - unknown_net,
            "max": longest, "day_losses": worst, "loss_dates": sorted(k for k, v in by_day.items() if v == worst),
            "groups": groups, "rates": {s: rates(eligible, s, scope["min_sample"], context_key) for s in ("long", "short")},
            "cutoff": as_of}


def review_summary(conn, scope):
    return conn.execute("""
        SELECT COALESCE(r.verdict,'unreviewed') AS judgment,
               COALESCE(o.reason,CASE WHEN f.setup_id IS NULL THEN 'unfilled' ELSE 'open' END) AS outcome,
               COUNT(*) AS n FROM setups s LEFT JOIN fills f ON f.setup_id=s.id
        LEFT JOIN outcomes o ON o.setup_id=s.id LEFT JOIN reviews r ON r.setup_id=s.id
          AND r.revision=(SELECT MAX(revision) FROM reviews WHERE setup_id=s.id)
        WHERE s.dataset_id=? GROUP BY judgment,outcome ORDER BY judgment,outcome
    """, (scope["id"],)).fetchall()


def export_audit(conn, scope):
    identifier = scope["id"]
    def collect(sql):
        return [dict(row) for row in conn.execute(sql, (identifier,))]
    return {
        "schema_version": 1, "purpose": "Local audit and review backup. TradingView records are descriptive only and excluded from training use.",
        "activation_time_basis": ("Source fill timestamp; original setup time unavailable"
                                  if scope["source_kind"] == "tradingview" else "Registered decision timestamp"),
        "dataset": scope,
        "setups": collect("SELECT * FROM setups WHERE dataset_id=? ORDER BY id"),
        "fills": collect("SELECT * FROM fills WHERE dataset_id=? ORDER BY setup_id"),
        "outcomes": collect("SELECT o.* FROM outcomes o JOIN fills f USING(setup_id) WHERE f.dataset_id=? ORDER BY setup_id"),
        "snapshots": collect("SELECT p.* FROM snapshots p JOIN setups s ON s.id=p.setup_id WHERE s.dataset_id=? ORDER BY setup_id"),
        "reviews": collect("SELECT r.* FROM reviews r JOIN setups s ON s.id=r.setup_id WHERE s.dataset_id=? ORDER BY r.setup_id,revision"),
        "feature_events": collect("SELECT * FROM feature_events WHERE dataset_id=? ORDER BY event_at,event_id"),
        "feature_setups": collect("SELECT * FROM feature_setups WHERE dataset_id=? ORDER BY setup_id"),
        "feature_results": collect("SELECT f.* FROM feature_results f JOIN setups s ON s.id=f.setup_id WHERE s.dataset_id=? ORDER BY setup_id"),
        "feature_predictions": collect("SELECT p.* FROM feature_predictions p JOIN setups s ON s.id=p.setup_id WHERE s.dataset_id=? ORDER BY setup_id"),
        "imports": collect("SELECT id,source,sha256,created_at,applied_at FROM imports WHERE dataset_id=? ORDER BY id"),
        "import_rows": collect("SELECT r.* FROM import_rows r JOIN imports i ON i.id=r.import_id WHERE i.dataset_id=? ORDER BY import_id,stage,row_number"),
        "audit": collect("SELECT * FROM audit WHERE dataset_id=? ORDER BY id"),
        "timestamps": "Integer UTC epoch seconds",
    }
