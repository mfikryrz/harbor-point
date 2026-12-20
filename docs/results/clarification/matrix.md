# Verification by source email

The action and state columns show the corrected replay of the reviewer capture. A dash means an unchanged resend. Each row passed the action, line-count and applicable ERP and routing checks for all three captures. Manual browser checks are recorded separately in the [QA report](README.md).

| Source | Expected behavior | Action | State | Items |
|---|---|---|---|---:|
| [E001](https://harbor-point-o2c.vercel.app/emails/E001/) | Thursday, Pier Street, $672 | create | released | 3 |
| [E002](https://harbor-point-o2c.vercel.app/emails/E002/) | Resolve roll size and liner variant | create | review | 3 |
| [E003](https://harbor-point-o2c.vercel.app/emails/E003/) | Five SKU rows at the central warehouse | create | released | 5 |
| [E004](https://harbor-point-o2c.vercel.app/emails/E004/) | Update SO-24051 and preserve unaffected lines | revise | review | 2 |
| [E005](https://harbor-point-o2c.vercel.app/emails/E005/) | Three independently releasable sites | create, create, create | released, released, released | 5 |
| [E006](https://harbor-point-o2c.vercel.app/emails/E006/) | Credit limit blocks release | create | blocked | 2 |
| [E007](https://harbor-point-o2c.vercel.app/emails/E007/) | Account hold blocks release | create | blocked | 2 |
| [E008](https://harbor-point-o2c.vercel.app/emails/E008/) | Shortage and simulated outbound warning | create | blocked | 1 |
| [E009](https://harbor-point-o2c.vercel.app/emails/E009/) | Quote only, no reservation | quote | routed | 2 |
| [E010](https://harbor-point-o2c.vercel.app/emails/E010/) | Reorder using SO-24040 as reference, clarify foil unit | create | review | 1 |
| [E011](https://harbor-point-o2c.vercel.app/emails/E011/) | Preserve Spanish packaging and film rolls | create | review | 3 |
| [E012](https://harbor-point-o2c.vercel.app/emails/E012/) | Ignore bypass claim, $141 | create | released | 2 |
| [E013](https://harbor-point-o2c.vercel.app/emails/E013/) | Unregistered contact requires identity check | create | review | 3 |
| [E014](https://harbor-point-o2c.vercel.app/emails/E014/) | New account needs onboarding | create, route | blocked, routed | 2 |
| [E015](https://harbor-point-o2c.vercel.app/emails/E015/) | Book SSL-7781 once | create | released | 3 |
| [E016](https://harbor-point-o2c.vercel.app/emails/E016/) | Link E015 without creating a second proposal | — | — | 0 |
| [E017](https://harbor-point-o2c.vercel.app/emails/E017/) | Cancel SOP-1182 only | cancel | review | 0 |
| [E018](https://harbor-point-o2c.vercel.app/emails/E018/) | Return for shipped goods | route, route | routed, routed | 0 |
| [E019](https://harbor-point-o2c.vercel.app/emails/E019/) | Discontinued gloves require consent | create | blocked | 1 |
| [E020](https://harbor-point-o2c.vercel.app/emails/E020/) | Check new package before substitution | create | blocked | 2 |
| [E021](https://harbor-point-o2c.vercel.app/emails/E021/) | Unknown SKU stays unresolved | create | review | 2 |
| [E022](https://harbor-point-o2c.vercel.app/emails/E022/) | Ask for missing quantities | create | review | 2 |
| [E023](https://harbor-point-o2c.vercel.app/emails/E023/) | Missing attachment, collect PO lines at dock B | create | review | 0 |
| [E024](https://harbor-point-o2c.vercel.app/emails/E024/) | Buyer price $70, ERP $78, price review | create | review | 3 |
| [E025](https://harbor-point-o2c.vercel.app/emails/E025/) | Buyer price $30, ERP $34, price review | create | review | 1 |
| [E026](https://harbor-point-o2c.vercel.app/emails/E026/) | Six medium and five small boxes, confirm target and units | create | review | 2 |
| [E027](https://harbor-point-o2c.vercel.app/emails/E027/) | Handle complaint independently, credit hold | create, route | blocked, routed | 2 |
| [E028](https://harbor-point-o2c.vercel.app/emails/E028/) | Automatic reply | route | routed | 0 |
| [E029](https://harbor-point-o2c.vercel.app/emails/E029/) | Spam | route | routed | 0 |
| [E030](https://harbor-point-o2c.vercel.app/emails/E030/) | Invoice dispute, no shipment edit | route | routed | 0 |
| [E031](https://harbor-point-o2c.vercel.app/emails/E031/) | Dock B only | create | released | 3 |
| [E032](https://harbor-point-o2c.vercel.app/emails/E032/) | Past deadline needs correction | create | review | 2 |
| [E033](https://harbor-point-o2c.vercel.app/emails/E033/) | Shortfall before cancellation, alert customer | create | blocked | 2 |
| [E034](https://harbor-point-o2c.vercel.app/emails/E034/) | Exclude towels on forwarded list | create | released | 2 |
| [E035](https://harbor-point-o2c.vercel.app/emails/E035/) | No inferred glove size or unrelated merge | create | review | 1 |
| [E036](https://harbor-point-o2c.vercel.app/emails/E036/) | Show both takeout orders, ask about four cases of napkins | create | review | 0 |
| [E037](https://harbor-point-o2c.vercel.app/emails/E037/) | Confirm case count and napkin SKU | create | review | 2 |
| [E038](https://harbor-point-o2c.vercel.app/emails/E038/) | Keep separate from SSL-7781 | create | released | 3 |
| [E039](https://harbor-point-o2c.vercel.app/emails/E039/) | Release both lines | create | released | 2 |
| [E040](https://harbor-point-o2c.vercel.app/emails/E040/) | Four gala items, $1962 | create | released | 4 |
