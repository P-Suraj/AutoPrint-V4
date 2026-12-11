<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/hero-dark.svg">
  <img alt="AutoPrint: send a PDF from your phone, collect it at the counter" src="docs/readme/hero-light.svg" width="100%">
</picture>

<p align="center">
  <a href="https://autoprint-v4.vercel.app"><b>Live site</b></a> ·
  <a href="#the-life-of-one-page">How it works</a> ·
  <a href="#engineering-notes">Engineering notes</a> ·
  <a href="#on-the-ground">On the ground</a> ·
  <a href="#honest-status">Honest status</a> ·
  <a href="#run-it">Run it</a>
</p>

<br>

In an Indian college town, printing still runs on WhatsApp. A student forwards a PDF to the shop's number and joins the queue. Behind the counter, the shopkeeper scrolls through hundreds of chats, downloads the file, opens it, asks *"how many copies? colour?"*, prints it, and works out the price in their head. Of 81 students we surveyed, **49 named the queue as their biggest pain**; 84% send their files by email and 64% by WhatsApp.

**AutoPrint replaces that with three taps and one click.** The student scans a QR code on the counter, picks a PDF, sees the exact price, and sends it. The shopkeeper sees the request in a small Windows app and presses *Approve and print*. The shop's own printer does the rest. No app to install, no account, no new hardware.

The adoption bar the project holds itself to: **at least 50% less effort than WhatsApp, for the student *and* the shopkeeper.** If a feature doesn't move one of those two numbers, it doesn't get built.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/spec-dark.svg">
  <img alt="1,193 automated tests · 27 SQL migrations · 136 decisions logged · 4 ways in · ₹0 hosting bill" src="docs/readme/spec-light.svg" width="100%">
</picture>

<br>

## For the student

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/customer-dark.png">
  <img alt="Three phone screens: choose a PDF at Campus Print Point, pick settings with live prices, then the order page saying Sent to printer with pickup code B4HN" src="docs/readme/customer-light.png" width="100%">
</picture>

The PDF is opened **on the phone** before anything is uploaded: pages are counted, password-locked and broken files are caught, and an estimate appears at once from the shop's own rate card. The exact price then comes from the server, which is the only thing allowed to set it. The upload goes straight to private storage over a signed URL, and the order page updates by itself.

The same order can also come in through **WhatsApp** (send the shop code, then the PDF, tap *Confirm*, get a pickup code) or through the **Android app**. All three use the same API and end up in the same queue.

## For the shopkeeper

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/shop-app-dark.png">
  <img alt="The Windows shop app: a queue with Printing now, Approved and Waiting for you; and a Needs your attention card with It printed, It did not print, Print again" src="docs/readme/shop-app-light.png" width="100%">
</picture>

One window, built to be used with one free hand at a busy counter. Requests arrive on their own, each with its order code, settings, sheet count and the amount to collect. *Preview* opens the file, and *Approve and print* sends it to the printer the shop already owns. When the software cannot be sure whether a page came out, it **does not guess**: the card asks the person standing next to the printer.

The app sits in the tray, can start with Windows, rides out a lost connection without quitting, installs per user without administrator rights, and pairs with the shop by typing a short code into the shop dashboard.

<sub>Screenshots are real renders of the apps, using made-up data: the website against a mocked API, the Windows app from its built-in <code>--selftest-ui</code> mode.</sub>

<br>

## The life of one page

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/journey-dark.svg">
  <img alt="Scan, check, price, approve, print, collect. On the live site the customer saw printing 2.4 s after submitting and completed after 5.9 s" src="docs/readme/journey-light.svg" width="100%">
</picture>

On the live deployment, with the real Windows app, the real print engine and the Windows spooler (driving a virtual printer), the customer's page showed *printing* **2.4 s** after they submitted and *completed* after **5.9 s**. A later run took 11.2 s; the slower step was printing, and that is still being looked into. Every step above writes a timestamped event, so the "50% less effort" claim will be measured from the database, not guessed.

