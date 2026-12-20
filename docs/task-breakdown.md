# Implementation assignments
Recorded before dispatch. The submitted assessment PDF and the archive README are the source of business rules. Every agent works in the same repository. Runtime behavior must generalize beyond the supplied email IDs.

## Ledger and import
Build typed Django ERP models in o2c/erp and operational models in o2c/workflow/models.py. Implement the snapshot importer (management command import_pack), atomic order/price/revision/cancellation operations and ledger tests. Acceptance: preserve source IDs/balances/allocations, reimport is idempotent, E001 is USD 672, held or over-limit accounts cannot release, concurrent approvals cannot double allocate or release. Append-only history, separate revision and customer-price approvals, deterministic command IDs. Publish exact model/service names rapidly to intake and console.

## Intake agent
Build the Groq-powered intake agent, schema, typed ERP lookup and draft tools, catalog resolution, classification, linking and safe routing in o2c/agent. Use a real Groq tool-call step for ERP work and a separate strict extraction step. Provide an injectable model interface for offline CI, never label synthetic fixtures as model results. Acceptance: dispositions for 40 emails, explicit SKU conflicts and absent facts preserved, multiple destinations, E012 normal handling, resend matching and fresh PO separation. Capture prompt/model, usage, calls/evidence, avoid storing secrets or hidden reasoning. Write agent tests. Root calls process_email(email_id) in o2c.agent.pipeline; it must be retry safe.

## Operations console
Build an accessible, original Django operations UI in o2c/console with list/detail, per-destination progress, line and header editing, role-based approvals, price queue, undo, rejection, feedback, trace history, and simulated customer mailbox. Use the ledger services and version checks. Acceptance: E005 independent proposals, saving draft never releases, E025 price requires appropriate authority, E008 notification visible, stale edits recoverable; test registered routes and browser workflow. Root includes o2c.console.urls at /. Coordinate directly with ledger on model/API, read the shared contract below.

## Integration, quality and delivery (lead)
Own settings, dependencies, runtime/CI, worker, outbox delivery/reconciliation, Groq experiments, independent goldens, deployment and documentation. Verify from a clean import, reconcile all 40 messages using actual timestamps and recorded failures. Record actual model/provider limitations. Provide English handoff and bilingual architecture guide. No real customer email delivery.

## Common contract
Use Django app labels erp, workflow, console, agent, ingest. ERP models: Customer, Contact, Address, Product, ContractPrice, Inventory, IncomingSupply, SalesOrder, SalesOrderLine. For master models use source identity as primary key (customer_id, ship_to_id, sku, so_number); foreign keys named customer, product, order. Operational models Email (email_id string PK, received_at, sender, subject, body, attachments, status, case FK nullable); Case; Proposal (case FK, status, version, customer FK nullable, ship_to FK nullable, target_order FK nullable, action, reasons JSON, evidence JSON, customer_po, requested_date, order FK nullable); ProposalLine (proposal FK, product FK nullable, description, quantity nullable, unit_price nullable, requested_price nullable, issues JSON); AuditEvent; Notification. Ledger owns final details and must communicate concrete interfaces. Root owns Job and FlowControl in o2c/jobs as a separate app. Jobs reference email/notification PK as text. Use case-per-initial-email, link resends to same case. Terminal email status means processed/routed even if operators have work. Core operations work in PostgreSQL with standard Django ORM. Demo time is the inbound email's business date. Agent and console must use the same business services for ERP mutations.

## Ledger follow-up: demonstrated recovery from shortage and architecture documentation
Implement an idempotent receipt for verified externally sourced stock (SKU, quantity, receipt reference, operator identity and explanation). Only an authorized operator may record it. It must not invent an alternate source, release a blocked order automatically, or mutate seed history. Add command and regression test; coordinate with console if a small UI action is appropriate. Draft the two architecture guides and product brief in docs/, accurately describing the implemented authority/transaction boundaries and limitations. Acceptance: replaying one receipt cannot increase inventory twice; funding/availability is checked again before release; bilingual guides agree with code.

## Reporting follow-up
Build the evidence-only handoff report generator. Use the actual isolated replay result JSON in .artifacts/evals and the stable selected demo export; produce an English single-page Results & Agent Log (Markdown plus a measured one-page PDF) and a human-readable per-email matrix with expected outcome, actual action, state and deviations. Retain measured token counts, cost estimates and caveats; exclude provider secrets. Distinguish independent full live runs, short baselines, controlled simulations and policy-only replay. No invented counts or claims. Store the generator in ops/ and reports in docs/results/; the lead will rerun it after final model selection and add any deployment-specific limitations.

## Operator review follow-up · original requests

> sekarang kita bahas yang ini, order ini berarti mintanya untuk membuat order seperti biasa ya? tetapi sistem gagal untuk mencari order tsb?

> Nah disamping kesalahan tersebut, aku melihat juga belum ada menu untuk bertanya secara spesifik kepada maria dari operator dikirimkan melalui email dan mendapat balasannya, apakah aku benar?

> Aku melihat banyak sekali menu-menu yang masih banyak belum sesuai dan tidak expected. Aku minta kamu untuk mengatasi dua permasalahan tersebut ditambah kamu lakukan pengujian secara keseluruhan disesuaikan dengan brief assesment "AI Engineer Assessment - Agent-Native Order-to-Cash.pdf" agar tidak terjadi masalah ini lagi! Pastikan pengujian setelah itu perbaikan semuanya EXPECTED

> Please implement the plan.

Acceptance checks used for this follow-up

- E036. Show the shipped alternatives and differences. Reprice without touching the old SO. Ask Maria, accept a simulated reply, review the proposed changes, apply, approve separately. Late, stale or duplicate replies must leave commitments alone.
- Resolve zero-line drafts. Preserve the original buyer evidence when adding or removing an item. Check E010, E023, E024 and E026 explicitly. Exercise role restrictions and queue failure recovery.
- Check every source and linked editor, order, mailbox, audit, pricing and control surface at desktop, tablet and phone widths. Exercise the decisions against real PostgreSQL transactions on isolated data. Reconcile stock and credit. Keep prior reviewer decisions intact.
- Machine-readable checks live in [acceptance.json](../evals/acceptance.json), [acceptance.py](../evals/acceptance.py) and [goldens.json](../evals/goldens.json).
