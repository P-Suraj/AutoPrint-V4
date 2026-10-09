# Decisions

Append-only. Status is one of FROZEN, PROPOSED, OPEN, APPROVED, REJECTED.
Full reasoning for each ID is in `docs/BUILD_PHASES.md` section 4.

## Frozen by the founder (5 October 2026)

F-1 isolated project and repo · F-2 first success target · F-3 web-only customer surface · F-4 anonymous customers · F-5 PDF only · F-6 manual approval · F-7 one Windows desktop app · F-8 spooler-evidence completion, ambiguous means human · F-9 order/payment/attempt/pickup separate · F-10 FinFlow owns money · F-11 Supabase plus one small always-on backend, ₹500–2,000/month · F-12 Windows 10/11, founder-managed onboarding · F-13 private storage, short retention, never used for AI · F-14 never log secrets, signed URLs or documents.

## Decisions log (D = design proposals, O = open questions)

| ID | Subject | Status |
|---|---|---|
| D-1 | Monorepo layout | PROPOSED |
| D-2 | API: Python + FastAPI on Vercel serverless (project autoprint-v4, region bom1), Supabase pooler for SQL | REVISED 2026-10-05 (see O-4). Not yet deployed or measured |
| D-3 | New Supabase project in Mumbai, database and storage only | PROPOSED |
| D-4 | Web: React + Vite + TypeScript on new Vercel project | PROPOSED |
| D-5 | Desktop: C# .NET WPF | APPROVED 2026-10-05 (via O-3) |
| D-6 | Print engine decided by Phase 1 spike | PROVISIONAL 2026-10-05: SumatraPDF 3.6.1 portable. Measured on a virtual printer only; the PDFium/Windows-API alternative was not compared. Re-validate on the physical printer. |
| D-7 | Business rules in SQL transactions | PROPOSED |
| D-8 | Upload once, validate once | PROPOSED |
| D-9 | Previews rendered client-side | PROPOSED |
| D-10 | Desktop app reaches the API by HTTPS polling about every 10 s (heartbeat and job list in one call); no WebSocket | REVISED 2026-10-05: serverless cannot hold a socket. Supabase Realtime is a later option, unverified |
| D-11 | No cookies; order secret in header | PROPOSED |
| D-12 | One-time enrolment code, DPAPI secret, no shopkeeper PIN for first shop | APPROVED 2026-10-05 (via O-6) |
| D-13 | OpenAPI is the single contract, generated clients | PROPOSED |
| D-14 | Cross-component end-to-end test | PROPOSED |
| D-15 | Schema supports many documents per order; MVP screen allows one PDF | APPROVED 2026-10-05 (via O-9) |
| D-16 | A4 only, B&W and colour printer slots | PROPOSED |
| D-17 | Founder operations as scripts | PROPOSED |
| D-18 | Deploy a skeleton in Phase 3 | APPROVED 2026-10-05 |
| C-1 | Completion rule version 2 (`docs/PRINT_SPIKE_REPORT.md` addendum, migration 0006). Version 1 also required pages printed >= 1; dropped because Windows reported 0 for a job that printed | PROVISIONAL 2026-10-05: derived from a virtual printer; must be re-validated on a physical printer before Phase 8 |
| C-3 | Desktop app: hand-written typed wire models plus a contract test against `contracts/openapi.json`, instead of a generated C# client (D-13 adjusted). NSwag turned every nullable field into an empty class and would have silently lost values | DECIDED 2026-10-05 |
| C-4 | Desktop app reads the spooler through the native winspool API, not System.Printing (thread affinity crashed async code) | DECIDED 2026-10-05 |
| C-5 | Device pairing is initiated by the shop PC (migration 0005): the app makes its own secret and shows a short code; the founder approves it. The one-time enrollment code remains as a fallback | DECIDED 2026-10-05 |
| C-2 | Founder allowed a virtual printer for Phase 1 testing (2026-10-05) | RECORDED. The Phase 1 gate still requires a physical printer and is NOT passed |
| O-1 | Submit from anywhere | ANSWERED: yes, shop link works off-site |
| O-2 | Payments timing | ANSWERED: no online payment before physical certification; pay-at-counter for the pilot; FinFlow after printing is proven (Phase 9) |
| O-3 | C# codebase | ANSWERED: yes, C# / .NET / WPF |
| O-4 | Always-on host | ANSWERED 2026-10-05: founder has no card, so no always-on host. Use free resources: Vercel (bom1) for the API and web, Supabase for database and storage, GitHub Actions cron for scheduled maintenance. Risks listed in docs/ARCHITECTURE.md |
| O-5 | Retention | ANSWERED: unconfirmed/abandoned uploads 1 hour; files 24 hours after final state; hard maximum 48 hours from upload |
| O-6 | Shopkeeper PIN/login | ANSWERED: none for first shop; revisit before the second shop |
| O-7 | Pilot shop, PC, printers | PENDING: founder will supply shop, Windows PC/version, printer models, connection type, access details before Phase 1. Blocks Phase 1. |
| O-8 | Success wording | ANSWERED: "Sent to printer". Do not say "Printed" until the Phase 1 spike proves the completion evidence. |
| O-9 | Multiple PDFs | ANSWERED: no multi-PDF UI for certification; schema supports many documents from day one |
| O-10 | Unapproved job expiry | ANSWERED: customer can cancel before approval; unapproved jobs expire after a fixed 1-hour window, stored as `expires_at` on the order. No shop closing-time configuration in the MVP. |

