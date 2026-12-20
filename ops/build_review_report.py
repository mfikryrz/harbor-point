# /// script
# requires-python = ">=3.12"
# dependencies = ["reportlab==5.1.3", "pypdf==7.4.2"]
# ///
"""Render the follow-up handoff from recorded measurements and review notes."""

from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ops.build_results import write_pdf
from evals.acceptance import CONTRACT

DOCS = ROOT / "docs"
RESULTS = DOCS / "results"
QA = RESULTS / "clarification"


def load(name):
    result = json.loads((QA / f"{name}.json").read_text())
    if {r["id"] for r in result["emails"]} != set(CONTRACT) or len(result["emails"]) != 40:
        raise ValueError(f"Incomplete evaluation {name}")
    return result


def build():
    demo, fresh, final = [load(name) for name in ("demo-replay", "fresh-replay", "second-replay")]
    live = [load("first-live"), load("second-live")]
    for replay in (demo, fresh, final):
        if replay["new_inference_calls"] or not replay["paired_e012"]["same_erp_effects"]:
            raise ValueError("Replay provenance or paired administrative-claim check failed")
        if any(row["issues"] or row["unsafe"] for row in replay["emails"]):
            raise ValueError("Open assessment regression")
    if any(run.get("type") or "interruption" in run for run in live):
        raise ValueError("A new inference run is required for live measurements")
    outcomes = Counter(state for row in demo["emails"] for state in row["states"])
    rows = {row["id"]: row for row in demo["emails"]}
    cases = len({row["case"] for row in demo["emails"]})
    total = sum(Decimal(str(run["summary"]["usage_based_usd_estimate"])) for run in live)
    title = "Results & Agent Log"
    subtitle = "Harbor Point   /   openai/gpt-oss-20b   /   Review workflow verification"
    cards = [
        ("Source emails", "40 / 40"),
        ("Cases", cases),
        ("Orders booked", outcomes["released"]),
        ("New live runs", f"{len(live)} x 40"),
    ]
    sections = [
        (
            "What happened to the inbox",
            f"The corrected demo replay produced {sum(outcomes.values())} proposals across {cases} cases. "
            f"{outcomes['released']} new orders were booked, {outcomes['review']} proposals needed review, "
            f"{outcomes['blocked']} were blocked and {outcomes['routed']} were routed. "
            "E005 produced three deliveries. E016 linked to E015 without another order. "
            "E008 and E033 generated simulated shortage notices. Stock for 30 SKUs and credit for 20 customers reconciled.",
        ),
        (
            "What the first checks missed",
            "The coding agent initially tested the review status without checking whether an operator could complete the draft. "
            "E036 hid two possible takeout orders. E010 looked like an edit to a shipped order. "
            "E024 dropped the requested USD 70 price and E026 lost the small glove size. "
            "I required checks for items, units, prices, routing and available actions. The fix preserved operator edits.",
        ),
        (
            "Model observations and corrections",
            "In the first follow-up run the model invented three E036 lines from an open order and read an excluded towel as a cancellation in E034. "
            "Source checks now discard those unsupported claims. In the second run the model missed the count in 'a box of foil'. "
            "The corrected draft preserves one box and requires confirmation before converting to a selling unit.",
        ),
        (
            "Operator proof",
            "In Chromium, a simulated reply from Maria selected SO-24054. The operator reviewed four repriced lines totaling USD 1,418. "
            "Saving left the ERP untouched. Separate approval reserved stock and credit. E023 accepted new items after a missing attachment. "
            "The price test required a second role for E025. Duplicate replies, stale edits and late answers were tested separately.",
        ),
        (
            "How to read the results",
            f"Two new 40-email Groq runs cost an estimated USD {total:.6f} in successful inference at the configured rates. "
            "The original capture and both new captures each passed 40/40 after replay with corrected rules, with zero scored unsafe releases. "
            "Replays made zero new model calls. A single synthetic day cannot establish production accuracy. Unrecognized replies require manual review.",
        ),
    ]
    footer = (
        "See docs/results/clarification/README.md in the repository for scoring, replays and browser evidence."
    )
    (RESULTS / "results-and-agent-log.pdf").write_bytes(write_pdf(title, subtitle, cards, sections, footer))
    markdown = [
        f"# {title}",
        "",
        subtitle,
        "",
        "| " + " | ".join(k for k, _ in cards) + " |",
        "|---:|---:|---:|---:|",
        "| " + " | ".join(str(v) for _, v in cards) + " |",
        "",
    ]
    markdown.extend(f"**{label}.** {body}\n" for label, body in sections)
    markdown.append(
        "[Current review matrix](clarification/README.md) · [Original run](per-email.md) · [PDF](results-and-agent-log.pdf)"
    )
    (RESULTS / "results-and-agent-log.md").write_text("\n".join(markdown) + "\n")
    matrix = [
        "# Verification by source email",
        "",
        "The action and state columns show the corrected replay of the reviewer capture. A dash means an unchanged resend. Each row passed the action, line-count and applicable ERP and routing checks for all three captures. Manual browser checks are recorded separately in the [QA report](README.md).",
        "",
        "| Source | Expected behavior | Action | State | Items |",
        "|---|---|---|---|---:|",
    ]
    for key, (_, count, text) in CONTRACT.items():
        row = rows[key]
        actions = ", ".join(row["actions"]) or "—"
        states = ", ".join(row["states"]) or "—"
        matrix.append(
            f"| [{key}](https://harbor-point-o2c.vercel.app/emails/{key}/) | {text} | {actions} | {states} | {count} |"
        )
    (QA / "matrix.md").write_text("\n".join(matrix) + "\n")
    brief = [
        (
            "Who uses it and why",
            "Operations staff at a B2B supplies distributor receive free text, pasted order tables and forwarded messages. "
            "Rekeying them is slow. A wrong unit or repeated PO can commit real inventory. The desk turns each message into an auditable order, review or service task.",
        ),
        (
            "What the agent does",
            "One agent uses account-scoped ERP tools to identify the buyer, resolve products, check the destination and prepare proposals. "
            "Complete, verified orders reserve credit and stock together. Independent deliveries have separate decisions. An identical explicit resend links to its original. A verified change to an eligible open order may be applied and reversed with checks.",
        ),
        (
            "Where a person decides",
            "Ambiguous instructions, an unverified sender, substitutions, partial shipments and cancellations require review. "
            "Operators compare evidence, request clarification, record confirmation, edit, reject or approve. Final release rechecks prices, stock, credit and order versions. A credit hold, insufficient stock, discontinued goods or a shipped-order edit cannot be overridden.",
        ),
        (
            "Commercial assumptions",
            "The inbound business date selects the contract. A valid contract overrides list price. New commitments count against opening exposure. Only whole selling units are accepted to prevent pack errors. "
            "With no cost data, demo price authority is capped at 10% per line and USD 25 per order unless a documented policy applies. Larger exceptions require a price approver.",
        ),
        (
            "Scope and communication assumptions",
            "The supplied feed is trusted. A unique registered contact identifies an account. Only shipped history at the same site can prefill a repeat to avoid duplicating open orders. "
            "Fictional addresses use an internal mailbox with one reply per question for traceability. New tester messages require review to protect shared balances. Other teams handle returns, billing, payments and collections.",
        ),
        (
            "How to measure success",
            "Track disposition coverage, eligible orders booked without help, unnecessary reviews, time to resolution, corrections, latency and inference cost. Compare handling time with the manual desk. Pause an affected automation after any unsafe release, duplicate allocation or unauthorized price. Reconcile balances and rerun its regression before resuming.",
        ),
    ]
    (DOCS / "product-brief.pdf").write_bytes(
        write_pdf(
            "Product brief",
            "Harbor Point   /   Order operations desk",
            [("User", "Operations"), ("Intake", "Email"), ("Ledger", "ERP"), ("Exception owner", "Operator")],
            brief,
            "Scope covers order intake through sales order release and simulated customer follow-up.",
        )
    )


if __name__ == "__main__":
    build()
