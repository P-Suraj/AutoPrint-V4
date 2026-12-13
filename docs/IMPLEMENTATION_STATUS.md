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

## 16 November 2026: new Vercel account, new address, shop app idle CPU (branch `wip/2026-11-16-new-host-low-cpu`, from `main`)

Why: the old Vercel account was paused on 2 Nov for Fluid Active CPU (4 h a month), mostly the shop app polling every 10 s. The founder made a new account and imported the repository (decision H-22). The fuller account of the move (CLI login, stale team in the CLI config, Supabase restore) is in this file on branch `wip/2026-10-07-payments`, section "16 November 2026"; the facts that matter are repeated here.

**Live now (checked by the model with `curl`, 16 Nov):** `https://auto-print-v4.vercel.app`: `/` 200, `/health` 200, `/health/ready` 200 `database: ok`, `/v1/shops/TST001` 200; the shop key in `dist\SHOP_LINK.txt` answers `GET /v1/shop/me` 200. That deployment is the old `main` build plus environment variables pushed with `scripts/set_vercel_env.py` (now aimed at project `prj_9H27Ty7bmziPzkOWMHdaWvA093Lc`). Supabase had been paused for inactivity and was restored by the founder.

**Built on this branch:**
- `apps/api/app/wake.py`: on `POST /v1/orders/{id}/submit` the API sends one empty broadcast (event `wake`) to the shop's Supabase Realtime channel; the channel name is `ap-wake-` + HMAC-SHA256(server secret, shop code), first 32 hex characters. The poll (`GET /v1/agent/jobs`) now returns `wake: {url, key, topic}` so the app knows where to listen; `wake` is null when the server has no publishable key. A failed broadcast is logged and never fails the order. The shop code comes back in the submit's single round trip (still 1, `test_round_trips.py`). Cancel and the shop's own actions send no signal (the app sees them at its next check-in, at most 5 minutes).
- Windows app 4.0.8: `RealtimeWake` (one websocket to Supabase, Phoenix v1 JSON, heartbeat 25 s, reconnect 2 s growing to 5 min). `AgentService` checks in every 5 min while listening, every 1 min otherwise (was 10 s); a signal polls at once but at most once per 2 s; a lost channel triggers a check at most every 30 s. `ApiHost.Migrate` moves a saved `https://autoprint-v4.vercel.app` (settings file and the DPAPI connection file) to the new address, so paired PCs need no new pairing.
- Online window `agent_online_seconds` 45 -> 420 (customer page and dashboard, which copies it). Dashboard refresh 10 s -> 30 s (hidden tabs already did not refresh). Migration **0022_slow_heartbeat**: a gap counts as "was away" after 15 minutes (was 120 s); `report.py` `OFFLINE_GAP_SECONDS` 900. Maintenance workflow hourly (`7 * * * *`). Every remaining old address in code and scripts replaced.
- **Migration number clash to fix before the payments branch is merged:** `main` now has 0022; the payments branch's 0022 and 0023 (never applied live) must be renumbered to 0023 and 0024.

**Checked (commands from the repo root; `PY` = `apps\api\.venv\Scripts\python.exe`):**
- `PY -m pytest -q -p no:cacheprovider apps/api/tests/test_wake.py test_migrate_endpoint.py test_customer_api.py test_round_trips.py test_agent_api.py test_contract.py` (after regenerating `contracts/openapi.json` and the TS client): 92 passed. `test_shop_email.py test_founder_tools.py test_review_fixes.py test_shop_dashboard.py`: all passed after updating the offline-gap test to 20 minutes. `PY -m pytest -q supabase/tests`: 98 passed. Note: the API and database test folders must be run in separate pytest runs (their `conftest.py` files clash).
- `dotnet test apps/desktop/tests/AutoPrint.Core.Tests`: 180 passed, 7 skipped (real printer). New `WakeTests.cs`: delays, a signal polls at once, a burst does not, stopping stops listening, old address migrates for settings and the saved connection, channel message parsing.
- Web: `npx tsc --noEmit` clean, `npx vitest run` 83 passed.
- **Live Realtime probe** (`$TEMP/wakeprobe/probe.py`, not in the repo): joined a throwaway topic on the live Supabase and `Waker.send` delivered the broadcast in **0.31 s**. The listener used the **secret** key (probe only); the app will listen with the **publishable** key, which is **not verified** (not in `.env`).
- Installer `dist\AutoPrintSetup-4.0.8.exe`, SHA-256 `d963095c99b6b082e88d434c3a9c88bd632a3a1a988a4ae8edf56c490b54b15a`, 59.0 MB; also copied to `dist\AutoPrintSetup.exe`. Not installed anywhere yet.

**Not verified:** the app's own websocket against the live Supabase; that wakes arrive with the publishable key; real CPU use on the new account (Vercel Usage page, founder only); a real print through the new site.

## 3 December 2026: new Vercel account move reversed (decision H-23)

