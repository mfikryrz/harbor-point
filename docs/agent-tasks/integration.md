# Integration and release record

The lead owned the evaluation fixture, runtime, queues, deployment and handoff. The original assignments and acceptance criteria are preserved in the [task breakdown](briefs.md).

| Check | Evidence |
|---|---|
| Import the supplied data without altering opening balances. | The importer loaded 9 existing orders and 24 lines, 20 customers, 22 contact rows, 23 addresses, 30 products, 8 contract-price rows, 30 inventory rows, 2 supply rows and 40 emails. A second import of the same archive preserves decisions already made. |
| Separate provider failure from a business result. | Retriable calls preserve completed inference stages. The outbox records error class and HTTP status. A crashed transaction leaves no partial inventory movement. Duplicate delivery cannot allocate or notify twice. |
| Keep release evidence reproducible. | Independent runs use fresh PostgreSQL schemas. The initial wrong destination is preserved in the historical reports. A selected release replay carries the original per-email metrics. The report generator verifies that the source run and exported ERP fixture agree before writing the evaluator PDF. |
| Connect Vercel to Neon. | The stable production health endpoint returned `database=ready`. A second, access-controlled Vercel preview returned the Django health payload against the preview branch. A managed-worker smoke probe completed in Neon. |
| Keep the repository self-contained. | The bundle contains source, the locked dependencies, migrations, browser scenarios, source archive, evaluation fixtures, reproducible reviewer state and handoff documents. Reviewer passwords are delivered separately. |

Local testing used native PostgreSQL and Chromium. Compose is supplied for a conventional developer checkout. CI configuration is included for GitHub. The deployed project used the in-repository Vercel MCP release automation.
