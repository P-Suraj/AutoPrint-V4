# Setting up the AutoPrint WhatsApp number so customers can send PDFs to a shop

For: the founder. Written 3 December 2026 from Meta's official documentation (sources at the end); rewritten the same day for the one-number model (H-25, G-46). Decision H-24: AutoPrint only **receives** WhatsApp messages and never sends any, so you do not need message templates, a payment method for messages, or replies.

**The model:** there is **one AutoPrint WhatsApp number for all shops**. It is your business's number (one separate phone number), not the shop's. Each PDF reaches the right shop by its **shop code** (for example `ABC123`): the customer sends the code with the PDF, and AutoPrint routes the file to that shop, where it appears as a "WhatsApp" job waiting for the shopkeeper's approval. You set this up once; adding a shop needs nothing extra on WhatsApp.

Time needed: about one hour, plus waiting for SMS codes. Use a computer (Chrome or Edge), not a phone.

Words used below:
- **Business portfolio**: your business's home inside Meta (it used to be called Business Manager).
- **WhatsApp Business Account (WABA)**: the WhatsApp account that lives inside the portfolio and holds the phone number.
- **App**: a "Meta developer app". It is only a settings record on Meta's site; you do not build anything.

---

## 1. What you need first

1. **A personal Facebook account** (or a Meta managed account). You log in to everything with it.
2. **A Meta Business portfolio.** You can create one during step 2 if you do not have one. Go to https://business.facebook.com and follow the prompts (business name, your name, business email).
3. **One phone number for AutoPrint that is NOT on WhatsApp right now.** Meta: "Numbers already in use with WhatsApp cannot be registered unless they are deleted first." The number must be owned by you and able to receive an SMS or a voice call. A new prepaid SIM is the simplest choice; it only needs to receive one SMS code. A landline works if it can receive a voice call.
   - After it is connected, the number works **only** through AutoPrint: it can no longer be used in the WhatsApp app on a phone, and **AutoPrint never replies** on it. So do not use your personal number.
   - If you ever want to use a number that is already on WhatsApp: you must first delete that WhatsApp account (WhatsApp > Settings > Account > Delete my account). Meta says the existing chat history "will be lost". Meta says the number can become available up to 3 minutes after deletion. The number can go back to the app only after it is removed (deregistered) from the Cloud API.
   - Meta also has a "coexistence" route that keeps the WhatsApp Business app working on the same number. It is only available through Meta's "Embedded Signup" flow, usually via a paid partner (a "solution provider"). AutoPrint does not support it.

4. **Business verification: not needed to receive PDFs.** Meta's documents describe verification as the way to raise limits, not as a requirement to start:
   - Before verification a new portfolio can register **2 phone numbers** (verified: 20). AutoPrint needs only one.
   - Before verification the "messaging limit" is 250. This limit counts messages the business **sends** outside a customer conversation. AutoPrint sends nothing, so it does not affect us.
   - **Unconfirmed:** Meta did not say in so many words that an unverified business receives messages without any limit. Nothing we read suggests a limit on receiving.
   - If you later want a green tick, do verification in Business Settings > Security Centre. You will need documents such as GST or Udyam registration (**unconfirmed** which documents Meta accepts in India; the screen tells you).

## 2. Create the Meta app and add the AutoPrint number

