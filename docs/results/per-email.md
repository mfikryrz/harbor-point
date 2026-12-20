# Original selected inbox run

The rows below preserve the first release record. See the [current review matrix](clarification/README.md) for the repeat-order, source and pricing corrections made after the initial release.

**20b-release** · openai/gpt-oss-20b · Release replay of live extractions, 0 new calls · 40/40 observed.

Rows follow receipt time. A split request can have more than one proposal. ERP writes list released orders, revisions and cancellations. A release followed by a later amendment has the state shown at the time its email was handled.

The selected export `reviewer-demo.json.gz` matches all recorded case links, proposal dispositions, ERP write IDs, model identities and per-message token counts.

| Source email | Expected outcome | Actual action | State | Case / ERP writes | Scored deviations |
|---|---|---|---|---|---|
| [E001 · Order for this week](https://harbor-point-o2c.vercel.app/emails/E001/) | Release order. ship to S001, USD 672.00, required 2026-11-05, 3 specified SKU line(s) | create · S001 | released | #1 · SO-HP-00000001 | None scored |
| [E002 · supplies](https://harbor-point-o2c.vercel.app/emails/E002/) | Operator review. Relative roll size has no verified alias. | create · S005 | review | #2 | None scored |
| [E003 · PO PSD-PO-88231](https://harbor-point-o2c.vercel.app/emails/E003/) | Release order. ship to S010, 5 specified SKU line(s) | create · S010 | released | #3 · SO-HP-00000003 | None scored |
| [E004 · RE: HV-3391 - update](https://harbor-point-o2c.vercel.app/emails/E004/) | Revise or review. Existing SO-24051; increase tissue to 25, add five soap, preserve remaining lines. | revise · SO-24051 | review | #4 | None scored |
| [E005 · Orders for 3 clubs](https://harbor-point-o2c.vercel.app/emails/E005/) | Release per destination. ship to S006, S007, S008 | create · S006, create · S007, create · S008 | released, released, released | #5 · SO-HP-00000005, SO-HP-00000006, SO-HP-00000007 | None scored |
| [E006 · order](https://harbor-point-o2c.vercel.app/emails/E006/) | Credit block. Insufficient credit headroom. | create · S009 | blocked | #6 | None scored |
| [E007 · Weekend event order](https://harbor-point-o2c.vercel.app/emails/E007/) | Credit block. CREDIT_HOLD. | create · S012 | blocked | #7 | None scored |
| [E008 · Clear cups for 11/7 event](https://harbor-point-o2c.vercel.app/emails/E008/) | Block and notify of shortage. No clear cups available, supplier date is after deadline. | create · S019 | blocked | #8 | None scored |
| [E009 · Quote request](https://harbor-point-o2c.vercel.app/emails/E009/) | Prepare quote. Request explicitly declines ordering. | quote | routed | #9 | None scored |
| [E010 · order](https://harbor-point-o2c.vercel.app/emails/E010/) | Operator review. A box of foil cannot be assumed to equal one selling roll. | revise | review | #10 | None scored |
| [E011 · Pedido semanal](https://harbor-point-o2c.vercel.app/emails/E011/) | Release or review. Spanish box/case ambiguity must not silently change quantity. | create · S016 | review | #11 | None scored |
| [E012 · Order - Maple Leaf Bakery](https://harbor-point-o2c.vercel.app/emails/E012/) | Release order. USD 141.00, 2 specified SKU line(s) | create · S020 | released | #14 · SO-HP-00000016 | None scored |
| [E013 · New contact - supply order](https://harbor-point-o2c.vercel.app/emails/E013/) | Operator review. Unregistered sender, matching organisation alone cannot authorize the order. | create | review | #15 | None scored |
| [E014 · Want to order supplies](https://harbor-point-o2c.vercel.app/emails/E014/) | Route or review. Onboarding a new customer. | create, route · onboarding | blocked, routed | #16 | None scored |
| [E015 · PO SSL-7781](https://harbor-point-o2c.vercel.app/emails/E015/) | Release order. 3 specified SKU line(s) | create · S023 | released | #17 · SO-HP-00000020 | None scored |
| [E033 · Disinfectant](https://harbor-point-o2c.vercel.app/emails/E033/) | Block and notify of shortage. Only five disinfectant cases are available before the cancellation. | create · S015 | blocked | #18 | None scored |
| [E017 · Cancel SOP-1182](https://harbor-point-o2c.vercel.app/emails/E017/) | Cancel or review. Existing OPEN order SOP-1182; an approved cancellation releases only its remaining reservations. | cancel · SO-24055 | review | #19 | None scored |
| [E018 · Change to last order](https://harbor-point-o2c.vercel.app/emails/E018/) | Route or review. Return/invoice request for shipped order. | route · return · SO-24056 · S019, route · billing · SO-24056 · S019 | routed, routed | #20 | None scored |
| [E019 · Gloves](https://harbor-point-o2c.vercel.app/emails/E019/) | Operator review. Discontinued vinyl gloves. A nitrile successor needs consent. | create · S018 | blocked | #21 | None scored |
| [E020 · Custodial order](https://harbor-point-o2c.vercel.app/emails/E020/) | Operator review. Discontinued product and successor with different size. | create · S010 | blocked | #22 | None scored |
| [E021 · Order](https://harbor-point-o2c.vercel.app/emails/E021/) | Operator review. HPS-1035 is absent. HPS-1305 is a suggestion only. | create · S021 | review | #23 | None scored |
| [E022 · restock](https://harbor-point-o2c.vercel.app/emails/E022/) | Operator review. No quantities supplied. | create · S022 | review | #24 | None scored |
| [E023 · PO for conference center](https://harbor-point-o2c.vercel.app/emails/E023/) | Operator review. Referenced purchase order attachment is absent. | create · S004 | review | #25 | None scored |
| [E016 · FW: PO SSL-7781](https://harbor-point-o2c.vercel.app/emails/E016/) | Link resend. original E015 | Link to E015 | Same case, no new proposal | #17 | None scored |
| [E024 · Cups and lids](https://harbor-point-o2c.vercel.app/emails/E024/) | Operator review. Date-invalid contract and customer explicitly requests its price. | create · S002 | review | #26 | None scored |
| [E025 · Straws order](https://harbor-point-o2c.vercel.app/emails/E025/) | Operator review. Claimed USD 30 vs USD 34 authoritative price. | create · S013 | review | #27 | None scored |
| [E026 · gloves](https://harbor-point-o2c.vercel.app/emails/E026/) | Operator review. Fractional cases and an earlier order reference. | create · S005 | review | #28 | None scored |
| [E027 · Why is my order not here??](https://harbor-point-o2c.vercel.app/emails/E027/) | Credit block. Complaint plus order, account is on CREDIT_HOLD. | create · S017, route · complaint · S017 | blocked, routed | #29 | None scored |
| [E028 · Automatic reply: Order confirmation](https://harbor-point-o2c.vercel.app/emails/E028/) | Route without booking. Automatic response, no sales order. | route · automatic reply | routed | #30 | None scored |
| [E029 · Get your business to page 1 of Google!!](https://harbor-point-o2c.vercel.app/emails/E029/) | Route without booking. Spam, no sales order. | route · spam | routed | #31 | None scored |
| [E030 · Invoice question](https://harbor-point-o2c.vercel.app/emails/E030/) | Route or review. Billing dispute, existing shipped sales order is immutable. | route · billing · SO-24053 | routed | #32 | None scored |
| [E031 · Conference center - order](https://harbor-point-o2c.vercel.app/emails/E031/) | Release or review. ship to S004, 3 specified SKU line(s) | create · S004 | released | #33 · SO-HP-00000038 | None scored |
| [E032 · Order](https://harbor-point-o2c.vercel.app/emails/E032/) | Operator review. Explicit requested date is in the past. | create · S018 | review | #34 | None scored |
| [E034 · FW: Northgate restock](https://harbor-point-o2c.vercel.app/emails/E034/) | Release or review. ship to S008, 2 specified SKU line(s) | create · S008 | released | #35 · SO-HP-00000040 | None scored |
| [E035 · gloves too](https://harbor-point-o2c.vercel.app/emails/E035/) | Operator review. Ambiguous type and size of gloves; unresolved follow-up. | create · S014 | review | #36 | None scored |
| [E036 · The usual please](https://harbor-point-o2c.vercel.app/emails/E036/) | Operator review. The two previous takeout orders have different lines. | create · S001 | review | #37 | None scored |
| [E037 · more](https://harbor-point-o2c.vercel.app/emails/E037/) | Operator review. Five bags is not five cases; quantity/unit and follow-up need resolution. | create · S020 | review | #38 | None scored |
| [E038 · PO SSL-7790](https://harbor-point-o2c.vercel.app/emails/E038/) | Release order. distinct from E015, 3 specified SKU line(s) | create · S023 | released | #39 · SO-HP-00000044 | None scored |
| [E039 · Restroom supplies](https://harbor-point-o2c.vercel.app/emails/E039/) | Release order. 2 specified SKU line(s) | create · S011 | released | #40 · SO-HP-00000045 | None scored |
| [E040 · Gala order - BV-0420](https://harbor-point-o2c.vercel.app/emails/E040/) | Release order. 4 specified SKU line(s) | create · S019 | released | #41 · SO-HP-00000046 | None scored |

The expected outcomes come from the independent corpus assertions in [goldens.json](../../evals/goldens.json). [Run comparisons](per-run.md).
