# Handover: where AutoPrint V4 stands (6 October 2026)

Written so work can resume in a new session with no memory of this one. Read this first, then `docs/IMPLEMENTATION_STATUS.md` (detail and evidence), `docs/DECISIONS.md` (what is frozen), `docs/RUNBOOK.md` (operating a shop).

## 0. CURRENT STATE (read this first; updated 8 Dec 2026)

- **8 Dec: Android app 1.0.0 ready to build** on `wip/2026-12-08-mobile-app` (local, not pushed): `apps/mobile`, talks to the live site, no server change. Founder steps in order: `docs/MOBILE_APP_RELEASE.md` section 2 (approve + deploy the privacy page section; check Play account type; `npx eas-cli build --profile preview` and try on a phone; production `.aab`; Play Console). Never yet run on a phone.
- **8 Dec: Razorpay prepaid orders, TEST MODE, built** on `wip/2026-12-08-razorpay` (local, not pushed, not deployed; contains the merged October payments branch and migration 0027, never applied live). Everything is in `docs/RAZORPAY_TEST_MODE.md`; evidence in the status file. Founder's next steps, in order: (1) approve the customer and shopkeeper messages (list in the status file / the final report); (2) fill `[Founder to fill: registered business name and address]` in `apps/web/public/privacy.html`, `terms.html`, `refunds.html`; (3) start `cloudflared tunnel --url http://127.0.0.1:8000`, create the Razorpay test webhook at `https://<tunnel>/v1/webhooks/razorpay` with events `payment_link.paid`, `payment_link.expired`, `payment_link.cancelled`, `refund.processed`, `refund.failed`, put its secret in `.env` as `RAZORPAY_WEBHOOK_SECRET`; (4) real test-mode payment and refund with `scripts\razorpay_local.py` ("Try it" in that doc); 8 Dec: no tunnel on Wi-Fi; on the hotspot the tunnel started but this PC could not resolve its name within 60 s. Paused by the founder; next time ask which way to go on (rerun as is / allow the DNS-over-HTTPS check / reset the network). Founder checked the mobile app UI on 8 Dec and found it good (founder's word). Live use needs Route and a fixed outbound IP first.

