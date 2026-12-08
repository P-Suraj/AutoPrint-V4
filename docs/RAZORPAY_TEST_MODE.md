# Razorpay prepaid orders, TEST MODE (8 December 2026; built on a branch, NOT deployed)

Founder's brief: H-35. Answers: H-36 (code in the AutoPrint API; built on the merged payments branch; cloudflared tunnel for test webhooks; Razorpay's fee added to the customer's price), H-37 (prepaid WhatsApp orders may keep the encrypted number until the order ends, 24 h at most).
Branch `wip/2026-12-08-razorpay`. Design followed: `docs/PREPAID_PRINTS_DESIGN.md` (sections 3, 5, 8) except where H-36 changes it. Model choices: G-52..G-57 in `docs/DECISIONS.md`.

## How it works

1. The founder links a shop (`ap_remote.py payments ABC123 --link razorpay`, then `--on`), or the shopkeeper switches "Customers pay online first" on in the dashboard once the founder has linked it. Off by default. A shop that is off works exactly as before (pay at the counter, optional UPI link).
2. WhatsApp: the summary before Confirm shows `Price: ₹6.15 (₹6 + ₹0.15 online payment fee), pay online after you tap Confirm`. On Confirm the order is made with its job in `awaiting_payment` (0026; the shop's computer is not given it), a Razorpay Payment Link is opened (amount = price + fee, description `AutoPrint <code> at <shop>`, notes: order, quote, base price, merchant, code; `expire_by` = the order's 20-minute deadline, at least 16 minutes ahead; Razorpay's own SMS/email off), and the customer gets the link. If the link cannot be opened the order is cancelled at once and the customer is told.
   Website and Android app: the existing Pay button (`POST /v1/orders/{id}/pay`) now gives the Razorpay link; pressing it again gives the same link (fetched by its id).
3. Payment is confirmed ONLY by Razorpay's webhook `payment_link.paid`, after the HMAC-SHA256 signature over the raw body is checked with `RAZORPAY_WEBHOOK_SECRET`. The amount must equal price + fee and the currency INR, and the notes must match our order, quote, price and merchant (`ap.payment_captured`), else nothing prints and a `payment.mismatch` event is written for a person. Returning from the payment page proves nothing.
4. Idempotency: every webhook is keyed by `x-razorpay-event-id` in `ap.payment_events`; the same payment told twice under different ids is also a no-op (`already_paid`); refunds are one per job (unique index) and sent with `X-Refund-Idempotency` made from our refund id.
5. Refunds, automatic and whole (fee included, H-36): shop rejects, job fails / shopkeeper says not printed, nobody approves in the hour, customer cancels after paying, money arrives late or twice (0026 rules). Sent by maintenance / the shop's poll; finished by `refund.processed` / `refund.failed`, or at once when Razorpay answers the refund request with `processed`.
6. Unpaid after 20 minutes: the sweep expires the job and closes the order; the customer gets the "expired" message. Money that still arrives is refunded whole.
7. Messages to the customer after Confirm (paid, expired, refunded, refund failed) are sent from `ap.prepaid_contacts`, which holds the number AES-GCM-encrypted (key from `AUTOPRINT_V4_CONTACT_KEY`, else derived from the signing/secret key; never in the database), each message marked before sending so it is never sent twice; the row is deleted when the order is over and never kept past 23 h 50 min.

Never stored: card, UPI or bank details. Stored: Razorpay link id, payment id, refund id, amounts (`ap.razorpay_payments`, `ap.refunds`).

## Settings (`.env`, never printed or committed)

| Name | Meaning |
|---|---|
| `RAZORPAY_KEY_ID` | test key id; the founder's name, kept. Anything not starting `rzp_test_` is refused at start-up |
| `RAZORPAY_KEY_SECRET` | test key secret |
| `RAZORPAY_WEBHOOK_SECRET` | **the founder creates it** with the webhook in the Razorpay dashboard and puts it here |
| `AUTOPRINT_V4_FINFLOW_BACKEND=razorpay` | switches the API to Razorpay (default `off`) |
| `AUTOPRINT_V4_RAZORPAY_FEE_BPS` | optional, default 236 (2% + 18% GST) |
| `AUTOPRINT_V4_CONTACT_KEY` | optional; key for the encrypted numbers |

## The webhook (founder sets it up)

- URL while testing: `https://<your-tunnel>.trycloudflare.com/v1/webhooks/razorpay` (see "Try it" below). In production later: `https://autoprint-v4.vercel.app/v1/webhooks/razorpay`.
- Events: `payment_link.paid`, `payment_link.expired`, `payment_link.cancelled`, `refund.processed`, `refund.failed`.
- Secret: any long random string; put the same in `.env` as `RAZORPAY_WEBHOOK_SECRET`. Razorpay asks for OTP 754081 when setting up a test webhook.

## Try it on this PC (test mode; nothing deployed)

One script: `apps\api\.venv\Scripts\python.exe scripts\razorpay_local.py` (serve). It builds a throwaway database on the local PostgreSQL (port 55432) with local file storage (never the live database or storage; no `AUTOPRINT_V4_*`/`RAZORPAY_*` value from the shell is passed on), creates test shop TST001 with "Customers pay online first" ON and one enrolled test shop computer, starts the API on port 8788 with the Razorpay test keys from `.env`, then `cloudflared tunnel --protocol http2 --edge-ip-version 4`. It checks `/health/ready` through the tunnel for up to 60 s; if that fails it prints "Tunnel doesn't work on this network. Switch to your phone's hotspot and run it again." and stops (no other workaround, founder 8 Dec). When it works it prints the webhook URL and the 5 events, re-checks the tunnel every 30 s and warns loudly if it drops, and prints every webhook (status only), every payment event (and whether it came from a Razorpay webhook) and every order state change. It never creates the webhook or uses an OTP: when the founder adds `RAZORPAY_WEBHOOK_SECRET` to `.env`, it notices and restarts the API with it (same address, same database). Ctrl+C drops everything.
Walkthrough, in a second window: `... razorpay_local.py order` (1-page order, prints the Razorpay pay link and the amount with fee), pay it in the browser with Razorpay's test UPI or card, `... razorpay_local.py status` (is the job at the shop's computer? from which event?), `... razorpay_local.py reject` (the shop rejects; the refund is sent; status shows whether `refund.processed` came by webhook).
WhatsApp prepaid needs Meta's webhook to reach this PC (`scripts/whatsapp_local.py`); not tried.

