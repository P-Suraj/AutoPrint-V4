// The order screen's rules: the pace of asking, what is passing trouble, and the words around the files.
import { ApiError, type Schemas } from "../api";
import {
  POLL_FAST_MS, POLL_MS, POLL_SLOW_AFTER_MS, POLL_SLOW_MS, RETRY_MAX_MS,
  CANCEL_QUESTION, approvalLine, facts, headline, isFinal, isPayUrl, payByLine, isPassing, pollEvery, progress, retryEvery, type JobStatus, type Order,
} from "./logic";

jest.mock("expo-file-system", () => ({ File: function MockFile() { /* not used here */ }, UploadTask: function MockUploadTask() { /* not used here */ } }));

const job = (status: JobStatus, extra: Partial<Schemas["OrderJobView"]> = {}): Schemas["OrderJobView"] =>
  ({ job_id: `j-${status}`, document_name: "notes.pdf", status, customer_message: status, ...extra });
const order = (status: Order["status"], jobs: JobStatus[], extra: Partial<Order> = {}): Order => ({
  order_id: "11111111-2222-3333-4444-555555555555", short_code: "K7QD", shop_name: "Test Shop", status, approval_expires_at: null,
  payment_mode: "pay_at_counter", payment_status: null, payment_claimed: false, refund_paise: 0, amount_paise: 600, can_cancel: false,
  jobs: jobs.map((s) => job(s)), ...extra,
});

describe("how often the server is asked", () => {
  it("every few seconds while waiting, quicker at the printer, slower after a long wait, never once finished", () => {
    expect(pollEvery(order("submitted", ["awaiting_approval"]), 0)).toBe(POLL_MS);
    expect(pollEvery(order("submitted", ["awaiting_approval"]), POLL_SLOW_AFTER_MS + 1)).toBe(POLL_SLOW_MS);
    expect(pollEvery(order("submitted", ["approved"]), 0)).toBe(POLL_FAST_MS);
    expect(pollEvery(order("submitted", ["awaiting_approval", "printing"]), POLL_SLOW_AFTER_MS * 2)).toBe(POLL_FAST_MS);
    expect(pollEvery(order("submitted", ["needs_attention"]), POLL_SLOW_AFTER_MS * 2)).toBe(POLL_MS);
    for (const s of ["closed", "cancelled", "expired"] as const) {
      expect(pollEvery(order(s, ["approved"]), 0)).toBe(false);
      expect(isFinal(order(s, []))).toBe(true);
    }
    expect(isFinal(order("submitted", []))).toBe(false);
  });

  it("after a failure it waits longer each time, never longer than the cap", () => {
    expect([1, 2, 3, 4, 50].map(retryEvery)).toEqual([POLL_MS * 2, POLL_MS * 4, RETRY_MAX_MS, RETRY_MAX_MS, RETRY_MAX_MS]);
    expect(retryEvery(0)).toBe(POLL_MS * 2);
  });

  it("the network and a busy server pass by themselves; a plain no is an answer", () => {
    for (const e of [new ApiError("network", "x"), new ApiError("internal_error", "x", 500), new ApiError("busy", "x", 503), new ApiError("slow", "x", 429), new ApiError("t", "x", 408)]) {
      expect(isPassing(e)).toBe(true);
    }
    for (const e of [new ApiError("order_not_found", "x", 404), new ApiError("forbidden", "x", 403), new Error("boom"), null, "x"]) expect(isPassing(e)).toBe(false);
  });
});