<br>

## Architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/architecture-dark.svg">
  <img alt="Architecture: phone browser, Android app and WhatsApp call a FastAPI API on Vercel in Mumbai; PostgreSQL holds every rule as a SQL function; files sit in private storage; the Windows shop app claims jobs, writes a journal, prints through SumatraPDF and watches the Windows spooler" src="docs/readme/architecture-light.svg" width="100%">
</picture>

There is deliberately very little here: no queue broker, no cache, no worker fleet, no second database. Each API call is one database transaction, and every business rule is a PostgreSQL function that answers with `{"result": code}`. The API has no state of its own, so it can run as a serverless function and cost nothing.

<br>

## Engineering notes

The interesting part of AutoPrint isn't the upload form. It's what happens when a printer jams, the shop's Wi-Fi drops halfway through a job, or the PC loses power with a document in the spooler. These are the design decisions that handle those cases, and the reasons behind them.

### 1 · A page is never printed twice without a person

Paper and toner cost the shopkeeper real money, and a duplicated 48-page thesis is a real loss. So printing is an *at-most-once* operation with a human fallback:

```mermaid
sequenceDiagram
    autonumber
    actor K as Shopkeeper
    participant A as Windows app
    participant J as Local journal (SQLite)
    participant DB as PostgreSQL (via API)
    participant P as Spooler → printer
    K->>A: Approve and print
    A->>DB: ap.approve_job()
    A->>DB: ap.claim_next_job() → one attempt + a lease
    A->>J: write "about to print" (before a single byte is sent)
    A->>P: SumatraPDF → winspool, queue watched from the start
    A->>DB: ap.renew_lease() while it runs
    P-->>A: spooler events (spooling, printing, gone)
    A->>DB: ap.report_outcome(evidence)
    alt evidence passes ap.evidence_supports_completion()
        DB-->>A: completed
    else crash · lease lost · evidence unclear
        DB-->>A: needs_attention
        A->>K: "Could not confirm. Look at the printer, then choose."
        K->>A: It printed / It did not print / Print again
    end
```

The journal is written *before* printing, so after a crash or a power cut the app knows a job may already be on paper, and it reports **uncertain** instead of trying again. One device prints one job at a time, so a spooler job can always be matched to its request. A retry is a legal state change only when a device acts on a person's choice; nothing ever retries by itself.

### 2 · The database is the referee

Orders, payments, jobs and print attempts each have their own state machine. The legal moves are **rows in a table**, along with who is allowed to make each one (customer, device, system, founder), and every state change is checked against it by `ap.transition_allowed`. The events log is append-only, enforced by a trigger.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> awaiting_approval: customer submits
    awaiting_approval --> approved: shop approves
    awaiting_approval --> rejected: shop rejects
    awaiting_approval --> cancelled: customer cancels
    awaiting_approval --> expired: no answer in time
    approved --> printing: device claims (lease)
    approved --> cancelled: customer cancels
    printing --> completed: evidence passes the rule
    printing --> failed: printer reports failure
    printing --> needs_attention: unclear / lease lost
    needs_attention --> completed: person - it printed
    needs_attention --> failed: person - it did not
    needs_attention --> approved: person - print again
    failed --> approved: person retries
    completed --> [*]