**Runs:** 8 Dec 2026 on the founder's Wi-Fi: throwaway database, API and test shop came up (shop shows online payments = True); cloudflared gave no address within 60 s, so the script stopped with the hotspot message. No webhook, payment or refund yet.
8 Dec, attempt 2, on the founder's phone hotspot (this PC got 192.168.78.x): cloudflared DID give a tunnel address this time, but for 60 s this PC could not look the tunnel's name up (DNS failure), so `/health/ready` never answered through the tunnel and the script stopped as instructed. Not known whether Razorpay itself could have reached it (the script does not test that, by the founder's rule: no other workarounds).

## Razorpay facts used

| Fact | Source | Status |
|---|---|---|
| Create link `POST /v1/payment_links` (amount paise, min 100; `reference_id` unique ≤40; `expire_by` ≥15 min ahead; `notify`; `notes` ≤15; `callback_url` + `callback_method: get`) | docs (sub-agent, 8 Dec) | confirmed by docs **and by a real test-mode call 8 Dec** (status created, `short_url` on rzp.io) |
| Fetch link `GET /v1/payment_links/{id}` | real test-mode call 8 Dec | **confirmed** (same short_url, notes returned) |
| Cancel link `POST /v1/payment_links/{id}/cancel` | real test-mode call 8 Dec | **confirmed** (status then `cancelled`); behaviour on an already-paid link not tried |
| Same `reference_id` again is refused (400) | real call 8 Dec | confirmed; the error text is NOT the "already attempted" the code looks for, so the "read it back by reference" fallback never runs (see open risks) |
| UPI-only links unsupported in test mode; max 30 links in test mode | docs | confirmed (2 of 30 used by the 8 Dec check: 1 created, cancelled) |
| Refund `POST /v1/payments/{id}/refund`, `X-Refund-Idempotency`, statuses pending/processed/failed | docs | confirmed by docs; **not tried for real** |
| Webhook signature, `x-razorpay-event-id`, link event payloads | docs | confirmed by docs; **no real webhook received yet** |
| Refund events `refund.processed` / `refund.failed` and their payload (`payload.refund.entity`, `notes`, `receipt`) | not read | **not confirmed** |
| `trycloudflare.com` accepted as a webhook host | not read | **not confirmed** |
| Refunds in test mode | not found | **not confirmed** |

## Production notes (before live keys)

- **Fixed outbound IP:** the founder turned the IP allowlist off for test keys. Live keys with an allowlist need a fixed outbound IP or a proxy; Vercel functions have no fixed IP on the free plan. Decide before live.
- **Route:** not enabled. All money lands in AutoPrint's Razorpay account. Design section 7: AutoPrint must not hold shop money for real, so **live use needs Route** (or the shop's own account). Route plugs in where marked `ROUTE:` in `apps/api/app/razorpay.py` (shop -> linked account in `upsert_merchant`; transfer on hold after capture; reverse before refund); `finflow_merchant_id = 'razorpay'` becomes the shop's `acc_...`.
- Live mode is refused by code (key prefix check in settings and adapter); removing that check is a deliberate change.
- Razorpay's fee on a refunded payment: not confirmed whether it is returned to AutoPrint. Refunds give the customer the fee back, so AutoPrint may bear it.

