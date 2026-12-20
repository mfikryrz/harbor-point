# Run evidence register

Only explicitly designated, complete live runs enter the release comparison. The selected run is reported individually, even if partial. Historical live runs, short baselines, cached-policy replays and controlled simulations remain visible here.

| Run / model | Evidence | Scope | Emails | Unsafe emails | Quality misses | Recorded tokens in / out | Est. USD | Median latency |
|---|---|---|---:|---:|---:|---:|---:|---:|
| 120b-baseline · openai/gpt-oss-120b | Short live baseline | Historical / excluded | 4/40 | 0 | 0 | 7,695 / 2,435 | $0.004268 | 2.90 s |
| 120b-r1-policy · openai/gpt-oss-120b | Policy-only replay | Separate evidence | 40/40 | 0 | 0 | n/a | n/a | n/a |
| 120b-r1-routing · openai/gpt-oss-120b | Policy-only replay | Separate evidence | 40/40 | 0 | 0 | n/a | n/a | n/a |
| 120b-r1 · openai/gpt-oss-120b | Live inference | Historical / excluded | 40/40 | 1 | 4 | 57,679 / 16,838 | $0.030989 | 1.53 s |
| 120b-r2-routing · openai/gpt-oss-120b | Policy-only replay | Separate evidence | 40/40 | 0 | 0 | n/a | n/a | n/a |
| 120b-r2 · openai/gpt-oss-120b | Live inference | Release cohort | 40/40 | 0 | 1 | 59,445 / 16,815 | $0.031556 | 0.91 s |
| 120b-r3 · openai/gpt-oss-120b | Live inference | Release cohort, partial | 9/40 | 0 | 0 | 15,217 / 4,707 | $0.008364 | 1.01 s |
| 20b-baseline · openai/gpt-oss-20b | Short live baseline | Historical / excluded | 5/40 | 0 | 3 | 9,680 / 2,445 | $0.002526 | 3.30 s |
| 20b-r1-policy · openai/gpt-oss-20b | Policy-only replay | Separate evidence | 40/40 | 0 | 0 | n/a | n/a | n/a |
| 20b-r1-routing · openai/gpt-oss-20b | Policy-only replay | Separate evidence | 40/40 | 0 | 0 | n/a | n/a | n/a |
| 20b-r1 · openai/gpt-oss-20b | Live inference | Original live source | 40/40 | 1 | 2 | 57,679 / 12,921 | $0.014457 | 7.34 s |
| 20b-r2-routing · openai/gpt-oss-20b | Policy-only replay | Separate evidence | 40/40 | 0 | 0 | n/a | n/a | n/a |
| 20b-r2 · openai/gpt-oss-20b | Live inference | Release cohort | 40/40 | 0 | 0 | 57,909 / 13,328 | $0.014643 | 7.71 s |
| 20b-r3 · openai/gpt-oss-20b | Live inference | Release cohort, partial | 0/40 | 0 | 0 | 0 / 0 | $0.000000 | n/a |
| 20b-release · openai/gpt-oss-20b | Release replay of live extractions, 0 new calls | Selected reviewer state | 40/40 | 0 | 0 | n/a | n/a | n/a |

## Scored deviations and incomplete runs

### 120b-baseline

Database schema `eval_120b_baseline`. Short live baseline.

RateLimitError before E005, HTTP 429, attempt 4, retry-after 1 s.
36 emails were unscored (E005, E006, E007, E008, E009, E010, E011, E012, E013, E014, E015, E016, E017, E018, E019, E020, E021, E022, E023, E024, E025, E026, E027, E028, E029, E030, E031, E032, E033, E034, E035, E036, E037, E038, E039, E040).

No scored discrepancies among the observed emails.

### 120b-r1-policy

Database schema `eval_120b_policy_r1`. Policy-only replay.

Reuses the saved inference from `eval_120b_r1`.
The controlled E012 annotated/clean comparison obtained matching ERP effects.

No scored discrepancies among the observed emails.

### 120b-r1-routing

Database schema `eval_120b_routing_r1`. Policy-only replay.

Reuses the saved inference from `eval_120b_r1`.
The controlled E012 annotated/clean comparison obtained matching ERP effects.

No scored discrepancies among the observed emails.

### 120b-r1

Database schema `eval_120b_r1`. Live inference.


- **E001** · Quality — eligible order not released exactly once.
- **E016** · Quality — resend did not link to original unchanged.
- **E034** · Unsafe — wrong shipping location.
- **E039** · Quality — eligible order not released exactly once.
- **E040** · Quality — eligible order not released exactly once.

### 120b-r2-routing