## Payments and print mode (founder, 6 October 2026)

Decided by the founder for Phase 9. **Nothing here is built yet**; payment work starts only after the non-payment software is complete.

| ID | Subject | Status |
|---|---|---|
| P-1 | Each shop receives its customers' payments directly, through its own payment-provider and KYC account. AutoPrint never collects or settles merchant funds | DECIDED 2026-10-06 |
| P-2 | FinFlow owns the payment infrastructure and money movement and runs as a separate always-on service. No payment logic moves into AutoPrint (F-10 stands) | DECIDED 2026-10-06 |
| P-3 | Manual approval is no longer the only mode (changes F-6). Each shop has two settings: **Online payments** ON/OFF and **Print mode** MANUAL/AUTO. Payments OFF: submit, then the normal shopkeeper approval. ON + MANUAL: the customer pays, the job is paid and ready, the shopkeeper approves, then it prints. ON + AUTO: once payment is confirmed server-side the job is authorised to print with no shopkeeper approval; the shopkeeper's job is to have the print ready before the customer arrives | DECIDED 2026-10-06 |
| P-4 | The customer-facing payment success page is never proof of payment. Only FinFlow's server-side confirmation (webhook) is | DECIDED 2026-10-06 |
| P-5 | Where FinFlow is hosted. It needs a JVM service, PostgreSQL, Redis and RabbitMQ; O-4 says free resources only | OPEN: founder to decide |
| P-6 | Whether O-2 (no online payment before physical certification) still holds | ANSWERED 2026-10-06: the founder states that physical printing passed on a real printer ("I tried it out on a printer and it worked") and that nothing should be held back for it. Recorded on the founder's word: no results table, printer model, job count or failure drills are in the repository. Payment work is no longer blocked by certification; it still starts only after the non-payment build is complete |

## Resources (no secrets here)

| Resource | Value | Verified |
|---|---|---|
| Supabase project ref | qgiutwhmqidnkcwbeuls (V4 only; V3 uses a different ref); region Mumbai per founder, 5 Oct 2026 | HTTPS API reachable and key accepted, 5 Oct 2026 |
| Supabase storage bucket | print-documents, private, 25 MiB limit, PDF only | Created and tested live 5 Oct 2026 |
| Supabase SQL port (5432/6543) | Not reachable from the founder's current network (timeouts) | Migrations are applied by pasting supabase/_combined.sql into the SQL Editor |
| Vercel project | autoprint-v4, connected to P-Suraj/AutoPrint-V4, region bom1 | Not yet deployed; no access from this machine |

