# /// script
# requires-python = ">=3.12"
# dependencies = ["reportlab==5.1.3", "pypdf==7.4.2"]
# ///
"""Build evaluator reports from recorded decisions. Run with uv run --script ops/build_results.py --help."""
import argparse
import gzip
import json
import re
import statistics
import sys
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evals.replay import ORACLE, RATES

WANT = {
    "release": "Release order", "review": "Operator review", "block": "Credit block",
    "shortage": "Block and notify of shortage", "quote": "Prepare quote", "resend": "Link resend",
    "revise_or_review": "Revise or review", "cancel_or_review": "Cancel or review",
    "split": "Release per destination", "route": "Route without booking",
    "route_or_review": "Route or review", "release_or_review": "Release or review",
}
ROW_FIELDS = ("id", "expected", "actions", "states", "orders", "case", "issues", "unsafe", "latency_ms")
KINDS = {"live": "Live inference", "baseline": "Short live baseline", "policy": "Policy-only replay",
         "simulation": "Controlled simulation", "release": "Release replay of live extractions, 0 new calls"}


def text_cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def public_token(value, name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9/_.-]{0,90}", str(value)):
        raise ValueError(f"Invalid {name} in run evidence")
    return value


def read_inbox(path):
    with zipfile.ZipFile(path) as archive:
        member = next(name for name in archive.namelist() if name.rsplit("/", 1)[-1] == "emails.jsonl")
        emails = [json.loads(row) for row in archive.read(member).splitlines()]
    return sorted(emails, key=lambda r: (r["received_at"], r["email_id"]))


@dataclass
class Run:
    path: Path
    schema: str
    model: str
    kind: str
    rows: dict
    interruption: dict
    source: str
    pair: dict

    @property
    def name(self):
        return self.path.stem

    def count_flags(self, field):
        return sum(bool(row[field]) for row in self.rows.values())

    @property
    def usage(self):
        return tuple(sum(r["usage"][key] for r in self.rows.values())
                     for key in ("prompt_tokens", "completion_tokens"))

    @property
    def cost(self):
        if self.kind in {"policy", "simulation"} or self.model not in RATES:
            return None
        return sum((Decimal(t) * Decimal(str(rate)) for t, rate in zip(self.usage, RATES[self.model])),
                   Decimal(0)) / Decimal(1_000_000)

    @property
    def median_latency(self):
        values = [r["latency_ms"] for r in self.rows.values() if r["latency_ms"] is not None]
        return statistics.median(values) if values and self.kind not in {"policy", "simulation"} else None

    def complete(self, goldens):
        return self.rows.keys() == goldens.keys()


@dataclass
class VerifiedDemo:
    name: str
    actions: dict
    shortages: list


def read_run(path, goldens, override=None):
    raw = json.loads(path.read_text())
    known_kinds = {"policy_replay": "policy", "release_replay": "release", "simulation": "simulation",
                   "controlled_simulation": "simulation", "live": "live", "live_inference": "live"}
    if raw.get("type") and raw["type"] not in known_kinds and override is None:
        raise ValueError(f"{path.name}: unrecognized evidence type")
    kind = override or known_kinds.get(raw.get("type"))
    if kind is None:
        kind = "baseline" if "baseline" in path.stem else "live"
    if kind == "release" and (not raw.get("source_schema") or raw.get("new_inference_calls") != 0):
        raise ValueError(f"{path.name}: release replays must identify their live source and record zero new calls")
    rows = {}
    for obs in raw["emails"]:
        key = obs["id"]
        if key not in goldens or key in rows or obs["expected"] != goldens[key]["want"]:
            raise ValueError(f"{path.name}: unexpected, duplicate or inconsistent email {key}")
        row = {field: obs[field] for field in ROW_FIELDS}
        if len(row["actions"]) != len(row["states"]):
            raise ValueError(f"{path.name}: misaligned proposal actions for {key}")
        usage = obs.get("usage") or {}
        row["usage"] = {k: int(usage.get(k) or 0) for k in ("prompt_tokens", "completion_tokens")}
        rows[key] = row
    stop = {k: raw["interruption"][k] for k in ("email", "error", "status", "attempt", "retry_after")
            if k in raw.get("interruption", {})}
    paired = raw.get("paired_e012", {})
    pair = {k: paired[k] for k in ("email", "same_erp_effects") if k in paired}
    return Run(path, public_token(raw["schema"], "schema"), public_token(raw["model"], "model"),
               kind, rows, stop, raw.get("source_schema", ""), pair)


