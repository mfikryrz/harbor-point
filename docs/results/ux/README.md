# Harbor Point operator console – functional and UX audit

**Retest build** `3b84a27` · **Date** 20 December 2026 · **Browser** Chromium via Playwright · **Roles** operator and price approver.

The isolated suite passed **100 tests in 111.86 seconds** with browser tests enabled, including regression checks for all four findings. The browser journeys exercised all **18 submit controls** listed below. The original run on `916dd60` passed 92 tests with three expected failures and identified one additional usability issue.

## Regression results

| Finding | Verified behavior | Updated screenshot |
|---|---|---|
| UX-01 · Draft pricing | Selecting a SKU updates the selling unit, pack size and ERP reference together. With a quantity of two, switching from bags to napkins to foil changes the line total from $66.00 to $104.00 to $78.00. Changing the customer updates the contract price and preserves an explicit proposed price. | [Edit draft](verified/draft-reference.png) |
| UX-02 · Audit search | The displayed label **Order released** and the key **order_released** return the same 12 order links in the same order. The local suite also checks mixed case and extra spaces. | [Search results](verified/audit-search.png) |
| UX-03 · Phone layout | At 360 px, the count of source email links with page-level horizontal overflow fell from 21 of 40 to **0 of 40**. Product details now sit above quantity and prices on narrow screens. | [E003 at 360 px](verified/case-mobile.png) |
| UX-04 · Ambiguous request | The E037 heading identifies Maple Leaf Bakery and both requested items. The original subject remains visible in Source messages. The proposal shows **5 requested**, flags the missing unit, and labels HPS-1407 as a suggestion for the two cases of napkins. The operator must confirm the selling quantity and SKU before resolving both lines. | [E037 proposal](verified/e037-proposal.png) |

## Environments and evidence