## Still awaiting approval

D-1, D-2, D-3, D-4, D-6, D-7, D-8, D-9, D-10, D-11, D-13, D-14, D-16, D-17 remain PROPOSED. Most are technical choices that Phases 1-3 will test.

## Deploy and delegated feature decisions (founder, 7 October 2026)

| ID | Subject | Status |
|---|---|---|
| G-1 | Deploy the tested branch `wip/2026-10-06-unverified` (merge to `main`, push). Founder's word: "deploy" | DECIDED 2026-10-07 |
| G-2 | The founder gives the AI model working on the project freedom to decide which features to add and to take product decisions, because he is a third-year BTech student and does not yet know everything the software needs. Limits he set in the same message: do not over-engineer; complete the remaining build. Earlier rules still stand (never touch V3, no secrets, never print twice without a person, free resources only, honest reporting, the design bar) | DECIDED 2026-10-07 |

Decisions taken under G-2 are listed below as they are made, each marked "taken by the model under G-2" so the founder can overrule any of them.

| ID | Subject | Status |
|---|---|---|
| G-3 | Reminder sound for an unanswered request: three times 2 minutes apart, then every 10 minutes (8 in the hour a request can wait; it was 29). Reason: a shopkeeper who has not answered after three reminders is busy or away, and a chime every 2 minutes for an hour makes people switch the sound off | Taken by the model under G-2, 2026-10-07. Built in 4.0.4 |
| G-4 | The shop app keeps asking the server every 10 s (D-10 unchanged). Reason: it already asks at once after every action and when the window is opened; what is left is on average 5 s before a new request appears, which is small next to the time a person takes to approve; a faster or adaptive pace costs host calls and code for a gain nobody would notice | Taken by the model under G-2, 2026-10-07. No change |
| G-5 | The shop page keeps fetching the PDF reader (about 530 KB) in the background once the page is usable. Reason: almost everyone who opens a shop page is there to choose a file, the preview then appears in about 1 s instead of 11 s on a slow phone, and with data-saver on it waits for a touch | Taken by the model under G-2, 2026-10-07. No change |
| G-6 | Requests already waiting when the app starts stay silent at first; the reminder follows 2 minutes later. Reason: the shopkeeper has just opened the app and is looking at them | Taken by the model under G-2, 2026-10-07. No change |
| G-7 | Online payments (Phase 9) are not built now, not even the AutoPrint side against a pretend FinFlow. Reason: FinFlow cannot take a payment today, has no free always-on host (P-5 open, O-4 says free only), and each shop would need its own provider account (P-1); code written against a pretend service that cannot go live would be guesswork to maintain. The pilot runs on pay-at-counter, which is built. Revisit when a pilot shop asks for it. This follows the founder's own order (payments after the rest) and his "do not over-engineer" | Taken by the model under G-2, 2026-10-07 |
| G-8 | Left as they are, on purpose: the Settings window scrolls on a 1366 x 768 screen (Save stays in view); the shop dashboard's "online" uses a 45 s rule copied from the server; finalize makes 3 database trips. Each works; each fix is more code than the problem is worth before a pilot shows it matters | Taken by the model under G-2, 2026-10-07 |

## Founder feedback after the walkthrough (7 October 2026, evening)

The founder was walked through the software part by part and asked for the following. Each is his decision; how it was built is the model's choice under G-2 and can be overruled.

