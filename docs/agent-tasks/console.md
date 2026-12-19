# Operator console assignment record

The implementation task and acceptance criteria were issued in [the assignment briefs](briefs.md). This task implemented the case inbox, operator decisions, price delegation, verified receiving, incident and queue controls, ERP order details, the audit trail and the customer mailbox. The console uses the same PostgreSQL ledger commands as the agent. Production UI text and operational labels are in English.

| Check performed | Observed outcome |
|---|---|
| Access | Authenticated operators can open cases. An account without an operations role gets HTTP 403. Approving special prices requires the pricing permission, including when posting directly. Mutations require POST. |
| Independent review | The test for E005 rendered Downtown, Eastside and Northgate as independently actionable proposals inside one case, with a released count. A linked message opens the same case. |
| Pricing | The E025 test changed a draft, submitted the exception, approved the exact version under the pricing role, and released under the operator role. Six cases were allocated once. The resulting ERP order was USD 180. The UI shows the USD 24 reduction and the 11.76% line discount. |
| Conflicting and incomplete input | An obsolete version returned HTTP 409. A foreign address returned 422. Unresolved customer or product fields rendered safely for follow-up. |
| Stock and delivery | Simulated delivery and outbox entries are distinct. A verified receipt of 15 cases, submitted twice, increased on-hand stock once. The case remained blocked without a release decision. |
| Buyer consent | Raising a previously quoted price required recorded customer confirmation and supporting evidence. |
| Simultaneous service requests | The E018 HTTP test displays separate Returns desk and Accounts receivable headings with the referenced ERP order. |
| Revision and reliability | A quantity revision and its reversal produced two audit events and restored the quantity. Reporting a decision created an audit event. Flow pause required an authorized user. Retrying a parked job preserved the case and rejected a second retry once it was pending. |

## Browser evidence

The Playwright acceptance test runs the application with a real Django HTTP server and PostgreSQL. It signs in as an operator, changes a proposed price and checks the live total from USD 192 back to USD 180. It submits for pricing review, signs in as a price approver, approves, releases and verifies the final stock. It also opens the inbox at a 390-pixel viewport. The commercial data used by this browser test is an isolated E025 scenario fixture; model evaluation is recorded separately.

Testing led to the following corrections.
- Moved a synchronous ORM assertion outside Playwright's active event loop after Django raised SynchronousOnlyOperation.
- Verified missing customer and SKU rendering after replacing a template fallback that tried to dereference an empty model relation.
- Visual inspection at phone width showed truncated status columns and navigation. The inbox now displays stacked rows and a wrapping navigation at that width.
- The execution environment lacked Chromium system libraries, and the default browser download was slow. The browser test passed locally using an integrity-checked Chromium 158 binary and extracted Ubuntu runtime libraries. CI uses Playwright's Chromium installer.