1. Go to https://developers.facebook.com and log in. If asked, register as a developer (accept the terms, confirm your phone).
2. Click **My Apps > Create App**.
3. For the use case choose **"Connect with customers through WhatsApp"**. (Older guides say "choose app type Business"; Meta's current flow asks for the use case instead. If you see an app-type screen, choose **Business**.)
4. Give the app a name such as `AutoPrint intake` and your contact email. Select your Business portfolio (or create one here).
5. Click **Start using the API** to reach **API Setup**. Connect a WhatsApp Business Account: pick an existing one or create a new one. Note the **WhatsApp Business Account ID** shown on that page.
6. Meta also gives you a free **test number**. Ignore it. You may use it to try things, but the real AutoPrint number is what we connect.
7. In **API Setup**, open the **From** list and choose **Add phone number**. Enter:
   - the **display name** (what customers see, for example `AutoPrint`; Meta checks it follows their naming rules),
   - category and description,
   - the phone number, then choose SMS or voice call and type the code you receive.
8. Meta requires a 6-digit **two-step verification PIN** for the number. If the screen asks you to set one, choose a PIN and write it down somewhere safe (not in chat). If the number ends up "Pending" or "Not registered" after adding it, tell Claude: the number has to be registered with one API call (`POST /<PHONE_NUMBER_ID>/register` with that PIN), which Claude can give you as a command to run.
9. In **API Setup**, select the real number in the **From** list. Under it you see **Phone number ID** (a long number, NOT the phone number itself). Write it down. You need it in step 7.

## 3. Make a permanent access token, and find the app secret

The token on the API Setup page expires within a day. AutoPrint needs one that does not expire.

1. Open **Business Settings**: https://business.facebook.com/latest/settings
2. In the left menu click **Users > System users**. Click **Add**.
   - Name: `autoprint-whatsapp`. Role: **Employee** (least access; it gets only what you assign in the next step).
3. Select the new system user and click **Assign assets**:
   - **Apps**: select your **AutoPrint** app (id 2496722897403018), turn on **Manage app** (Full control).
   - **WhatsApp accounts**: select **the account that owns your phone number**, turn on **Manage WhatsApp Business accounts** (Full control). A portfolio can hold several accounts with similar names: on 4 Dec 2026 the test portfolio had "Test WhatsApp Account" (1117312587941074) and "Test Messaging Account" (2200677324218217), and only the second owned the test number. To find the right one, open WhatsApp Manager (or Business Settings > Accounts > **Messaging accounts**), open each account's **Phone numbers** and look for your number; its Phone number ID must be the one in `.env` (`AUTOPRINT_V4_WHATSAPP_PHONE_NUMBER_ID`).
   - Click **Assign assets**.
4. Still on the system user, click **Generate token**:
   - Choose the app **AutoPrint**.
   - Token expiry: choose **Never**. (Meta's page says you "choose a token expiration preference" but does not list the options; we expect "Never" and "60 days". **Unconfirmed.** If "Never" is not offered, pick the longest and set a calendar reminder to repeat this step before it ends.)
   - Tick **only** **whatsapp_business_messaging** and **whatsapp_business_management** (founder's choice, 4 Dec 2026: least access). AutoPrint needs nothing else: it reads media, sends replies and checks the token. If Meta refuses something later with a permission error, `ap_remote.py status` shows Meta's code; only then consider adding `business_management`.
   - Click **Generate**. Meta shows it only once. Do not paste it into chat, email or WhatsApp. Put it into `.env` with:
     `powershell -ExecutionPolicy Bypass -File scripts\setup_whatsapp_env.ps1 -TokenOnly` (it asks for the token, hidden, and changes nothing else).
   - Check it: `apps\api\.venv\Scripts\python.exe scripts\whatsapp_local.py` says "Access token OK"; on the live site, `apps\api\.venv\Scripts\python.exe scripts\ap_remote.py status` says "WhatsApp: access token OK, replies can be sent" (or Meta's error code, never the token). "CANNOT SEND replies" with code 10 ("Viewer cannot access the provided Paid Message Account <id>") means the system user does not have the account that owns the number; Meta's message names that account's id. Assign that account (Full control). On 4 Dec 2026 the existing token started working within minutes of the assignment, with no new token; generate a new one only if `status` still says CANNOT SEND. **Do not test from a phone until `status` says "replies can be sent"** (and, right after a redeploy, until `npx vercel ls autoprint-v4` shows the new deployment Ready: the old one keeps answering for about a minute).
5. **App secret:** go back to https://developers.facebook.com > your app > **App settings > Basic**. Next to **App secret** click **Show** (it asks for your Facebook password). Copy it into the `.env` file in step 5. Meta uses it to sign every message it sends to AutoPrint, so AutoPrint can tell a real Meta message from a fake one.

## 4. Choose a verify token

This is a password you make up. Meta sends it back once, when you connect the webhook in step 6, so AutoPrint knows the request is yours.

- Use a long random string with no spaces, at least 32 characters. To make one on Windows, open PowerShell and run:

  ```
  -join ((48..57)+(65..90)+(97..122) | Get-Random -Count 40 | % {[char]$_})
  ```

- Copy it into the `.env` file (step 5) and keep it for step 6.

## 5. Put the four settings into AutoPrint

1. Open `F:\Projects\AutoPrint-V4\.env` in Notepad. (This file is never committed to git.)
2. Add these four lines at the end, with your values after the `=` and no spaces or quotes:

   ```
   AUTOPRINT_V4_WHATSAPP_APP_SECRET=...
   AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN=...
   AUTOPRINT_V4_WHATSAPP_VERIFY_TOKEN=...
   AUTOPRINT_V4_WHATSAPP_NUMBER=919876543210
   ```

   - The first three are **secret**.
   - `AUTOPRINT_V4_WHATSAPP_NUMBER` is **public**: the AutoPrint WhatsApp phone number itself (not the Phone number ID), digits only, with the country code and no `+`, spaces or leading zero (India: `91` then the 10-digit number). When it is set, every shop's poster shows a second QR, "Send your PDF on WhatsApp", and the shop page shows a small "Or send it on WhatsApp" link. Leave it out and posters and shop pages stay as they are.
3. Save the file.
4. Tell Claude: "The WhatsApp settings are in `.env`. Push them to Vercel and redeploy." Claude uses `scripts/set_vercel_env.py`, which prints only setting names, never values. (Note for the model, 3 Dec 2026: check that the script includes all four names, including `AUTOPRINT_V4_WHATSAPP_NUMBER`, before running it; at the time of writing it listed only the three secret ones.)
5. Never paste the three secret values into chat. If one is ever shared by mistake, make a new one (new token in Business Settings, **Reset** app secret in App settings > Basic, new verify token) and repeat this step.

Until the three secret settings are set, the WhatsApp address answers "not found" and nothing else changes.

## 6. Connect the webhook (where Meta delivers messages)

Do this after step 5 is deployed, because Meta checks the address immediately.

1. In https://developers.facebook.com > your app, open the WhatsApp configuration:
   - apps made with the "Connect with customers through WhatsApp" use case: **Use cases > Customize > Configuration**;
   - otherwise: **WhatsApp > Configuration**.
2. Under **Webhook**, click **Edit** and enter:
   - **Callback URL:** `https://autoprint-v4.vercel.app/v1/intake/whatsapp`
   - **Verify token:** the string from step 4.
   - Click **Verify and save**. A green result means AutoPrint answered correctly.
3. Under **Webhook fields**, find **messages** and click **Subscribe**. (Only this one field is needed.)
4. **Put the app in Live mode.** At the top of the app dashboard switch **App mode** from Development to **Live** (on newer dashboards this is **Publish**). Meta: "Make sure your app is in Live mode; some webhooks will not be sent if your app is in Dev mode." Meta may ask for a **Privacy policy URL**, an app icon and a category first (App settings > Basic). Use `https://autoprint-v4.vercel.app/privacy.html` (added 3 Dec 2026 on branch `wip/2026-12-03-whatsapp-intake`; it goes live with that branch, after you add a contact email in `apps/web/public/privacy.html`).
   - You do **not** need Meta's App Review: Meta says a developer using the API only for its own business gets Standard Access and does not need App Review.
5. **Make sure the WhatsApp account is linked to the app for webhooks.** Normally connecting the account in step 2 does this. If no messages arrive in step 8, ask Claude to give you the command that calls `POST /<WABA_ID>/subscribed_apps` with the token (Meta: you must subscribe each WhatsApp account you want webhooks for). The app must be **owned** by your business portfolio, not shared to it.

## 7. Connect the number to AutoPrint

Before this step the WhatsApp work must be live: ask Claude to merge and deploy branch `wip/2026-12-03-whatsapp-intake` and apply its migrations (`ap_remote.py migrate`). Replace the number below with your **Phone number ID** from step 2.9 (not the phone number itself). There is **no** `--shop`: the number serves every shop, and each file is routed by its shop code.

Run in PowerShell from `F:\Projects\AutoPrint-V4`:

```
apps\api\.venv\Scripts\python.exe scripts\ap_remote.py intake-add-whatsapp --phone-number-id 123456789012345 --label "AutoPrint WhatsApp"
apps\api\.venv\Scripts\python.exe scripts\ap_remote.py intake-list
```

`intake-list` shows each connected number, on or off, and for the last 7 days how many files it accepted or ignored, how many were held waiting for a code, routed after waiting, or deleted for having no code. To stop the number: `apps\api\.venv\Scripts\python.exe scripts\ap_remote.py intake-disable --channel <id from intake-list>`.

## 8. Set the business profile text (once)

AutoPrint never replies, so the profile is the only place a customer can read how it works. In **WhatsApp Manager** (https://business.facebook.com/wa/manage/phone-numbers/) open the number > **Profile**, and set the **About** or **Description** text to:

> Send the shop code (e.g. ABC123) with your PDF. We don't reply here.

Setting the profile costs nothing: it is not a message (**unconfirmed**: we did not find a Meta page saying so in so many words; Meta charges only for delivered messages the business sends, see step 10). Meta's limits: About up to 139 characters, Description up to 512 (**unconfirmed** for today; from Meta's business profile reference, not re-read on 3 Dec 2026). The menu name may differ on your screen.

## 9. Test it

Use a phone that is **not** the AutoPrint number, and a shop code that exists and is taking orders (`TST001` below).

1. **Code as a message, then a PDF.** Send the message `TST001`. Then, within the hour, send a small PDF with a caption such as `2 copies colour both sides pages 1-5`. Within a few seconds the TST001 shop app shows a new request marked **WhatsApp**, with the sender's WhatsApp name, the last 4 digits of their number and the caption (without the code). It waits for approval like any other job.
2. **Code in the caption.** Send a PDF with the caption `TST001 2 copies`. It reaches TST001 the same way.
3. **The poster QR.** Open `https://autoprint-v4.vercel.app/poster/TST001`. With `AUTOPRINT_V4_WHATSAPP_NUMBER` set, it shows a second QR. Scan it with the test phone: WhatsApp opens a chat with the AutoPrint number and `TST001` already typed. Tap send, then send a PDF.
4. **No code.** Send a PDF with no code and no earlier code message. Nothing reaches any shop. `intake-list` counts it as held. Send `TST001` within the hour and it arrives at TST001. If no code comes within 1 hour, it is deleted and counted as expired.
5. Approve or reject as usual. The customer gets no message on WhatsApp either way.

### If it does not work

| What you see | Likely cause | What to do |
|---|---|---|
| "Verify and save" fails in step 6 | Verify token in Meta differs from `.env`, or step 5 not deployed yet, or a space/quote crept in | Re-type the token in both places; ask Claude to check the deploy. |
| Webhook saved, messages sent, nothing in the shop app; Claude sees "signature" errors in the logs | Wrong **app secret** in `.env` (for example from a different app, or reset since) | Copy the app secret again from App settings > Basic; repeat step 5. |
| Nothing arrives at all, no errors, `intake-list` shows no files | **messages** field not subscribed; app still in Development mode; WhatsApp account not subscribed to the app; the number is still on the WhatsApp app on a phone; the number is not connected (step 7) | Go through step 6.3, 6.4, 6.5 and step 7 again. Check the number shows "Connected" in WhatsApp Manager. |
| `intake-list` counts the file as held or expired | No usable code: missing, mistyped, a shop that does not exist or is not taking orders, or two different codes in one caption | Send the right code as a message within the hour; check the shop is taking orders. |
| Poster shows only one QR | `AUTOPRINT_V4_WHATSAPP_NUMBER` not on the site, or not digits with country code | Repeat step 5 and redeploy. |
| Claude sees "401" or "permission" errors when downloading the file | Access token expired, was revoked, or lacks a permission; or the system user was not given the WhatsApp account | Repeat step 3 (assign assets, new token with all three permissions) and step 5. |
| Job appears but the file is refused | Not a PDF, or too large, or damaged | Same rules as a website upload. Ask the customer to send a proper PDF. |

Meta keeps re-sending a message for up to 7 days if AutoPrint does not answer, and AutoPrint ignores repeats, so a short outage does not lose a file and never makes a second job. Meta keeps the received file available for 7 days.

## 10. Costs

- **Receiving messages is free.** Meta's pricing page: "Meta does not charge for messages from users to businesses."
- Meta charges only for messages the business **sends** and that are delivered. Since 1 October 2026 even replies inside the 24-hour customer window ("service messages") are charged after a free 1,000 per number per month. **Since H-26 AutoPrint replies** (one order is about 4 to 5 replies: shop, summary, sometimes a new summary after Change, pickup code), so the free 1,000 covers roughly 200 to 250 WhatsApp orders a month (estimate, not measured). Above that Meta needs a payment method in WhatsApp Manager; without one, replies beyond the free amount are expected to fail (**unconfirmed**). Watch Meta's billing page in the first busy month.
- India rates (INR) are on Meta's pricing page as rate cards, including new rates from 1 January 2027. Read 3 December 2026; we did not copy per-message figures because we send nothing. Meta also asks Indian accounts to move billing to INR by 31 December 2026; this matters only if a payment method is added.
- Meta's servers, the Cloud API and the webhook are free to use. AutoPrint's side runs on the existing free Vercel and Supabase plans.

## 11. What the customer experiences

- **How they give the shop code**, any one of:
  - scan the poster's WhatsApp QR: WhatsApp opens with the code already typed; they tap send, then send the PDF;
  - write the code, for example `ABC123`, in the caption of the PDF;
  - send the code as a message, then send the PDF (the code stays good for 1 hour after that message).
  The code can be written in any case, with or without one space or dash (`abc 123`, `ABC-123`).
- They can write what they want in the caption, for example `2 copies colour both sides pages 1-5`. Otherwise: 1 copy, black and white, one side, all pages.
- **A file without a usable code waits 1 hour** for one. If no code comes, it is deleted. A wrong code counts as no code; AutoPrint never guesses the nearest shop.
- **They get no reply** on WhatsApp, not even "received" or "no code". (Meta shows the usual ticks: delivered. We do not mark messages as read, so blue ticks may not appear; **unconfirmed** how this looks on every phone.)
- They then come to the counter. The shopkeeper finds the job, prints it after approving, and takes payment at the counter. If the shop rejects a job, the customer is not told on WhatsApp; the shopkeeper tells them in person.

---

## 12. Moving from the test number to your own SIM number

Done once, in this order. Nothing in the code changes. (Written 4 Dec 2026 from this repository and Meta's documentation as read on 3 Dec; items marked **unconfirmed** were not checked against a Meta page.)

**Prepare**
1. A SIM you own that is **not on WhatsApp** (not the app, not WhatsApp Business). If it ever was, delete that WhatsApp account first (WhatsApp > Settings > Account > Delete account); a number on the phone app cannot be registered.
2. The SIM in a phone that can receive one SMS or call (for the code).
3. Display name: **AutoPrint** (customers see it). Meta reviews it; it must match the business (the website and privacy page name AutoPrint). Review usually takes from minutes to a few days (**unconfirmed**). Category: something like "Professional services" or "Other".
4. Business verification: **not needed to start**. Without it Meta caps business-started messages and numbers; AutoPrint only answers customers, so the cap does not stop replies (**unconfirmed** for the exact limits). Do it later if Meta asks.
5. A payment method in WhatsApp Manager before about 200 orders a month (see section 10).

**In Meta** (Business Settings / WhatsApp Manager, same portfolio as the AutoPrint app)
6. Decide which WhatsApp account will own the number (the account you will keep; not the "Test Messaging Account" Meta made for the test number). Add the phone number there: WhatsApp Manager > Phone numbers > **Add phone number**, enter display name and category, receive the code, enter it.
7. If Meta asks for a two-step PIN, set one and keep it (Claude may need it once to call `POST /<phone number id>/register`; **unconfirmed** whether the new-number flow registers it by itself; `status` in step 13 shows it).
8. Note the new **Phone number ID** (WhatsApp > API Setup, or the number's settings).
9. System users > **autoprint-bot** > Assign assets > WhatsApp accounts: the account that owns the new number, **Full control** (section 3: it must be the owning account). No new token is needed.
10. App mode **Live** (section 6, step 4). The Callback URL and verify token stay the same: the webhook belongs to the app, not the number. Ask Claude to subscribe the app to the new account if it is a different account (`POST /<account id>/subscribed_apps`).

**In AutoPrint** (Claude can do 11 to 14 once you give it the Phone number ID and number; no secrets change)
11. `.env`: set `AUTOPRINT_V4_WHATSAPP_NUMBER` to the new number (digits with country code, e.g. 91XXXXXXXXXX) and `AUTOPRINT_V4_WHATSAPP_PHONE_NUMBER_ID` to the new ID. Edit these two lines by hand; do **not** rerun `setup_whatsapp_env.ps1` without `-TokenOnly` (it makes a new verify token, which would break the Meta webhook).
12. Vercel: `apps\api\.venv\Scripts\python.exe scripts\set_vercel_env.py --keep-maintenance-token`, then redeploy and wait for `npx vercel ls autoprint-v4` to show it Ready. (The number is what the posters' WhatsApp QR and the "Or send it on WhatsApp" link open.)
13. Intake channel: `apps\api\.venv\Scripts\python.exe scripts\ap_remote.py intake-add-whatsapp --phone-number-id <NEW ID> --label "AutoPrint"`; test from your phone; then `ap_remote.py intake-disable --channel a5d2102d-8f6f-410d-9902-22657673dd63` (the test number's channel). `ap_remote.py status` checks the oldest **enabled** channel, so after the disable it checks the new number and must say "replies can be sent".
14. Reprint the shop posters (`/poster/<CODE>`): the WhatsApp QR now opens the new number. Set the business profile text (section 8) on the new number.

**Rollback:** re-enable is not built; add the test number again with step 13's command and its ID 1482058641646323.

## Sources (official Meta documentation, read 3 December 2026)

- Cloud API get started: https://developers.facebook.com/docs/whatsapp/cloud-api/get-started
- Business phone numbers (requirements, 2-number cap, display name): https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/phone-numbers/
- Register a business phone number (PIN, register call): https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/registration.md
- Migrate an existing WhatsApp number (delete account, history lost, coexistence via partner): https://developers.facebook.com/documentation/business-messaging/whatsapp/solution-providers/migrate-existing-whatsapp-number-to-a-business-account
- System user and permanent token: https://developers.facebook.com/docs/whatsapp/business-management-api/get-started
- Access tokens (system user permissions, Admin vs Employee): https://developers.facebook.com/documentation/business-messaging/whatsapp/access-tokens.md
- Webhooks overview (Live mode, 7-day retries, messages field): https://developers.facebook.com/docs/whatsapp/cloud-api/guides/set-up-webhooks and https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/overview.md
- Create a webhook endpoint (verify token, X-Hub-Signature-256, where to configure): https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint.md
- Subscribed apps (subscribe a WABA to the app): https://developers.facebook.com/docs/graph-api/reference/whats-app-business-account/subscribed_apps and https://developers.facebook.com/documentation/business-messaging/whatsapp/solution-providers/manage-webhooks
- Media (download with token, URL valid 5 minutes, media IDs expire after 7 days, 100 MB max): https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/media.md
- Messaging limits (250 / 2,000, counts only sending): https://developers.facebook.com/documentation/business-messaging/whatsapp/messaging-limits.md
- Pricing (incoming free, service messages charged from 1 Oct 2026, INR rate cards): https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing.md
- App Review not needed for own-business use: https://developers.facebook.com/documentation/business-messaging/whatsapp/solution-providers/app-review
- App Basic settings (needed for Live mode): https://developers.facebook.com/docs/development/create-an-app/app-dashboard/basic-settings
- Business profile fields (About, Description; not re-read 3 Dec 2026): https://developers.facebook.com/docs/whatsapp/cloud-api/reference/business-profiles
- wa.me links with pre-filled text (`https://wa.me/<number>?text=...`, number in full international form without `+`, spaces or leading zeros): WhatsApp Help Centre article "How to use click to chat" at https://faq.whatsapp.com (from the model's knowledge; not re-read 3 Dec 2026, exact article URL not recorded)

## Not confirmed from an official source

- Whether "Never" is an option for system-user token expiry (Meta says "choose a token expiration preference" without listing options).
- That an unverified business has no limit at all on **receiving** messages (nothing found suggesting one).
- Exactly which Indian documents Meta accepts for business verification.
- Whether a payment method is required when the business only receives messages.
- That setting the business profile (About / Description) is free, and its current character limits and menu location.
- Whether Live mode for this app type requires a privacy policy URL today (a 2019 Meta post says yes; current Basic Settings page was not fully confirmed).
- Whether the display name must be approved before messages can be received.
- How the customer's ticks look when AutoPrint never marks messages as read.
- Exact menu names: Meta changes its dashboard often; names here are as written in the docs on 3 Dec 2026.
