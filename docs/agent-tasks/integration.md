# Integration and release record

The lead owned the evaluation fixture, runtime, queues, deployment and handoff. The original assignments and acceptance criteria are preserved in the [task breakdown](briefs.md).

| Check | Evidence |
|---|---|
| Import the supplied data without altering opening balances. | The importer loaded 9 existing orders and 24 lines, 20 customers, 22 contact rows, 23 addresses, 30 products, 8 contract-price rows, 30 inventory rows, 2 supply rows and 40 emails. A second import of the same archive preserves decisions already made. |
| Separate provider failure from a business result. | Retriable calls preserve completed inference stages. The outbox records error class and HTTP status. A crashed transaction leaves no partial inventory movement. Duplicate delivery cannot allocate or notify twice. |
| Keep release evidence reproducible. | Independent runs use fresh PostgreSQL schemas. The initial wrong destination is preserved in the historical reports. A selected release replay carries the original per-email metrics. The report generator verifies that the source run and exported ERP fixture agree before writing the evaluator PDF. |
| Connect Vercel to Neon. | The stable production health endpoint returned `database=ready`. A second, access-controlled Vercel preview returned the Django health payload against the preview branch. A managed-worker smoke probe completed in Neon. |
| Keep the repository self-contained. | The bundle contains source, the locked dependencies, migrations, browser scenarios, source archive, evaluation fixtures, reproducible reviewer state and handoff documents. Reviewer passwords are delivered separately. |

During the long-running second 20B experiment, a worker that was already waiting on provider quota had loaded an older unit-conversion function signature. Its next proposal attempt failed after storing the provider response. Restarting the evaluator on the frozen source tree reused the successful extraction checkpoint for E039, then committed the proposal once. Released Vercel functions use immutable deployment packages.

A restore regression advanced a PostgreSQL sequence before importing the opening snapshot. Two independently seeded contact tables then assigned different numeric IDs to the same contact. The initial Django fixture loader failed the unique business identity. The final loader matches contacts, contract prices, supply lines and order lines by their business keys. It preserves original case IDs and audit timestamps, imports one batch per table, and refuses to overwrite established case work. A fresh Neon PostgreSQL 17 schema restored the measured archive in 12.3 seconds and passed the balance reconciliation.

The operator and approver both signed into the public site through Chromium. The walkthrough opened the USD 672 order, all three E005 destinations, the price-edit form, the audit and the mailbox. In the isolated preview, a real operator submitted E025, a different user approved the special price, and the browser confirmed the USD 180 release. Both production shortage notices were delivered by the managed subscriber in one attempt per notice.

The Git bundle was cloned to an empty directory. Its locked dependencies installed using the local package cache. A fresh PostgreSQL schema restored the reviewer archive, reconciled all 40 emails and rejected a second install over existing cases. The final application suite passed 81 PostgreSQL, browser, service-level and reporting tests. Docker Compose validated the local service configuration. CI configuration is included for GitHub. The deployed project used the in-repository Vercel MCP release automation.
