# Deployment and recovery

The public operator UI is hosted on Vercel in the `harbor-point-o2c` project. Neon hosts the PostgreSQL database. The production and preview environments have different database branches. The Vercel Queues subscriber and the web function use the same application code and connect to the database for their own deployment environment. [Live site](https://harbor-point-o2c.vercel.app/) · [Django on Vercel](https://vercel.com/docs/frameworks/full-stack/django) · [Vercel Queues](https://vercel.com/docs/queues)

| Resource | Verified owner-visible identifier |
|---|---|
| Vercel project | `prj_2IhqxuSZzeZxeY91Q72pxZthVxsG` |
| Production deployment at handoff | `dpl_H875uVRaAdsMLCJsSuppPJB8smX6` |
| Neon project | `quiet-boat-56407019`, PostgreSQL 17 in `aws-us-east-1` |
| Neon preview branch | `assessment-preview` (`br-snowy-moon-bldo270t`) |

## Connect an administrator workstation

```bash
codex mcp add neon --url https://mcp.neon.tech/mcp
codex mcp add vercel --url https://mcp.vercel.com
codex mcp login neon
codex mcp login vercel
codex mcp list
```

The OAuth callback confirms the workstation login. Use the Neon MCP to list the project and its branches. Use the Vercel MCP to list the team, project and deployments. Select the project that owns the stable URL above. These are deployment credentials for the administrator. The live intake agent receives scoped Python business tools. [Neon MCP](https://neon.com/docs/ai/neon-mcp-server) · [Vercel MCP](https://vercel.com/docs/agent-resources/vercel-mcp)

## Prepare an environment

1. Create the Neon database and a separate branch for previews. Obtain the pooled connection string for runtime and the direct connection string for migrations. Use the matching branch for each Vercel environment. [Neon connection pooling](https://neon.com/docs/connect/connection-pooling)
2. Under the Vercel project’s environment settings, set `DATABASE_URL`, `DJANGO_SECRET_KEY`, `GROQ_API_KEY`, `GROQ_MODEL`, `O2C_PUBLIC_ORIGIN`, and `CRON_SECRET`. Pick long random values for the two secrets. Select `O2C_QUEUE_TRANSPORT=vercel` and `O2C_INFERENCE_MODE=single`. Set a custom domain in `DJANGO_ALLOWED_HOSTS` if using one. The project recognizes its Vercel hostnames automatically.
3. On the migration runner, set `DATABASE_URL` to the **direct** connection of the intended branch. Run `uv run python manage.py migrate --noinput`. To process the raw inbox, use `import_pack`. To publish the supplied reviewer state to an empty or untouched seed, use `install_demo docs/results/reviewer-demo.json.gz`. An environment with case history must retain its current data.
4. Set `O2C_OPERATOR_PASSWORD`, `O2C_APPROVER_PASSWORD` and `O2C_TESTER_PASSWORD` in the bootstrap environment and run `uv run python manage.py bootstrap_users`. An existing account keeps its password on a subsequent release. Distribute reviewer passwords privately.

## Release through code

The submission was deployed programmatically with the Vercel MCP. The release command assembles an allowlist of runtime sources, the dependency lock and the synthetic data pack. It creates a Vercel deployment and polls it to a terminal status. Local environment files, account credentials and test reports are outside the manifest.

```bash
python3 ops/deploy_mcp.py --team "$VERCEL_ORG_ID" --project "$VERCEL_PROJECT_ID" --target preview
python3 ops/deploy_mcp.py --team "$VERCEL_ORG_ID" --project "$VERCEL_PROJECT_ID" --target production
```

GitHub Actions also provides a release path. `check.yml` runs Ruff, Django migration checks, PostgreSQL tests and Chromium. `deploy.yml` verifies the revision, migrates the database, runs idempotent seed and role commands, deploys to Vercel, then checks HTTP health and a real queue message. Configure the `production` GitHub environment with `VERCEL_TOKEN`, `VERCEL_PROJECT_ID`, `VERCEL_ORG_ID`, `DATABASE_URL_UNPOOLED`, `CRON_SECRET` and the two role password secrets. Set repository variables `O2C_PUBLIC_ORIGIN` and `O2C_DEPLOY_ENABLED=true`. Keep the Groq key in Vercel and configure the separate GitHub secret `GROQ_API_KEY` only for the manual live evaluation workflow. Vercel’s automatic Git deployments are disabled in `vercel.json` so one successful CI release produces one deployment.

## Smoke test

```bash
curl --fail "$O2C_PUBLIC_ORIGIN/healthz"
python ops/queue_smoke.py
```

The health endpoint reads the runtime database. The smoke script uses the release environment’s `CRON_SECRET`, asks the web function to publish a benign probe, and waits until the independent subscriber commits completion. A successful probe consumes no model calls. On a populated deployment, `uv run python ops/smoke_console.py` uses the two reviewer passwords and Chromium to exercise E001, E005, E025, E008, **Audit** and **Mailbox**. Perform mutating rehearsals on the preview branch.

The hosted preview processed a previously unseen quotation request. Its queue subscriber completed in one attempt, Groq recorded 1,368 input and 368 output tokens on the preview’s 120B candidate, and Neon recorded a routed quote. The preview order count stayed at 22. This additional quote and the E025 operator rehearsal are outside the 40 assessment emails and outside the production branch.

## Recovery

- A submitted case has a version. A stale tab shows a conflict and the operator reloads the current decision. A repeated business command reuses its recorded result.
- Pending email jobs are processed by arrival time. Delivery attempts use a database lease. Expired leases can be reclaimed. Provider failures retain completed inference stages. After four attempts the job is parked and **Controls** exposes the error class and the retry action. A parked job may need human review before dependent mail can be resolved.
- A new notification commits with the business transaction. A hosted worker receives a wake-up after commit. Scheduled retries and a daily recovery tick pick up work after transient outages. The simulated mailbox marks each notification delivered once.
- A price approver can pause automatic create, revise, cancel or price actions from **Controls** and supply an audit reason. For application rollback, promote a previously verified Vercel deployment compatible with the current schema. Inspect the audit and reconcile ERP balances before resuming a paused flow.
- For operators choosing QStash, configure `O2C_QUEUE_TRANSPORT=qstash`, `QSTASH_TOKEN`, `QSTASH_CURRENT_SIGNING_KEY`, `QSTASH_NEXT_SIGNING_KEY` and the public origin. Run `configure_scheduler` to create its recovery schedule. The QStash receiver verifies the callback signature and URL. The published demo uses Vercel Queues.

## Upgrade for previous orders and simulated replies

Apply `uv run python manage.py migrate --noinput` to the intended branch before deploying the subscriber and web app. Migration `workflow.0003_clarification` adds a table and an index. It leaves the original inbox, orders and financial balances in place. For an existing reviewer snapshot, inspect `uv run python manage.py reconcile_reviews` before running `uv run python manage.py reconcile_reviews --apply` once. Only first-version, unapproved review drafts that match the source correction rules qualify. Each change advances the version and records a new event. Later operator edits are preserved. A fresh `install_demo` performs the same corrections automatically.

Migration `workflow.0004_alter_email_options_email_simulated_by` adds the tester permission and records the submitting account for test messages. Run `bootstrap_users` with `O2C_TESTER_PASSWORD` to provision the separate tester account. Omitting it skips creation of that account. Use a separate browser profile or private window at `/tester/` alongside the operator session. Both roles use the same demo database. New messages use the configured Groq provider.

To exercise the round trip, use E036 on an isolated copy. Send a question, process the local queue, sign in as tester and send a reply from **Buyer inbox**, then process the queue again. Hosted deployments use the same durable jobs via Vercel Queues. A preview URL may require Vercel team access. The stable production URL uses the application login. Keep mutating checks on a disposable copy or within a rolled-back preview transaction.

With the public origin and both reviewer passwords configured, run `uv run python ops/check_reviews.py` for the extended read-only browser check. Set `O2C_TESTER_PASSWORD` to include the tester pages. It signs in and out, checks the main navigation, opens the 40 emails and follows the order, editor and repeat-preview links. It blocks business writes during the check. This is a snapshot-specific scenario for the reviewer deployment, where E010, E024, E026 and E036 still contain the original buyer requests.
