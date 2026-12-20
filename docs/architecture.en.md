# Order desk architecture

The application takes a message from Harbor Point’s order inbox to an auditable ERP action or a specific human decision. The same Django business commands serve the agent and the operator interface. PostgreSQL holds the operational record across requests. The agent receives narrowly scoped ERP tools and each command enforces the authority to act.

## Runtime and communication

```mermaid
flowchart LR
    pack["ERP SQLite + inbox JSONL"] --> import["import_pack"]
    import --> db[("Operational PostgreSQL")]
    browser["Operator browser"] -->|HTTPS and session| web["Django console"]
    web --> commands["Order and price commands"]
    q["QStash callback or Vercel Queues subscriber"] -->|Job ID| worker["Django job handler"]
    worker <-->|HTTPS JSON| model["Groq model"]
    worker -->|Account-scoped lookups| db
    worker --> commands
    commands -->|Atomic changes| db
    worker -->|Record simulated delivery| db
    db -->|Case history and mailbox| web
```

| Component | Interface and ownership |
|---|---|
| Importer | Python opens the supplied SQLite snapshot read-only and reads the JSONL inbox from the ZIP. A database transaction loads the nine ERP tables, converts decimals, dates and units, and records a pack digest. Reimporting the same pack preserves the live order state. |
| Web application | Django templates, forms and lightweight JavaScript serve the operator UI. Authenticated POST requests use Django session and CSRF protection. Each proposal command includes the displayed version. The UI shows a conflict when another user changed the proposal. |
| Worker and persistence | The deployed Vercel Queues topic carries job IDs to a subscriber. It calls the shared Django handler and publishes due work on completion. Delayed jobs handle retries and a daily Vercel Cron tick picks up overlooked work. QStash is an alternative transport with signed HTTPS callbacks. Its SDK verifies the destination and body. Both transports and the local management worker use the same PostgreSQL job table and handlers. |
| Model and tools | In the default `O2C_INFERENCE_MODE=single`, the application selects source terms, reads account-scoped ERP evidence, and sends it with the email in one strict-schema Groq call. Pydantic validates intents, items, units, dates and quotations. The intake worker invokes the persisted `save_proposal` business tool. In `two_stage` mode, a preceding Groq call selects the `inspect_erp` arguments. Completed inference stages are checkpointed by message, model, prompt version and source digest. |
| Decision services | Catalog matching, selling-unit conversion, price, credit, order identity, inventory and shipment checks are implemented in Python and the Django ORM. A model response cannot select a database role, set a price approval flag or create a generic SQL command. |
| Cloud and development tools | The deployed Django project runs on Vercel with PostgreSQL on Neon. Two Neon branches allow isolated changes. Runtime uses a pooled database connection. Migrations can use the direct connection. Neon and Vercel MCP support developer setup and inspection. The running order desk uses SQL and HTTPS. |

## From email to decision

1. Each evaluation starts from the 07:00 snapshot of 2 November 2026. Jobs are ordered by actual receipt time and then email ID. The sender’s local business date governs interpretation of dates and contract validity. A case waiting on an operator is already a recorded intake disposition.
2. The envelope determines the account lookup. The tool can search descriptions and fetch that account’s order history. The agent extracts source evidence and proposes a request for each intent and destination. A written SKU conflicting with its description, uncertain units or missing quantities require clarification. An unavailable database lookup cannot establish a shortage.
3. A case can have several proposed deliveries and several source emails. For an automatically linked resend, the system checks explicit resend intent, customer, PO and unchanged request details against one previous case. Different POs from one sender remain separate. Related corrections and order references stay visible.
4. Unambiguous proposals can release automatically. The command rechecks source contact, ship-to, SKU, selling units, duplicate PO, current stock, price and credit at commit. Operators can save incomplete drafts. A human-saved draft awaits explicit release. The customer, proposal, affected stock and target order are locked as applicable.
5. A verified shortage creates a pending notification. Simulated delivery has its own status and idempotency key. When alternate supply actually arrives, an authorized operator can post a receipt with the SKU, quantity, unique warehouse receipt-line reference and evidence. This increases on-hand stock once. The case remains open for a fresh order decision.
6. The audit records source email, evidence, model ID, prompt version, tool calls, decision actor, and transaction outcomes. A complaint, invoice discrepancy, quote or return is routed with the relevant references. The operations team can report a wrong decision, pause an affected automated flow and track recovery.

## Authority and concurrency

| Invariant | Enforcement |
|---|---|
| Price and credit | An active dated contract overrides list price. An operator submits each price exception. Standard delegated authority requires at most 10% per line and USD 25 total discount. A documented customer-specific delegation can substitute. Above the applicable limits a user with `workflow.approve_price` records the basis for approval. A draft edit invalidates existing approval. |
| Stock and order commitment | A single transaction writes the order, lines, inventory deltas, net credit reservation and audit. Customer and inventory locks serialize simultaneous releases. Available quantity equals on-hand less allocated. Opening balances are preserved and ERP credit reservations cover incremental post-snapshot exposure. |
| Existing orders | Open line revisions use the target order version and must match any PO the buyer supplied. If a revision also requests a different delivery date, it is held for clarification. A partially shipped change requires review and preserves shipped quantities. A shipped order stays locked. Undo verifies the order and shipment state against the recorded post-change snapshot before reversing inventory and credit deltas. |
| Retry and operator control | A proposal, version and command identify a business action. Matching replays reuse the successful result. A changed payload or stale version receives a conflict. Temporary provider errors are retried by a leased job, with bounded attempts and an explicit parked state. The scheduler reconciles pending work. A paused flow routes work to review. |
| Customer input | The complete email remains available for inspection. Model-facing input distinguishes administrative notes from buyer terms. Only ERP rules or authenticated decisions can change commercial authority. The operator can see the requested price and reference price together. |
| Human edits | A registered sender can order only for its registered accounts. An unregistered sender or a sender shared across accounts requires explicit human verification of the selected account. Replacing a resolved or explicitly written SKU, changing a stated delivery date or PO, or raising a quoted buyer price requires the operator to record the buyer’s confirmation. The edit history preserves the evidence and before-and-after values. |

