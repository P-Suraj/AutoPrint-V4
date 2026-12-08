// The status page's promises: it keeps asking, survives a bad connection, stops at the end, and stays quiet while hidden.
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api", async (original) => {
  const real = await original<typeof import("../api")>();
  return { ...real, leaveForPayment: vi.fn(), api: { ...real.api, getOrder: vi.fn(), cancelOrder: vi.fn(), payOrder: vi.fn(), refreshPayment: vi.fn() } };
});

import { ApiError, api, leaveForPayment, type Schemas } from "../api";
import { rememberOrder, saveSecret, savedOrders } from "../store";
import OrderPage, { CONFIRM_MS, PAYMENT_REFRESH_MS, POLL_FAST_MS, POLL_MS,POLL_SLOW_AFTER_MS, POLL_SLOW_MS, RETRY_MAX_MS } from "./OrderPage";

const getOrder = vi.mocked(api.getOrder);
const payOrder = vi.mocked(api.payOrder);
const refreshPayment = vi.mocked(api.refreshPayment);
const leave = vi.mocked(leaveForPayment);
const ID = "11111111-2222-3333-4444-555555555555";
type Job = Schemas["OrderJobView"]["status"];
const MESSAGE: Partial<Record<Job, string>> = {
  awaiting_approval: "Waiting for the shop to approve your print.", approved: "Approved. Waiting for the printer.",
  completed: "Sent to printer. Collect it at the counter.", cancelled: "Cancelled.",
};
const view = (status: Schemas["OrderView"]["status"], job: Job): Schemas["OrderView"] => ({
  order_id: ID, short_code: "K7QD", shop_name: "Test Shop", status, approval_expires_at: null, payment_mode: "pay_at_counter",
  payment_status: null, amount_paise: 600, can_cancel: job === "awaiting_approval",
  jobs: [{ job_id: "j1", document_name: "notes.pdf", status: job, customer_message: MESSAGE[job] ?? job }],
} as Schemas["OrderView"]);

let hidden = false;
const setHidden = (h: boolean) => { hidden = h; document.dispatchEvent(new Event("visibilitychange")); };
// what the address bar would show after the path: the test reads it to see that "from=payment" is taken away
function Where() { return <i data-testid="where">{useLocation().search}</i>; }
const open = (query = "") => render(<MemoryRouter initialEntries={[`/o/${ID}${query}`]}><Routes><Route path="/o/:orderId" element={<><OrderPage /><Where /></>} /></Routes></MemoryRouter>);
const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  saveSecret(ID, "secret");
  hidden = false;
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => (hidden ? "hidden" : "visible") });
  getOrder.mockReset(); payOrder.mockReset(); refreshPayment.mockReset(); leave.mockReset();
});
afterEach(() => { cleanup(); vi.useRealTimers(); });

