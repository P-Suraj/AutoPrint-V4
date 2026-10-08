// The order screen's rules: the pace of asking, what is passing trouble, and the words around the files.
import { ApiError, type Schemas } from "../api";
import {
  POLL_FAST_MS, POLL_MS, POLL_SLOW_AFTER_MS, POLL_SLOW_MS, RETRY_MAX_MS,
  approvalLine, cancelQuestion, facts, isFinal, isPassing, pollEvery, progress, refundLine, refundNote, retryEvery, type JobStatus, type Order,
} from "./logic";

jest.mock("expo-file-system", () => ({ File: function MockFile() { /* not used here */ }, UploadTask: function MockUploadTask() { /* not used here */ } }));

const job = (status: JobStatus, extra: Partial<Schemas["OrderJobView"]> = {}): Schemas["OrderJobView"] =>
  ({ job_id: `j-${status}`, document_name: "notes.pdf", status, customer_message: status, ...extra });
const order = (status: Order["status"], jobs: JobStatus[], extra: Partial<Order> = {}): Order => ({
  order_id: "11111111-2222-3333-4444-555555555555", short_code: "K7QD", shop_name: "Test Shop", status, approval_expires_at: null,
  payment_mode: "pay_at_counter", payment_status: null, payment_claimed: false, refund_paise: 0, amount_paise: 600, can_cancel: false,
  jobs: jobs.map((s) => job(s)), ...extra,
});
const upi = (extra: Partial<Order> = {}): Partial<Order> => ({ payment_mode: "finflow", payment_rail: "upi_direct", payment_status: "pending", ...extra });

