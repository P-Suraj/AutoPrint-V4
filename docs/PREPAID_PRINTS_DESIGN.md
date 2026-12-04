# Prepaid prints: design (4 Dec 2026)

Founder's request, 4 Dec 2026: "think about how to integrate payments into it. shop keeper wants requests which are already paid. many said if print job with payment arrives they will adopt autoprint without any hesitation."

Design and research only. No code, migration, deploy or live call was made. Web facts carry their source and the date read (all read 4 Dec 2026 unless marked). Anything not confirmed is marked **not confirmed** and listed in section 10.

## 1. The answer in short

- What shops are asking for is a request that is **already paid and confirmed by a machine**, not one where "the customer says paid". The `upi_direct` rail built in October (shopkeeper checks his own UPI app) does not give that. Only a payment gateway can.
- **Recommendation: Razorpay Payment Links + Razorpay Route**, under one AutoPrint Razorpay account. Each shop becomes a Route "linked account" that AutoPrint creates from the shop's name, phone and bank account or UPI ID: no gateway sign-up and no KYC portal for the shopkeeper. The money sits with Razorpay (the licensed payment aggregator) and Razorpay settles it to the shop. The shop share is held until the job prints, so a refund is simple. Cost for a ₹30 job is about ₹0.74.
- **Three things can stop this, and each needs the founder:** (1) it changes P-1 (AutoPrint becomes the merchant Razorpay contracts with, though it never holds the money); (2) Razorpay must approve AutoPrint's Route use case, and since the Sept 2025 RBI rules Route asks for ₹40 lakh turnover or a self-declaration (section 4.1); (3) a chartered accountant should confirm the GST and TDS position of a platform that collects for shops (section 7).
- **Fallback if Razorpay refuses Route:** each shop opens its own Razorpay account and connects it to AutoPrint through Razorpay's Technology Partner OAuth (the FinFlow V2 plan's target, G-27/G-28). This fits P-1 as written, but every shopkeeper goes through gateway KYC himself.
- **Until either is live**, pilot shops keep pay-at-counter (built) or the `upi_direct` rail (built on the payments branch, never tested on a real phone).

## 2. What already exists (branch `wip/2026-10-07-payments`, worktree `F:\Projects\AutoPrint-V4-payments`, local only, never pushed)

