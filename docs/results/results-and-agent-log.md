# Results & Agent Log

Harbor Point   /   openai/gpt-oss-20b   /   Review workflow verification

| Source emails | Cases | Orders booked | New live runs |
|---:|---:|---:|---:|
| 40 / 40 | 39 | 12 | 2 x 40 |

**What happened to the inbox.** The corrected demo replay produced 44 proposals across 39 cases. 12 new orders were booked, 16 proposals needed review, 8 were blocked and 8 were routed. E005 produced three deliveries. E016 linked to E015 without another order. E008 and E033 generated simulated shortage notices. Stock for 30 SKUs and credit for 20 customers reconciled.

**What the first checks missed.** The coding agent initially tested the review status without checking whether an operator could complete the draft. E036 hid two possible takeout orders. E010 looked like an edit to a shipped order. E024 dropped the requested USD 70 price and E026 lost the small glove size. I required checks for items, units, prices, routing and available actions. The fix preserved operator edits.

**Model observations and corrections.** In the first follow-up run the model invented three E036 lines from an open order and read an excluded towel as a cancellation in E034. Source checks now discard those unsupported claims. In the second run the model missed the count in 'a box of foil'. The corrected draft preserves one box and requires confirmation before converting to a selling unit.

**Operator proof.** In Chromium, a simulated reply from Maria selected SO-24054. The operator reviewed four repriced lines totaling USD 1,418. Saving left the ERP untouched. Separate approval reserved stock and credit. E023 accepted new items after a missing attachment. The price test required a second role for E025. Duplicate replies, stale edits and late answers were tested separately.

**How to read the results.** Two new 40-email Groq runs cost an estimated USD 0.030435 in successful inference at the configured rates. The original capture and both new captures each passed 40/40 after replay with corrected rules, with zero scored unsafe releases. Replays made zero new model calls. A single synthetic day cannot establish production accuracy. Unrecognized replies require manual review.

[Current review matrix](clarification/README.md) · [Original run](per-email.md) · [PDF](results-and-agent-log.pdf)