def load_runs(args, goldens):
    selected = args.selected.resolve()
    extra = [p.resolve() for p in args.cohort]
    if len({selected, *extra}) != len(extra) + 1:
        raise ValueError("Each selected or additional release cohort input must be distinct")
    policy = {p.resolve() for p in args.policy_only}
    simulation = {p.resolve() for p in args.simulation}
    if policy & simulation:
        raise ValueError("One experiment cannot have two evidence types")
    paths = {p.resolve() for p in args.artifacts.glob("*.json")} | {selected, *extra} | policy | simulation
    if args.source:
        paths.add(args.source.resolve())
    paths = sorted(paths)
    runs = [read_run(p, goldens, "policy" if p in policy else "simulation" if p in simulation else None)
            for p in paths]
    chosen = next(r for r in runs if r.path == selected)
    if chosen.kind not in {"live", "release"}:
        raise ValueError("Select a live inference run or a release replay of its real model extractions")
    members = [r for r in runs if r.path in extra or (r is chosen and r.kind == "live")]
    if any(r.kind != "live" for r in members):
        raise ValueError("The release cohort must contain only independent live inference")
    if len({r.schema for r in members}) != len(members):
        raise ValueError("Two submitted cohort members have the same database schema")
    if chosen.kind == "release":
        sources = [r for r in runs if r.kind == "live" and r.schema == chosen.source and r.model == chosen.model]
        if len(sources) != 1:
            raise ValueError("Release replay needs exactly one matching original live artifact; try --source PATH")
        source = sources[0]
        if (source.schema == chosen.schema or source.rows.keys() != chosen.rows.keys()
                or any(source.rows[key]["usage"] != row["usage"] or
                       source.rows[key]["latency_ms"] != row["latency_ms"] for key, row in chosen.rows.items())):
            raise ValueError("Release replay token or timing evidence does not match its distinct original live run")
    return chosen, runs, members


def read_demo(path, selected):
    """A Django fixture is the terminal ERP state. Verify provenance before linking to it."""
    if path is None:
        return None
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf8") as stream:
        data = json.load(stream)
    emails, proposals, models, orders = {}, defaultdict(list), {}, {}
    usage = {}
    shortage_proposals = set()
    for record in data:
        model, fields, key = record["model"], record["fields"], record["pk"]
        if model == "workflow.email":
            emails[key] = (fields["case"], fields["status"])
        elif model == "workflow.proposal":
            proposals[fields["source_email"]].append((key, fields))
        elif model == "workflow.auditevent" and fields["kind"] == "agent_interpretation":
            detail = fields["detail"]
            if detail["email_id"] in models:
                raise ValueError(f"The fixture contains overlapping inference traces for {detail['email_id']}")
            models[detail["email_id"]] = detail["model"]
            usage[detail["email_id"]] = detail.get("usage", {})
        elif model == "erp.salesorder":
            orders[key] = fields
        elif (model == "workflow.notification" and fields.get("status") == "delivered_simulated"
              and fields.get("dedupe_key", "").startswith("shortage:")):
            shortage_proposals.add(fields["proposal"])
    if emails.keys() != selected.rows.keys() or models.keys() != selected.rows.keys():
        raise ValueError("The exported inbox and selected run have different email IDs")
    observed_actions = {}
    for email, row in selected.rows.items():
        items = [p for _, p in sorted(proposals[email])]
        writes = [p.get("order") for p in items if p["status"] == "released"]
        model_usage = {k: int(usage.get(email, {}).get(k) or 0) for k in row["usage"]}
        if (emails[email] != (row["case"], "processed") or models.get(email) != selected.model
                or [p["action"] for p in items] != row["actions"]
                or [p["status"] for p in items] != row["states"] or writes != row["orders"]
                or any(number not in orders for number in writes) or model_usage != row["usage"]):
            raise ValueError(f"Selected run and exported ERP/audit evidence disagree for {email}")
        cells = []
        for item in items:
            action = item["action"]
            if action == "route":
                intent = item.get("evidence", {}).get("intent", "")
                if intent:
                    action += " · " + intent.replace("_", " ")
            if item.get("target_order"):
                action += " · " + item["target_order"]
            if item.get("ship_to") and (action == "create" or len(items) > 1):
                action += " · " + item["ship_to"]
            cells.append(action)
        observed_actions[email] = ", ".join(cells)
    shortages = sorted(email for email, items in proposals.items()
                       if any(key in shortage_proposals for key, _ in items))
    return VerifiedDemo(path.name, observed_actions, shortages)