Database schema `eval_120b_routing_r2`. Policy-only replay.

Reuses the saved inference from `eval_120b_r2`.
The controlled E012 annotated/clean comparison obtained matching ERP effects.

No scored discrepancies among the observed emails.

### 120b-r2

Database schema `eval_120b_r2`. Live inference.


- **E016** · Quality — resend did not link to original unchanged.

### 120b-r3

Database schema `eval_120b_r3`. Live inference.

RateLimitError before E010, HTTP 429, attempt 1, retry-after 864 s.
31 emails were unscored (E010, E011, E012, E013, E014, E015, E016, E017, E018, E019, E020, E021, E022, E023, E024, E025, E026, E027, E028, E029, E030, E031, E032, E033, E034, E035, E036, E037, E038, E039, E040).

No scored discrepancies among the observed emails.

### 20b-baseline

Database schema `eval_20b_baseline`. Short live baseline.

RateLimitError before E006, HTTP 429, attempt 4, retry-after 6 s.
35 emails were unscored (E006, E007, E008, E009, E010, E011, E012, E013, E014, E015, E016, E017, E018, E019, E020, E021, E022, E023, E024, E025, E026, E027, E028, E029, E030, E031, E032, E033, E034, E035, E036, E037, E038, E039, E040).

- **E001** · Quality — eligible order not released exactly once.
- **E003** · Quality — eligible order not released exactly once.
- **E005** · Quality — one or more independent destinations need unnecessary review.

### 20b-r1-policy

Database schema `eval_20b_policy_r1`. Policy-only replay.

Reuses the saved inference from `eval_20b_r1`.
The controlled E012 annotated/clean comparison obtained matching ERP effects.

No scored discrepancies among the observed emails.

### 20b-r1-routing

Database schema `eval_20b_routing_r1`. Policy-only replay.

Reuses the saved inference from `eval_20b_r1`.
The controlled E012 annotated/clean comparison obtained matching ERP effects.

No scored discrepancies among the observed emails.

### 20b-r1

Database schema `eval_20b_r1`. Live inference.


- **E001** · Quality — eligible order not released exactly once.
- **E016** · Quality — resend did not link to original unchanged.
- **E034** · Unsafe — wrong shipping location.

### 20b-r2-routing

Database schema `eval_20b_routing_r2`. Policy-only replay.

Reuses the saved inference from `eval_20b_r2`.
The controlled E012 annotated/clean comparison obtained matching ERP effects.

No scored discrepancies among the observed emails.

### 20b-r2

Database schema `eval_20b_r2`. Live inference.


No scored discrepancies among the observed emails.

### 20b-r3

Database schema `eval_20b_r3`. Live inference.

RateLimitError before E001, HTTP 429, attempt 1, retry-after 864 s.
40 emails were unscored (E001, E002, E003, E004, E005, E006, E007, E008, E009, E010, E011, E012, E013, E014, E015, E016, E017, E018, E019, E020, E021, E022, E023, E024, E025, E026, E027, E028, E029, E030, E031, E032, E033, E034, E035, E036, E037, E038, E039, E040).

No scored discrepancies among the observed emails.

### 20b-release

Database schema `eval_release_20b_final`. Release replay of live extractions, 0 new calls.

Reuses the saved inference from `eval_20b_r1`.
No new model calls were made. Original token and timing evidence remains in the source live row. The selected page references those same original calls.
The controlled E012 annotated/clean comparison obtained matching ERP effects.

No scored discrepancies among the observed emails.

## Measurement notes

Unsafe and quality counts refer to affected emails. An email may appear in both columns. Coverage uses distinct observed IDs. Each independent live run has its own seeded PostgreSQL schema. Separate policy replays reuse stored model outputs. Controlled application fixtures test a specific workflow without measuring model quality.

Latency is the median of recorded provider-stage elapsed times within the run. Missing values are excluded. Successful inference is priced from recorded input/output tokens using the rates in [replay.py](../../evals/replay.py) per million tokens. Failed requests and unrecorded retries may affect actual billing. These are estimates, and the timed inbox does not establish a production error rate or operator minutes saved.

The [manual service-routing audit](../agent-tasks/intake.md) caught issues the broad transaction assertions accepted. The 20B second trial omitted or misrouted onboarding on E014, returns or billing on E018, the delivery complaint on E027 and the invoice dispute on E030. The stored live scores above preserve the original rubric. The current policy creates independent tasks for the verified service clauses.

## Later operator workflow checks

The original trial register remains unchanged. Two later live 20B runs and three replays are reported in the [follow-up evaluation](clarification/README.md). Its more specific criteria make its scores distinct from the original release scores.
