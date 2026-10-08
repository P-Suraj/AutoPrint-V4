# AutoPrint customer app for phones: architecture and plan

Plan only. Written 8 October 2026. No code exists yet and nothing here has been built or run.
Facts about Google Play, Apple and the tools are from public pages read that day (links in section 14); anything not checked is marked **unverified**.

---

## 1. In one paragraph

A small Android app (iPhone later, from the same code) that does everything a customer can do on the AutoPrint website today: find a shop, choose PDFs, set how to print them, see the price, send, pay, and watch the order until it is ready. It talks to the same AutoPrint server as the website and needs **no change to the server to work**. What makes it worth installing over the website is three things a website cannot do well: **"Share to AutoPrint" from WhatsApp or the Files app**, a **camera scan of the shop's sign**, and (later) a **notification when the print is ready**. It is built with React Native and Expo in TypeScript, so it reuses the website's server contract and pricing code, and one codebase serves both stores.

## 2. What the app does (all customer features)

Everything the website's customer pages do today, plus what a phone adds.

| Feature | On the website today | In the app |
|---|---|---|
| Find a shop | Type the 3 letters + 3 digits code; remembers the last 5 shops | The same, plus **scan the shop's QR sign** with the camera, plus opening a shop link opens the app |
| Shop page | Name, whether the shop's computer is on, prices, colour or black and white only, pay at counter or online | The same |
| Choose files | Up to 20 PDFs, 25 MB each | The same from the phone's file picker, plus **share a PDF into the app from any other app** |
| Print settings per file | Copies, colour, both sides, page range | The same, with a first-page preview and page count |
| Price | Instant estimate, then the server's exact price | The same |
| Send | "Send to shop" | The same |
| Pay | Pay at the counter, or (when a shop has it on) pay by UPI, then "I have paid" | The same. The UPI app opens straight from our app, which is more reliable than from a browser page (**unverified**, to be tried on real phones) |
| Follow the order | Live status per file, the order code to say at the counter, time left, refund notes | The same, updating by itself while the app is open |
| Cancel | Before printing starts | The same |
| My orders | Orders started in this browser | Orders started on this phone, kept safely on the phone |
| "Your print is ready" | Only if the page is open | **Phase 2:** a notification (needs a small server addition, section 9) |

Not in the app: anything for the shopkeeper. The dashboard stays on the website and the shop computer stays the Windows app.

The app shows only what the server offers. Online payment appears for a shop when that shop has it switched on; until payments are deployed the app simply shows "pay at the counter", exactly like the website. So the app can be released before or after payments go live without a new version.

## 3. Technology, and why

