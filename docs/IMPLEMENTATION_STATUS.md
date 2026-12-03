# Implementation Status

> Resuming? Start with `docs/HANDOVER.md` (current state, what is unverified, next steps, how to work on it).

**Last updated:** 6 October 2026
**Current phase:** 5 (Windows desktop app) built, installer made, whole chain passed on the live site with a virtual printer; Phase 7 pieces partly built. Nothing has printed on a physical printer.

## Phase gates

| Phase | Gate | State |
|---|---|---|
| 0 Approvals and repository | all decisions recorded, pushed, founder confirms | Mostly done. O-items answered, D-5/D-12/D-15/D-18 approved; the other D-items are still PROPOSED. Founder written confirmation not given as a single statement |
| 1 Print spike | physical printer, 30 normal prints, completion rule, engine chosen | **NOT PASSED.** Virtual printer only (founder-allowed). 30/30 normal prints, completion rule v1 written, engine provisional. Physical-printer run, duplex/colour and real failure drills outstanding. See `docs/PRINT_SPIKE_REPORT.md` |
| 2 Contracts | see checklist below | Done except the C# client |
| 3 Backend slice | Customer and shop APIs built, tested on a real PostgreSQL, deployed to Vercel (Mumbai) with Supabase; migrations 0001-0007 applied live | Done on free tier; cold-start latency not measured |
| 4 Customer web | Built. 24 unit tests (estimator matches Python on 21 shared vectors) and 6 end-to-end browser tests pass against the real API, real PostgreSQL and real file storage on this PC | **Gate NOT passed**: not tested on a real Android or iPhone, not tested against the deployed API, 60-second timing not measured. Emulation only (Edge, Pixel 7 profile) |
| 5 Windows desktop app | Core (journal, agent loop, pairing, real engine, spooler observer) with 58 tests; WPF app launches and shows a pairing code | **In progress.** Done: job preview, start at sign-in, installer, live end-to-end run on the virtual printer. Not yet done: physical printer, other PCs, signing |
| 6-10 | not started | |

## Phase 2 checklist

- [x] Migrations apply cleanly to an empty PostgreSQL, from scratch, twice (`test_migrations_apply_to_empty_database_twice`).
- [x] Every allowed transition has a test, and each state has a refusal test (`test_transition_matrix.py`; the table and the scenarios are compared).
- [x] Concurrency: two and six simultaneous claims give one winner; 15 cancel-versus-claim races give exactly one winner each.
- [x] `contracts/openapi.json` generated from the declared routes; stale-file test.
- [x] TypeScript client generated with no manual edits; stale-file test.
- [ ] **C# client**: .NET 8 SDK is now installed; generation is not set up (Phase 5).
- [x] `docs/CONTRACTS.md` and `docs/ARCHITECTURE.md` written. **Founder review pending.**
- [x] Error catalog covers every SQL result code (test).
- [x] Pricing with worked examples (test), including 3 pages at 2 rupees = 6 rupees.

## Verified results (5 Oct 2026)

`apps/api/.venv/Scripts/python.exe -m pytest` runs all suites against a throwaway PostgreSQL 17 on port 55432.

- Database tests (state machine, completion rule, transition matrix): pass
- API tests (pricing, contract checks): pass
- Full count is recorded in the commit message of the latest commit.

## Phase 3 progress (5 Oct 2026)

- Customer routes implemented; PDF validation by structure (rejects a multipart envelope; accepts valid files that contain the bytes /JS).
- `SupabaseStorage` verified against the live V4 project (5 tests: private bucket, raw PUT, signed download, PDF-only, signed URL scoped to one object).
- Founder admin script `scripts/ap_admin.py` (create shop, set rates, issue enrollment code, list jobs, revoke device) tested.
- `supabase/_combined.sql` (generated, git-ignored) is verified to apply once to an empty database and to refuse a second run.
- NOT done: apply the schema to Supabase, deploy to Vercel, measure latency, GitHub Actions maintenance cron.
- Blocked: this network cannot reach Supabase's SQL ports. The schema must be pasted into the SQL Editor by the founder.

## Phase 4 progress (5 Oct 2026)

