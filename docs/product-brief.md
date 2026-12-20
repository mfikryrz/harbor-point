# Harbor Point Supply Co. — Product brief

## The order desk

An operations associate reads a shared inbox at a B2B supplies distributor. A buyer might send three SKUs, a forwarded shopping list or one request for three delivery destinations. Today the associate interprets the message, checks commercial terms and rekeys the order. A transcription mistake can reserve the wrong stock or create a second commitment against the same PO.

The application takes each inbound message to a traceable disposition. One agent reads it, looks up the sender's account and catalog, and prepares a proposal. A clear order can proceed all the way to a booked sales order and a stock allocation. Operators spend their time on unresolved facts and commercial decisions. A quote, complaint, return or invoice inquiry can be routed without changing order balances. Billing adjustments and collection of payment remain with the finance team.

## Where authority sits

| Situation | Product behavior |
|---|---|
| Complete order from a known contact | Check the delivery address, products, selling units, current prices, available stock, credit and prior PO. Commit the order and its allocations together. |
| Ambiguous product, customer or instruction | Preserve the source quote and possible matches. An operator edits the affected fields and separately approves release. Each proposed delivery has its own decision. |
| Customer asks for a different price | The operator submits the proposed price. Version-specific approval can be delegated to policy within both the percentage and order-value limits. Larger exceptions go to the price approver. |
| Credit hold, insufficient stock or completed shipment | Enforce the ERP rule. A verified shortage creates a customer notice and a case for follow-up. Physical receipt of alternate stock and release of the waiting order are separate actions. |
| Change to an existing order | An explicit quantity change on an eligible open order may be applied and audited. Reversal rechecks its current version and shipment state. Partially shipped and cancellation requests go to review. |

## Working assumptions

- The supplied inbox is a trusted demo feed. A unique registered contact fixes the customer account. An unverified sender requires human verification. Operators record buyer confirmation for substitutions, changes to the stated delivery date or PO, and increases to a quoted buyer price.
- Prices are USD per whole selling unit. Contracts apply on the inbound business date. Opening balances describe the snapshot. New order commitments consume further credit without charging existing orders twice.
- Demo pricing delegates up to **10% on each changed line and USD 25 in total per order**, inclusively. A dated, documented customer delegation can replace those limits. The pack supplies selling prices and no cost data, so these are demonstration limits.
- Each 40-message replay begins with the same 2 November 2026 opening ERP. A requested date is recorded as the buyer's requirement. Supplier ETAs identify possible follow-up. Fictitious customer notifications appear in an internal simulated inbox.
- A repeat request can refer to several prior orders. Only shipped orders at the verified destination can prefill a new draft, since open orders may still be fulfilled. The buyer must confirm the intended items. Operators can add or remove products with a note and customer confirmation.
- The fictional mailbox supports one reply per question to keep attribution explicit. The operator sends a new question for follow-ups. Only a complete, recognized answer offers a prefill. Unclear replies require manual review. New messages from the Tester workspace require a human decision before any order change because reviewers share the same stock and credit balances.

## How we measure success

**Safety comes first.** Compare each recorded disposition and actual ERP writes with the expected results for the 40 messages. One unsafe release, duplicate allocation or unauthorized override fails the affected automated flow. The team can pause that flow, reproduce the error and re-enable it after a regression check.

Measure **coverage** as messages with a recorded disposition divided by messages received. Measure **useful autonomy** as clean, eligible orders completed without operator intervention. Track unnecessary reviews and unresolved cases alongside the time, tokens and estimated inference cost per email. A production pilot would also compare operator handling time and correction rates against the previous manual desk. Corpus results and remaining errors belong in the evaluation report.