describe("order status page", () => {
  it("shows what the server says and asks again every few seconds", async () => {
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    open();
    await tick(0);
    expect(screen.getByText("Waiting for the shop to approve your print.")).toBeTruthy();
    expect(screen.getByText("K7QD")).toBeTruthy();
    await tick(POLL_MS * 3);
    expect(getOrder).toHaveBeenCalledTimes(4);
  });

  it("stops asking once the order is finished, and never says Printed", async () => {
    getOrder.mockResolvedValueOnce(view("submitted", "approved")).mockResolvedValue(view("closed", "completed"));
    open();
    await tick(0);
    await tick(POLL_FAST_MS);
    expect(screen.getByText("Sent to printer. Collect it at the counter.")).toBeTruthy();
    expect(document.body.textContent?.toLowerCase()).not.toMatch(/\bprinted\b/);         // decision O-8
    const calls = getOrder.mock.calls.length;
    await tick(60_000);
    setHidden(true); setHidden(false);
    await tick(0);
    expect(getOrder).toHaveBeenCalledTimes(calls);
  });

  it("keeps the last view through a bad connection, says so, and recovers by itself", async () => {
    getOrder.mockResolvedValueOnce(view("submitted", "awaiting_approval"));
    getOrder.mockRejectedValueOnce(new ApiError("network", "Could not reach AutoPrint."));
    getOrder.mockRejectedValueOnce(new ApiError("internal_error", "Something went wrong on our side.", 500));
    getOrder.mockResolvedValue(view("submitted", "approved"));
    open();
    await tick(0);
    await tick(POLL_MS);                                   // first failure: a blip, nothing said yet
    expect(screen.queryByText(/Updates are delayed/)).toBeNull();
    expect(screen.getByText("Waiting for the shop to approve your print.")).toBeTruthy();
    await tick(POLL_MS * 2);                               // retried after 8 s: second failure in a row
    expect(screen.getByText(/Updates are delayed/)).toBeTruthy();
    expect(screen.getByText("Waiting for the shop to approve your print.")).toBeTruthy();
    await tick(POLL_MS * 4);                               // retried after 16 s: back
    expect(screen.getByText("Approved. Waiting for the printer.")).toBeTruthy();
    expect(screen.queryByText(/Updates are delayed/)).toBeNull();
  });

  it("never waits longer than the cap between tries, however long the connection is down", async () => {
    getOrder.mockRejectedValue(new ApiError("network", "Could not reach AutoPrint."));
    open();
    await tick(0);
    expect(screen.getByRole("alert").textContent).toMatch(/keeps trying/);                // not an endless silent spinner
    await tick(10 * 60_000);
    const before = getOrder.mock.calls.length;
    await tick(RETRY_MAX_MS);
    expect(getOrder.mock.calls.length).toBe(before + 1);
  });

  it("asks at once when the network comes back", async () => {
    getOrder.mockRejectedValueOnce(new ApiError("network", "down")).mockRejectedValueOnce(new ApiError("network", "down"));
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    open();
    await tick(0);
    await tick(POLL_MS * 2);                               // two failures so far; the next try is 16 s away
    expect(getOrder).toHaveBeenCalledTimes(2);
    await act(async () => { window.dispatchEvent(new Event("online")); });
    await tick(0);
    expect(getOrder).toHaveBeenCalledTimes(3);
    expect(screen.getByText("Waiting for the shop to approve your print.")).toBeTruthy();
  });

  it("does not ask while the tab is hidden, and asks the moment it is seen again", async () => {
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    open();
    await tick(0);
    expect(getOrder).toHaveBeenCalledTimes(1);
    await act(async () => { setHidden(true); });
    await tick(5 * 60_000);
    expect(getOrder).toHaveBeenCalledTimes(1);
    getOrder.mockResolvedValue(view("closed", "completed"));
    await act(async () => { setHidden(false); });
    await tick(0);
    expect(getOrder).toHaveBeenCalledTimes(2);
    expect(screen.getByText("Sent to printer. Collect it at the counter.")).toBeTruthy();
  });

  it("asks more often between the shop's approval and the result, then goes back to the usual pace", async () => {
    getOrder.mockResolvedValueOnce(view("submitted", "awaiting_approval")).mockResolvedValueOnce(view("submitted", "approved"))
      .mockResolvedValueOnce(view("submitted", "printing")).mockResolvedValue(view("submitted", "needs_attention"));
    open();
    await tick(0);                                         // 1: waiting for the shop
    await tick(POLL_FAST_MS);
    expect(getOrder).toHaveBeenCalledTimes(1);             // not yet: the usual pace while waiting
    await tick(POLL_MS - POLL_FAST_MS);                    // 2: approved
    await tick(POLL_FAST_MS);                              // 3: printing
    await tick(POLL_FAST_MS);                              // 4: a problem at the printer
    expect(getOrder).toHaveBeenCalledTimes(4);
    await tick(POLL_FAST_MS);
    expect(getOrder).toHaveBeenCalledTimes(4);             // back to the usual pace
    await tick(POLL_MS - POLL_FAST_MS);
    expect(getOrder).toHaveBeenCalledTimes(5);
  });

  it("asks less often after a long wait for the shop", async () => {
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    open();
    await tick(0);
    await tick(POLL_SLOW_AFTER_MS + POLL_MS);
    const before = getOrder.mock.calls.length;
    await tick(POLL_SLOW_MS * 5);
    expect(getOrder.mock.calls.length - before).toBe(5);
  });

  it("an order the server no longer has is said plainly and dropped from the phone", async () => {
    rememberOrder({ id: ID, code: "K7QD", shopCode: "TST001", shopName: "Test Shop" });
    getOrder.mockRejectedValue(new ApiError("order_not_found", "This order link is not valid any more.", 404));
    open();
    await tick(0);
    expect(screen.getByRole("alert").textContent).toBe("This order link is not valid any more.");
    expect(savedOrders()).toEqual([]);
    await tick(60_000);
    expect(getOrder).toHaveBeenCalledTimes(1);
  });

  it("without the secret (another phone) it explains instead of asking the server", async () => {
    localStorage.clear();
    open();
    await tick(0);
    expect(screen.getByText(/can only be opened in the browser where it was started/)).toBeTruthy();
    expect(getOrder).not.toHaveBeenCalled();
  });

  it("asks for money and for the code only while there is something to collect", async () => {
    const asks = () => [screen.queryByText(/pay at the counter/) !== null, screen.queryByText("Say this code at the counter") !== null];
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    open();
    await tick(0);
    expect(asks()).toEqual([true, true]);
    cleanup();
    for (const [order, job] of [["cancelled", "cancelled"], ["expired", "expired"], ["closed", "rejected"]] as const) {
      getOrder.mockResolvedValue(view(order, job));
      open();
      await tick(0);
      expect(asks()).toEqual([false, false]);
      cleanup();
    }
    getOrder.mockResolvedValue(view("closed", "failed"));          // "ask at the counter": the code still helps, the price does not
    open();
    await tick(0);
    expect(asks()).toEqual([false, true]);
  });
});