```

Only the database can mark a job *completed*, and only for evidence that satisfies `ap.evidence_supports_completion`. That rule was derived on a virtual printer and is labelled **provisional** until the physical certification drills are done.

### 3 · Words that never overstate

Until the certification drills have been run on real printers, the customer is never told their document was "Printed". The page says **"Sent to printer. Collect it at the counter."** This is enforced by a test, not by a style guide: the browser suite checks that the word *printed* never appears on the order page.

### 4 · One price, three languages

The phone shows an estimate straight away, but the server alone sets the price. The rate tables (per side, in slabs, single- and double-sided, black-and-white and colour) are written once as shared test vectors in [`contracts/pricing_vectors.json`](contracts/pricing_vectors.json), and the TypeScript, Python and C# code are all tested against them. The API contract is generated ([`contracts/openapi.json`](contracts/openapi.json) → a typed TypeScript client), and tests fail if a generated file is out of date.

### 5 · Built to run for free, and the numbers worked out first

The founder's rule is free tiers only. The first design had the shop PC poll the API every 10 seconds. In November the free Vercel project was paused, and the arithmetic showed that polling could never fit: ~259,000 calls a month per shop, and at an estimated 50 ms of CPU each, five pilot shops would have needed about **five times** the free allowance. The fix wasn't to slow the polling, which would only have postponed the problem. Instead the shop app now **sleeps on a Supabase Realtime wake signal** and checks in every 5 minutes, so it costs almost nothing while there's no work.

### 6 · Privacy by deletion

No accounts and no cookies. An order is held by a 64-character secret sent in a request header, and the browser tests check that it never appears in the URL or on the page. Files sit in a private bucket and are reached only through short-lived signed URLs. Each PDF is **deleted once its own job is done**, file by file, not just when the whole order closes.

<br>

## On the ground

<table>
  <tr>
    <td colspan="2"><img src="docs/readme/field-handshake-counter.jpg" alt="The founder shaking hands with a shopkeeper across the counter of a stationery and print shop, with the AutoPrint dashboard on the monitor behind them" width="100%"></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/readme/field-storefront.jpg" alt="Front of a print and copier shop in Kerala, listing project work, binding, colour laser printing and DTP in Malayalam and English" width="100%"></td>
    <td width="50%"><img src="docs/readme/field-walkthrough.jpg" alt="Walking a shopkeeper through the AutoPrint dashboard on the shop's computer, next to the shop's printer" width="100%"></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/readme/field-dashboard.jpg" alt="An AutoPrint queue dashboard open on a shop's monitor, agent online, print mode manual" width="100%"></td>
    <td width="50%"><img src="docs/readme/field-handshake-printroom.jpg" alt="The founder and a print room operator shaking hands between two large office copiers" width="100%"></td>
  </tr>
</table>

Pilot visits to print shops in Kerala, sitting next to the people who would use AutoPrint every day. On **4 December 2026 at 11:37 IST**, the first order sent over WhatsApp on the live system came out on paper at a campus print shop: one page, two copies, ₹4, pickup code `PGSW`. <sub>(This is the founder's report, and the server logs agree with it.)</sub>

<sub>Shop codes, QR codes, customer file names, browser addresses and contact details are blurred in these photos. Screens in them may show an earlier AutoPrint build.</sub>

<br>

## Honest status

This project keeps a strict line between *built*, *checked* and *live*. All the evidence is in [`docs/IMPLEMENTATION_STATUS.md`](docs/IMPLEMENTATION_STATUS.md), with the command behind every claim.

> [!TIP]
> **Live** at [autoprint-v4.vercel.app](https://autoprint-v4.vercel.app): the customer website, the shop dashboard, WhatsApp ordering, and a UPI pay link that each shop can switch on (off by default). The Windows shop app works against it; installer 4.0.9 is built for the pilot shop PCs.

> [!NOTE]
> **Built, not live** (on branch [`wip/2026-12-08-razorpay`](https://github.com/P-Suraj/AutoPrint-V4/tree/wip/2026-12-08-razorpay)): prepaid orders through Razorpay (test mode only, signed webhooks, automatic refunds), and the Android app 1.0.0, which has not yet been run on a real phone.

> [!IMPORTANT]
> **Not yet verified:** the physical certification drills on real printers (duplex, colour, jams, paper out, cable pulled, power cut), and real UPI apps across phones. The Windows installer is not code-signed yet, so SmartScreen will warn. Until certification is done, the completion rule stays provisional and the word stays "Sent to printer".

<br>

## Inside the repository

| Folder | What it is | Built with |
|---|---|---|
| [`apps/web`](apps/web) | Customer pages and the shopkeeper dashboard | React 18, Vite, TypeScript, pdf.js |
| [`apps/api`](apps/api) | The API, as one serverless function | Python, FastAPI, psycopg2, on Vercel `bom1` |
| [`apps/desktop`](apps/desktop) | The shop's Windows app and its installer | C# .NET 8, WPF, SQLite, SumatraPDF, Inno Setup |
| [`apps/mobile`](https://github.com/P-Suraj/AutoPrint-V4/tree/wip/2026-12-08-razorpay/apps/mobile) | The customer Android app (on a dev branch) | Expo, React Native, TypeScript |
| [`supabase/migrations`](supabase/migrations) | The database: every business rule is a function | PostgreSQL (Supabase), schema `ap` |
| [`contracts`](contracts) | Generated API contract and shared test vectors | OpenAPI, JSON |
| [`scripts`](scripts) | Founder tools: add a shop, prices, shop links, reports | Python |
| [`e2e`](e2e) | Whole-chain tests, local and live | Python, Playwright |

<details>
<summary><b>Documents</b>: how the project is run</summary>
<br>

| File | Purpose |
|---|---|
| [`docs/HANDOVER.md`](docs/HANDOVER.md) | Where things stand and how to work on the project. Read first. |
| [`docs/IMPLEMENTATION_STATUS.md`](docs/IMPLEMENTATION_STATUS.md) | Verified results, and what is not verified. The only status file. |
| [`docs/DECISIONS.md`](docs/DECISIONS.md) | Every founder decision, dated. |
| [`docs/RUNBOOK.md`](docs/RUNBOOK.md) | Running a shop: add a shop, install, daily check, what to do when something goes wrong |
| [`docs/TEST_THE_WINDOWS_APP.md`](docs/TEST_THE_WINDOWS_APP.md) | Trying the Windows app yourself |
| [`docs/PRODUCT.md`](docs/PRODUCT.md) | Scope: what is in and out, the adoption bar, the open business questions |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Components, what each owns, the constraints the design creates |
| [`docs/BUILD_PHASES.md`](docs/BUILD_PHASES.md) | The phased build plan and the rules for AI coding agents |
| [`docs/pilot/`](docs/pilot) | Pilot day checklist, shopkeeper guide, baseline timing sheet, results log |

</details>

## Run it

`PY` means `apps\api\.venv\Scripts\python.exe`. The Python and browser suites need the local test PostgreSQL (see [`docs/HANDOVER.md`](docs/HANDOVER.md), section 6).

| What | Command | Last recorded run |
|---|---|---|
| API | `PY -m pytest -q` in `apps/api` | 397 passed |
| Database rules | `PY -m pytest -q supabase/tests` | 126 passed |
| Windows app | `dotnet test apps/desktop/tests/AutoPrint.Core.Tests` | 250 passed, 6 skipped (real printer) |
| Website | `npx vitest run` in `apps/web` | 130 passed |
| Android app (dev branch) | `npx jest` in `apps/mobile` | 290 passed |
| Website in a real browser | `PY e2e/run_web_e2e.py` | |
| Whole chain on this PC (virtual printer, no internet) | `PY e2e/run_local_chain.py` | |
| Whole chain on the live site (virtual printer) | `PY e2e/run_live_e2e.py` | |

<sub>Counts are from the last recorded run of each suite on the development branch (8 December 2026; the Windows app at merge <code>5a560de</code>), as written in the status file. They were not re-run for this page.</sub>

<br>

---

<p align="center">
  <sub>AutoPrint V4 is a standalone project and shares no code, database, storage, credentials or deployment with earlier versions.<br>
  Designed and built by <a href="https://github.com/P-Suraj">Suraj Pandavula</a>. The README artwork is hand-written SVG, generated by <a href="scripts/readme/make_art.py"><code>scripts/readme/make_art.py</code></a>.</sub>
</p>
