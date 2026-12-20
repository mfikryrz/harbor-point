# Tester walkthrough

Open the [simulator](https://harbor-point-o2c.vercel.app/tester/) in a private window. Keep the operator session in the original browser window. The accounts have separate permissions and share one fictional demo.

| Task | What to check |
|---|---|
| [Find a question](buyer-inbox.png) | In **Buyer inbox**, filter by **Needs reply**. A delivered question has a reply form. Stock notifications have no reply action. |
| [Reply as Maria](reply.png) | On a disposable copy, send a question from E036 as the operator. As tester, respond with `Repeat SO-24054, please.` After the queue runs, refresh the operator case and review the four suggested lines. Only an operator can apply and release the order. |
| [Compose on mobile](new-email-mobile.png) | In **Email library**, search for E036 and choose **Use as template**. Edit the copy, or start blank via **New email**. Send fictional content only. Find the result in **Sent test emails** and under the operator’s **Test emails** filter. |

## Verification

- The automated suite used isolated PostgreSQL databases. All 123 tests passed, including Chromium journeys with separate operator and tester sessions, authorization checks, duplicate submissions and the original 40-email acceptance checks.
- A separate local run submitted a copy of E001 to the ordinary intake worker with Groq. It produced three lines in review, with no stock or order changes.
- The hosted browser check covered 89 operator paths, 15 approver paths and 8 tester paths at viewport widths of 1280, 768, 390, 360 and 320 pixels.
- The deployed site was checked without submitting customer messages or changing orders. The worker completed a queue probe. Reconciliation counted 40 processed source emails, zero added test emails and 21 sales orders, with no inventory or credit reservation mismatches.
- Counts in the screenshots reflect the time of verification. The shared demo retains subsequent user activity.
