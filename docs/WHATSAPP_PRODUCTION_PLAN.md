# WhatsApp to production: plan (4 Dec 2026)

Founder's goal: the local prototype (passed 4 Dec on the founder's phone) becomes a product real customers and shops use daily. Phases wait for the founder's "go"; nothing is deployed, pushed to `main`, or changed live without explicit approval. Phase 1 below; Phases 2 and 3 are planned after Phase 1.

## Facts checked before planning (4 Dec 2026)

- **Vercel:** team `zodiacsuraj-5177s-projects`, plan **hobby**, status active, no block recorded now (`softBlock` null; Vercel API, read by the model). Project `autoprint-v4`: Fluid compute on, region `bom1` (Mumbai), `maxDuration` 30 s in `vercel.json`.
- **The earlier 402:** not found in the docs or in Vercel's current account data. A paused Vercel deployment answers 402 Payment Required; the account was paused on 2 Nov for Fluid Active CPU (4 h a month on Hobby). So it was most likely that pause, but this is **inferred, not proven**: Vercel's API no longer shows the event.
- **Supabase:** free project; paused for inactivity twice (16 Nov, 3 Dec).
- **Code:** the WhatsApp webhook does everything inline (download, page count, storage, reply) before answering; Meta wants a quick 200. `scripts/set_vercel_env.py` refuses to run because it reads `.vercel/project.json`, but this checkout is linked through `.vercel/repo.json` only. The shop app's WhatsApp label is built on the branch, app still 4.0.8; the payments branch already claimed 4.0.9 and migrations 0023/0024.

## Phase 1: go live safely

