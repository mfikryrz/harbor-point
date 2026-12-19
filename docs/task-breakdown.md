# Task breakdown — Harbor Point agent-native Order-to-Cash

Three AI coding agents built the ERP ledger, email intake and operator console. The implementation lead owned integration, experiments and delivery. The shipped application runs one intake agent. Django owns case state, operator permissions and ERP transactions.

The blockquotes below reproduce the written assignment briefs from the implementation conversation. Each is followed by an acceptance check or correction recorded during delivery. Email IDs identify test cases. The implementation was required to generalize from email content and ERP facts. [Original assignment record](agent-tasks/briefs.md)

## Handoff between agents

The ledger agent published the model and service contract for intake and console. Intake called the ledger to create or revise an order. The console called the same services with an authenticated operator and the displayed proposal version. The lead’s worker called `process_email(email_id)`. Finishing intake meant the email had a recorded disposition, including cases still waiting for a human. [Shared contract](agent-tasks/ledger-contract.md)

## 1. ERP ledger and snapshot import

**Owner** — Ledger coding agent.

> Build typed Django ERP models in o2c/erp and operational models in o2c/workflow/models.py. Implement the snapshot importer (management command import_pack), atomic order/price/revision/cancellation operations and ledger tests. Acceptance: preserve source IDs/balances/allocations, reimport is idempotent, E001 is USD 672, held or over-limit accounts cannot release, concurrent approvals cannot double allocate or release. Append-only history, separate revision and customer-price approvals, deterministic command IDs. Publish exact model/service names rapidly to intake and console.

The intake and console agents needed the same release command. The ledger agent owned that interface. Two concurrent approvals for the last available unit had to produce one allocation. A failure after the inventory write had to roll back the order, reservation and audit together. [Shared service contract](agent-tasks/ledger-contract.md) · [PostgreSQL ledger tests](../tests/test_ledger.py)

## 2. Interpret each email and act through ERP tools

**Owner** — Intake coding agent.

> Build the Groq-powered intake agent, schema, typed ERP lookup and draft tools, catalog resolution, classification, linking and safe routing in o2c/agent. Use a real Groq tool-call step for ERP work and a separate strict extraction step. Provide an injectable model interface for offline CI, never label synthetic fixtures as model results. Acceptance: dispositions for 40 emails, explicit SKU conflicts and absent facts preserved, multiple destinations, E012 normal handling, resend matching and fresh PO separation. Capture prompt/model, usage, calls/evidence, avoid storing secrets or hidden reasoning. Write agent tests. Root calls process_email(email_id) in o2c.agent.pipeline; it must be retry safe.

The buyer’s written SKU, quantity and destination were acceptance evidence. In the first live trials, both models sent E034 to the default address. The follow-up was to resolve the registered destination in the forwarded text and rerun the original extractions. Northgate then received the order with the excluded towels omitted. Provider limits also led to a change in the default path. The application now fetches scoped ERP evidence, makes one strict Groq extraction call and invokes the guarded proposal tool. [Intake corrections](agent-tasks/intake.md) · [Intake tests](../tests/test_intake.py)

## 3. Give operators control over individual proposals

**Owner** — Console coding agent.

> Build an accessible, original Django operations UI in o2c/console with list/detail, per-destination progress, line and header editing, role-based approvals, price queue, undo, rejection, feedback, trace history, and simulated customer mailbox. Use the ledger services and version checks. Acceptance: E005 independent proposals, saving draft never releases, E025 price requires appropriate authority, E008 notification visible, stale edits recoverable; test registered routes and browser workflow. Root includes o2c.console.urls at /. Coordinate directly with ledger on model/API, read the shared contract below.

For E005, an operator had to see Downtown, Eastside and Northgate in one case and inspect each delivery separately. E025 exercised the permission boundary. Six cases at USD 30 against an ERP price of USD 34 produce a USD 24 discount, but the 11.76% line discount exceeds the 10% delegation. In the hosted preview, the operator submitted the price, the approver authorized the current version, and a separate release booked USD 180. [Console checks](agent-tasks/console.md) · [Two-role browser test](../tests/test_console_browser.py)

## 4. Own integration, evaluation and deployment

**Owner** — Implementation lead.

> Own settings, dependencies, runtime/CI, worker, outbox delivery/reconciliation, Groq experiments, independent goldens, deployment and documentation. Verify from a clean import, reconcile all 40 messages using actual timestamps and recorded failures. Record actual model/provider limitations. Provide English handoff and bilingual architecture guide. No real customer email delivery.

Process the inbox by receipt time and compare each disposition with expectations written before the model trials. Recompute inventory allocations and customer credit from the persisted ERP. Verify the hosted worker by submitting a job and observing completion in Neon. The deployed transport is Vercel Queues. Two full live trials per model finished. Groq quota interrupted the planned third trials at 0/40 emails for 20B and 9/40 for 120B. [Integration record](agent-tasks/integration.md) · [Expected outcomes for all 40 emails](../evals/goldens.json) · [Trial register](results/per-run.md)

## 5. Recover a shortage after a verified warehouse receipt

**Owner** — Ledger coding agent, with the console agent integrating the operator action.

> Implement an idempotent receipt for verified externally sourced stock (SKU, quantity, receipt reference, operator identity and explanation). Only an authorized operator may record it. It must not invent an alternate source, release a blocked order automatically, or mutate seed history. Add command and regression test; coordinate with console if a small UI action is appropriate. Draft the two architecture guides and product brief in docs/, accurately describing the implemented authority/transaction boundaries and limitations. Acceptance: replaying one receipt cannot increase inventory twice; funding/availability is checked again before release; bilingual guides agree with code.

The product discussion left room for the operator to find stock before the deadline. The acceptance test posted the same 15-case physical receipt twice. On-hand stock increased by 15 once, and the proposal still required a fresh release decision. E008 also retained its simulated customer notice. [Receipt implementation](../o2c/workflow/receiving.py) · [Ledger tests](../tests/test_ledger.py) · [Indonesian architecture guide](architecture.id.md)

## 6. Produce the evaluator report from measured runs

**Owner** — Console coding agent, with final model selection and publication by the lead.

> Build the evidence-only handoff report generator. Use the actual isolated replay result JSON in .artifacts/evals and the stable selected demo export; produce an English single-page Results & Agent Log (Markdown plus a measured one-page PDF) and a human-readable per-email matrix with expected outcome, actual action, state and deviations. Retain measured token counts, cost estimates and caveats; exclude provider secrets. Distinguish independent full live runs, short baselines, controlled simulations and policy-only replay. No invented counts or claims. Store the generator in ops/ and reports in docs/results/; the lead will rerun it after final model selection and add any deployment-specific limitations.

The selected reviewer state reused 40 real Groq extractions after the ERP rules were corrected. The reporting follow-up required the generator to check the original per-email usage, case links and order writes, label the release replay as zero new calls, and keep the original E034 failures visible. The PDF generator also checks the one-page limit. [Report generator](../ops/build_results.py) · [Reporting tests](../tests/test_results.py) · [One-page results](results/results-and-agent-log.pdf)