- `apps/web`: React + TypeScript, built from the generated API types; production build passes; main bundle 60 KB gzipped, pdf.js loaded only when a file is chosen.
- Run the browser suite: `E2E_CHANNEL=msedge apps/api/.venv/Scripts/python.exe e2e/run_web_e2e.py` (uses Edge; or install Playwright's Chromium and drop the variable).
- Verified in the browser: 3 pages at 2 rupees shows an estimate of 6 rupees and an exact server price of 6 rupees; the order secret is never in the URL or page text; the status page moves from waiting, to approved, to "Sent to printer."; the word "printed" never appears; cancel works before approval; an order link opened in a different browser reveals nothing; an unreachable API shows an error instead of a fake result.
- NOT verified: real phones, Safari, slow mobile networks, the deployed API.

## Deployment (5 Oct 2026)

- Site and API: https://autoprint-v4.vercel.app (V4 Vercel project autoprint-v4, region bom1). API entry `api/index.py`, config `vercel.json`.
- Verified live: `/health` 200; `/health/ready` reports database ok; `/v1/shops/<unknown>` returns the shop_not_found error after a real query of `ap.shops` in the V4 Supabase project; a browser-origin PUT to Supabase Storage is allowed (CORS `*`).
- The Supabase pooler cluster for this project is `aws-0-ap-south-1` (transaction mode, port 6543). `aws-1` answers "tenant not found".
- An earlier incident: until the first `vercel.json`, the production alias served the raw repository files publicly (docs, SQL). No secret was in the repository, and it was fixed the same day by serving only `apps/web/dist` plus the API. The alias now returns the app page for those paths.
- Not verified: latency numbers, the 60-second customer timing on a real phone, the scheduled maintenance call (no GitHub Actions workflow yet; retention and expiry sweeps do not run on the deployed site until one exists), the Vercel Hobby terms for a paid shop, and the 7 npm advisories printed by the build (audit is unreachable from this network).

## Shop-side API and speed (5 Oct 2026)

- Shop-side routes implemented and tested against a real database: enroll, poll (also the heartbeat), approve, reject, resolve, claim, renew, sent, outcome, job document. The shop poll and the customer status call each cost one database round trip (migration 0004).
- Migration 0004 applied to the live V4 database through the token-protected `/v1/internal/migrate` endpoint (repo files only, one transaction per file, rolled back on failure). `ap.schema_migrations` lists 0001 to 0004.
- Live timings from the founder's network, warm: /health 70 ms, shop lookup 115 ms, shop poll 94 ms, static page 50 ms. Cold starts and a full successful poll under load are NOT measured.
- Still no desktop app: nothing prints. The demo SQL files stand in for the shopkeeper.

## Privacy finding: deleted files stayed readable (5 Oct 2026)

Supabase's CDN caches authenticated object reads. After `delete`, an authenticated read of the same URL still returned the file (HTTP 200, cache HIT) for at least 20 seconds. Measured on the live V4 project.

- NOT a leak to outsiders: unauthenticated and wrong-key requests got 400 and never received the cached file, and signed-URL reads are never cached.
- It did break "purged means gone" for the server's own reads. Fixed: every server-side read adds a unique query string, which misses the cache (400 immediately after delete). The live regression test (read, delete, read) now passes 3 of 3 runs.
- Not measured: how long the CDN keeps the orphaned cached bytes. They can only be fetched with the exact URL plus a valid key, and no code path asks for that URL again.

## Credential rotation (5 Oct 2026)

Supabase credentials were rotated by the founder. Old key rejected (HTTP 400). New values live in the git-ignored `.env` and the V4 Vercel project. Vercel only applies environment changes to NEW deployments, so a redeploy is required after every change (I forgot once; the live site reported `database: failed` until redeployed). After redeploy: `/health/ready` OK, and a full live customer flow (create, upload, finalize, quote, submit, status, cancel) succeeded.

## Windows desktop app and print engine (5 Oct 2026)

- `apps/desktop`: `AutoPrint.Core` (journal, agent loop with backoff, pairing client, Sumatra engine, native spooler observer) and `AutoPrint.Desktop` (WPF: pairing screen with code, queue cards with approve/reject, needs-attention actions, printer picker with test page, tray icon, single instance, closing the window keeps printing). 58 tests pass, including 5 that use the real spooler and the real engine on the virtual printer (they skip unless `AP_REAL_PRINTER` and `AP_SUMATRA` are set).
- **Completion rule v2** (migration 0006). Windows reported 0 pages printed for a job that did print, so "pages printed >= 1" is no longer required (the count is stored for information). Other safeguards unchanged. Still provisional: needs a physical printer.
- **Native spooler API** instead of `System.Printing`, which is bound to its creating thread and crashed in async code.
- **Sumatra hash check** before every print (V3 shipped the installer under that name). The expected hash is from the portable 3.6.1 download and was not checked against a publisher checksum. `tools/SumatraPDF.exe` is git-ignored and must be placed there for builds.
- App data lives in `%LOCALAPPDATA%\AutoPrintV4`, separate from V3's `AutoPrint` folder. A first launch wrote one log line into V3's folder before I moved it; that line was deleted.
- Antivirus and SmartScreen: see `docs/DESKTOP_DISTRIBUTION.md`. Not yet tested against Defender.

## Connecting a shop computer (5 Oct 2026)

- **Device pairing** (migration 0005): the PC makes its own secret, shows a code like `ABCD-EFGH` (15 minutes, single use), the code is approved, the app connects. Servers store only hashes; no secret travels back.
- **Shop dashboard** (migration 0007, page `/shop`): the founder runs `ap_admin.py issue-shop-link --shop CODE` and hands over a private link (`/shop#key=...`). The shopkeeper types the app's code on that page to connect a computer, sees their computers and can disconnect one. The `shop_logins` table has a `method` column (`link` now; `phone` and `email` reserved) so other sign-in methods can be added later without changing the dashboard. Only hashes are stored; each login can be revoked.
- Bug caught by tests: disconnecting must set the device `status`, not only `revoked_at`; fixed before release.
- Founder-run approval (`ap_admin.py approve-pairing`) still works as a fallback.
- Live check done: wrong key gives 401, `/shop` loads. Not done: issuing a real link and connecting the real app through the dashboard.

## Whole-chain run on the live site (5 Oct 2026)

`e2e/run_live_e2e.py` plays the customer against https://autoprint-v4.vercel.app (new order, upload, quote, submit) while the C# test `LiveE2ETests` plays the shop with the real agent, real SumatraPDF and the real Windows spooler on the virtual printer. It pairs through the shopkeeper dashboard API, approves the job, and disconnects its device afterwards. Last result: **PASS**. Customer saw "awaiting approval", then "printing" 2.4 s after submit, then "completed" 5.9 s after submit; the virtual printer produced a 2-page file for the 2-page upload. Approve click to done was about 4 s (about 1 s of that waiting for the next poll).

What this proves: the whole software chain on real infrastructure. What it does not prove: physical printing, a real phone, the WPF screens (the run uses the same core code, not the window), or behaviour when the shop network drops.

Found by this run, fixed: `ShopApi` set `BaseAddress` on an HttpClient already used for pairing, which throws, so the real app would have crashed right after pairing. It now builds absolute URLs. Also added `POST /v1/internal/shop-login` (maintenance token) because the Supabase database ports are not reachable from the founder's PC; it creates or revokes shop logins through the deployed API.

Each run leaves one completed order on the test shop TST001 (retained until the normal cleanup).

## Job preview and installer (5 Oct 2026)

- **Preview:** each waiting job has a Preview button. It downloads the file (hash-checked), shows the pages with the PDF viewer built into Windows, and offers Approve and Reject inside the window. The temp file is deleted when it closes. Checked: a 3-page PDF renders correctly through the same code (`AutoPrint.exe --selftest-preview file.pdf`). Not checked: the window itself with a real queued job (that is for the founder test).
- **Start at sign-in** is a setting (and an installer option), per user, no administrator rights.
- **Installer:** `apps/desktop/installer/build.ps1` builds `dist/AutoPrintSetup-4.0.0.exe` (59 MB, Inno Setup 6, self-contained .NET so the shop PC needs nothing else; not packed, not trimmed). Per-user install, no administrator prompt, publisher "Suraj Pandavula", Sumatra hash verified at build time, GPL notice included. Checked: silent install, installed app runs, silent uninstall leaves no program files, V3 data untouched. Defender scan of the installer: no detection. **Not signed** (Authenticode status NotSigned), so SmartScreen will warn. Not checked: the "start at sign-in" option, upgrade over an older version, a clean PC without .NET, other Windows versions.
- Founder test guide: `docs/TEST_THE_WINDOWS_APP.md`.
- Machine change: Inno Setup 6 was already installed on this PC.

## Phase 7 pieces built (5 Oct 2026)

- `docs/RUNBOOK.md`: provision a shop, install, daily check, failure table, retention, secrets. Items it marks not verified are not verified.
- Founder tools through the deployed API (the database port is unreachable from the founder PC): `scripts/ap_remote.py` (create shop with prices in one transaction, publish new prices, issue and revoke shop links) and `scripts/ap_report.py` (per-shop counts, outcomes, computers online; no document names). Live check: the report for TST001 listed 8 jobs and the founder installed app as ONLINE. These endpoints use the maintenance token, which can now also read reports and mint shop logins, so it is a high-value secret.
- `.github/workflows/maintenance.yml` (every 15 minutes). **Does nothing until the founder adds the repository secret `AUTOPRINT_MAINTENANCE_TOKEN`.**
- Still open in Phase 7: clean-PC install timed against the runbook, retention proven live past a real window, reboot test, 24-hour soak, purge-on-request script, counter poster generator.
- 211 Python tests pass.

## Poster, installable site, purge (6 Oct 2026)

- `/poster/CODE`: printable A4 counter sign (QR to `/s/CODE`, shop code, three steps), linked from the shopkeeper dashboard. Live and screenshotted. The QR is produced by a standard library; **not yet scanned with a real phone**.
- The site has a web app manifest and icons, so a phone can add it to the home screen. **Not yet tried on a phone**; there is no offline mode or service worker.
- `POST /v1/internal/purge` and `ap_remote.py purge`: delete one finished order's files on request. Local tests pass; run live on a finished test order (1 file deleted, a repeat deleted none). The "refused while live" case was only checked locally.
- 212 Python tests.

## Rate limits (6 Oct 2026)

Migration 0008 and `limit()` in the API: 60 new orders per 10 minutes per address, 300 per shop, 12 pairing codes per address; a fixed-window counter in the database, addresses hashed with a server secret and never stored. If the limiter itself fails the request is allowed, so a broken counter cannot stop a shop. Local tests pass (flood stopped at the 61st order, other addresses unaffected, pairing limited, no address stored). Applied live; normal order and pairing calls still succeed. **Not flood-tested live** (it would lock the founder own address for 10 minutes), and it is **not verified that Vercel passes the real client address in `X-Forwarded-For`** (if it did not, everyone would share one bucket and the 60 per 10 minutes cap would apply to all customers together; check by looking at the table after a real test). Other routes (uploads, quotes) are not limited yet. 215 Python tests.

## Items 3 and 4 work (6 Oct 2026)

- **Wording:** completed now reads "Sent to printer. Collect it at the counter." (still never "Printed"; the founder says a physical printer works, but the certification drills have not been run, so the rule stands).
- **Rate limits** extended to uploads (150 per 10 min per address) and quotes (300). New founder check `GET /v1/internal/whoami` shows which address headers the host passes, to confirm the limiter sees real customer addresses. Run once live: the host passes `x-forwarded-for`, `x-real-ip` and `x-vercel-forwarded-for` (values not compared with the real address, so per-address behaviour under real traffic is still unproven).
- **Email sign-in for shopkeepers** (migration 0009, `app/email_auth.py`, `/v1/shop/email/start` and `/finish`, dashboard sign-in screen, `ap_remote.py add-email`). Built and tested with a fake provider (registered address gets a key, unknown or unregistered gets nothing, an email can never be used as a key, limits, provider failure). **Not verified against real Supabase Auth, and not usable yet.** To switch it on the founder must: (1) in Supabase, Authentication, URL Configuration, set Site URL to `https://autoprint-v4.vercel.app` and add `https://autoprint-v4.vercel.app/shop` to the redirect URLs; (1b) in Supabase, Authentication, Sign In / Providers, Email: keep **Confirm email ON**, and unless something else needs it turn password sign-in off. The API trusts the provider's "this address is confirmed" flag; with confirmation off, anyone could create a confirmed account for a shopkeeper's address with a password and receive that shop's key; (2) add the project publishable key to Vercel as `AUTOPRINT_V4_SUPABASE_PUBLISHABLE_KEY` and redeploy; (3) register an address with `ap_remote.py add-email`; (4) try it. The default Supabase mail sender is rate limited to a few emails per hour; fine for a pilot, replace with a real mail service later. Phone sign-in is not built (SMS costs money).
- **npm audit** now works with `--registry=https://registry.npmjs.org`. Production dependencies: **0 vulnerabilities** after upgrading `react-router-dom` to 7.18.4 (type check, 39 unit tests, build and the 6 browser end-to-end tests all pass). Dev tools still have known issues (vite, vitest, esbuild, tinypool; 2 critical, 1 high, only reachable while running the dev server or tests on the founder PC). Fix later by upgrading vite 8 and vitest 5, which are breaking changes.
- 218 Python tests pass.
- **Not done:** cold-start latency measurement, cleaning the test printer and data, an operator web page, payments (blocked by decision O-2), phone sign-in, second-stage validation.

## Review fixes (6 Oct 2026)

A code review of everything so far found the items below. All are fixed and tested locally. **None is deployed:** not pushed, migration 0010 not applied live, no new installer built, the live end-to-end run not repeated.

Desktop app:
- **The spooler watch now starts together with the print process**, not after it. Before, the lease (300 s) was not renewed while SumatraPDF was running, so a job that took longer would have been refused as stale and shown as "needs attention" although it printed; and a short job could have left the queue before the watch began. Test: a slow engine whose job leaves the queue first still ends "completed", with renewals before the engine returns. How long SumatraPDF really runs on a large job is still unmeasured; check a 150+ side job at physical certification.
- **A failed queue read is no longer taken as an empty queue** (`WinSpoolObserver.ListJobs` checks the result of `EnumJobs`). An empty queue is what the watcher reads as "the job left". Checked against the real spooler on the virtual printer (both real-spooler tests pass); the failure path itself cannot be provoked on this PC.
- **Undelivered outcomes are settled as soon as the server answers again**, not only at the next app start, and an outcome decided in the same run is sent as it was, with its evidence (before: always "uncertain"). After a restart the journal rule is unchanged: uncertain or failed, never a reprint.

API and database:
- **Migration 0010:** an email sign-in key stops working 30 days after it was made (before: only when someone signed in again later); removing a registered address, or moving it to another shop, revokes the keys it was given. Private-link keys are unchanged. Email keys made before 0010 are revoked by it (none exist live; the feature is not switched on).
- **`/v1/shop/email/start` gives the same answer when the mail provider fails** (before: an error only for registered addresses, which revealed them). The failure is logged. Not changed: anyone can use up the 3-per-hour cap of a known address and so delay that shopkeeper's email sign-in; the cap protects the provider's small mail quota, and the private link still works.
- **Revoking shop logins is per shop:** `ap_remote.py revoke-link ABC123 --label owner` (the API refuses a revoke without a shop code). Before, the label alone was matched across all shops.
- **Purge deletes only the files of the order asked for** (before, it ran the general cleanup, so its count could include other orders).

Web:
- **Content-Security-Policy header** in `vercel.json` (scripts, workers and styles from the site only; connections to the site and `https://*.supabase.co` for uploads). Checked: the production build served locally with the same headers passes the 6 browser tests plus a run over the shop, order, poster and dashboard pages with zero policy violations. **Not checked:** the live site, where the upload goes to Supabase Storage rather than the local test storage. Send one PDF on the live site after deploying.
- **Trying an upload again reuses the same draft order** instead of creating a new one each time (each new order counted against the 60-per-address limit).

Counts after these changes: 219 Python tests, 58 desktop tests plus 2 real-spooler tests on the virtual printer, 39 web unit tests, 6 browser tests.

## Interface redesign (6 Oct 2026)

The customer pages and the shopkeeper web dashboard were redesigned (`apps/web/src/styles.css`, `ui.tsx`, the pages). No API change; wording that comes from the server is unchanged and the pages still never say "Printed".

- **Home:** the shop code is checked while it is typed and the shop's name appears before the customer goes on; shops used before are one tap.
- **Send a file:** three visible steps (File, Settings, Send); a large file target (drag and drop works on a computer); a real upload progress bar; touch-sized choices that each show what the whole job would cost; the price pinned to the bottom of the screen.
- **Order status:** the order code large ("Say this code at the counter"), a four-step track, an animated state for waiting and for the printer, a green finish; the tab title changes and the phone buzzes once when everything is ready to collect.
- **Shop dashboard:** one line that says whether the shop can receive prints (from when its computer was last seen), refreshed every 10 seconds; the pairing code is looked up by itself at the eighth character; copy, share and print for the customer link; a clear "sign in again" screen when a key has expired. A private link opened in a tab that already shows the page now signs in (before, only a fresh load did).

Checked: type check, build, 39 unit tests, the 6 browser tests, and a scripted walk through every screen above on the production build under the Content-Security-Policy with screenshots reviewed (phone size, and the dashboard at desktop width). **Not checked:** a real phone, Safari, the live site, the email sign-in screens beyond the first one, a screen reader. The upload now uses XMLHttpRequest (needed for the progress bar); against Supabase Storage on the live site this is untested, so the one-PDF check after deploying matters more.

## Customer connection (built)

A customer reaches a shop by scanning the counter QR, opening `/s/<SHOP CODE>`, or typing the short code on the home page (typo-tolerant, remembers the last shops); no account. The site can be added to the home screen and each shop has a printable counter poster. Per-address rate limits exist; see "Rate limits" for what is unverified.

## Findings so far

- V3's bundled `SumatraPDF.exe` is the installer, not the portable program (identical hash). V3 could never have reliably printed through it.
- "Job left the spooler queue" is not evidence of printing: a cancelled job also leaves. Fixed in the rule.
- A killed print process can leave an orphan job stuck in the spooler.
- A nonexistent printer name makes Sumatra hang rather than fail.
- A bug the tests caught: the completion rule failed open when evidence lacked `max_pages_printed`. Fixed (rule v1); v2 now ignores the field.

## Not verified

Physical printing in any form. Duplex and colour. Real-phone behaviour. Cold-start latency. SmartScreen and other antivirus behaviour of the app (a Defender scan of the installer found nothing). The whole chain on a physical printer (it passed on the virtual one). Vercel Hobby terms for commercial use. The scheduled maintenance job: the workflow exists but does nothing until the repository secret is added. Email sign-in against real Supabase Auth. The review fixes of 6 Oct on the live site.

## Blocked on founder

- Physical printer access for the real Phase 1 drills (the Kyocera on this PC is offline).
- Issue a shop link and run the real app through the dashboard (needs the founder at the PC).
- Decision on the code-signing route (see `docs/DESKTOP_DISTRIBUTION.md`).
- Review of `docs/CONTRACTS.md` and `docs/ARCHITECTURE.md`.

## Machine changes made on this PC (clean up when finished)

- A local printer named **AutoPrint-Spike-PDF** and a printer port at `F:\Projects\AutoPrint-V4\spikes\_out\spike_out.pdf`. One orphan spooler job is stuck on it. Remove with `Remove-Printer` and `Remove-PrinterPort`.
- A throwaway PostgreSQL 17 data directory at `.localdb/` (ignored by git), started on port 55432.
- .NET 8 SDK installed with winget.
- A built copy of the app in `apps/desktop/src/AutoPrint.Desktop/bin` (git-ignored). The test launch was stopped and its `AutoPrintV4` data folder deleted.

## Pilot-readiness pass (6 October 2026, evening)

Three parallel work streams, stopped early to save usage budget. Read the "not verified" list before trusting any of it at a shop.

**Windows app, now 4.0.1.** Screens rebuilt (large order code and amount to collect, waiting and expiry times, Printing now, Needs attention with each choice explained, a Finished tab with search by order code, numbered pairing steps, printer and offline banners, Settings with sound toggle, version and log-folder button). Cards update in place; work is off the UI thread. Core fixes: the agent loop no longer dies on a timeout; the heartbeat continues during a long print; downloads time out after 4 minutes; a corrupt journal is set aside; SumatraPDF is never started for a missing printer; stale work files are swept. The uninstaller now stops only its own copy of AutoPrint.exe (before, it would also have stopped V3's). New support switch `AutoPrint.exe --selftest-ui <folder> [live]` renders every screen with fake data (renders in `dist\ui-selftest`). Reject stays one click: the customer never sees a reason.

**Website.** A "Your order" card on the home and shop pages brings a customer back to an order after closing the tab. Password-protected, empty and broken PDFs get their own messages. Status polling pauses when the tab is hidden, resumes on unlock or when the network returns, and survives a rate-limit answer. Requests time out (40 s; stalled upload 60 s). A refresh at the Settings step keeps the upload. Flat single-accent look, motion on transform and opacity only, reduced-motion respected. Main bundle 83.7 to 73.1 KB gzipped; dashboard, poster and QR code load on demand. Rupee amounts are grouped the Indian way.

**API and founder tools.** The connection pool closed every connection after each statement (50 statements: 3209 ms before, 7 ms after, measured locally). Database, storage and pool errors answer 503 `try_again` instead of 500. One undeletable file no longer blocks cleanup. A damaged PDF that made the reader give up is refused cleanly. Migrations 0011 (records when a shop computer comes back after 2 minutes of silence), 0012 (indexes: shop poll 43 ms to 3 ms at 200,000 jobs, local), 0013 (lock order in `report_outcome`, removes a possible deadlock). Founder report rewritten (`ap_report.py CODE`, `--all`, `--days`): success and needs-attention rates, duplicate signs, medians and 90th percentiles per step, busiest hours. New `ap_remote.py` commands: `shops`, `prices`, `shop-on`, `shop-off`, `rename`. Finding: no order, job or event row is ever deleted, so pilot numbers do not vanish; the document's original file name also stays in its row after the file is deleted (not fixed).

**Checked:** 225 Python tests; 90 desktop tests (4 real-printer ones skipped); 71 web unit tests, type check, build; 6 browser tests; the whole chain on this PC with `e2e/run_local_chain.py` (new: local API, scratch database, real app core, real SumatraPDF, virtual printer): PASS, customer saw "completed" 5.6 s after submit, 2 pages out for 2 sent. Before these changes, the customer flow was also run on the live site in Edge (Pixel 7 profile) and WebKit (iPhone 13 profile): upload to Supabase Storage worked under the Content-Security-Policy with no console errors.

**Not verified:** the new Windows screens on a real display with a real paired session (only renders and an in-process run; that run was not repeated after its last fix); animations, sound, taskbar flash, tray messages, sleep and wake; the website's visual changes (the after screenshots were not reviewed), the order card and draft restore in a real browser, screens at 320 px wide past the file step, the changed code in WebKit; the new connection pool on Vercel against the Supabase pooler; the 503 mapping, claim-failure path, cleanup isolation and deadlock fix have no dedicated tests; the report queries at scale. The first browser-suite run after a dependency change can fail once because the Vite dev server reloads the page; a second run passes.

**Not done:** `docs/RUNBOOK.md` and `docs/TEST_THE_WINDOWS_APP.md` do not describe the new tools and screens yet; new browser tests for the web changes; a soak measurement. Known and left: NUL bytes in text inputs still give 500; `claim_next_job` can deadlock with a customer cancel in a rare branch; no statement timeout.

Founder statement (6 Oct): physical printing was tried on a real printer and worked. No results are recorded in the repository; the completion rule stays marked provisional until it is known whether that test went through this app.

## Security and privacy review (6 October 2026, read-only)

A read-only review of the whole system (API, SQL functions, website, Windows app, scripts, workflow; 5 unauthenticated header checks on the live site). No critical or high-severity issue. Fixes for items 1, 3, 4, 5, 7, 9 and the upload limit were handed to the backend and Windows app work on the same day; see the next status section for which landed.

Confirmed (code path traced):
1. MEDIUM. **Queue flood hides real jobs.** The shop poll returned the 60 newest jobs (`0004_agent_and_views.sql:68-69`), submit had no cap and an order can hold 20 files, so three orders from one phone could push older waiting jobs off the shopkeeper's screen.
2. MEDIUM. **Storage can be filled.** The signed upload URL carries no size or type limit; size is only checked at finalize (`apps/api/app/storage.py:120-124`). **Founder action:** in Supabase, set the `print-documents` bucket to a 25 MB limit and `application/pdf` only.
3. MEDIUM (privacy). **Deleted does not remove the file name.** `mark_document_deleted` (`0002_functions.sql:517-519`) kept `original_name` and the SHA-256 forever; order, job and event rows are never removed.
4. MEDIUM-LOW. **Retention depends on someone calling.** Files are deleted only when a shop app polls or the scheduled workflow runs, and `job_document` checked `deleted_at`, not `delete_after`. **Founder action:** add the GitHub secret `AUTOPRINT_MAINTENANCE_TOKEN`.
5. LOW-MEDIUM. **Page-range pricing bypass.** The parser accepted non-ASCII digits and newlines (`apps/api/app/pricing.py:21`); the desktop filter passed them to SumatraPDF (`SumatraEngine.cs:36`), which may then print every page.
6. LOW. **Email sign-in** (not switched on): the 3-per-hour limit per email is not tied to the caller, so a known address can be locked out; registered addresses answer more slowly. Not fixed.
7. LOW. **Rate-limit address hashes may be unsalted in production:** the salt is `signing_key`, which the deploy script never sets (`main.py:230`, `scripts/set_vercel_env.py:67-76`).
8. LOW. **Shop link keys never expire and Sign out is local only** (`0007_shop_logins.sql:48-57`, `ShopDashboard.tsx`). Not fixed.
9. LOW. **Purge matched every order of a shop with that 4-character code** in 30 days (`main.py`, `/v1/internal/purge`).

Suspicions (cannot be proved from the repository):
- Email sign-in takeover if Supabase Auth allows unconfirmed, password or OAuth sign-up (`email_auth.py:44-45`). **Before switching it on:** Confirm email ON, password and other providers OFF.
- A malicious PDF is parsed unsandboxed by the Windows preview and SumatraPDF 3.6.1 on the shop PC. Very unlikely; keep both current.
- Pairing-code phishing: someone who gets a shopkeeper to type a code from the attacker's PC gains a device for that shop. Codes are 40 bits, 15 minutes, and need a shop key.
- The limiter trusts the first `X-Forwarded-For` value; believed overwritten by Vercel, not confirmed.

Found sound: customer isolation (256-bit order secret, hashed, header only); shop isolation in every device and dashboard function; revoked devices and logins refused; maintenance token (192-bit, constant-time, required on every internal route); SumatraPDF started with an argument list and no shell, hash-checked; downloads size- and hash-checked, work files swept, DPAPI for secrets; no HTML injection sinks, no open redirect; live headers (CSP, frame denial, nosniff, no-referrer, HSTS, no-store on `/v1`); no secret in the working tree or in 41 commits.

Could not assess: Supabase dashboard settings (bucket privacy and limits, Auth), Vercel environment values and logs, SumatraPDF's handling of an odd range, dependency advisories (no audit run; NuGet versions float), Windows spool files.

## Review notes from the pilot-kit work (6 October 2026)

- **Duplicate-print path (handed to the Windows app work):** after paper-out or printer-off the watcher gives up (`Evidence.cs:95`) and the job becomes "Needs attention" while the original can still sit in the Windows queue; "Print again" then prints twice when the printer recovers.
- The report's "page opened to ..." timings start when the customer presses Continue after choosing a file (`apps/api/app/report.py:104,108`; the order is created at `ShopPage.tsx:150`), so scanning, page load and file picking are not measured. There is no measure of shopkeeper attention, only waiting time.
- The customer page calls a shop offline after 45 s (`apps/api/app/settings.py:30`); the shop dashboard uses 60 s (`ShopDashboard.tsx:10`).
- "Print a test page" tested only the black-and-white printer (`SettingsWindow.xaml.cs:69`).
- **Cause of the founder's failed job BLS3 (6 Oct, 17:57):** the app's chosen printer was "Microsoft Print to PDF", which opens a Save As window and waits; the job ended `engine_failed_nothing_in_spooler` after 87 s. Every job through the installed app on the founder PC so far went to that virtual printer, so the completion rule is still unconfirmed on a physical printer through this app.
- The permission system of the Claude Code session refused three actions on 6 Oct: applying migrations through `/v1/internal/migrate`, running `e2e/run_live_e2e.py`, and starting a payments agent on a separate branch. The founder runs the first two himself.

## Payments design (6 October 2026, design only, nothing built)

`docs/PAYMENTS_DESIGN.md` was written from a read of FinFlow's source (`F:\Projects\finflow`, read, not run). Headline findings:
- **FinFlow cannot take a customer payment today.** Creating a payment intent only writes a row; it creates no provider order and returns no checkout link.
- **FinFlow is built for the opposite of decision P-1:** one platform Razorpay account, a 10% fee, a ledger split and later payouts to shops. There is no per-shop provider account or onboarding.
- **AutoPrint has the payment record (`ap.payments`) but no eligibility check:** `approve_job` and `claim_next_job` never read the payment, although BUILD_PHASES says the check exists.
- FinFlow's outbound signed event differs from its own document and gives up after 5 tries in about 7.5 minutes; intents never expire. Not deployed, not sandbox-verified. No host was found that is free, needs no card and is always on; the nearest is a UPI-paid server at a reported Rs 360 to 400 a month (unverified).
- The AutoPrint side (13 steps, default OFF per shop) can be built and tested now against a fake FinFlow. The real integration is blocked on FinFlow changes and on 14 founder questions listed in the design, each with a recommendation.

## Verification of the wip branch (7 October 2026)

The branch `wip/2026-10-06-unverified` was re-tested area by area on the founder PC with no other agent running. **Everything below is local only: nothing was merged to `main`, deployed, or applied to the live database.**

| Area | Command | Result |
|---|---|---|
| Python (API and database) | `apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` | First run 268 passed, 1 failed; after the test fix below, `test_resilience.py` 13 passed (the full suite is re-run before the merge, see the next section) |
| Cancel-versus-claim race and lock order (0013, 0014) | `pytest supabase/tests/test_state_machine.py::test_cancel_racing_claim_has_exactly_one_winner supabase/tests/test_lock_order.py`, 5 times | 12 passed each time |
| Web type check, unit tests, build | `npx tsc --noEmit`, `npx vitest run`, `npm run build` in `apps/web` | clean; 72 passed; built, main bundle 73.21 KB gzipped |
| Web browser tests | `E2E_CHANNEL=msedge apps/api/.venv/Scripts/python.exe e2e/run_web_e2e.py` | 17 passed (Edge, Pixel 7 profile) |
| Windows app build and tests | `dotnet build apps/desktop -c Release`; `dotnet test apps/desktop/tests/AutoPrint.Core.Tests --filter "FullyQualifiedName!~LiveE2ETests"` | 0 warnings; 161 passed, 5 skipped |
| Windows app tests with the real spooler | the same with `AP_REAL_PRINTER=AutoPrint-Spike-PDF` and `AP_SUMATRA=...\tools\SumatraPDF.exe` | 166 passed, 0 skipped |
| Windows app in-process run | `AutoPrint.exe --selftest-ui <folder> live` (Release build) | exit 0, 61 PASS, 0 FAIL |
| Whole chain on this PC | `apps/api/.venv/Scripts/python.exe e2e/run_local_chain.py` | PASS: customer saw "printing" 1.0 s and "completed" 5.1 s after submit; 2 pages out for 2 sent |

Findings:
- **The failing cancel-versus-claim race of 6 Oct was connection exhaustion, not migration 0014.** With the database to itself the test passed in the full run and in 5 repeats together with the lock-order tests. 0014 is no longer suspected.
- **The other failure was a bug in the test, now fixed** (`apps/api/tests/test_resilience.py`: the document ids are cast with `%s::uuid[]`). No application code changed.
- Migrations 0014 to 0018 were read in full: each is a complete file, and each replaces one function. Only 0015 changes data (the irreversible blanking of names and checksums of already-deleted documents).
- The desktop core works against the reordered queue of 0017 (the local chain and the in-process run both use it).
- The three small desktop edits made after the agent's last real-spooler run are now covered: the 166 real-spooler tests and the 61-step run were repeated on the final code.

Still not verified on this branch: anything on the live site or live database; a physical printer; WebKit; real phones; the "Test the colour printer" button on a real printer; the items the agents listed as "changed, no dedicated test" (see the handover) unless a later section says otherwise.

## Website: WebKit, small phones and load numbers (7 October 2026, local only)

- **WebKit:** `E2E_ENGINE=webkit apps/api/.venv/Scripts/python.exe e2e/run_web_e2e.py`: 17 of 17 passed (Playwright WebKit, iPhone 13 profile; not a real iPhone).
- **Small phones:** `E2E_TOOL=walk E2E_OUT=<folder>` through the same runner: "no layout findings" at 320, 360 and 412 px over screens 01 to 34, 40 and 45. Six of the combined pictures were looked at (shop page, 300 pages x 100 copies, price and send, waiting, completed, needs attention): nothing cut off, the long file name is shortened with an ellipsis, Rs 3,00,000 fits. Not looked at: the other pictures; the shop dashboard screens 35 to 44 were not captured (they need `E2E_SHOP_KEY`).
- **Finding, fixed: the production build served by `vite preview` showed a blank page.** A `compressedPreview` plugin added on 6 Oct in `apps/web/vite.config.ts` compressed the scripts a second time (the preview server already compresses), so the browser could not read them. It only affected local preview, never the live site (Vercel does not use it). The plugin was removed. Before the fix the perf tool timed out on all 3 measurements.
- `e2e/run_web_e2e.py` now builds and serves the production build when `E2E_TOOL=perf`.
- **Load numbers** (`E2E_TOOL=perf E2E_CHANNEL=msedge ...run_web_e2e.py`, production build with the host's headers, local API; "slow phone" = 400 ms delay, 400 kbit/s, processor 4 times slower). One run; other work was starting on the PC near its end, so treat as approximate:

| | Fast connection | Slow phone |
|---|---|---|
| Home, first view | 80.8 KB downloaded; first paint 456 ms | first paint 1.2 s, first content 2.9 s, usable 3.2 s, longest task 162 ms |
| Shop page, first view | 81.7 KB; first paint 76 ms | first paint 1.2 s, first content 2.8 s, usable 3.4 s, longest task 102 ms |
| File chosen to preview drawn | 235 ms (downloads pdf.js, 121 KB) | **11.9 s** |
| Continue: upload and check (3-page file) | 420 ms | 2.8 s |
| Send to status shown | 110 ms | 1.6 s |
| Layout shift | 0 | 0.0005 (the spinner) |

- **Open:** on the slow profile the preview takes 11.9 s after a file is chosen (pdf.js and its 1.4 MB worker are downloaded then). Whether the customer can press Continue before the preview is drawn was not checked here; handed to the website work of the same day.
- **Changed, see the next section for test results:** the status page asks every 2 s while a job is approved or printing (was 4 s), so the result shows up to 2 s sooner at the counter; a handful of extra calls per order.

## Backend: tests for the review fixes, fewer database round trips (7 October 2026, local only)

Done by a backend sub-agent; its report is folded in here. The lead read the whole diff of `apps/api/app/main.py` and migration 0019 afterwards; the lead's own full-suite run is recorded in the closing section of this day. **Nothing is deployed and 0019 is applied nowhere but test databases.**

**Tests for changes that had none** (`apps/api/tests/test_review_fixes.py`, 22 tests, written by the lead, passed on their first run with no application change): page range refuses non-ASCII digits, tabs and line breaks and is stored in one normal form (`1,1,1` is priced and stored as `1`); purge takes one order among several with the same code (most recent, or `--which N`), and bad `which` values are refused; the limiter is salted from the Supabase secret key or the maintenance token when no signing key is set, and the stored bucket differs per secret; 120 file registrations per address per hour, the 121st answers 429, other addresses unaffected; `GET /v1/internal/status` (401 without the token, lists applied and pending, applies nothing) and the `status` and `migrate` commands of `ap_remote.py` against a scratch database. No application bug was found.

**Round trips on the customer path** (each one is a trip to the database pooler on the live site):

| Route | Before | After |
|---|---|---|
| new order | 3 | 1 |
| register a file (upload intent) | 3 | 1 |
| quote | 5 | 2 (pricing runs in Python between the read and the write) |
| submit | 3 | 1 with migration 0019, 2 without |

- How: the limiter, the secret check and the work are one SQL statement (a `CASE`, evaluated in order), in `main.py` (`in_one_trip`, `limit_bucket`). Each route keeps the old step-by-step path and uses it when the combined statement is refused as a whole (for example a broken limiter), so "a broken limiter never stops a customer" still holds.
- **Migration 0019** (`0019_submit_answers_with_payment.sql`): `ap.submit_order` is the 0018 text plus the payment's mode, status and amount in its "ok" answers. Touches no data. The API works with or without it (a test puts the 0018 function back and submit still answers correctly in 2 trips), so the order "site first, then database" holds.
- Counted by wrapping the database connection in `apps/api/tests/test_round_trips.py` (10 tests, pins the counts so they cannot grow back; also checks the order of refusals, that a wrong secret still gets 404 before any other answer, that a refused limit creates nothing, idempotent submit, 8 customers at once without deadlock).
- Sub-agent's result: `pytest -q -p no:cacheprovider` 301 passed. `contracts/openapi.json` unchanged after `scripts/export_openapi.py`; the TypeScript client needs no regeneration.

**Behaviour differences to know before deploying (not defects, but new):**
1. A lost connection, deadlock or statement timeout inside a combined statement answers 503 "try again". Before, a failure in the limiter step alone was skipped.
2. The limiter's counter row stays locked for the whole statement (a few milliseconds), so requests sharing a counter (one shop's new orders, one address's uploads) queue behind each other. Lock order is the same everywhere; the concurrency test passes; **not load-tested** (`e2e/load_test.py` was not re-run).
3. The quote reads the price list and the page counts at one instant instead of in two statements; `create_quote` re-checks both.
4. The quote statement uses `WITH ... AS MATERIALIZED` (PostgreSQL 12 or newer). **The live PostgreSQL version was not checked**; on an older server quote would fall back to the old path and log "combined statement failed".
5. The limit tests can fail if a limiter window boundary (10 minutes or 1 hour) falls inside a test, as the older limiter test already could.

**Not measured:** latency. Only statement counts; the gain on the live pooler is inferred.

**Finalize (not changed), sub-agent's findings:** the server must download every byte of an upload to compute the SHA-256 the shop app later checks and to validate the PDF, so the download cannot be avoided; the read is already bounded by the declared size. Proposals not done: (a) `SupabaseStorage.read` briefly holds about three copies of the file (about 75 MB for 25 MiB), could be one, untestable without the live store; (b) finalize makes 3 database trips and could make 2 the same way, no migration needed.

## Website: verified after the day's edits; preview no longer holds the customer up (7 October 2026, local only)

Done by a website sub-agent; its report is folded in here. The lead did not repeat its runs. **Not deployed.**

**Verified by the sub-agent on the final code, once each:** `npx tsc --noEmit` clean; `npx vitest run` 73 passed; `npm run build` passed; browser suite 17 of 17 in Edge (Pixel 7 profile) and 17 of 17 in WebKit (iPhone 13 profile); the walk at 320, 360 and 412 px: "no layout findings" over 42 screens, now including the shop dashboard (the runner makes a throwaway dashboard key in the scratch database for the walk). All 41 pictures of the first walk were looked at; after the fixes, the 8 affected ones.

**Changes:**
- **The preview no longer delays Continue.** Before: Continue was never disabled, but pressing it ran a file check that waited for the same pdf.js download as the preview, so "Checking your file" could sit for about 12 s on a slow phone. Now Continue waits at most 3 s for that check and then uploads (the server checks every file anyway); if the preview already opened the file its result is reused.
- **pdf.js and its worker are fetched in the background on the shop page**, when the browser is idle after the first screen is usable (with data-saver on: only when the file button is touched). First-view bytes are unchanged (about 82 KB). **Cost to know about: every visitor to a shop page now downloads about 530 KB more (gzip) in the background even if they never choose a file.** The home page fetches nothing extra.
- The status page asks every 2 s while a job is approved or printing (lead's edit, unit-tested).
- The shop dashboard calls a computer offline after 45 s, the same as the customer page (was 60 s).
- Visual fixes: an error message below the fold at 320 x 568, or behind the pinned price bar, is now scrolled into view; the settings no longer jump about 40 px while a page range is being typed; "needs attention" is amber throughout and "failed" red throughout (each had a red headline with an amber icon); line spacing of the "Print at" row on the home page.
- Tools: the perf tool reports first-view bytes separately from the background fetch and has cases for "file chosen after 6 s / 15 s" and "Continue pressed at once"; the walk has a "send failed" screen.

**Load numbers after the changes** (production build under `vite preview`, Edge, 360 px, single runs; slow = 400 ms delay, 400 kbit/s, processor 4 times slower):

| | Fast | Slow |
|---|---|---|
| First view downloaded | home 81.1 KB, shop 81.9 KB | |
| Usable | | home 3.0 to 3.1 s; shop 3.7 to 4.1 s (3.4 to 3.9 s before; the sub-agent reads the spread as noise, not proven) |
| Preview drawn, file chosen at once | about 250 ms | 11.0 to 11.4 s (11.9 s before) |
| Preview drawn, file chosen 6 s after the screen | | 5.1 to 5.6 s |
| Preview drawn, file chosen 15 s after the screen | | 1.0 s |
| Upload and check after Continue | about 300 ms | 2.3 s; 5.6 s when Continue is pressed without waiting for the preview |
| Status shown after Send | 135 ms | 1.5 s |
| Layout shift | 0 | 0.0003 to 0.0005 (spinner moves a pixel as the percentage text changes width) |

Correction to the earlier table of this day: choosing a file always cost about 530 KB (pdf.js 121 KB plus its worker 409 KB, gzip), not 121 KB; the tool could not see the worker's own download.

**Left open:**
- A slow link cannot move 530 KB in under about 11 s, so a customer who picks a file within a second or two of opening the page still waits for the preview (but can continue). Shrinking the worker (modern pdf.js build, or a lighter page counter) was not attempted.
- pdf.js starting in the background is one task of 160 to 270 ms on the slow profile; a tap in that window is answered that much later.
- At 320 px with a price like Rs 3,00,000 the word "About" wraps above the amount (readable).
- The dashboard's 45 s is a copy of a server setting, and it compares the server's last-seen time with the browser's clock, so a wrong clock gives a wrong answer. The proper fix is an `online` field per computer from `/v1/shop/devices` (needs the API and the contract). Not done.

**Not verified:** real phones; the live site; whether Vercel sends the `.mjs` worker compressed and with cache headers that let the background fetch be reused (check with `curl -sI -H "Accept-Encoding: br, gzip" https://autoprint-v4.vercel.app/assets/pdf.worker.min-<hash>.mjs` after deploying); the case where a locked or broken PDF is uploaded because the 3 s cap ran out and the server then refuses it (no test exercises it); the data-saver branch; the background fetch and the 3 s cap in WebKit beyond the 17 functional tests; dashboard screens at 320 px; the 45 s threshold against a real shop computer.

## Windows app 4.0.3: screens looked at, soak measured, a never-ending reminder fixed (7 October 2026, local only)

Done by a Windows app sub-agent; its report is folded in here. The lead did not repeat its runs; the lead bumped the version and built the installer. Only the virtual printer AutoPrint-Spike-PDF was used. **Not installed anywhere; nothing tried on a real printer or by a person on a real screen.**

**Verified by the sub-agent after its last source edit:** `dotnet build apps/desktop -c Release` 0 warnings; `dotnet test ... --filter "FullyQualifiedName!~LiveE2ETests"` 171 passed, 6 skipped; the same with `AP_REAL_PRINTER=AutoPrint-Spike-PDF` and `AP_SUMATRA` set: 177 passed, 0 skipped; `AutoPrint.exe --selftest-ui <folder> live` exit 0, 72 PASS, 0 FAIL; `e2e/run_local_chain.py` PASS (job visible 2.19 s, completed 5.6 s, 2 pages out), run with the backend changes of this day already in the working tree, so the lead did not run it again.

**Installer:** `dist\AutoPrintSetup-4.0.3.exe`, 59.0 MB, SHA-256 `3943fc0f623fa91ffc90f6f63fb72373467bf995710da59c112799625a966d68`, built by the lead with `apps\desktop\installeruild.ps1 -Version 4.0.3` after changing the version from 4.0.2 in six files. **The tests were not re-run after the version change** (a version string only; the publish compiled). Not signed, not installed, not scanned.

**Defect found and fixed: the reminder sound could repeat forever.** When the PC lost its connection the app kept showing the last queue it had, and chimed every 2 minutes for as long as the PC stayed on (for example all night with the router off), about requests that had long expired. Now: no sound while offline; requests past their approval time (server clock) are not counted; one reminder when the connection is back and something still waits. Test: 8 hours offline give no reminder; one unanswered request gives 29 reminders, all inside its hour.

**Other changes:**
- Opening the window from the tray, or bringing it to the front, asks the server at once if the last answer is older than 3 s (it did not before). It replaces the next regular poll, so the steady rate of one call per 10 s is unchanged; 20 calls make one poll (tested).
- The moving progress line of a printing job rests when nobody can see it (window in the tray, minimised, or the Finished tab in front).
- "Test the colour printer": the logic moved to `TestPrint` (in `TestPage.cs`) with tests: it can only go to the printer chosen in the colour box, a double click sends one page (two extra guards), the file is always deleted, every failure has plain words.
- A banner's icon sat about 7 px above its text; fixed.

**Soak** (`--selftest-ui <folder> soak:300`, 8 logical processors, per cent of one core):

| State, 300 s each | CPU | Private memory |
|---|---|---|
| Quiet queue | 0.2 to 0.8% (0.8% includes start-up) | 89 to 81 MB, falling |
| One job printing, window in view | 8 to 11% (other work was running on the PC) | steady |
| One job printing, window minimised | 0.18% | steady |

Idle cost is close to zero and memory does not grow. The one real cost is the moving line while a job prints. Not measured on a slow shop PC. Not done: capping that animation at 30 frames a second (about half the cost), because nobody could judge on a real screen whether it still looks smooth.

**Screens:** all 74 pictures of the build before these changes were looked at (26 scenes at 100%, 150% and the smallest window). The 26 scenes were **not** rendered again on the final build; the banner fix was seen only in the live run's own pictures. Left open: the Settings window (807 px tall) will always scroll on a 1366 x 768 laptop, and with the no-paper warning the last line of the disconnect text is cut until scrolled; at 640 x 480 two long banners overflow the banner area; "Colour" is not highlighted in the preview header as it is on the card; the colour test page has only black text, so it shows that the colour printer answers, not that colour works.

**Read but not run for real:** the taskbar flash (logic reads correct; while Preview or Settings is the active window, a new request flashes the taskbar button until that window is closed); the wake-up on the real "window activated" path; the sound.

**Open decisions for the founder (nothing changed):**
1. The reminder chimes every 2 minutes for up to the hour a request can wait (up to 29 times per request). Too many?
2. The 10 s poll. The remaining wait is 0 to 10 s for a request to appear when the shopkeeper is not touching the app. A shop open 12 hours makes about 4,300 calls a day at 10 s; 5 s doubles that and would bring the measured 90th percentile from about 9 s to about 5 s. A middle way: every 4 to 5 s for a few minutes after something happened, 10 s or slower when the shop is quiet (a small change in `AgentService.NextDelay`).

A V3 `F:\AutoPrint\AutoPrint.exe` was running on the PC throughout and was left alone.

## Deployed; Windows app 4.0.4 (7 October 2026, afternoon)

- **Deployed (founder decision G-1):** `wip/2026-10-06-unverified` was merged to `main` (merge commit `0603216`) and pushed. Evidence that the new code is live: `GET https://autoprint-v4.vercel.app/v1/internal/status` without a token answered 404 before the push and stopped answering 404 a few minutes after it (the waiting loop ended, which it does only on 401; that route exists only in the new code). **Nothing else was checked on the live site.**
- **NOT done, and not possible from the Claude session:** `scripts/ap_remote.py status` was refused by the session's permission system (it reads the live system with the maintenance token), so `migrate` and `e2e/run_live_e2e.py` were not attempted. **Migrations up to 0019 are therefore not known to be applied live, and the live site has not been tried end to end with the new code.** The new API is written to work with the older database (tested locally for 0019 only; 0014 to 0018 replace functions the API calls the same way). The founder runs the three commands in the handover.
- **Windows app 4.0.4** (decision G-3 and the colour test): the reminder comes three times 2 minutes apart, then every 10 minutes (test: minutes 2, 4, 6, 16, 26, 36, 46, 56 for one unanswered request); the colour test page has a red, a green and a blue square and its result line asks to check them. Verified once each on the final code: `dotnet build apps/desktop -c Release` 0 warnings; `dotnet test ... --filter "FullyQualifiedName!~LiveE2ETests"` with the virtual printer variables set: 177 passed, 0 skipped; `AutoPrint.exe --selftest-ui <folder> live`: exit 0, 72 PASS, 0 FAIL. Installer `dist\AutoPrintSetup-4.0.4.exe`, 59.0 MB, SHA-256 `f621c70acbb61c69d8b7f2ed6fa77f0b93e07b4a47764233610f2ea50ae1e649`. Not installed, not signed, not scanned; the coloured squares were not looked at on paper or on a screen (the page's content is checked by a test, and a colour test page went through the real print program to the virtual printer in the test run).
- `dist\AutoPrintSetup-4.0.3.exe` is superseded; do not hand it out.
- Decisions taken by the model under the founder's G-2 are G-3 to G-8 in `docs/DECISIONS.md`, each with its reason. Payments were deliberately not started (G-7).

## Live database updated (7 October 2026, run by the founder)

Output pasted by the founder into the session, not run by the model:
- `ap_remote.py status` before: site "live (HTTP 200)", database "ready (HTTP 200)", 9 applied (0001 to 0009), 10 pending (0010 to 0019).
- `ap_remote.py migrate`: "Applied now: 10", 0010 to 0019 in order, "The database now has 19 updates (latest: 0019_submit_answers_with_payment)".
- `ap_remote.py status` after: 19 applied, 0010 to 0019 all stamped 2026-10-07 04:05 (UTC), "Nothing pending: the database matches the code that is live."

This is also the first live run of the `status` and `migrate` commands, and it shows the new API ran against the 0009 database for a while without the site or its database check going down. **Still not checked live:** an order from start to finish on the new code and database (`e2e/run_live_e2e.py` and one PDF from a real phone), and the backfill of 0015 (that already-deleted documents now read "deleted file").

## Whole chain on the live site after the deploy: PASS (7 October 2026, run by the founder)

`e2e/run_live_e2e.py`, output pasted by the founder: verdict PASS on the new code with all 19 migrations. Order UVW3 on TST001, 2 pages sent, 2 pages in the virtual printer's file, outcome `rule_v2_satisfied`, device disconnected afterwards.
- Customer side: new order to submitted 2.1 s; "approved" 1.9 s, "printing" 2.5 s and "completed" 11.2 s after submit.
- Shop side: paired 0.67 s; job visible 5.18 s; approved 5.29 s; claimed 5.90 s; downloading 6.06 s; printing 6.65 s to 12.74 s; reporting 14.27 s; finished 14.69 s.
- "shop computer connected after 15.3 s" at the start (includes building and starting the test program; possibly a cold start of the host; not separated).

**Slower than the run of 5 October** (completed 5.9 s after submit then, 11.2 s now). The difference is in the printing stage, about 6 s here against about 2 s in the local run of the same day. Cause not investigated: one run, on the founder's network, with the virtual printer. Compare again on the real printer before reading anything into it.

Still not checked: a real phone on the live site, the installed 4.0.4 app, any physical printer.

## Founder feedback build: shop settings, several files per order, search, installer link (7 October 2026, evening, local only)

Branch `wip/2026-10-07-shop-settings-multi-file`. **Nothing here is deployed, migration 0020 is not applied live, and Windows app 4.0.5 is not installed anywhere.** Decisions: H-1 to H-6 and G-9 to G-11 in `docs/DECISIONS.md`. Built by the main session (database, API) and three sub-agents working at the same time (customer page, dashboard, Windows app); their reports are folded in below.

### What was built
- **Migration `0020_shop_settings.sql`:** `ap.shops.color_enabled` (default true); `ap.shop_settings` and `ap.shop_settings_update` (shop key; a changed price list is a new version, the old one is retired); `ap.agent_poll` gives each job `order_files` and `order_total_paise`. Safe to run twice (`IF NOT EXISTS`, `CREATE OR REPLACE`).
- **API:** `GET` and `POST /v1/shop/settings` (30 saves per 10 minutes per address); `ShopPublic.color_available`; a colour item in a quote is refused with `color_not_available` (409) when the shop has colour off. The API also runs on a database without 0020: colour reads as available, jobs default to one file, and only the dashboard's settings panel fails to load.
- **Customer page:** several PDFs in one order (at most 20), one card per file with its own colour, sides, copies and pages, "Use these settings for all files", "Add another file", one quote and one total. A shop with colour off shows "This shop prints in black & white only." The draft kept across a refresh now holds a list of files and still reads the old one-file shape.
- **Dashboard:** panel "Prices and shop details" (name, colour on or off, one price per printed side for each of four kinds plus optional bulk prices) and "Download AutoPrint for Windows" in "Connect a computer", with the SmartScreen hint. New files `apps/web/src/rates.ts`, `shop-settings.css`.
- **Windows app 4.0.5:** one search box in the tab row for both tabs (on Requests it filters the cards; Ctrl+F focuses it); a card of an order with several files says "One of N files in this order" and "Order total"; `build.ps1` also writes `dist\AutoPrintSetup.exe`. Installer `dist\AutoPrintSetup-4.0.5.exe`, 61,895,761 bytes, SHA-256 `52a9bc6ac062414c42490b7092b2f5305146a0c2d01f87f26db36cf5d71285dc` (reported by the sub-agent that built it; `dist\AutoPrintSetup.exe` is the same bytes).

### What was checked, and how
- **Python, whole suite once:** `apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider`: 302 passed, 3 failed. The 3 were expectations about the old shape (shop lookup without `color_available`, the job field list, and a test that applies the newest migrations twice, which is why 0020 was made re-runnable). After the fixes those files and the new `test_shop_settings.py` were run again: 34 passed, 1 failed (two jobs made in one transaction have no fixed order in the list; the test now sorts), then the 4 settings tests alone: 4 passed. The whole suite was not run a second time.
- **Web:** `npx tsc --noEmit` clean, `npx vitest run` 83 passed in 7 files, `npm run build` built (sub-agent reports).
- **Browser tests** (`e2e/run_web_e2e.py`, dev server): 17 passed, 1 failed on the second run, including the new "two files with different settings are sent as one order with one total". The failing one is the first test of the run ("a student sends a PDF…": "3 pages" not visible within 5 s, the page still says "Uploading…"). **It fails the same way on unchanged `main`** (checked by stashing this work and running the rig: 16 passed, 1 failed, same test), so it is a cold-start timing fault of the rig that was there before, not caused by this work. Not fixed. On the first run, made while the installer was being built, "an order that is gone says so on its own page" also failed once and passed afterwards.
- **Screens looked at** (`E2E_TOOL=walk`, "no layout findings"): the dashboard with the new panel and the download button at 1280 and 360 px, and the one-file Settings step at 360 px.
- **Windows app:** `dotnet test apps/desktop/tests/AutoPrint.Core.Tests`: 172 passed, 7 skipped (contract test included). `AutoPrint.exe --selftest-ui`: exit 0; the sub-agent looked at the pictures of a search on Requests with a three-file order, a search with no match, and the Finished search at 640 x 480.

### Not verified
- Anything on the live site or the live database. The settings panel was never saved against a running server by a person; only the API tests did it.
- The several-files Settings step was not looked at as a picture (two cards, the accordion, the row with "Use these settings for all files" and "Remove" on a 320 px phone, the "Add another file" control next to the price bar). A real phone's file picker with several files.
- The `color_not_available` answer on a page that was open before the shop switched colour off: built, no test.
- Windows app 4.0.5 on a real screen, with a real several-file order, against a database with 0020, installed over 4.0.4; no Defender scan of the new installer; `live` and `soak` self-test modes not re-run.
- The download button: no GitHub release exists yet, so the link answers "not found" until the founder publishes one (`docs/RUNBOOK.md` section 9).

### Known and left open
- A file the customer removes still counts towards the 20 files of an order (there is no delete-document route), and stays stored until the normal one-hour cleanup of unsent files.
- The files of one order appear on the shop computer in no fixed order (same creation time; ordered by id).
- A search left typed in the Windows app hides new requests that do not match; the tab count and the sound still announce them.
- Dashboard: unsaved price edits are lost without a warning when the page is left; a failed load says "Could not load your prices" whatever the cause.
- The first browser test of a rig run fails on a cold start (see above).
- Colour on or off is not offered in the Windows app's printer choice (G-9).

## Deployed: the founder feedback build (7 October 2026, night)

On the founder word "deploy": `wip/2026-10-07-shop-settings-multi-file` merged into `main` (merge commit `15f13f5`) and pushed. **Seen live:** `GET https://autoprint-v4.vercel.app/v1/shops/TST001` answered with the new `color_available: true` about a minute after the push, so the new API is serving, and it runs on the database without migration 0020 as designed. **Not checked live: anything else** (the customer page with several files, the dashboard panel, which cannot load until 0020 is applied, and the download button, which has no release behind it yet). Migration 0020 is NOT applied: only the founder can run `ap_remote.py migrate`.

## Live database at 0020 (7 October 2026, run by the founder)

The founder ran `ap_remote.py migrate` and pasted the output: "Applied now: 1, 0020_shop_settings", then `status`: 20 updates applied, 0020 at 2026-10-07 08:57 (UTC), "Nothing pending: the database matches the code that is live." Taken from his pasted output; the model session cannot run these. Still not checked live: the dashboard price panel, a several-file order, the download button (no release yet).

## Windows app 4.0.6: one card per order (7 October 2026, night, local only)

Founder request H-7. Only `MainWindow.xaml.cs` (new `OrderCard`, `FileRow`, grouping in `Render`) and one self-test scene changed; the server and the website are untouched. Two or more waiting files of one order (same order code, `order_files` above 1) are one card with "Reject all", "View files"/"Hide files" and "Approve and print all"; the opened list gives each file its own Reject, Preview and Approve. "All" sends one answer per file through the same guarded path as a single answer (a second click cannot send twice). Jobs that are printing, approved or need attention keep their own cards.

- **Checked:** `dotnet build` clean; `dotnet test apps/desktop/tests/AutoPrint.Core.Tests`: 172 passed, 7 skipped; `AutoPrint.exe --selftest-ui` exit 0, pictures 29 (closed card), 30 (files shown, at 906 px and at the smallest window) looked at by the model.
- **Installer:** `dist\AutoPrintSetup-4.0.6.exe`, 59.0 MB, SHA-256 `0f762c694ab6aac9deabf76416f4c8ee3ad5ef28c0b2b92601d1e95db8fd053f`; `dist\AutoPrintSetup.exe` is the same bytes (hash compared). 4.0.5 was never installed or released by the model; if the founder already published a 4.0.5 release, publish 4.0.6 as a new one.
- **Not verified:** no button on the new card was pressed against a server (no automatic test covers the card; it is view code); a real several-file order; "Reject all" has no confirmation question, like the single Reject; the `live` and `soak` self-test modes were not re-run; no install, no Defender scan.
- **Windows versions (H-8):** Windows 10 version 1903 or later and Windows 11, 64-bit. Not Windows 7, 8 or any 32-bit Windows. Read from `AutoPrint.iss` and the project file; not tried on any PC but this one (Windows 11).

## Files are deleted when their job is done: migration 0021 (7 October 2026, night, local only)

Founder decision H-9 (he saw printed PDFs still in Supabase Storage). That was the software working as decided on 5 October (O-5: 24 hours after the order ends), not a fault; the rule is now changed. Branch `wip/2026-10-07-delete-when-done`. **Not deployed, not applied live.**

- **Built:** `supabase/migrations/0021_delete_files_when_done.sql`: `ap.refresh_retention` now sets each file's deadline from its own job (rules in G-14 and `docs/RUNBOOK.md` section 5); a trigger on `ap.jobs` applies it the moment a job reaches a final state or is sent to print again, also while other files of the order still wait; the last statement applies the rule to files already stored, so the first cleanup after `migrate` removes the PDFs of finished orders. No API, website or Windows app change.
- **Checked:** whole Python suite once: `apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider`: 306 passed. New test `test_each_file_is_deleted_when_its_own_job_is_done_and_kept_while_it_can_still_print` (rejected: due at once while the order is open; failed: 24 hours; print again: kept; waiting files untouched) and the changed `test_retention_windows_follow_the_decision`.
- **A stall that was looked into:** that whole-suite run took 72 minutes instead of about 4, and a first re-run of `supabase/tests` showed one 221 s wait in a test's set-up (opening a database connection). Two more runs (`test_state_machine.py` with `test_transition_matrix.py`: 54 passed in 13 s; all of `supabase/tests`: 98 passed in 24 s) had no wait, so it did not repeat. Cause not found; the laptop or the local PostgreSQL (stopped once before for low memory) is suspected, not the migration. **Open risk:** if the trigger made statements wait for each other it would show as slow answers on the live site; watch `e2e/run_live_e2e.py` timings after applying.
- **Not verified:** anything live. That a file really leaves Supabase Storage within a minute or two of printing needs the founder to look at the bucket after a test print. The scheduled cleanup workflow still fails until the GitHub secret `AUTOPRINT_MAINTENANCE_TOKEN` is added, so today files are removed only while a shop computer is on and polling.
- **Left open:** files of failed prints stay 24 hours (G-14). Rows in the database (order, job, events; no file content, and the file name is forgotten on deletion by 0015) are kept as before.

## Online payments and print mode: local build (7 October 2026, night; NOT deployed, NOT applied live)

Founder decisions H-10 to H-12; the model's choices are G-16 to G-26 in `docs/DECISIONS.md`. Branch `wip/2026-10-07-payments`, **local only, never pushed**: the live site and live database are being looked at by the university's authorities and must not change (H-11). Before this, migration 0021 was merged to `main` and pushed (merge commit `d61fd75`, founder said "deploy"); it changes no website code. **0021 is not applied live until the founder runs `migrate`.**

**No real money can move with this build.** FinFlow cannot take a payment today (`docs/PAYMENTS_DESIGN.md` section 3.1). What is built is the whole AutoPrint side, tested against a pretend payment service that behaves the way the design says FinFlow must.

### Database: migrations 0022 and 0023 (written by the lead)
- **Built:** `0022_payment_states.sql` adds the job state `awaiting_payment` (its own file: PostgreSQL does not let a new enumeration value be used in the transaction that adds it). `0023_online_payments.sql`: shop settings (`online_payments`, `print_mode`, `finflow_merchant_id`; all shops start OFF), the mode copied onto the order when it is sent, tables `ap.payment_attempts`, `ap.payment_events`, `ap.refunds`, the print gate (`ap.print_gate_open`) in approve, claim and "print again", the payment functions (`payment_start`, `payment_attach`, `payment_captured`, `payment_failed`), refunds (`request_refund` from a trigger on the job's state, `refunds_to_send`, `refund_sent`, `refund_result`), three new timers in `ap.sweep`, and the customer's and the shop computer's views. The rules are written at the top of 0023.
- **Checked:** `apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider test_payments.py test_transition_matrix.py test_state_machine.py` in `supabase\tests`: **79 passed in 14 s**. New file `supabase/tests/test_payments.py` (22 tests: OFF unchanged, unpaid is hidden and unprintable, a forced-approved unpaid job is still never claimed, pay twice continues one attempt, told twice authorises once, a confirmation with the wrong amount, shop, order or currency changes nothing, an unknown reference is asked for again, failed then retry, a second payment is sent back, not paid in time then late money goes back, AUTO refuses while the shop computer is off, AUTO prints without approval, AUTO lapses to approval after 15 minutes, refund per file, all files refunded marks the payment refunded, a refund that cannot be sent ends as failed, cancel before and after paying, unapproved paid request refunded, failed job refunded after an hour and then unprintable, needs-attention refunded only by a person, the shopkeeper's settings rules). The transition matrix test has a scenario for each of the 5 new legal moves.
- **Not verified:** speed. `ap.claim_next_job` and the shop poll each gained small look-ups per job (payment row by its unique order index, refund by job); not measured.
- **Left open:** payment states are not in `ap.allowed_transitions` (the functions enforce them; the table still covers order, job and attempt only). The server does not know whether a printer is ready, only whether the shop computer is on. A whole-payment refund (late or double payment) is not shown to the shop.

### Website (sub-agent, `apps/web` only; folded in from its report)
- **Built:** `api.ts`: `payOrder`, `refreshPayment`, `leaveForPayment` (only an http or https address is followed). `OrderPage.tsx`: a pay card above the files ("Pay Rs X", minutes left; "Confirming your payment. Do not pay again." for 60 s after coming back, asking the server at 0, 30, 60 s; "Payment did not go through. Try again."; "Payment was not completed in time. Start a new order."), a quiet "Paid online" mark, refund lines for the order and per file. "Say this code at the counter" is hidden until the order is paid. `ShopPage.tsx`: "pay online after sending" for an online shop. `ShopDashboard.tsx`: "Online payments" (disabled with "Not set up yet. Ask AutoPrint to link your payment account." until an account is linked) and "Print mode" in the settings panel. `ui.tsx`: `Segmented` can be disabled. The order page route is `/o/:orderId`; the payment page returns to it with `?from=payment`, which is removed from the address once read.
- **Checked (by the sub-agent, once each, in `apps\web`):** `npx vitest run`: 98 passed in 8 files; `npm run typecheck`: clean; `npm run build`: succeeded.
- **Changed by the lead afterwards:** one line in `OrderPage.tsx` so a customer who cancelled before paying is not told "not completed in time" (re-checked with the final run recorded below).
- **Not verified:** nothing was seen on a real phone; the real redirect and return against a real payment page; `ShopPage` has no unit test; whether the site's Content-Security-Policy in `vercel.json` affects leaving for the payment page was not checked on a deployed site.
- **Left open:** the order is fetched every 4 s while the customer has not paid (up to 15 minutes). The send button still says "Send to shop" for an online shop.

### Windows app 4.0.7 (sub-agent, `apps/desktop` only; folded in from its report)
- **Built:**
  - Wire models: job state `awaiting_payment` (dropped in `ShopApi.PollAsync`, so no list, count, sound or print loop ever sees one), `PaymentStatus`, `RefundStatus`, two optional fields on each job.
  - Paid mark: heading "PAID ONLINE", the amount, "Nothing to collect" on single cards, order cards, printing, approved and needs-attention cards; "Paid online" on finished rows.
  - Rejecting a paid file, a paid file row or "Reject all": the buttons are replaced by "This will refund Rs X to the customer." with "No, go back" and "Yes, reject and refund". In the preview window Reject needs a second click. Unpaid requests reject as before.
  - Refund notes on finished rows ("Refund in progress", "Refunded", "Refund failed. Settle with the customer at the counter.").
  - A failed paid job with no refund yet shows "The payment is held for one hour. Print again before then, or it is refunded to the customer." and a "Print again" button on its Finished row.
  - Needs-attention captions say what happens to the money on a paid job.
  - **No claim without a printer (design gap AP-9):** `PrintOrchestrator.CannotClaim()`; the app does not ask the server for a job while no printer is chosen, a chosen printer is not installed, or Windows cannot answer. Both the black-and-white and the colour destination must be usable (the app cannot know which job the server hands out). The after-claim `printer_not_found` check stays as a backstop. Journal-before-print and never-reprint are untouched.
  - **A test copy that cannot touch the installed one** (`AutoPrint.Core/LocalRun.cs`): environment variables `AUTOPRINT_DATA_DIR` (its own folder for settings, connection, journal, log) and `AUTOPRINT_API_URL` (the server; only honoured together with the folder). Own single-instance name, never writes the Windows start-up entry, refuses a folder at or under `%LOCALAPPDATA%\AutoPrintV4` or `%LOCALAPPDATA%\AutoPrint`, shows "Test copy, server ..." under the shop name. If either variable is set but unusable the app shows a message and does not start.
  - Version 4.0.7 in the project file, `App.Version`, `app.manifest`, `installer/build.ps1` and `AutoPrint.iss`. **Found broken and fixed:** `App.Version` (sent as `X-Agent-Version` and shown in Settings) still said 4.0.4 in the 4.0.6 release; the manifest and `AutoPrint.iss` default were at 4.0.4 too.
- **Checked (by the sub-agent):** `dotnet test tests/AutoPrint.Core.Tests`: **216 passed, 0 failed, 7 skipped** (the skipped ones are `RealPrinterTests` and `LiveE2ETests`, which need their environment variables). `dotnet build src/AutoPrint.Desktop/AutoPrint.Desktop.csproj -c Debug`: 0 errors, 0 warnings. `AutoPrint.exe --selftest-ui <scratch folder>`: exit 0 (off-screen pictures with made-up data, no network, no printer); scenes 31, 32, 34 to 38 were looked at: readable, nothing overlaps, but in scene 34 at the minimum window width the file-name column is squeezed and the file-row buttons run off the bottom of the picture.
- **Not verified:** no window was seen live and no button was clicked; no server (the 409 on approve or retry, auto-approved jobs arriving, the 15-minute fall back were never run end to end); no real printer (`CannotClaim` against real Windows was not run); the test-copy start-up was never launched; no installer was built for 4.0.7.
- **Left open:** unpaid failed jobs still have no "Print again" in the app (it was only ever on needs-attention cards, although G-14 assumes it; the server allows it). An auto-approved paid job waiting for a printer makes no sound for 15 minutes; only the banner and the card say so. A missing colour printer pauses black-and-white printing too. An unknown `payment_status` or `refund_status` value makes the whole poll fail as "no connection", as for every other enumeration today. The 409 text is the app's own sentence, not the server's.

### API and the pretend payment service (sub-agent, `apps/api` and `scripts/ap_remote.py`; folded in from its report)
- **Built:**
  - `apps/api/app/finflow.py`: one interface (`create_intent`, `get_intent`, `void_intent`, `create_refund`), signature check (HMAC-SHA256 of the raw body, constant time), and three backends: `OffFinFlow` (default; every call refuses), `FakeFinFlow` (in memory, for development and tests, emits messages in FinFlow's shape and signs them), `HttpFinFlow` (**written to the design, never run against FinFlow**; it reads answers in snake_case and camelCase because of gap FF-6).
  - Settings `AUTOPRINT_V4_FINFLOW_BACKEND` (`off`, `fake`, `http`), `_FINFLOW_URL`, `_FINFLOW_SERVICE_KEY`, `_FINFLOW_WEBHOOK_SECRET`, `_FINFLOW_ENVIRONMENT`. `fake` is refused when the environment is production; `http` needs a URL, a key and a secret of 32 characters or more.
  - `POST /v1/orders/{id}/pay` and `POST /v1/orders/{id}/payment/refresh` (each one database round trip for limiter, secret and work). `POST /v1/webhooks/finflow` exists only when a backend is configured: 401 for a wrong or missing signature, 400 for an event id that differs between header and body or a time outside 24 hours back and 5 minutes ahead, 503 for a reference not known yet, 200 for everything else; bodies over 64 KB are refused; the body, signature and secret are never logged.
  - Refunds are sent by `send_pending_refunds` from the maintenance run, from the shop computer's poll when it sweeps, and right after a reject, a "did not print" and a cancel (after the answer has gone out).
  - `getShop` says `online_payments` in the same single statement; `getOrder`, the shop settings routes and the founder route `/v1/internal/shop-update` carry the new fields; the purge refuses while a job waits for payment.
  - Founder report: jobs of an online order that was never paid are left out of the counts; a new `online_payments` block (orders paid, not paid, refunds by state, refunds a person must settle).
  - `scripts/ap_remote.py payments CODE [--link ID | --unlink] [--on | --off] [--mode manual|auto]`.
  - A test payment page for the pretend backend only: `GET /v1/dev-finflow/checkout/{intent}` with "Pay (test)" and "Fail (test)".
- **Where the sub-agent went beyond the brief (kept):** the refresh also asks the payment service when our record says `failed` (a lost confirmation plus the 15-minute limit would otherwise be money taken and never returned); pay copes with a payment that has already ended at the service; refund messages without an environment are accepted (FinFlow's refund payloads differ), payment messages must match exactly; `payments_available` is true only when an account is linked AND the API has a backend; the founder route refuses to switch payments on while the backend is off.
- **Checked:** whole Python suite, once, after the three stale assertions in `supabase/tests` were updated by the lead (`cancel_order` now also answers `void_ref`; a poll job has two more keys): `apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider`: **352 passed in 166 s**. This includes `apps/api/tests/test_payments_api.py` (21 tests), `test_contract.py` (the contract files are current), `test_migrate_endpoint.py` (newest is `0023_online_payments`) and `test_review_fixes.py` (the two newest migrations applied twice).
- **Not verified:** `HttpFinFlow` against a real FinFlow. The API on a database without 0023 (written for it, no test). Background tasks on the serverless host (they may not run there; the maintenance run and the poll are the dependable path).
- **Risks and open points (nobody fixed these):**
  - If the API's backend is switched off while a shop has payments on, its customers get orders they cannot pay (503 on Pay, expiry after 15 minutes).
  - A direct read uses the event id `read:{intent}:captured`; if that read is recorded as a mismatch the id is used up and later reads do nothing.
  - The sweep does not void a timed-out payment at the payment service; a customer can still pay on the old page and is then refunded (tested, safe, wasteful).
  - Refunds are sent oldest first, 10 per run; ten that keep failing delay newer ones until each reaches 30 tries.
  - `scripts/ap_report.py` does not print the new `online_payments` block yet, so a refund that ended as `failed` is visible to the founder only in the raw answer.
  - `scripts/ap_remote.py` talks to the live site only; the local demo uses its own calls.

### The whole thing running on this PC (lead)
- **Built:** `scripts/run_local_demo.py` (`manual`, `auto`, `check`): scratch database, API with the pretend payment service, website, a shop `DEM001` with payments on; steps in `docs/RUNBOOK.md` section 10.
- **Checked:** `apps\api\.venv\Scripts\python.exe scripts\run_local_demo.py check`: PASS (real uvicorn and Vite, through the website's own address: sent Rs 6.00, Pay twice gave the same page, paid on the test page, returned to `/o/{id}?from=payment`, order `paid` and file `awaiting_approval`, cancelled, refund `refunded`).
- **Seen in a real browser (Chromium, 360 px wide, against the running demo, screenshots looked at by the lead):** the order page with "Rs 6 pay online", the "Pay" button and "Pay within 15 min. The shop sees your request once it is paid."; the test payment page; back on the order page "Paid online" with the normal progress line and `from=payment` gone from the address; the dashboard's "Online payments" and "Print mode" settings. No console errors. Website unit tests after the lead's one-line change: `npx vitest run`: 98 passed.
- **Not verified:** a real phone. The Windows app test copy against the local API (never launched). MANUAL approve and AUTO printing through the Windows app with the demo (the database and API tests cover the server side only). The cancel-and-refund screen in the browser (the walk did not get past the cancel confirmation; the same path passes in `check`). "Fail (test)" in the browser.

### Whole-build summary for payments (7 October 2026)
Done locally: database, API, website, Windows app 4.0.7 source, pretend payment service, local demo. Not done: anything live; a 4.0.7 installer; FinFlow itself (it still cannot take a payment); a real provider sandbox run. The live site and live database were not touched by any of this.

### Installer 4.0.7 built for the founder to look at (7 October 2026, night; NOT released)
- **Built:** `powershell -ExecutionPolicy Bypass -File apps\desktop\installer\build.ps1 -Version 4.0.7`: `dist\AutoPrintSetup-4.0.7.exe`, 59.0 MB, SHA-256 `a0e6b5c9f1729d4c72bef9019bd0b95bced394fa358795f893cb73828c6aa6ad` (also in the `.sha256.txt` next to it). Unsigned, as before.
- **`dist\AutoPrintSetup.exe` was put back to the 4.0.6 file** after the build (the script overwrites it; that name is what a GitHub release is published from, and 4.0.7 must not be released by accident). Checked: its SHA-256 equals the one in `AutoPrintSetup-4.0.6.exe.sha256.txt`.
- **Not verified:** the installer was not run, installed, or scanned; an upgrade over the installed copy was not tried.
- **What installing it does:** it replaces the founder's installed copy and keeps talking to the LIVE site with the existing connection. The live server sends no payment information, so the app looks as before except: the version shows 4.0.7, and it no longer takes a job while no usable printer is chosen. The paid marks and refund warnings can only be seen against the local demo (`docs/RUNBOOK.md` section 10) or in the pictures made by `AutoPrint.exe --selftest-ui <folder>` (scenes 31 to 38).
- **Founder's failed commands, same evening:** `PY scripts\ap_remote.py migrate` answered "No module named 'httpx'". `PY` in these documents is shorthand for `apps\api\.venv\Scripts\python.exe`; typed literally, Windows starts its own Python, which does not have the project's packages. Nothing was changed on the live system by those two tries. **0021 is therefore still not applied live.**

### Migration 0021 is applied live (7 October 2026, 13:16 UTC)
- **Checked (founder ran it and pasted the output):** `apps\api\.venv\Scripts\python.exe scripts\ap_remote.py migrate`: "Applied now: 1, 0021_delete_files_when_done"; then `... status`: site live (HTTP 200), site can reach the database, 21 updates applied, "Nothing pending: the database matches the code that is live."
- **Not verified:** that a printed file really leaves the `print-documents` bucket within a minute or two (the founder has to send a test print and look); that the files of orders finished earlier were removed by the first cleanup; response times on the live site after the new trigger (the open risk noted in the 0021 section: run `apps\api\.venv\Scripts\python.exe e2e\run_live_e2e.py` and compare with 11.2 s from earlier on 7 October).

### The scheduled cleanup works (7 October 2026, night)
- **Done by the founder:** GitHub repository secret `AUTOPRINT_MAINTENANCE_TOKEN` added; he started the `maintenance` workflow by hand and reports the run green. **On the founder's word**: the model cannot see GitHub Actions and did not see the run's output (a green run means HTTP 200 from `/v1/internal/maintenance` and `documents_failed` 0, by the workflow's own checks).
- **Effect:** `.github/workflows/maintenance.yml` now runs every 15 minutes, so orders expire and files due for deletion are removed even when no shop computer is on. This item is closed in every earlier "next steps" list.
- **Not verified:** that the scheduled runs (not only the hand-started one) keep succeeding; GitHub may delay or skip scheduled runs on a quiet repository.

## UPI first: pay the shop's own UPI ID, shopkeeper confirms (8 October 2026; local only, NOT deployed)

Founder decisions H-14 and H-15; the model's design is G-29 to G-35 in `docs/DECISIONS.md`. Same local branch `wip/2026-10-07-payments`, never pushed (H-11 still holds). The specification of the new payment service is `F:\Projects\finflow-V2\SPEC.md`.

In one line: the shopkeeper types his UPI ID once; the customer pays it from a UPI app and presses "I have paid"; the shopkeeper sees "customer says paid", checks his own UPI app and approves, and that approval is the confirmation. Nothing prints by itself this way, and money owed back is returned by the shopkeeper by hand. Yesterday's automatically confirmed flow is kept as a second rail (`verified`) for a future gateway.

### Database and contract (lead)
- **Built:** `0023_online_payments.sql` edited in place (never applied live; G-35): `ap.shops.payment_rail`, `upi_vpa`, `upi_payee_name`; `ap.payments.rail`, `claimed_at`; `ap.payment_claimed` (the customer's "I have paid": jobs go to the shopkeeper, the payment stays `pending`, nothing can print); `ap.approve_job` marks a claimed `upi_direct` payment `paid` by the shopkeeper's word and answers `confirm_ref`; `ap.close_order_if_done` ends an unconfirmed payment as `failed`; `ap.shop_payment_setup`; `auto` only on rail `verified` (table constraint and settings function); 20 minutes to pay. The shop poll shows a job once its order is paid OR claimed, and each job says its `payment_rail`. Contract: `PaymentRail`, `OrderView.payment_claimed` and `payment_rail`, `JobSummary.payment_rail`, new `ShopSettings` fields, `ShopUpiSetup`, route `POST /v1/shop/payments/upi`, error `invalid_upi_id`.
- **Checked:** in `supabase\tests`: `apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider test_payments.py test_transition_matrix.py test_state_machine.py test_queue_and_retention.py test_lock_order.py`: **102 passed in 39 s** (6 new tests for the UPI rail: the shopkeeper sets up UPI himself and auto is refused; "I have paid" shows the request but nothing can print on it, even a job forced to approved; approval confirms the payment and then it prints; a rejected claim ends unpaid with nothing owed; an unanswered claim expires unpaid; a claim on the verified rail is ignored). After adding `payment_rail` to the poll: `test_payments.py test_queue_and_retention.py`: 35 passed.
- **Left open:** when a shopkeeper has received the money but wants to refuse one file of a "customer says paid" order, the database has no "received, but rejected" move: he approves another file first (which confirms the payment), then rejects, and the file's price is owed back. A one-file order he wants to refuse after receiving the money is rejected as "not received" and he returns the money on his own; AutoPrint records nothing owed.

### Website (sub-agent, `apps/web` only; folded in from its report)
- **Built:** dashboard block "Get paid by UPI" in the settings panel (two fields, "Save UPI ID", shape checked before sending, a quiet "Change"), the self-check ("Check that this UPI ID is yours": a QR code of `upi://pay?pa=..&pn=..&cu=INR` with "Scan this with your own phone. If your UPI app shows your name, it is right. Do not pay."), online payments usable once a UPI ID is saved, print mode "by itself" disabled with "Printing by itself needs payments that are confirmed automatically. With a UPI ID you confirm each one yourself." Order page on this rail: "Pay Rs X by UPI"; back from the pay page without paying shows the button at once; after "I have paid": "The shop is checking your payment."; "Paid by UPI"; a claim the shop did not confirm: "The shop did not confirm your payment. If you paid, show the payment at the counter and the shop will return it."; money owed back: "The shop owes you Rs X back. Collect it at the counter."; cancelling after paying adds "If you already paid, ask the shop to return it."
- **Its own decision (kept):** saving the UPI ID does not switch online payments on; the shopkeeper does the self-check, then chooses "Pay online" and saves.
- **Checked (by the sub-agent, once each, in `apps\web`):** `npx vitest run`: **115 passed in 8 files**; `npm run typecheck`: clean; `npm run build`: succeeded.
- **Not verified by the sub-agent:** nothing seen in a browser; nothing against the API; the self-check QR never scanned with a real UPI app. Its UPI ID check in the browser is a little looser than the server's, so the server's sentence is what a shopkeeper sees for the difference.

### Windows app, still 4.0.7 (sub-agent, `apps/desktop` only; folded in from its report)
- **Built:** `PaymentRail` on each job (an unknown value reads as "none" and does not take the poll down). The "customer says paid" card: amber heading "CUSTOMER SAYS PAID", the amount, an amber strip "Check Rs X arrived in your UPI app (note: AutoPrint CODE) before you approve.", buttons "Money received, approve" and "Not received, reject" (no refund question); never the green paid look. "PAID BY UPI, Nothing to collect" once confirmed. Rejecting a file of an order already confirmed asks "You will need to return Rs X to the customer yourself." Finished rows: a red "Return Rs X to the customer" for money owed back; "Print again, or return Rs X to the customer." on a failed paid job. Self-test pictures 39 to 45. The check line shows the ORDER total for an order with several files (the customer makes one UPI payment).
- **Checked (by the sub-agent):** `dotnet test apps/desktop/tests/AutoPrint.Core.Tests`: **229 passed, 7 skipped, 0 failed**; `dotnet build ... -c Debug`: 0 warnings, 0 errors; `AutoPrint.exe --selftest-ui <scratch folder>`: exit 0; scenes 39 and 41 to 45 looked at, at 100% and at the smallest window: readable and nothing clipped after three faults from the first run were fixed. At the smallest window the file rows of a "says paid" order are cramped (name cut short).
- **Not verified:** no live window, no click, no server (local or live), no sound, the 150% pictures.
- **Left open:** the "Return Rs X" row is only in the Finished list for 24 hours and cannot be ticked off as returned. No installer has been rebuilt since these changes: **`dist\AutoPrintSetup-4.0.7.exe` from 7 October does not contain them.**

### FinFlow V2, the new payment service (sub-agent, `F:\Projects\finflow-V2`; folded in from its report)
- **Built:** a separate small service in its own folder and its own local git repository (branch `main`, commit `24b17f8`, no remote): about 885 lines of Python and 87 of SQL. Routes for AutoPrint (set a shop's UPI ID, open, read, cancel and confirm a payment, record money owed back, pull missed messages, tick), the customer's pay page (`/pay/{token}`: shop name, amount, order code, "Paying to NAME, UPI ID", "Pay with a UPI app" as a `upi://pay` link, the same as a QR code, "I have paid"), signed messages to AutoPrint with retries, an audit table. No script on the pay page, no external files. Founder tool `scripts/ff_admin.py`, local runner `scripts/run_local.py` (port 8100, database `finflow_v2_local`).
- **Checked (by the sub-agent):** `.venv\Scripts\python.exe -m pytest -q` in that folder: **62 passed**. Every rule of `SPEC.md` section 9 has a test: a customer can never move a payment past "claimed"; every change is safe to repeat; two refunds at the same moment (two threads, two connections) give one accepted and one refused; a request for the other environment changes nothing; a pay page shows nothing of another payment; changing the UPI ID leaves open payments alone; nothing secret is logged; a shop name or label with `<`, `"`, `&`, `#` or a line break is shown and encoded safely. A manual run on port 8100 went through every route. The pay page was looked at rendered (headless Chromium, 360 px light and dark, 320 px).
- **Where it departs from `SPEC.md` (kept; the list is in its report and `README.md`):** the page's `form-action` also allows the address it returns to (otherwise the browser would block going back to AutoPrint); a refused request stores nothing under its key; amounts are capped at Rs 1 lakh; expiry is applied whenever a payment is touched; Python 3.13, not 3.12.
- **Left on this PC by it:** database `finflow_v2_local` with demo rows; `F:\Projects\finflow-V2\.env.local` (git-ignored) with local-only secrets.

### AutoPrint API speaks FinFlow V2 (sub-agent, `apps/api`; folded in from its report)
- **Built:** `finflow.py`: `upsert_merchant`, `confirm_intent`, `label` on a new payment, a refund answer that says `accepted` or `manual`; `HttpFinFlow` rewritten to `SPEC.md`; the pretend service now also plays the `upi_direct` rail. `main.py`: the message `payment.claimed`; `payment.expired` and `payment.voided` end a pending payment; a read of a payment that is "claimed" is used too; approving a "customer says paid" request tells FinFlow after the answer has gone out; money owed back by hand is recorded as "a person must settle"; `POST /v1/shop/payments/upi`; the founder route and `scripts/ap_remote.py payments --rail`. Founder report: `orders_said_paid_not_confirmed`.
- **Its own decision (kept):** setting a shop's UPI ID at FinFlow uses a fresh key each time, not one made from the content: changing A to B and back to A would otherwise replay the stored answer and leave B in use while AutoPrint shows A, sending money to the wrong UPI ID.
- **Checked:** `apps/api/tests/test_payments_api.py`: 30 passed (sub-agent). Whole Python suite, once, by the lead after fixing one stale assertion in `supabase/tests/test_demo_scripts.py` (`approve_job` now also answers `confirm_ref`): `apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider`: **367 passed**. **It took 29 minutes 46 seconds** (the sub-agent's run of the same suite an hour earlier took 5 min 43 s, and 166 s the day before). Nothing failed. Cause not found; the local PostgreSQL was shared with the agents' work and the demo at the time. The same unexplained slowness was seen on 7 October (72 minutes). **Open risk as before: not shown to be only this PC.**

### Both services together on this PC (lead)
- **Built:** `scripts/run_local_demo.py` now starts FinFlow V2 (port 8100), the AutoPrint API pointed at it (`AUTOPRINT_V4_FINFLOW_BACKEND=http`), and the website; it sets the demo shop's UPI ID through the same route the dashboard uses and switches payments on. Modes `run` and `check`.
- **Checked:** `apps\api\.venv\Scripts\python.exe scripts\run_local_demo.py check`: **PASS**, with the real FinFlow V2 in the middle and a pretend shop computer using the real shop-app routes:
  1. One file: the shop sees nothing until "I have paid"; Pay twice gives one payment; FinFlow's page carries the shop's UPI ID, the amount and the order code; after "I have paid" the shop sees the job with `payment_status` `pending`, rail `upi_direct`, and a claim attempt finds nothing to print; the shopkeeper approves: `paid` in AutoPrint, `captured` in FinFlow, and the job can be claimed for printing.
  2. Two files, one approved and one rejected: the rejected file's price is shown as owed back to the customer and to the shop.
  3. The shopkeeper rejects a "customer says paid" request: the order closes unpaid, nothing owed.
- **Seen in a real browser (Chromium, 360 px, against the running demo, screenshots looked at by the lead):** the order page ("Rs 6 pay online", "Pay Rs 6 by UPI", "Pay within 20 min. After paying, press "I have paid" so the shop sees your request."); FinFlow's pay page (shop, amount, order code, "Paying to Demo Print Shop, demo.printshop@upi", "Check this name in your UPI app before you pay.", the button, the QR code, "I have paid", "About 20 minutes left to pay."); back on the order page "The shop is checking your payment." with the normal progress line; the dashboard's "Get paid by UPI" block with the saved UPI ID, "Change", the self-check QR code, "Pay online" switched on, and "Print by itself once paid" greyed out with its explanation. No console errors. Website unit tests after the lead's two wording changes: `npx vitest run`: 115 passed; `npm run typecheck`: clean.
- **Changed by the lead after the agents:** on the UPI rail the unpaid order page now says to press "I have paid" after paying, and an order that ran out of time says "If you did pay, show the payment at the counter."

### What is NOT verified for UPI payments (the honest list)
- **Real phones and real UPI apps. This is the one that decides whether it works.** Nobody has opened the "Pay with a UPI app" link or scanned either QR code in Google Pay, PhonePe or Paytm. Whether those apps accept a payment started from a link to the pilot shop's kind of UPI ID, and whether they show the note "AutoPrint CODE" to the shopkeeper, is unknown. The demo's UPI ID is made up.
- The Windows app against a server: its new screens were only seen as off-screen pictures. The check above played the shop computer through the API.
- A 4.0.7 installer with these changes (the one in `dist` is from before them).
- Anything deployed. FinFlow V2 has no host yet.

### Known gaps left open (nobody fixed these)
- **A customer pays in the UPI app and never presses "I have paid".** After 20 minutes the order ends; the shop has the money and no request. Neither system can know. The page tells the customer to show the payment at the counter.
- If telling FinFlow "the shopkeeper confirmed" fails, nothing tries again; a later "money owed back" for that payment is refused by FinFlow, retried 30 times and then recorded as owed anyway (same end, late, with error logs).
- A "customer says paid" request the shopkeeper rejects stays "claimed" at FinFlow until its own 24-hour expiry.
- Nothing in AutoPrint calls FinFlow's catch-up routes (`/tick`, `/events`) yet; a message that is lost is found only when the customer's page asks.
- FinFlow refuses amounts under Rs 1; such an order at an online shop cannot be paid online.
- A one-file order the shopkeeper wants to refuse after receiving the money: he rejects it as "not received" and returns the money himself; AutoPrint records nothing owed.
- The "Return Rs X to the customer" reminder in the Windows app lasts 24 hours and cannot be ticked off.
- Anyone the customer forwards the pay page to can press "I have paid" (it only ever shows the request to the shopkeeper).
- FinFlow's `requests`, `audit` and `outbox` tables only grow.

## Customer app for phones: build (8 October 2026; local only, nothing published)

Founder decisions H-16 to H-18; the model's choices G-36 to G-41 in `docs/DECISIONS.md`. Plan: `Mobile app/MOBILE_APP_PLAN.md`. Code: `apps/mobile` (branch `wip/2026-10-07-payments`, local). The app needs no server change to work.

### Foundation (sub-agent, `apps/mobile` only; folded in from its report)
- **Built:** an Expo SDK 57 project (React Native, TypeScript, Expo Router) that runs in Expo Go with no custom native code. `app.json`: name AutoPrint, package and bundle id `com.autoprint.customer`, scheme `autoprint`, portrait, one permission (camera, "To scan the QR code on a shop's sign."), icon and splash (white printer on the brand blue). `src/theme.ts` (the website's colours, a dark theme, one easing, three durations). `src/ui/`: `Screen`, `TopBar`, `Text`, `Button`, `PressableScale`, `Card`, `Note`, `FadeInUp`, `Field`, `Stepper`, `Segmented`, `Skeleton`, `StatusTrack`, `Money`, `Icon`, motion and haptic helpers. `src/api.ts`: the website's customer client with the same names, typed from `contracts/clients/ts/schema.d.ts`, plus `uploadFile` (a raw PUT from disk with progress, so a 25 MB file never passes through JavaScript memory). `src/store.ts`: order secrets in the phone's secure store, the last 5 shops and orders. `src/shared/`: `estimate.ts` and `shopCode.ts` copied from the website with a test (`drift.test.ts`) that fails if the two copies differ in anything but import lines. Placeholder screens and `app/gallery.tsx` (every building block in every state). `apps/mobile/README.md` has the run steps and the rules for screens.
- **Checked (by the sub-agent, in `apps\mobile`):** `npx tsc --noEmit`: clean. `npx jest`: **86 passed in 6 suites** (the price estimate against all pricing vectors, shop code, the drift guard, storage, the server client against a pretend fetch, each building block renders with a role and label). `npx expo export --platform web`: built; the gallery and placeholders were screenshotted at 360 px in light and dark and looked at; three faults found that way were fixed (a button pushed off a card, lines drawn over dots in the status track, a dark control the same colour as the page). `npx expo-doctor`: 21 of 21 checks passed.
- **Not verified:** a real phone or Expo Go (including whether the Expo Go in the Play Store supports SDK 57 today); the Android back button; haptics; the camera; keyboard handling; a real upload (only a pretend one), in particular whether the uploader accepts the `content://` addresses Android's file picker can return; the secure store on a device; animation smoothness; the largest text size; links opening the app.
- **Left open:** `gallery.tsx` must be removed before release. Shop links (`https://autoprint-v4.vercel.app/s/CODE`) open the app only in a store build and only after `/.well-known/assetlinks.json` is on the website. No `eas.json` yet (cloud build is later). Extra dependencies beyond the brief, each required by something on the list: `expo-splash-screen`, `expo-font`, `expo-asset`, `react-native-worklets`.
- **For phone testing against this PC:** `scripts/run_local_demo.py` listens on 127.0.0.1 only, so a phone cannot reach it yet; it needs a mode that uses the PC's Wi-Fi address (not built).

### FinFlow V2: what the app needs (sub-agent, `F:\Projects\finflow-V2`; folded in from its report)
- **Built (local commit `758629b`):** `GET /pay/{token}/details` (the payment as data: status, amount, shop, UPI ID and payee name, the `upi://pay` address while it can still be paid, expiry, return address; nothing the pay page does not already show). `POST /pay/{token}/claimed` answers `200 {"status": ...}` when asked for JSON, and may carry `upi_ref`, the reference the customer's UPI app handed back (letters and digits only, 40 at most, stored as `customer_upi_ref`, **the customer's claim, never proof, never changes a state**). It is in the `payment.claimed` message and in what FinFlow answers AutoPrint about a payment. `SPEC.md` and `README.md` updated.
- **Checked (by the sub-agent):** `.venv\Scripts\python.exe -m pytest -q`: **112 passed** (62 from before, 50 new: details of every state, an expired payment reads as expired, the JSON claim moves once and is safe to repeat, a customer still cannot get past "claimed", a hostile reference is cleaned, one payment's details show nothing of another, the schema upgrades an older database).
- **Not verified:** no phone app or UPI app has called it; AutoPrint's message handler was not run against the new field (it reads fields by name, so an extra one should be ignored).

### One thing that happened
The local payments demo left running for the founder was stopped by the system because the PC ran low on memory. It was not restarted. With three build agents running at once memory is tight: they were told to run tests and builds once, at the end, one at a time.

### The three screens (three sub-agents in parallel, each in its own files; folded in from their reports)

**Home and scan** (`app/index.tsx`, `app/scan.tsx`, `src/home/`)
- **Built:** type the shop's code (forgiving, as on the website; a complete valid code is looked up and opened by itself, no Continue button), "Scan the shop's sign", "Your shops" (last 5, removable), "Your orders" (the server's status line, the shop; an order the server says is gone is dropped), a first-time "how it works". Scan: the camera is asked for only when the screen is opened; refused: one sentence, "Type the code instead", and "Allow the camera" or "Open settings"; a torch switch; "That is not an AutoPrint shop sign." for anything else.
- **Its own decisions (kept):** the order of sections follows the website (orders, shops, then the code box, which can be below the first screenful with 5 and 5 saved). A scanned code must already be a proper shop code or shop link: the forgiving corrections of typing are not applied to scanned text, or another app's QR code could be read as a shop.
- **Checked:** 88 tests in `src/home` (66 of them the QR text reader). Nine states looked at in light and dark at 360 px.
- **Not verified:** the camera, the permission prompt, haptics, the keyboard, anything on a phone.

**Shop and send** (`app/s/[code].tsx`, `src/send/`)
- **Built:** the shop (name, computer on or not, taking orders or not, colour or black and white only, pay at the counter or online); the system file picker (PDF, several, up to 20 files of 25 MB); each file uploads at once in the background, two at a time, while the customer sets copies, colour, sides and page range; an instant estimate per file and in total in a footer pinned to the bottom; "See exact price" then "Send to shop"; the order's key is saved the moment the order is created. With the defaults: three presses.
- **Where it differs from the website (kept):** uploads start at once (no "Continue" step); settings stay editable after the exact price (a change makes the price stale); a failed or rejected file blocks sending until it is retried or removed (the website sends the rest silently); no file preview (Expo Go has no PDF viewer); leaving the screen forgets an order that was never sent.
- **Checked:** 75 tests in `src/send` (the call order to the server asserted; every shop state; every send error keeps the files). The shop states were looked at as built; the states after an upload were reached only by making the browser's stand-in uploader pretend, because a browser has no uploader.
- **Not verified:** the real picker, a real upload, `content://` addresses, a 25 MB file on mobile data, the keyboard over the pinned footer. **This is the part most likely to need fixing on a real phone.**

**Order and payment** (`app/o/[orderId].tsx`, `src/order/`, `src/pay/`)
- **Built:** the order screen with the website's states and wording (per-file status and four-step track, the code to say at the counter, cancel with an in-place question, connection trouble with quiet retrying, "This order can only be opened on the phone where it was started"), polling at the website's pace. **Payment as the founder asked (H-18, G-39):** "Pay Rs X by UPI" asks AutoPrint for the payment, reads its details from FinFlow, and opens the UPI app through Android's own hand-off with the amount filled in; the UPI app's answer comes back to the app. Success: the app says "I have paid" to FinFlow with the reference and shows "Paid Rs X. The shop is confirming." Failure: "The payment did not go through. Nothing was taken." No answer: "Did the payment go through?" with "Yes, I paid" and "No, try again". No UPI app, or not Android: the pay page opens in the in-app browser (QR code). If the app is closed while the UPI app is open, it asks the same question on reopening.
- **Its own decisions (kept):** a quiet "I already paid" link after a return that looked cancelled (some UPI apps may answer "cancelled" after a real payment); if telling the shop fails after paying, the card says "The shop has not been told you paid. Do not pay again." with "Tell the shop again" and never a pay button; if the amount FinFlow reports differs from the order's, the UPI app is not opened by itself.
- **Checked:** 144 tests in `src/order` and `src/pay` (the reader of the UPI app's answer with every spelling and with hostile input; the FinFlow calls; every branch of the flow; every screen state). Thirteen states looked at in light and dark.
- **Not verified:** any real UPI app. Whether Android shows the list of UPI apps from Expo Go, whether an error is raised when there is none, and what Google Pay, PhonePe and Paytm really hand back are all unknown; the reader of the answer (`src/pay/upiResponse.ts`) is the one place to adjust. The in-app browser. iPhone has no such answer and uses the browser.

### The whole app together (lead)
- **Checked:** in `apps\mobile`: `npx tsc --noEmit`: clean. `npx jest --runInBand`: **393 passed in 17 suites.** The lead looked at five of the agents' pictures (home with shops and orders; a file with its settings and the exact price; "Pay Rs 24 by UPI"; "Paid Rs 24. The shop is confirming." in dark; ready to collect): consistent, calm, nothing clipped.
- **Phone mode for the local demo (lead):** `scripts/run_local_demo.py phone [UPI_ID "NAME"]` makes the three local services reachable from a phone on the same Wi-Fi, gives out this PC's Wi-Fi address in every address a phone receives, and writes `apps/mobile/.env.local` so the app uses it (removed on stop). FinFlow's local runner got `FINFLOW_HOST` for this (FinFlow commit `c2435b3`).
- **Checked:** `... run_local_demo.py check`: PASS again with the updated FinFlow (its database took the new column). Phone mode started once and a script played the app's own calls from the Wi-Fi address: order sent, upload to an address a phone can reach, pay, FinFlow's details read, "I have paid" with a reference, AutoPrint then shows the shop is checking: PASS.
- **NOT verified, and it is the whole point of an app:** **the app has never run on a phone.** Not in Expo Go, not as a build. Everything above is tests and browser pictures.
- **Left open:** no store build (needs the founder's Expo account; `eas.json` not written); "Share to AutoPrint" (needs custom native code, G-41); notifications; the privacy policy page and `assetlinks.json` on the website; the Play listing; `app/gallery.tsx` to be removed before release; the file card can still read "Waiting for your payment." for a few seconds after paying, until the server's next answer.

## Windows app: the Finished tab shows one line per order (8 October 2026; 4.0.7 source, not released)

Founder decision H-19; how it was built is G-42.

- **Built (lead):** `JobText.ByOrder`, `OrderKey`, `FilesLine`, `OrderState`, `OwedLine` in `AutoPrint.Core/Shop/JobText.cs`; `MainWindow.FinishedOrder` and `FinishedFile` (the old row is kept for single files and, without the code, for the files under an open order). Searching by code works as before and groups what it finds.
- **Checked:** `dotnet test apps/desktop/tests/AutoPrint.Core.Tests`: **234 passed, 7 skipped, 0 failed** (5 new in `FinishedOrderTests.cs`: files of one order become one group where the first stood; the same code used again by a later order is a different order; two one-file orders with the same code are never joined; the words for the line; money owed back is the sum of the files that owe it). `dotnet build ... -c Debug`: 0 warnings, 0 errors. `AutoPrint.exe --selftest-ui <new scratch folder>`: exit 0; pictures 46 (one line, "3 files", "2 of 3 sent to printer", "View files") and 47 (opened: the three files under it, each with its own ending) were looked at by the lead at 100% and at the smallest window: clean, nothing overlaps; at the smallest window a long file name is cut with "…" as elsewhere.
- **Installer rebuilt for the founder to look at:** `dist\AutoPrintSetup-4.0.7.exe`, 59.0 MB, SHA-256 `2eff9866d61dd29f0d2798ace3e77d30969355351b6f238bea7ba714b51b44ff`. **It replaces the 4.0.7 file of 7 October** (which had neither the UPI screens nor this). `dist\AutoPrintSetup.exe` was put back to 4.0.6 (checked by hash). Not released, not installed, not scanned.
- **Not verified:** the live window with real data and a click on "View files" (pictures and tests only); an order whose files were sent at instants that differ (the server writes them in one statement, so they are equal; if they ever differed the files would show as separate lines, as before).
- **Left open:** on the live server the app shows no payment marks (payments are not deployed); the grouping itself needs nothing from the server and works against the live site.

## Pilot shops: one command makes five shops and their private links (9 October 2026; tool written, NOT run live)

The founder asked for five shops' private links for a pilot (H-21, G-43).

- **Built:** `scripts/make_pilot_shops.py`. It uses only founder routes that are already on the live site (`/v1/internal/shops`, `/v1/internal/shop`, `/v1/internal/shop-login`), so it needs no deploy and no database update. It creates `PLT001` to `PLT005` with starting prices, makes one `owner` link each, appends each link to `dist\PILOT_SHOP_LINKS.txt` the moment it is made, and prints only the customer pages. A code that already exists is left alone (no new prices, no new link), so a second run changes nothing.
- **Checked:** `appspi\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_founder_tools.py -k pilot_shops` from `appspi`: 1 passed (two shops made through the real API on the local database; both links open `/v1/shop/me`; no key in the printed text; the second run adds nothing). The rest of the suite was not re-run: nothing else was touched.
- **NOT verified:** anything live. The model's session is refused every call that carries the maintenance token, so **the five shops and links do not exist yet**. Whether `PLT001` to `PLT005` are free on the live database is not known (a taken code is skipped and reported).
- **This writes to the live database** (five new shops, five price lists, five logins). It does not change the site's code or any existing shop, but the founder's rule H-11 (leave the live system alone while the authorities look at it) is his to weigh; he asked for the links himself.
- **Left open:** the new shops have online payments off and no UPI ID (payments are not deployed). The pilot shops' Windows app is the released 4.0.6 unless he publishes 4.0.7. A link cannot be read back later: if the file is lost, make a new one with `ap_remote.py shop-link CODE` and revoke the old one with `revoke-link CODE --label owner`.

## 3 November 2026: live site disabled by Vercel (maintenance workflow failing)

- **Symptom:** GitHub emails "maintenance: All jobs have failed" (runs at 00:35 and 07:04 IST on 3 Nov, each failing in 3 to 4 seconds).
- **Cause, checked by the model on 3 Nov with `curl`:** every URL on `https://autoprint-v4.vercel.app` (`/`, `/health`, `/v1/health`, `POST /v1/internal/maintenance`) answers **HTTP 402 "Payment required", `DEPLOYMENT_DISABLED`**. Vercel has switched the whole deployment off; the workflow fails because `test "$code" = "200"` fails. The workflow and the token are not at fault.
- **So the live site is down for customers, shopkeepers and the shop app**, not only the cleanup job. Orders cannot be placed; files due for deletion are not being deleted while it is off.
- **Not verified (the model cannot see the Vercel or GitHub dashboards):** why Vercel disabled it. On the Hobby plan this usually means a usage limit was passed (function invocations, CPU, bandwidth) or a billing/fair-use flag. When it started is not known; the first failed run in the founder's email is 00:35 on 3 Nov.
- **Nothing was changed on the live system** (pilot review rule: no deploy without the founder).
- **Cause confirmed from the founder's screenshot of the Vercel dashboard (3 Nov):** the Hobby account `zodiacsuraj-5177s-projects` was **paused on 2 Nov 2026 for Fluid Active CPU: 4h 6m used of the 4h monthly limit**. "This pause ends on Dec 2, 2026"; "Upgrade to resume service". Other counters were under their limits (provisioned memory 250.7 / 360 GB-hrs, CDN requests 472K / 1M). The limit is shared by all 10 projects on that account (autoprint-v4, autoprint-api, frontend, intergovsetu x4, roadmap-tracker, ui, hack); the per-project split was not seen.
- **Likely heavy users in our code (not measured):** the shop app polls the API every 10 seconds per online computer (`apps/desktop/src/AutoPrint.Core/Agent/AgentService.cs:44`, about 8,600 calls a day each), plus the maintenance workflow every 15 minutes (about 2,900 a month).
- **Why the limit was passed although AutoPrint was used on about one day (checked on the founder's PC, 3 Nov, read-only):** the V4 shop agent is registered to start with Windows (`HKCU\...\Run\AutoPrintLauncher` -> `%LOCALAPPDATA%\Programs\AutoPrint\Launcher.exe`) and `AutoPrintAgent.exe` was running, started at boot on 31 Oct 13:47 (boot 13:37). It polls the live API every 10 seconds whether or not anyone prints, so every hour the PC is on costs about 360 serverless calls; at an estimated 50 to 100 ms of CPU per call (Python start-up plus request handling, **not measured**) a PC on all day uses 7 to 14 minutes of the 4-hour monthly allowance. The V3 app (`F:\AutoPrint\AutoPrint.exe --background`) also starts with Windows and was running; if it calls the V3 Vercel project on the same account (`autoprint-api` appears in the same team) it draws on the same 4 hours. **Not verified:** the per-project split (Vercel Usage page). V3 was not touched.

## 16 November 2026: moving to a new Vercel account; idle CPU budget (arithmetic, not measured)

- Founder is creating a new free Vercel account (team "Belivers") and importing `P-Suraj/AutoPrint-V4`. Vercel's import screen now proposes a multi-service `vercel.json` ("Services"); **not adopted**: the existing `vercel.json` (static web + `api/index.py` function) already describes the deployment, so the preset should be "Other".
- Budget arithmetic from the 2 Nov pause: 4 h Fluid Active CPU = 14,400 s a month. One PC polling every 10 s is about 259,000 calls a month, so the old account's usage implies roughly 50 ms of CPU per call (**inferred, not measured**). At that cost, **five pilot shops polling every 10 s would need about 5 times the free allowance**, and even 60 s polling (about 216,000 calls a month for five PCs) would sit near the limit. Conclusion: slowing the poll alone is not enough; the shop PC must stop calling Vercel when nothing is happening.
- Proposed (awaiting founder's go): the API sends a content-free "wake" on a Supabase Realtime broadcast channel when a job for that shop changes; the shop app keeps a websocket to Supabase (free tier, does not touch Vercel) and polls Vercel only when woken, while its window is open, while printing, and otherwise every 5 minutes as heartbeat. The server's "shop online" window must then exceed 5 minutes. Shop dashboard refresh (10 s) to pause while its tab is hidden; maintenance workflow from every 15 min to hourly.
- 16 Nov, founder imported the repo into the new account: production address is **`https://auto-print-v4.vercel.app`** (hyphenated; `autoprint-v4.vercel.app` is still held by the paused old account). Checked by the model with `curl`: `/` answers 200 (web build works), `/health` and `/v1/health` answer 500 `FUNCTION_INVOCATION_FAILED`, expected because no environment variables are set yet. The Vercel CLI on this PC is still logged in to the old account (`vercel whoami` = `zodiacsuraj-5177`), so `scripts/set_vercel_env.py` cannot target the new project until the founder runs `npx vercel login`.
- 16 Nov, Supabase checked by the model: the V4 project's host (`<ref>.supabase.co`, from `.env`) **does not resolve in DNS** ("Non-existent domain"), and REST, auth and storage calls fail to connect, while `https://supabase.com` answers 200 from this PC. Most likely the free project was **paused by Supabase for inactivity** (no traffic since the Vercel pause on 2 Nov); paused projects lose their DNS name. **Not verified** from the Supabase dashboard (the model cannot see it). Fix is the founder's: Supabase dashboard > the V4 project > Restore. The new Vercel project cannot work until this is done. Once running again, the hourly maintenance workflow keeps the database from counting as inactive.
- 16 Nov, later: founder restored the Supabase project (the model then saw `/auth/v1/health` answer 401 without a key, meaning reachable). Founder logged the CLI in to the new account. `vercel whoami` still said "Not authorized" because the CLI config (`%APPDATA%\xdg.data\com.vercel.cli\config.json`) kept `currentTeam` = the old team; the model removed that key (backup `config.json.old-team.bak` beside it), after which `whoami` = `psuraj1947-8773`, team `belivers1`. Folder linked with `vercel link --yes --project auto-print-v4 --scope belivers1` (project id `prj_9H27Ty7bmziPzkOWMHdaWvA093Lc`).
- `scripts/set_vercel_env.py` now targets the new project id, sets `AUTOPRINT_V4_WEB_BASE_URL` to the new address, allows both the new and old addresses as origins, and pushes `AUTOPRINT_V4_SUPABASE_PUBLISHABLE_KEY` when `.env` has it. Run with `--keep-maintenance-token`: all 10 variables `ok`. **`.env` has no publishable key, so email sign-in for shopkeepers will not work** until the founder adds it (Supabase > Project Settings > API keys, the publishable one) and the script is run again; the `/shop#key=` link does not need it.
- Redeployed the existing `main` production build (`vercel redeploy https://auto-print-v4.vercel.app --target production`), not the local folder (it is on the unmerged payments branch). Checked with `curl` afterwards: `/` 200, `/health` 200 live, `/health/ready` 200 `database: ok`, `/v1/shops/TST001` 200 (accepting orders, agent offline), `/s/TST001` and `/shop` 200. Shop key from `dist/SHOP_LINK.txt` gives `GET /v1/shop/me` 200; that file's address changed to the new domain (file is git-ignored). **Not verified:** a real upload and print through the new site (the installed shop app still points at the old address, so it shows offline).
- Still pointing at the old address (code change pending the founder's choice of address): `apps/desktop/.../Settings.cs`, `apps/mobile` (`api.ts`, `app.json`, `eas.json`, `shopSign.ts`), `.github/workflows/maintenance.yml` (so it keeps failing), `apps/api/app/settings.py` default, `scripts/ap_*.py`, `e2e/run_live_e2e.py`.

- 3 Dec 2026: the second Vercel account is no longer used (founder, decision H-23 on branch `wip/2026-11-16-new-host-low-cpu`). On this branch `scripts/set_vercel_env.py` is restored to the version on `main` (old project id and address). Nothing else on this branch referred to the second address except the notes above, which are now history.

## 3 December 2026: payments branch renumbered to merge after the low-CPU branch

- **Done (commit `06c7dcd` on `wip/2026-10-07-payments`, worktree `F:\Projects\AutoPrint-V4-payments`):** `git mv` of `0022_payment_states.sql` to `0023_payment_states.sql` and `0023_online_payments.sql` to `0024_online_payments.sql` (neither was ever applied live, so renaming is allowed). Their header comments, `test_migrate_endpoint.py` (newest is now `0024_online_payments`), comments in `apps/api/app/main.py` and `report.py`, `supabase/tests/dbtools.py`, `test_payments.py`, `test_queue_and_retention.py`, `docs/PAYMENTS_DESIGN.md` and `docs/RUNBOOK.md` now say 0023/0024. Older entries in this file, `HANDOVER.md` and `DECISIONS.md` (G-17, G-18, G-20, G-35, H-14) keep the old numbers as history: "0023" there means today's `0024_online_payments`.
- **Windows app version 4.0.7 to 4.0.9** (4.0.8 is the low-CPU branch's wake-signal release): `AutoPrint.Desktop.csproj` (Version, AssemblyVersion, FileVersion, InformationalVersion), `App.xaml.cs`, `app.manifest`, `installer/AutoPrint.iss`, `installer/build.ps1`. `Directory.Build.props` still says 4.0.4 as on `main` (the csproj overrides it). No installer was built.
- **Checked, once, from the worktree (local PostgreSQL on 55432, already running):**
  - `F:\Projects\AutoPrint-V4\apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider apps/api/tests/test_migrate_endpoint.py apps/api/tests/test_review_fixes.py apps/api/tests/test_contract.py apps/api/tests/test_payments_api.py`: **68 passed, 1 skipped**.
  - same Python, `supabase/tests/test_payments.py supabase/tests/test_queue_and_retention.py`: **35 passed**.
  - `dotnet build apps/desktop/src/AutoPrint.Desktop -c Release`: **succeeded, 0 warnings, 0 errors**. `AutoPrint.Core.Tests` was not run: it does not reference the Desktop project, where the only version code is.
  - Gotcha: giving pytest files from both `apps/api/tests` and `supabase/tests` in one command fails collection (`cannot import name 'Flow' from 'conftest'`; the two folders each have a `conftest.py`). Run the two folders in separate commands, or the whole suite in its default order.
- **Merge check (`git merge-tree --write-tree HEAD wip/2026-11-16-new-host-low-cpu`, nothing committed):** `main` is already contained in both branches. Merged tree has migrations `0021`, `0022_slow_heartbeat`, `0023_payment_states`, `0024_online_payments` in that order; `0024` only calls `ap.touch_device` (changed by 0022), it does not redefine it. Conflicts, all small: `apps/api/app/main.py` (`create_app` takes both `finflow` and `waker`; keep both setup blocks), `apps/api/tests/test_migrate_endpoint.py` (keep this branch's version: newest is 0024), `apps/desktop/src/AutoPrint.Core/Shop/ShopApi.cs` (keep the `AwaitingPayment` filter and pass `res.Wake` to `QueueSnapshot`), `AutoPrint.Desktop.csproj` (take 4.0.9), `docs/DECISIONS.md`, `docs/HANDOVER.md`, `docs/IMPLEMENTATION_STATUS.md` (keep both sides).
- **Not done / not verified (to do while merging):**
  - The low-CPU branch sends a wake signal only on `submit_order`. With payments a job becomes visible to the shop only when the payment is captured (webhook, refresh) or the customer says "I have paid" (UPI). Those paths must also call `waker.send(shop_code)`, otherwise the shop app sees a paid job up to 5 minutes late (and AUTO mode's 15-minute fallback, G-18, gets closer). Not written yet.
  - G-18's "a shop computer is online" now uses `agent_online_seconds` = 420 s from the low-CPU branch (was 60 to 120 s): a payment can start up to 7 minutes after the shop PC went off. Not tested together.
  - No test has run on the merged tree; the full suite and `AutoPrint.Core.Tests` should run once after the real merge.
  - The older note that this branch's mobile app uses `autoprint-v4.vercel.app` is no longer a problem: H-23 (3 Dec) went back to that address.
