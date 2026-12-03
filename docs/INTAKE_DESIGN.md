# Orders from WhatsApp and other services (intake connectors)

Status: design, 3 Dec 2026. Decision H-24 (founder), G-45 (model). Built on branch `wip/2026-12-03-whatsapp-intake`; see `docs/IMPLEMENTATION_STATUS.md` for what is built and verified.

## Update 3 Dec 2026 (H-25, G-46): one AutoPrint number, routed by shop code

Customers message **one AutoPrint WhatsApp number**. A channel can now have no shop; such a channel routes each PDF by shop code. Per-shop channels (a shop's own number, or a generic token tied to a shop) still work and ignore codes.

- **Code format:** 3 letters and 3 digits (ABC123), any case, optionally with one space or dash (`abc 123`, `ABC-123`). It must be a word on its own. A code that matches is only used if the shop exists and accepts orders. The code is removed from the caption before copies, colour and pages are read, so its digits are never read as pages.
- **Where the code comes from, in order:** (1) the file's caption; (2) the sender's current shop, set by a text message containing exactly one valid code, valid for 1 hour after that text.
- **No usable code:** the file is validated and **held** for 1 hour (stored like any upload, no order yet). If the same sender sends a valid code in that hour (as a text, or in another file's caption), the held files go to that shop as normal jobs, oldest first. After 1 hour a held file is deleted and recorded as `expired_no_code`.
- **Wrong code** (no such shop, shop not accepting, intake not allowed) or **two different valid codes** in one caption: counts as no code. Never the nearest code.
- **Getting the code there without typing:** the shop poster shows a second QR, "Send on WhatsApp", linking to `https://wa.me/<AutoPrint number>?text=<SHOP CODE>`; the customer taps send, then sends the PDF. Shown only when `AUTOPRINT_V4_WHATSAPP_NUMBER` (public, digits with country code) is set.
- **Visibility:** the founder's `intake-list` counts held, routed-after-hold and expired files per channel. A shop never sees a file that was not routed to it.
- **No reply** still holds (H-24): the customer is not told a file was held or expired. The static business profile text (About / description, set once in Meta) can say "Send the shop code with your PDF".



Customers send a PDF to the shop's WhatsApp number and it reaches the shop app as a job. **AutoPrint never replies** on WhatsApp for now (founder, 3 Dec: replying is a paid service; customers will be moved to the website/app later). The WhatsApp Business account is not set up yet, so the software must be ready to "plug and play" when it is, and other services must be able to plug in the same way.

## How it works

1. A message arrives at a connector endpoint (WhatsApp Cloud API webhook, or the generic endpoint any other service can call).
2. The connector checks the sender is genuine (WhatsApp: `X-Hub-Signature-256` with the Meta app secret; generic: the channel's own token), finds the shop from the channel, and records the message id. A message id seen before is answered "ok" and nothing else happens, so a retried webhook never makes a second job.
3. Only PDFs are accepted. Anything else (text, photos, Word files) is recorded as ignored with a reason and no body; nothing is sent back.
4. The file is downloaded (WhatsApp: Graph API media URL with the access token), size-limited like a website upload, checked with the same PDF validator, stored in the same storage, and turned into an order with the same database functions as a website order: create order, register and finalize the document, quote, submit. The shop's wake signal is sent.
5. Settings come from the message caption when it says something simple ("2 copies", "colour", "both sides", "pages 1-5"); otherwise 1 copy, black and white, one side, all pages. Colour asked at a shop without colour becomes black and white. The caption is shown to the shopkeeper verbatim, so a wrong reading is visible.
6. The job waits for the shopkeeper's approval like every other job. The card shows where it came from ("WhatsApp"), the sender's profile name and the last 4 digits of the number, and the caption. Payment is at the counter.

## Plug and play

- **One table of channels:** each row ties a channel (kind `whatsapp_cloud` or `generic`) to a shop. WhatsApp rows hold the shop's Meta `phone_number_id`; generic rows hold only the hash of their token.
- **Platform settings (Vercel env, git-ignored `.env`):** `AUTOPRINT_V4_WHATSAPP_APP_SECRET`, `AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN`, `AUTOPRINT_V4_WHATSAPP_VERIFY_TOKEN`. When they are empty the WhatsApp endpoint answers 404 and nothing else changes.
- **Founder commands:** `scripts/ap_admin.py` gains commands to add a WhatsApp channel to a shop, add a generic channel (prints its token once), list channels and turn one off.
- **Any other service** (Twilio, Gupshup, an email bot, n8n, Zapier) calls `POST /v1/intake/generic` with header `X-Intake-Token` and a multipart form: `file` (the PDF), `message_id` (its own unique id), optional `sender_name`, `sender_ref` (a phone number or address; only its last 4 characters are kept), `note`.

## Privacy and safety

- The full phone number is never stored. Kept: profile name (cut to 40 characters), last 4 digits, and a keyed hash of the number used only to limit one sender (the same limiter secret as the website).
- Message bodies are never logged or stored, except the caption (cut to 200 characters), which the shopkeeper needs.
- Limits: per sender per hour and per shop, like website uploads. A flood of files ends as jobs that expire unapproved.
- Files follow the existing deletion rules (H-9, G-14).

## Open, for later

- Customers get no confirmation and no pickup code; the shopkeeper identifies them by name and last 4 digits.
- A job not approved within the approval window expires, and the customer is not told.
- The shopkeeper cannot change copies or colour at approval yet; a wrong reading is rejected and sorted out at the counter.
- Photos and Word files are ignored silently.
- Meta's webhook time limit for the synchronous download is unmeasured.
- When replies are allowed: Meta does not charge for messages from customers. Since 1 Oct 2026, replies within 24 hours of the customer's message are also charged after 1,000 free per number per month (Meta pricing page, read 3 Dec 2026 by a sub-agent; the model's earlier "free" claim was out of date). Indian accounts move to INR billing by 31 Dec 2026.
- Meta may require a privacy policy URL before the app can go Live; the site has no privacy page yet.
- Meta retries a webhook for up to 7 days; a media download link lasts 5 minutes; the media id lasts 7 days.

## Routing rules as built and tested (3 Dec 2026, founder's five cases)

- **Sender identity:** a keyed hash (HMAC-SHA256 with the server's limiter secret) of the sender's number. The full number is never stored; the shop sees only the profile name and last 4 digits.
- **Memory:** a valid code, sent as a message or written with a file, is remembered for that sender for **1 hour from that code**. Later files do not extend it; a new code replaces it.
- **Unusable code** (unknown, inactive shop, two codes), sent as a message or with a file: the remembered shop is **forgotten**, and the file is held. Never the earlier shop, never the nearest code.
- Case tests in `apps/api/tests/test_intake.py`: `test_case1..5_*`, `test_code_with_the_first_file_carries_to_the_next_files`, `test_an_unusable_code_never_falls_back_to_the_earlier_shop`, `test_a_code_is_forgotten_after_one_hour`.
- **Remaining risk:** a customer who sent shop A's code and, within the hour, sends a file to shop B **without any code and without scanning B's poster** reaches shop A, the shop they named. The shopkeeper at A approves every job, so it does not print by itself, but A sees the file.

## Update 3 Dec 2026 (H-26, G-47): WhatsApp conversation with confirmation

AutoPrint replies on WhatsApp. Supersedes "no reply" for WhatsApp channels only (generic channels unchanged).

**Conversation**
| Customer sends | AutoPrint replies | State |
|---|---|---|
| Valid shop code (text, or poster QR) | "You're printing at *Shop*. Send your PDF. You can add settings like: 2 copies colour both sides pages 1-5." | sender's shop = that shop, 1 hour |
| Unusable code (unknown, inactive, two codes) | "We couldn't find shop QQQ000. Check the code on the shop's poster (3 letters and 3 numbers)." | remembered shop forgotten |
| Other text, no shop, nothing pending | "Send the shop code from the poster (like ABC123), then your PDF." | - |
| Other text, shop known | "Send your PDF to print at *Shop*." | - |
| PDF, shop known (caption code, or remembered) | Settings summary: file, pages, copies, colour or B&W, one/both sides, pages, price; buttons Confirm / Change / Cancel | draft pending |
| PDF, no shop | "Got your PDF. Which shop? Send the code from the poster (like ABC123)." | held; the code turns each held file into a draft and sends its summary |
| Not a PDF (photo, Word, audio...) | "We can only print PDF files. Please send your file as a PDF." | - |
| Unreadable or locked PDF, too large | Reason in one line, ask to send another PDF | - |
| Confirm | "Sent to *Shop*. Your code is *K2D6*: show it at the counter. Pay at the counter." | job created (awaiting shop approval) |
| Confirm again (or on a confirmed draft) | "Already sent to *Shop*. Your code is *K2D6*." | no new job |
| Change | "Type your settings, for example: 2 copies colour both sides pages 1-5" | draft changing |
| Text while a draft is changing | "Here is what we understood: ..." + buttons | draft pending again |
| Cancel | "Cancelled. Nothing was sent to the shop." | draft cancelled, file deleted |
| Tap on an expired or cancelled draft | "That file has expired. Please send it again." | - |

**Rules**
- Replies go to the `from` number of the incoming message, held in memory for that request only. Never stored, never logged. The sender is otherwise known only by the keyed hash and the last 4 digits.
- 24-hour window: a reply is sent only when the incoming message's timestamp is less than 23 h 50 min old. No templates.
- Duplicate delivery (same message id): no work, no second reply. Repeated taps: the draft's state decides (one statement changes pending -> confirmed).
- Unconfirmed files: deleted 1 hour after the last prompt about them, never later than 24 hours after arrival. Held files (no shop): 1 hour, as before. Cleanup also runs on each incoming webhook.
- A failed send is logged (reason code only) and does not fail the webhook; the work is not repeated.
- Settings typed after Change use the caption parser; anything it cannot read is ignored and the summary shows what was understood. Colour at a black-and-white shop: the summary says the shop prints black and white only.
- Several PDFs: each gets its own summary and buttons.
- The shop still approves every job in the shop app.
- Not built: "your print is ready" (it needs the number kept until printing; founder decision needed); images and Word files.
