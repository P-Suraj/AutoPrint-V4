# AutoPrint Android app: release to Google Play (8 December 2026)

The app is `apps/mobile` (Expo SDK 57, React Native). Plan and reasoning: `Mobile app/MOBILE_APP_PLAN.md`. State and evidence: `docs/IMPLEMENTATION_STATUS.md` (section "Mobile app 1.0.0").
**It has still never run on a real phone.** The first build below is also its first real-device test; do it before the store upload.

## 1. What 1.0.0 does

Talks to the live site (`https://autoprint-v4.vercel.app`) and needs **no server change and no deploy**:
type or scan a shop code, choose PDFs (copies, colour, sides, pages), see the estimate and then the exact price, send, follow the order live, cancel, and see "your orders" and "your shops" again later.
Payment: pay at the counter, or, when the shop has switched on the UPI pay link (H-33), a "Pay ₹X with UPI" button that opens the phone's UPI app. Same route as the website's `/pay` page, nothing recorded.
Not in 1.0.0: the FinFlow/Razorpay prepaid flow (still on `wip/2026-10-07-payments`, not live), share-into-app, notifications, iPhone.

## 2. Founder steps, in order

1. **Approve the privacy page change** (`apps/web/public/privacy.html`, new section "The AutoPrint app for Android") and say "deploy" for it. Google Play needs the policy URL to describe the app: `https://autoprint-v4.vercel.app/privacy.html`. Nothing else on the site changes.
2. **Check the Play developer account type** (Play Console > Settings > Developer account). If it is a *personal* account created after 13 Nov 2023, Google requires a **closed test with at least 12 testers opted in for 14 days in a row** before Production. In that case "publish today" means: publish to the closed test today; Production about two weeks later. Organisation accounts can go to Production at once (review still takes hours to days). Not verified by the model: read it in Play Console.
3. **Build a test APK and try it on your phone** (about 15 minutes, free, on Expo's servers under your Expo account):
   ```
   cd F:\Projects\AutoPrint-V4\apps\mobile
   npx eas-cli login
   npx eas-cli build --platform android --profile preview
   ```
   First time: answer yes to creating the project and to letting Expo make the signing key. Open the link on the phone, install, then with `TST001`: send a PDF, approve it in the Windows app, watch the order screen change by itself, and, if TST001 still has the UPI link switched on from the 4 Dec test, press "Pay ₹X with UPI" and check that your UPI app opens with the amount filled in. Also try "Scan the shop's sign" on the TST001 poster.
   The build uploads the repository's tracked files to Expo (git-ignored files such as `.env` and `dist\SHOP_LINK.txt` are not sent).
4. **Build the store bundle:**
   ```
   npx eas-cli build --platform android --profile production
   ```
   It gives an `.aab` file to download.
5. **Play Console:** Create app > name "AutoPrint", app, free. Fill in the store listing (section 3), Data safety (section 4), content rating (questionnaire: no violence etc.; result "Everyone"), target audience 18+, ads "No", app access "All functionality available without special access" with the note in section 3. Upload the `.aab` to **Closed testing** (or **Production** if step 2 allows), add testers, then send for review.
   Package name `com.autoprint.customer` is permanent after the first upload.

## 3. Store listing text (proposed; founder approves)

- **App name:** AutoPrint
- **Short description (80):** Send a PDF to your print shop, see the price, collect at the counter.
- **Full description:**

  Print from your phone without a cable, a pen drive or a WhatsApp chat with the shop.

  1. Type the shop's code or scan the sign at the counter.
  2. Choose your PDFs and set copies, colour, sides and pages. You see the price before anything is sent.
  3. The shop approves and prints it. Say your order code at the counter and collect your pages.

  • Follow your order live, from "Waiting for the shop" to "Sent to printer".
  • Pay at the counter, or by UPI where the shop allows it. The money goes straight to the shop.
  • No account, no ads, no tracking. Your file is deleted once it is printed.

- **App access note for the reviewer:** No login. Use shop code TST001 (a test shop). A sent order waits for the test shop to approve it; it may stay "Waiting for the shop".
- **Category:** Productivity. **Contact email:** the founder's. **Privacy policy:** `https://autoprint-v4.vercel.app/privacy.html`.
- **Graphics still needed (founder):** 512×512 icon (`apps/mobile/assets/icon.png` is 1024×1024; export at 512), a 1024×500 feature graphic, and at least 2 phone screenshots. Real-phone screenshots from step 3 are best; the PC previews in the model's scratchpad are web renders, not phone captures.

## 4. Data safety answers (match the privacy page)

| Question | Answer |
|---|---|
| Does the app collect or share user data? | Yes, collects |
| Files and docs | Collected; not shared with third parties for their own use (the chosen shop is the service itself); required; purpose: App functionality; encrypted in transit (HTTPS); deleted automatically (once printed, at most 48 h) |
| Personal info, location, contacts, financial info, messages, photos, audio, device IDs, app activity | Not collected |
| Camera | Used only to scan the shop's QR code; no image stored or sent, so not "collected" |
| Encrypted in transit | Yes |
| Can users ask for deletion | Yes, by email (privacy page) |
| Ads | No ads, no analytics SDK |
| Payments | No Google Play billing (physical goods/service; UPI goes straight to the shop) |

## 5. Permissions in the build

Only `CAMERA` ("To scan the QR code on a shop's sign."), asked when Scan is tapped. `RECORD_AUDIO` is blocked. No storage permission (the system file picker needs none).

## 6. Known limits of 1.0.0 (say so if a reviewer or the founder asks)

- Shop links (`https://autoprint-v4.vercel.app/s/CODE`) open the website, not the app, until `/.well-known/assetlinks.json` is on the website (needs the signing key's SHA-256 from Expo after step 4, and a deploy).
- If the shop's computer is off, the order waits; the app says so.
- An order can only be opened on the phone that sent it (its key is in that phone's secure storage).

## 7. Shops that take payment online first (Razorpay prepaid), added 8 Dec 2026

- At such a shop the order screen shows "Waiting for your payment", the pay-by time and a "Pay ₹X online" button. The button calls `POST /v1/orders/{id}/pay` and opens the returned link with the phone's browser, only if it is `https://rzp.io/...` or `https://*.razorpay.com/...`. Coming back from the browser is never treated as paid: the app asks the server again and shows what it says.
- While payment is awaited the screen does not say "Say this code", shows no pay-at-counter amount and no UPI link.
- The shop screen itself is unchanged: sending works as before and lands on the order screen.
- Not run on a real phone or against a Razorpay test shop; covered by Jest only (`npx jest`, `npx tsc --noEmit` in `apps/mobile`). A 1.0.x build is needed to ship this; 1.0.0 as installed does not have it.
