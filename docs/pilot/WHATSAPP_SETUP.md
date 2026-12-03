# Setting up WhatsApp so customers can send PDFs to the shop

For: the founder. Written 3 December 2026 from Meta's official documentation (sources at the end). Decision H-24: AutoPrint only **receives** WhatsApp messages and never sends any, so you do not need message templates, a payment method for messages, or replies.

What you end up with: a customer sends a PDF to the shop's WhatsApp number, and it appears in the shop app as a "WhatsApp" job waiting for the shopkeeper's approval.

Time needed: about one hour, plus waiting for SMS codes. Use a computer (Chrome or Edge), not a phone.

Words used below:
- **Business portfolio**: your business's home inside Meta (it used to be called Business Manager).
- **WhatsApp Business Account (WABA)**: the WhatsApp account that lives inside the portfolio and holds the phone number.
- **App**: a "Meta developer app". It is only a settings record on Meta's site; you do not build anything.

---

## 1. What you need first

1. **A personal Facebook account** (or a Meta managed account). You log in to everything with it.
2. **A Meta Business portfolio.** You can create one during step 2 if you do not have one. Go to https://business.facebook.com and follow the prompts (business name, your name, business email).
3. **A phone number for the shop that is NOT on WhatsApp right now.** Meta: "Numbers already in use with WhatsApp cannot be registered unless they are deleted first." The number must be owned by you and able to receive an SMS or a voice call. A new prepaid SIM is the simplest choice; it only needs to receive one SMS code. A landline works if it can receive a voice call.

   **If the shop wants to use the number it already has on WhatsApp or WhatsApp Business:**
   - You must first delete the WhatsApp account on that phone (WhatsApp > Settings > Account > Delete my account). Meta says the existing chat history "will be lost", so back up the chats first. Meta says the number can become available up to 3 minutes after deletion.
   - After that, the number works **only** through AutoPrint. The shopkeeper can no longer open those chats in the WhatsApp app on the phone, and **AutoPrint never replies**, so the shop loses the ability to chat with customers on that number. The number can go back to the app only after it is removed (deregistered) from the Cloud API.
   - Meta also has a "coexistence" route that keeps the WhatsApp Business app working on the same number. It is only available through Meta's "Embedded Signup" flow, usually via a paid partner (a "solution provider"). AutoPrint does not support it. Not recommended for the pilot.
   - **Recommendation: use a separate number.** The shop keeps its normal WhatsApp for chatting; customers send PDFs to the new number.

4. **Business verification: not needed to receive PDFs.** Meta's documents describe verification as the way to raise limits, not as a requirement to start:
   - Before verification a new portfolio can register **2 phone numbers** (verified: 20). For AutoPrint that means at most 2 shops per portfolio until you verify.
   - Before verification the "messaging limit" is 250. This limit counts messages the business **sends** outside a customer conversation. AutoPrint sends nothing, so it does not affect us.
   - **Unconfirmed:** Meta did not say in so many words that an unverified business receives messages without any limit. Nothing we read suggests a limit on receiving.
   - If you later want more than 2 shops, or a green tick, do verification in Business Settings > Security Centre. You will need documents such as GST or Udyam registration (**unconfirmed** which documents Meta accepts in India; the screen tells you).

## 2. Create the Meta app and add the shop's number