describe("how often the server is asked", () => {
  it("every few seconds while waiting, quicker at the printer, slower after a long wait, never once finished", () => {
    expect(pollEvery(order("submitted", ["awaiting_approval"]), 0)).toBe(POLL_MS);
    expect(pollEvery(order("submitted", ["awaiting_approval"]), POLL_SLOW_AFTER_MS + 1)).toBe(POLL_SLOW_MS);
    expect(pollEvery(order("submitted", ["approved"]), 0)).toBe(POLL_FAST_MS);
    expect(pollEvery(order("submitted", ["awaiting_approval", "printing"]), POLL_SLOW_AFTER_MS * 2)).toBe(POLL_FAST_MS);
    expect(pollEvery(order("submitted", ["needs_attention"]), POLL_SLOW_AFTER_MS * 2)).toBe(POLL_MS);
    expect(pollEvery(order("submitted", ["awaiting_payment"], upi()), POLL_SLOW_AFTER_MS * 2)).toBe(POLL_MS);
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

  it("an online order never asks for money at the counter, and hides the code until it is paid or said to be paid", () => {
    const unpaid = facts(order("submitted", ["awaiting_payment"], upi()));
    expect([unpaid.payAtCounter, unpaid.sayCode, unpaid.paidLine]).toEqual([null, false, null]);
    const said = facts(order("submitted", ["awaiting_approval"], upi({ payment_claimed: true })));
    expect([said.sayCode, said.paidLine]).toEqual([true, null]);                    // saying so proves nothing: no paid mark
    const paid = facts(order("submitted", ["approved"], upi({ payment_claimed: true, payment_status: "paid" })));
    expect([paid.payAtCounter, paid.sayCode, paid.paidLine]).toEqual([null, true, "Paid by UPI · ₹6"]);
    expect(facts(order("submitted", ["approved"], upi({ payment_rail: "verified", payment_status: "paid" }))).paidLine).toBe("Paid online · ₹6");
    expect(facts(order("submitted", ["approved"], upi({ payment_status: "paid", amount_paise: null }))).paidLine).toBe("Paid by UPI");
    expect(facts(order("expired", ["expired"], upi({ payment_status: "failed", payment_claimed: true }))).sayCode).toBe(false);
    expect(facts(order("submitted", ["awaiting_payment"], upi({ payment_rail: "verified", payment_claimed: true }))).sayCode).toBe(false);
  });

  it("ready to collect only when every file is sent to the printer", () => {
    expect(facts(order("closed", ["completed", "completed"])).allDone).toBe(true);
    expect(facts(order("submitted", ["completed", "printing"])).allDone).toBe(false);
    expect(facts(order("draft", [])).allDone).toBe(false);
    expect([facts(order("submitted", ["approved"])).live, facts(order("closed", ["completed"])).live]).toEqual([true, false]);
  });

  it("counts finished steps, so a step that completes can be felt", () => {
    expect([["awaiting_payment"], ["awaiting_approval"], ["approved"], ["printing"], ["completed"], ["rejected"], ["completed", "approved"]]
      .map((j) => progress(order("submitted", j as JobStatus[])))).toEqual([0, 1, 2, 2, 4, 0, 6]);
  });
});

describe("money going back", () => {
  it("says where the money is, for the order and for each file", () => {
    const cases = [
      ["pending", "₹6 is being refunded to you.", "info", "Refund on its way"],
      ["refunded", "₹6 was refunded.", "info", "Refunded"],
      ["failed", "The refund could not be completed automatically. Please ask at the counter.", "error", "Refund: ask at the counter"],
    ] as const;
    for (const [refund, text, tone, onTheFile] of cases) {
      const o = order("closed", ["rejected"], upi({ payment_rail: "verified", payment_status: "paid", refund_status: refund, refund_paise: 600 }));
      expect(refundLine(o)).toEqual({ text, tone });
      expect(refundNote(o, job("rejected", { refund_status: refund, amount_paise: 600 }))).toBe(onTheFile);
    }
    const o = order("closed", ["rejected"], upi({ payment_rail: "verified", refund_status: "pending", refund_paise: 0 }));
    expect(refundLine(o)?.text).toBe("Your payment is being refunded to you.");
  });

  it("on the UPI rail the shop hands it back itself: collect it at the counter", () => {
    const o = order("closed", ["failed"], upi({ payment_claimed: true, payment_status: "paid", amount_paise: 1000, refund_status: "failed", refund_paise: 600 }));
    expect(refundLine(o)).toEqual({ text: "The shop owes you ₹6 back. Collect it at the counter.", tone: "warn" });
    expect(refundNote(o, job("failed", { refund_status: "failed", amount_paise: 600 }))).toBe("Collect ₹6 back at the counter");
    expect(refundNote(o, job("failed", { refund_status: "failed" }))).toBe("Collect your money back at the counter");
    expect(refundLine({ ...o, refund_paise: 0 })?.text).toBe("The shop owes you money back. Collect it at the counter.");
    expect(refundNote(o, job("completed"))).toBeNull();
  });

  it("an order paid at the counter says nothing about refunds", () => {
    const o = order("closed", ["rejected"], { refund_status: "failed", refund_paise: 600 });
    expect(refundLine(o)).toBeNull();
    expect(refundNote(o, job("rejected", { refund_status: "failed", amount_paise: 600 }))).toBeNull();
    expect(refundLine(order("closed", ["rejected"], upi()))).toBeNull();
  });
});

describe("cancelling and the shop's time", () => {
  it("after saying paid, or once paid, by UPI: first says to ask the shop for the money", () => {
    const plain = "Cancel this print request?";
    const withMoney = "Cancel this print request? If you already paid, ask the shop to return it.";
    expect(cancelQuestion(order("submitted", ["awaiting_approval"]))).toBe(plain);
    expect(cancelQuestion(order("submitted", ["awaiting_payment"], upi()))).toBe(plain);
    expect(cancelQuestion(order("submitted", ["awaiting_approval"], upi({ payment_claimed: true })))).toBe(withMoney);
    expect(cancelQuestion(order("submitted", ["awaiting_approval"], upi({ payment_status: "paid" })))).toBe(withMoney);
    expect(cancelQuestion(order("submitted", ["awaiting_approval"], upi({ payment_rail: "verified", payment_status: "paid", payment_claimed: true })))).toBe(plain);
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