| Part | State | Source |
|---|---|---|
| Shop settings | `online_payments` on/off, `print_mode` manual/auto, `payment_rail` (`upi_direct` or `verified`), `upi_vpa`, `upi_payee_name`; all shops start OFF; settings copied onto each order when it is sent | `supabase/migrations/0024_online_payments.sql` header and settings section |
| Job state `awaiting_payment` | Own file because a new enum value cannot be used in the same transaction | `0023_payment_states.sql` |
| Print gate | Approve, claim and "print again" refuse unless the payment is `not_required` or `paid` and no refund was asked for that job (`ap.print_gate_open`) | `0024` rules 1 to 3 |
| Payment records | `ap.payment_attempts` (every provider reference for an order), `ap.payment_events` (each confirmation acted on once, no body kept), `ap.refunds` (per file, or whole payment when it arrived too late or twice) | `0024` |
| Functions | `payment_start`, `payment_attach`, `payment_captured`, `payment_failed`, `payment_claimed` (UPI "I have paid"), `request_refund` (trigger on job end), `refunds_to_send`, `refund_sent`, `refund_result` | `0024` |
| Timers | 20 min to pay (H-14); 1 h to approve counted from payment (G-17); AUTO job not picked up in 15 min falls back to approval (G-18); failed paid job refunded after 1 h unless "Print again" (G-20) | `0024`, DECISIONS G-17, G-18, G-20 |
| Modes (P-3) | OFF: unchanged. ON + MANUAL: pay, then shopkeeper approves. ON + AUTO: prints on confirmed payment, only on rail `verified` (G-31) | `0024` header |
| API | `apps/api/app/finflow.py`: client for FinFlow V2 (`HttpFinFlow`) and a pretend service (`AUTOPRINT_V4_FINFLOW_BACKEND=fake`, refused in production); payment webhook handling; `POST /v1/shop/payments/upi`; founder route `ap_remote.py payments --rail` | payments branch `docs/IMPLEMENTATION_STATUS.md`, "AutoPrint API speaks FinFlow V2" |
| Website | Pay by full-page redirect to a `checkout_url` (no provider script, fits the site's CSP); UPI rail screens; dashboard "Get paid by UPI" with a self-check QR | same file, "Website" |
| Windows app | Paid marks, "customer says paid" card, "Return ₹X" reminder; version 4.0.9 on that branch (must move to 4.0.10, G-48) | same file |
| FinFlow V2 | Separate small service, `F:\Projects\finflow-V2` (local git, no remote): UPI pay page, "I have paid", records, catch-up routes; 112 tests | `SPEC.md`, `FINFLOW_V2_PLAN.md` |

**Tested (local only):** database 102 passed (5 files), API 30 + whole Python suite 367 passed on 8 Oct; after the 3 Dec renumbering 68 + 35 passed; `run_local_demo.py check` PASS with FinFlow V2 in the middle; screens seen in Chromium at 360 px.

**Never tested:** any real phone or UPI app (the decisive unknown for `upi_direct`); any real gateway or sandbox; the Windows app against a server; anything deployed (FinFlow V2 has no host); the merged tree with `main`. Known gaps left open there: customer pays but never presses "I have paid"; wake signal not sent when a job becomes visible after payment (shop sees it up to 5 min late); no retry of FinFlow's confirm call; catch-up routes unused.

## 3. What the shopkeeper and customer see (recommended design)

### Shopkeeper (Windows app)
- A request appears **only once it is paid**, marked green **"PAID ₹32 · UPI"** (G-25 already: the shop never sees an unpaid request).
- MANUAL (default): he looks and taps Approve; it prints. Reject: "₹32 goes back to the customer automatically." Nothing to return by hand.
- AUTO (opt-in per shop): it prints as soon as Razorpay confirms; his job is to have it ready when the customer arrives.
- Dashboard shows "Paid today ₹X, sent to your bank/UPI" (from Razorpay transfer records). Settlement: about 2 working days to a bank account, a few minutes to a UPI ID (Route docs, below).

### Customer on WhatsApp
1. Sends code and PDF, sees the settings summary, taps **Confirm** (as today, G-47).
2. Reply: "Pay ₹32 to send this to *Shop*. Link works for 20 minutes." with one URL button **Pay ₹32** (an interactive call-to-action URL message, inside the 24-hour window, no template). The link is a Razorpay Payment Link; on a phone it offers the UPI apps.
3. After paying, Razorpay sends the customer to `callback_url` = `https://wa.me/<AutoPrint number>?text=PAID%20K2D6`. The customer taps Send, which gives AutoPrint an incoming message to answer: "Paid ₹32. Sent to *Shop*. Your code is *K2D6*." This keeps G-47's rule (every message answers an incoming one; no phone number stored). A second button on the step 2 message, **I've paid**, does the same for anyone who does not come back automatically. **Not confirmed:** that the redirect back to `wa.me` works after the UPI app hands back.
4. The job reaches the shop only on Razorpay's server-side confirmation (P-4), never on the customer's message.
5. **Not paid in 20 minutes:** the link expires (Razorpay's minimum is 15 min), the order expires, the file is deleted. A later "PAID" text gets "That payment window closed. Send the PDF again." Money that still arrives for an expired order is refunded whole (G-24, built).
6. **Shop rejects, or print fails and nobody presses Print again within 1 h:** refund to the customer's UPI account automatically (built rules G-20, G-24). Because the shop's share is held until printing (section 5), the refund needs no money back from the shop. The customer is told only if he messages (no stored number); the website order page shows it.

### Customer on the website
Unchanged from the payments branch: order page shows "Pay ₹32", full-page redirect to the Payment Link, back to the order page, which reads the state from the server. Only the provider behind `checkout_url` changes.

## 4. Options compared

Cost line: ₹30 job, UPI. Razorpay standard pricing says UPI "2% platform fee. The MDR is zero", plus 18% GST on the fee: ₹0.60 + ₹0.11 = **₹0.71**; Route adds 0.1% per transfer (+GST): about ₹0.035 (https://razorpay.com/pricing/). Whether the fee is kept on a refunded payment: **not confirmed**.

| | A. Razorpay Route (recommended) | B. Shop's own Razorpay account via Partner OAuth | C. UPI direct to shop's UPI ID (built) |
|---|---|---|---|
| Cost per ₹30 job | ~₹0.74 | ~₹0.71 | ₹0 |
| Confirmed automatically | Yes (Razorpay webhook) | Yes | **No**: shopkeeper checks his UPI app |
| AUTO printing possible | Yes | Yes | No (G-31) |
| Refund | Automatic (reverse held transfer, refund) | Automatic | Shopkeeper returns cash/UPI by hand (G-32) |
| Founder setup | One Razorpay account (KYC), apply for Route, written use-case, turnover proof or self-declaration; CA advice | Apply to Technology Partner programme (outcome, cost, time unknown); build OAuth | None beyond what exists |
| Each shop's setup | Give name, phone, bank account or UPI ID; AutoPrint creates the linked account, "created and activated immediately", bank checked by penny test | Full Razorpay sign-up: PAN, CKYC or video KYC, bank; review "3-4 business days"; then "Connect" | Type UPI ID once, self-check QR |
| Fits P-1 as written | **No** (AutoPrint is the Razorpay merchant; money is held by Razorpay, not AutoPrint) | Yes | Yes |
| Main risk | Razorpay refuses Route (₹40 lakh turnover rule); GST/TDS duties for AutoPrint | Partner approval; shops drop out at KYC (H-15: "shopkeeper might hesitate complicated process") | Not "already paid"; does not meet the request |

Cashfree Easy Split and PayU split settlements are the same shape as A (platform account, vendors/child merchants, split on capture). Cashfree: platform fee 1.95% to 2% (page does not map rates to modes), split 0.20% to 0.25%, zero setup fee, vendor KYC by PAN etc., T+1/T+2 settlement. PayU: UPI "varies by business type", cards/netbanking 2%, GST extra; child merchants verified by PayU "by two working days", the parent must be enabled for the aggregator flow. Neither offers something A does not; both fall under the same 2025 RBI rules (Cashfree says vendor KYC supports "PA-PG" compliance). Razorpay is preferred because the FinFlow V2 plan, the contract and the founder's actions (H-14) are already Razorpay, its Payment Links need no allowlisting for WhatsApp, and its Route API is public.

### 4.1 The Route eligibility catch (Razorpay Route FAQ, Sept 2025 RBI PA directions)
"Domestic turnover above ₹40 Lakhs or export turnover above ₹5 Lakhs in FY26 or FY25", proven by GST-3B; "If you aren't GST-registered or this is your first year, you can submit a self-declaration"; "payer-payee transparency": the linked account must be the party that serves the customer (true here: the shop prints), with a written use case reviewed in 5 to 7 business days. Users who did not qualify had Route switched off from 1 Jan 2026 (https://razorpay.com/docs/payments/route/faqs.md, https://razorpay.com/docs/payments/route/). **Not confirmed:** whether a new, unregistered, zero-turnover platform is accepted on a self-declaration. This is the first thing the founder must ask Razorpay.

### 4.2 WhatsApp's own Payments API (India)
Meta supports `order_details` messages paid by UPI intent or by a gateway (Razorpay, PayU, BillDesk, Zaakpay; "Enhanced Payment Links" for Razorpay, PayU, Cashfree, Razorpay needs no allowlisting). Each order names a pre-made `configuration_name`; gateway status comes by webhook, which Meta says must not be relied on alone (use the lookup API); refunds via `POST /<PHONE_NUMBER_ID>/payments_refund`. Requirements: a verified business with a verified WhatsApp account, a messaging tier, the gateway account owner authorising the link in Meta Business Suite; some modes in beta needing Meta's access. Meta's own fees are not stated on those pages (https://developers.facebook.com/docs/whatsapp/cloud-api/payments-api/payments-in, .../payments-in/pg, .../payments-in/upi-intent).
**Verdict:** not for the pilot. It needs Meta business verification first, and with per-shop gateway accounts (option B) each shop owner would have to link his account into AutoPrint's Meta Business Suite. With Route (one AutoPrint account, one payment configuration) it becomes a later polish: a native pay card in the chat instead of a link. A plain URL button gets the same money flow now.

### 4.3 The zero-fee route, honestly
A `upi://pay?pa=<shop VPA>&pn=<name>&am=32.00&tn=AutoPrint K2D6` link or QR costs nothing and the money goes straight to the shop. **There is no free, reliable way for AutoPrint to learn that it was paid.** UPI has no public API for a personal or small-merchant VPA; notifications reach only the payee's app or soundbox; UPI Collect for merchant payments was discontinued (Razorpay says from 28 Feb 2026; Cashfree says collect to a UPI ID is discontinued for P2M per NPCI/RBI). Any webhook means a gateway or a bank merchant API, both with KYC and a fee. Also: whether UPI apps accept a prefilled-amount intent to a personal VPA from a link was **not confirmed** (only a vendor claim that browser deep links "often trigger risk policy blocks"). So option C stays what G-30 says: the shopkeeper's approval is the confirmation.

## 5. Recommended design, in detail (option A)

- **Accounts:** one AutoPrint Razorpay account (test mode first). Per shop: one Route linked account, created by the founder tool from name, phone, email (Razorpay needs an email for dashboard access), and a bank account or UPI ID. A UPI ID gets instant settlement ("within a few minutes", up to ₹1 lakh per transfer); a bank account "2 working days" (https://razorpay.com/docs/payments/route/linked-account/).
- **Payment:** FinFlow V2 creates a Payment Link (UPI link where possible; "UPI Payment Links is not supported in Test Mode"), `reference_id` = the payment attempt (max 40 characters), `expire_by` = now + 20 min (minimum 15), `callback_url` as in section 3 (https://razorpay.com/docs/api/payments/payment-links/create-standard.md).
- **On capture** (webhook, verified, plus lookup as a fallback): FinFlow calls `POST /v1/payments/:id/transfers` for the shop's share, **on hold**; AutoPrint's existing `payment_captured` moves the job to awaiting approval (MANUAL) or approved (AUTO) and sends the wake signal (the known gap, must be added).
- **When the job prints** (attempt reported sent to printer): release the hold, Razorpay settles to the shop. **When it must be refunded:** reverse the held transfer (`POST /v1/transfers/:id/reversals`), then refund. Route APIs listed at https://razorpay.com/docs/api/payments/route.md. **Not confirmed:** the exact on-hold/release fields and whether a reversal after settlement debits the shop or AutoPrint's balance; holding until print avoids the second case.
- **Fee:** AutoPrint takes no commission (G-16). The ~₹0.74 is either taken from the shop's transfer (shop gets ₹29.26) or added to the customer's price. Founder decision.
- **Where the code lives:** FinFlow V2 (P-2 stands; its contract and AutoPrint's client already exist). FinFlow V2 swaps its planned per-shop "connection" (OAuth) for a per-shop "linked account id". Hosting is still open (P-5).

## 6. Phased plan (pilot first)

| Phase | What | Who | Done when |
|---|---|---|---|
| 0. Ask | Open a Razorpay account (test mode); ask Razorpay in writing: Route for a new, unregistered, zero-turnover platform on self-declaration? Fee on refunds? Speak to a CA about GST/TDS (section 7). Decide P-1 change | Founder | Razorpay's written answer |
| 1. Merge base | Phase 1 WhatsApp is live; merge the payments branch into it with migrations renumbered after `main`'s newest (today 0023 intake, so payments become 0024 and 0025, or later if Phase 1/2 add files), Windows app 4.0.10, add the wake signal on capture | Model | Full suites green on the merged tree |
| 2. Sandbox | FinFlow V2 Route rail against Razorpay test mode: link, capture webhook, on-hold transfer, release, reversal + refund; WhatsApp Pay button and `wa.me` return on the founder's phone | Model + founder's phone | Each step seen once in test mode |
| 3. One shop, real money | The pilot shop as one linked account, ON + MANUAL; founder pays ₹2 jobs; refund drill; settlement seen in the shop's account | Founder + shopkeeper | A week of real jobs, no money lost or stuck |
| 4. More shops, AUTO | Founder tool to add linked accounts; AUTO offered to shops that ask | Model | |
| Later | WhatsApp native pay card (Payments API) once Meta business verification is done | | |

If Razorpay refuses Route at phase 0, phases 2 to 4 switch to option B (FinFlow V2's original OAuth design), and the pilot keeps pay-at-counter or `upi_direct` meanwhile.

## 7. Regulation (short; not legal advice)

- RBI's "Regulation of Payment Aggregators Directions, 2025" (15 Sept 2025): non-bank aggregators needed authorisation (apply by 31 Dec 2025); merchant funds kept in escrow with a scheduled bank and settled within set timelines (https://rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12896; summary via press coverage, the full text was **not read**).
- Why Route keeps AutoPrint out of PA licensing: the customer pays Razorpay, the authorised PA; the money sits in Razorpay's escrow and Razorpay settles to the shop's account. AutoPrint never receives the money in its own bank account. That is exactly the case Razorpay's "payer-payee transparency" check is for. **Not confirmed** by a lawyer; it is the providers' model, not a ruling.
- What is **not** allowed: AutoPrint collecting into its own bank account (or the founder's UPI ID) and paying shops later. That would be acting as an unlicensed aggregator. Do not do it, even "for the pilot".
- Tax, **not researched, ask a CA:** a platform that collects payment for suppliers may be an "electronic commerce operator" with compulsory GST registration and TCS, and income-tax TDS under section 194-O. Applies to option A, not to B or C.

## 8. Reuse and change

**Reuse as is:** job state `awaiting_payment`; print gate; one confirmation acts once; refund rules and `ap.refunds`; timers; P-3 modes; website redirect pay flow; Windows app paid card; fake payment backend for tests; FinFlow V2's service shell, webhook verification, outbox and catch-up routes.

**Must change:**
- Migrations: payments' `0023_payment_states` and `0024_online_payments` clash with `main`'s `0023_intake_channels`. Rename to the next free numbers after whatever is on `main` at merge time (today 0024 and 0025). Both were never applied live, so renaming is allowed; update `test_migrate_endpoint.py` and the other files listed in the 3 Dec status entry.
- WhatsApp intake: `intake.py` already calls `submit_order`, so an online-payments shop's WhatsApp order would correctly wait for payment. But the order secret there is a throwaway hash and the Confirm reply says "Pay at the counter". Needed: Confirm calls `payment_start` server-side and replies with the Pay button; a "PAID <code>" text and the "I've paid" tap look up the payment and answer.
- Wake signal on capture (gap recorded 3 Dec).
- FinFlow V2: Razorpay Route rail (linked account per shop, Payment Link, on-hold transfer, release on print, reversal + refund). Release needs a new AutoPrint to FinFlow message "job printed".
- Windows app 4.0.10; drop the "customer says paid" wording for shops on the Route rail.
- `privacy.html`: Razorpay as a processor of payment data.

## 9. Open decisions for the founder

1. Change P-1 to "AutoPrint never holds shop money; it may be the gateway merchant while Razorpay settles straight to the shop" (needed for option A)?
2. Ask Razorpay now about Route eligibility on self-declaration, and accept option B if refused?
3. Who pays the ~₹0.74 per ₹30 job: shop (deducted) or customer (added to price)?
4. Speak to a CA about GST/TCS and TDS before real money on option A?
5. Default print mode for paid shops: MANUAL (recommended) with AUTO on request?
6. Keep `upi_direct` (shopkeeper confirms) as the no-fee choice for shops that refuse a gateway, or drop it?
7. FinFlow V2 hosting (P-5): a second free Vercel project (Hobby commercial-use risk applies) or fold the Razorpay calls into the AutoPrint API (would change P-2)?
8. Pay window: keep 20 minutes (H-14)?

## 10. Not confirmed

- Razorpay accepting a new, unregistered, zero-turnover AutoPrint for Route on a self-declaration.
- Whether an unregistered individual's Razorpay account can use Route at all.
- Linked-account KYC beyond name, contact, email, bank/VPA (PAN? business type? individuals allowed?): docs read did not say.
- Exact on-hold/release fields for transfers; who bears a reversal after settlement.
- Whether Razorpay keeps its fee on refunded payments; refund speed to UPI.
- Redirect from a Payment Link back to `wa.me` after a UPI app; whether WhatsApp's in-app browser handles the UPI hand-off.
- Meta's charges and Cloud API availability for the WhatsApp Payments API; whether one WABA can hold many payment configurations.
- Whether UPI apps accept a prefilled-amount link to a personal VPA (option C).
- Cashfree's UPI rate (page shows 1.95% and 2.0% without saying which mode); PayU's UPI rate.
- The status of the 0.4% UPI MDR above ₹2,000 (press reports conflict; irrelevant to ₹30 jobs).
- GST/TCS and section 194-O duties for AutoPrint under option A.
- Full text of the RBI 2025 PA directions (only the index page and press summaries were seen).

## Sources (read 4 Dec 2026 unless stated)

- Razorpay Route overview: https://razorpay.com/docs/payments/route/
- Razorpay Route FAQ (RBI eligibility, fees, reversals): https://razorpay.com/docs/payments/route/faqs.md
- Razorpay linked accounts: https://razorpay.com/docs/payments/route/linked-account/
- Razorpay Route APIs: https://razorpay.com/docs/api/payments/route.md
- Razorpay pricing: https://razorpay.com/pricing/
- Razorpay Payment Links create: https://razorpay.com/docs/api/payments/payment-links/create-standard.md
- Razorpay KYC for unregistered businesses (search summary): https://razorpay.com/docs/payments/business-types-kyc-documents/ , https://razorpay.com/docs/payments/faqs
- Razorpay Technology Partner OAuth (read 7 Oct 2026, not re-read): https://razorpay.com/docs/partners/technology-partners/onboard-businesses/integrate-oauth
- Razorpay UPI Collect deprecation: https://razorpay.com/docs/announcements/upi-collect-migration/recurring-payments/custom-checkout
- Cashfree charges: https://www.cashfree.com/payment-gateway-charges/ ; Easy Split vendors: https://www.cashfree.com/docs/payments/split/vendor/add ; UPI collect: https://www.cashfree.com/docs/payments/manage/payment-methods/upi-collect
- PayU pricing: https://payu.in/pricing/ ; split settlements: https://docs.payu.in/docs/introduction-split-settlements
- WhatsApp Payments API India: https://developers.facebook.com/docs/whatsapp/cloud-api/payments-api/payments-in , .../payments-in/pg , .../payments-in/upi-intent
- RBI Payment Aggregator Directions 2025: https://rbi.org.in/Scripts/BS_ViewMasDirections.aspx?id=12896
- PhonePe on deep-link risk blocks (vendor claim): https://business.phonepe.com/upi-intent-flow

**Founder decision H-31 (4 Dec 2026):** paying online is optional; the unpaid path (pay at the counter) always stays, on the website and on WhatsApp.

## Appendix: email to Razorpay about Route (draft, 4 Dec 2026; not sent)

Send from the founder's own address to Razorpay sales/support (address to be chosen by the founder from razorpay.com/contact). Payments are optional for customers (H-31); this only asks whether Route is open to AutoPrint at all.

> **Subject:** Razorpay Route for a new platform with no turnover yet (self-declaration?)
>
> Hello Razorpay team,
>
> I am building AutoPrint, a service for small print shops near colleges in India. A student sends a PDF from the website or WhatsApp, the shop approves it and it prints on the shop's own printer. Today the student pays at the counter. Many shopkeepers have asked for orders that arrive already paid, so I would like to add optional online payment, with the money going to each shop.
>
> The plan is Payment Links + Route under one AutoPrint account: each shop is a linked account (small shops, mostly sole proprietors with a bank account or UPI), the payment is transferred to the shop when the job prints and held until then, and a rejected or failed job is refunded to the student. Typical payment: ₹2 to ₹100.
>
> AutoPrint is new: it is not yet a registered company (I would start as an individual or sole proprietor), has no GST registration and has zero turnover so far.
>
> 1. Can a new, unregistered platform with zero turnover use Route? If the RBI payment-aggregator rules apply, is a self-declaration accepted at this stage, and what documents do you need from me and from each shop?
> 2. When a payment is refunded (full refund before the transfer), is the gateway fee (and GST on it) kept by Razorpay, or returned? Is there a fee for reversing or holding a transfer?
> 3. Can transfers be held until we release them (for example, for up to 2 days), and how quickly can a new shop's linked account start receiving money?
> 4. Is there anything in this flow you would do differently for a marketplace of this size?
>
> Thank you,
> [Your name]
> AutoPrint, https://autoprint-v4.vercel.app
> [Your phone number]
