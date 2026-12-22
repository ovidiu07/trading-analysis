"""Escaped server-rendered pages, with local CSS and a file-to-text convenience."""
import json
import secrets
from collections import Counter
from decimal import Decimal
from html import escape
from pathlib import Path
from urllib.parse import urlencode

from local_analyzer import features as ft, store as st

ASSETS = Path(__file__).parent
LABELS = {
    "good": "Good", "not_good": "Not good", "unreviewed": "Unreviewed", "reviewed": "Reviewed",
    "open": "Open", "unfilled": "Unfilled", "OTHER": "Other", "UNKNOWN": "Unknown",
}
METRICS = {"target": "Target before stop", "net": "Net profitable after costs"}


def e(value):
    return escape(str(value if value is not None else "—"), quote=True)


def url(path, **filters):
    valid = {key: value for key, value in filters.items() if value is not None and value != ""}
    return path + ("?" + urlencode(valid) if valid else "")


def a(label, path, **filters):
    return f'<a href="{e(url(path, **filters))}">{e(label)}</a>'


def text_input(name, label, value="", *, required=False, placeholder="", type_="text", step=None):
    flags = " required" if required else ""
    if step:
        flags += f' step="{e(step)}"'
    return (
        f'<label>{e(label)}<input name="{e(name)}" type="{e(type_)}" '
        f'value="{e(value)}" placeholder="{e(placeholder)}"{flags}></label>'
    )


def select(name, label, options, value=""):
    opts = "".join(f'<option value="{e(key)}"{" selected" if key == value else ""}>{e(text)}</option>'
                   for key, text in options)
    return f'<label>{e(label)}<select name="{e(name)}">{opts}</select></label>'


def box(name, label, value="", required=False):
    return f'<label>{e(label)}<textarea name="{e(name)}" rows="3"{" required" if required else ""}>{e(value)}</textarea></label>'


def hidden(values):
    return "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k, v in values.items())


def post(path, csrf, body, **values):
    return f'<form method="post" action="{e(path)}">{hidden({"csrf": csrf, **values})}{body}</form>'


def button(label, secondary=False):
    return f'<button type="submit"{" class=secondary" if secondary else ""}>{e(label)}</button>'


def table(head, rows, empty="No records in this view."):
    headers = "".join(f"<th scope=col>{e(x)}</th>" for x in head)
    body = "".join("<tr>" + "".join(f"<td>{x}</td>" for x in row) + "</tr>" for row in rows)
    if not body:
        body = f'<tr><td colspan="{len(head)}" class="empty">{e(empty)}</td></tr>'
    return f'<div class=table-wrap><table><thead><tr>{headers}</tr></thead><tbody>{body}</tbody></table></div>'


def chip(value):
    if value is None:
        value = "unreviewed"
    return f'<span class="chip {e(value.lower())}">{e(LABELS.get(value, value))}</span>'


def time_display(value):
    if value is None:
        return "—"
    return f'<time datetime="{e(st.utc(value))}">{e(st.local(value))}</time>'


def money(value):
    if value is None:
        return "—"
    amount = Decimal(value)
    return ("−" if amount < 0 else "") + f"${abs(amount):,.2f}"


def rr(config):
    return str(config["inputs"]["reward_risk"]) + "R"