## Open risks

- A lost answer when creating a link (timeout after Razorpay made it) leaves that attempt unable to get a link: the second try is refused and the read-back is not reached. Website: "payments unavailable" until the order expires; WhatsApp: the order is cancelled and the customer told to send again. Rare; fix by recognising Razorpay's real duplicate error text (not yet seen) or by fetching links by reference (endpoint unconfirmed).
- If maintenance does not run (Vercel: the scheduler calls `/v1/internal/maintenance`; the shop's poll also runs it), "expired" and "refunded" messages wait for the next run.
- A prepaid WhatsApp customer who taps Confirm twice gets "Already sent to the shop" for the second tap, although the shop has it only after payment.
- Android app 1.0.0 (not yet published) cannot pay; the build after it can (G-57). A 1.0.0 user at a prepaid shop would see a job waiting with no pay button until it expires.

## Vercel PREVIEW test (founder's OK 8 Dec, option A; branch pushed, preview built, waiting for the founder's database)

Why: Razorpay delivered no webhook at all to the free quick tunnel (8 Dec, see the status file). A preview deployment of `wip/2026-12-08-razorpay` gets a real `*.vercel.app` address. Production, `main` and the live database are not touched.

Facts checked 8 Dec (read-only): the Vercel project has **no Preview-scoped variables at all** (`vercel env ls preview`: none); `scripts/set_vercel_env.py` only ever writes Production. So a preview gets ONLY what is added for it: no live database, no live storage, no WhatsApp (routes answer 404). The site deploys from GitHub by itself (HANDOVER), so pushing the branch makes a preview.

Plan, in order:
1. Founder: fix `.env` line 17 (RAZORPAY_KEY_SECRET with RAZORPAY_WEBHOOK_SECRET glued on; still unsaved at 18:10).
2. Founder: new free Supabase project (Postgres + Storage for the preview only); private bucket `print-documents`; copy the transaction pooler URI (port 6543), the project URL and the secret key.
3. Founder: Vercel > Settings > Deployment Protection > Protection Bypass for Automation: create the secret (preview URLs are behind Vercel login by default, which would refuse Razorpay). Availability on Hobby not verified.
4. Preview-scoped variables for branch `wip/2026-12-08-razorpay` only (list in the final report of 8 Dec / below).
5. Push the branch (founder's OK first), read the preview's branch address, set the two address variables, redeploy.
6. Migrations onto the empty preview database through `/v1/internal/migrate`; test shop TST001 with online payments on and a test shop computer; founder updates the Razorpay webhook to the preview URL; order -> pay -> webhook -> reject -> refund webhook.

Variables (Preview, branch `wip/2026-12-08-razorpay`): AUTOPRINT_V4_DATABASE_URL, AUTOPRINT_V4_SUPABASE_URL, AUTOPRINT_V4_SUPABASE_SECRET_KEY (all three from the NEW project, entered by the founder), AUTOPRINT_V4_STORAGE_BACKEND=supabase, AUTOPRINT_V4_STORAGE_BUCKET=print-documents, AUTOPRINT_V4_ENVIRONMENT=production, AUTOPRINT_V4_BACKGROUND_MAINTENANCE=false, AUTOPRINT_V4_MAINTENANCE_TOKEN (new, preview only), AUTOPRINT_V4_FINFLOW_BACKEND=razorpay, RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET, RAZORPAY_WEBHOOK_SECRET, and after the first build AUTOPRINT_V4_WEB_BASE_URL and AUTOPRINT_V4_ALLOWED_ORIGINS = the preview's branch address (without WEB_BASE_URL the return page would be the LIVE site). Not set: every AUTOPRINT_V4_WHATSAPP_*, AUTOPRINT_V4_SUPABASE_PUBLISHABLE_KEY.

### As built (8 Dec 2026, evening)

- Branch pushed: `preview/razorpay-test`, ONE commit (1d33ff1) on top of public `main` b43505d with the tree of
  `wip/2026-12-08-razorpay`, except that AutoPrint's WhatsApp number and its Meta phone number ID in two docs are
  replaced by "(see .env)" (founder's option A; the repository is public). `wip/2026-12-08-razorpay` itself is NOT pushed.
  Secret scan of the pushed commit: no key, token, database URL or `.env` secret; only a fake `rzp_live_...` text in a test
  and in the status file.
- Preview address (branch alias): `https://autoprint-v4-git-preview-razo-72c1e6-zodiacsuraj-5177s-projects.vercel.app`. Vercel's login protects it (`/health` without sign-in: HTTP 302), so Razorpay
  needs the "Protection Bypass for Automation" secret in the webhook URL.
- Preview variables set by Claude with the Vercel CLI, scope **Preview, branch `preview/razorpay-test` only** (values never
  printed; `vercel env ls production` shows none of them): `AUTOPRINT_V4_STORAGE_BACKEND`, `AUTOPRINT_V4_STORAGE_BUCKET`,
  `AUTOPRINT_V4_ENVIRONMENT`, `AUTOPRINT_V4_BACKGROUND_MAINTENANCE`, `AUTOPRINT_V4_FINFLOW_BACKEND`,
  `AUTOPRINT_V4_MAINTENANCE_TOKEN` (sensitive; a new preview-only token, kept in `.env` as
  `AUTOPRINT_V4_PREVIEW_MAINTENANCE_TOKEN`), `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` (sensitive),
  `RAZORPAY_WEBHOOK_SECRET` (sensitive), `AUTOPRINT_V4_PUBLIC_BASE_URL`, `AUTOPRINT_V4_WEB_BASE_URL`,
  `AUTOPRINT_V4_ALLOWED_ORIGINS` (the last three = the preview address). No WhatsApp variable: WhatsApp is off there.
- Founder adds (same scope): `AUTOPRINT_V4_DATABASE_URL` (new project's transaction pooler, port 6543),
  `AUTOPRINT_V4_SUPABASE_URL`, `AUTOPRINT_V4_SUPABASE_SECRET_KEY`; creates the private bucket `print-documents`; pastes
  `supabase/_combined.sql` into the new project's SQL Editor once; turns on Protection Bypass for Automation and puts its
  secret in `.env` as `VERCEL_AUTOMATION_BYPASS_SECRET`.
- `.env` (8 Dec, 18:2x): the glued line was split by Claude at the founder's request; checked: Razorpay accepts the key
  pair (test call 200), webhook secret present and 64 characters, one line per name.