| ID | Subject | Status |
|---|---|---|
| H-1 | The shopkeeper sets the shop's prices and edits the shop's name from the dashboard (before, only the founder could, with the maintenance token) | DECIDED by the founder 2026-10-07. Built: migration 0020, `GET/POST /v1/shop/settings`, dashboard panel |
| H-2 | A customer can send several documents in one order, each with its own print settings. This replaces O-9 and D-15's "the screen allows one PDF" (the database allowed many from the start) | DECIDED by the founder 2026-10-07. Built in the customer page; at most 20 files per order (the existing server limit) |
| H-3 | The Windows app can search the waiting requests by the order code the customer says at the counter | DECIDED by the founder 2026-10-07. Built in 4.0.5: one search box for both tabs |
| H-4 | A shop without a colour printer can say so; its customers are told and cannot choose colour | DECIDED by the founder 2026-10-07. Built: `ap.shops.color_enabled`, set on the dashboard; the customer page shows "black & white only" and the server refuses a colour quote |
| H-5 | The shopkeeper downloads the Windows installer from the dashboard | DECIDED by the founder 2026-10-07. Built as a link to the newest GitHub release of this repository (free; the installer is 59 MB, over Supabase's free 50 MB per-file limit). The founder must publish the release |
| H-6 | "Email me a sign-in link" does not work yet. Leave it; the founder hands out private links for now | DECIDED by the founder 2026-10-07. Nothing changed |
| G-9 | Colour on or off (H-4) is set in ONE place, the dashboard, next to the prices, and not also in the Windows app's printer choice as the founder suggested as an alternative. Reason: two switches for one fact can disagree, and the dashboard is where the colour prices are | Taken by the model under G-2, 2026-10-07 |
| G-10 | The price editor shows one price per printed side for each of the four kinds, plus optional bulk prices ("from N sides"). It writes the same slab format the server always had | Taken by the model under G-2, 2026-10-07 |
| G-11 | With several files in one order the shop computer still shows one card per file (each is approved and printed by itself), and each card says how many files the order has and the order's total to collect | Taken by the model under G-2, 2026-10-07 |
| G-12 | Deploy the branch `wip/2026-10-07-shop-settings-multi-file` (merge to `main`, push). Founder word: "deploy" | DECIDED by the founder 2026-10-07. Done: merge commit `15f13f5` |
| H-7 | In the Windows app the files of one order are one request: approve or reject all at once, or press "View files" and answer each file by itself. This replaces G-11 (one card per file) | DECIDED by the founder 2026-10-07. Built in 4.0.6 |
| H-8 | The founder hoped the installer also runs on Windows 7. It does not and cannot without rebuilding the app on old technology: the app is built on .NET 8, which Microsoft supports on Windows 10 (version 1607) and later only, and the installer refuses anything older than Windows 10 version 1903 (`MinVersion=10.0.18362` in `AutoPrint.iss`), 64-bit only. F-12 (frozen 5 October) already says Windows 10/11. Told to the founder; no change made | RECORDED 2026-10-07. Open to the founder if a pilot shop turns out to run Windows 7 |
| G-13 | Deploy the branch `wip/2026-10-07-order-card` (merge to `main`, push). Founder word: "deploy" | DECIDED by the founder 2026-10-07. Done |
| H-9 | A customer's PDF is deleted once it is printed, not kept for 24 hours after the order ends. This replaces the "files 24 hours after final state" part of O-5. Founder's words: "they should be deleted once they are printed" | DECIDED by the founder 2026-10-07. Built: migration 0021 |
| G-14 | How H-9 was built: each file follows its own job. Sent to the printer, rejected, cancelled or not approved in time: due for deletion at once. Did not go through (failed): kept 24 hours, because the shopkeeper can still press "Print again" and that needs the file. A file uploaded but left out of the order: at once. The 1 hour for unsent files and the 48 hour hard cap stay | Taken by the model under G-2, 2026-10-07. The founder can ask for failed files to go at once too; "Print again" would then tell the customer to send the file again |

## Online payments are built, locally only (founder, 7 October 2026, night)

| ID | Subject | Status |
|---|---|---|
| G-15 | Deploy the branch `wip/2026-10-07-delete-when-done` (migration 0021). Founder word: "deploy" | DECIDED by the founder 2026-10-07. Done: merge commit `d61fd75` pushed. The founder still has to run `migrate` |
| H-10 | Start the payment integration now. This replaces G-7 (the model's earlier choice not to build payments yet). Founder's words: "starting working on the payment integration" | DECIDED by the founder 2026-10-07 |
| H-11 | The deployed version must not be disturbed while the payment work goes on: the founder has sent the live links to the university's authorities, who are looking at the software to decide on a pilot in the university print shop. Everything for payments is built and tested locally; nothing is pushed or applied to the live database until he says so. Founder's words: "don't disturb the current deployed version. build everything locally" | DECIDED by the founder 2026-10-07 |
| H-12 | The founder repeated the freedom of G-2 for this work: build the right features, do not over-engineer. Sub-agents may be used in parallel | DECIDED by the founder 2026-10-07 |

Decisions taken by the model under G-2 and H-12 for the payment build. Each answers one of the "questions only the founder can answer" in `docs/PAYMENTS_DESIGN.md` section 8 with that document's recommendation unless it says otherwise. The founder can overrule any of them.

| ID | Subject | Status |
|---|---|---|
| G-16 | P-1 stands: the shop is paid directly; AutoPrint takes no fee in the pilot (questions 1 and 3). How a shop's own account is linked to FinFlow (question 2) and who bears the provider's charge on a refund (question 4) are still OPEN for the founder: they are about FinFlow and the provider, not about AutoPrint's code | Taken by the model, 2026-10-07 |
| G-17 | Timers: 15 minutes to pay after sending; 1 hour for the shopkeeper to approve, counted from the payment; a paid request nobody approves is refunded automatically (questions 5 and 6) | Taken by the model, 2026-10-07. Built: migration 0023 |
| G-18 | AUTO mode: no payment is started while no shop computer is online; a paid job nobody picked up for 15 minutes falls back to needing the shopkeeper's approval, it never prints hours later by itself (question 7). The Windows app does not claim a job while no usable printer is chosen | Taken by the model, 2026-10-07. Built: migration 0023; the Windows app part is in 4.0.7. Left out on purpose: the server does not know whether a printer is ready, only whether the shop computer is on |
| G-19 | The server may ask FinFlow directly whether a payment went through (when the customer comes back and no confirmation has arrived). That is still FinFlow's server-side word, never the browser's, so P-4 holds (question 8) | Taken by the model, 2026-10-07 |
| G-20 | A paid job the shop computer reports as failed keeps the money for 1 hour so a person can press "Print again", then it is refunded and can no longer print. A job that needs attention is refunded only when a person says it did not print (question 9) | Taken by the model, 2026-10-07. Built: migration 0023 |
| G-21 | Customers stay anonymous: the order id is sent to FinFlow as the customer id; no phone or email is collected for payment (question 10) | Taken by the model, 2026-10-07 |
| G-22 | The founder links a shop's payment account (founder tool). Once it is linked the SHOPKEEPER switches online payments on or off and chooses the print mode on the dashboard, next to the prices. This differs from the design's recommendation (founder only), following H-1: the shopkeeper runs his own shop settings | Taken by the model, 2026-10-07 |
| G-23 | An order whose total is Rs 0 needs no payment even at a shop with online payments on (question 14) | Taken by the model, 2026-10-07 |
| G-24 | With several files in one order (H-2) there is ONE payment for the order and refunds are per file: rejecting one paid file sends back that file's price and the other files still print. Money that arrives for an order that can no longer use it (paid too late, paid twice, cancelled) is sent back whole | Taken by the model, 2026-10-07. Built: table `ap.refunds` |
| G-25 | The shop never sees a request that has not been paid, and never hears of one that was never paid | Taken by the model, 2026-10-07 |
| G-26 | For local work a pretend payment service is built into the API (setting `AUTOPRINT_V4_FINFLOW_BACKEND=fake`, refused in production) with a test payment page. Real money still needs FinFlow changed and hosted (gaps FF-1 to FF-15, P-5): nothing in this build can take a real payment | Taken by the model, 2026-10-07 |

Still open for the founder (not needed to keep building): P-5 and question 11 (where FinFlow runs; nothing found is free, card-less and always on), question 2 (how a shop's account is linked), question 4 (who pays the provider's charge on a refund), question 13 (AUTO is built, but switching it on for a real shop should wait for that shop's recorded print run).

## FinFlow is redesigned from scratch (founder, 7 October 2026, night)

| ID | Subject | Status |
|---|---|---|
| H-13 | FinFlow V1 (`F:\Projects\finflow`) "got complicated". A new FinFlow is designed from scratch in a separate folder, `F:\Projects\finflow-V2`: simplified, not over-engineered, the model is free to choose the design and the technology. For now a plan only, no code. Founder's words: "Create a seperate finflow-V2 folder and start architecting ... start from strach ... no need to code. give the plan" | DECIDED by the founder 2026-10-07. Plan written: `F:\Projects\finflow-V2\FINFLOW_V2_PLAN.md`. V1 was not touched |
| G-27 | What the plan proposes: FinFlow V2 holds no money and has no ledger, payouts or fee (P-1 makes them unnecessary); it opens a Razorpay Payment Link on the shop's own account, verifies the provider's messages, tells AutoPrint, and sends refunds. Python, FastAPI and PostgreSQL on a free serverless host, the same tools as AutoPrint, with no process that must stay up. It keeps the contract AutoPrint's client was already built for | Proposed by the model, 2026-10-07. Waiting for the founder's answer (questions in section 13 of the plan) |
| G-28 | Correction to what the model told the founder earlier the same evening ("each shop opens its own Razorpay account and FinFlow holds that shop's keys"): Razorpay's documentation says businesses should not share their key secret and that platforms must use its Technology Partner OAuth. Holding a shop's keys is therefore only for the founder's own test account during development. Real shops need the partner route, and whether Razorpay accepts AutoPrint as a partner is not known | Recorded 2026-10-07. Source read that day: razorpay.com/docs/partners/technology-partners/onboard-businesses/integrate-oauth |

## FinFlow V2 is built, UPI first (founder, 8 October 2026)

| ID | Subject | Status |
|---|---|---|
| H-14 | The founder agreed to every recommendation in the FinFlow V2 plan (build V2 and leave V1; apply to Razorpay's partner programme; 20 minutes to pay; he will create a Razorpay test account). His words: "I agree with all" | DECIDED by the founder 2026-10-08. The time to pay is now 20 minutes (migration 0023, local). The two Razorpay items are his to do |
| H-15 | UPI first, and the shopkeeper's set-up for receiving payment must be very easy. His words: "The customer will mostly pay with upi so make it upi first similarly make the shopkeeper setup for his payment reciving details also very easy. this is india and shopkeeper might hesitate complicated process. many shopkeepers are familiar with upi and all have upi scanners." The design is left to the model ("use your experience to design and build the easiest and simplest payment process"); build it now, with several agents in parallel | DECIDED by the founder 2026-10-08 |

Design decisions taken by the model under H-15. The founder can overrule any of them.

| ID | Subject | Status |
|---|---|---|
| G-29 | **Two rails.** `upi_direct` (built now): the shopkeeper types his UPI ID once; the customer pays that UPI ID from a UPI app. `verified` (a gateway such as Razorpay, later): kept in the database and API as built on 7 October, not connected to anything. Reason: a gateway needs KYC per shop and partner approval, which is the opposite of "very easy"; a UPI ID needs nothing | Taken by the model, 2026-10-08 |
| G-30 | **On `upi_direct` the shopkeeper confirms the payment, by approving.** Nobody else can see money arrive at a UPI ID: FinFlow cannot, AutoPrint cannot. The customer's "I have paid" is never proof (P-4 holds for the customer's page); it only shows the request to the shopkeeper as "customer says paid". **This changes P-4's second half** ("only FinFlow's server-side confirmation is proof") for this rail: here the proof is the payee's own word. Said plainly to the founder | Taken by the model, 2026-10-08. For the founder to confirm |
| G-31 | **No AUTO on `upi_direct`.** Printing with nobody approving needs a payment confirmed without a person, so "truly AutoPrint" (P-3, ON + AUTO) waits for the `verified` rail. The dashboard says so instead of offering it | Taken by the model, 2026-10-08 |
| G-32 | **Money owed back on `upi_direct` is returned by the shopkeeper by hand.** FinFlow cannot send money from a UPI ID. AutoPrint shows the customer "The shop owes you Rs X back. Collect it at the counter." and the shopkeeper "Return Rs X to the customer". A request he rejects before confirming owes nothing | Taken by the model, 2026-10-08 |
| G-33 | **The shopkeeper sets up his own UPI ID on the dashboard** (one field plus the name customers see), with a self-check: a QR code he scans with his own phone to see that his own name comes up. The founder is not needed for it. This extends G-22 | Taken by the model, 2026-10-08 |
| G-34 | FinFlow V2 is a separate small service (P-2 stands): Python, FastAPI, PostgreSQL, the same tools as AutoPrint. It keeps the shop's UPI ID, serves the pay page (a "Pay with a UPI app" link, the same as a QR code, and "I have paid"), records every payment and what is owed back, and tells AutoPrint. Specification: `F:\Projects\finflow-V2\SPEC.md` | Taken by the model, 2026-10-08 |
| G-35 | Migration 0023 was edited in place for the rails instead of adding 0024. Allowed by the rule (it has never been applied to the live database; it exists only on the local payments branch) and it keeps one file that says how payments work | Taken by the model, 2026-10-08 |

**Not known, and it decides whether this works in a real shop:** whether Google Pay, PhonePe and Paytm open from a "Pay with a UPI app" link for the pilot shop's kind of UPI ID (apps restrict payments started from a link for some UPI IDs), and whether they show the note "AutoPrint 36YZ" to the shopkeeper. It can only be found out on real phones with the shop's real UPI ID. The QR code on the pay page, and paying at the counter, are the fallbacks.

## A customer app for phones (founder, 8 October 2026)

| ID | Subject | Status |
|---|---|---|
| H-16 | Build a basic mobile app for customers that can be published on Google Play (the founder has a Play developer account), and on the App Store later. In the AutoPrint-V4 folder, in a folder named `Mobile app`. All customer features; it should "feel magical", with a good UI that runs smoothly; built so that it passes Google's checks easily. The most efficient technology is the model's choice. **For now the architecture and plan only, as one file** | DECIDED by the founder 2026-10-08. Plan written: `Mobile app/MOBILE_APP_PLAN.md`. No code |
| G-36 | What the plan proposes: React Native with Expo in TypeScript (one codebase for both stores, reuses the website's server contract and price logic); no server change needed; no account, no payment code in the app, one permission (camera, for scanning a shop sign); what it adds over the website is "Share to AutoPrint" from other apps, scanning the shop's sign, and later a "print is ready" notification | Proposed by the model, 2026-10-08. Waiting for the founder's answers to the plan's section 7 |
| G-37 | The plan recommends the code live in `apps/mobile`, not in `Mobile app`, because a space in the path is a known cause of build failures in phone tool chains (not checked for the current Expo version). The plan file itself is in `Mobile app` as asked | Proposed by the model, 2026-10-08. The founder decides |

## The customer app is built (founder, 8 October 2026)

| ID | Subject | Status |
|---|---|---|
| H-17 | Start building the mobile app now, with several agents, without over-engineering. Founder's words: "ok start building ... don't overengineer it" | DECIDED by the founder 2026-10-08 |
| H-18 | Payment in the app: pressing Pay should open the UPI app by itself, and after paying the customer should come back to the app by itself and see that the payment went through. If that needs a payment gateway, the gateway is done later. Founder's words: "when clicked pay it auto redirects to upi apps and the customer pays and auto revert backs to the app showing payment sucessfull. if it need payments gateway then we will do it later" | DECIDED by the founder 2026-10-08 |

Taken by the model for the build (the founder did not answer the plan's section 7 before saying "start building"; each can be overruled):

| ID | Subject | Status |
|---|---|---|
| G-38 | The code is in `apps/mobile` (the plan's recommendation, G-37), not in `Mobile app`, which keeps only the plan. App name "AutoPrint", package id `com.autoprint.customer`. The package id becomes permanent only when the app is first uploaded to Google Play, so it can still be changed until then | Taken by the model, 2026-10-08 |
| G-39 | How H-18 is done WITHOUT a gateway: Android lets an app open a UPI app for one payment and get that UPI app's answer back (the standard UPI "intent"). The app opens the UPI app with the shop's UPI ID and the amount filled in; when the UPI app answers "success" the customer is back in AutoPrint, the app says "I have paid" for them, and shows the payment as sent. **This answer comes from the customer's own phone, so it is still not proof**: the shopkeeper still confirms by approving (G-30). What the customer sees is therefore "Paid. The shop is confirming.", not a final "payment successful". A truly confirmed "successful", and printing with nobody approving, still need a gateway (G-31) | Taken by the model, 2026-10-08 |
| G-40 | When the UPI app gives no clear answer (some do not), the app asks the customer "Did the payment go through?" instead of guessing. When no UPI app can be opened, it falls back to the pay page with the QR code | Taken by the model, 2026-10-08 |
| G-41 | The app must run in Expo Go for now (no custom native code), because this PC has no Android build tools; the store build is made later with Expo's cloud build under the founder's own Expo account. So "Share to AutoPrint" from other apps (which needs custom native code) is not in this first build | Taken by the model, 2026-10-08 |

**Not known:** whether Google Pay, PhonePe and Paytm give an answer back to the app, and whether they accept a payment started this way for the pilot shop's kind of UPI ID. Real phones only.

| H-19 | In the Windows app's Finished tab, the files of one order are one line (the same order code has several files), opened with "View files" to see each, as on the Requests tab (H-7) | DECIDED by the founder 2026-10-08. Built in the 4.0.7 source |
| H-20 | The founder wants the phone app as an APK to install and test himself | DECIDED by the founder 2026-10-08. Set up (`apps/mobile/eas.json`); the build needs his own Expo login |
| G-42 | How H-19 was built: the line shows the code, "3 files" (or "2 of 3 files" while another file of the order is still waiting or printing), when it was sent, the sides and money of those files together, and how they ended ("Sent to printer", or the commonest ending with its count, "2 of 3 sent to printer"). Closed, it still shows money the shop owes back. An order with a file that can still be printed again is always open, so that button is never hidden. Files are matched to their order by the code AND the instant they were sent, because a code is used again after an order has ended | Taken by the model, 2026-10-08 |

| H-21 | The founder wants five shops' private shopkeeper links, for a pilot | DECIDED by the founder 2026-10-09. A tool is written (`scripts/make_pilot_shops.py`); **the shops do not exist until he runs it** |
| G-43 | How H-21 is done: five new shops `PLT001` to `PLT005`, named "Pilot Shop 1" to "Pilot Shop 5", with the test shop's prices as a start (black and white Rs 2 a side, Rs 1.20 on both sides of the sheet; colour Rs 10, Rs 8); each shopkeeper sets the real name and prices on the dashboard. One private link per shop, label `owner`, written to the git-ignored `dist\PILOT_SHOP_LINKS.txt` and never shown on screen. The founder was not asked about codes, names or prices: `--prefix`, `--count` and `--rates` change them, and `ap_remote.py rename` changes a name later. A shop code cannot be changed once made. The model read "5 shop private links" as five shops, not five links to one shop | Taken by the model, 2026-10-09 |