## Operating surfaces

| Surface | Purpose |
|---|---|
| `/`, `/cases/<id>/`, `/proposals/<id>/edit/` | Inspect the inbox, compare sources, inspect independent proposals and save field edits. |
| `/pricing/`, `/activity/`, `/controls/` | Inspect price decisions, decision evidence, audit history, issues and workflow controls. Operators and price approvers use distinct permissions. |
| `/tester/`, `/tester/new/`, `/tester/emails/` | A separate tester signs in to answer delivered questions, submit fictional mail and search examples or previous tests. |
| `/mailbox/` | Read simulated customer notices and inspect messages whose delivery has not completed. |
| `POST /internal/jobs/dispatch`, `POST /internal/jobs/reconcile`, `GET /healthz` | Process a known job, publish due jobs and test database connectivity. The first two require QStash authentication. |
| `GET /internal/jobs/tick` | Vercel Cron presents its bearer credential and asks the scheduler to publish due work. A credentialed delivery probe can submit a job and read its recorded state. |

Use `python manage.py import_pack` to seed a fresh environment. Use `python manage.py drain_jobs --watch` for the local worker. The receipt command accepts `--proposal`, `--sku`, `--quantity`, `--reference`, `--operator` and `--note`. Each physical receipt line needs a unique reference. For hosted workers, `O2C_QUEUE_TRANSPORT=vercel` selects the deployed Vercel Queues transport and `qstash` selects signed callbacks. When unset, a configured QStash token selects QStash and other hosted environments use Vercel Queues.

The authenticated live delivery probe published a job through Vercel Queues. Its subscriber recorded `done` in Neon after one attempt. The alternate QStash callback has local verification coverage. A job delivery probe measures transport, so the separate evaluation report covers actual model inference.

On the isolated preview, a fresh quotation followed the full path from queued email through Groq to a routed proposal. The subscriber processed it in one attempt and the sales-order count stayed constant. In the published 40-email state, E018 creates separate returns and accounts-receivable tasks, and E027 keeps its complaint alongside the blocked order.

## Verification and boundaries

The replay harness compares actual proposal states and ERP effects against an independent fixture for all 40 messages. Live runs preserve usage, model ID, errors and measured latency. Static model fixtures serve repeatable transaction and UI tests. PostgreSQL tests exercise concurrent stock and credit allocation, replay, rollback and stale approvals. The submission report distinguishes live inference from simulations and records incomplete runs.

Customer communication is simulated. The inbox receives the supplied data pack and explicitly labeled test messages and the operational system does not send external email. The AI service sees order text and scoped ERP evidence. Model credentials belong to the server. CI/CD, project secrets, MCP login and evaluator access are covered in the project README and deployment instructions. [Project README](../README.md) · [Indonesian guide](architecture.id.md)

## Resolving an incomplete order

1. The case joins the history references collected at intake to sales orders for the verified account, site and business date. Operators compare quantities and inspect open orders. Only a shipped order can supply a repeat draft. Prior POs, dates and prices stay with the original.
2. **Request clarification** prepares an editable question from the ERP comparison and unresolved lines. Django verifies the source contact again, locks the proposal and stores a versioned `Clarification`, an outbound `Notification` and an audit event in one transaction. Each proposal allows one outstanding question. The queue wakes after commit.
3. A signed-in tester uses **Buyer inbox** to simulate one reply from that registered fictional address. The application binds the reply to the question on the server. The separate `reply` job checks a complete order reference, a unique napkin choice between otherwise matching orders or an explicit list of active SKUs and selling units. This step uses scoped Python tools and consumes no model tokens. Conflicts and other wording stay visible for manual review. The original inbox still has 40 source messages.
4. The operator inspects the reply beside the proposed changes. A preview reads current stock, credit and the authoritative price for the order date. **Apply to draft** records evidence, closes the question and resets price authorization. **Approve and release** locks the relevant ERP rows, validates again and commits the order, reservations and audit event together. An open question blocks release and price approval. Closing a question without applying it requires a note.
5. The audit retains the original inference and each follow-up, including question, delivery, reply, match result and operator action. The inbox filters **Awaiting reply** and **Reply received** use open questions only. The worker backs off on failure and parks the fourth failed attempt for a supervised retry.

[Checks and screenshots](results/clarification/README.md) · [Operator workflow tests](../tests/test_operator_journeys.py)

## Tester access and email intake

Only a dedicated account with `workflow.simulate_email` and no operational authority can access the simulator. A reply is bound to the delivered question and its registered recipient. It goes back to the original case. Operators can send questions and inspect delivery and reply records. Both the request handlers and workflow services enforce role checks.

The compose form accepts fictional senders from the contacts and supplied examples. A submission UUID prevents a double click from creating two messages. The application sets the destination and records the tester account. A `T-` message wakes the intake worker after commit and uses the same extraction and validation as an imported message. Actual receipt time determines queue order. The latest business date in the source pack governs relative dates and prices. Resends link within the same source and tester scope. Test orders require human approval even when every ERP check passes. An operator can commit an approved change to the shared demo ERP.