| Part | Choice | Why this one |
|---|---|---|
| Framework | **React Native with Expo** (the current SDK at the time of building; SDK 57 with React Native 0.86 was current in mid 2026), TypeScript | One codebase for Android and iPhone. The same language as the website, so the server contract types (`contracts/clients/ts/schema.d.ts`) and the price, page-range and shop-code logic are reused, not rewritten. Real native screens, not a web page in a wrapper |
| Navigation | Expo Router (file-based) | Deep links (a shop link opens the right screen) come almost for free |
| Server calls | `openapi-fetch` with the generated types (as the website does) + TanStack Query | Typed calls that cannot drift from the server; caching, retry and the "refresh every few seconds" of the order screen without hand-written timers |
| Motion | Reanimated + Gesture Handler | Animations run off the JavaScript thread, so they stay smooth while the app is busy |
| Storage on the phone | Expo SecureStore for order secrets; a small file for recent shops and the order list | An order's secret is its only key; it belongs in the phone's keystore, not in plain storage |
| Files | Expo Document Picker; a share-target module to receive PDFs from other apps | The system picker needs **no storage permission** |
| QR scan | The camera scanner built into Expo Camera | Permission is asked only when the customer taps "Scan" |
| Payment hand-off | The pay page opens in the phone's in-app browser tab; "Pay with a UPI app" opens the UPI app; the return link comes back into the app | No payment code and no payment SDK inside the app (decision F-10: FinFlow owns money) |
| Build and release | EAS Build (Expo's build service; the free plan allows a limited number of builds a month, enough for this) producing an Android App Bundle; Play App Signing | No Mac or Android Studio set-up needed to produce a store build; iPhone builds later without owning a Mac |
| Small fixes after release | EAS Update (new JavaScript without a store review) | A wording or layout fix reaches users in minutes. Allowed by both stores as long as the app's purpose does not change |
| Tests | Jest for logic and screens; Maestro for a few whole flows on an emulator | Both free; the same style as the website's tests |

**Why not the alternatives**

| Alternative | Why not |
|---|---|
| Wrap the existing website in a WebView (Capacitor, TWA) | Fastest to make, but it is the website in a frame: no share-into-app, weaker file handling, never feels native. Apple rejects apps that are only a website (guideline 4.2), so it would block the App Store later |
| Flutter | Equally capable, but a second language (Dart) and none of the website's code or types can be reused. For a one-person project already in TypeScript that is pure extra cost |
| Two native apps (Kotlin and Swift) | The best possible result per platform, at twice the work and two more languages |

## 4. How it is put together

```
Mobile app/                    (this folder)
  app/                         screens, one file per screen (Expo Router)
    index.tsx                  home: enter or scan a shop code, recent shops, my orders
    s/[code].tsx               shop: prices, choose files, settings, price, send
    o/[orderId].tsx            order: pay, live status, cancel
    scan.tsx                   camera scan of a shop sign
  src/
    api/                       typed client (generated types), error handling, retry
    shared/                    price estimate, page ranges, shop code (the SAME code as the website)
    store/                     recent shops, my orders (secure storage)
    ui/                        the few building blocks: Button, Card, Stepper, Sheet, StatusTrack
    theme.ts                   colours, type, spacing, motion: one place
  assets/                      icon, splash
  app.config.ts                name, package id, permissions, links
  eas.json                     build profiles (development, preview, production)
```

Rules that keep it simple:
1. **The server decides everything.** No price, payment or status rule is copied into the app except the instant estimate (which the server's exact quote always overrides, as on the website).
2. **One screen, one file.** No state library: server data lives in the query cache, the little that is local (files being prepared) lives in the screen.
3. **Shared logic is shared, not copied.** `estimate.ts`, `rates.ts` and `shopCode.ts` move to one place both the website and the app import, with their existing tests.
4. **No account, no login, no personal data.** The same as the website (decision F-4).

How the app reaches the server: plain HTTPS to the same address as the website (`https://autoprint-v4.vercel.app`), the same routes, the same `X-Order-Secret` header. The server's limits per address already apply.

## 5. Design: what "magical" means here

The founder's bar: no lag, calm and purposeful motion, not a generic look, minimal and easy to use. In an app that becomes concrete:

- **Three taps from share to sent.** Share a PDF from WhatsApp, pick the shop (the last one is offered first), press Send. Everything else has a sensible default.
- **Nothing ever blocks.** Files upload in the background while the customer sets copies and colour. The price estimate is instant; the exact price replaces it quietly.
- **The order screen is alive.** The status line moves by itself; the step that just completed settles with one short motion and a light haptic tick. No spinners after the first load: skeletons that have the shape of what is coming.
- **Motion with a reason only.** A new card slides from where the finger was; a finished step fills; nothing bounces for decoration. Every animation is under 300 ms and is switched off when the phone asks for reduced motion.
- **One accent colour, the website's blue, and a great deal of white.** System font. Dark mode from day one. Large touch targets (48 dp), readable at the largest system text size, screen-reader labels on every control.
- **Honest words.** The same plain sentences as the website. It says "Sent to printer", never "Printed" (decision O-8).

Performance budget, checked on a cheap Android phone before release: opens to a usable home screen in under 2 seconds cold; scrolling and transitions at the screen's refresh rate; app download under 30 MB (**unverified** until the first build).

## 6. Getting through Google Play review easily

The app is a good candidate for an easy review because of what it does **not** do. The plan keeps it that way.

| Topic | What Google checks | How the app meets it |
|---|---|---|
| Payments | Digital goods must use Google Play's billing. **Physical goods and services must not** | Printing on paper is a physical good. Paying the shop by UPI or at the counter is the correct way; Play Billing is not used and must not be |
| Permissions | Every permission needs a visible reason; sensitive ones are reviewed | Only **Camera**, asked when the customer taps "Scan". Later, notifications, asked after the first order. No location, contacts, phone, SMS, storage, microphone or background access |
| Data safety form | What is collected, why, whether it is shared, whether it can be deleted | Collected: the files the customer chooses to print (purpose: app functionality; sent encrypted; deleted automatically once printed). Not collected: name, phone, email, location, contacts, device identifiers. No advertising, no analytics SDK |
| Privacy policy | A public web page, linked in the listing and in the app | **To be written** as a page on the website, in plain words, matching the form exactly |
| Account deletion | Required only for apps where users create accounts | No accounts. The policy page says how to ask for a file to be removed sooner (the founder's purge tool exists) |
| Target Android version | New apps must target a recent version: Android 16 (API 36) from 31 August 2026; 16 KB memory-page support | The current Expo SDK targets it; checked in the first build |
| "Only a website" / low quality | Apps that are thin wrappers or crash are rejected | Real native screens; share-into-app and scanning are real added function; tested on real devices |
| Content rating, ads, target audience | Questionnaires | Everyone; no ads; not aimed at children |
| App access | Reviewers must be able to use every part | No login. The listing notes give a test shop code (`TST001`) so a reviewer can go through a whole order |
| User files | Uploading user documents | The listing and the policy say plainly: files go only to the shop the customer chose and are deleted after printing |

**The one rule that costs calendar time.** If the founder's Play developer account is a **personal** account created after 13 November 2023, Google requires a **closed test with at least 12 testers opted in for 14 days in a row** before the app can go to production. Organisation accounts are exempt. **Which kind the founder's account is must be checked first** (Play Console, account details); if it applies, the 12 testers (classmates) should be lined up while the app is being built, so the 14 days run during development, not after it.

**Ready for the App Store later.** The same choices cover Apple: native screens (guideline 4.2), physical goods paid outside in-app purchase (allowed), no tracking (no tracking prompt needed), a privacy "nutrition label" that says almost nothing is collected. What Apple adds: a paid developer membership (about USD 99 a year, **unverified**), builds made in the cloud (no Mac needed with EAS), and UPI apps open differently on iPhone (**unverified**, to be tried then).

## 7. Things to decide before building

| # | Question | Recommendation |
|---|---|---|
| 1 | **Folder name.** The founder asked for a folder called `Mobile app`. A space in the path is a known source of build failures in Android and iPhone tool chains (**unverified** for the current Expo version) | Keep this plan here as asked, and put the code in `apps/mobile` next to `apps/web` and `apps/api`, where the shared code and the server contract are one step away. If the founder prefers `Mobile app`, try a first build there and move only if it fails |
| 2 | **App name and package id.** The package id is permanent once published | Name "AutoPrint"; id `com.autoprint.customer` (check the name is free on Play; **unverified**) |
| 3 | **Personal or organisation Play account** (decides the 12-tester rule) | Founder checks today |
| 4 | **Which server the first release talks to** | The live site. The app needs nothing new from it |
| 5 | **Opening shop links in the app** needs one small file added to the website and a website deploy | Do it in the same deploy as the privacy page, on the founder's word (the live site is not to be disturbed for now, decision H-11) |
| 6 | **Notifications ("your print is ready")** need a free Firebase project and a small server addition | Phase 2, after the first release |

## 8. What the server and website need (small, and none of it blocks building)

| Need | Why | When |
|---|---|---|
| Nothing | The app uses the existing customer routes as they are | Phase 1 to 5 |
| A privacy policy page on the website | Required by Google Play | Before the closed test |
| `/.well-known/assetlinks.json` on the website | So `https://autoprint-v4.vercel.app/s/CODE` and the return from the pay page open the app directly | Before the closed test; the app works without it (links open the website) |
| The pay page's "Back to my order" returning into the app | Comes with the item above; no FinFlow change | With the item above |
| Phase 2 only: a table of notification tokens per order and a send when a job changes state | "Your print is ready" | After release |

## 9. Risks, said plainly

- **The 12-tester, 14-day rule** can add two weeks if it applies and testers are not lined up early.
- **Share-into-app** relies on a community module, not an official Expo one (**unverified** which is best maintained at build time). If it is not solid, the app still works with the file picker and the feature moves to a later version.
- **UPI from the app** is expected to be more reliable than from a browser, but the same unknown remains as for the website: whether Google Pay, PhonePe and Paytm accept a payment started from a link to the shop's kind of UPI ID. Real phones only.
- **Reviews take from hours to several days** and a first submission is sometimes rejected for a listing detail. Budget a week for the first approval.
- **The live server is on a free plan** (cold starts, and its terms for commercial use are an open item in `docs/HANDOVER.md`). An app makes slowness more visible than a website does.
- **Expo's free build allowance** is limited per month (**unverified** exact number); enough for this app, but not for building on every small change. Day-to-day work uses a development build on the founder's own phone.

## 10. Build plan

Each phase ends with something that can be seen on a phone.

| Phase | Work | Done when |
|---|---|---|
| 0. Founder | Check the Play account type; choose the name and package id; install Expo Go or a development build on his phone | Answers to section 7 |
| 1. Skeleton | Project, theme, the building blocks, typed server client, shared logic moved to one place with its tests | The app opens on a phone and shows a shop looked up from the live server |
| 2. Find a shop | Code entry (typo-tolerant as on the website), recent shops, shop screen with prices and state | A shop can be found by code and its prices read |
| 3. Send an order | File picker, upload with progress, per-file settings, estimate, exact price, send | A real order sent from the phone appears in the Windows app |
| 4. Follow it | Order screen with live status, the code, cancel, my orders, coming back after closing the app | An order can be followed to "Sent to printer" and found again next day |
| 5. Pay | Pay hand-off, UPI app launch, return, "the shop is checking", paid, refund notes | The UPI flow of the website works from the app against the local demo |
| 6. Phone-only features | Scan the shop sign; share a PDF into the app; shop links open the app | Share from WhatsApp to "sent" in three taps |
| 7. Polish | Motion, haptics, dark mode, large text, screen reader, offline and error states, performance on a cheap phone | Meets section 5's budget; a full accessibility pass |
| 8. Store | Privacy page, listing text and pictures, data safety form, internal test, closed test (12 testers for 14 days if it applies), production | Live on Google Play |
| 9. Later | Notifications; iPhone | Separate decisions |

Phases 1 to 4 are the core and can be shown to the founder within the first days of building. Phases 1 to 7 need nothing deployed. Phase 8 needs two small website additions and a deploy, on the founder's word.

## 11. How it will be tested

- Unit tests for the shared logic (already exist on the website side) and for each screen with a pretend server.
- Three whole-flow tests on an emulator (send an order, pay by UPI, cancel) against the local demo (`scripts/run_local_demo.py`).
- By hand on at least two real Android phones, one cheap and one recent, including: a 25 MB file on mobile data, losing the connection mid-upload, coming back from the UPI app, the largest text size, dark mode.
- Google's own pre-launch report in the Play Console (free, automatic on every test release).

## 12. What "done" means for the first release

A stranger can install it from Google Play, send a PDF to a real shop, and collect the print, without ever seeing the website and without reading any instructions; the listing's data safety answers are true; and nothing in the app says more than the system knows.

## 13. Not in this plan

A shopkeeper app; accounts or login; saved payment methods; printing photos or documents other than PDF (the server takes PDF only, decision F-5); languages other than English (worth doing soon after, for Hindi and Telugu, but not in the first release).

## 14. Sources read on 8 October 2026

- Google Play, testing requirement for new personal accounts (12 testers, 14 days; organisation accounts exempt). **Read from secondary pages, not from Google's own help page; check it in the Play Console**: https://www.androidauthority.com/google-play-app-testing-requirement-3510580 and https://extendsclass.com/blog/google-plays-closed-testing-requirement-what-developers-need-to-know-in-2026
- Google Play, target API level (Android 16 / API 36 from 31 August 2026): https://developer.android.com/google/play/requirements/target-sdk
- Google Play Payments policy (physical goods and services must not use Play Billing): https://support.google.com/googleplay/android-developer/answer/9858738
- Expo plans and build allowance: https://docs.expo.dev/billing/plans/