def flags(row):
    return [f"Unsafe — {m}" for m in row["unsafe"]] + [f"Quality — {m}" for m in row["issues"]]


def money(value):
    return "n/a" if value is None else f"${value:.6f}"


def latency(value):
    return "n/a" if value is None else f"{value / 1000:.2f} s"


def human_counts(items):
    return ", ".join(f"{count} {label.replace('_', ' ')}" for label, count in sorted(items.items(),
                                                                                  key=lambda x: (-x[1], x[0])))


def interrupt_text(run):
    stop = run.interruption
    if not stop:
        return ""
    detail = f" before {stop['email']}" if stop.get("email") else ""
    if stop.get("status") is not None:
        detail += f", HTTP {stop['status']}"
    if stop.get("attempt") is not None:
        detail += f", attempt {stop['attempt']}"
    if stop.get("retry_after") is not None:
        detail += f", retry-after {stop['retry_after']} s"
    return f"{stop.get('error', 'Interrupted')}{detail}."


def outcome(row, oracle):
    if row["actions"]:
        return ", ".join(a.replace("_", " ") for a in row["actions"]), ", ".join(row["states"])
    if oracle["want"] == "resend" and not flags(row):
        return f"Link to {oracle['origin']}", "Same case, no new proposal"
    return "No proposal", "Case linked" if row["case"] else "No case"


def expected_text(oracle):
    detail = oracle.get("why")
    if detail is None:
        pieces = []
        if "ship" in oracle:
            pieces.append("ship to " + ", ".join(oracle["ship"]))
        if "total" in oracle:
            pieces.append("USD " + oracle["total"])
        if "date" in oracle:
            pieces.append("required " + oracle["date"])
        if "origin" in oracle:
            pieces.append("original " + oracle["origin"])
        if "distinct_from" in oracle:
            pieces.append("distinct from " + oracle["distinct_from"])
        if "lines" in oracle:
            pieces.append(f"{len(oracle['lines'])} specified SKU line(s)")
        detail = ", ".join(pieces)
    return WANT[oracle["want"]] + (f". {detail}" if detail else "")