1. Go to https://developers.facebook.com and log in. If asked, register as a developer (accept the terms, confirm your phone).
2. Click **My Apps > Create App**.
3. For the use case choose **"Connect with customers through WhatsApp"**. (Older guides say "choose app type Business"; Meta's current flow asks for the use case instead. If you see an app-type screen, choose **Business**.)
4. Give the app a name such as `AutoPrint intake` and your contact email. Select your Business portfolio (or create one here).
5. Click **Start using the API** to reach **API Setup**. Connect a WhatsApp Business Account: pick an existing one or create a new one. Note the **WhatsApp Business Account ID** shown on that page.
6. Meta also gives you a free **test number**. Ignore it for the shop. You may use it to try things, but the shop's real number is what we connect.
7. In **API Setup**, open the **From** list and choose **Add phone number**. Enter:
   - the **display name** (what customers see, for example the shop's name; Meta checks it follows their naming rules),
   - category and description,
   - the phone number, then choose SMS or voice call and type the code you receive.
8. Meta requires a 6-digit **two-step verification PIN** for the number. If the screen asks you to set one, choose a PIN and write it down somewhere safe (not in chat). If the number ends up "Pending" or "Not registered" after adding it, tell Claude: the number has to be registered with one API call (`POST /<PHONE_NUMBER_ID>/register` with that PIN), which Claude can give you as a command to run.
9. In **API Setup**, select the real number in the **From** list. Under it you see **Phone number ID** (a long number, NOT the phone number itself). Write it down. You need it in step 7.

## 3. Make a permanent access token, and find the app secret

The token on the API Setup page expires within a day. AutoPrint needs one that does not expire.

1. Open **Business Settings**: https://business.facebook.com/latest/settings
2. In the left menu click **Users > System users**. Click **Add**.
   - Name: `autoprint-intake`. Role: **Admin** (simplest; an Admin system user can reach all WhatsApp accounts in the portfolio). If you choose Employee, you must give it each WhatsApp account separately in the next step.
3. Select the new system user and click **Assign assets**:
   - **Apps**: select your `AutoPrint intake` app, turn on **Manage app** (Full control).
   - **WhatsApp accounts**: select your WhatsApp Business Account, turn on **Manage WhatsApp Business accounts** (Full control).
   - Click **Assign assets**.
4. Still on the system user, click **Generate token**:
   - Choose the app `AutoPrint intake`.
   - Token expiry: choose **Never**. (Meta's page says you "choose a token expiration preference" but does not list the options; we expect "Never" and "60 days". **Unconfirmed.** If "Never" is not offered, pick the longest and set a calendar reminder to repeat this step before it ends.)
   - Tick the permissions **whatsapp_business_messaging**, **whatsapp_business_management** and **business_management** (Meta's guide lists all three).
   - Click **Generate**. Copy the token straight into the `.env` file in step 5. Meta shows it only once. Do not paste it into chat, email or WhatsApp.
5. **App secret:** go back to https://developers.facebook.com > your app > **App settings > Basic**. Next to **App secret** click **Show** (it asks for your Facebook password). Copy it into the `.env` file in step 5. Meta uses it to sign every message it sends to AutoPrint, so AutoPrint can tell a real Meta message from a fake one.

## 4. Choose a verify token

This is a password you make up. Meta sends it back once, when you connect the webhook in step 6, so AutoPrint knows the request is yours.

- Use a long random string with no spaces, at least 32 characters. To make one on Windows, open PowerShell and run:

  ```
  -join ((48..57)+(65..90)+(97..122) | Get-Random -Count 40 | % {[char]$_})
  ```

- Copy it into the `.env` file (step 5) and keep it for step 6.

## 5. Put the three settings into AutoPrint

1. Open `F:\Projects\AutoPrint-V4\.env` in Notepad. (This file is never committed to git.)
2. Add these three lines at the end, with your values after the `=` and no spaces or quotes:

   ```
   AUTOPRINT_V4_WHATSAPP_APP_SECRET=...
   AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN=...
   AUTOPRINT_V4_WHATSAPP_VERIFY_TOKEN=...
   ```

3. Save the file.
4. Tell Claude: "The three WhatsApp settings are in `.env`. Push them to Vercel and redeploy." Claude uses `scripts/set_vercel_env.py`, which prints only setting names, never values. (Note for the model, 3 Dec 2026: check that the script includes these three names before running it.)
5. Never paste these values into chat. If one is ever shared by mistake, make a new one (new token in Business Settings, **Reset** app secret in App settings > Basic, new verify token) and repeat this step.

Until all three are set, the WhatsApp address answers "not found" and nothing else changes.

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

## 7. Connect the number to a shop

Before this step the WhatsApp work must be live: ask Claude to merge and deploy branch `wip/2026-12-03-whatsapp-intake` and apply migration 0023 (`ap_remote.py migrate`). Replace `TST001` with the shop's code and the number with your Phone number ID. `intake-list` shows each connected number, on or off, and how many files it accepted or ignored in the last 7 days. To stop a number: `ap_remote.py intake-disable --channel <id from intake-list>`.

Run in PowerShell from `F:\Projects\AutoPrint-V4`:

```
apps\api\.venv\Scripts\python.exe scripts\ap_remote.py intake-add-whatsapp --shop TST001 --phone-number-id 123456789012345 --label "Shop WhatsApp"
apps\api\.venv\Scripts\python.exe scripts\ap_remote.py intake-list
```

You need the shop's code and the **Phone number ID** from step 2.9 (not the phone number itself).

## 8. Test it

1. From a different phone, open WhatsApp and send a small PDF to the shop's number. In the caption write, for example, `2 copies colour both sides pages 1-5`.
2. Within a few seconds the shop app shows a new request marked **WhatsApp**, with the sender's WhatsApp name, the last 4 digits of their number and the caption. It waits for approval like any other job.
3. Approve or reject it as usual. The customer gets no message on WhatsApp either way.

### If it does not work

| What you see | Likely cause | What to do |
|---|---|---|
| "Verify and save" fails in step 6 | Verify token in Meta differs from `.env`, or step 5 not deployed yet, or a space/quote crept in | Re-type the token in both places; ask Claude to check the deploy. |
| Webhook saved, messages sent, nothing in the shop app; Claude sees "signature" errors in the logs | Wrong **app secret** in `.env` (for example from a different app, or reset since) | Copy the app secret again from App settings > Basic; repeat step 5. |
| Nothing arrives at all, no errors | **messages** field not subscribed; app still in Development mode; WhatsApp account not subscribed to the app; the number is still on the WhatsApp app on a phone; the number is not connected to the shop (step 7) | Go through step 6.3, 6.4, 6.5 and step 7 again. Check the number shows "Connected" in WhatsApp Manager. |
| Claude sees "401" or "permission" errors when downloading the file | Access token expired, was revoked, or lacks a permission; or the system user was not given the WhatsApp account | Repeat step 3 (assign assets, new token with all three permissions) and step 5. |
| Job appears but the file is refused | Not a PDF, or too large, or damaged | Same rules as a website upload. Ask the customer to send a proper PDF. |

Meta keeps re-sending a message for up to 7 days if AutoPrint does not answer, and AutoPrint ignores repeats, so a short outage does not lose a file and never makes a second job. Meta keeps the received file available for 7 days.

## 9. Costs

- **Receiving messages is free.** Meta's pricing page: "Meta does not charge for messages from users to businesses."
- Meta charges only for messages the business **sends** and that are delivered. Since 1 October 2026 even replies inside the 24-hour customer window ("service messages") are charged after a free 1,000 per number per month. AutoPrint sends none, so **expected WhatsApp cost is zero**. No payment method is needed for receiving (**unconfirmed**: Meta's pages did not state this directly; if Meta asks for a card, you can add one and it should not be charged while nothing is sent).
- India rates (INR) are on Meta's pricing page as rate cards, including new rates from 1 January 2027. Read 3 December 2026; we did not copy per-message figures because we send nothing. Meta also asks Indian accounts to move billing to INR by 31 December 2026; this matters only if a payment method is added.
- Meta's servers, the Cloud API and the webhook are free to use. AutoPrint's side runs on the existing free Vercel and Supabase plans.

## 10. What the customer experiences

- They send a PDF to the shop's WhatsApp number. **They get no reply** on WhatsApp, not even "received". (Meta shows the usual ticks: delivered. We do not mark messages as read, so blue ticks may not appear; **unconfirmed** how this looks on every phone.)
- They should write what they want in the caption of the PDF, for example:
  `2 copies colour both sides pages 1-5`
- They then come to the counter. The shopkeeper finds the job, prints it after approving, and takes payment at the counter.
- Put a small sign at the counter: "Send your PDF on WhatsApp to 9xxxxxxxxx. Write copies, colour or black and white, one or both sides, and pages in the message. No reply will come; come to the counter."
- If the shop rejects a job, the customer is not told on WhatsApp; the shopkeeper tells them in person.

---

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

## Not confirmed from an official source

- Whether "Never" is an option for system-user token expiry (Meta says "choose a token expiration preference" without listing options).
- That an unverified business has no limit at all on **receiving** messages (nothing found suggesting one).
- Exactly which Indian documents Meta accepts for business verification.
- Whether a payment method is required when the business only receives messages.
- Whether Live mode for this app type requires a privacy policy URL today (a 2019 Meta post says yes; current Basic Settings page was not fully confirmed). AutoPrint has no privacy page yet.
- Whether the display name must be approved before messages can be received.
- How the customer's ticks look when AutoPrint never marks messages as read.
- Exact menu names: Meta changes its dashboard often; names here are as written in the docs on 3 Dec 2026.