describe("what the ticket says", () => {
  it("asks for money and for the code only while there is something to collect", () => {
    const asks = (o: Order) => [facts(o).payAtCounter, facts(o).sayCode];
    expect(asks(order("submitted", ["awaiting_approval"]))).toEqual(["₹6", true]);
    expect(asks(order("cancelled", ["cancelled"]))).toEqual([null, false]);
    expect(asks(order("expired", ["expired"]))).toEqual([null, false]);
    expect(asks(order("closed", ["rejected"]))).toEqual([null, false]);
    expect(asks(order("closed", ["failed"]))).toEqual([null, true]);                // "ask at the counter": the code still helps, the price does not
    expect(asks(order("closed", ["completed", "rejected"]))).toEqual(["₹6", true]);
    expect(asks(order("submitted", ["awaiting_approval"], { amount_paise: null }))).toEqual([null, true]);
  });

  it("offers the optional UPI link only while there is something to pay for", () => {
    expect(facts(order("submitted", ["awaiting_approval"])).canPay).toBe(true);
    expect(facts(order("closed", ["completed"])).canPay).toBe(true);           // the server's "open" has the last word
    expect(facts(order("submitted", ["awaiting_approval"], { amount_paise: null })).canPay).toBe(false);
    expect(facts(order("submitted", ["awaiting_approval"], { amount_paise: 0 })).canPay).toBe(false);
    expect(facts(order("closed", ["rejected"])).canPay).toBe(false);
    expect(facts(order("closed", ["failed"])).canPay).toBe(false);
    expect(facts(order("cancelled", ["cancelled"])).canPay).toBe(false);
    expect(facts(order("draft", [])).canPay).toBe(false);
  });

  it("one line for the whole order", () => {
    const h = (jobs: JobStatus[]) => headline(order("submitted", jobs)).text;
    expect(h([])).toBe("Not sent yet");
    expect(h(["awaiting_approval"])).toBe("Waiting for the shop");
    expect(h(["approved", "awaiting_approval"])).toBe("At the printer");
    expect(h(["printing"])).toBe("At the printer");
    expect(h(["needs_attention", "printing"])).toBe("The shop is checking");
    expect(h(["completed", "completed"])).toBe("Ready to collect");
    expect(h(["rejected", "cancelled"])).toBe("Not printed");
    expect(h(["completed", "rejected"])).toBe("Sent to printer");
  });

  it("ready to collect only when every file is sent to the printer", () => {
    expect(facts(order("closed", ["completed", "completed"])).allDone).toBe(true);
    expect(facts(order("submitted", ["completed", "printing"])).allDone).toBe(false);
    expect(facts(order("draft", [])).allDone).toBe(false);
    expect([facts(order("submitted", ["approved"])).live, facts(order("closed", ["completed"])).live]).toEqual([true, false]);
  });

  it("counts finished steps, so a step that completes can be felt", () => {
    expect([["awaiting_approval"], ["approved"], ["printing"], ["completed"], ["rejected"], ["completed", "approved"]]
      .map((j) => progress(order("submitted", j as JobStatus[])))).toEqual([1, 2, 2, 4, 0, 6]);
  });
});

describe("cancelling and the shop's time", () => {
  it("before cancelling, reminds a customer who paid by UPI to ask the shop for it", () => {
    expect(CANCEL_QUESTION).toBe("Cancel this print request? If you already paid by UPI, ask the shop to return it.");
  });

  it("says until when the shop can approve, only while it still can", () => {
    const at = "2026-10-08T10:35:00Z";
    const line = approvalLine(order("submitted", ["awaiting_approval"], { approval_expires_at: at }));
    expect(line).toBe(`The shop has until ${new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} to approve this.`);
    expect(approvalLine(order("submitted", ["approved"], { approval_expires_at: at }))).toBeNull();
    expect(approvalLine(order("closed", ["awaiting_approval"], { approval_expires_at: at }))).toBeNull();
    expect(approvalLine(order("submitted", ["awaiting_approval"]))).toBeNull();
    expect(approvalLine(order("submitted", ["awaiting_approval"], { approval_expires_at: "nonsense" }))).toBeNull();
  });
});

describe("paying online first", () => {
  it("is honest while the payment is awaited: no code to say, nothing owed at the counter, no UPI link", () => {
    const o = order("submitted", ["awaiting_payment"], { pay_by: "2026-12-08T10:30:00Z" });
    expect(headline(o)).toEqual({ text: "Waiting for your payment", tone: "hold" });
    const f = facts(o);
    expect([f.awaitingPayment, f.sayCode, f.payAtCounter, f.canPay, f.live]).toEqual([true, false, null, false, true]);
    expect(pollEvery(o, 0)).toBe(POLL_MS);
  });
  it("is not awaiting payment once the shop has it, or once the order has run out", () => {
    expect(facts(order("submitted", ["awaiting_approval"])).awaitingPayment).toBe(false);
    expect(facts(order("expired", ["expired"])).awaitingPayment).toBe(false);
    expect(headline(order("expired", ["expired"])).text).toBe("Not printed");
  });
  it("opens only Razorpay payment pages", () => {
    expect(["https://rzp.io/i/abc", "https://pages.razorpay.com/x", "https://RAZORPAY.com/p"].map(isPayUrl)).toEqual([true, true, true]);
    expect(["http://rzp.io/i/abc", "https://evilrzp.io/i", "https://rzp.io.evil.com/i", "https://u:p@rzp.io/i", "upi://pay?pa=a@b", "javascript:1", "", null, "nonsense"].map(isPayUrl)).toEqual(Array(9).fill(false));
  });
  it("says when to pay by", () => {
    expect(payByLine("2026-12-08T10:30:00Z")).toMatch(/^Pay before .+ or this request will be cancelled\.$/);
    expect([payByLine(null), payByLine("nonsense")]).toEqual([null, null]);
  });
});