- **Hosted demo.** The [Vercel release](https://harbor-point-o2c.vercel.app/) was checked through the normal login form. The operator sweep opened all 40 source-email links, the five main navigation destinations, and all 40 distinct edit/order links encountered. Including search variants, this covered 87 distinct requested paths and query strings, or 84 distinct destination paths after redirects. The separate approver sweep covered 17 requested paths and query strings. All pages loaded successfully after redirects. There were no uncaught JavaScript errors or page-level horizontal overflows at 320, 360, 390 and 1280 px. Browser actions on hosted data were read-only apart from signing in and out. The operator discarded the E037 and E014 draft changes with Cancel.
- **Isolated functional run.** Django live server, temporary PostgreSQL, the shipped reviewer fixture and synthetic test users. Browser tests exercised actual form submissions. Database assertions checked persisted business effects, including allocations, credit and order counts. A delayed ERP response could not overwrite the latest selection. When a lookup failed with no price proposed, the line total stayed pending and the old pack size was cleared.
- **Scope.** A parked email job was created locally to exercise the retry control. The test confirms the transition to pending without publishing an external queue message. Email delivery uses the application's simulator. The walkthrough covered the operator application using Chromium viewport emulation. Physical devices, human usability sessions and infrastructure administration were outside the test scope.

## Original findings on `916dd60`

The descriptions and linked screenshots below preserve the pre-fix behavior for comparison.

| ID / priority | What the operator sees and how to reproduce it | Suggested acceptance criterion |
|---|---|---|
| UX-01 · High | In E037, edit the first product from HPS-1502 to HPS-1407. **ERP reference** still reads **$33.00/CS** for the original bag. The line total says **Pending**. This is a stale reference on an unsaved draft. [Screenshot](draft-reference.png) | Immediately clear or mark the old reference as pending when the SKU or account changes. Show the applicable ERP reference with the new product. |
| UX-02 · Medium | Search Audit for the visible label **Order released**. The hosted demo returns **0** results. Search for **order_released** and **12** appear. [Screenshot](audit-search.png) | Searching the visible event label should return the same events as the stored key. |
| UX-03 · Medium | At 360 px, the page itself scrolls horizontally on **21 of 40 email routes**, by 2–36 px. Some routes share a case. E003 reaches 396 px. The proposal section extends beyond the viewport. [Screenshot](case-mobile.png) | Keep the proposal section inside the viewport; confine wide tables to their own scroll regions. |
| UX-04 · Medium | E037 is titled **more**. Its first proposal row shows **— CS**, while the source and interpretation contain the number **5**. The second row shows a named product alongside **SKU unresolved**. The operator must assemble the reason from several sections. [Screenshot](e037-proposal.png) | Preserve the original subject in Source messages. Give the case a useful display title and distinguish the requested quantity, the unconfirmed selling unit and any suggested SKU. Keep the review hold until the quantity in selling units is verified. |

## Controls and outcomes

| Page or task | Actions and verification |
|---|---|
| Sign-in and shell | Sign in as operator and approver, sign out, invalid credentials, return to a protected page, navigate using the brand and skip link. |
| Order inbox | All four metric links, all status filter options, search submission by keyboard, empty result, Clear, Previous/Next, subject and source-ID links. The pending count link was exercised with a local unprocessed email. |
| Case and email | Open a processed email, navigate to original source and decision history on mobile, use keyboard to expand source evidence, open supporting text and case notifications, and navigate from a parked email to job controls. |
| Edit draft | Change quantity, product and proposed unit price, verify missing-note validation, resolve line issues, save, reload and cancel an unsaved edit. Case E037 uses an explicitly simulated buyer confirmation of five **cases** and two cases of dinner napkins. |
| Price review | Operator submits a price exception; approver opens the corresponding row, records the basis, authorizes and releases. Observed separation of role-specific controls. Existing tests also cover thresholds and stale submissions. |
| ERP release and order detail | With an unresolved E037 line the release action is unavailable. Check that saving the resolved draft leaves stock, credit and sales orders unchanged; submit the same release from two open tabs and inspect the resulting ledger, release detail, order link and backlink. Separate PostgreSQL tests exercise concurrent transactions. |
| Revision and cancellation | E004: save verification, approve revision, confirm the ERP line quantity, reverse with a reason and compare original quantities. E017: approve cancellation of the referenced open order and verify ERP status. |
| Shortage and rejection | E008: select a supplier receipt line, enter quantity, reference and evidence, verify on-hand stock increases while the proposal stays blocked; report the decision, reject with a reason and verify that no order was created. Duplicate receipt handling is also covered at the HTTP layer. |
| Customer mailbox | Open the outbox, filter by recipient, expand a message, follow its case link, search across all statuses and check the empty state. The hosted delivered view was inspected. |
| Audit | Follow reported decisions from Controls, filter by actor/reported status, open event details, check pagination and empty results. Open interpretation evidence, original message, release line items and stock/credit details. Compare visible-label search results with stored event keys. |
| Automation controls | Operator views the flows and retries a parked job. Approver pauses and resumes each of the four flows with a reason; verify each change in the UI and database. |

### Submit-button inventory

Counted by page and rendered action, the templates expose **18 submit controls**. The three Filter buttons submit different forms. The shared release form renders three distinct business actions depending on the proposal.

| Page | Buttons exercised in a browser on the test database |
|---|---|
| Login and navigation | Sign in · Sign out |
| Inbox, Mailbox, Audit | Filter on each of the three pages |
| Draft | Save draft |
| Case and proposal | Report decision · Save verified receipt · Approve and release · Approve revision · Approve cancellation · Submit for price check · Confirm price approval · Confirm rejection · Check and reverse |
| Controls | Confirm pause · Confirm resume · Retry job |

### Reproduce the tests

Use a local PostgreSQL test account with permission to create the Django test database and the browser dependencies described in the [project README](../../../README.md). Collect the current static files before running the browser checks.

```bash
uv run python manage.py collectstatic --noinput
O2C_BROWSER_TESTS=1 uv run pytest -q
```

The [operator journeys](../../../tests/test_operator_journeys.py) exercise the demo data through the UI. The [pricing browser test](../../../tests/test_console_browser.py) covers the operator-to-approver handoff. The [HTTP tests](../../../tests/test_console.py) verify access restrictions, read-only price previews, customer pricing and existing order references. All four findings have regression assertions that fail the suite if the behavior returns.