- **Changed** on `wip/2026-11-16-new-host-low-cpu`: `auto-print-v4.vercel.app` replaced by `autoprint-v4.vercel.app` in `apps/api/app/settings.py`, `apps/api/tests/test_shop_email.py`, `.github/workflows/maintenance.yml`, `e2e/run_live_e2e.py`, `scripts/ap_admin.py`, `ap_remote.py`, `ap_report.py`, `demo_1_create_test_shop.sql`; `scripts/set_vercel_env.py` restored from `main` (old project id); Windows app `ApiHost.Current` is the old address and `ApiHost.Retired` is now the second-account address, so a PC that saved it moves back. Low-CPU work kept. On `wip/2026-10-07-payments`, `scripts/set_vercel_env.py` reverted the same way.
- **Checked:** `dotnet test apps/desktop/tests/AutoPrint.Core.Tests --filter FullyQualifiedName~WakeChannelTests`: 8 passed (includes the address tests). `curl`: old `/health` 200; `/health/ready` 503 `database: failed` on both addresses (Supabase unreachable, not a Vercel problem).
- **Not verified:** `apps/api/tests/test_shop_email.py` was not run (it needs the local PostgreSQL on port 55432, which was not running); the change is the expected URL string only. `dist\AutoPrintSetup-4.0.8.exe` is stale (built with the second address) and not rebuilt. Nothing pushed or deployed; the Vercel CLI link (`.vercel/project.json`) still points at the new project until the founder relinks.
- 3 Dec, later: Vercel CLI relinked by the founder to `zodiacsuraj-5177s-projects/autoprint-v4` (`.vercel/repo.json`, checked); second project deleted (founder's word; its address now answers 404, checked with `curl`). Old site `/health/ready` still 503: Supabase not restored yet.
- 3 Dec, latest: the founder restored the V4 Supabase project (founder's word). Checked by the model with `curl` against `https://autoprint-v4.vercel.app`, a few minutes after the restore: `/health/ready` 200 `database: ok`, `/` 200, `/v1/shops/TST001` 200, `GET /v1/shop/me` with the shop key from `dist\SHOP_LINK.txt` 200. Right after the restore, the same checks gave 503 for a few minutes. **Not checked:** a full order run (`e2e/run_live_e2e.py`) was not repeated, and the link in `dist\SHOP_LINK.txt` still points at the deleted second-account address.

## 3 December 2026, evening: release of the low-CPU branch (founder: "do all these")

- **Optimizations not made (model's call, G-2):** caching `/v1/shops/{code}` would make "shop online" stale and the saving at pilot traffic is a few calls per customer; `/rates` is already cached 60 s in the browser; customer and dashboard polling already pause in hidden tabs; maintenance is hourly. Revisit only if Vercel Usage stays high after the low-CPU release (then: order page on wake signals, shop page CDN cache).
- **Test fix:** the full Python run failed 1 test: `test_db_pool.py::test_nothing_in_the_api_or_the_sql_depends_on_session_state` matched the English word "listen" in a docstring of `apps/api/app/wake.py` (the code uses HTTP, not PostgreSQL `LISTEN`). Docstring reworded ("subscribe"). So the 16 Nov branch was never fully green on Python; recorded here.
- **Checked before merge (once each):** `apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider`: 310 passed, 1 failed (above); after the fix `test_db_pool.py test_shop_email.py` 18 passed. `apps/web`: `npx vitest run` 83 passed; `npm run build` OK. `dotnet test apps/desktop/tests/AutoPrint.Core.Tests`: 180 passed, 7 skipped (real-printer tests).
- **Installer rebuilt (sub-agent):** `powershell -ExecutionPolicy Bypass -File apps\desktop\installer\build.ps1 -Version 4.0.8` from 72cdef4. `dist\AutoPrintSetup-4.0.8.exe` and `dist\AutoPrintSetup.exe` identical, 61,909,080 bytes, SHA-256 `29114e2f1663d615a7f4e307d803201e61d94336c26bea7340ae5f701725bb89`, ProductVersion 4.0.8. `AutoPrint.Core.dll` strings: `https://autoprint-v4.vercel.app` current, `https://auto-print-v4.vercel.app` only as retired. **Not verified:** not installed or run, not signed, installer contents not unpacked. Known: `AutoPrint.Core.dll` FileVersion is 4.0.4 (from `Directory.Build.props`), only the Desktop project says 4.0.8; harmless, not aligned. The only code change after the build is the docstring above (API, not in the installer).
- **Payments branch prepared (sub-agent, worktree `F:\Projects\AutoPrint-V4-payments`, commits 06c7dcd, f9ccc9f, not pushed):** migrations renamed to `0023_payment_states.sql`, `0024_online_payments.sql`; Windows app 4.0.9. Tests: API subset 68 passed 1 skipped; `supabase/tests/test_payments.py test_queue_and_retention.py` 35 passed; Desktop Release build OK. Run `apps/api/tests` and `supabase/tests` in separate pytest commands (two `conftest.py`). `git merge-tree` against the low-CPU branch: 7 small conflicts (`main.py` create_app needs both `finflow` and `waker`; `test_migrate_endpoint.py` keep 0024; `ShopApi.cs` keep payment filter and pass `res.Wake`; csproj take 4.0.9; three docs keep both). **Open defects for that merge:** payment capture / "I have paid" do not call `waker.send`, so a paid job can reach the shop up to 5 min late (eats into the G-18 15-minute AUTO fallback); payments' "shop online" check inherits the 420 s window. No 4.0.9 installer. Nothing tested on a merged tree.

### 3 Dec 2026, night: low-CPU release is live
- **Pushed** by the founder: `main` d61fd75..51ab1fa (the model's push failed: stale Git Credential Manager login). Vercel built it automatically.
- **Publishable key:** saved in the git-ignored `.env` as `AUTOPRINT_V4_SUPABASE_PUBLISHABLE_KEY`; added to Vercel production with `vercel env add` (checked with `vercel env ls`: project `zodiacsuraj-5177s-projects/autoprint-v4`). Then `vercel redeploy` of the push's deployment, aliased to `https://autoprint-v4.vercel.app`.
- **Defect found and fixed:** the H-23 revert restored `scripts/set_vercel_env.py` from `main`, which dropped the line that sends the publishable key; the line is back. Also: that script's guard reads `.vercel/project.json`, but this checkout is linked through `.vercel/repo.json` only, so the script would refuse to run as is (not changed; the key was added by hand).
- **Migration 0022 applied live:** `apps\api\.venv\Scripts\python.exe scripts\ap_remote.py migrate` printed "Applied now: 1, 0022_slow_heartbeat; the database now has 22 updates". This also proves the new build was serving (the old one did not contain 0022).
- **Checked with `curl` after the redeploy:** `/health` 200, `/health/ready` 200, `/v1/shops/TST001` 200. Note: `/openapi.json` on the live site is the website's fallback page, not the API description; do not use it as a build marker.
- **Not verified:** that a shop app actually receives `wake` on its poll and wakes on a new order (needs 4.0.8 installed and paired, then a test order). The waker is enabled only when URL, secret key, publishable key and the limiter secret are all set; the first three are confirmed on Vercel, the fourth is derived in `settings.py`.
- **GitHub Actions is turned off by the founder** (founder's word, 3 Dec). So `.github/workflows/maintenance.yml` (hourly sweep and file deletion) does not run, and neither do CI tests on push. Cleanup now happens only when a shop app checks in (`agent_poll` sweeps when due, then deletes at most 10 due files). If no shop PC is on, expired orders are not swept and files past their deletion deadline stay in storage until one checks in.

- **Founder's test, 3 Dec night:** founder installed 4.0.8 and sent a test order; "it worked perfectly fine" (founder's word; the model did not see the print or measure the time to wake).

## 3 December 2026: WhatsApp and third-party intake (H-24, G-45; design `docs/INTAKE_DESIGN.md`)

Branch `wip/2026-12-03-whatsapp-intake` (from `main` 372900b). Not pushed, not deployed.

**Shop app (sub-agent, `apps/desktop` only):** `JobSummary` gains optional `Source`, `SenderLabel`, `Note` (wire names `source`, `sender_label`, `note`; missing = web job; unknown source shows as "Other app"). `JobText.Source/Sender/Note/Flatten` (one line, control and invisible direction characters removed, note cut at 200 and sender at 60 without splitting an emoji). `Ui.AddOrigin` adds "**WhatsApp** · Ravi ··4821" and "Customer wrote: “…”" to the job card, the order card, each file row of an opened order (one line with tooltip) and the preview header; web jobs unchanged; text set as plain `TextBlock.Text`; no new styles or motion. Checked: `dotnet test apps/desktop/tests/AutoPrint.Core.Tests` 186 passed, 7 skipped, 1 failed: `ContractTests...JobSummary`, expected until `contracts/openapi.json` gains the three fields (server agent's file); 7 new `IntakeTests` pass. `dotnet build apps/desktop/src/AutoPrint.Desktop -c Release` 0 warnings. **Not verified:** not seen on a screen; not run against a server sending the fields.

**Setup guide (sub-agent):** `docs/pilot/WHATSAPP_SETUP.md`, 10 steps, sources cited (Meta developer docs, read 3 Dec 2026). Confirmed there: the shop number must not be on the WhatsApp app (or its chats are lost; coexistence only via a partner flow, so a separate number is recommended); 2 numbers before business verification; no App Review for own-business use; permanent token from a system user with `business_management`, `whatsapp_business_messaging`, `whatsapp_business_management`; the WABA must be subscribed to the app; incoming messages are free. **Correction:** the model told the founder that replies within 24 hours are free; Meta's page says that since 1 Oct 2026 they are charged after 1,000 free per number per month. **Unconfirmed** (listed in the guide): "Never" token expiry, receive limits before verification, Indian verification documents, payment method needed, privacy policy for Live mode, display-name approval, customer's ticks. **Open:** the site has no privacy policy page. Step 7 holds a placeholder for the admin command.

**Privacy page (model):** `apps/web/public/privacy.html`, a static page (no JavaScript, so Meta's checker can read it) at `/privacy.html`; Vercel serves files before its rewrites. States what is kept (file until printed; print choices; for WhatsApp: profile name, last 4 digits, note), the deletion rules of H-9/G-14/O-5, the processors (Vercel, Supabase, Meta), and that AutoPrint never sends WhatsApp messages. **Founder must add a contact email** (marked in the file) and review the wording before it goes live; it is a plain-language draft, not legal advice. Not checked in a browser.

**Server (sub-agent, commit d39dedf):** `apps/api/app/intake.py`, migration `0023_intake_channels.sql` (tables `ap.intake_channels` with `label`, `ap.intake_messages` keyed (channel, message id), no bodies or numbers; `ap.orders.source/sender_label/sender_note`; functions `intake_claim/record/release/create_order`; `agent_poll` = 0020 text plus `source`, `sender_label`, `note`; RLS on, revoked from anon/authenticated). Endpoints: `GET/POST /v1/intake/whatsapp` (404 unless all three `AUTOPRINT_V4_WHATSAPP_*` set; signature checked on the raw body before parsing; 1 MB body cap; PDFs only, others recorded `type_<x>`/`not_pdf`; media via Graph v21.0 with Bearer token, streamed and capped; 401/403/5xx from Meta treated as temporary so Meta retries; answers 200 or 503 `Retry-After: 30`). `POST /v1/intake/generic` (in the contract as `intakeGeneric`; `X-Intake-Token`; multipart parsed in-house because `python-multipart` is not a dependency; answers accepted/duplicate/ignored with the order's short code). Limits: 20 per sender per hour (HMAC of the number), 300 per shop per hour (model's choice). Caption parser: 38 cases. `httpx`/`httpcore` loggers set to WARNING so signed URLs never reach logs. `SupabaseStorage.write` added. `set_vercel_env.py` sends the three WhatsApp settings only when all three are in `.env`. Sender label format `Name ··1234` (U+00B7 twice).
- Checked: `pytest ... apps/api/tests/test_intake.py` 61 passed; full Python run 371 passed 1 failed (`test_queue_and_retention` expected key set, then updated; that file 6 passed); `dotnet test ... --filter ContractTests` 25 passed; contract and TS staleness checks passed.
- **Not verified:** nothing run against real Meta, Graph or live Supabase (payload shape, media host, `SupabaseStorage.write`); Meta's webhook time limit against the synchronous download. **Open:** the generic endpoint will likely hit Vercel's 4.5 MB request body limit (not measured; WhatsApp is not affected because the server fetches the file); `sender_label` and `sender_note` have no deletion rule; unknown `phone_number_id` only logged; a storage 4xx is retried as temporary. Sent back for fixes: founder commands go to the database directly (unreachable from the founder PC), and a claim stuck in `processing` after a crash would lose the order.

**Server follow-up (sub-agent):** founder commands through the API: `POST /v1/internal/intake-channel` (whatsapp_cloud or generic; generic returns its `apin_` token once, only the hash is stored), `GET /v1/internal/intake-channels[?shop=]`, `POST /v1/internal/intake-channel/{id}/disable`, all behind the maintenance token, out of the contract; `ap_remote.py intake-add-whatsapp|intake-add-generic|intake-list|intake-disable`; `ap_admin.py` shares the same SQL functions (`ap.intake_channel_add/list/disable`, edited into 0023 in place, which has never been applied live). New errors `channel_exists` (409), `channel_not_found` (404). Stuck claims: `ap.intake_claim` re-takes a `processing` row older than 5 minutes with no order; `ap.intake_create_order` writes the order id onto the claim in the same transaction, so a claim with an order is never re-taken (no second job).
- Checked (final code, once each): `apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` 377 passed; `... supabase/tests` 98 passed (sub-agent); `dotnet test apps/desktop/tests/AutoPrint.Core.Tests` 187 passed, 7 skipped; `apps/web` `npx vitest run` 83 passed, `npm run build` OK and `dist/privacy.html` present (model).
- **Open:** a crash between creating the order and submitting it loses that message's file (the draft order expires; never printed twice); no re-enable/delete/rotate command; nothing of this has run against the live site or real Meta.
- Setup guide step 7 filled with the real `ap_remote.py` commands; RUNBOOK section 10 added.

### H-25 (one AutoPrint number, routed by shop code): website and setup guide (sub-agent)
- `apps/web/src/whatsapp.ts` `whatsappLink(number, code)`: `https://wa.me/<digits>?text=<code>`, digits only, leading `00` dropped, 8 to 15 digits else null. Poster: when the shop answer has `whatsapp_number`, two 260 px QRs side by side (shop page "Scan to start"; WhatsApp "Send your PDF on WhatsApp" with "Scan, tap send, then send your PDF…"); stacked under 560 px; falls back to the single QR if the second fails; unchanged without a number. Shop page: a muted "Or send it on WhatsApp" link under the intro line while no file is picked. `styles.css`: `.poster-qrs`, `.poster-wa`, `.wa-link`.
- `docs/pilot/WHATSAPP_SETUP.md` rewritten for one number: four `.env` settings incl. public `AUTOPRINT_V4_WHATSAPP_NUMBER`; connect with `ap_remote.py intake-add-whatsapp --phone-number-id ID --label "AutoPrint WhatsApp"` (no `--shop`); business profile text "Send the shop code (e.g. ABC123) with your PDF. We don't reply here." (free: unconfirmed); customer section and tests for the three ways to give a code.
- Checked: `apps/web` `npx vitest run` 98 passed (15 new); `npm run build` OK (poster chunk 2.56 kB, main 231.50 kB). **Not verified:** not seen in a browser, poster not printed (fits A4 by estimate only), no phone scanned the QR; Meta business-profile facts not read.

### H-25: server routing by shop code (sub-agent; commit after 4bc8487)
- Migration 0023 (edited in place, never applied live): `intake_channels.shop_id` nullable (null = routes by code); `intake_messages.result` allows `held`; new `ap.intake_held` (one row per file waiting for a code: channel, message id, sender hash and label, caption without the code, object key, size, pages, sha256, `stored`, received/expires +1 h) and `ap.intake_sender_shop` (channel + sender hash -> shop, 1 h); functions `intake_hold_begin/hold_stored/sender_shop_set/get`; `intake_channel_list` gains `accepted_7d, routed_after_hold_7d, held_7d, held_now, expired_no_code_7d, code_texts_7d, ignored_7d`. RLS on, revoked from anon/authenticated.
- `intake.py`: code = 3 letters + 3 digits, any case, one optional space or dash, own word; valid only if the shop exists and `is_active` (there is no separate intake flag); two valid codes = none; all codes cut from the caption before settings and note. Shop-less channel: caption code, else sender's current shop, else hold (cap 20 per sender per channel, `held_full`). Release: one transaction per held file with `FOR UPDATE SKIP LOCKED` (test: 3 threads racing over 4 held files make exactly 4 jobs); triggered by a code text, a code caption, or a held file seeing the shop set meanwhile; a retried code message releases again. A held file the shop cannot take is deleted with that reason. Expiry `expire_held` runs in `run_maintenance_once` (answer gains `held_expired`, `held_failed`) and in the agent-poll cleanup (10 at a time).
- `whatsapp_number` on `GET /v1/shops/{code}` from public `AUTOPRINT_V4_WHATSAPP_NUMBER` (8 to 15 digits, and only when the three secrets are set; else null). `set_vercel_env.py` sends it (not sensitive) on its own; refuses an invalid value. `held_full` maps to `rate_limited`.
- Commands: `ap_remote.py intake-add-whatsapp --phone-number-id ID [--shop CODE] [--label TEXT]` (no `--shop` = AutoPrint's routed number); `intake-add-generic [--shop CODE] [--label TEXT]`; `intake-list` shows "by code" and the counts.
- **Checked by the model on the final code (once each):** `apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` 417 passed; `... supabase/tests` 98 passed; `dotnet test apps/desktop/tests/AutoPrint.Core.Tests` 187 passed, 7 skipped; `apps/web` `npx vitest run` 98 passed, `npm run build` OK. Sub-agent: `test_intake.py` 106 passed (40 new).
- **Open:** held files expire only when maintenance runs; **GitHub Actions is off**, so in production that is only when a shop app polls (every 5 minutes while any shop PC is on). With no shop PC on, a held file stays past its hour, and there is no 48-hour hard cap for held files yet (the privacy page promises 1 hour for unsent files and 48 hours at most). A photo or Word file with a code in its caption does not release held files. A shop made inactive between code and release deletes the held file. Nothing run against real Meta or live Supabase storage.

### Routing check against the founder's five cases (3 Dec 2026)
- Gaps found by reading the code and fixed: (a) a mistyped code after using shop A left A remembered, so the next file went to A; (b) a file whose caption had an unknown code or two codes fell back to the remembered shop; (c) a code written with a file was not remembered, so the next files without a code were held and lost. Now an unusable code forgets the remembered shop (`ap.intake_sender_shop_clear`, added to 0023, never applied live) and holds the file; a valid caption code is remembered 1 hour; text with an unusable code is recorded `ignored/unusable_code`.
- Checked: `apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider apps/api/tests/test_intake.py` 117 passed (11 new; two older tests changed to use a second sender, because a caption code is now remembered). Full suite not rerun (founder: limit testing).

### Privacy page live (3 Dec 2026, founder approved, H-28)
- Pushed `main` 372900b..89784d4: one commit, one file (`apps/web/public/privacy.html`), checked with `git log origin/main..main` and `git diff --stat` before the push. No WhatsApp code on `main`.
- Checked with `curl` about 60 s after the push: `https://autoprint-v4.vercel.app/privacy.html` 200 `text/html`, title "AutoPrint privacy policy", contains the contact email and "Ask us to delete your data"; `/health/ready` 200; `/v1/intake/whatsapp` 404 (the intake code is not deployed).

### H-26/G-47: WhatsApp replies with Confirm / Change / Cancel (sub-agent; committed on the WhatsApp branch)
- 0023 (edited in place, never applied live): `ap.intake_drafts` (expires_at within 24 h of created_at; RLS on), `intake_messages.result` allows `draft`, `reply`; `ap.intake_draft_begin` (cap 20 open per sender per channel, `drafts_full` -> `rate_limited`), `ap.intake_draft_stored`; `intake_channel_list` gains `drafts_7d, drafts_open, drafts_confirmed_7d, drafts_cancelled_7d, drafts_expired_7d`.
- States: PDF with shop -> `pending` + summary with buttons `ap:c:/ap:h:/ap:x:<uuid>`; Change -> `changing` (next text applies to the newest changing draft) -> `pending`; Confirm: one locked UPDATE plus order/document/quote/submit in one transaction, wake after commit; a refusal (busy, queue full, shop off, no prices) rolls back, draft stays `pending`; Cancel deletes the object; expiry 1 h after the last prompt, max 24 h; final-state rows removed after 30 days. Held files become drafts when a code arrives, never jobs, on WhatsApp. Generic channels unchanged (no replies).
- Replies: texts are constants in `apps/api/app/intake.py` (valid code, unusable code, two codes, no shop, shop known, held PDF, not a PDF, unreadable, locked, too large, summary with price, confirmed with pickup code, already sent, change, cancelled, expired, refusals). Sent to the incoming `from` only when the message is under 23 h 50 min old; a duplicate delivery does no work and sends nothing; send failures are logged as an HTTP status or exception type only.
- Cleanup runs in maintenance, on shop-app polls and at the start of every WhatsApp webhook (no GitHub Actions needed).
- Purge also blanks `sender_label` and `sender_note` and deletes the order's draft row.
- Checked: `apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider apps/api/tests/test_intake.py` 132 passed; full API suite once 442 passed, 1 failed (`drafts_full` missing from the error catalog; fixed; `test_contract.py` 15 passed afterwards; full suite not rerun, founder asked to limit testing); `supabase/tests` 98 passed.
- **Not verified:** nothing sent to real Meta; interactive/button payload shapes from documentation memory; webhook time with inline sends (10 s timeout each) against Meta's limit; reply charges after 1,000 per month not tracked.
- **Local runner** `scripts/whatsapp_local.py` (model): scratch database, API on port 8787 with local storage and only the WhatsApp settings from `.env` (every inherited `AUTOPRINT_V4_*` value dropped, so nothing live is reachable), shop TST001, routed channel for the test Phone number ID, Cloudflare quick tunnel, prints confirmed jobs. `scripts/setup_whatsapp_env.ps1` (founder's, made generic) fills the five `.env` settings.
- **Runner tried on the founder's Wi-Fi, 3 Dec night (model):** the API, scratch database, shop TST001 and routed channel start fine; the tunnel does not. The network's DNS (192.168.0.250/.251) does not resolve `api.trycloudflare.com` (it does resolve `region1/2.v2.argotunnel.com`), and outside DNS (1.1.1.1) is blocked for every name; TCP port 22 is blocked, 443 open. cloudflared `--protocol http2` fails the same way. A runner bug was found and fixed: the address pattern matched `https://api.trycloudflare.com` inside cloudflared's own error line, so earlier "callback URLs" were not real tunnels. The runner now retries 3 times and then says to use a phone hotspot. An SSH tunnel to Pinggy on port 443 was tried; the model's automatic empty-password login was refused by the tool's permission check, so that path is left to the founder. **Not verified:** the verify handshake through any public tunnel; anything with real Meta.
- **4 Dec 2026, about 00:00 (founder, with a browser assistant):** PC moved to a phone hotspot; runner started; Meta verified the callback URL and verify token and subscribed the `messages` field at 23:58:15 (founder's report; the model did not see the Meta page). The founder's phone was added as a test recipient. From this PC the model could not reach the tunnel (the network gives the tunnel name only an IPv6 address and the PC has no IPv6 route; a guessed IPv4 timed out), so outside reachability rests on Meta's successful verification. At 00:0x the runner's scratch database had no intake messages yet.
- **4 Dec 2026: tunnel fix (model, founder's request).** Founder saw Cloudflare 1033 on new tunnels and one that dropped after Meta's 23:58 verification. Runner changes in `scripts/whatsapp_local.py`: cloudflared with `--protocol http2 --edge-ip-version 4` (the hotspot hands out IPv6 names but this PC has no IPv6 route); cloudflared's error and connection lines shown (URLs and token-shaped text redacted); `/health/ready` checked through the tunnel for up to 60 s before the Callback URL is printed (the name is looked up with DNS over HTTPS when this PC's DNS cannot see it, then `curl --resolve`), else a clear error and the ngrok alternative; the tunnel is re-checked every 30 s with a loud "TUNNEL DOWN" banner; one line per WhatsApp request (method, path, status only; never the query, which holds the verify token) and one per stored message result; port can be changed with `AP_WA_PORT`.
- Checked by the model on the hotspot (port 8788, while the founder's old runner held 8787): cloudflared registered over IPv4/http2 (edge `maa01`), "Tunnel OK: /health/ready answered 200 through the tunnel", no down warning over about 70 s; stopped afterwards. **Not verified:** a webhook from Meta through the new runner; how long a quick tunnel stays up on this network.
- **4 Dec 2026, 00:2x:** webhook verified (GET 200 at 00:24:12, founder's report) but messages produced no POST. `GET /v25.0/2200677324218217/subscribed_apps` (WhatsApp account id from the founder) listed only Meta's "WA DevX Webhook Events 1P App" (2202427980234937), not AutoPrint. `POST .../subscribed_apps` with the `.env` token answered `{"success": true}`; a second GET lists "AutoPrint" (2496722897403018) and the Meta app. Token never printed. This is setup guide step 6.5 ("subscribe each WhatsApp account to the app"). Not yet verified: a POST reaching the runner after this.
- **4 Dec 2026, 00:30: no reply after TST001 — cause found.** Runner database (started 00:22) had no message row for the 00:28:12 POST, and the app's own log lines were invisible (the `autoprint.*` loggers had no handler under plain uvicorn), so the payload could not be inspected; a POST with no message for this number (for example an account alert) leaves no row. The Phone number ID matched (`GET /{waba}/phone_numbers`: one number, ..323, "Test Number", CONNECTED). A signed fake webhook ("TST001" from a made-up number) to a fresh runner on port 8788: summary `field=messages to=..323 (channel) messages=['text']`, `intake text shop_code`, reply **HTTP 401 code=190**; the token check then showed `190/463 Session has expired on 03-Dec-26 11:00 PST` (00:30 IST): the temporary test token expired.
- Fixes: `apps/api/app/main.py` logs one safe summary line per WhatsApp webhook (`ik.webhook_summary`: fields, message types, status values, error codes, receiving id's last 3 digits and whether it has a channel); `intake.py` logs every reply result (`whatsapp reply sent: text|buttons`, or `not sent: HTTP <s> code=<code>/<subcode> "<Meta message, digit runs masked>"`); the runner configures logging so these appear as `[api]` lines, and checks the access token at start (stops with "META REFUSES THE ACCESS TOKEN" and the fix); `scripts/setup_whatsapp_env.ps1 -TokenOnly` replaces only the access token (keeps the verify token Meta checked). Checked: `pytest apps/api/tests/test_intake.py` 132 passed; the fake-webhook run above; the runner's token check printed the 190/463 refusal.

### 4 Dec 2026: local WhatsApp prototype PASSED on the founder's phone (founder's report)
Through `scripts/whatsapp_local.py` on the Meta test number, from the founder's verified phone: shop code TST001 -> shop reply; PDF -> summary with buttons; Confirm -> jobs with pickup codes ZBSA and U6X7; Change -> "2 copies colour both sides" understood, price ₹32; Cancel worked. Taken on the founder's word; the model did not see the phone. Local only: scratch database, local storage, no shop app connected, nothing deployed.

### 4 Dec 2026: WhatsApp Phase 1 built (G-48), NOT deployed
- `main.py`: a webhook with no messages (delivery statuses, alerts) is answered 200 at once with one log line and no database work (each reply causes up to three of these). `intake.py`: a reply is tried once more after 0.4 s on a network error or HTTP 429/500/502/503/504, never after a refusal; `WhatsAppSender.check()` asks Meta whether the token works; `/v1/internal/status` includes it (`whatsapp.token` ok/invalid with Meta's code and a masked message), shown by `ap_remote.py status`. `set_vercel_env.py` accepts the `.vercel/repo.json` link (it refused to run before). Setup guide step 3: system user (Employee) with only `whatsapp_business_messaging` and `whatsapp_business_management`, `-TokenOnly` update, how to check.
- Shop app **4.0.9** (csproj, `App.Version`, manifest; `App.Version` had stayed at 4.0.4 since 4.0.4, so shops reported 4.0.4): `powershell -ExecutionPolicy Bypass -File apps\desktop\installer\build.ps1 -Version 4.0.9` -> `dist\AutoPrintSetup-4.0.9.exe`, 61,883,973 bytes, SHA-256 `b9b4c6722d549ff9e66f6cb0e3657aeddbab495bfbabbc0d19622064acf433b5`, ProductVersion 4.0.9, `AutoPrint.exe` 4.0.9.0. Not installed or run.
- **Checked (model, once each, final code):** `apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` **447 passed**; `... supabase/tests` **98 passed**; `dotnet test apps/desktop/tests/AutoPrint.Core.Tests` **187 passed, 7 skipped** (real-printer tests); `apps/web` `npx vitest run` **98 passed**, `npm run build` OK.
- **Not verified:** the WhatsApp label in the real shop app against a server sending WhatsApp jobs (unit tests only); Meta's webhook timeout against a large PDF on Vercel; anything live.

### 4 Dec 2026, night: code audit (read-only sub-agent; founder: "study complete software ... delete unnecessary complexity")
Nothing measured; rankings come from reading the code. Being applied now (low risk, test-covered, model's call under G-2): shop-app pairing polled every 3 s forever, even hidden (about 1,200 calls an hour per unpaired PC) -> back off; agent-poll cleanup ran about 9-10 extra round trips per check-in when nothing was due; dead pre-0019/0020 compatibility code (`to_jsonb(s)` colour flag serialises the whole shop row per lookup); a database lookup per WhatsApp webhook only for a log line; dashboard refresh 30 s although computers check in every 5 min; "Updates are delayed" after a single failed poll; pypdf imported at cold start; dead helpers; demo SQL scripts (demo_3 would mark a real TST001 job completed with fake printer evidence if run live).
**Left for the founder (not done):** remove the "one by one" fallback copy of each customer route (a broken limiter would then refuse customers instead of letting them in); slower customer status polling (up to about 450 calls per order while the tab is open); rates inside the shop answer (contract change); device check folded into the print-safety SQL functions (new migration, medium-high risk); remove `/v1/agent/enroll` and `ap_admin.py` (founder PC cannot reach the database); delete or keep the dead maintenance workflow (Actions off); send the wake signal after the response (measure first); database pool idle limit 30 s (measure the pooler first); HANDOVER.md has six "Next steps" lists and stale sections; ARCHITECTURE.md still says 10 s polling and cron every 5 min; decision G-4 superseded by G-44 but not marked.

### 4 Dec 2026, night: paid requests design (research sub-agent; nothing built)
`docs/PREPAID_PRINTS_DESIGN.md`. Recommendation: Razorpay Payment Links + Razorpay Route under one AutoPrint Razorpay account; each shop a linked account (bank or UPI, "created and activated immediately" per Razorpay docs); the job reaches the shop only after Razorpay's webhook, marked "PAID"; the shop's share is held until the job prints so a reject or failed print refunds automatically; about ₹0.74 per ₹30 UPI job (2% + 18% GST + 0.1% transfer). Blockers: conflicts with P-1 as written (AutoPrint becomes the gateway merchant, Razorpay holds the money); Route after RBI's Sept 2025 aggregator rules may need ₹40 lakh turnover or a self-declaration (unconfirmed); GST/TCS and 194-O need a CA. Fallback: each shop's own Razorpay account via Partner OAuth. Finding: the payments branch's `upi_direct` rail cannot give "already paid" (no free automatic UPI confirmation exists; UPI Collect for merchants ended in 2026). WhatsApp Confirm reply needs a Pay button; WhatsApp's own Payments API needs business verification (later). 8 open decisions listed in the file; sources and an unconfirmed list there.

### 4 Dec 2026, night: audit simplifications applied (sub-agent; commit 0afcc4d; not deployed)
- Shop app pairing: `Pairing.PollDelay` 3 s for the first 2 minutes of a code, then 20 s (was 3 s for the code's whole life, forever, even hidden); dashboard text now "will open within half a minute". Test `RobustnessTests.Pairing_polls_quickly_for_two_minutes_then_every_20_seconds`.
- Agent poll cleanup: a sweeping poll runs `delete_due_documents(limit=10)` then `ik.expire_due` (one EXISTS query; work only when due) instead of two full transactions. Test `test_poll_cleans_whatsapp_leftovers_through_the_cheap_check_only_when_it_sweeps`.
- Dead compatibility code removed: the `to_jsonb(s)` colour flag (now `s.color_enabled`, NOT NULL since 0020) and the pre-0019 payment re-read in submit (with its test).
- WhatsApp webhook summary no longer looks up the channel just for the log line.
- Web: dashboard refresh 90 s (refreshes at once when the tab is shown); "Updates are delayed" after 2 failed polls in a row (first-load failure still says "Could not reach AutoPrint" at once).
- `pypdf` imported lazily and the PDF thread pool created on first use: `python -X importtime -c "import app.main"` cumulative about 0.73 s -> 0.61 s (3 runs each; pypdf was about 125-129 ms).
- Removed: `main.not_implemented()`, web `secretHeader`/`shopKey`, desktop `ShopApi.EnrollAsync` (no callers; server `/v1/agent/enroll` kept), `scripts/demo_1..3_*.sql` and `supabase/tests/test_demo_scripts.py` (demo_3 marked a job completed with fake evidence). Earlier status lines that mention the demo scripts are history.
- **Checked (sub-agent, once each):** API `apps/api/tests` 349 passed; `supabase/tests` 95 passed (sum 444 = the earlier 447 minus 4 removed tests plus 1 new); desktop 188 passed, 7 skipped; web 98 passed and build OK. **Not verified:** the WPF app not run with the new pairing schedule; the web wording not seen in a browser. Installer 4.0.9 rebuilt afterwards (see below).
- Installer rebuilt after the pairing change (`build.ps1 -Version 4.0.9`, from 9110764's code): `dist\AutoPrintSetup-4.0.9.exe` = `dist\AutoPrintSetup.exe`, 61,884,921 bytes, SHA-256 `cc46ccbb31e32306f6af8ac7b327475fde4fa5462ee843800aea47b2ead97349` (replaces the earlier 4.0.9 build b9b4c672…). Not installed or run.

### 4 Dec 2026: WhatsApp Phase 1 DEPLOYED (founder approved, H-30); token expired, replies wait for a permanent token
- `scripts/set_vercel_env.py --keep-maintenance-token`: all settings "ok", the four WhatsApp ones included (names only printed).
- `main` d879c60 = `--no-ff` merge of `wip/2026-12-03-whatsapp-intake` (58 files; no payments-branch commits), pushed. Seen live: `GET /v1/intake/whatsapp` with a wrong verify token went 404 -> **403** about 50 s after the push; `/health/ready` 200.
- `ap_remote.py migrate`: "Applied now: 1 0023_intake_channels"; `status`: "Nothing pending". `ap_remote.py intake-add-whatsapp --phone-number-id 1482058641646323 --label "AutoPrint test number"`: routed channel `a5d2102d-8f6f-410d-9902-22657673dd63` (no shop, routes by code).
- **Blocker:** `status` says "WhatsApp: access token INVALID: code 190/463 ... Session has expired on 03-Dec-26 13:00 PST" (Meta's temporary test token; also confirmed with `WhatsAppSender.check`). Until the founder makes a permanent system-user token, live replies and PDF downloads fail (downloads answer 503 so Meta retries; nothing printed).
- **Not verified:** a real WhatsApp message reaching the live site (Meta's callback still points at the old tunnel); the live shop app 4.0.9 (installer not installed anywhere).

### 4 Dec 2026: permanent WhatsApp token live
- Founder put a permanent system-user token in `.env` (founder's word). Model checked it with Meta before sending (`WhatsAppSender.check` -> `ok`; token never printed), ran `set_vercel_env.py --keep-maintenance-token` (four WhatsApp settings "ok"), and redeployed by merging the wip branch into `main` (de09e56: docs and the script message only). `ap_remote.py status` said INVALID (old deployment) four times, then **"WhatsApp: access token OK (Meta accepted it)."** about 1 min after the push; "Nothing pending".
- `scripts/setup_whatsapp_env.ps1 -TokenOnly` final message now says: nothing changes in Meta; for the live site run `set_vercel_env.py`, redeploy, check `ap_remote.py status`; restart the local runner only when testing locally. Checked: PowerShell parser, 0 errors; not run (it asks for a token).
- **Not verified:** a real WhatsApp message to the live site; Meta's Callback URL still points at the old tunnel until the founder changes it.

### 4 Dec 2026, ~09:30 IST: live WhatsApp gets no replies — cause found (Meta asset assignment)
- Founder's report: TST001 at 09:31, 09:32, 09:33 IST and a 3 MB PDF got no reply; Meta callback verified, `messages` subscribed.
- `npx vercel logs --no-branch --environment production --since 4h --expand --json` (note: without `--no-branch` the CLI filters to the current git branch and returns nothing): every POST `/v1/intake/whatsapp` arrived and answered **200** (signature fine, so the app secret matches); processing worked (`intake text shop_code`; live `intake-list`: 3 code texts, 1 open draft for the PDF). Each reply: `whatsapp reply not sent: HTTP 400 code=10 "(#10) Viewer cannot access the provided Paid Message Account"`. The 403s in the log are GETs with a wrong verify token, not Meta.
- Token (`debug_token`, token never printed): SYSTEM_USER "autoprint-bot", app AutoPrint, never expires, scopes `whatsapp_business_management`, `whatsapp_business_messaging`, but **no target WhatsApp accounts**; `GET /{waba}/subscribed_apps` and `/phone_numbers` refused ("cannot be loaded due to missing permissions"); `GET /{phone_number_id}` works. So the system user was not given the WhatsApp account as an asset (setup guide step 3, "Assign assets").
- **Gap in the status check:** `ap_remote.py status` said "access token OK" because `WhatsAppSender.check` only reads the phone number, which works without the asset. It does not prove replies can be sent. Left open.
- Fix (founder, in Meta Business Settings): Users > System users > autoprint-bot > Assign assets > WhatsApp accounts > the account with the test number > Full control > Save. Then the model re-checks `subscribed_apps` with the same token; if it is still refused, generate a new token for the system user and run `setup_whatsapp_env.ps1 -TokenOnly` + `set_vercel_env.py` + redeploy.

### 4 Dec 2026: after the founder assigned the WhatsApp account to autoprint-bot — still code 10; status check fixed (not deployed)
- Founder's report: autoprint-bot has Full control of the WhatsApp account with the test number. Re-checked with the **same** token (never printed): `debug_token` still no target accounts; `GET /me/assigned_whatsapp_business_accounts` 200 with **0 accounts**; `GET /{waba}/subscribed_apps` still refused; `POST /{pid}/messages` with an empty recipient: 400 **code 10** "Viewer cannot access the provided Paid Message Account <waba>"; `GET /{pid}/whatsapp_business_profile` 400 code 10. So the assignment is not visible to this token: a new token must be generated after the assignment (and the system user's Assigned assets page should list the account `2200677324218217`).
- Status check (`WhatsAppSender.check`) now POSTs a message with an empty recipient (cannot be delivered) and reads the refusal: 190 -> `invalid`; 10, 200, 3, 100/33 -> `no_send_access`; any other 400 -> `ok`; other -> `error`. `ap_remote.py status` prints "access token OK, replies can be sent" or "CANNOT SEND replies" with the fix. Setup guide step 3 says to assign the account before generating the token. Commit b746228 on the wip branch.
- Checked: `pytest apps/api/tests/test_intake.py -k token_check` 2 passed (the local test PostgreSQL was off; database tests not run). The `no_send_access` case matches the live refusal above. **Not verified:** what Meta answers an empty recipient with a token that CAN send (assumed: a non-permission 400 such as 100 or 131009; check once the new token works); not deployed: the push to `main` was refused by the tool's permission check, so the founder must say "deploy" for it.

### 4 Dec 2026, ~11:30 IST: new token still code 10; status check deployed and proven live
- Founder generated a new token after giving autoprint-bot Full control of the "Test WhatsApp Account" (`.env` written 11:28). Model's checks with it (never printed): undeliverable send -> 400 **code 10** "Viewer cannot access the provided Paid Message Account 2200677324218217"; `GET /{pid}/whatsapp_business_profile` code 10; `GET /{waba}`, `/{waba}/phone_numbers`, `/{waba}/subscribed_apps` for **both** 2200677324218217 and 1117312587941074 -> code 100 (missing permissions); `GET /{system user}/assigned_whatsapp_business_accounts` 200, **empty**. Meta's send error names 2200677324218217 as the paying account for phone number ID 1482058641646323, so that account owns the number. Conclusion: the assignment the founder made did not reach account 2200677324218217 for this system user (probably the other account, or one in another business portfolio). Unverified: which account the founder assigned; the token cannot list accounts.
- Deployed (founder: "Deploy"): `set_vercel_env.py` (WhatsApp settings ok), `main` 750bb5b (merge incl. b746228). `ap_remote.py status` showed the new wording with an "ok" from the OLD deployment three times (the wording is local, the answer is the server's), then from the new one: **"WhatsApp: token works but CANNOT SEND replies: code 10 (#10) Viewer cannot access the provided Paid Message Account <n>"**. So the new check is proven live for the no-access case. Known: while an old deployment still serves, `status` can print "replies can be sent" from the old read-only check; wait for `npx vercel ls autoprint-v4` to show the new deployment Ready.

### 4 Dec 2026, midday: replies can be sent (same token, no redeploy)
- Founder assigned autoprint-bot Full control of "Test Messaging Account" **2200677324218217** (the account that owns phone number ID 1482058641646323; the earlier assignment was the other account). The token in `.env` was NOT regenerated (`.env` still dated 11:28); asset access applied to the existing token, as the founder expected.
- Model's undeliverable send with that token: 400 **code 100 "The parameter to is required"** (was code 10) = past Meta's permission check. This confirms the assumption of b746228 for the "can send" case: a non-permission 400 (code 100 without subcode 33) means `ok`. `GET /me/assigned_whatsapp_business_accounts` still returns 0 accounts, so that call is no evidence either way.
- Live (`main` 750bb5b, Vercel already had this token): `ap_remote.py status` -> **"WhatsApp: access token OK, replies can be sent (Meta checked a test send that cannot deliver)."**, "Nothing pending".
- **Not verified yet:** a real reply on the founder's phone from the live site (founder to test next).

### 4 Dec 2026, 11:37 IST: FIRST LIVE WHATSAPP-TO-PAPER PRINT (founder's report)
- On the live site (`main` 750bb5b), from the founder's phone to the Meta test number: `TST001` -> "You're printing at Amritapuri Engineering Building Campus Printer"; `DS_CaseStudy_Topics.pdf` (1 page) -> summary ₹2; Change, typed "2 prints" -> read as 2 copies, ₹4; Confirm -> pickup code **PGSW**; the shop printed it on real paper. Taken on the founder's word (the model did not see the phone or the paper). Vercel logs agree: 11:37:04 `intake text shop_code` + reply sent; 11:37:27 `intake whatsapp draft` + buttons sent (3.5 s with the PDF download); 11:37:39 `tap change`; 11:37:50 `settings_text` + buttons; 11:38:01 `whatsapp confirmed`, `tap confirm`, reply sent. Every request 200; status-only webhooks 0-1 ms.
- Root cause of the morning's code 10 (founder): autoprint-bot was first given "Test WhatsApp Account" 1117312587941074, but the test number belongs to "Test Messaging Account" 2200677324218217; now assigned there, the existing token works in `.env` and Vercel. Setup guide step 3 updated (assign the account that owns the Phone number ID; check under Messaging accounts; do not phone-test until `status` says "replies can be sent").

### 4 Dec 2026, afternoon: message polish (committed on the branch, NOT deployed; founder wants to see the wording first)
- "Summary appears twice": the Vercel logs show exactly **one** message per step (one `reply sent: buttons` for the PDF, one after the settings text). The second copy is WhatsApp's own quote of the summary in the customer's button-tap bubble; the server cannot remove it. Not changed. Unverified: the model did not see the phone.
- Final reply: "Sent to *{shop}*. Your code is *{code}*: show it at the counter. Pay at the counter." -> "Sent to *{shop}*. Your code is *{code}*: show it and pay at the counter." (`intake.TEXT_SENT`, test, `docs/INTAKE_DESIGN.md`). The summary line "Price: ₹4, pay at the counter" unchanged. Checked: `apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider apps/api/tests/test_intake.py` **137 passed** (local PostgreSQL started for it).
- Setup guide: section 10 costs corrected (AutoPrint replies since H-26; free 1,000 replies a month is about 200-250 orders, estimate); new section 12, moving to the founder's own SIM number. Payments design: Razorpay Route email draft (not sent).
- Cleanup advice given (not done, founder's call): see HANDOVER. Unverified: whether Business Settings' "Revoke tokens" revokes one token or all of a system user's tokens for the app.

### 4 Dec 2026: final-reply wording deployed (H-32)
- `main` f855de9 (merge; the only code change is `TEXT_SENT` -> "...: show it and pay at the counter."). `npx vercel ls autoprint-v4`: new deployment Ready; `/health/ready` 200; `ap_remote.py status`: "replies can be sent", "Nothing pending". Not seen on a phone.
- Removing autoprint-bot from account 1117312587941074 cannot be done with its token (`GET /1117312587941074/assigned_users` -> code 100; the token has no `business_management` and cannot see that account); the founder does it in Business Settings.

### 4 Dec 2026, afternoon: optional UPI "Pay ₹X" link (H-33) — built on the WhatsApp branch, NOT deployed (founder approves first)
- **Database** `supabase/migrations/0024_shop_upi_link.sql`: `ap.shops.upi_id` (CHECK name@bank) and `upi_link_enabled` (default false; CHECK it is off without a UPI ID); `ap.shop_settings` returns both; `ap.shop_upi_update(key hash, upi id, enabled)` (NULL = leave, '' = remove, which switches it off; logged as `shop.settings_changed`); `ap.order_pay_info(order id)` for the pay page (`open` = not draft/cancelled/expired and an accepted quote; `upi_id` only while the link is on). No function the live API calls changes its arguments.
- **API:** `GET/POST /v1/shop/settings` gain `upi_id`, `upi_link_enabled` (contract and TS client regenerated; `invalid_request` for a bad ID or the link on without one; SQL result `invalid_request` mapped). `apps/api/app/upi.py`: ID pattern and `upi://pay?pa=..&pn=..&am=..&cu=INR&tn=AutoPrint%20<code>` builder. `GET /v1/pay/{order id}` (`payInfo` in the contract; 60 per 10 min per address; `Cache-Control: no-store`): shop name, pickup code, `open`, and only while the link is on and the order open: `upi_id`, `total_paise`, `upi_uri`; unknown or malformed id -> 404 `order_not_found`.
- **Pay page** (website, `/pay/<order id>`, `apps/web/src/pages/PayPage.tsx`, loaded only on that route, 3.5 kB): ticket with the pickup code; "Pay ₹X with a UPI app" (the `upi_uri`); "Paying now is optional..."; fallback "If no UPI app opens": the UPI ID with "Copy UPI ID", amount and note, and a QR of the same `upi_uri` (existing `qrcode` library; screenshot and scan from the UPI app's gallery); closed order -> "This order is closed."; link off -> "Pay at the counter". First built as a server-rendered page, changed the same day because the copy button needs a script (the site's CSP allows no inline script) and installing a server QR library (`segno`) was refused by the tool's permission check.
- **WhatsApp:** after Confirm, a shop with the link on adds a second line "Or pay ₹X now by UPI: https://autoprint-v4.vercel.app/pay/<order id>". Read after the order is committed and never allowed to fail the reply (a database without 0024 gives the plain reply). The job never waits for payment.
- **Dashboard:** "Prices and shop details" gains "UPI ID" (optional) and "Pay link on WhatsApp": "Pay at the counter" (default) / "Also send a UPI pay link", with checks matching the server.
- **privacy.html:** new section "Paying by UPI (optional)"; the WhatsApp section mentions the link; date 4 Dec. RUNBOOK section 9 gains the shopkeeper's steps.
- **Payments branch:** migrations renamed `0025_payment_states.sql`, `0026_online_payments.sql` with references (commit 14cd9c5 on `wip/2026-10-07-payments`, worktree `F:\Projects\AutoPrint-V4-payments`). Tested after the rename (below).
- Checked (once each): `pytest apps/api/tests/test_intake.py test_shop_settings.py test_migrate_endpoint.py test_contract.py` 160 passed + contract regenerated then `test_contract.py` 15 passed; `apps/web` `npx vitest run` **101 passed** (3 new in `ShopDashboard.test.tsx`), `npm run build` OK, `tsc --noEmit` clean; `dotnet test ... --filter ContractTests` 25 passed; full `appspi\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider apps/api/tests` **353 passed**, `... supabase/tests` **95 passed**. After the pay page change: `apps/web` `npx vitest run` **105 passed** (4 new in `PayPage.test.tsx`), build OK; `pytest apps/api/tests/test_intake.py test_contract.py test_shop_settings.py test_migrate_endpoint.py` 161 passed; desktop ContractTests 25 passed.
- **Payments branch after the rename** (worktree `F:\Projects\AutoPrint-V4-payments`, its own code via `pytest.ini` pythonpath): API **233 passed, 6 skipped**; `supabase/tests` **129 passed**.
- **Not verified:** a real UPI app opening the link (Android Chrome from WhatsApp's in-app browser; iOS may not open generic `upi://`); whether UPI apps accept link payments with an amount to a personal (non-merchant) UPI ID (reports say some decline or warn; advise a merchant UPI ID); the page on a phone screen.

### 13 Dec 2026: UPI link opens the UPI app straight from WhatsApp; Word files answered (H-34) — built in a cloud session, NOT deployed

- **One tap to the UPI app:** the WhatsApp line "Or pay ₹X now by UPI: <link>" now carries `https://autoprint-v4.vercel.app/v1/pay/<order id>/open` (was `/pay/<order id>`). New endpoint `GET /v1/pay/{order_id}/open` (`apps/api/app/main.py`, not in the contract: a redirect, not JSON; same `pay-page` rate limit; `Cache-Control: no-store`; nothing recorded). For an Android browser it answers `302` to `intent://pay?pa=..&pn=..&am=..&cu=INR&tn=AutoPrint%20<code>#Intent;scheme=upi;S.browser_fallback_url=<pay page>;end`, so Android shows the UPI app chooser (GPay/PhonePe/Paytm/BHIM) with the amount and note filled in. Everything else goes `302` to the old pay page `/pay/<order id>`: iPhone, computers, WhatsApp's link-preview fetcher (user agent starting `WhatsApp`), the shop's link switched off, a closed or unknown order. Old messages with `/pay/<id>` links keep working. Helpers in `apps/api/app/upi.py` (`pay_link`, `pay_page`, `android_intent`, `opens_upi_app_directly`).
- **Word files (PDF only, H-34):** a WhatsApp document that is Word by MIME type (`application/msword`, `...wordprocessingml.document`) or by name (`.doc`, `.docx`) is ignored with reason `word_file` (was `not_pdf`) and the reply "Word files can't be printed yet. Please save it as a PDF and send that. / Word app: File > Save As > PDF. Google Docs: File > Download > PDF." Other non-PDF documents keep the old reply. Count: `SELECT count(*) FROM ap.intake_messages WHERE reason = 'word_file'`.
- **Razorpay:** nothing to remove on `main`; the Razorpay/FinFlow code lives only on the parked payments branch.
- **Checked:** full Python suite on PostgreSQL 17 (conda-forge build, port 55432): `python -m pytest -q -p no:cacheprovider` **444 passed, 6 skipped** (442 before the change + 2 new tests: `test_word_file_gets_save_as_pdf_steps_and_is_counted`, `test_pay_link_opens_the_upi_app_straight_from_whatsapp_on_android`). Note: on PostgreSQL 16 28 tests fail with "cannot subtract infinite timestamps"; the suite needs 17. Web unchanged (no web tests re-run).
- **Not verified:** a real Android phone. Specifically (a) that Chrome / WhatsApp's in-app browser follows a server redirect into `intent://` when the page was opened from a WhatsApp tap (expected for Chrome and Chrome Custom Tabs; unknown for other browsers), (b) that `S.browser_fallback_url` lands on the pay page when no UPI app is installed, (c) Samsung Internet and Firefox. Test before the pilot: send yourself an order on a shop with the link on, tap the link on an Android phone with GPay, then on one without any UPI app, then on an iPhone.

### 13 Dec 2026: pilot finalization: installer releases from GitHub Actions, download page, update notice, daily pilot numbers (G-50, G-51) — cloud session, branch `pilot/finalize`, NOT deployed

Built on top of the H-34 commit.
- **Found:** GitHub's "latest" release is **v4.0.6** (2 downloads), so the dashboard's "Download AutoPrint for Windows" button hands out the 10-second-poll app that used up Vercel's 4 h/month CPU in November. Checked with `gh api repos/P-Suraj/AutoPrint-V4/releases`. Fixed by publishing 4.1.0 through the new workflow (founder step).
- **Release workflow** `.github/workflows/release-desktop.yml`: on tag `v*.*.*` (or manual run with a version): checks the tag equals the csproj version, fetches portable SumatraPDF 3.6.1 from sumatrapdfreader.org and checks the same SHA-256 as `build.ps1`, runs `dotnet test`, installs Inno Setup with choco if missing, runs `build.ps1`, publishes the release (`AutoPrintSetup.exe`, the versioned copy, `.sha256.txt`) as latest, then HEADs the website's download URL. **Not run yet** (Actions is off on the repository; the proxy of the cloud session cannot read Actions settings). Not verified: that the Sumatra zip URL and the exe inside it match the hash (if not, the job stops before building, by design).
- **`desktop-check.yml`:** on pull requests touching `apps/desktop`: Windows build of the WPF app and the tests. Not run yet.
- **`maintenance.yml`:** hourly schedule removed, manual run kept (G-51).
- **Download page** `apps/web/public/download.html`, served at `/download` by a `vercel.json` rewrite to the static file (no function). Labels checked against the app ("Start AutoPrint when I sign in to Windows", "Print a test page") and dashboard ("Connect a computer"). Not checked in a browser.
- **Shop app 4.1.0:** `AutoPrint.Core/UpdateCheck.cs` + banner in `MainWindow` (Info style, "Download" opens the latest installer URL; hidden while a print is running). `App.Version` now reads the assembly's informational version; csproj `AssemblyVersion`/`FileVersion`/`InformationalVersion` follow `$(Version)`; `build.ps1` defaults to the csproj version. New `UpdateCheckTests` (13 cases) **pass on Linux** (`dotnet test ... -p:EnableWindowsTargeting=true --filter UpdateCheckTests`: 13 passed). Core and tests compile on Linux. **The WPF project could not be compiled here** (no Windows Desktop SDK on Linux): `desktop-check.yml` or a local build must compile it before release.
- **Migration 0025** (`ap.pilot_counters`, `ap.pilot_daily`, `ap.pilot_rollup_state`, functions `pilot_today`, `pilot_count_order`, `pilot_shop_day`, `pilot_whatsapp_day`, `pilot_rollup`, `pilot_days`). Called from the poll's sweep path and `run_maintenance_once` (both tolerate a database without 0025). `/v1/pay/{id}/open` counts a tap unless the user agent is a link preview (`upi.is_link_preview`). Founder endpoint `GET /v1/internal/pilot?days=N&recompute=bool`; script `scripts/ap_pilot.py` (table, summary against the 20/day goal, CSV in `dist/pilot/`).
- **Checked:** PostgreSQL 17.12 (conda-forge) on port 55432: `pytest supabase/tests` **100 passed** (5 new in `test_pilot_daily.py`); `pytest apps/api/tests` **351 passed, 6 skipped** after one fix (the first run failed `test_every_sql_result_code_is_in_the_error_catalog` because 0025 returned a new code `not_found`; changed to the existing `order_not_found`). New: `test_pilot_api.py` (2), a tap-count assertion in the pay-link test, `test_migrate_endpoint.py` now names 0025.
- **Not run:** `apps/web` vitest and build (no web source changed; only `public/` files and `vercel.json`).
- **Not verified:** the rollup's numbers against a real day of live data; its cost on the live database (expected one indexed row read per sweep, plus a few small queries per shop once a day).

## 13 December 2026, later: PR #1 (`pilot/finalize`) checked on the founder PC (Windows 11)

- **WPF build (what `desktop-check.yml` runs), locally:** `dotnet build apps/desktop/src/AutoPrint.Desktop -c Release` 0 warnings 0 errors; `dotnet test apps/desktop/tests/AutoPrint.Core.Tests -c Release` **201 passed, 7 skipped** (the skipped ones need `AP_REAL_PRINTER` / `AP_SUMATRA`). **CI itself has not run:** GitHub Actions is off for the repository (public API: no workflow run since 3 Nov 2026; only Vercel's preview check ran on PR #1). Founder must allow Actions (Settings > Actions > General) before the release tag works.
- **Database:** `pytest supabase/tests` **100 passed** (local PostgreSQL 17, port 55432).
- **API:** `pytest apps/api/tests` **350 passed, 1 failed, 6 skipped**. The failure was real: `/v1/internal/pilot` used `ZoneInfo("Asia/Kolkata")`, which raises `ZoneInfoNotFoundError` on Windows without the `tzdata` package (the earlier run was on Linux, which has system zone files). Fixed with a fixed `+05:30` offset (`IST` in `apps/api/app/main.py`; India has no daylight saving). After the fix `test_pilot_api.py` + `test_contract.py` 17 passed. Vercel is Linux, so the live site was probably not affected (not verified).
- **Web:** `npm ci`, `npx vitest run` **105 passed**, `npx tsc --noEmit` clean.
- **Release workflow read:** refuses a tag that differs from `<Version>` in the csproj (4.1.0), checks the SumatraPDF hash, runs tests, publishes, then HEAD-checks `releases/latest/download/AutoPrintSetup.exe`. Not run.
- **Vercel polling audit (sub-agent, read-only, code reading only; no request counts measured):** nothing polls too fast; PR #1 did not change polling (`git diff v4.0.9 -- apps/desktop` touches only update check, version, installer). Shop app: `AgentService.cs` 5 min with the realtime wake connected, 60 s without (12 or 60 requests/hour/shop); the wake websocket goes to Supabase, not Vercel; update check goes to `api.github.com` every 12 h. Customer order page (`OrderPage.tsx`): 2 s while printing, 4 s normally, 8 s after 2 min, stops on a final state and while the tab is hidden (about 900/hour while one is open). Dashboard 90 s, hidden-tab aware. No `crons` in `vercel.json`; `maintenance.yml` manual only. **Optional tune-ups, not done (feature freeze; founder to choose):** (1) order page 3 s / 5 s / 15 s instead of 2 / 4 / 8; (2) shop app retries an auth failure every ~8 s for ever (`AgentService.cs:189-192`, about 450/hour while unauthorised): cap at 60 s; (3) dashboard says "Updates by itself every few seconds" (`ShopDashboard.tsx:235`) but it is 90 s; (4) `orders.tsx` re-fetches orders already final; (5) pairing poll 3 s for the first 2 min could be 5 s. Unverified: whether the wake websocket connects from a shop network; `PrintOrchestrator.RecoverAsync` on idle rounds not read.
- **Pilot-day checklist:** `docs/pilot/PILOT_DAY_CHECKLIST.md` gains section 0 (13 Dec: gate, three-phone ₹1 merchant-UPI test, Word refusal, installer from /download, baseline before the poster, results table); the 6 Oct sections stay for printing. (A sub-agent reported writing a full replacement; nothing it wrote was on disk, so the model wrote section 0 itself.)
- **Not found:** the "UPI/PDF branch" the founder described (merchant code `mc`, per-order `tr`, dashboard accepting `upi://` QR text with a personal-VPA warning, per-shop pay-link switch, its own migration 0025, 448 API + 106 web tests) is not on GitHub, not in any local branch, worktree or stash, and no `upi-direct-pdf-only.patch` exists under F:\ or the user folders. PR #1 contains only the earlier H-34 commit 456d214. When it turns up, rebase it onto `pilot/finalize` and renumber its migration to 0026 (0025 is `pilot_daily`).

## 13 December 2026, night: release sequence stopped at CI (founder's list: push, CI, migrate, merge, tag)

- Done on the founder's OK: `git push origin pilot/finalize` (6208be8..de7eca3); `git push --force-with-lease=upi-merchant-direct:484ef24 origin upi-merchant-direct` (now 7e157c9).
- **CI on PR #1 FAILED** (first ever Actions run of `desktop-check`, run 49077237331 on de7eca3): "Build the shop app" passed, **"Run the tests" failed** (exit code 1). The same `dotnet test ... -c Release` passes on the founder PC (201 passed, 7 skipped), so some test depends on the PC (printers installed, time zone, timing, paths). Not yet known which: the job log needs a signed-in GitHub request; not read. Candidates read but not proven: `PilotGuardTests.The_installed_printers_of_this_pc_are_listed...` (reads the runner's real printers), timing-sensitive `RobustnessTests`. `UpdateCheckTests` use a fake HTTP handler (no network).
- No CI ran for `upi-merchant-direct`: it has no PR, and `desktop-check` runs only on PRs touching `apps/desktop` (that commit does not).
- **Stopped, as instructed:** migrate, merge and tag not done. Note for when it resumes: `/v1/internal/migrate` applies the migration files **bundled with the deployed site** (`apps/api/app/migrate.py`), so 0025 and 0026 can only be applied **after** the merge deploys; run `ap_remote.py migrate` again then. The new code guards its calls to the new functions (orders keep working in that gap); only saving a pasted business QR on the dashboard fails until 0026 is applied.
- **CI failure identified (founder read the log of run 49077237331):** `PageRangeGuardTests.A_valid_range_still_prints_and_reaches_the_engine_unchanged` expected Completed, got Uncertain. Re-run (49077641909, on 7466af0) also failed. Cause (from reading `FakeSpooler.cs`): with `stepMs: 20` the fake job shows PRINTING only between 20 and 80 ms after submit; a stall of over ~60 ms on the runner skips that phase, and the completion rule (needs PRINTING seen) ends it Uncertain. Fix: `Rig` takes an optional `stepMs`; this test uses 200 (PRINTING lasts 600 ms, the job ends in ~0.8 s, inside the 3 s wait). Not skipped. Locally `--filter PageRangeGuardTests` 27 passed, 1 skipped. Other tests use the same 20 ms fake printer and could flake the same way on the runner (not seen yet).
- **CI follow-up:** the range-test fix made that test pass on the runner, but run 49078142656 (with failures turned into annotations, readable without signing in) showed two more with the same cause: `WaitingJobTests.Removed_and_confirmed_gone_then_printed_again_exactly_once` and `OrchestratorRobustnessTests.A_refusal_of_the_sent_notice_does_not_abandon_the_watch` (Completed expected, Uncertain got). Fix for all: the test rig's fake printer default step 20 -> 100 ms (PRINTING visible 300 ms, not 60), the per-test 200 ms override removed; the short waits that a healthy fake job must fit in raised (failure-mode theory 400 ms -> 1.5 s, no-document theory 200 ms -> 1 s, `StuckAsync` 250 ms -> 1 s). No test skipped. Local: 201 passed 7 skipped (13 s, was 6 s); three concurrent runs all 201 passed.
- **CI follow-up 2:** with the 100 ms step, run 49078534221 still failed `A_refusal_of_the_sent_notice_does_not_abandon_the_watch` on the runner. Root cause: the fake printer ran on the wall clock, and on GitHub's 2-CPU runner (xUnit runs classes in parallel) a watcher's next look can come hundreds of ms late, after the fake job had already printed and left; any timed window can be missed. Fix: `FakeSpooler` gains opt-in `byLooks` (the job moves one step per look at the queue; the app's self-test keeps the timed behaviour); the test rig uses it with the step back at 20 ms. The larger waits from follow-up 1 are kept (harmless). Local: app build 0 warnings/0 errors; tests 201 passed 7 skipped; four concurrent runs all 201 passed.
### 13 Dec 2026, later: GPay/Paytm "use mobile number or scanner" warning; merchant code on the pay link (H-35, migration 0026; written as H-34/0025 before the rebase onto PR #1) — NOT deployed

- **Cause (founder saw it on a phone with the test ID `abcd@oksbi`):** since April 2024 NPCI has UPI apps block or warn on payments that start from a link or button to a **personal** UPI ID; links to verified **merchant** UPI IDs are allowed (source: dev.to/ezyupi "The upi:// link format", read 13 Dec 2026; not an NPCI document). `@ok...` IDs are personal GPay IDs. Not a bug in our link format.
- **Built:** migration `0026_shop_upi_merchant_code.sql` (was 0025 before the rebase): `ap.shops.upi_mc` (4 digits, needs a UPI ID), `ap.shop_upi_update` with a 4th argument (the 3-argument form still works and clears the code when it sets a new ID), `shop_settings` and `order_pay_info` return `upi_mc`. API: `POST /v1/shop/settings` accepts the text of the shop's business QR (`upi://pay?pa=...&mc=...`) as `upi_id` and saves its `pa` and `mc`; `ShopSettings.upi_mc` added (contract and TS client regenerated). Pay link: with a code it adds `&mc=<code>&tr=AP<first 16 hex of the order id>`. Dashboard: the UPI field takes the QR text, says when a merchant code is saved, warns that personal IDs get a warning, and the off-state note says to switch on only after a ₹1 test.
- **Per-shop switch:** the existing `upi_link_enabled` (off by default, H-33) is the switch; the rule is that it stays off for a shop until a ₹1 test from a real phone opens the UPI app with no warning (RUNBOOK). Pay at the counter, by scanning the shop's QR, is the fallback and the default.
- **Checked:** Python `pytest -q -p no:cacheprovider` **448 passed, 5 skipped** (PostgreSQL 17); web `npx vitest run` **106 passed**, `tsc --noEmit` clean, `npm run build` OK.
- **Not verified:** that a small-merchant ID from PhonePe Business / Paytm for Business / GPay for Business, with mc and tr, opens without a warning in every app (one developer report says PhonePe still blocked some merchant IDs). Only a real ₹1 test proves it. Note: `apps/web/package-lock.json` resolves from registry.npmmirror.com; cloud sessions had to rewrite it to registry.npmjs.org temporarily to install.

## 13 December 2026, evening: `upi-merchant-direct` rebased onto PR #1 (local branch, not pushed)

- Founder pushed `upi-merchant-direct` (2 commits on `main` 13b1fd4). Its first commit 45e4629 has the same patch id as 456d214 already in PR #1, so the rebase dropped it; only the merchant-code commit was carried (now 862f2bc on top of de7eca3).
- Conflicts resolved: `test_migrate_endpoint.py` (newest is now `0026_shop_upi_merchant_code`, test drops `ap.shop_upi_update(text, text, boolean, text)`), `HANDOVER.md` and this file (both sides kept).
- Migration renamed `0025_shop_upi_merchant_code.sql` -> `0026_shop_upi_merchant_code.sql` (0025 is `pilot_daily`). Neither is applied live, so no applied migration was edited.
- DECISIONS: there was no duplicate number: H-34 was the same line on both branches and H-35 existed once. Instead the merchant-code references in code and docs were retagged from H-34 to H-35 (the merchant-UPI decision); the direct-open references stay H-34. `contracts/openapi.json` and `schema.d.ts` regenerated (`scripts/export_openapi.py`, `npm run gen:client`).
- **Checked on this PC (Windows 11, PostgreSQL 17 port 55432), once each:** `pytest supabase/tests` **100 passed**; `pytest apps/api/tests` **355 passed, 5 skipped**; `npx vitest run` **106 passed**; `tsc --noEmit` clean; `npm run build` OK; `dotnet build ... AutoPrint.Desktop -c Release` 0 warnings 0 errors; `dotnet test ... AutoPrint.Core.Tests` **201 passed, 7 skipped**.
- **Not verified:** CI (Actions off); real phones; migrations 0024-0026 on the live database.

## 13 December 2026: released (founder's OK in chat)

- CI green: `desktop-check` run 49078887535 on 157c005 (founder confirmed in the browser; API showed `completed success`).
- `main` 13b1fd4 -> 6cb0eb1 (merge of PR #1, `pilot/finalize`) -> 62b03a8 (merge of `upi-merchant-direct`); pushed. Vercel production deployment Ready (42 s build, `npx vercel ls --prod`).
- `scripts/ap_remote.py migrate`: "Applied now: 2: 0025_pilot_daily, 0026_shop_upi_merchant_code. The database now has 26 updates." (0024 was already applied on 4 Dec.)
- Tag `v4.1.0` on 62b03a8 pushed; `release-desktop` builds the installer (result below when checked).
- Tooling gotcha: `scripts/ap_remote.py` reads `.env` next to its own repo root; run it from `F:\Projects\AutoPrint-V4`, not from a worktree (a worktree copy fails with FileNotFoundError). Unauthenticated GitHub API is 60 requests/hour per address: polling a run every 30 s used it up; read the run page instead.
- **Release checked (13 Dec):** release-desktop finished within ~5 min of the tag. `releases/latest` -> `v4.1.0`; `releases/latest/download/AutoPrintSetup.exe` downloads (61936953 bytes); `AutoPrintSetup-4.1.0.exe.sha256.txt` present (SHA-256 6c95623c...). `https://autoprint-v4.vercel.app/download` HTTP 200, its button points at `releases/latest/download/AutoPrintSetup.exe`. **Not verified:** installing 4.1.0 on a PC; the "update ready" notice in a running 4.0.9 app (4.0.9 has no update check, so 4.0.9 shops must reinstall from /download).
