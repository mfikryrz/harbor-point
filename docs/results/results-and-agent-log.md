# Results & Agent Log

openai/gpt-oss-20b  /  20b-release  /  release replay, 0 new calls

| Emails observed | Unsafe emails | Quality misses | Source est. cost |
|---:|---:|---:|---:|
| 40 / 40 | 0 | 0 | $0.014457 |

**Inbox outcomes.** 40/40 observed emails met all scored expectations. The inbox produced 44 proposals across 39 cases (16 awaiting review, 12 released, 8 blocked, 8 routed). ERP commitments included 12 new orders. Among 8 observed emails explicitly expected to release, 8 booked cleanly. The mailbox recorded simulated shortage notices for E008, E033.

**Discrepancies.** No discrepancy was scored in the selected observations. The original live run scored discrepancies on 3 emails, including E001 (eligible order not released exactly once). Historical 120b-r1, 20b-r1 released E034 to the default address after the model omitted Northgate. The resolver now checks registered aliases against the email.

**Independent live comparisons.** gpt-oss-120b completed 1 full run (40 observations, 0 unsafe, 1 quality miss). gpt-oss-20b completed 1 full run (40 observations, 0 unsafe, 0 quality misses). 2 designated runs were partial. The register also retains 4 prior live runs and 6 policy replays.

**Coding agent log.** Provider quotas stopped the two-call baselines. The default now uses one strict extraction call with application-selected ERP evidence. Manual review of 20B R2 exposed missing or misrouted service tasks on E014, E018, E027 and E030 that the original assertions accepted. Source-based routing now preserves onboarding, returns, complaints and billing alongside any order.

**Operator path tested separately.** The controlled browser test edits E025, sends its price to a second role, approves, and releases a USD 180 order with six cases allocated. The API tests also verify that retrying a verified receipt leaves stock unchanged on the second submission. Paired E012 simulation confirmed equal ERP effects with its administrative claim removed.

**Measurement and limits.** Release replay of live extractions, 0 new calls. Source eval_20b_r1 used 57,679 input and 12,921 output tokens with 7.34 s median inference time. The cost shown is the original successful inference estimate. The inbox is a single synthetic working day. The exported demo matches the selected run's case, order and model evidence.

[Per-email matrix](per-email.md) · [Run register and notes](per-run.md) · [Selected replay evidence](selected-run.json) · [Single-page PDF](results-and-agent-log.pdf)