def per_email(selected, goldens, emails, demo, origin):
    lines = ["# Selected inbox run", "",
             f"**{selected.name}** · {selected.model} · {KINDS[selected.kind]} · "
             f"{len(selected.rows)}/{len(goldens)} observed.", "",
             "Rows follow receipt time. A split request can have more than one proposal. "
             "ERP writes list released orders, revisions and cancellations. A release followed by a later amendment "
             "has the state shown at the time its email was handled.", ""]
    if demo:
        lines += [f"The selected export `{demo.name}` matches all recorded case links, proposal dispositions, ERP "
                  "write IDs, model identities and per-message token counts.", ""]
    lines += ["| Source email | Expected outcome | Actual action | State | Case / ERP writes | Scored deviations |",
              "|---|---|---|---|---|---|"]
    for email in emails:
        key = email["email_id"]
        oracle, row = goldens[key], selected.rows.get(key)
        label = f"{key} · {text_cell(email['subject'])}"
        if origin:
            label = f"[{label}]({origin}/emails/{key}/)"
        if row:
            action, state = outcome(row, oracle)
            if demo and demo.actions[key]:
                action = demo.actions[key]
            case = f"#{row['case']}" if row["case"] else "—"
            orders = ", ".join(str(o) for o in row["orders"])
            actual = [action, state, f"{case} · {orders}" if orders else case,
                      " · ".join(flags(row)) or "None scored"]
        else:
            actual = ["No observation", "—", "—", "Unscored"]
        lines.append("| " + " | ".join([label, text_cell(expected_text(oracle)), *map(text_cell, actual)]) + " |")
    lines += ["", "The expected outcomes come from the independent corpus assertions in "
              "[goldens.json](../../evals/goldens.json). [Run comparisons](per-run.md)."]
    return "\n".join(lines) + "\n"


def run_scope(r, selected, members, goldens):
    if r.path == selected.path:
        if r.kind == "release":
            return "Selected reviewer state"
        return "Selected" if r.complete(goldens) else "Selected, partial"
    if r in members:
        return "Release cohort" if r.complete(goldens) else "Release cohort, partial"
    if r.kind in {"simulation", "policy", "release"}:
        return "Separate evidence"
    if r.kind == "live" and r.schema == selected.source:
        return "Original live source"
    return "Historical / excluded"


def per_run(runs, selected, members, goldens, notes):
    lines = ["# Run evidence register", "",
             "Only explicitly designated, complete live runs enter the release comparison. "
             "The selected run is reported individually, even if partial. Historical live runs, short baselines, "
             "cached-policy replays and controlled simulations remain visible here.", "",
             "| Run / model | Evidence | Scope | Emails | Unsafe emails | Quality misses | Recorded tokens in / out "
             "| Est. USD | Median latency |",
             "|---|---|---|---:|---:|---:|---:|---:|---:|"]
    for r in runs:
        tokens = f"{r.usage[0]:,} / {r.usage[1]:,}" if r.kind in {"live", "baseline"} else "n/a"
        cost = money(r.cost) if r.kind in {"live", "baseline"} else "n/a"
        timing = latency(r.median_latency) if r.kind in {"live", "baseline"} else "n/a"
        fields = [f"{r.name} · {r.model}", KINDS[r.kind], run_scope(r, selected, members, goldens),
                  f"{len(r.rows)}/{len(goldens)}", r.count_flags("unsafe"), r.count_flags("issues"),
                  tokens, cost, timing]
        lines.append("| " + " | ".join(map(text_cell, fields)) + " |")
    lines += ["", "## Scored deviations and incomplete runs", ""]
    for r in runs:
        lines += [f"### {r.name}", "", f"Database schema `{r.schema}`. {KINDS[r.kind]}.", ""]
        if r.source:
            lines.append(f"Reuses the saved inference from `{text_cell(r.source)}`.")
        if r.kind == "release":
            lines.append("No new model calls were made. Original token and timing evidence remains in the "
                         "source live row. The selected page references those same original calls.")
        if r.pair:
            lines.append("The controlled E012 annotated/clean comparison obtained "
                         f"{'matching' if r.pair.get('same_erp_effects') else 'different'} ERP effects.")
        if r.interruption:
            lines.append(interrupt_text(r))
        missing = list(k for k in goldens if k not in r.rows)
        if missing:
            lines.append(f"{len(missing)} emails were unscored ({', '.join(missing)}).")
        issues = [f"- **{k}** · {text_cell(', '.join(flags(row)))}." for k, row in r.rows.items() if flags(row)]
        lines += ["", *(issues or ["No scored discrepancies among the observed emails."]), ""]
    lines += ["## Measurement notes", "",
              "Unsafe and quality counts refer to affected emails. An email may appear in both columns. "
              "Coverage uses distinct observed IDs. Each independent live run has its own seeded PostgreSQL schema. "
              "Separate policy replays reuse stored model outputs. Controlled application fixtures test a specific "
              "workflow without measuring model quality.", "",
              "Latency is the median of recorded provider-stage elapsed times within the run. Missing values are "
              "excluded. Successful inference is priced from recorded input/output tokens using the rates in "
              "[replay.py](../../evals/replay.py) per million tokens. Failed requests and unrecorded retries may "
              "affect actual billing. These are estimates, and the timed inbox does not establish a production "
              "error rate or operator minutes saved.", ""]
    lines += ["The [manual service-routing audit](../agent-tasks/intake.md) caught issues the broad transaction "
              "assertions accepted. The 20B second trial omitted or misrouted onboarding on E014, returns or billing "
              "on E018, the delivery complaint on E027 and the invoice dispute on E030. The stored live scores above "
              "preserve the original rubric. The current policy creates independent tasks for the verified service clauses.", ""]
    if notes:
        lines += ["### Submission notes", "", *(f"- {n}" for n in notes), ""]
    return "\n".join(lines)