// Online payment (payment_mode "finflow"). The shop sees nothing until the server says the order is paid.
describe("paying online", () => {
  type Extra = Partial<Schemas["OrderView"]> & { job?: Job; order?: Schemas["OrderView"]["status"]; file?: Partial<Schemas["OrderJobView"]> };
  const online = ({ job = "awaiting_payment", order = "submitted", file = {}, ...extra }: Extra = {}): Schemas["OrderView"] => {
    const v = view(order, job);
    return { ...v, payment_mode: "finflow", payment_status: "pending", pay_by: new Date(Date.now() + 14 * 60_000).toISOString(), refund_status: null, refund_paise: 0,
      can_cancel: order === "submitted" && job === "awaiting_payment", ...extra,
      jobs: [{ ...v.jobs[0], customer_message: job === "awaiting_payment" ? "Waiting for your payment." : v.jobs[0].customer_message, ...file }] };
  };
  const payButton = () => screen.queryByRole("button", { name: "Pay ₹6" });
  const text = () => document.body.textContent ?? "";

  it("an unpaid order shows the amount, one pay button, the time left, and never the counter", async () => {
    getOrder.mockResolvedValue(online());
    open();
    await tick(0);
    expect(payButton()).toBeTruthy();
    expect(screen.getByText("Pay within 14 min. The shop sees your request once it is paid.")).toBeTruthy();
    expect(screen.getByText("Waiting for your payment.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Cancel this print" })).toBeTruthy();
    expect(text()).not.toMatch(/at the counter/i);
    await tick(60_000);                                              // the clock moves; nobody came back, so the payment service is not asked
    expect(screen.getByText(/Pay within 13 min\./)).toBeTruthy();
    expect(refreshPayment).not.toHaveBeenCalled();
  });

  it("Pay asks the server for the payment page and sends the whole page there", async () => {
    getOrder.mockResolvedValue(online());
    payOrder.mockResolvedValue({ checkout_url: "https://pay.example/c/abc", pay_by: new Date().toISOString() });
    open();
    await tick(0);
    await act(async () => { fireEvent.click(payButton()!); });
    expect(payOrder).toHaveBeenCalledWith(ID, "secret");
    expect(leave).toHaveBeenCalledWith("https://pay.example/c/abc");
    expect(screen.getByRole("button", { name: /Opening the payment page/ })).toHaveProperty("disabled", true);   // no second tap while leaving
  });

  it("when the payment page cannot be opened it says so in the server's words and lets the customer try again", async () => {
    getOrder.mockResolvedValue(online());
    payOrder.mockRejectedValue(new ApiError("payments_unavailable", "Online payment is not available right now. Please try again shortly.", 503));
    open();
    await tick(0);
    await act(async () => { fireEvent.click(payButton()!); });
    expect(screen.getByRole("alert").textContent).toBe("Online payment is not available right now. Please try again shortly.");
    expect(leave).not.toHaveBeenCalled();
    expect(payButton()).toHaveProperty("disabled", false);
  });

  it("back from the payment page it only confirms: no pay button for a minute, the server is asked once and then every 30 s", async () => {
    getOrder.mockResolvedValue(online());
    refreshPayment.mockResolvedValue({ payment_status: "pending" });
    open("?from=payment");
    await tick(0);
    expect(screen.getByText("Confirming your payment. Do not pay again.")).toBeTruthy();
    expect(payButton()).toBeNull();
    expect(text()).not.toMatch(/Paid online/);                       // coming back proves nothing
    expect(screen.getByTestId("where").textContent).toBe("");        // a reload would not start this again
    expect(refreshPayment).toHaveBeenCalledTimes(1);
    expect(refreshPayment).toHaveBeenCalledWith(ID, "secret");
    await tick(PAYMENT_REFRESH_MS - 1000);
    expect(refreshPayment).toHaveBeenCalledTimes(1);
    await tick(1000);
    expect(refreshPayment).toHaveBeenCalledTimes(2);
    expect(payButton()).toBeNull();
    await tick(CONFIRM_MS - PAYMENT_REFRESH_MS);
    expect(screen.getByText("Not confirmed yet. If money left your account it will be confirmed or returned automatically.")).toBeTruthy();
    expect(payButton()).toBeTruthy();
    expect(refreshPayment).toHaveBeenCalledTimes(3);
    // the payment service now says paid: the page shows it from the order itself, and stops asking
    refreshPayment.mockResolvedValue({ payment_status: "paid" });
    getOrder.mockResolvedValue(online({ payment_status: "paid", pay_by: null, job: "awaiting_approval" }));
    await tick(PAYMENT_REFRESH_MS);
    expect(screen.getByText("Paid online · ₹6")).toBeTruthy();
    expect(payButton()).toBeNull();
    const asked = refreshPayment.mock.calls.length;
    await tick(PAYMENT_REFRESH_MS * 3);
    expect(refreshPayment).toHaveBeenCalledTimes(asked);
  });

  it("a payment that did not go through can be tried again while the order is open", async () => {
    getOrder.mockResolvedValue(online({ payment_status: "failed" }));
    open();
    await tick(0);
    expect(screen.getByText("Payment did not go through. Try again.")).toBeTruthy();
    expect(payButton()).toBeTruthy();
  });

  it("an order that ran out of time unpaid offers a new order, not a payment", async () => {
    getOrder.mockResolvedValue(online({ payment_status: "failed", order: "expired", job: "expired", pay_by: null }));
    open();
    await tick(0);
    expect(screen.getByText("Payment was not completed in time. Start a new order.")).toBeTruthy();
    expect(payButton()).toBeNull();
    expect(screen.getByRole("link", { name: "Print another file" })).toBeTruthy();
  });

  it("a paid order shows a quiet mark and then the usual status, and never asks for money at the counter", async () => {
    getOrder.mockResolvedValue(online({ payment_status: "paid", pay_by: null, job: "awaiting_approval" }));
    open();
    await tick(0);
    expect(screen.getByText("Paid online · ₹6")).toBeTruthy();
    expect(screen.getByText("Waiting for the shop to approve your print.")).toBeTruthy();
    expect(screen.getByText("Say this code at the counter")).toBeTruthy();
    expect(text()).not.toMatch(/pay at the counter/i);
    expect(payButton()).toBeNull();
  });

  it("says where the money is when it goes back", async () => {
    const cases = [
      ["pending", "₹6 is being refunded to you.", "Refund on its way"],
      ["refunded", "₹6 was refunded.", "Refunded"],
      ["failed", "The refund could not be completed automatically. Please ask at the counter.", "Refund: ask at the counter"],
    ] as const;
    for (const [refund, line, onTheFile] of cases) {
      getOrder.mockResolvedValue(online({ payment_status: refund === "refunded" ? "refunded" : "paid", pay_by: null, order: "closed", job: "rejected",
        refund_status: refund, refund_paise: 600, file: { refund_status: refund, amount_paise: 600 } }));
      open();
      await tick(0);
      expect(screen.getByText(line)).toBeTruthy();
      expect(screen.getByText(onTheFile)).toBeTruthy();
      cleanup();
    }
  });

  it("an order paid at the counter is untouched, even opened with the payment mark in the address", async () => {
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    open("?from=payment");
    await tick(0);
    expect(screen.getByText(/pay at the counter/)).toBeTruthy();
    expect(screen.getByText("Say this code at the counter")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Pay/ })).toBeNull();
    expect(text()).not.toMatch(/Confirming|Paid online|refund/i);
    await tick(CONFIRM_MS * 2);
    expect(refreshPayment).not.toHaveBeenCalled();
  });

  it("with the rail said to be verified everything is as it was: the wait after coming back, the wording, the cancel question", async () => {
    const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
    getOrder.mockResolvedValue(online({ payment_rail: "verified", payment_claimed: false }));
    refreshPayment.mockResolvedValue({ payment_status: "pending" });
    open("?from=payment");
    await tick(0);
    expect(screen.getByText("Confirming your payment. Do not pay again.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Pay/ })).toBeNull();
    await tick(CONFIRM_MS);
    expect(payButton()).toBeTruthy();
    expect(refreshPayment).toHaveBeenCalledTimes(3);
    fireEvent.click(screen.getByRole("button", { name: "Cancel this print" }));
    expect(ask).toHaveBeenCalledWith("Cancel this print request?");
    cleanup();
    getOrder.mockResolvedValue(online({ payment_rail: "verified", payment_status: "paid", pay_by: null, job: "awaiting_approval", can_cancel: true }));
    open();
    await tick(0);
    expect(screen.getByText("Paid online · ₹6")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Cancel this print" }));
    expect(ask).toHaveBeenLastCalledWith("Cancel this print request?");
    ask.mockRestore();
  });
});

// Paid by UPI straight to the shop's own UPI ID (payment_rail "upi_direct"). The customer says "I have paid" on the
// pay page, which proves nothing; the shopkeeper checks his own UPI app and approves or rejects.
describe("paying the shop by UPI", () => {
  type Extra = Partial<Schemas["OrderView"]> & { job?: Job; order?: Schemas["OrderView"]["status"]; file?: Partial<Schemas["OrderJobView"]> };
  const upi = ({ job = "awaiting_payment", order = "submitted", file = {}, ...extra }: Extra = {}): Schemas["OrderView"] => {
    const v = view(order, job);
    return { ...v, payment_mode: "finflow", payment_rail: "upi_direct", payment_claimed: false, payment_status: "pending",
      pay_by: new Date(Date.now() + 20 * 60_000).toISOString(), refund_status: null, refund_paise: 0, can_cancel: order === "submitted", ...extra,
      jobs: [{ ...v.jobs[0], customer_message: job === "awaiting_payment" ? "Waiting for your payment." : v.jobs[0].customer_message, ...file }] };
  };
  const claimed = (extra: Extra = {}) => upi({ payment_claimed: true, file: { customer_message: "Waiting for the shop to approve your print." }, ...extra });
  const payButton = () => screen.queryByRole("button", { name: "Pay ₹6 by UPI" });
  const anyPayButton = () => screen.queryByRole("button", { name: /^Pay/ });
  const text = () => document.body.textContent ?? "";

  it("an unpaid order has one button that says by UPI, the time left, and goes to the pay page", async () => {
    getOrder.mockResolvedValue(upi());
    payOrder.mockResolvedValue({ checkout_url: "https://autoprint.example/pay/abc", pay_by: new Date().toISOString() });
    open();
    await tick(0);
    expect(payButton()).toBeTruthy();
    expect(screen.getByText("Pay within 20 min. After paying, press “I have paid” so the shop sees your request.")).toBeTruthy();
    expect(screen.queryByText("Say this code at the counter")).toBeNull();
    expect(refreshPayment).not.toHaveBeenCalled();
    await act(async () => { fireEvent.click(payButton()!); });
    expect(leave).toHaveBeenCalledWith("https://autoprint.example/pay/abc");
  });

  it("back from the pay page without having said paid, the pay button is there at once and the server is asked only once", async () => {
    getOrder.mockResolvedValue(upi());
    refreshPayment.mockResolvedValue({ payment_status: "pending" });
    open("?from=payment");
    await tick(0);
    expect(payButton()).toBeTruthy();
    expect(text()).not.toMatch(/Confirming|Not confirmed yet/);
    expect(screen.getByTestId("where").textContent).toBe("");
    expect(refreshPayment).toHaveBeenCalledTimes(1);
    expect(refreshPayment).toHaveBeenCalledWith(ID, "secret");
    await tick(CONFIRM_MS + PAYMENT_REFRESH_MS * 3);
    expect(refreshPayment).toHaveBeenCalledTimes(1);
    expect(payButton()).toBeTruthy();
    expect(text()).not.toMatch(/Confirming|Not confirmed yet/);
  });

  it("after I have paid there is no pay button: the shop is checking, and the code can be said at the counter", async () => {
    getOrder.mockResolvedValue(claimed());
    refreshPayment.mockResolvedValue({ payment_status: "pending" });
    open("?from=payment");
    await tick(0);
    expect(screen.getByText("The shop is checking your payment.")).toBeTruthy();
    expect(screen.getByText("The shop approves your print once it sees the money.")).toBeTruthy();
    expect(screen.getByText("Waiting for the shop to approve your print.")).toBeTruthy();
    expect(screen.getByText("Say this code at the counter")).toBeTruthy();
    expect(anyPayButton()).toBeNull();
    expect(text()).not.toMatch(/Paid by UPI|Paid online|Confirming|Pay within/);      // saying so proves nothing
    await tick(CONFIRM_MS * 2);
    expect(anyPayButton()).toBeNull();                                                // and no pay button comes back later
    expect(refreshPayment).toHaveBeenCalledTimes(1);
    cleanup();
    open();                                                                           // the same on a plain reload
    await tick(0);
    expect(screen.getByText("The shop is checking your payment.")).toBeTruthy();
    expect(anyPayButton()).toBeNull();
  });

  it("once the shop approves, the paid mark says by UPI", async () => {
    getOrder.mockResolvedValue(claimed({ payment_status: "paid", pay_by: null, job: "approved", file: {} }));
    open();
    await tick(0);
    expect(screen.getByText("Paid by UPI · ₹6")).toBeTruthy();
    expect(screen.getByText("Say this code at the counter")).toBeTruthy();
    expect(text()).not.toMatch(/Paid online|checking your payment/);
    expect(anyPayButton()).toBeNull();
  });

  it("when the shop rejects or does not answer, it says the payment was not confirmed and where to get it back", async () => {
    for (const [order, job] of [["closed", "rejected"], ["expired", "expired"]] as const) {
      getOrder.mockResolvedValue(claimed({ payment_status: "failed", pay_by: null, order, job, file: {} }));
      open();
      await tick(0);
      expect(screen.getByText("The shop did not confirm your payment. If you paid, show the payment at the counter and the shop will return it.")).toBeTruthy();
      expect(text()).not.toMatch(/not completed in time/);
      expect(anyPayButton()).toBeNull();
      cleanup();
    }
    // never said paid and ran out of time: yesterday's line
    getOrder.mockResolvedValue(upi({ payment_status: "failed", pay_by: null, order: "expired", job: "expired" }));
    open();
    await tick(0);
    expect(screen.getByText("Payment was not completed in time. Start a new order. If you did pay, show the payment at the counter.")).toBeTruthy();
    cleanup();
    // cancelled by the customer after saying paid: only where to get the money back
    getOrder.mockResolvedValue(claimed({ payment_status: "failed", pay_by: null, order: "cancelled", job: "cancelled", file: {} }));
    open();
    await tick(0);
    expect(screen.getByText("If you paid, show the payment at the counter and the shop will return it.")).toBeTruthy();
    expect(text()).not.toMatch(/did not confirm|not completed in time/);
  });

  it("money the shop owes back is collected at the counter, for the order and for each file", async () => {
    getOrder.mockResolvedValue(claimed({ payment_status: "paid", pay_by: null, order: "closed", job: "failed", amount_paise: 1000,
      refund_status: "failed", refund_paise: 600, file: { refund_status: "failed", amount_paise: 600 } }));
    open();
    await tick(0);
    expect(screen.getByText("The shop owes you ₹6 back. Collect it at the counter.")).toBeTruthy();
    expect(screen.getByText("Collect ₹6 back at the counter")).toBeTruthy();
    expect(text()).not.toMatch(/could not be completed automatically|Refund: ask/);
  });

  it("cancelling after saying paid, or once paid, first says to ask the shop for the money", async () => {
    const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
    const cancelOrder = vi.mocked(api.cancelOrder);
    cancelOrder.mockReset();
    for (const order of [claimed(), claimed({ payment_status: "paid", pay_by: null, job: "awaiting_approval" })]) {
      getOrder.mockResolvedValue(order);
      open();
      await tick(0);
      fireEvent.click(screen.getByRole("button", { name: "Cancel this print" }));
      expect(ask).toHaveBeenLastCalledWith("Cancel this print request? If you already paid, ask the shop to return it.");
      cleanup();
    }
    getOrder.mockResolvedValue(upi());                                // nothing said, nothing paid: the plain question
    open();
    await tick(0);
    fireEvent.click(screen.getByRole("button", { name: "Cancel this print" }));
    expect(ask).toHaveBeenLastCalledWith("Cancel this print request?");
    expect(cancelOrder).not.toHaveBeenCalled();
    ask.mockRestore();
  });
});
