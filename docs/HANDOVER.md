# Handover: where AutoPrint V4 stands (6 October 2026)

Written so work can resume in a new session with no memory of this one. Read this first, then `docs/IMPLEMENTATION_STATUS.md` (detail and evidence), `docs/DECISIONS.md` (what is frozen), `docs/RUNBOOK.md` (operating a shop).

## 0. CURRENT STATE (read this first; updated 4 Dec 2026)

- **13 Dec 2026: v4.1.0 RELEASED.** `main` 62b03a8 live on Vercel (PR #1 + `upi-merchant-direct` merged), migrations 0025 and 0026 applied live (26 in all), tag v4.1.0 pushed (GitHub Actions builds the installer). UPI pay link stays off per shop until the ₹1 test passes. Next: pilot day per `docs/pilot/PILOT_DAY_CHECKLIST.md` section 0. Feature freeze until 20 WhatsApp orders/day (H-35). Lines below dated 13 Dec that say "not deployed" or "STOPPED" are history.
- **Live** (`https://autoprint-v4.vercel.app`, `main` d879c60, 4 Dec 2026): website, WhatsApp ordering Phase 1 (H-24..H-30, G-45..G-48), migrations 0001-0023, `privacy.html`; routed WhatsApp channel `a5d2102d-...` for the Meta test number. Vercel Hobby, Supabase free. GitHub Actions off. The local runner is no longer needed (founder, H-30).
- **WhatsApp LIVE and proven (4 Dec, 11:37 IST):** first WhatsApp-to-paper print, pickup code PGSW, on the Meta test number (status file). autoprint-bot must hold the account that OWNS the number (2200677324218217 for the test number).
- **Final-reply wording deployed** (`main` f855de9, H-32).
- **On the branch, NOT deployed, waiting for the founder's approval (H-33):** optional UPI "Pay ₹X" link: migration 0024, `/v1/pay/<order id>` page, dashboard UPI ID + switch (off by default), WhatsApp Confirm adds "Or pay ₹X now by UPI: <link>", privacy.html section. All suites green (status file). Deploy when approved: merge `wip/2026-12-03-whatsapp-intake` into `main` in `F:\Projects\AutoPrint-V4-main`, push, wait for Ready, then `appspi\.venv\Scripts\python.exe scriptsp_remote.py migrate` (0024; the reply tolerates the minute before it), then set TST001's UPI ID on its dashboard and test from a phone (Android first).
- **Next, in order:** (1) founder approves the wording -> deploy; (2) shop PCs get `dist\AutoPrintSetup-4.0.9.exe`; (3) own SIM number: `docs/pilot/WHATSAPP_SETUP.md` section 12; (4) token rotation later at a quiet time (H-32); founder removes autoprint-bot from 1117312587941074 in Business Settings; (5) Razorpay email (draft at the end of `docs/PREPAID_PRINTS_DESIGN.md`), payments otherwise paused (H-30, H-31). Logs: `npx vercel logs --no-branch --environment production --since 1h --expand --json`. Rollback: Vercel Instant Rollback; `ap_remote.py intake-disable --channel <id>`.
- **13 Dec 2026 (H-34), on a branch, NOT deployed:** PDF only (Word files get a save-as-PDF reply, counted as `word_file`); the WhatsApp UPI link opens the UPI app directly on Android (`/v1/pay/<id>/open`), no Razorpay for the pilot; the pay link can carry the shop's merchant code from its business QR (migration 0026, H-35; apply before deploying) because UPI apps warn on links to personal IDs. Needs a ₹1 real-phone test per shop before its link is switched on (RUNBOOK).
- **13 Dec 2026 (G-50, G-51), branch `pilot/finalize` (on top of H-34), NOT deployed, PR open for the founder:** installer built and released by GitHub Actions on a version tag; `/download` page; shop app 4.1.0 with an "update ready" notice (asks GitHub, not Vercel); hourly maintenance cron removed; daily pilot numbers kept for good (migration 0025, `scripts/ap_pilot.py`, `docs/pilot/PILOT_METRICS.md`). **Urgent reason:** GitHub's latest release is still 4.0.6 (10-second polling), which is what the dashboard's download button gives shops. Founder steps after merging: (1) GitHub > Settings > Actions > General > allow actions; (2) `git tag v4.1.0` and `git push origin v4.1.0`, wait for the release-desktop run; (3) `ap_remote.py migrate` (0025); (4) install 4.1.0 on the shop PC; (5) do the baseline timing before the poster goes up.
- **13 Dec 2026, later (H-35):** PR #1 checked locally on Windows (status file): WPF build OK, desktop 201 passed, DB 100, API 351 after a Windows time-zone fix (`IST` offset in `main.py`), web 105. Fix committed on local `pilot/finalize`, **not pushed**. CI cannot run until the founder allows GitHub Actions. Founder steps in order: (1) allow Actions; (2) OK to push `pilot/finalize` and merge PR #1; (3) OK for `PY scripts\ap_remote.py migrate` (0024, 0025); (4) OK to `git tag v4.1.0` + `git push origin v4.1.0`, then check the release and `/download`; (5) pilot day per `docs/pilot/PILOT_DAY_CHECKLIST.md` section 0. The merchant-code UPI branch the founder described was not found anywhere; it needs pushing before it can be rebased (its migration becomes 0026). Feature freeze until 20 WhatsApp orders/day.
- **13 Dec 2026, evening:** `upi-merchant-direct` rebased onto `pilot/finalize` locally (local branch `upi-merchant-direct`, 862f2bc, not pushed): merchant-code migration renamed to **0026**; all suites green (status file). Founder steps: OK to push `pilot/finalize` and `upi-merchant-direct` (force-push needed for the latter: it was rewritten), merge PR #1 then the UPI branch, then `ap_remote.py migrate` (0024, 0025, 0026), then tag v4.1.0.
- **13 Dec 2026, night: STOPPED at CI.** `pilot/finalize` and the rebased `upi-merchant-direct` pushed on the founder's OK. `desktop-check` on PR #1 failed in "Run the tests" (passes locally); cause unknown until the job log is read (run 49077237331). Not done: migrate, merge, tag. Order when resuming: fix the test -> CI green -> merge PR #1 and the UPI branch -> **then** `ap_remote.py migrate` (it applies only files in the deployed build) -> tag v4.1.0 -> check the release and /download.
- **Payments:** set aside by the founder (H-30); design kept in `docs/PREPAID_PRINTS_DESIGN.md`.
- **Other branches:** `wip/2026-10-07-payments` (not deployed; its migrations must become 0024 and 0025 and its app 4.0.10).
- Sections 1 to 8 below describe the state of 6 Oct 2026 and are kept as history; the dated sections further down are newer. Evidence for everything: `docs/IMPLEMENTATION_STATUS.md`.

## 1. What AutoPrint V4 is
A customer sends a PDF from a phone (no account); the shopkeeper approves it in a Windows app; the app prints it on the shop's own printer. V4 is a fully separate project from V3 (`F:\Projects\Printer automation`), which must never be modified, deployed over, or connected.

| Thing | Where |
|---|---|
| Code | `F:\Projects\AutoPrint-V4`, GitHub `P-Suraj/AutoPrint-V4`, branch `main` (see `git log` for the latest commit) |
| Live site | https://autoprint-v4.vercel.app (Vercel project `autoprint-v4`, region Mumbai; pushes to `main` deploy automatically) |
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