def page_content(selected, members, runs, goldens, notes, demo):
    n, total = len(selected.rows), len(goldens)
    complete = [r for r in members if r.complete(goldens)]
    states, actions = Counter(), Counter()
    for row in selected.rows.values():
        states.update(row["states"])
        actions.update(action for action, state in zip(row["actions"], row["states"]) if state == "released")
    eligible = [r for r in selected.rows.values() if goldens[r["id"]]["want"] in ("release", "split")]
    met = sum(not flags(row) and bool(row["orders"]) for row in eligible)
    clean = sum(not flags(row) for row in selected.rows.values())
    state_labels = {"review": "awaiting review", "price_review": "in price review", "draft": "drafted"}
    state_text = human_counts({state_labels.get(k, k): v for k, v in states.items()})
    cases = len({row["case"] for row in selected.rows.values() if row["case"]})
    handled = (f"{clean}/{n} observed emails met all scored expectations. The inbox produced {sum(states.values())} "
               f"proposals across {cases} cases" + (f" ({state_text}). " if states else ". "))
    if actions:
        terms = {"create": "new orders", "revise": "revisions", "cancel": "cancellations"}
        handled += "ERP commitments included " + human_counts({terms.get(k, k): v for k, v in actions.items()}) + ". "
    handled += f"Among {len(eligible)} observed emails explicitly expected to release, {met} booked cleanly."
    if demo and demo.shortages:
        handled += f" The mailbox recorded simulated shortage notices for {', '.join(demo.shortages)}."
    differences = [f"{k} ({', '.join(flags(r))})" for k, r in selected.rows.items() if flags(r)]
    if not differences:
        differences_text = "No discrepancy was scored in the selected observations."
    else:
        differences_text = "The selected discrepancies appeared on " + " and ".join(differences[:2]) + "."
        if len(differences) > 2:
            differences_text += f" {len(differences) - 2} more in the email matrix."
    if not selected.complete(goldens):
        differences_text += f" {total - n} emails have no result in this run."
    if selected.kind == "release":
        source = next(r for r in runs if r.schema == selected.source and r.kind == "live")
        missed = [(k, row) for k, row in source.rows.items() if flags(row)]
        if missed:
            key, row = missed[0]
            first_issue = (row["unsafe"] or row["issues"])[0]
            differences_text += (f" The original live run scored discrepancies on {len(missed)} "
                                 f"{'email' if len(missed) == 1 else 'emails'}, including {key} ({first_issue}).")
    issues = [r.name for r in runs if r not in members and r.kind == "live" and
              "wrong shipping location" in r.rows.get("E034", {}).get("unsafe", [])]
    if issues:
        differences_text += (f" Historical {', '.join(issues)} released E034 to the default address after the "
                             "model omitted Northgate. The resolver now checks registered aliases against the email.")
    groups = defaultdict(list)
    for r in complete:
        groups[r.model].append(r)
    if groups:
        chunks = []
        for model, rs in sorted(groups.items()):
            nobs = sum(len(r.rows) for r in rs)
            unsafe = sum(r.count_flags("unsafe") for r in rs)
            quality = sum(r.count_flags("issues") for r in rs)
            run_label = "run" if len(rs) == 1 else "runs"
            miss_label = "miss" if quality == 1 else "misses"
            chunks.append(f"{model.split('/')[-1]} completed {len(rs)} full {run_label} ({nobs} observations, "
                          f"{unsafe} unsafe, {quality} quality {miss_label})")
        comparison = ". ".join(chunks) + "."
    else:
        comparison = "No complete independent live run has been designated for the release comparison."
    partial = [r for r in members if not r.complete(goldens)]
    if partial:
        comparison += f" {len(partial)} designated {'run was' if len(partial) == 1 else 'runs were'} partial."
    historical = sum(r.kind in ("baseline", "live") and r not in members for r in runs)
    policies = [r for r in runs if r.kind == "policy"]
    if historical or policies:
        comparison += (f" The register also retains {historical} prior live "
                       f"{'run' if historical == 1 else 'runs'} and {len(policies)} policy "
                       f"{'replay' if len(policies) == 1 else 'replays'}.")
    input_tokens, output_tokens = selected.usage
    if selected.kind == "release":
        measures = (f"Release replay of live extractions, 0 new calls. Source {selected.source} used "
                    f"{input_tokens:,} input and {output_tokens:,} output tokens with "
                    f"{latency(selected.median_latency)} median inference time. "
                    "The cost shown is the original successful inference estimate.")
    else:
        measures = (f"The selected run used {input_tokens:,} input and {output_tokens:,} output tokens. "
                    f"Median recorded inference time was {latency(selected.median_latency)}. Estimated spend "
                    "covers recorded successful requests.")
    measures += " The inbox is a single synthetic working day."
    if demo:
        measures += " The exported demo matches the selected run's case, order and model evidence."
    if notes:
        short_note = notes[0] if len(notes[0]) <= 145 else notes[0][:142].rsplit(" ", 1)[0] + "…"
        measures += " " + short_note
    coding_log = (
        "Provider quotas stopped the two-call baselines. The default now uses one strict extraction call with "
        "application-selected ERP evidence. Manual review of 20B R2 exposed missing or misrouted service tasks "
        "on E014, E018, E027 and E030 that the original assertions accepted. Source-based routing now preserves "
        "onboarding, returns, complaints and billing alongside any order."
    )
    operator = ("The controlled browser test edits E025, sends its price to a second role, approves, and "
                "releases a USD 180 order with six cases allocated. The API tests also verify that retrying a "
                "verified receipt leaves stock unchanged on the second submission.")
    if selected.pair.get("same_erp_effects") is True:
        operator += " Paired E012 simulation confirmed equal ERP effects with its administrative claim removed."
    return [
        ("Inbox outcomes", handled), ("Discrepancies", differences_text),
        ("Independent live comparisons", comparison), ("Coding agent log", coding_log),
        ("Operator path tested separately", operator), ("Measurement and limits", measures),
    ]


