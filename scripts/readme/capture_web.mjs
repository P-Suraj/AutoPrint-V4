// Renders the customer website at phone size for the README, against a mocked API: nothing reaches a real server.
// Playwright resolves from apps/web, so copy this file there, then from apps/web:
//   AP_API_PROXY=http://127.0.0.1:9 npx vite --port 5173      (any dead address: every /v1 call is answered here)
//   node capture_web.mjs <shots dir>                          then  python scripts/readme/make_images.py . <shots dir>
import { chromium } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { join } from "node:path";

const out = process.argv[2];
mkdirSync(out, { recursive: true });
const BASE = "http://localhost:5173";
const ORDER = "6f1c2a7e-3b4d-4e5f-8a9b-0c1d2e3f4a5b";
const DOC = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d";
const now = Date.now();
const iso = (ms) => new Date(now + ms).toISOString();
const slab = (p) => [{ from_sides: 1, to_sides: null, paise_per_side: p }];
const shop = { code: "CPP101", name: "Campus Print Point", accepting_orders: true, agent_online: true, color_available: true, online_payments: false, whatsapp_number: null };
const rates = { version: 1, currency: "INR", bw: { simplex: slab(200), duplex: slab(150) }, color: { simplex: slab(1000), duplex: slab(900) } };
let orderState = "sent";
const job = (name, status, msg, paise) => ({ job_id: crypto.randomUUID(), document_name: name, status, customer_message: msg, amount_paise: paise, refund_status: null });
const orderView = () => ({
  order_id: ORDER, short_code: "B4HN", shop_name: shop.name, status: "submitted", approval_expires_at: iso(55 * 60e3),
  payment_mode: "pay_at_counter", payment_status: "not_required", amount_paise: 600, can_cancel: false, pay_by: null,
  payment_claimed: false, payment_rail: null, refund_paise: 0, refund_status: null,
  jobs: orderState === "sent"
    ? [job("Lab record - Experiment 7.pdf", "printing", "Sent to printer. Collect it at the counter.", 600)]
    : [job("Lab record - Experiment 7.pdf", "awaiting_approval", "Waiting for the shop to approve your print.", 1200)],
});

const json = (route, body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
async function mock(page) {
  await page.route("**/*", (route) => {
    const u = new URL(route.request().url());
    const p = u.pathname, m = route.request().method();
    if (u.host === "fake-storage.test") return route.fulfill({ status: 200, body: "" });
    if (!p.startsWith("/v1/")) return route.continue();
    if (p === `/v1/shops/${shop.code}`) return json(route, shop);
    if (p === `/v1/shops/${shop.code}/rates`) return json(route, rates);
    if (p === `/v1/shops/${shop.code}/orders` && m === "POST") return json(route, { order_id: ORDER, order_secret: "a".repeat(64), short_code: "B4HN", expires_at: iso(3600e3), access_until: iso(86400e3) }, 201);
    if (p.endsWith("/documents") && m === "POST") return json(route, { document_id: DOC, upload_url: "https://fake-storage.test/up", upload_headers: {}, expires_at: iso(600e3) }, 201);
    if (p.endsWith("/finalize")) return json(route, { document_id: DOC, page_count: 3, status: "validated" });
    if (p.endsWith("/quote")) return json(route, { quote_id: crypto.randomUUID(), currency: "INR", total_paise: 600, rate_card_version: 1, items: [{ document_id: DOC, sides: 3, sheets: 3, amount_paise: 600 }] });
    if (p === `/v1/orders/${ORDER}`) return json(route, orderView());
    console.log("unmocked", m, p);
    return json(route, { error: { code: "x", message: "x" } }, 404);
  });
}

const browser = await chromium.launch();
// a sample document to "upload": rendered by Chromium itself
{
  const pg = await browser.newPage();
  await pg.setContent(`<style>body{font:15px Georgia,serif;margin:60px;color:#222}h1{font-size:26px}p{line-height:1.6}</style>
  <h1>Experiment 7: Determination of Viscosity</h1><p><b>Aim.</b> To determine the coefficient of viscosity of the given liquid by Poiseuille's method.</p>
  <p><b>Apparatus.</b> Capillary tube, burette, stopwatch, beaker, metre scale, travelling microscope.</p>
  ${"<p>Water flows through the capillary under a constant pressure head; the volume collected per unit time is recorded for five heads and the mean taken. </p>".repeat(6)}
  <div style="page-break-before:always"></div><h1>Observations</h1>${"<p>Reading table and calculation of the coefficient using the formula and the measured radius of the capillary. </p>".repeat(8)}
  <div style="page-break-before:always"></div><h1>Result</h1><p>The coefficient of viscosity of water at room temperature was found to be 0.0089 poise.</p>`);
  await pg.pdf({ path: join(out, "Lab record - Experiment 7.pdf"), format: "A4" });
  await pg.close();
}

for (const scheme of ["light"]) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, colorScheme: scheme, reducedMotion: "reduce", isMobile: true, hasTouch: true });
  const page = await ctx.newPage();
  page.on("console", (m) => { if (m.type() === "error") console.log("console:", m.text()); });
  await mock(page);
  await page.goto(`${BASE}/s/${shop.code}`);
  await page.getByRole("heading", { name: shop.name }).waitFor();
  await page.waitForTimeout(500);
  await page.screenshot({ path: join(out, `web-shop-${scheme}.png`) });
  await page.locator('input[type="file"]').setInputFiles(join(out, "Lab record - Experiment 7.pdf"));
  const cont = page.getByRole("button", { name: "Continue" });
  if (await cont.count()) await cont.click();
  await page.getByText("3 pages").first().waitFor({ timeout: 15000 });
  await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(1200);
  await page.screenshot({ path: join(out, `web-options-${scheme}.png`) });
  orderState = "sent";
  await page.goto(`${BASE}/o/${ORDER}`);
  await page.evaluate(([id]) => localStorage.setItem(`ap.order.${id}`, "a".repeat(64)), [ORDER]);
  await page.reload();
  await page.getByText("Sent to printer").first().waitFor({ timeout: 15000 });
  await page.waitForTimeout(600);
  await page.screenshot({ path: join(out, `web-order-${scheme}.png`) });
  await ctx.close();
}
await browser.close();
console.log("done");
