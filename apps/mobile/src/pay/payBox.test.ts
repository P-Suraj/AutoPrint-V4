// What the payment card shows for each thing the server can say, and for the little the phone knows.
import type { Schemas } from "../api";
import { PAY_START } from "./flow";
import { WORDS, minutesLeft, payBox, type PayPhone } from "./payBox";
import { OPEN_FOR_MS, clearOpen, markOpen, wasOpen } from "./open";

jest.mock("expo-file-system", () => ({ File: function MockFile() { /* not used here */ }, UploadTask: function MockUploadTask() { /* not used here */ } }));

type Order = Schemas["OrderView"];
const NOW = Date.parse("2026-10-08T10:00:00Z");
const order = (extra: Partial<Order> = {}): Order => ({
  order_id: "11111111-2222-3333-4444-555555555555", short_code: "K7QD", shop_name: "Test Shop", status: "submitted", approval_expires_at: null,
  payment_mode: "finflow", payment_rail: "upi_direct", payment_claimed: false, payment_status: "pending", amount_paise: 600, can_cancel: true,
  pay_by: new Date(NOW + 20 * 60_000).toISOString(), refund_status: null, refund_paise: 0,
  jobs: [{ job_id: "j1", document_name: "notes.pdf", status: "awaiting_payment", customer_message: "Waiting for your payment." }],
  ...extra,
});
const phone = (extra: Partial<PayPhone> = {}): PayPhone => ({ ...PAY_START, returned: false, confirming: false, ...extra });
const box = (o: Partial<Order> = {}, p: Partial<PayPhone> = {}) => payBox(order(o), phone(p), NOW);

describe("paying the shop by UPI", () => {
  it("unpaid: the amount, one button that says by UPI, and the time left", () => {
    expect(box()).toEqual({ kind: "pay", label: "Pay ₹6 by UPI", amountPaise: 600, busy: false, note: null, noteTone: "error", alreadyPaid: false,
      hint: "Pay within 20 min. Your UPI app opens with the amount filled in." });
    expect(box({ amount_paise: 1250 })).toMatchObject({ label: "Pay ₹12.50 by UPI" });
    expect(box({ amount_paise: null })).toMatchObject({ label: "Pay by UPI", amountPaise: null });
    expect(box({ pay_by: null })).toMatchObject({ hint: "Your UPI app opens with the amount filled in." });
    expect(box({ pay_by: new Date(NOW - 1000).toISOString() })).toMatchObject({ hint: "Your UPI app opens with the amount filled in." });
  });

  it("busy from the press until the UPI app has answered", () => {
    expect(box({}, { busy: true })).toMatchObject({ kind: "pay", busy: true });
  });

  it("the UPI app said failure: the reason, and the pay button again", () => {
    expect(box({}, { appFailed: true })).toMatchObject({ kind: "pay", note: "The payment did not go through. Nothing was taken.", noteTone: "error", busy: false });
  });

  it("backed out: the pay button, no error, and a quiet way to say it was paid after all", () => {
    expect(box({}, { backedOut: true })).toMatchObject({ kind: "pay", note: null, alreadyPaid: true });
    expect(box({}, { backedOut: true, busy: true })).toMatchObject({ alreadyPaid: false });
  });

  it("no answer from the UPI app: the question, in place", () => {
    expect(box({}, { stage: "ask" })).toEqual({ kind: "ask", busy: false });
    expect(box({}, { stage: "ask", busy: true })).toEqual({ kind: "ask", busy: true });
    expect([WORDS.ask, WORDS.yes, WORDS.no]).toEqual(["Did the payment go through?", "Yes, I paid", "No, try again"]);
  });

  it("paid but the shop could not be told: only telling again", () => {
    expect(box({}, { stage: "unsent" })).toEqual({ kind: "unsent", busy: false });
  });

  it("told just now: paid, the shop is confirming (never 'successful'), before and after the server knows", () => {
    const said = { kind: "said", title: "Paid ₹6. The shop is confirming." };
    expect(box({}, { stage: "said" })).toEqual(said);
    expect(box({ payment_claimed: true }, { stage: "said" })).toEqual(said);
    expect(box({ payment_claimed: true, amount_paise: null }, { stage: "said" })).toEqual({ kind: "said", title: "Paid. The shop is confirming." });
    expect(JSON.stringify(said)).not.toMatch(/success/i);
    expect(WORDS.shopSees).toBe("The shop approves your print once it sees the money.");
  });

  it("the server says the customer said paid: the shop is checking, no pay button whatever the phone thinks", () => {
    for (const p of [{}, { stage: "ask" as const }, { stage: "unsent" as const }, { appFailed: true }, { returned: true, confirming: true }, { busy: true }]) {
      expect(box({ payment_claimed: true }, p)).toEqual({ kind: "checking" });
    }
    expect(WORDS.checking).toBe("The shop is checking your payment.");
  });

  it("paid: nothing in the card (the ticket carries the quiet mark)", () => {
    expect(box({ payment_status: "paid", payment_claimed: true, pay_by: null }, { stage: "said" })).toEqual({ kind: "none" });
    expect(box({ payment_status: "paid", payment_claimed: true, status: "closed" })).toEqual({ kind: "none" });
  });

  it("said paid and the shop rejected or did not answer: where to get it back", () => {
    for (const status of ["closed", "expired"] as const) {
      expect(box({ payment_claimed: true, payment_status: "failed", status })).toEqual({ kind: "text",
        text: "The shop did not confirm your payment. If you paid, show the payment at the counter and the shop will return it." });
    }
    expect(box({ payment_claimed: true, payment_status: "failed", status: "cancelled" })).toEqual({ kind: "text",
      text: "If you paid, show the payment at the counter and the shop will return it." });
    expect(box({ payment_claimed: true, payment_status: "pending", status: "cancelled" })).toEqual({ kind: "none" });
  });

  it("never said paid and ran out of time", () => {
    expect(box({ payment_status: "failed", status: "expired", pay_by: null })).toEqual({ kind: "text",
      text: "Payment was not completed in time. Start a new order. If you did pay, show the payment at the counter." });
    expect(box({ payment_status: "failed", status: "cancelled" })).toEqual({ kind: "none" });
  });

  it("the server says it did not go through while the order is open: try again", () => {
    expect(box({ payment_status: "failed" })).toMatchObject({ kind: "pay", note: "Payment did not go through. Try again.", label: "Pay ₹6 by UPI" });
  });

  it("back from the pay page proves nothing and never shows the waiting of the other rail", () => {
    expect(box({}, { returned: true, confirming: true })).toMatchObject({ kind: "pay", note: null });
  });

  it("the phone's leftovers never show once the order is over", () => {
    for (const p of [{ stage: "ask" as const }, { stage: "unsent" as const }, { stage: "said" as const }]) {
      expect(box({ payment_status: "failed", status: "expired" }, p).kind).toBe("text");
      expect(box({ payment_status: "pending", status: "cancelled" }, p)).toEqual({ kind: "none" });
    }
  });
});