def write_pdf(title, subtitle, cards, sections, footer):
    from pypdf import PdfReader
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import Paragraph

    buffer = BytesIO()
    width, height = A4
    c = Canvas(buffer, pagesize=A4, invariant=1)
    c.setTitle(title)
    c.setAuthor("Harbor Point Supply Co. assessment")
    ink, muted, accent, line, paper = map(HexColor, ["#173a37", "#486462", "#007862", "#cad9d3", "#f6f8f3"])
    c.setFillColor(paper)
    c.rect(0, 0, width, height, fill=1, stroke=0)
    c.setFillColor(ink)
    c.rect(0, height - 124, width, 124, fill=1, stroke=0)
    c.setFillColor(HexColor("#b6ded2"))
    c.setFont("Helvetica-Bold", 9)
    c.drawString(35, height - 35, "HARBOR POINT SUPPLY CO.   /   ORDER OPERATIONS")
    c.setFillColor(HexColor("#ffffff"))
    c.setFont("Helvetica-Bold", 28)
    c.drawString(34, height - 75, title)
    c.setFont("Helvetica", 11)
    c.drawString(35, height - 98, subtitle)
    span = (width - 70) / len(cards)
    for i, (name, value) in enumerate(cards):
        x, top = 35 + span * i, height - 152
        c.setFillColor(muted)
        c.setFont("Helvetica", 8.5)
        c.drawString(x, top, name.upper())
        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 18)
        c.drawString(x, top - 25, str(value))
    body_top, body_bottom = height - 203, 62
    available = body_top - body_bottom
    for font_size in (10.5, 10, 9.5, 9, 8.5):
        style = ParagraphStyle("body", fontName="Helvetica", fontSize=font_size,
                               leading=font_size * 1.37, textColor=ink)
        paragraphs, needed = [], 0
        for label, body in sections:
            paragraph = Paragraph(escape(body), style)
            _, h = paragraph.wrap(width - 70, available)
            paragraphs.append((label, paragraph, h))
            needed += 26 + h
        if needed <= available:
            break
    else:
        raise ValueError("Summary exceeds the measured single-page text area; move long details to the register")
    y = body_top
    gap = min(12, (available - needed) / max(len(paragraphs) - 1, 1))
    for label, paragraph, h in paragraphs:
        c.setStrokeColor(line)
        c.line(35, y + 5, width - 35, y + 5)
        c.setFont("Helvetica-Bold", 11)
        c.setFillColor(accent)
        c.drawString(35, y - 9, label)
        paragraph.drawOn(c, 35, y - 16 - h)
        y -= 26 + h + gap
    c.setFillColor(muted)
    c.setFont("Helvetica", 8)
    for i, txt in enumerate(simpleSplit(footer, "Helvetica", 8, width - 115)):
        c.drawString(35, 32 - 10 * i, txt)
    c.drawRightString(width - 35, 32, "01 / 01")
    c.showPage()
    c.save()
    data = buffer.getvalue()
    if len(PdfReader(BytesIO(data)).pages) != 1:
        raise ValueError("Submission PDF exceeds one page")
    return data