def layout(title, main, scope=None):
    args = {"dataset": scope["id"]} if scope else {}
    nav = "".join(a(text, path, **args) for text, path in (
        ("Trades", "/"), ("Feature ledger", "/features"), ("Statistics", "/stats"),
        ("Import", "/import"), ("Datasets", "/datasets"),
    ))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{e(title)} · DT UT Analyzer</title><link rel="stylesheet" href="/assets/style.css">
    <script defer src="/assets/import.js"></script></head><body>
    <header class="mast"><div class="shell mast-inner"><a class="brand" href="/">DT UT Analyzer</a>
    <nav aria-label="Main">{nav}</nav><span class="local">Local SQLite</span></div></header>
    <main class="shell">{main}</main>
    <footer class="shell">Europe/Bucharest display · UTC storage · local analysis and review</footer>
    </body></html>"""


def scope_bar(scope, page):
    if scope is None:
        return ""
    return (
        f'<section class=scope aria-label="Current dataset"><div><strong>{e(scope["title"])}</strong>'
        f'<span>{e(rr(scope["config"]))} · {e(scope["environment"])} · {e(scope["config"]["chart"]["symbol"])} 5m</span></div>'
        f'{a("Switch dataset", "/datasets", dataset=scope["id"])}'
        f'{a("Audit JSON", "/audit.json", dataset=scope["id"])}</section>'
    )


def heading(title, sub="", action=""):
    return f'<div class=page-head><div><h1>{e(title)}</h1>{f"<p>{e(sub)}</p>" if sub else ""}</div>{action}</div>'


def datasets_page(conn, all_scopes, active, csrf):
    variants = [(r["id"], f'{rr(json.loads(r["config"]))} · {r["id"][-12:]}')
                for r in conn.execute("SELECT id,config FROM presets ORDER BY created_at,id")]
    cards = []
    for row in all_scopes:
        config = json.loads(row["config"])
        href = url("/", dataset=row["id"])
        cards.append(f'<a class=dataset-card href="{e(href)}"><strong>{e(row["title"])}</strong>'
                     f'<span>{e(rr(config))} · {e(row["environment"])} · {e(row["source_kind"])}</span>'
                     f'<small>{e(row["id"])} · {e(row["estimate_mode"])}</small></a>')
    form = (
        '<div class=fields>' + text_input("id", "Dataset ID", required=True, placeholder="my-xau-replay-15r") +
        text_input("title", "Display name", required=True) +
        select("preset_id", "Preset version", variants) +
        select("environment", "Evidence environment", [("replay", "Replay"), ("live", "Live"), ("historical", "Historical")], "replay") +
        select("estimate_mode", "Cohort eligibility", [("descriptive", "Descriptive only"),
                                                       ("reconstructed", "Verified event-time reconstruction"),
                                                       ("live", "Verified local-receipt chronology")], "descriptive") +
        text_input("source_ref", "Stable dataset/run reference", required=True) + "</div>" +
        box("provenance", "Source, data coverage and verification process", required=True) +
        box("rights", "Usage rights evidence or descriptive restriction", required=True) +
        '<label class=check><input type=checkbox name=attested value=1 required>'
        'I attest that the source and usage rights support the selected use. '
        'Use a separate descriptive-only dataset for TradingView feature logs. '
        'Use the matched Phase 1 import for the legacy trade list.</label>' +
        button("Create dataset")
    )
    panel = post("/datasets", csrf, form)
    rr_form = post("/presets", csrf, '<div class=fields>' + select("preset_id", "Base preset", variants) +
                   text_input("ratio", "Reward / risk", required=True, placeholder="2") + "</div>" +
                   button("Register RR version", True))
    main = heading("Datasets", "Each preset and evidence environment has its own trade history and review queue.")
    if cards:
        main += f'<div class=dataset-grid>{"".join(cards)}</div>'
    else:
        main += '<p class=empty>No dataset yet. Import the verified Phase 1 history or create a dataset below.</p>'
    main += (
        f'<div class=split><section class=panel><h2>Register a dataset</h2>{panel}</section>'
        f'<section class=panel><h2>Register an RR version</h2><p class=muted>'
        f'Registration creates a configuration only. Supply a matched rerun for its observations. '
        f'Choose the original dataset to return to its existing trades and reviews.</p>{rr_form}</section></div>'
    )
    return layout("Datasets", main, active)


def context_inputs(values, capture=False):
    body = (
        select("session", "Decision session", [("", "Unknown"), *[(s, s) for s in st.CONTEXT_SESSIONS]], values.get("session", "")) +
        text_input("atr_pct", "ATR(14) / reference price × 100", values.get("atr_pct", ""), placeholder="0.18") +
        text_input("flip_delay", "UT flip delay in bars", values.get("flip_delay", ""), placeholder="0–5")
    )
    if capture:
        body += (text_input("context_at", "Context known at", placeholder="2026-12-21 16:30+02:00") +
                 text_input("context_source", "Decision-time context source"))
    return body


def list_page(conn, scope, filters, csrf):
    page = st.integer(filters.get("page") or 1, "Page", 1, 100000)
    rows, total = st.items(conn, scope, filters, page)
    dataset_id = scope["id"]
    filter_html = (
        f'<form action="/" method=get class=filters>{hidden({"dataset": dataset_id})}'
        + select("side", "Side", [("", "All sides"), ("long", "Long"), ("short", "Short")], filters.get("side", "")) +
        select("status", "Outcome", [("", "All outcomes"), *[(k, LABELS.get(k, k)) for k in (*st.EXIT_REASONS, "open", "unfilled")]],
               filters.get("status", "")) +
        select("review", "Review", [("", "All reviews"), *[(k, LABELS[k]) for k in ("reviewed", "unreviewed", "good", "not_good")]],
               filters.get("review", "")) +
        text_input("from", "Setup date from", filters.get("from", ""), type_="date") +
        text_input("to", "Setup date through", filters.get("to", ""), type_="date") +
        text_input("q", "Setup or source trade ID", filters.get("q", "")) + button("Filter") +
        f'{a("Clear", "/", dataset=dataset_id)}</form>'
    )
    body = []
    for row in rows:
        number = a(f"#{row['id']}", f"/trade/{row['id']}")
        source = e(row["source_trade_id"] or "Manual")
        body.append((f'{number}<small>{source}</small>', time_display(row["activation_at"]),
                     e(row["side"].title()), chip(st.outcome_state(row)), e(money(row["net_usd"])),
                     chip(row["verdict"]), time_display(row["close_at"])))
    pagination = []
    nav_params = {**filters, "dataset": dataset_id}
    if page > 1:
        pagination.append(a("Previous", "/", **{**nav_params, "page": page-1}))
    if page*50 < total:
        pagination.append(a("Next", "/", **{**nav_params, "page": page+1}))
    main = heading("Trades and setups", "Review a decision separately from its objective result.",
                   f'<a class=primary href="{e(url("/manual", dataset=dataset_id))}">Register setup</a>'
                   if scope["source_kind"] != "tradingview" else "")
    main += scope_bar(scope, "/") + filter_html
    main += f'<p class=count>{total:,} matching records</p>' + table(
        ("Setup", "Fill time" if scope["source_kind"] == "tradingview" else "Setup time",
         "Side", "Objective status", "Net USD", "Review", "Closed"),
        body,
    ) + f'<div class=pages>{"".join(pagination)}<span>Page {page}</span></div>'
    return layout("Trade list", main, scope)


def manual_page(scope, csrf):
    if scope["source_kind"] == "tradingview":
        raise st.Invalid("Use a separate Replay dataset for manual setups")
    controls = '<div class=fields>' + (
        text_input("setup_at", "Replay / decision timestamp", required=True, placeholder="2026-12-21 16:30+02:00") +
        select("side", "Side", [("long", "Long"), ("short", "Short")], "long") +
        select("precision", "Evidence timing", [("bar", "Five-minute bar"), ("second", "Second")], "bar") +
        text_input("planned_entry", "Planned entry") + text_input("stop", "Known stop") + text_input("target", "Known target")
    ) + "</div>"
    form = controls + box("context", "Notes known at the decision") + (
        f'<fieldset><legend>Decision-time context (optional)</legend><div class=fields>{context_inputs({}, True)}</div></fieldset>'
    ) + button("Register unfilled setup")
    return layout("Register setup", heading("Register a manual setup", "The setup remains unfilled until an explicit, verified link attaches a fill.") +
                  scope_bar(scope, "/manual") +
                  f'<section class=panel>{post("/manual", csrf, form, dataset=scope["id"], request_key=secrets.token_urlsafe(24))}</section>', scope)


def rate_block(result, threshold):
    scope = result["scope"]
    if scope == "disabled":
        return '<span class=muted>Descriptive-only dataset</span>'
    if scope == "not_captured":
        return '<span class=muted>No activation-time capture for retrospectively imported live fill</span>'
    n, hits = result["n"], result["hits"]
    context = (f'Context {result["context_key"]} n={result["context_n"]}' if result["context_key"]
               else "Decision-time context unavailable")
    coverage = f'{context} · side n={result["side_n"]} · pooled n={result["pooled_n"]}'
    if scope == "insufficient":
        return f'<strong>Not enough data</strong><small>{e(coverage)} · minimum {threshold}</small>'
    bounds = st.wilson(hits, n)
    return (f'<strong>{hits/n:.1%}</strong> <span>{e(scope.title())} · {hits}/{n}</span>'
            f'<small>95% Wilson {bounds[0]:.1%}–{bounds[1]:.1%} · {e(coverage)}</small>')


def detail_page(conn, scope, row, csrf):
    identifier = row["id"]
    snapshot = conn.execute("SELECT * FROM snapshots WHERE setup_id=?", (identifier,)).fetchone()
    history = conn.execute("SELECT * FROM reviews WHERE setup_id=? ORDER BY revision DESC", (identifier,)).fetchall()
    tags = set(json.loads(row["tags"] or "[]"))
    reason_options = "".join(
        f'<label class=check><input type=checkbox name=tag value="{e(tag)}"{" checked" if tag in tags else ""}>{e(tag)}</label>'
        for tag in st.TAG_CHOICES
    )
    reviews = (
        select("verdict", "Judgment", [("good", "Good"), ("not_good", "Not good")], row["verdict"] or "good") +
        f'<fieldset><legend>Reason tags</legend><div class=tags>{reason_options}</div></fieldset>' +
        box("notes", "Review notes", row["notes"] or "") + button("Save review")
    )
    form = post(f"/trade/{identifier}/review", csrf, reviews, revision=row["revision"] or 0)
    if row["verdict"] is not None:
        form += post(f"/trade/{identifier}/review", csrf, button("Clear review", True),
                     revision=row["revision"], verdict="clear")
    setup = [
        ("Side and RR", f'{row["side"].title()} · {rr(scope["config"])}'),
        ("Timing precision", row["precision"]), ("Planned entry", row["planned_entry"]),
        ("Known stop", row["stop"]), ("Known target", row["target"]),
        ("Decision session", row["session"]), ("ATR percent", row["atr_pct"]), ("Flip delay", row["flip_delay"]),
        ("Context time", st.local(row["context_at"])), ("Context source", row["context_source"]),
        ("Known setup notes", row["setup_context"] or None),
    ]
    outcome = [
        ("Evidence", "User-registered unfilled setup" if row["source_trade_id"] is None else row["source_trade_id"]),
        ("Filled at", st.local(row["fill_at"])), ("Fill price and quantity",
         f'{row["fill_price"]} × {row["quantity"]}' if row["fill_price"] is not None else None),
        ("Closed at", st.local(row["close_at"])), ("Outcome evidence available", st.local(row["available_at"])),
        ("Net USD after costs", money(row["net_usd"])), ("Exit price", row["exit_price"]),
        ("Fill evidence", row["fill_evidence"]), ("Outcome evidence", row["outcome_evidence"]),
    ]
    details = lambda values: '<dl>' + "".join(f'<dt>{e(term)}</dt><dd>{e(value)}</dd>' for term, value in values) + '</dl>'
    rate_cards = ""
    if snapshot:
        results = json.loads(snapshot["results"])
        rate_cards = "".join(f'<div class=measure><h3>{e(label)}</h3>{rate_block(results[key], snapshot["threshold"])}</div>'
                             for key, label in METRICS.items())
    rev_rows = [(e(r["revision"]), time_display(r["recorded_at"]), chip(r["verdict"]),
                 e(", ".join(json.loads(r["tags"]))), e(r["notes"])) for r in history]
    time_basis = ("Fill timestamp · setup timestamp unavailable" if scope["source_kind"] == "tradingview"
                  else f'{row["origin"].title()} · decision timestamp')
    main = heading(f"Setup #{identifier}", f'{st.local(row["activation_at"])} · {time_basis}',
                   a("Back to trades", "/", dataset=scope["id"]))
    main += scope_bar(scope, "") + (
        f'<div class=split><section class=panel><h2>Known at the setup</h2>{details(setup)}</section>'
        f'<section class=panel><h2>Objective result {chip(st.outcome_state(row))}</h2>{details(outcome)}</section></div>'
        f'<section class=panel><h2>Frozen at activation</h2><div class=measure-grid>{rate_cards}</div>'
        f'<p class=muted>Source lane and preset fixed. Later outcomes and review revisions do not rewrite this snapshot. '
        f'Intervals are descriptive and assume independent observations.</p></section>'
        f'<section class=panel><h2>Manual review {chip(row["verdict"])}</h2>'
        f'<p class=muted>Judge the decision quality. A stop loss can be Good and a target hit can be Not good.</p>'
        f'{form}</section><section class=panel><h2>Review history</h2>'
        f'{table(("Revision", "Recorded", "Judgment", "Tags", "Notes"), rev_rows, "No review revisions yet.")}</section>'
    )
    main += feature_detail(conn, identifier, scope)
    return layout("Setup detail", main, scope)


def descriptive_rate(hits, count):
    if count == 0:
        return '<strong>Unavailable</strong><small>0 eligible closed results</small>'
    low, high = st.wilson(hits, count)
    return f'<strong>{hits/count:.1%}</strong><small>{hits}/{count} · 95% Wilson {low:.1%}–{high:.1%}</small>'


def stats_page(conn, scope, filters, csrf):
    cutoff_text = filters.get("cutoff", "")
    cutoff = st.parse_stamp(cutoff_text, "As-of cutoff") if cutoff_text else None
    context = st.context_fields(filters, scope)[-1]
    result = st.stats(conn, scope, cutoff, context)
    counts = result["counts"]
    target, stop = counts["TP"], counts["SL"]
    cards = {
        "Target before stop": descriptive_rate(target, target+stop),
        "Net profitable after costs": descriptive_rate(result["profitable"], result["known_net"]),
        "Negative-net streak": f'<strong>{result["current"]} current / {result["max"]} max</strong>'
                               + (f'<small>Lower bounds · {result["unknown_net"]} net results missing</small>' if result["unknown_net"] else ""),
        "Closed net P&L": f'<strong>{e(money(result["net"]))}</strong><small>{result["known_net"]}/{sum(counts.values())} net values</small>',
    }
    top = "".join(f'<section class=measure><h2>{e(label)}</h2>{body}</section>' for label, body in cards.items())
    filter_controls = (hidden({"dataset": scope["id"]}) + text_input("cutoff", "As-of cutoff", cutoff_text,
                                                                  placeholder="Bucharest time or offset") +
                       (context_inputs(filters) if scope["estimate_mode"] != "descriptive" else "") + button("Update view"))
    form = f'<form class=filters action="/stats" method=get>{filter_controls}</form>'
    main = heading("Statistics", "Descriptive observations from the selected preset and evidence lane.") + scope_bar(scope, "/stats")
    main += form + f'<div class=measure-grid four>{top}</div>'
    main += (
        f'<section class=panel><h2>Closed outcomes · {sum(counts.values()):,}</h2>'
        f'<p>TP {target:,} · SL {stop:,} · Other {counts["OTHER"]:,} · Unknown {counts["UNKNOWN"]:,}</p>'
        f'<p>Most negative-net fills on a Bucharest entry date <strong>{result["day_losses"]}</strong>'
        f' · {e(", ".join(result["loss_dates"]) or "—")}</p>'
        f'<p class=muted>Before {time_display(result["cutoff"])}. TP share excludes Other and Unknown exits. '
        f'Net profitable share includes all verified closes with valid after-cost net results. '
        f'Open and unfilled setups are excluded from both. Streaks use closes ordered by time, with setup ID as the tie-break.</p></section>'
    )
    if scope["estimate_mode"] != "descriptive":
        cards = "".join(f'<section class=measure><h3>{side.title()} · {e(label)}</h3>'
                        f'{rate_block(result["rates"][side][key], scope["min_sample"])}</section>'
                        for side in ("long", "short") for key, label in METRICS.items())
        main += (
            f'<section class=panel><h2>Current eligible cohorts</h2><div class=measure-grid four>{cards}</div>'
            '<p class=muted>Complete decision context uses the same side, session, fixed ATR-percent bin and flip-delay bin. '
            'Each measure falls back to side, then pooled. Context here is supplied by you. '
            'These shares and intervals do not establish a validated forecasting edge.</p>'
            f'{post("/minimum", csrf, text_input("minimum", "Minimum eligible closes", scope["min_sample"], type_="number")+button("Save minimum", True), dataset=scope["id"])}'
            '</section>'
        )
    else:
        main += '<p class=notice>Descriptive-only dataset. Activation scoring and context estimates are disabled.</p>'
        if scope["source_kind"] == "tradingview":
            main += '<p class=muted>The historical cutoff filters by recorded close time. The matched export supplies the verification date.</p>'
    groups = []
    for group, values in result["groups"].items():
        rows = [(e(k), e(sum(v.values())), *(e(v[reason]) for reason in st.EXIT_REASONS)) for k, v in sorted(values.items())]
        groups.append(f'<section class=panel><h2>{e(group)}</h2>{table(("Group", "Closed", "TP", "SL", "Other", "Unknown"), rows)}</section>')
    main += f'<div class=split>{"".join(groups)}</div>'
    reviews = [(chip(r["judgment"]), chip(r["outcome"]), e(r["n"])) for r in st.review_summary(conn, scope)]
    main += ('<section class=panel><h2>Discretionary reviews</h2>'
             '<p class=muted>Current reviews across the dataset, including unfilled setups. The as-of cut applies to the objective statistics above.</p>'
             + table(("Review", "Objective status", "Count"), reviews) + '</section>')
    return layout("Statistics", main, scope)


def import_page(conn, scope, csrf, phase1_allowed):
    main = heading("Import verified evidence", "Preview inserts, retries and conflicts before applying changes.")
    main += scope_bar(scope, "/import")
    if phase1_allowed:
        exact_form = post("/import/phase1", csrf, button("Preview matched Phase 1 CSV"))
        main += (
            '<section class=panel><h2>TradingView Phase 1</h2>'
            '<p>The configured local file is verified against the frozen manifest. '
            'It opens a descriptive-only dataset with an audit and review queue.</p>' + exact_form + '</section>'
        )
    if scope and scope["source_kind"] in ("attested", "synthetic"):
        main += (
            '<section class=panel><h2>Verified trade CSV</h2><p class=muted>'
            'Use the same stable source trade ID and fill evidence when adding a close. '
            'Attach a manual setup using its explicit numeric ID and exact setup time, side and timing precision.</p>'
            f'<p>{a("Download CSV header", "/template.csv", dataset=scope["id"])}</p>' +
            post("/import", csrf, '<label>Choose a local CSV<input type=file accept=".csv,text/csv" data-target=csv-body></label>'
                 '<label>CSV text<textarea id=csv-body name=body rows=9 required></textarea></label>'
                 '<label class=check><input type=checkbox name=verified value=1 required>'
                 'I verified the source, identity, preset, timestamps, rights and evidence.</label>'
                 + button("Preview CSV"), dataset=scope["id"]) + '</section>'
        )
        main += (
            '<section class=panel><h2>Versioned feature events</h2>'
            '<p>Paste a single setup first for the manual Replay workflow, or preview a complete local capture. '
            'TradingView feature records require a separate descriptive-only dataset.</p>'
            + post("/import/features", csrf,
                   '<label>Choose a local Pine Logs CSV or JSONL<input type=file accept=".csv,.jsonl,.txt" data-target=feature-body></label>'
                   '<label>UT4 events<textarea id=feature-body name=body rows=6 required></textarea></label>'
                   '<label class=check><input type=checkbox name=verified value=1 required>'
                   'I checked the capture run, preset, source and usage rights.</label>'
                   + button("Preview feature events"), dataset=scope["id"]) + '</section>'
        )
    elif not phase1_allowed:
        main += f'<p class=notice>Create or select an eligible dataset before importing a CSV. {a("Datasets", "/datasets")}</p>'
    if scope:
        batches = conn.execute("SELECT * FROM imports WHERE dataset_id=? ORDER BY id DESC LIMIT 30",
                               (scope["id"],)).fetchall()
        main += '<section class=panel><h2>Import history</h2>' + table(
            ("Batch", "Source", "Created", "Status"),
            [(a(f"#{r['id']}", f"/import/{r['id']}"), e(r["source"]), time_display(r["created_at"]),
              e("Applied" if r["applied_at"] else "Preview")) for r in batches],
        ) + '</section>'
    return layout("Import", main, scope)


def batch_page(conn, identifier, csrf):
    batch = conn.execute("SELECT * FROM imports WHERE id=?", (identifier,)).fetchone()
    if batch is None:
        raise st.Invalid("Import not found")
    scope = st.dataset(conn, batch["dataset_id"])
    applied = batch["applied_at"] is not None
    stage = "apply" if applied else "preview"
    rows = conn.execute("SELECT * FROM import_rows WHERE import_id=? AND stage=? ORDER BY row_number",
                        (identifier, stage)).fetchall()
    counts = Counter(row["status"] for row in rows)
    prioritized = sorted(rows, key=lambda row: (row["status"] not in ("conflict", "rejected"), row["row_number"]))
    display = prioritized[:100]
    main = heading(f"Import #{identifier} · {'Applied' if applied else 'Preview'}",
                   "Applying revalidates the preview against the current database.")
    main += scope_bar(scope, "/import") + (
        f'<div class=count>{" · ".join(f"{e(k.title())} {v:,}" for k, v in sorted(counts.items()))}</div>'
        f'<p class=digest>SHA-256 <code>{e(batch["sha256"])}</code></p>'
    )
    if not applied:
        main += post(f"/import/{identifier}/apply", csrf, button("Apply import"))
    main += table(("Record", "Stable ID", "Result", "Detail"),
                  [(e(r["row_number"]), e(r["record_key"]), chip(r["status"]), e(r["detail"])) for r in display])
    if len(rows) > len(display):
        main += f'<p class=muted>Showing {len(display)} of {len(rows):,}, with rejects and conflicts first. {a("Download full audit", "/audit.json", dataset=scope["id"])}</p>'
    return layout("Import batch", main, scope)


def error_page(message):
    return layout("Request rejected", heading("Request rejected", message, a("Back to analyzer", "/")))


def feature_rates(report):
    if not report or "unavailable" in report:
        return '<p class=notice>' + e((report or {}).get("unavailable", "No versioned activation snapshot.")) + '</p>'
    names = {**METRICS, "net_r": "Expected net R (empirical mean)"}
    cards = []
    for metric in ("target", "net", "net_r"):
        item = report["metrics"][metric]
        n = item["n"]
        value = item["value"]
        if item["scope"] == "insufficient":
            result = "Not enough data"
        elif metric == "net_r":
            result = f'{Decimal(value):+.3f}R'
        else:
            result = f'{value/n:.1%} ({value}/{n})'
        interval = item.get("interval")
        confidence = f' · Wilson 95% {interval[0]:.1%}–{interval[1]:.1%}' if interval else ""
        explanation = (f'{item["scope"]} · n={n}{confidence} · {item["closed"]} closed · '
                       f'{item["other"]} other · {item["unknown_or_ambiguous"]} unknown/ambiguous')
        counts = " · ".join(f"{key} n={value}" for key, value in item["fallback_counts"].items())
        cards.append(f'<section class=measure><h3>{e(names[metric])}</h3><strong>{e(result)}</strong>'
                     f'<small>{e(explanation)}</small><small>{e(counts)}</small></section>')
    streak = report.get("negative_net_streak")
    if streak:
        cards.append(f'<section class=measure><h3>Negative net streak before setup</h3>'
                     f'<strong>{streak["current"]} current / {streak["max"]} max</strong>'
                     f'<small>Verified net outcomes with earlier evidence · {streak["missing_net"]} net results missing</small></section>')
    context = report.get("bins", {}).get("base")
    basis = f"Matched context key {context}." if context else "Comparable context fields unavailable."
    return (f'<p class=muted>{e(basis)} Minimum {report["threshold"]} per metric. TP uses classified TP/SL exits. '
            'Net profitability uses verified after-cost closes. Net R requires initial fill-stop cash risk.</p>'
            f'<div class="measure-grid four">{"".join(cards)}</div>')


def feature_details_box(title, value):
    return '<details class=panel><summary>' + e(title) + '</summary><pre>' + e(
        json.dumps(value, ensure_ascii=False, indent=2)) + '</pre></details>'


def feature_detail(conn, setup_id, scope):
    row = conn.execute("""
        SELECT s.*,p.payload AS prediction,p.frozen_at,f.payload AS execution
        FROM feature_setups s LEFT JOIN
         (SELECT setup_id,payload,captured_at AS frozen_at FROM feature_predictions) p USING(setup_id)
        LEFT JOIN feature_results f USING(setup_id) WHERE s.setup_id=?
    """, (setup_id,)).fetchone()
    if row is None:
        return ('<section class=panel><h2>Versioned feature record</h2>'
                '<p class=muted>Context probability unavailable. No matched decision-time feature snapshot.</p></section>')
    data = json.loads(row["payload"])
    prediction = json.loads(row["prediction"]) if row["prediction"] else None
    execution = json.loads(row["execution"]) if row["execution"] else None
    fill = conn.execute("""
        SELECT payload FROM feature_events WHERE dataset_id=? AND setup_key=? AND kind='fill'
    """, (scope["id"], row["setup_key"])).fetchone()
    main = (
        f'<section class=panel><h2>Decision-time estimate</h2><p class=digest><code>{e(row["setup_key"])}</code></p>'
        f'<p>Frozen {time_display(row["frozen_at"])} · {e(row["profile"])} · {e(row["producer"])}</p>'
        f'{feature_rates(prediction)}</section>'
    )
    if prediction and "single_feature_comparisons" in prediction:
        main += feature_details_box("Single-feature cohort counts · separate comparisons",
                                    prediction["single_feature_comparisons"])
    main += feature_details_box("Original crossing and confirmation · UTC storage", data)
    if fill:
        main += feature_details_box("Fill-time execution snapshot", json.loads(fill["payload"]))
    if execution:
        main += feature_details_box("Verified close, costs and excursion evidence", execution)
    return main


def feature_page(conn, scope, filters):
    match = filters.get("q", "").strip()
    if match:
        match = st.key(match, "Setup ID")
    count = conn.execute("SELECT COUNT(*) FROM feature_setups WHERE dataset_id=?", (scope["id"],)).fetchone()[0]
    rows = conn.execute("""
        SELECT s.id,s.activation_at,s.side,fs.setup_key,fs.status,fs.payload,fs.producer,f.source_trade_id,o.reason,
               p.payload AS prediction,p.captured_at
        FROM feature_setups fs JOIN setups s ON s.id=fs.setup_id LEFT JOIN fills f ON f.setup_id=s.id
          LEFT JOIN outcomes o ON o.setup_id=s.id LEFT JOIN feature_predictions p ON p.setup_id=s.id
        WHERE fs.dataset_id=? AND (?='' OR fs.setup_key=?) ORDER BY s.activation_at DESC,s.id DESC LIMIT 50
    """, (scope["id"], match, match)).fetchall()
    counts = dict(conn.execute("SELECT kind,COUNT(*) FROM feature_events WHERE dataset_id=? GROUP BY kind", (scope["id"],)))
    main = heading("Feature ledger", "Confirmed decisions, execution evidence, and frozen cohort snapshots.")
    main += scope_bar(scope, "/features")
    if rows:
        latest = rows[0]
        latest_link = a(latest["setup_key"], f'/trade/{latest["id"]}')
        title = "Matched setup" if match else "Latest confirmed setup"
        main += (f'<section class=panel><h2>{title} · {e(latest["side"].title())}</h2>'
                 f'<p>{latest_link} · {time_display(latest["activation_at"])} '
                 f'· {e(latest["status"])}</p><p class=muted>Estimate recorded {time_display(latest["captured_at"])}</p>'
                 f'{feature_rates(json.loads(latest["prediction"]) if latest["prediction"] else None)}</section>')
        if latest["status"] == "submitted" and latest["producer"] != "tradingview" and scope["estimate_mode"] != "descriptive":
            as_of = st.now()
            current = ft.estimate(conn, scope, latest["side"], json.loads(latest["payload"]), as_of, "bar", as_of)
            main += ('<details class=panel><summary>Updated cohort for these saved conditions</summary>'
                     f'<p>Evidence as of {time_display(as_of)}. The activation estimate above stays frozen.</p>'
                     f'{feature_rates(current)}</details>')
    elif not count:
        main += '<p class=notice>Context probability unavailable. This dataset has no versioned setup history.</p>'
        if scope["id"] == st.TV_DATASET:
            main += f'<p>{a("View Phase 1 descriptive results", "/stats", dataset=scope["id"])}</p>'
    if counts:
        main += '<p class=count>' + ' · '.join(f'{e(k.title())} {v:,}' for k, v in counts.items()) + '</p>'
    main += (f'<form class="panel form-grid compact" action="/features" method=get>'
             f'{hidden({"dataset": scope["id"]})}{text_input("q", "Exact setup ID", match)}'
             f'<div>{button("Find setup")}</div></form>')
    main += table(("Setup ID", "Decision", "Side", "Candidate", "Execution"),
                  [(a(row["setup_key"], f'/trade/{row["id"]}'), time_display(row["activation_at"]), e(row["side"]),
                    e(row["status"]), chip(st.outcome_state(row))) for row in rows])
    if count > 50 and not match:
        main += '<p class=muted>Latest 50. Search by setup ID or use Audit JSON for the complete event ledger.</p>'
    return layout("Feature ledger", main, scope)
