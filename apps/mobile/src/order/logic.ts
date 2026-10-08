// The order screen's rules, pure. The same rules and the same words as the website's order page
// (apps/web/src/pages/OrderPage.tsx): the screen never shows anything the server did not say.
import { ApiError, type Schemas } from "../api";
import { formatMoney, stepsDone } from "../ui";

export type Order = Schemas["OrderView"];
export type Job = Schemas["OrderJobView"];
export type JobStatus = Job["status"];

const FINAL = new Set<Order["status"]>(["closed", "cancelled", "expired"]);
/** Nothing more will happen to this order: stop asking. */
export const isFinal = (order: Order) => FINAL.has(order.status);

// How often the server is asked. Quick while something is about to happen; slower once the customer has been
// waiting for the shop for a while (an approval can take many minutes and each question costs a server call).
// Quickest between the shop's approval and the result: that part lasts a few seconds, and it is when the customer
// is standing at the counter watching the screen.
export const POLL_MS = 4000;
export const POLL_FAST_MS = 2000;
export const POLL_SLOW_MS = 8000;
export const POLL_SLOW_AFTER_MS = 120_000;
export const RETRY_MAX_MS = 30_000;

/** How long until the next question, or false when the order is finished. `waitedMs`: how long this screen has been open. */
export function pollEvery(order: Order, waitedMs: number): number | false {
  if (isFinal(order)) return false;
  if (order.jobs.some((j) => j.status === "approved" || j.status === "printing")) return POLL_FAST_MS;
  const waitingForShop = order.jobs.every((j) => j.status === "awaiting_approval");
  return waitingForShop && waitedMs > POLL_SLOW_AFTER_MS ? POLL_SLOW_MS : POLL_MS;
}

/** After `failures` tries in a row that did not get through: wait longer each time, never longer than the cap. */
export function retryEvery(failures: number): number {
  return Math.min(RETRY_MAX_MS, POLL_MS * 2 ** Math.min(Math.max(failures, 1), 10));
}

/** Trouble that passes by itself (the network, a busy server): keep the last view and keep trying. Anything else is an answer. */
export function isPassing(e: unknown): boolean {
  if (!(e instanceof ApiError)) return false;
  return e.code === "network" || e.status === 0 || e.status >= 500 || e.status === 429 || e.status === 408;
}

// "hold" is a print the shop is looking at (nothing has gone wrong yet): amber. "bad" is one that could not be made: red.
export type Tone = "wait" | "go" | "done" | "hold" | "bad" | "off";
export const TONE: Record<JobStatus, Tone> = {
  awaiting_payment: "wait", awaiting_approval: "wait", approved: "go", printing: "go", completed: "done",
  failed: "bad", needs_attention: "hold", rejected: "off", cancelled: "off", expired: "off",
};

export type Facts = {
  live: boolean;
  /** Every file is sent to the printer: the one celebrated moment. */
  allDone: boolean;
  /** Declined, cancelled or run out of time: nothing to collect, so no code to say and nothing to pay. */
  calledOff: boolean;
  /** Whether to say "Say this code at the counter". */
  sayCode: boolean;
  /** "₹6", when the order is paid at the counter and there is still something to pay for. */
  payAtCounter: string | null;
  /** "Paid by UPI · ₹6" or "Paid online · ₹6", only when the server says paid. */
  paidLine: string | null;
};

export function facts(order: Order): Facts {
  const has = order.jobs.length > 0;
  const calledOff = has && order.jobs.every((j) => TONE[j.status] === "off");
  // a print the shop could not make keeps its code (the customer is sent to the counter) but asks for no money
  const nothingToPay = calledOff || (has && order.jobs.every((j) => TONE[j.status] === "off" || j.status === "failed"));
  const online = order.payment_mode === "finflow";
  const paid = online ? order.payment_status : null;
  const unpaid = paid === "pending" || paid === "failed";
  const direct = online && order.payment_rail === "upi_direct";
  const checking = direct && order.payment_claimed && paid === "pending" && order.status === "submitted";
  const amount = order.amount_paise != null ? formatMoney(order.amount_paise) : null;
  return {
    live: !isFinal(order),
    allDone: has && order.jobs.every((j) => j.status === "completed"),
    calledOff,
    sayCode: !calledOff && (!unpaid || checking),
    payAtCounter: !online && amount && !nothingToPay ? amount : null,
    paidLine: paid === "paid" ? `${direct ? "Paid by UPI" : "Paid online"}${amount ? ` · ${amount}` : ""}` : null,
  };
}

const REFUND_NOTE = { pending: "Refund on its way", refunded: "Refunded", failed: "Refund: ask at the counter" } as const;

/** The line under one file when its price is going back. On the UPI rail the shop hands the money back itself. */
export function refundNote(order: Order, job: Job): string | null {
  if (order.payment_mode !== "finflow" || !job.refund_status) return null;
  if (order.payment_rail === "upi_direct" && job.refund_status === "failed") {
    return `Collect ${job.amount_paise != null ? formatMoney(job.amount_paise) : "your money"} back at the counter`;
  }
  return REFUND_NOTE[job.refund_status];
}

export type RefundLine = { text: string; tone: "info" | "warn" | "error" };

/** Where the money is, for the whole order. */
export function refundLine(order: Order): RefundLine | null {
  if (order.payment_mode !== "finflow" || !order.refund_status) return null;
  const sum = order.refund_paise > 0 ? formatMoney(order.refund_paise) : "Your payment";
  if (order.refund_status === "pending") return { text: `${sum} is being refunded to you.`, tone: "info" };
  if (order.refund_status === "refunded") return { text: `${sum} was refunded.`, tone: "info" };
  // on the UPI rail a refund that is "failed" is not a fault: it means the shop hands the money back itself
  if (order.payment_rail === "upi_direct") {
    return { text: `${order.refund_paise > 0 ? `The shop owes you ${formatMoney(order.refund_paise)} back.` : "The shop owes you money back."} Collect it at the counter.`, tone: "warn" };
  }
  return { text: "The refund could not be completed automatically. Please ask at the counter.", tone: "error" };
}

/** Paid by UPI straight to the shop: nothing returns the money by itself, so the customer is told before cancelling. */
export function cancelQuestion(order: Order): string {
  const mayHavePaid = order.payment_mode === "finflow" && order.payment_rail === "upi_direct" && (order.payment_claimed || order.payment_status === "paid");
  return `Cancel this print request?${mayHavePaid ? " If you already paid, ask the shop to return it." : ""}`;
}

/** "The shop has until 4:35 pm to approve this.", while the shop still can. */
export function approvalLine(order: Order): string | null {
  if (order.status !== "submitted" || !order.approval_expires_at || !order.jobs.some((j) => j.status === "awaiting_approval")) return null;
  const at = new Date(order.approval_expires_at);
  if (Number.isNaN(at.getTime())) return null;
  return `The shop has until ${at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} to approve this.`;
}

/** Steps finished over all files. When it grows while the screen is open, a step has just completed. */
export function progress(order: Order): number {
  return order.jobs.reduce((sum, j) => sum + (stepsDone(j.status) ?? 0), 0);
}