describe("a payment service that confirms by itself", () => {
  const verified = { payment_rail: "verified" as const, pay_by: new Date(NOW + 14 * 60_000).toISOString() };

  it("unpaid: the website's words", () => {
    expect(box(verified)).toMatchObject({ kind: "pay", label: "Pay ₹6", hint: "Pay within 14 min. The shop sees your request once it is paid.", note: null, alreadyPaid: false });
    expect(box({ ...verified, payment_rail: null })).toMatchObject({ label: "Pay ₹6" });
    expect(box({ ...verified, amount_paise: null })).toMatchObject({ label: "Pay" });
  });

  it("back from the pay page: confirming, with no pay button, then not confirmed yet with one", () => {
    expect(box(verified, { returned: true, confirming: true })).toEqual({ kind: "confirming" });
    expect(box(verified, { returned: true })).toMatchObject({ kind: "pay", noteTone: "info",
      note: "Not confirmed yet. If money left your account it will be confirmed or returned automatically." });
    expect(box({ ...verified, status: "closed" }, { returned: true })).toEqual({ kind: "text", text: WORDS.unconfirmed });
    expect(WORDS.confirming).toBe("Confirming your payment. Do not pay again.");
  });

  it("only the server's paid means paid", () => {
    expect(box({ ...verified, payment_status: "paid" }, { returned: true, confirming: true })).toEqual({ kind: "none" });
    expect(box({ ...verified, payment_claimed: true })).toMatchObject({ kind: "pay" });      // "claimed" means nothing on this rail
    expect(box(verified, { stage: "said" })).toMatchObject({ kind: "pay" });
  });

  it("failed while open: try again. Ran out of time: a new order, without the UPI line", () => {
    expect(box({ ...verified, payment_status: "failed" })).toMatchObject({ kind: "pay", note: "Payment did not go through. Try again." });
    expect(box({ ...verified, payment_status: "failed", status: "expired" })).toEqual({ kind: "text", text: "Payment was not completed in time. Start a new order." });
  });
});

describe("no online payment", () => {
  it("pay at the counter has no card, whatever else is set", () => {
    expect(box({ payment_mode: "pay_at_counter", payment_status: null }, { returned: true, confirming: true, stage: "ask" })).toEqual({ kind: "none" });
    expect(box({ payment_mode: null })).toEqual({ kind: "none" });
    expect(box({ payment_status: "refunded", status: "closed" })).toEqual({ kind: "none" });
    expect(box({ payment_status: "not_required" })).toEqual({ kind: "none" });
  });
});

describe("the time left", () => {
  it("is counted in whole minutes, upward, and is nothing without a time", () => {
    expect(minutesLeft(new Date(NOW + 20 * 60_000).toISOString(), NOW)).toBe(20);
    expect(minutesLeft(new Date(NOW + 13 * 60_000 + 1).toISOString(), NOW)).toBe(14);
    expect(minutesLeft(new Date(NOW - 5000).toISOString(), NOW)).toBeLessThanOrEqual(0);
    expect([minutesLeft(null, NOW), minutesLeft(undefined, NOW), minutesLeft("not a time", NOW)]).toEqual([0, 0, 0]);
  });
});

describe("the mark that a UPI app was opened", () => {
  it("is set, read and cleared, and runs out by itself", async () => {
    expect(await wasOpen("id-1")).toBe(false);
    await markOpen("id-1");
    expect(await wasOpen("id-1")).toBe(true);
    expect(await wasOpen("id-2")).toBe(false);
    const real = Date.now;
    Date.now = () => real() + OPEN_FOR_MS + 1;
    try { expect(await wasOpen("id-1")).toBe(false); } finally { Date.now = real; }
    await clearOpen("id-1");
    expect(await wasOpen("id-1")).toBe(false);
    await clearOpen("never-set");
  });
});