- **8 Dec evening: Razorpay PREVIEW** (founder's OK, option A): branch `preview/razorpay-test` pushed (one clean commit on `main`), Vercel preview built, 12 Preview variables set for that branch only. Waiting for the founder's new Supabase project (3 variables, bucket, `_combined.sql`) and the bypass secret; then redeploy, `scripts/razorpay_preview.py check / migrate / setup / webhook`. Details: `docs/RAZORPAY_TEST_MODE.md` "As built". Production untouched.

- **11 Dec: README rebuilt** on this branch, **pushed by the founder's OK 11 Dec** (branch only; `main` and production untouched; Vercel may build a preview for the branch): artwork in `docs/readme/`, generators in `scripts/readme/` (how to re-run is in each file's header). Pilot photos: originals in `On_ground/` are git-ignored; only the blurred copies are committed. Founder said push (11 Dec); photo consent is his call. The README shows on GitHub's front page only after this branch reaches `main`. Details: status file, 11 Dec section.
- **Live** (`https://autoprint-v4.vercel.app`, `main` d879c60, 4 Dec 2026): website, WhatsApp ordering Phase 1 (H-24..H-30, G-45..G-48), migrations 0001-0023, `privacy.html`; routed WhatsApp channel `a5d2102d-...` for the Meta test number. Vercel Hobby, Supabase free. GitHub Actions off. The local runner is no longer needed (founder, H-30).
- **WhatsApp LIVE and proven (4 Dec, 11:37 IST):** first WhatsApp-to-paper print, pickup code PGSW, on the Meta test number (status file). autoprint-bot must hold the account that OWNS the number (2200677324218217 for the test number).
- **Final-reply wording deployed** (`main` f855de9, H-32).
- **UPI pay link LIVE (H-33, `main` b43505d, migration 0024 applied, 4 Dec):** all shops off by default. **Founder reported 4 Dec: "upi worked"** (founder's word; which phone, app and fallback were used was not reported, so iPhone / copy / QR stay unverified). How it was tested: on TST001's dashboard set the UPI ID and "Also send a UPI pay link", then WhatsApp TST001 + PDF + Confirm, open the link, pay ₹1-2 (Android first, then iPhone: copy UPI ID / QR from gallery). If the UPI app declines a personal UPI ID, try a merchant UPI ID. Logs: `npx vercel logs --no-branch --environment production --since 1h --expand --json`.
- **Next, in order:** (1) founder approves the wording -> deploy; (2) shop PCs get `dist\AutoPrintSetup-4.0.9.exe`; (3) own SIM number: `docs/pilot/WHATSAPP_SETUP.md` section 12; (4) token rotation later at a quiet time (H-32); founder removes autoprint-bot from 1117312587941074 in Business Settings; (5) Razorpay email (draft at the end of `docs/PREPAID_PRINTS_DESIGN.md`), payments otherwise paused (H-30, H-31). Logs: `npx vercel logs --no-branch --environment production --since 1h --expand --json`. Rollback: Vercel Instant Rollback; `ap_remote.py intake-disable --channel <id>`.
- **Payments:** set aside by the founder (H-30); design kept in `docs/PREPAID_PRINTS_DESIGN.md`.
- **Other branches:** `wip/2026-10-07-payments` (not deployed; its migrations must become 0024 and 0025 and its app 4.0.10).
- Sections 1 to 8 below describe the state of 6 Oct 2026 and are kept as history; the dated sections further down are newer. Evidence for everything: `docs/IMPLEMENTATION_STATUS.md`.

## 1. What AutoPrint V4 is
A customer sends a PDF from a phone (no account); the shopkeeper approves it in a Windows app; the app prints it on the shop's own printer. V4 is a fully separate project from V3 (`F:\Projects\Printer automation`), which must never be modified, deployed over, or connected.

| Thing | Where |
|---|---|
| Code | `F:\Projects\AutoPrint-V4`, GitHub `P-Suraj/AutoPrint-V4`, branch `main` (see `git log` for the latest commit) |
| Live site | https://autoprint-v4.vercel.app on the original Vercel account (zodiacsuraj, project `prj_XTCCEAjd8cPiwuLoeRqSOqAJc2jh`). A move to a second account (`auto-print-v4.vercel.app`, 16 Nov 2026) was reversed by the founder on 3 Dec 2026 (decision H-23, recorded on branch `wip/2026-11-16-new-host-low-cpu`); `scripts/set_vercel_env.py` targets the original project again. |
| Database and file storage | Supabase project `qgiutwhmqidnkcwbeuls` (Mumbai), schema `ap` |
| Test shop | `TST001` ("AutoPrint Test Shop"): customer page `/s/TST001`; shopkeeper link is in `dist\SHOP_LINK.txt` (git-ignored) |
| Windows app | `apps/desktop`; installer `dist\AutoPrintSetup-4.0.0.exe` (git-ignored; rebuild with `apps\desktop\installer\build.ps1`) |

## 2. What is built and working (evidence in IMPLEMENTATION_STATUS.md)
- **Database** (`supabase/migrations/0001..0013` and later; 0001 to 0009 applied live, **0010 and later not yet applied live as of 6 Oct evening**; check with `scripts/ap_report.py`, which says when 0011 is missing): orders, jobs, print attempts, devices, pairings, shop logins, rate limits, shop emails; every business rule is a PostgreSQL function returning `{"result": code}`. Separate state machines for order, payment, job and print attempt. A job is never printed twice automatically; anything uncertain goes to a human (`needs_attention`).
- **API** (`apps/api`, FastAPI on Vercel): customer routes (order secret header), shop-app routes (device id and secret headers), shopkeeper dashboard routes (`X-Shop-Key`), founder routes (`X-Maintenance-Token`: migrate, maintenance, shop-login, shop provisioning, report).
- **Customer web** (`apps/web`, React, Vite): scan or open `/s/CODE`, or type the 3-letters-3-digits code on the home page (typo-tolerant; remembers last 5 shops); upload, options, price estimate, submit, live status. Wording says "Sent to printer", never "Printed" (decision O-8).
- **Shopkeeper dashboard** (`/shop#key=...`): private-link login; type the code shown by the Windows app to connect a computer; list and disconnect computers. The `shop_logins.method` column reserves `phone` and `email` for later sign-in methods.
- **Windows app** (`apps/desktop`, C# .NET 8, WPF): pairing screen with code, queue cards, Preview (built-in Windows PDF viewer), Approve/Reject, needs-attention actions, printer picker with test page, tray icon, single instance, start at sign-in option, offline/online dot. Core: SQLite journal written before printing, never reprints, recovery reports uncertain, SumatraPDF portable (hash-checked) as engine, native winspool queue observer.
- **Installer**: Inno Setup, per-user, no administrator, self-contained, 59 MB, publisher "Suraj Pandavula", not signed.
- **Founder tools** (through the live API because this PC cannot reach the database ports): `scripts/ap_remote.py`, `scripts/ap_report.py`.
- **CI**: `.github/workflows/maintenance.yml` (every 15 minutes).

## 3. Test status at the last run
- Python: 219 passed (`apps\api\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider`; needs the local test PostgreSQL, see section 6).
- Desktop: 58 passed, 3 skipped (`dotnet test apps/desktop/tests/AutoPrint.Core.Tests`; the skipped ones need `AP_REAL_PRINTER` and `AP_SUMATRA`). With those two set to the virtual printer, the 2 real-spooler tests also pass (60 of 60, the live end-to-end test excluded).
- Web: 39 unit tests pass (`npx vitest run`); typecheck and build pass. The 6 Playwright tests pass against the production build served with the `vercel.json` headers.
- Whole chain on the live site, virtual printer: PASS on 6 Oct (`e2e/run_live_e2e.py`): customer sees "printing" about 2.4 s and "completed" about 5.9 s after submit. **Not re-run after the review fixes of 6 Oct** (see IMPLEMENTATION_STATUS.md, "Review fixes").

## 4. What is NOT verified (be honest about this)
- **Physical printing, in any form.** The Kyocera TASKalfa 3212i is installed but was offline and untouched. The completion rule (v2, migration 0006) was derived on a virtual printer and is **provisional**. Open risk: if a real driver never reports PRINTING, no job would ever auto-complete and decision F-8 needs the founder.
- Duplex and colour output on paper; failure signals (jam, paper out, offline, cable pulled, power off).
- Real phones (only browser emulation was used); the WPF windows driven with a real queued job (the founder started testing this); upgrade over an older install; a clean PC without .NET; the "start at sign-in" option; a reboot; a 24-hour soak.
- Defender: the installer scan showed no detection; the file is unsigned so SmartScreen will warn. Not tested on other antivirus products.
- Cold-start latency of the Vercel function; 7 npm advisories (the audit endpoint was unavailable); Vercel Hobby terms for commercial use; retention proven live past a real window.
- Per-address rate limits exist (migration 0008) but were not flood-tested live, and the address values the host passes were not compared with a real customer address.
- The review fixes of 6 Oct are tested locally only: not deployed, migration 0010 not applied live, no new installer built, the new Content-Security-Policy header not seen on the live site (the upload to Supabase Storage under it is untested).

## 5. Next steps, in suggested order
0. **Ship the review fixes:** commit and push (deploys the site), apply migration 0010 through `/v1/internal/migrate`, then on the live site send one PDF from `/s/TST001` (proves uploads work under the new Content-Security-Policy) and re-run `e2e/run_live_e2e.py`. Build a new installer (bump the version) so shops get the desktop fixes.
1. **Founder action:** add GitHub repository secret `AUTOPRINT_MAINTENANCE_TOKEN` (value of `AUTOPRINT_V4_MAINTENANCE_TOKEN` in `.env`) so the cleanup workflow works.
2. **Founder test** following `docs/TEST_THE_WINDOWS_APP.md`; collect wording, speed and warning-text feedback.
3. **Physical certification (Phases 1, 6, 8)** when at the shop: 30 to 50 real prints, duplex and colour, every failure drill, record which flags the real driver raises, re-validate or change the completion rule. This gates any "Printed" wording and any payments.
4. Phase 7 leftovers: timed clean-PC install, reboot test, 24-hour soak, retention proven live, purge-on-request script, counter poster generator.
5. Customer side: done (rate limits, installable site, wording "Sent to printer. Collect it at the counter."). Still to check: run `GET /v1/internal/whoami` to confirm real addresses reach the limiter.
5b. Switch on email sign-in for shopkeepers (steps in IMPLEMENTATION_STATUS.md, section "Items 3 and 4 work"); it is built but needs the Supabase dashboard settings and the publishable key.
6. Code signing route decision (`docs/DESKTOP_DISTRIBUTION.md`): unsigned for the first pilot shops; report each build to Microsoft; buy a certificate when shops install without the founder.
7. Phase 9 payments via FinFlow (not started; blocked on physical certification and the founder's O-2 decision: no payments before certification). Phase 10 validation.
8. Business questions kept in the background (not yet answered): adoption baseline (time about 20 real WhatsApp or email jobs at the pilot shop), ads versus fees, why competitors are not everywhere, distribution.

## 6. How to work on it
- Shell is Git Bash plus PowerShell on Windows 11. `dotnet` is at `C:\Program Files\dotnet` (add to PATH in Git Bash). Node at `C:\Program Files\nodejs`. Python venv at `apps\api\.venv`.
- Local test database: PostgreSQL 17 at `F:\Projects\AutoPrint-V4\.localdb\data`, port 55432. It was stopped once by the system for low memory. Start: `"C:\Program Files\PostgreSQL\17\bin\pg_ctl.exe" -D .localdb\data -o "-p 55432 -c listen_addresses=127.0.0.1" -l .localdb\pg.log start` (it can look hung with `-w`; the server is usually already up). Tests create and drop their own databases.
- Secrets live only in the git-ignored `.env` and the Vercel project environment. **Never print or commit them.** Vercel applies environment changes only to new deployments: redeploy after any change. The Supabase database ports are not reachable from this PC, so use the founder API tools, not `psycopg2`, for live data.
- Tooling gotchas seen this session: the Bash tool failed on heredocs containing apostrophes (write files with the Write tool); the Edit tool needs a prior Read for files outside the working directory.
- Contract files are generated: after changing the API run `scripts/export_openapi.py` and `npm run gen:client` in `apps/web`; stale-file tests enforce this.
- Releases: bump the version in `AutoPrint.Desktop.csproj`, run `installer\build.ps1 -Version x.y.z`, publish the SHA-256 with it.

## 7. Machine changes on the founder PC (clean up when finished)
- Virtual printer **AutoPrint-Spike-PDF** and its port file `spikes\_out\spike_out.pdf`; one orphan spooler job may remain. Remove with `Remove-Printer` and `Remove-PrinterPort`.
- The local PostgreSQL data directory `.localdb` (git-ignored).
- .NET 8 SDK (winget). Inno Setup 6 was already present.
- The founder may have the **AutoPrint app installed on this PC** (computer name `P-SURAJ`, paired to TST001, data in `%LOCALAPPDATA%\AutoPrintV4`). Uninstall from Settings, Apps. The test installs made by Claude were removed.
- Test data on the live database for shop `TST001` (completed, cancelled and expired orders; revoked `E2E-TEST-PC` devices; shop logins labelled `e2e-run`, `probe` (revoked) and `founder-test`).
- V3's `%LOCALAPPDATA%\AutoPrint` folder was touched once by a log line that was deleted; V3 data is intact.

## 8. Rules the founder set (do not break)
- Never modify, deploy over, or connect to V3. Never print or expose secrets. Do not ask the founder for a Vercel token (the machine is logged in).
- Free resources only: no credit card, no paid always-on host.
- Keep it fast and smooth; efficient in both speed and cost. Report honestly: no claim without evidence, mark anything unverified.
- Adoption bar: AutoPrint must be at least 50% more efficient than WhatsApp or email for both student and shopkeeper.
- Claude Code runs on the founder laptop; if it sleeps, work pauses. Cloud sessions cannot reach the printer or local files.

Migration 0009 is applied live (6 Oct 2026); email sign-in stays inactive until the Supabase settings and the publishable key are added. Migration 0010 (email sign-ins expire after 30 days and are revoked with their address) is written and tested locally, not applied live.

## CURRENT STATE on 7 October 2026: read this before anything else

(Sections 2 to 5 above describe 6 October and are partly out of date: test counts, installer version and "next steps" are superseded by this section. Evidence for everything here is in `docs/IMPLEMENTATION_STATUS.md`, the sections dated 7 October.)

- **`main` is deployed (7 October, merge commit `0603216` and later):** security-review fixes, customer routes in 1 or 2 database round trips, the website changes, and the source of Windows app 4.0.4. Seen live: only that the new `/v1/internal/status` route exists. **Not checked live: anything else.**
- **Live database: all 19 migrations applied** (0010 to 0019 by the founder on 7 October 2026 at 04:05 UTC with `ap_remote.py migrate`; `status` afterwards: "Nothing pending"). The Claude session is refused every call that uses the maintenance token, so only the founder can run `status` and `migrate`.
- **Windows app 4.0.4:** `dist\AutoPrintSetup-4.0.4.exe` (SHA-256 next to it and in the status file). Not yet installed anywhere. The founder's installed copy is older and was set to Microsoft Print to PDF.
- The founder gave the model freedom to decide features (G-2), with "do not over-engineer". Decisions taken under it are G-3 to G-8 in `docs/DECISIONS.md`. **Payments are deliberately not started (G-7).**
- The non-payment software build is complete as far as it can be without a real printer, a real phone and the founder's live checks. What remains is checking, not building.

### Next steps, in order (all for the founder; `PY` = `apps\api\.venv\Scripts\python.exe`)
1. DONE 7 October: `PY scripts\ap_remote.py status`.
2. DONE 7 October: `PY scripts\ap_remote.py migrate` (10 applied, then "Nothing pending").
3. DONE 7 October: `PY e2e\run_live_e2e.py` PASS on the new code and database (completed 11.2 s after submit). Still to do: send one PDF from a real phone at `https://autoprint-v4.vercel.app/s/TST001`.
4. Install `dist\AutoPrintSetup-4.0.4.exe` over the installed copy, open Settings, **choose the real printer**, press "Print a test page" (and "Test the colour printer" if there is one), then follow `docs/TEST_THE_WINDOWS_APP.md`.
5. Add the GitHub secret `AUTOPRINT_MAINTENANCE_TOKEN` (the cleanup workflow fails until then); in Supabase set the `print-documents` bucket to 25 MB and `application/pdf` only.
6. Physical certification at the shop with `docs/pilot/` (30 to 50 real prints, duplex, colour, failure drills, record what the real driver reports). Until then the page says "Sent to printer", never "Printed".
7. Phase 7 leftovers when a spare PC is at hand: clean-PC install timed, reboot, 24-hour soak.
8. If anything fails in steps 1 to 4, paste the exact output into a new session; the model can fix code but cannot see the live system.

### Known and left open (details in the status file)
Not load-tested after the round-trip change (`e2e/load_test.py` not re-run); latency on the live pooler not measured; the live PostgreSQL version not checked (the quote statement needs 12 or newer, else it falls back); Settings window scrolls on a 1366 x 768 laptop; the colour test page is black only; the dashboard's offline threshold is a copy of a server setting and trusts the browser clock; a locked PDF uploaded after the 3 s check limit is refused only by the server and that path has no test; finalize could save one database round trip; the docstring of `supabase/tests/test_queue_and_retention.py` still says "0014 to 0018".

### Working notes from this session
- Sub-agents sharing the local PostgreSQL can exhaust its connections ("too many clients already"): re-run that test alone before believing a failure.
- `test_migrate_endpoint.py` asserts the newest migration (now `0019_submit_answers_with_payment`); update it when adding one.
- `vite preview` compresses by itself; do not add a compression plugin (it made the production build blank locally on 6 October).
- Browser tools: `E2E_TOOL=walk E2E_OUT=<folder>` (screenshots at 320, 360, 412 px, dashboard included) and `E2E_TOOL=perf` (production build, slow-phone profile) through `e2e/run_web_e2e.py`.
- The founder asked on 7 October not to spend tokens on unnecessary testing: test what a change touches, once.
- A V3 `F:\AutoPrint\AutoPrint.exe` was running on this PC during the session. Leave it alone.

## AFTER THE WALKTHROUGH, 7 October 2026 evening: read this too

The founder asked for six things (H-1 to H-6 in `docs/DECISIONS.md`). Five are built on branch **`wip/2026-10-07-shop-settings-multi-file`**, tested locally only (evidence: the last section of `docs/IMPLEMENTATION_STATUS.md`). `main` and the live site are unchanged. H-6 (email sign-in) was left alone on his word.

Built: the shopkeeper sets name, prices and colour on or off on the dashboard (migration 0020); several files per order with their own settings; search on the Requests tab and order totals in Windows app 4.0.5 (`dist\AutoPrintSetup-4.0.5.exe`); a download button for the installer on the dashboard.

### Next steps, in order (for the founder; `PY` = `apps\api\.venv\Scripts\python.exe`)
1. Say "deploy" to a model session (it merges the branch into `main` and pushes; the site deploys by itself), or do it yourself: `git checkout main`, `git merge wip/2026-10-07-shop-settings-multi-file`, `git push`.
2. `PY scripts\ap_remote.py migrate` (applies 0020), then `PY scripts\ap_remote.py status` should say nothing is pending. Until this is run the site works as before, but the dashboard's price panel cannot load.
3. Publish the installer so the dashboard button works: GitHub, the repository, Releases, "Draft a new release", tag `v4.0.5`, attach `dist\AutoPrintSetup.exe` (exactly this name), Publish. Details in `docs/RUNBOOK.md` section 9.
4. Open the dashboard link: change a price and save, switch colour off and on, press the download button. On a phone open `/s/TST001` and send two PDFs with different settings.
5. Install `dist\AutoPrintSetup-4.0.5.exe` over the installed copy and follow `docs/TEST_THE_WINDOWS_APP.md` ("What is new in 4.0.5"): type an order code in the search box, approve a two-file order.
6. Then the earlier list above still stands (real printer, GitHub secret, bucket limits, physical certification).

### Working notes
- The first browser test of `e2e/run_web_e2e.py` fails on a cold start on `main` as well; the rest pass. Do not chase it as a regression.
- `test_migrate_endpoint.py` now names `0020_shop_settings`; `test_review_fixes.py` applies the two newest migrations twice, so a new migration must be safe to run twice.
- Three forked sub-agents with separate files worked without clashes. `store.ts`, `api.ts` and `styles.css` are shared by the customer page and the dashboard: give each file to one owner.

**Update, 7 October night:** step 1 above is DONE (`main` at merge commit `15f13f5` is deployed; the live shop lookup shows `color_available`). Steps 2 to 5 are still to do, starting with `PY scripts\ap_remote.py migrate`.

**Update:** step 2 is DONE too (founder ran `migrate` and `status` on 7 October, 08:57 UTC: 20 applied, nothing pending). Next: step 3 (publish the GitHub release with `dist\AutoPrintSetup.exe`), then steps 4 and 5.

**Update, 7 October night (2):** Windows app is now **4.0.6** (`dist\AutoPrintSetup-4.0.6.exe`; one card per order with "View files", decision H-7). Wherever the steps above say 4.0.5, use 4.0.6: release tag `v4.0.6`, attach `dist\AutoPrintSetup.exe`. The app runs on Windows 10 (1903+) and 11, 64-bit, not on Windows 7 (H-8).

**Update, 7 October night (3):** the 4.0.6 source is merged into `main` and pushed (founder said "deploy"). It changes only the Windows app; the website code is the same. Still to do by the founder: publish release `v4.0.6` with `dist\AutoPrintSetup.exe`, then steps 4 and 5 above.

**Update, 7 October night (4):** migration **0021** (files deleted when their job is done, decision H-9) is written and tested on branch `wip/2026-10-07-delete-when-done`, not deployed. To put it live: say "deploy" (merge and push), then `PY scripts\ap_remote.py migrate`, then `status`. After that, send a test print and look at the `print-documents` bucket a minute or two later: the file should be gone. Also still to do: add the GitHub secret `AUTOPRINT_MAINTENANCE_TOKEN` so files are cleaned up even when no shop computer is on.

## 3 December 2026: the move to the new Vercel account is REVERSED (decision H-23): read this first

The old account (`zodiacsuraj`, project `prj_XTCCEAjd8cPiwuLoeRqSOqAJc2jh`, `https://autoprint-v4.vercel.app`) is back online and is the only one to use. Everything below in the 16 November section that says `auto-print-v4.vercel.app` or team `belivers1` is out of date; the low-CPU work in it still applies.

- Done by the model on branch `wip/2026-11-16-new-host-low-cpu`: every address in code, scripts, tests and the maintenance workflow points back at `autoprint-v4.vercel.app`; `scripts/set_vercel_env.py` is back to the old project id (identical to `main`); the Windows app now moves a saved `auto-print-v4` address back to the original (`ApiHost.Retired`). The low-CPU changes (wake signals, 5-minute check-ins, migration 0022) are kept.
- Same on `wip/2026-10-07-payments`: `scripts/set_vercel_env.py` reverted to the old project.
- `main` and the live site were never changed by the move, so the old site already runs the right code.
- **Checked 3 Dec by `curl`:** `https://autoprint-v4.vercel.app/health` 200, but `/health/ready` 503 `database: failed`, and the same on the new address: the V4 **Supabase project is unreachable again** (most likely paused for inactivity, as on 16 Nov). Not caused by Vercel.

### Founder's steps, in order
**Update, 3 Dec, later:** steps 2 and 3 are DONE. The founder ran `vercel link`; `.vercel/repo.json` now links project `autoprint-v4` in team `zodiacsuraj-5177s-projects` (checked by the model). The founder deleted the second project (on his word; the model saw `https://auto-print-v4.vercel.app/health` answer 404). Step 1 (Supabase) is still open: `/health/ready` on the old site is still 503.

**Update, 3 Dec, latest:** step 1 is DONE. The founder restored the V4 Supabase project; a few minutes later the model checked `https://autoprint-v4.vercel.app` with `curl`: `/health/ready` 200 `database: ok`, `/` 200, `/v1/shops/TST001` 200, and the shop key in `dist\SHOP_LINK.txt` answers `GET /v1/shop/me` 200. Steps 1 to 3 are done; step 4 is not needed while the site answers correctly. Next is step 5, which waits for the founder to allow pushes and deploys (the authorities are still reviewing the live site). Note: `dist\SHOP_LINK.txt` still holds the second-account address; the key is unchanged and works on the original address. Supabase pauses free projects after about a week with no activity, so it may pause again.

1. Restore the V4 Supabase project (Supabase dashboard > the project > Restore). Then `/health/ready` should say `database: ok`.
2. Point the Vercel CLI on this PC at the old account and project: `vercel logout`, `vercel login` (as zodiacsuraj), then in `F:\Projects\AutoPrint-V4` run `vercel link` and pick the `autoprint-v4` project. Right now `.vercel\project.json` still links the new project `auto-print-v4`.
3. In the new account (team `belivers1`), delete project `auto-print-v4` (Settings > Advanced > Delete), or at least disconnect its Git repository, so a push to `main` does not deploy twice. Check in GitHub > Settings > Integrations/Applications that only the zodiacsuraj Vercel app is connected, if you want the new account fully gone.
4. If the old project's environment variables were changed on the old account in the meantime, run `apps\api\.venv\Scripts\python.exe scripts\set_vercel_env.py --keep-maintenance-token` after step 2 (it targets the old project again).
5. Then resume the 16 November steps below (merge and push the low-CPU branch, migrate 0022, publishable key), reading "the site" as `autoprint-v4.vercel.app`. **`dist\AutoPrintSetup-4.0.8.exe` was built with the new address: rebuild it before installing or releasing** (the source is fixed).

## WhatsApp Phase 1 (G-48), 4 Dec 2026: BUILT AND GREEN, NOT DEPLOYED — waiting for the founder's approval

Branch `wip/2026-12-03-whatsapp-intake`; plan `docs/WHATSAPP_PRODUCTION_PLAN.md`; evidence in the status file. All suites green on 22ecaa9: API 447, database 98, desktop 187 (+7 skipped), web 98 + build.

**Deploy steps (only after the founder says so), in order:**
1. Founder: permanent system-user token (`docs/pilot/WHATSAPP_SETUP.md` step 3), then `powershell -ExecutionPolicy Bypass -File scripts\setup_whatsapp_env.ps1 -TokenOnly`. Check with `apps\api\.venv\Scripts\python.exe scripts\whatsapp_local.py` ("Access token OK"), then Ctrl+C.
2. Model: `apps\api\.venv\Scripts\python.exe scripts\set_vercel_env.py --keep-maintenance-token` (pushes the four WhatsApp settings; names printed only).
3. Model: in `F:\Projects\AutoPrint-V4-main`: `git pull`, `git merge --no-ff wip/2026-12-03-whatsapp-intake`, `git push origin main`; wait for Vercel; `/health/ready` 200.
4. Model: `apps\api\.venv\Scripts\python.exe scripts\ap_remote.py migrate` (0023), then `ap_remote.py intake-add-whatsapp --phone-number-id 1482058641646323 --label "AutoPrint test number"`, then `ap_remote.py status` ("WhatsApp: access token OK").
5. Founder: Meta > WhatsApp > Configuration > Callback URL `https://autoprint-v4.vercel.app/v1/intake/whatsapp`, same verify token, Verify and save.
6. Founder's phone test: TST001; a PDF; Change "2 copies colour both sides"; Confirm (job appears in the shop app; with 4.0.9 it shows "WhatsApp", name, last 4 digits, note); a second PDF and Cancel; "hi"; a photo (answer: PDF only).
7. Shop PCs: install `dist\AutoPrintSetup-4.0.9.exe` over the old version (pairing kept; steps in `docs/TEST_THE_WINDOWS_APP.md`).
8. Rollback: Vercel dashboard > Deployments > previous one > Instant Rollback; `ap_remote.py intake-disable --channel <id>`; Meta callback removed. 0023 is additive and stays.

## WhatsApp prototype plan (H-26..H-28), 3 Dec 2026: NOTHING DEPLOYED, waiting for the founder

1. **Privacy page alone:** commit `89784d4` on `main` in worktree `F:\Projects\AutoPrint-V4-main` adds only `apps/web/public/privacy.html` (no WhatsApp code). **PUSHED with the founder's approval, 3 Dec; live and checked (200).** After approval: `git -C ../AutoPrint-V4-main push origin main`, then check `https://autoprint-v4.vercel.app/privacy.html` answers 200 with the page (Vercel serves static files before its rewrites).
2. Founder: Meta app > App settings > Basic: Privacy policy URL = that address; then publish the app (Live). Meta: an unpublished app receives only the dashboard's test webhooks.
3. Founder fills the `.env` settings listed in `scripts/whatsapp_local.py`, installs cloudflared (`winget install --id Cloudflare.cloudflared`), runs `apps\api\.venv\Scripts\python.exe scripts\whatsapp_local.py`, pastes the printed callback URL and the verify token into Meta's webhook configuration, subscribes to `messages`. The tunnel address changes every run.
4. Test from the phone: shop code `TST001`, then a PDF, Confirm / Change / Cancel. Jobs print in the runner's window (no shop app is connected to the local server).
5. Later, with approval: deploy the WhatsApp branch; then the callback becomes `https://autoprint-v4.vercel.app/v1/intake/whatsapp` (stable).

## WhatsApp and third-party intake (H-24, G-45), 3 Dec 2026: built, NOT live

- Branch `wip/2026-12-03-whatsapp-intake` (from `main` 372900b), committed locally, not pushed. Design `docs/INTAKE_DESIGN.md`; founder setup `docs/pilot/WHATSAPP_SETUP.md`; operations RUNBOOK section 10; evidence in the status file, "3 December 2026: WhatsApp and third-party intake". All suites green on the final code.
- Customers send a PDF to the shop's WhatsApp number; it becomes a job awaiting approval, labelled WhatsApp with name, last 4 digits and caption. AutoPrint never replies (founder: replies cost money). Any other service plugs in through `/v1/intake/generic` with its own token.
- Migration `0023_intake_channels.sql` is new on this branch. **The payments branch also has a 0023 and 0024**: when payments is merged after this, renumber payments to 0024 and 0025 again.

- **Changed 3 Dec (H-25, G-46): one AutoPrint WhatsApp number for all shops, routed by shop code** (design section "Update 3 Dec 2026" in `docs/INTAKE_DESIGN.md`). Built and committed: routing by code, files without a code held 1 hour, poster QR and shop-page link, setup guide rewritten. All suites green on the final code (status file, "H-25" sections). Open: with GitHub Actions off, held files expire only while some shop app polls; no 48-hour cap for held files yet.

### Next steps, in order
1. Founder: add a contact email to `apps/web/public/privacy.html` and read it.
2. Founder says when to put it live (no WhatsApp account needed; it stays off until the three settings exist). Model: merge to `main`, push, then `apps\api\.venv\Scripts\python.exe scripts\ap_remote.py migrate` (0023), check `/health/ready`, `/privacy.html`, and that `/v1/intake/whatsapp` answers 404. Optional before WhatsApp: `ap_remote.py intake-add-generic --shop TST001` and send a test PDF with `curl` to prove the path live.
3. Founder: ONE AutoPrint WhatsApp Business number per `docs/pilot/WHATSAPP_SETUP.md` (a separate phone number), puts the three secrets and `AUTOPRINT_V4_WHATSAPP_NUMBER` in `.env`; model runs `set_vercel_env.py --keep-maintenance-token` and redeploys; founder connects the number once (`ap_remote.py intake-add-whatsapp --phone-number-id ID`, no `--shop`), reprints shop posters (they gain the WhatsApp QR), and sends test PDFs (code as a message, code in the caption, no code).
4. Shop app 4.0.9 (or next free number) with the WhatsApp label must be built and installed for the label to show; older apps show the job without it.

## 3 Dec 2026, evening: releasing the low-CPU branch

Founder said to do all pending steps. Tests green after one docstring fix; installer 4.0.8 rebuilt for the original address; payments branch renumbered (0023/0024, app 4.0.9) in worktree `F:\Projects\AutoPrint-V4-payments`. Evidence and open defects: status file, "3 December 2026, evening". Release progress is recorded below this line as it happens.

- **Night, 3 Dec: LIVE.** Founder pushed `main` (51ab1fa); publishable key added to Vercel and redeployed; 0022 applied live; site healthy. Remaining, in order: (1) DONE, founder reports the test order printed fine; was: founder installs `dist\AutoPrintSetup-4.0.8.exe` on the shop PC and sends a test PDF to `/s/TST001` (`docs/TEST_THE_WINDOWS_APP.md`, "What is new in 4.0.8"); (2) founder publishes GitHub release v4.0.8 with `dist\AutoPrintSetup.exe` and `dist\AutoPrintSetup-4.0.8.exe.sha256.txt`; (3) after a few days, read Vercel Usage (Fluid Active CPU). GitHub Actions is OFF (founder): no hourly maintenance, no CI; cleanup runs only on shop app check-ins.
- Git push from the model: Git Credential Manager had a stale login; the founder's `! git -C ../AutoPrint-V4-main push origin main` worked (a `!` command runs in Bash: use forward slashes or relative paths, backslashes are dropped).

- Merged locally into `main` as `ebbb524` in worktree `F:\Projects\AutoPrint-V4-main`. **Push refused, 3 Dec: "Invalid username or token"** (Git Credential Manager holds a stale GitHub login; `gh` is not installed). Founder: `git -C F:\Projects\AutoPrint-V4-main push origin main` and sign in when the browser opens. Then, in order: check `/health` and `/health/ready`; `apps\api\.venv\Scripts\python.exe scripts\ap_remote.py migrate` then `status` (0022); publishable key; install `dist\AutoPrintSetup-4.0.8.exe` and send a test PDF to TST001; GitHub release v4.0.8; Vercel Usage after a few days.

## NEW HOST AND LOW-CPU SHOP APP, 16 November 2026 (host move reversed on 3 Dec, see above)

- The live site is **`https://auto-print-v4.vercel.app`** on a new Vercel account (team `belivers1`, project `auto-print-v4`); the old account (`autoprint-v4.vercel.app`) is paused. The Vercel CLI on this PC is logged in to the new account; if `vercel whoami` says "Not authorized", look for a stale `currentTeam` in `%APPDATA%\xdg.data\com.vercel.cli\config.json`.
- Branch `wip/2026-11-16-new-host-low-cpu` (from `main`): wake signals through Supabase Realtime, shop app 4.0.8 checking in every 5 minutes, migration 0022, new address everywhere. Evidence: `docs/IMPLEMENTATION_STATUS.md`, section "16 November 2026". Decisions H-22, G-44.
- The payments work stays on `wip/2026-10-07-payments`, not deployed. Before it is ever merged: renumber its 0022 and 0023 to 0023 and 0024, bump its Windows app above 4.0.8.

### Next steps, in order
1. Model: merge the branch into `main` and push (the site deploys by itself from GitHub), then check `/health` and that the poll returns `wake`. **16 Nov: the push was refused by Claude Code's permission check, so nothing is merged or deployed.** The founder can do it: `git checkout main`, `git merge --no-ff wip/2026-11-16-new-host-low-cpu`, `git push origin main`, or allow the push for the model.
2. Founder: `apps\api\.venv\Scripts\python.exe scripts\ap_remote.py migrate`, then the same with `status` (applies 0022). Until then each 5-minute check-in is logged as "was away".
3. Founder: paste the Supabase **publishable** key (Project Settings > API Keys, starts `sb_publishable_`); the model adds it to `.env`, runs `scripts\set_vercel_env.py --keep-maintenance-token` and redeploys. Without it the app checks in every minute (no wake signals), and email sign-in stays off.
4. Founder: install `dist\AutoPrintSetup-4.0.8.exe` and send a PDF to `/s/TST001` (steps in `docs/TEST_THE_WINDOWS_APP.md`, "What is new in 4.0.8"). Publish GitHub release `v4.0.8` with `dist\AutoPrintSetup.exe` when happy.
5. Founder: after a few days, read the new account's Usage page (Fluid Active CPU) and report it.

**Paused by the founder, 16 Nov 2026, after the steps above were written.** Nothing has changed since: the live site still runs the old `main` build with the new account's environment variables; this branch is committed locally, not pushed; `dist\AutoPrintSetup-4.0.8.exe` is built, not installed; 0022 not applied live; no publishable key yet. Resume at step 1. Also on this PC: local PostgreSQL left running on port 55432 (stop: `"C:\Program Files\PostgreSQL\17\bin\pg_ctl.exe" -D .localdb\data stop`); the untracked `apps/mobile/` folder in this checkout is the payments branch's app left behind by the branch switch, not part of this branch, do not commit it; the Realtime probe script lives only in the session's temp folder and is described in the status file.

## 6 December 2026: real WhatsApp number phone test

- Five active test shops were provisioned: `TST002`–`TST006` (`AutoPrint Test Shop 2`–`AutoPrint Test Shop 6`), each with an exact copy of TST001's pricing. At creation they had zero jobs and no connected computers; customer links are `/s/TST002`–`/s/TST006`. On the founder's request, private dashboard links were generated and appended to the git-ignored local `dist/SHOP_LINK.txt`; no credential was logged or committed.
- The WhatsApp settings are now for number `916301941878`, Phone Number ID `1443600318844545`, WhatsApp account ID `2583481128808340`; the Meta test channel remains active for rollback.
- Founder phone test passed: `TST001` -> one-page PDF -> Confirm -> pickup code `XD2H`. This verifies the real-number customer intake and confirmation flow on the founder's report/screenshot. Not checked in this work block: agent status, Meta app subscription, Vercel deployment readiness, generated shop/poster link, or a physical print.
## ONLINE PAYMENTS, 7 October 2026 (night): read this before touching payments or deploying anything

**Do not push or deploy this work until the founder says so (decision H-11).** He has sent the live links to the university's authorities, who are looking at the software to decide on a pilot in the university print shop. `main` on GitHub and the live site must stay as they are.

- **Where the work is:** branch `wip/2026-10-07-payments`, local only, never pushed. It contains migrations 0022 and 0023, the API payment routes with a pretend payment service, the website pay flow, and the Windows app 4.0.7 source. Evidence: `docs/IMPLEMENTATION_STATUS.md`, section "Online payments and print mode: local build". Decisions: H-10 to H-12 and G-15 to G-26. How it differs from the design: `docs/PAYMENTS_DESIGN.md` section 9.
- **What is live:** `main` at merge commit `d61fd75` (migration 0021's file is in it; website code unchanged). **Live database: 0021 is NOT applied until the founder runs `migrate`.**
- **No real money can move.** FinFlow cannot take a payment (design section 3.1). Everything is tested against the pretend service. Every shop has online payments off, and it cannot be switched on without a linked account and a configured backend.

### Try it on this PC
`apps\api\.venv\Scripts\python.exe scripts\run_local_demo.py` (or `... auto`, or `... check`). Steps for the customer page, the dashboard and the Windows app test copy are in `docs/RUNBOOK.md` section 10.

### Next steps, in order
1. **Founder:** `PY scripts\ap_remote.py migrate`, then `PY scripts\ap_remote.py status` (applies 0021 live: files are deleted once printed). Then send a test print and look at the `print-documents` bucket a minute or two later. This changes how long files are kept on the live system; if he would rather the authorities see no change at all, it can wait.
2. **Founder:** run the local demo and click through a test payment in MANUAL and in AUTO; say what should change (wording, timers, who may switch payments on).
3. **Founder decisions still open:** where FinFlow runs (P-5; nothing found is free, card-less and always on), how a shop's own payment account is linked (design question 2), who bears the provider's charge on a refund (question 4), when AUTO may be switched on for a real shop (question 13).
4. **Model, when asked:** try the Windows app test copy against the local demo (approve a paid request, reject one and watch the refund, AUTO); `scripts/ap_report.py` should print the `online_payments` block; the open points listed in the status file.
5. **The real blocker for real payments is FinFlow** (`F:\Projects\finflow`, a separate project): gaps FF-1 (no checkout link), FF-2 (one provider account for everything, P-1 needs one per shop), FF-6 (field names), then FF-5, FF-7, FF-8, FF-11 before AUTO can be trusted with money, then hosting and a provider sandbox account. `HttpFinFlow` in `apps/api/app/finflow.py` must be checked against FinFlow once it can be run.
6. **Going live later (only on the founder's word):** merge the branch, push, `migrate` (0022, 0023), set the `AUTOPRINT_V4_FINFLOW_*` variables on the host, build and publish the 4.0.7 installer, link a shop with `ap_remote.py payments`.
7. Earlier lists above still stand: publish release `v4.0.6` with `dist\AutoPrintSetup.exe`, the GitHub secret `AUTOPRINT_MAINTENANCE_TOKEN`, physical certification.

### Working notes from this session
- A new enumeration value needs its own migration file (0022): PostgreSQL does not let it be used in the transaction that adds it, and each file is one transaction. `test_contract.py` now also reads `ALTER TYPE ... ADD VALUE`.
- Three sub-agents with separate folders (`apps/web`, `apps/desktop`, `apps/api`) worked at once without clashes; the lead wrote the migrations and the contract (`schemas.py`, `contracts/`) FIRST so all three built on the same contract.
- The Bash tool breaks on heredocs that contain apostrophes; write a script file and run it.
- A Python script whose output goes to a file does not show `print` until it is flushed; `run_local_demo.py` flushes its addresses.
- The Windows app's 4.0.6 release reports itself as 4.0.4 (fixed in the 4.0.7 source).
- `test_migrate_endpoint.py` names `0023_online_payments`; update it with the next migration.

**Update, 7 October night (payments 2):** `dist\AutoPrintSetup-4.0.7.exe` is built for the founder to look at, not released; `dist\AutoPrintSetup.exe` is still 4.0.6. The founder's `migrate` did not run (he typed `PY` literally). The full command is `apps\api\.venv\Scripts\python.exe scripts\ap_remote.py migrate`, then the same with `status`. Always write the full command for him, not the `PY` shorthand.

**Update, 7 October night (payments 3):** the founder applied 0021 live (13:16 UTC; `status`: 21 applied, nothing pending). Step 1 of the payments list above is done except the look at the bucket after a test print. The live database is at 0021; 0022 and 0023 exist only on the local payments branch.

**Update, 7 October night (payments 4):** the GitHub secret `AUTOPRINT_MAINTENANCE_TOKEN` is added and a hand-started `maintenance` run was green (founder's word). The scheduled cleanup no longer depends on a shop computer being on. Remove this item from the lists above.

**Update, 7 October night (payments 5): FinFlow V2.** The founder asked for FinFlow to be redesigned from scratch (H-13). The plan is `F:\Projects\finflow-V2\FINFLOW_V2_PLAN.md` (a plain folder, no code, no git repository yet). It replaces step 5 of the payments list above: the blocker for real payments is now "build FinFlow V2 to that plan", not "fix V1's gaps". Do not write FinFlow V2 code until the founder has answered the plan's section 13. Things the plan found that matter for AutoPrint: Razorpay requires a payment link to stay open at least 15 minutes, so AutoPrint's time to pay should become 20 minutes; a failed attempt will not end a payment (no `payment.failed` message, `payment.expired` or `payment.voided` instead); a refund can fail when the shop's Razorpay balance is too low; real shops must connect through Razorpay's partner OAuth (G-28).

## UPI PAYMENTS AND FINFLOW V2, 8 October 2026: read this before touching payments

**Still local only (H-11). Nothing below is pushed, deployed or applied to the live database.**

- **What was decided:** UPI first and a very easy set-up for the shopkeeper (H-15). The model's design (G-29 to G-35): the shopkeeper types his UPI ID once; the customer pays that UPI ID from a UPI app on FinFlow's pay page and presses "I have paid"; the shopkeeper sees "customer says paid", checks his own UPI app and approves; **his approval is the confirmation**. No printing by itself on this rail; money owed back is returned by the shopkeeper by hand. The automatically confirmed flow built on 7 October is kept as a second rail (`verified`) for a future gateway. **The founder has not yet confirmed G-30** (it changes the second half of P-4 for this rail).
- **Where things are:**
  - AutoPrint: branch `wip/2026-10-07-payments` (local). Migrations 0022 and 0023 (0023 was edited in place on 8 October; it has never been applied live).
  - FinFlow V2: `F:\Projects\finflow-V2`, its own local git repository, no remote. `SPEC.md` is what it does; `FINFLOW_V2_PLAN.md` is the wider plan including the gateway rail; `README.md` says how to run it.
  - FinFlow V1 (`F:\Projects\finflow`): untouched, no longer the plan.
- **Evidence:** `docs/IMPLEMENTATION_STATUS.md`, section "UPI first: pay the shop's own UPI ID, shopkeeper confirms" and the sub-sections after it. Try it: `docs/RUNBOOK.md` section 11.

### Next steps, in order
1. **Founder: the real-phone test.** Everything depends on whether Google Pay, PhonePe and Paytm open from the pay page's button for a real shop UPI ID and show the note. Needs a "phone" mode in the demo (a model session adds it: the PC's Wi-Fi address in FinFlow's public address, AutoPrint's web address and Vite's host) and the founder's own UPI ID, paying himself Rs 1.
2. **Founder: confirm or overrule** G-30 (the shopkeeper's approval is the proof of payment), G-31 (no AUTO with a UPI ID), G-32 (money owed back is returned by hand), and whether saving the UPI ID should also switch payments on.
3. **Model, when asked:** try the Windows app test copy against the demo (the "customer says paid" card, approve, reject, "Return Rs X"); rebuild the 4.0.7 installer (the one in `dist` predates the UPI work); the open gaps in the status file (retry of the confirm call, FinFlow's catch-up routes, the forgotten "I have paid").
4. **Before any shop uses it:** somewhere for FinFlow V2 to run (a second free Vercel project and database, as planned), then deploy AutoPrint's branch, `migrate` (0022, 0023), set the `AUTOPRINT_V4_FINFLOW_*` variables. Only on the founder's word.
5. **Later, only if a shop wants printing by itself:** the gateway rail (Razorpay partner application is the founder's to make; H-14).

### Working notes from this session
- Five agents in two rounds, each with its own folder, worked without clashes because the lead wrote the specification (`SPEC.md`) and the database and contract first.
- Editing a migration in place is allowed only while it has never been applied live (G-35). 0021 and earlier are applied live and frozen.
- The whole Python suite again ran very slowly once (30 minutes) with nothing failing; do not start it while agents or the demo are using the local PostgreSQL.
- `run_local_demo.py` kills its child processes itself on Ctrl+C; when it is stopped from outside, check ports 8000, 5173 and 8100 and drop the database `v4_local_demo`.
- FinFlow's pay page fades in over 0.28 s: a screenshot taken at once looks washed out. It is not a contrast fault.

**Update, 8 October (mobile app):** the founder asked for a customer app for Google Play, plan only for now (H-16). The plan is `Mobile app/MOBILE_APP_PLAN.md`. Do not write app code until he has answered its section 7 (folder, name and package id, whether his Play account is personal or organisation, which decides Google's 12-testers-for-14-days rule). The app needs no server change to work; before a store release the website needs a privacy policy page and `/.well-known/assetlinks.json`, which means a website deploy (H-11: only on his word).

## THE PHONE APP, 8 October 2026: read this before touching `apps/mobile`

- **What it is:** the customer app (H-16 to H-18), Expo SDK 57, React Native, TypeScript, in `apps/mobile`. Plan: `Mobile app/MOBILE_APP_PLAN.md`. Rules for screens and the building blocks: `apps/mobile/README.md`. Evidence: `docs/IMPLEMENTATION_STATUS.md`, "Customer app for phones: build".
- **State:** all customer screens are built (home, scan, shop and send, order and payment). 393 tests pass, the typecheck is clean, the screens were looked at as browser pictures. **It has never run on a phone.** Local only, on branch `wip/2026-10-07-payments`.
- **Payment in the app:** "Pay by UPI" opens the UPI app from the app and reads its answer (Android's UPI hand-off, through `expo-intent-launcher`); success makes the app say "I have paid" to FinFlow for the customer. That answer is from the customer's own phone, so the shopkeeper still confirms (G-30, G-39). Nobody knows yet what real UPI apps hand back.

### Next steps, in order
1. **Founder: run it on his phone** (`docs/RUNBOOK.md` section 12, A first, then B) and report what breaks. Expect the first faults in: the file picker and upload (never run for real), the keyboard over the pinned price bar, and the UPI hand-off.
2. **Model: fix what the phone shows.** The one place to adjust for UPI apps' answers is `apps/mobile/src/pay/upiResponse.ts`.
3. **Founder decisions still open:** whether his Play account is personal or organisation (Google's 12 testers for 14 days rule); the name and package id (`com.autoprint.customer` is only a default until the first upload); G-30 and G-39 (the shopkeeper's approval is the proof of payment).
4. **Towards the store, only when he says:** an Expo account and `eas.json` for a cloud build; remove `app/gallery.tsx`; privacy policy page and `/.well-known/assetlinks.json` on the website (a website deploy, H-11); the Play listing and data safety form (plan section 6); a closed test.
5. Later: "Share to AutoPrint" (needs a development build, not Expo Go), notifications, iPhone.

### Working notes from this session
- Memory on this PC is tight: the system stopped a running demo by itself. Do not run the demo, the Python suite and several agents' builds at once. Agents were told to run tests `--runInBand`, once, at the end.
- For browser pictures of the app: `npx expo export --platform web --output-dir <own folder>`; `EXPO_PUBLIC_API_URL` on the command line is NOT picked up (only `.env.local` is), so a screenshot script must block or rewrite the live address; the phone's secure store does not exist on web, so an order screen needs its key seeded another way.
- Test files must not live under `app/` (every file there becomes a screen): screen tests are in `src/<area>/`.
- Agents sharing one scratch folder overwrote each other's pictures once: give each its own folder name.

**Update, 8 October (APK):** the founder asked for an APK to install. This PC cannot build one (no Android SDK). `apps/mobile/eas.json` is written; the build runs on Expo's servers after he logs in himself (`docs/RUNBOOK.md` section 13). Nobody was logged in to Expo on this PC, so **no build has been made**. The `preview` APK talks to the live site only.

**Update, 8 October (Windows app):** the Finished tab now shows one line per order with "View files" (H-19). `dist\AutoPrintSetup-4.0.7.exe` was rebuilt and now contains everything in the 4.0.7 source (UPI screens, this grouping); it is still not released and `dist\AutoPrintSetup.exe` is still 4.0.6. Installing it replaces the founder's installed copy and talks to the live site.

**Update, 9 October (pilot shops):** the founder asked for five shops' private links for a pilot (H-21, G-43). The tool is written and tested locally, **not run**: only he can run it (maintenance token). His command, from `F:\Projects\AutoPrint-V4` in his own terminal (not through the chat, the links are secrets): `apps\api\.venv\Scripts\python.exe scripts\make_pilot_shops.py`. It makes `PLT001` to `PLT005` on the live database and writes the private links to `dist\PILOT_SHOP_LINKS.txt`. Afterwards `appspi\.venv\Scripts\python.exe scriptsp_remote.py shops` should list them. Then per shop: `docs/RUNBOOK.md` section 2 (install, type the pairing code on the dashboard) and `docs/pilot/`. Still unverified before a pilot: printing on a real printer, in any form.

**Update, 3 November (live site off):** Vercel answers **402 `DEPLOYMENT_DISABLED`** for the whole of `autoprint-v4.vercel.app`, so the site is down and the `maintenance` workflow fails every 15 minutes. Founder, in this order: (1) Vercel dashboard > the `autoprint-v4` project and Settings > Usage / Billing: read the reason given and which limit was passed; (2) fix that (wait for the monthly reset, lower usage, or upgrade: upgrading costs money, so it is his decision); (3) once the site answers again, in GitHub > Actions > maintenance press "Run workflow" and check it is green. Optional while it is off: GitHub > Actions > maintenance > "..." > Disable workflow, to stop the failure emails (enable it again afterwards). Details in `docs/IMPLEMENTATION_STATUS.md`, 3 November.

## PAUSED 16 November 2026: newer work is on another branch

The latest state is on branch **`wip/2026-11-16-new-host-low-cpu`** (from `main`): new Vercel account and address `https://auto-print-v4.vercel.app`, shop app 4.0.8 with wake signals (checks in every 5 min instead of 10 s), migration 0022. Read that branch's `docs/HANDOVER.md`, section "NEW HOST AND LOW-CPU SHOP APP, 16 November 2026", for the next steps. It is **not merged or pushed** (the model's push was refused by the permission check).

Before this payments branch is ever merged into `main`: renumber its migrations 0022 and 0023 to 0023 and 0024 (and the tests that name them), merge `main` in, and bump its Windows app above 4.0.8. Its mobile app still uses the old address `autoprint-v4.vercel.app` (`apps/mobile/src/api.ts`, `app.json`, `eas.json`, `shopSign.ts` and tests).

**Update, 3 December 2026 (renumbered for the merge):** the renumbering asked for above is done in commit `06c7dcd`: migrations are now `0023_payment_states` and `0024_online_payments` (older notes saying 0022/0023 mean these), and the Windows app on this branch is **4.0.9**. Worktree: `F:\Projects\AutoPrint-V4-payments`. Tests touched by the change passed (68 passed 1 skipped in `apps/api/tests`, 35 passed in `supabase/tests`; Desktop project builds). Next, in order, only when the founder wants payments: (1) merge `wip/2026-11-16-new-host-low-cpu` (it already contains `main`) into this branch; expected conflicts and how to resolve them are in `docs/IMPLEMENTATION_STATUS.md`, 3 December; (2) add `waker.send(shop_code)` where a payment is captured or claimed; (3) run the full Python suite and `dotnet test apps/desktop/tests/AutoPrint.Core.Tests` once on the merged tree; (4) going live: `migrate` applies 0023 and 0024, then build and publish the 4.0.9 installer. Nothing was pushed, deployed or migrated.

## 4 Dec 2026: payments branch renumbered again (0025/0026)
`main` now has 0023 (WhatsApp intake, live) and the WhatsApp branch has 0024 (optional UPI pay link, H-33). This branch's migrations are renamed `0025_payment_states.sql` and `0026_online_payments.sql`; code comments and `test_migrate_endpoint.py` follow. Not tested after the rename (the branch is parked; founder chose the simple UPI link instead of this flow, H-33). The branch also predates main's 0022 and 0023; merging it needs those first. Its Windows app must become 4.0.10 or later.