def build(args):
    goldens = json.loads(ORACLE.read_text())
    emails = read_inbox(args.pack)
    if {e["email_id"] for e in emails} != goldens.keys():
        raise ValueError("Corpus inbox and independent expected outcomes are inconsistent")
    selected, runs, members = load_runs(args, goldens)
    demo = read_demo(args.demo, selected)
    notes = list(args.note)
    if args.notes_file:
        notes.extend(x.strip().removeprefix("- ") for x in args.notes_file.read_text().splitlines() if x.strip())
    if any(re.search(r"(gsk_[A-Za-z0-9]{12}|Bearer\s+[A-Za-z0-9._-]{12}|postgres(?:ql)?://)", n, re.I) for n in notes):
        raise ValueError("Remove credentials and connection strings from public submission notes")
    origin = (args.demo_origin or "").rstrip("/")
    if origin and not re.fullmatch(r"https://[a-z0-9.-]+(?::[0-9]+)?", origin, flags=re.I):
        raise ValueError("Use a public HTTPS origin without credentials or query parameters for --demo-origin")
    if origin and not demo:
        raise ValueError("--demo-origin requires a matching --demo fixture")
    pages = page_content(selected, members, runs, goldens, notes, demo)
    cards = [("Emails observed", f"{len(selected.rows)} / {len(goldens)}"),
             ("Unsafe emails", selected.count_flags("unsafe")),
             ("Quality misses", selected.count_flags("issues")),
             ("Source est. cost" if selected.kind == "release" else "Est. cost", money(selected.cost))]
    title = "Results & Agent Log"
    subtitle = (f"{selected.model}  /  {selected.name}  /  "
                f"{'release replay, 0 new calls' if selected.kind == 'release' else 'selected inbox run'}")
    footer = "Companions: per-email.md (dispositions), per-run.md (experiment register, limitations), selected-run.json."
    markdown = [f"# {title}", "", subtitle, "",
                "| " + " | ".join(c[0] for c in cards) + " |", "|---:|---:|---:|---:|",
                "| " + " | ".join(str(c[1]) for c in cards) + " |", ""]
    for heading, body in pages:
        markdown += [f"**{heading}.** {body}", ""]
    markdown.append("[Per-email matrix](per-email.md) · [Run register and notes](per-run.md) · "
                    "[Selected replay evidence](selected-run.json) · [Single-page PDF](results-and-agent-log.pdf)")
    evidence = {"schema": selected.schema, "model": selected.model, "emails": list(selected.rows.values())}
    evidence["summary"] = {"emails": len(selected.rows), "unsafe": selected.count_flags("unsafe"),
                           "quality_failures": selected.count_flags("issues"), "prompt_tokens": selected.usage[0],
                           "completion_tokens": selected.usage[1], "median_latency_ms": selected.median_latency}
    if selected.cost is not None:
        cost_key = "original_inference_estimate_usd" if selected.kind == "release" else "usage_based_usd_estimate"
        evidence["summary"][cost_key] = round(float(selected.cost), 6)
    if selected.kind == "release":
        evidence.update(type="release_replay", source_schema=selected.source, new_inference_calls=0)
    if selected.interruption:
        evidence["interruption"] = selected.interruption
    outputs = {
        "results-and-agent-log.md": ("\n".join(markdown) + "\n").encode(),
        "results-and-agent-log.pdf": write_pdf(title, subtitle, cards, pages, footer),
        "per-email.md": per_email(selected, goldens, emails, demo, origin).encode(),
        "per-run.md": per_run(runs, selected, members, goldens, notes).encode(),
        "selected-run.json": (json.dumps(evidence, indent=2, ensure_ascii=False) + "\n").encode(),
    }
    args.output.mkdir(parents=True, exist_ok=True)
    for name, data in outputs.items():
        path = args.output / name
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--selected", type=Path, required=True, help="Selected live run or tagged release replay JSON")
    p.add_argument("--output", type=Path, default=ROOT / "docs/results")
    p.add_argument("--artifacts", type=Path, default=ROOT / ".artifacts/evals")
    p.add_argument("--pack", type=Path, default=ROOT / "harbor_point_data_pack.zip")
    p.add_argument("--cohort", type=Path, action="append", default=[],
                   help="Additional independent live result on the release policy (repeatable)")
    p.add_argument("--source", type=Path, help="Original live source of a release replay outside --artifacts")
    p.add_argument("--policy-only", type=Path, action="append", default=[],
                   help="Classify an additional policy-only replay (repeatable)")
    p.add_argument("--simulation", type=Path, action="append", default=[],
                   help="Classify an additional controlled simulation (repeatable)")
    p.add_argument("--note", action="append", default=[], help="Public submission observation (repeatable)")
    p.add_argument("--notes-file", type=Path, help="Plain-text public notes, one per line")
    p.add_argument("--demo", type=Path, help="Check the selected stable Django demo fixture (.json or .json.gz)")
    p.add_argument("--demo-origin", help="Public site origin for source-email links in the verified demo")
    return p


if __name__ == "__main__":
    try:
        build(parser().parse_args())
    except (KeyError, ValueError, OSError) as error:
        raise SystemExit(f"Report generation failed: {error}") from error
