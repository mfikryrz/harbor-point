# Harbor Point interface review

The primary task is deciding which customer request requires action. The authenticated console puts the queue, current decision and original message first. The lighthouse and cargo port illustration identify the company in the navigation and [sign-in screen](login-1280.png).

## Evidence

These Chromium screenshots use the same local reviewer snapshot, with a simulated question open on E036. The live demo can change as reviewers use it.

| Workflow | Result |
|---|---|
| Order inbox | The [previous view](inbox-before.png) showed four complete messages at 1280 × 800. The [current view](inbox-1280.png) shows seven. Counts retain the distinction between emails and proposals. The [phone layout](inbox-390.png) keeps each subject, date, source ID and status together. |
| Customer clarification | **Awaiting reply** and **Reply received** appear when there are matching cases. Each count represents distinct cases. Open the proposal and select **View conversation** to jump to the exchange. |
| Review and release | The [proposal](case-1280.png) displays the buyer's words in the source panel. The [multi-destination case](multi-1280.png) retains separate proposals and approval controls for each delivery. |
| Mobile | [Price review](price-390.png) shows the price change beside the status. [Sales orders](order-390.png) preserve quantities and line totals at phone widths. Narrow audit views place the SKU above its quantity and prices. |
| Customer simulator | The [tester](tester-1280.png) has an independent navigation menu and shortcuts for open questions, examples and previous submissions. |

## Implementation

The visual approach applies the [Anthropic frontend-design guide](https://github.com/anthropics/skills/tree/main/skills/frontend-design) to existing Django templates. It uses the project’s own SVG artwork, a navy navigation rail, an amber beacon, teal actions and quiet white tables. The navigation moves above the work area on smaller screens. Status labels retain text alongside their visual markers. Stock checks, authorization rules, the extraction model and order commands are unchanged.

The app serves [Public Sans](https://github.com/uswds/public-sans) locally from the [Fontsource variable package](https://www.npmjs.com/package/@fontsource-variable/public-sans/v/5.3.1). The [font license](../../../o2c/console/static/console/public-sans-OFL.txt) ships with the asset. The design guide is a development reference. No external font, icon or design service is needed at runtime.

The browser suite checks inbox navigation, customer replies and per-table overflow on phone layouts. Run the project tests with `O2C_BROWSER_TESTS=1` against an isolated PostgreSQL database. The authenticated hosted check uses `ops/check_reviews.py` and blocks all business writes.

## Verification

All 124 local tests passed across the regression runs, including 19 Chromium scenarios. The hosted review covered operator, price approver and tester routes at 1280, 768, 390, 360 and 320 pixels. An additional layout check exposed horizontal scrolling in the inbox at 561 pixels. After adjusting the breakpoint, the final hosted check found no overflow in the measured containers across eight operator views at 16 widths from 320 to 1280 pixels.
