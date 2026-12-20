# Harbor Point Order Desk

An order operations workspace for the fictional Harbor Point Supply Co. One agent interprets the buyer’s email and uses scoped ERP tools. Django releases eligible orders and reserves stock in PostgreSQL. An operator can resolve uncertain lines, review a shortage or reverse an eligible revision. Each decision links back to the customer’s words and the ERP evidence.

**[Open the live order desk](https://harbor-point-o2c.vercel.app/)**. Sign in with the separately supplied **operator** or **approver** account. For simulated customer input, open the [Tester workspace](https://harbor-point-o2c.vercel.app/tester/) in a private window with the separate **tester** account. The shared demo keeps evaluator edits across visits. Use a local copy to repeat a scenario from its original state.

[Assessment materials](#submission) · [Local setup](#run-locally) · [Deployment](docs/deployment.md) · [40-email decisions](docs/results/clarification/matrix.md)

## Simulate a customer

See the [tester walkthrough and verification results](docs/results/tester/README.md) for screenshots of each action.

| In the tester account | What happens |
|---|---|
| **Buyer inbox** | Open a delivered question, read the original email and send one reply. The operator can review the answer in the same case. Stock notifications are read-only. |
| **New email** | Choose a fictional sender, write a subject and message, then select **Send test email**. The worker uses Groq for intake. Use fictional content only. |
| **Email library** | Search the 40 supplied emails and sent tests. **Use as template** makes an editable copy. **Sent test emails** shows processing status and case numbers. |

No external mail is delivered. The operator's **Mailbox** shows delivery records and replies. New test messages use the data pack's business date. They appear under **Order inbox → Test emails**. They share the demo ERP, and any order release, revision or cancellation requires an operator decision. An approved change affects shared inventory and credit. Run repeatable evaluations in an isolated database.

## Five-minute walkthrough

| Open | What to inspect |
|---|---|
| [E036](https://harbor-point-o2c.vercel.app/emails/E036/) | Compare the two shipped orders, including four extra cases of napkins on SO-24054. Expand **Request clarification**, edit the question, then **Send question**. In **Tester → Buyer inbox**, choose **Reply as a customer** and enter `Repeat SO-24054`. Return to the operator case and refresh. Review the four proposed lines, confirm the details and add a verification note. **Apply to draft** keeps release separate. |
| [E023](https://harbor-point-o2c.vercel.app/emails/E023/) | Request the missing PO details. An explicit reply such as `2 cases of HPS-1407` can populate the preview. **Edit draft** also supports manually adding and removing confirmed items. |
| [E001](https://harbor-point-o2c.vercel.app/emails/E001/) | Follow the case to its released order. The three SKUs total USD 672. The case shows the requested date, price source and allocation. |
| [E005](https://harbor-point-o2c.vercel.app/emails/E005/) | Inspect three destinations together. Each proposal has its own status, products, address and order. |
| [E025](https://harbor-point-o2c.vercel.app/emails/E025/) | As operator, inspect the buyer’s USD 30 and the ERP price of USD 34 for six cases. Submit the price exception. As approver, open **Price review**, record a reason and approve the current version. Release is a separate decision. |
| [E008](https://harbor-point-o2c.vercel.app/emails/E008/) | Compare the requested date with incoming supply, then open **Customer mailbox**. The shortage notice is a simulated delivery. The operator can reject the proposal or enter evidence of a physical warehouse receipt before attempting release. |
| [E015](https://harbor-point-o2c.vercel.app/emails/E015/) and [E016](https://harbor-point-o2c.vercel.app/emails/E016/) | Inspect the original and its resend from one case. Compare the distinct PO in [E038](https://harbor-point-o2c.vercel.app/emails/E038/). |

These are shared fictional accounts. Only the simulated mailbox receives messages. Use a fresh local copy for practice. A waiting question can be closed with an operator note. Use **Awaiting reply** or **Reply received** to find outstanding conversations. The delivery and reply jobs run under the same worker as intake.

The inbox accepts searches by email ID. **Audit** contains the operator and agent decisions. **Controls** shows parked jobs and switches for individual automated decisions. A change to a switch is attributed to the authenticated user.

[Interface review and screenshots](docs/results/design/README.md) cover the operator inbox, customer conversations, mobile price review and the tester workspace.

![Order inbox with status filters, customer names and a shortcut to unanswered questions](docs/results/design/inbox-1280.png)

Clone the repository with `git clone https://github.com/mfikryrz/harbor-point.git`, then run `cd harbor-point`.

## Run locally

Install Docker with Compose, copy the example environment file **if you do not already have a project `.env`**, and set `GROQ_API_KEY`, `O2C_OPERATOR_PASSWORD`, `O2C_APPROVER_PASSWORD` and `O2C_TESTER_PASSWORD`. Use a different password for each of the three roles. `.env.example` lists the configuration names.

```bash
cp -n .env.example .env
docker compose up --build
```

Open <http://localhost:8000>. Compose starts PostgreSQL, applies migrations, imports the original archive and initializes the roles. The worker processes mail by receipt time. It runs independently of the browser. A named PostgreSQL volume preserves progress.

For a native checkout, install Python 3.12, uv and PostgreSQL. Create an empty database owned by the account in `DATABASE_URL`. The pytest database user also needs permission to create its test database. Set the variables above in `.env` and run the following from the repository root.

```bash
uv sync --frozen --python 3.12
uv run python manage.py migrate
uv run python manage.py import_pack
uv run python manage.py bootstrap_users
uv run python manage.py collectstatic --noinput
uv run python manage.py runserver 127.0.0.1:8000
```

In another terminal, run `uv run python manage.py drain_jobs --watch` to process new mail and simulated notifications. `import_pack` with the same snapshot preserves existing cases and orders. To try an independent replay, use a new database or the isolated evaluation command.

### Open the measured demo without a Groq call

Use the native setup on a fresh database. After migration and before starting a worker, run the commands below. They restore the original model evidence, current policy decisions, orders and allocations. The installer refuses to replace existing case work. Use `bootstrap_users` with your own local passwords for the three demo roles.

```bash
uv run python manage.py install_demo docs/results/reviewer-demo.json.gz
uv run python manage.py bootstrap_users
uv run python manage.py drain_jobs
uv run python manage.py collectstatic --noinput
uv run python manage.py runserver
```

## Verify and reproduce

```bash
uv run ruff check .
uv run python manage.py makemigrations --check --dry-run
uv run python manage.py collectstatic --noinput
uv run playwright install --with-deps chromium
O2C_BROWSER_TESTS=1 uv run pytest -q
```

Routine tests use controlled provider responses and real PostgreSQL transactions. The browser test submits a price as an operator, approves it as a second user and verifies the booked order. Live evaluation consumes the configured Groq quota. Each run needs its own unused `eval_*` schema. Resume an interrupted run with the same database, schema and JSON file.

```bash
uv run python -m evals.replay --model openai/gpt-oss-20b --schema eval_new_20b --out .artifacts/evals/new-20b.json
uv run python -m evals.reconcile --schema eval_new_20b
```

To exercise the release rules against the exact recorded model replies from the submission, use the following commands with a fresh destination schema. This path works offline after dependencies are installed.

```bash
uv run python -m evals.recorded --model openai/gpt-oss-20b --source-recording evals/fixtures/release-extractions.json --schema eval_local_review --retain-live-trace --out .artifacts/local-review.json
uv run python -m evals.reconcile --schema eval_local_review
```

The original capture and both follow-up extraction captures are exercised in the test suite. To repeat a follow-up capture separately, use `evals/fixtures/clarification-extractions.json` or `evals/fixtures/verification-extractions.json` and a new schema and output filename. The [acceptance report](docs/results/clarification/README.md) includes before and after screenshots, results and limits. Existing installations should follow the [upgrade instructions](docs/deployment.md#upgrade-for-previous-orders-and-simulated-replies).

## Submission

| Deliverable | Location |
|---|---|
| Product brief, one page | [PDF](docs/product-brief.pdf) · [Markdown](docs/product-brief.md) |
| Coding agent task breakdown and acceptance criteria | [Original agent assignments, raw follow-ups and verification notes](docs/task-breakdown.md) |
| Implementation sequence and acceptance evidence | [Implementation plan in Indonesian](docs/rencana-implementasi.md) · [Integration and verification](docs/agent-tasks/integration.md) |
| Architecture, applications, libraries and communication | [English](docs/architecture.en.md) · [Bahasa Indonesia](docs/architecture.id.md) |
| Deployment, access, CI and recovery | [Deployment runbook](docs/deployment.md) · [Release automation](ops/deploy_mcp.py) |
| One-page results and agent log | [PDF](docs/results/results-and-agent-log.pdf) · [Corrected 40-email matrix](docs/results/clarification/matrix.md) · [Original run](docs/results/per-email.md) · [Experiment register](docs/results/per-run.md) · [Design changes and limitations](docs/experiments.md) |

The application imports the SQLite and JSONL data from `harbor_point_data_pack.zip` in this repository. The evaluator login is distributed separately from the repository. No external customer mail is sent.
