# Pilot numbers: what is collected, how to read it, and how to decide

Written 13 Dec 2026 (decision G-50). The pilot is one shop for 4 weeks. It answers one question: **does AutoPrint take at least 50% less effort than WhatsApp, for the student and the shopkeeper, so that both keep using it without the founder?** Every number below exists to answer part of that. Nothing here identifies a customer.

## 1. Collected by the server, every day, by itself

Migration 0025 sums each finished India day (at the first shop check-in after 03:00 IST) into `ap.pilot_daily`: one row per shop and one for the shared WhatsApp number. These rows are kept for good, unlike the raw WhatsApp rows (30 days) and files (deleted when printed). Read them with:

```
PY scripts\ap_pilot.py                 # every shop, last 35 days, and a CSV in dist\pilot\
PY scripts\ap_pilot.py ABC123 --days 28
```

| Number | What it tells you |
|---|---|
| `orders`, `orders_whatsapp`, `orders_web` | Adoption, and which channel students actually use. **Goal: 20+ WhatsApp orders a day by week 3.** |
| `wa_files`, `wa_confirmed`, `wa_abandoned`, `wa_cancelled` | The WhatsApp funnel. A PDF that never gets a Confirm tap is a student the bot lost. **Watch: confirm rate under 70% means the bot flow is too hard.** |
| `wa_confirm_p50_s` | Typical time from the PDF arriving to the Confirm tap (student effort on the phone). |
| `wa_customers`, `wa_customers_returning` | Distinct WhatsApp senders that day, and how many had used this shop on an earlier day (within 30 days). **Returning customers are the strongest sign of value.** |
| `jobs_completed`, `jobs_rejected`, `jobs_expired`, `jobs_needed_person` | Shop side. `jobs_expired` = the shop did not answer within 1 hour (PC off, or shopkeeper ignoring the app). `jobs_needed_person` = "Needs your attention" cards. **Watch: any expired job on a working day, any needs-attention card.** |
| `approve_wait_p50_s`, `approve_wait_p90_s` | How long a request waits for the shopkeeper. The student's queue time lives here. |
| `to_printer_p50_s` | Request to printer, end to end. |
| `pages_completed`, `sides_completed`, `paise_completed`, `paise_completed_whatsapp` | Volume and money through AutoPrint (prices as the shop set them). The pitch to the next shop. |
| `jobs_colour`, `jobs_two_sided` | Which options matter. |
| `upi_link_taps` | Taps on the WhatsApp "pay by UPI" link (link previews are not counted). Interest in paying ahead, measured without any payment tracking. |
| `shop_app_away` | Times a shop PC came back after 15+ minutes away. High = PC sleeping, Wi-Fi dropping or app closed. |
| `busiest_hour` | When to be at the shop to watch. |
| `whatsapp` row: `ignored:word_file`, `ignored:file_not_pdf`, `ignored:shop_code`... | What people send that cannot be printed. **Watch `word_file`: if it is more than about 10% of PDFs, revisit H-34 (Word support).** |

The per-shop report (`PY scripts\ap_report.py ABC123 --days 7`) still gives the deeper safety numbers: duplicates, uncertain prints, step timings, computers.

## 2. Collected by hand (the server cannot see these)

1. **Baseline before AutoPrint** (`BASELINE_TIMING_SHEET.md`, Sheet A): about 20 timed WhatsApp jobs, before the poster goes up. Without it the 50% claim cannot be checked. Do it first.
2. **After, same sheet (Sheet B)** in week 2 and week 4, about 20 jobs each.
3. **Results log** (`RESULTS_LOG.md`): every job in the first days, every problem, who helped.
4. **Three short conversations**, end of week 1, 2 and 4: the shopkeeper ("What would make you stop using it?", "Would you pay ₹X a month for it?") and 5 students at the counter ("How did you send your file today? Why?"). Write their words, not a summary.
5. **Lost jobs:** each time a student is seen sending by plain WhatsApp instead, ask why, write it down.

## 3. Decision at the end of week 4

| Result | Meaning | Next |
|---|---|---|
| 20+ WhatsApp orders a day, confirm rate 70%+, returning customers growing, shopkeeper wants to keep it, timing 50%+ better | It works | Second and third shop nearby, with the setup kit (section 4) |
| Orders grow but below 20 a day | Habit forming slowly | Another 2 to 4 weeks; more posters, a counter sign, the shopkeeper saying "send it here" |
| Many PDFs dropped before Confirm | Bot flow too hard | Fix the flow first (fewer taps, clearer words), then re-measure |
| Few PDFs at all | Students do not know or do not care | Poster placement, a reason to switch (queue skip?), ask students why |
| Expired jobs, PC away often, shopkeeper avoids the app | Shop side too hard | Fix that before any second shop |

## 4. The setup kit for the next shops (prepare during the pilot)

- Download page: `https://autoprint-v4.vercel.app/download` (always the newest installer, from GitHub Releases).
- QR poster from the dashboard, printed by the shop itself.
- The two tutorial videos (Malayalam versions for Kerala shops).
- A one-page "what to say to students" for the shopkeeper.
- The founder's support number on a sticker on the PC.
- Goal for a shop installed without the founder: under 15 minutes from download to the test page, and a first real order the same day.
