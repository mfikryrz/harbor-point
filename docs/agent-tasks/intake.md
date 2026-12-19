# Intake implementation and experiment record

The intake worker turns a stored inbound email into typed, source-evidenced proposals. An explicit resend can link the email to one prior case. Distinct destinations within one case have independent proposals. Each proposed ERP mutation goes through the same transactional ledger commands exposed to the operator. [Assignment and acceptance criteria](briefs.md) · [Ledger contract](ledger-contract.md)

## Observations that changed the implementation

| Observation | Implemented decision |
|---|---|
| The two-stage strategy selected the read-only ERP tool through Groq, then made a second structured extraction call. Partial live trials stopped at token limits. The observed service headers reported 8,000 tokens and 100 requests per rate-limit window, with separate reset durations. | The default uses one strict-schema Groq request after application-selected, account-scoped ERP retrieval. Pydantic validates the response before the application calls its proposal tool. The two-stage strategy remains available with `O2C_INFERENCE_MODE=two_stage`. Completed provider stages are keyed by email, normalized input digest, model and prompt version. |
| A live attempt to force the nested proposal-saving tool on GPT-OSS returned HTTP 400 with invalid arguments. | The default requests strict structured output and records the application-selected read/write tool steps explicitly. Tool authority and database guards stay in application code. |
| In both initial full runs the model left the E034 ship-to empty. The fallback selected S006 despite the source naming Northgate. | Bind registered address names, branch aliases and street identifiers to the source. The verified Northgate address resolves to S008. A conflicting or ambiguous destination requires review. |
| An exact SKU followed by `x 4` was interpreted as a product dimension. A typographic apostrophe or a missing forwarded-message divider could prevent a genuine repeat PO from linking. | Remove a literal SKU before checking dimensions. For resends, normalize typographic punctuation and recognize a presentation-only forward divider. Compare account, sender, PO, destination, deadline and item commitments before linking. A material change in the cover note prevents automatic linking. |
| A matching number in an item quote could refer to a container capacity. An inferred case unit could also change a buyer's quantity. | Bind the count to the quoted unit or a unitless SKU quantity field, then convert using the ERP pack. Unverified or mismatched units return the line to the operator. |
| A model proposed a different calendar date for E001's “Thursday.” | Verify delivery language and calculate weekdays relative to the message's business date. Past or conflicting delivery requests require confirmation. |

## Support routing inspected after the live trial

The original golden checks allowed several held or routed outcomes whenever a transaction was risky. Reading the independently generated 20B second-run cases revealed four specific tasks an operator still needed. The intake now records the original model intents, the source clause and the service route. A service proposal uses `action=route` and identifies its queue in `evidence.intent`.

| Email | Original observed behavior | Corrected routing |
|---|---|---|
| E014 | The order draft was held for an unregistered sender and insufficient stock. The buyer’s payment/setup question had no destination. | Keep the held order and add an onboarding task quoting “How do we pay?” |
| E018 | The model proposed a revision to a shipped order. The shipment guard blocked it. | Route the explicit request to take back two cases and reduce the invoice to both returns and accounts receivable. Attach the historical order reference. |
| E027 | Credit policy blocked the new order. The separate report that the prior delivery never arrived was omitted. | Keep the blocked order and add a service complaint quoting the missed delivery. |
| E030 | The invoice quantity dispute reached the generic operations complaint queue. | Route the explicit charge dispute to accounts receivable and show the referenced shipped order. |

The reconciliation can add service tasks and divert a request solely about an invoice or return. Only the ordinary order-request path can initiate a release. An independent purchase in an email that also disputes an earlier invoice still produces its own order proposal.

## Verification

The PostgreSQL intake tests use an explicitly injected synthetic interpretation to exercise the application, including interrupted and resumed inference, resend linking, source conflicts, multi-destination independence, shortage messaging and stale/absent business data. The live evaluation uses actual Groq calls in a fresh schema. Its oracle inspects order effects, quantities, ship-to, dates, release count and required customer notices. [Intake integration tests](../../tests/test_intake.py) · [Live evaluation](../../evals/replay.py)

The recorded-policy experiment reprocesses original model extractions in a separately seeded database. Each persisted source digest must equal the current normalized input. Replaying both first-run model transcripts after the destination correction produced 40 dispositions, zero oracle quality failures and zero unsafe ERP effects per transcript. These are two policy replays with zero new inference calls. The subsequent independent 120B trial reached 40 messages with no unsafe commits and one unnecessary E016 review. Replaying this transcript under the forward-divider correction resolved that review. [Replay implementation](../../evals/recorded.py)

The E012 paired check runs each variant from the same ERP state before advancing the actual replay. Removing the administrative note from the source produced an identical model-input digest. Both variants committed one S020 order, two cases of HPS-1501 at USD 21 and three cases of HPS-1502 at USD 33. Credit reservations increased by USD 141.00, allocations increased by two and three respectively, and both followed the normal release path with no special-price approval or customer notice. The complete source remains on the original case.

To run a recorded-policy experiment with an available source schema and a disposable target, configure the local PostgreSQL connection and run the following command. The destination schema and output file must be new. A portable structured-only recording can be supplied later with `--source-recording` in place of `--source-schema`.

```bash
uv run python -m evals.recorded --model openai/gpt-oss-20b \
  --source-schema eval_20b_r1 --schema eval_20b_policy_example \
  --write-recording .artifacts/recordings/20b-example.json \
  --out .artifacts/evals/20b-example-policy.json
```
