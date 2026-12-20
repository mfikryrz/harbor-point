# Decisions from testing

The reviewer state contains 40 actual Groq extractions from the first complete 20B trial. We reapplied the final ERP rules on a fresh copy of the opening snapshot. The application saved each source digest, model ID, original call counts and scoped tool evidence with its case. This release replay issued zero new inference calls. Reusing the first complete extraction set lets a reviewer reproduce how the corrected code handles the exact text that originally caused a wrong release. [Selected decisions](results/per-email.md) · [All measured trials](results/per-run.md)

| Original decision or observation | What we tested and shipped |
|---|---|
| Use a model-directed tool call followed by a strict extraction call. | The two-stage endpoint made real ERP lookup calls. The 20B and 120B baselines stopped after five and four emails under the provider limits. A nested draft tool schema also failed provider validation. The default now retrieves scoped evidence in Python, makes one strict Groq extraction, validates it in Pydantic and invokes the guarded proposal tool. `O2C_INFERENCE_MODE=two_stage` retains the model-directed lookup for comparison. [Groq structured outputs](https://console.groq.com/docs/structured-outputs) |
| Choose between 20B and 120B by accuracy, then cost. | The first full live trial of each model released E034 to the wrong destination. A registered location stated in the forwarded email now overrides a missing model destination. The new independent trials handled this address correctly. Reusing the completed 20B and 120B extractions with the same final rules produced the same scored pass rate. We selected 20B for its lower observed token cost. The 120B trials had lower median observed latency. |
| Treat a syntactically valid quantity as a line candidate. | An SKU suffix was mistaken for a physical size. The extraction path now checks buyer-quoted counts and units against product context, including SKU×quantity, carton capacities, selling units and untranslated Spanish units. E011 retains the original evidence for four boxes of gloves until an operator confirms the conversion. A weekday rule corrects an inconsistent model date from the source business date. |
| Link a resend when header and material terms agree. | A typographic apostrophe and a forwarded-message divider caused safe but unnecessary reviews. The implementation normalizes these presentation differences and still requires matching material terms, sender, PO and one prior case. A change above the forwarded text remains reviewable. |
| Treat a safe broadly routed email as a pass. | A manual audit found that E014 lacked onboarding, E018 needed returns and billing, E027 lost a complaint beside an order and E030 required accounts receivable. We added source-evidenced service routing and independent route checks. The released state retains all requested service tasks. Original scorecards are preserved with their original criteria. [Routing and balance reconciliation](results/reconciliation.json) |
| QStash as the primary cloud transport. | The connected Vercel project provided a managed queue. The deployed subscriber completed an authenticated test job and updated Neon independently of the web request. We use Vercel Queues in the hosted application. QStash remains available as a signed-callback alternative. |
| Three fresh full trials per candidate before model selection. | The account returned HTTP 429 with a measured limit of 100 requests per candidate per day and a 14-minute-24-second request refill. We kept incomplete trials in the register, checked completed real extractions on fresh databases and ran targeted transaction and browser scenarios. A three-run-per-model independent benchmark is still incomplete. A policy replay or a saved checkpoint does not add an independent inference sample. |
| Publish through GitHub Actions. | The requested handoff is a local Git bundle. The live project was deployed from versioned code through Vercel MCP. The Actions workflows are included for a future GitHub remote. Local verification used PostgreSQL with a native Chromium binary. |

## Evidence and limits

The reviewed state produced 39 cases and 44 proposals. Twelve new sales orders joined the nine opening orders. Recomputing outstanding allocations from persisted order lines reconciled all 30 inventory rows. Per-order credit reservations reconciled all 20 customer balances. E008 and E033 each generated one simulated shortage notice.

Both candidates completed two independent 40-email trials. In the second trial, 20B had zero scored safety or quality errors. 120B had zero scored safety errors and one unnecessary review of E016. A separate manual service-routing audit found the issues described above. Applying the same final rules to all four sets of live extractions passed the 40-email checks in each case. Provider quotas interrupted the third independent trials at 0/40 for 20B and 9/40 for 120B.

E004 combines a quantity revision with an additional SKU. The proposed amendment waits for a human to verify the new line. Eligible quantity-only changes can be automatic. E025 totals USD 24 of discount, but the line exceeds the delegated percentage cap. A person with special pricing authority must approve the current proposal version. A buyer’s claim about approval cannot grant either permission.

For the source 20B run, Groq reported 57,679 input and 12,921 output tokens. At USD 0.17/0.36 per million input/output tokens this is approximately USD 0.014457 across 40 emails. The first full 120B run was approximately USD 0.030989 at USD 0.33/0.71 per million. These are estimates for successful calls and exclude hosting, failed-call charges and operator time. Latency is measured at the application and can include provider throttling. [20B pricing](https://console.groq.com/docs/model/openai/gpt-oss-20b) · [120B pricing](https://console.groq.com/docs/model/openai/gpt-oss-120b)

The benchmark covers one synthetic business day. The inbox and warehouse receipts model trusted internal feeds. Outbound notices stay in the application’s simulated customer mailbox. A future production pilot would measure review time, material corrections and duplicate commitments on newly observed customer mail. [Product assumptions and measures](product-brief.md)

## Rebuild the evaluator report

The submission includes per-email observations, completed and interrupted runs, original token totals and errors under `evals/evidence/`. The report generator compares every selected email, proposal, order and measured token count with the release archive. It also checks that the PDF has exactly one page.

```bash
uv run --script ops/build_results.py \
  --artifacts evals/evidence --selected evals/evidence/20b-release.json \
  --cohort evals/evidence/20b-r2.json --cohort evals/evidence/120b-r2.json \
  --cohort evals/evidence/20b-r3.json --cohort evals/evidence/120b-r3.json \
  --demo docs/results/reviewer-demo.json.gz --demo-origin https://harbor-point-o2c.vercel.app \
  --output docs/results
```

## Follow-up on operator completion

The first follow-up Groq run passed the earlier scorer, which did not reject an extra cancellation on E034 or historical lines inferred for E036. The stricter second run recorded one E010 quantity omission. Replaying each captured extraction set with the revised grounding policy passed the new checks. [Follow-up measurements and screenshots](results/clarification/README.md) report these separately from the original trials.
