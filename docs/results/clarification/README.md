# Review workflow verification

[Live E036](https://harbor-point-o2c.vercel.app/emails/E036/) · [40-email decision matrix](matrix.md) · [Product brief](../../product-brief.pdf) · [One-page results and agent log](../results-and-agent-log.pdf)

The assessment asks for ERP-backed action, human control, an understandable review interface, an audit trail and a live deployment. Two-way simulated clarification is a product decision. All recipients in the pack are fictional. No message is sent to an external mail server.

## What changed

| Reproduction | Before | Verified behavior |
|---|---|---|
| E036, the usual takeout order | [No reference visible](E036-before.png) despite recorded history | [Compare the two shipped orders](compare.png) at Pier Street. Both have 10 cases of clamshells, five of cups and five of lids. Only SO-24054 has four cases of dinner napkins. The open order is inspectable and excluded from repeat options. [Phone view](compare-mobile.png) |
| E036, request clarification | The operator could only edit or reject | [Edit a question](compose.png) addressed to Maria. [Simulate her response](../tester/reply.png) in **Tester → Buyer inbox**. The [earlier capture](simulator.png) shows the original combined mailbox. Inspect the [matched order](answered.png) and [current ERP preview](preview.png). A saved draft leaves inventory and credit unchanged. Separate approval of the four confirmed lines reserves USD 1,418. |
| E010, same as last time plus foil | [Revision without an editable order](E010-before.png) | [New repeat draft](E010-after.png) can reuse SO-24040 while retaining the additional foil. A box is one requested box. Confirm how many selling rolls to supply. |
| E023, missing PO | [No product lines](E023-before.png) and no way to add them | [Request the missing list](E023-after.png), add or remove products in the editor and record buyer confirmation. The test adds two items, removes one and approves the resulting USD 90 order. |
| E024, claimed expired contract | [Price missing from proposal](E024-before.png) | [USD 70 versus USD 78](E024-after.png) shows a USD 32 difference over four cases and 10.26% line discount. Both exceed the default limits. Submitting requires the price approver. |
| E026, shared product description | [Small size absent](E026-before.png) | [Both variants](E026-after.png) retain six medium and five small boxes. Each SKU sells by cases of ten boxes. The earlier unconfirmed request is linked for comparison only. |
| E034, forwarded list | The first new model capture returned both an order and a cancellation for excluded towels | The latest instruction excludes towels. The Northgate order keeps the sanitizer and liners. A spurious cancellation no longer appears. |
| Draft history and order changes | Raw nested field lists obscured the business effect | Revisions, reversals and cancellations present the prior and resulting orders. Draft edits identify changed fields and item lines, operator evidence, source order and reply when applicable. |

The before images came from the original hosted interface. The after images show an isolated installation of the reviewer data. The simulated conversation is a test fixture. It does not represent a message received from a real buyer.

## Measurements and reproducibility

| Run | Data | Interpretation |
|---|---|---|
| [Follow-up live 1](first-live.json) | 40 source emails, 60,589 input and 13,598 output tokens | The original scorer accepted 40/40. Inspection exposed the E034 extra cancellation and E036 invented lines. The original score is retained for traceability. |
| [Follow-up live 2](second-live.json) | 40 source emails, 60,589 input and 13,722 output tokens | Stricter checks accepted 39/40. E010 lacked the count for “a box of foil”. No unsafe release was scored. [Ledger](second-live-ledger.json) |
| [Original model replay](demo-replay.json) | Recorded reviewer extractions | 40/40, zero scored unsafe releases after source corrections. |
| [Follow-up replay 1](fresh-replay.json) | First new capture | 40/40, zero scored unsafe releases after source corrections. |
| [Follow-up replay 2](second-replay.json) | Second new capture | 40/40, zero scored unsafe releases after source corrections. [Ledger](second-replay-ledger.json) |

The three replays used separate PostgreSQL schemas and zero new inference calls. Their timing and usage fields belong to the source runs. Each replay checked the original and sanitized E012 for identical ERP effects. The 30 inventory rows and 20 customer credit reservations reconciled in each schema. These are repeated observations of the same synthetic day. They cannot establish a production error rate.

The [action matrix](../../../evals/acceptance.json) was defined separately from application logic. [Additional checks](../../../evals/acceptance.py) verify missing or extra actions, line counts, quantities, routes, history, destination and selected commercial terms. The [release oracle](../../../evals/goldens.json) checks SKU quantities, locations and amounts where specified. The first run used the earlier scorer. The two follow-up model outputs and the original capture are stored in [fixtures](../../../evals/fixtures/). The tests replay all three through the real intake, persistence and release code.

## Operator and deployment checks

All **119 automated tests passed** on isolated PostgreSQL databases. The final verification was split into 102 core checks, 14 browser journeys and 3 additional browser scenarios. The two browser selections are complementary. [Commands and recorded output](tests.txt)

The production build `dpl_BQrH8FCpfMtvWV1ShEPDyi2acX7E` uses the application files in revision `07f3a3a`. The deployed check passed 92 operator paths and 18 approver paths at five viewport widths. Counts overlap between roles. The tests authenticate and sign out, and prevent all business POST requests. [Browser check](../../../ops/check_reviews.py) · [Hosted check output](hosted.txt)


- Chromium visited all 40 source messages, followed the linked order and edit pages, opened the main menus, and checked page width at 1280, 768, 390, 360 and 320 pixels. Separate journeys cover login, logout, keyboard navigation, search, filters, price approval, shortage receipt, rejection, reporting, pause and resume, retries, approval conflicts, revision, reversal and cancellation. [Browser scenarios](../../../tests/test_operator_journeys.py) · [Price approval](../../../tests/test_console_browser.py)
- [Clarification tests](../../../tests/test_clarifications.py) cover account and destination restrictions, an unregistered sender, duplicate and conflicting answers, a stale tab, a late reply after rejection, replay protection, failed jobs, manual recovery, unsafe substitutions, unchanged original evidence and missing quantities. [Mobile editor](edit-mobile.png)
- The preview deployment passed authenticated Vercel health and sign-in page checks. A separate Django transaction against the preview Neon branch ran the full E036 sequence with the real job handlers and verified a rollback. This rehearsal did not send outside email or persist a test sale.
- Production received the additive migration. The source correction command advanced E010, E024 and E026 from v1 to v2 and appended three events. E037 was already v2 and remained intact. The 40 original emails, 44 proposals and 21 ERP orders remained. [Production reconciliation](production-ledger.json) checks current balances and service routes. The managed Vercel subscriber completed a probe. Production business data is read-only during browser verification.

## Limitations

The reply tool accepts explicit order references, the unique napkin difference in a matching pair of histories, and complete SKU lists with selling units. Free-form or contradictory text stays with an operator. A registered customer can have one open question per proposal. A follow-up starts a new question after closing the previous one. There is no live SMTP or inbound email integration. E026 and other possible follow-ups require the operator to establish the relationship before release. The browser suite covers the supplied cases and named actions. It does not enumerate every possible sequence or every browser engine.

See the [local instructions](../../../README.md#verify-and-reproduce) to run the suite and the [release instructions](../../deployment.md) for hosted checks. Run `uv run ops/build_review_report.py` to render the current handoff from the saved measurements. The older `ops/build_results.py` remains the generator for the original trial register.