### 1. Webhook that answers fast, with the work done after the answer
- **Inbox:** the webhook checks the signature, stores each message in a new `ap.intake_inbox` (unique on Meta's message id, so retries are free), and answers 200 in well under a second.
- **Work after the answer:** Python on Vercel has no `waitUntil`, so after storing, the webhook starts a separate call to an internal worker route (`/v1/internal/intake-work`, maintenance token) without waiting for it. That call runs in its own invocation (up to 30 s; PDFs up to 25 MB). Texts and taps take about 1 s, so they are worked in the same request before answering.
- **Backoff:** an inbox item that fails is retried at 30 s, 2 min, 10 min and 1 h. "Due" items are picked up by the next webhook, every shop-app poll and the maintenance run. Out-of-order messages are handled the way the routing already handles them: a PDF before its code is held, and a tap on a finished draft gets "already sent".
- **The phone number while work is pending:** a reply after the answer needs the customer's number, so the inbox (and a reply outbox for retries) must keep it until sent. Stored **encrypted** (AES-GCM, key `AUTOPRINT_V4_DATA_KEY`, never in the database), deleted when the item is done, and never kept past 24 hours. **Decision needed:** this relaxes "never store the full number" to "store it encrypted for minutes". `privacy.html` is updated in the same change.
- **Never lose or duplicate:** Confirm is already one transaction. Inbox and outbox rows are claimed with `FOR UPDATE SKIP LOCKED`. A reply is retried only when Meta did not accept it (no message id returned).

### 2. Token
- Step-by-step guide for a system-user token with only `whatsapp_business_messaging` and `whatsapp_business_management`, set to never expire (`docs/pilot/WHATSAPP_SETUP.md`).
- The server checks the token at most every 10 minutes when a send fails with 190, and records `token_invalid` with Meta's code and subcode (never the token). `/v1/internal/status` and `ap_remote.py status` show it. Phase 2 monitoring alerts on it.

### 3. Settings
Vercel production environment, all from `.env` through `scripts/set_vercel_env.py` (names printed, values never):
`AUTOPRINT_V4_WHATSAPP_APP_SECRET`, `AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN`, `AUTOPRINT_V4_WHATSAPP_VERIFY_TOKEN` (sensitive), `AUTOPRINT_V4_WHATSAPP_NUMBER` (public), `AUTOPRINT_V4_DATA_KEY` (new, sensitive; the script generates it locally once), plus the existing ones. The script's guard is fixed to accept `.vercel/repo.json`.

### 4. Shop app 4.0.9
The WhatsApp label (source, sender name and last 4 digits, note) is built and unit-tested. Bump to **4.0.9**, build the installer, test it against the local runner with a paired shop app, then give install steps. The payments branch moves to 4.0.10.

### 5. Deploy plan (for approval when Phase 1 is built)
1. All suites green (API, database, web, desktop); counts reported.
2. Founder approves. The model sets the settings with `set_vercel_env.py`, merges the branch to `main`, and pushes; Vercel deploys.
3. `ap_remote.py migrate` (0023, additive; old shop apps ignore the new job fields), then `ap_remote.py intake-add-whatsapp --phone-number-id <test number id>`.
4. Founder sets Meta's callback to `https://autoprint-v4.vercel.app/v1/intake/whatsapp` (fixed; same verify token).
5. Phone test: TST001, PDF, Change, Confirm (the job shows in the shop app with the WhatsApp label), Cancel, "hi", a photo.
6. **Rollback:** Vercel "Instant Rollback" to the previous deployment; `ap_remote.py intake-disable`; Meta callback removed. Migration 0023 is additive and stays.

### Risks and open decisions (founder)
1. **Vercel Hobby is for personal, non-commercial use** (Vercel's terms as the model understands them; the founder should read them). Real shops are commercial use. Options: Vercel Pro (about $20 a month), accept the risk for the pilot, or move the API to a free host that allows commercial use. Also the 4 h a month CPU limit that paused the account once.
2. **Supabase free pauses after about a week idle.** Daily shop traffic prevents it; a quiet week takes the service down.
3. **Encrypted number for minutes** (above): needed for fast answers to Meta.
4. **Background trigger:** the self-call plus pick-up on each webhook and poll covers normal traffic. A quiet period with a failed item waits for the next event. GitHub Actions (off) or an outside cron would close that gap. Keep Actions off?
5. **Testing environment:** a preview deploy needs its own database. A second free Supabase project as staging is recommended over touching live data.
6. Migration numbering: 0023 here; payments moves to 0024 and 0025.

## Phase 2 draft: customer messages (for the founder's approval; NOT in the code yet)

Current texts are in `apps/api/app/intake.py` (constants `TEXT_*`, `FILE_REPLIES`, `draft_summary`). Proposed: shorter, one idea per message, "pay at the counter" said once (in the summary), the page count instead of a long file name, the pickup code's life stated. `*bold*` is WhatsApp bold.

| When | Now | Proposed |
|---|---|---|
| Valid shop code | You're printing at *{shop}*. Send your PDF. You can add settings like: 2 copies colour both sides pages 1-5. | *{shop}* ✓ Send your PDF. Tip: add "2 copies colour both sides" with it. |
| Unknown code | We couldn't find shop {code}. Check the code on the shop's poster (3 letters and 3 numbers). | No shop has code {code}. The code is on the shop's poster, like ABC123. |
| Two codes | Please send one shop code at a time. … | Please send just one shop code. |
| "hi", help, anything else, no shop yet | Send the shop code from the poster (like ABC123), then your PDF. | Hi! To print: 1. send the shop code from the poster (like ABC123) 2. send your PDF. That's it. |
| Other text, shop known | Send your PDF to print at *{shop}*. | Send your PDF for *{shop}*. Type "help" for help. |
| PDF but no shop | Got your PDF. Which shop? Send the code from the poster (like ABC123). | Got it. Which shop? Send its code (like ABC123). |
| Not a PDF | We can only print PDF files. Please send your file as a PDF. | Please send a PDF. (Photos: coming soon. Word: "Save as PDF" first.) |
| Summary (with buttons) | *file* (N pages) / Shop / 2 copies, colour, both sides, all pages / Price: ₹32, pay at the counter | *{shop}* · {N} pages / 2 copies · colour · both sides / *₹32*, pay at the counter / (button row: Confirm · Change · Cancel) |
| Confirm | Sent to *{shop}*. Your code is *{code}*: show it at the counter. Pay at the counter. | Sent ✓ Your code: *{code}*. Show it at *{shop}* today. |
| Confirm again | Already sent to *{shop}*. Your code is *{code}*. | Already sent. Your code: *{code}*. |
| Change | Type your settings, for example: 2 copies colour both sides pages 1-5 | Type what you want, like: 2 copies colour both sides pages 1-5 |
| After change | Here is what we understood: … | Got it: … (then the summary) |
| Cancel | Cancelled. Nothing was sent to the shop. | Cancelled. Nothing was sent. |
| Expired file | That file has expired. Please send it again. | That file expired. Please send it again. |
| Locked PDF | This PDF is locked with a password. … | This PDF has a password. Please send one without. |

Open for the founder: the pickup code's life. Today an order not approved within 1 hour expires, and a code can be reused after its order ends; "today" is the simple promise if the shop approves within the hour. Emoji (✓): keep or drop?
