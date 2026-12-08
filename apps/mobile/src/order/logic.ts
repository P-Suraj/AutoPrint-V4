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
  awaiting_payment: "hold", awaiting_approval: "wait", approved: "go", printing: "go", completed: "done",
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
  /** "₹6", while there is still something to pay for (at the counter, or optionally by the UPI link). */
  payAtCounter: string | null;
  /** The shop takes payment online first and nothing has been paid yet: the shop has not seen this order. */
  awaitingPayment: boolean;
  /** Whether the optional UPI pay link may be offered: something to pay for, and the order still open or ready. */
  canPay: boolean;
};

export function facts(order: Order): Facts {
  const has = order.jobs.length > 0;
  const calledOff = has && order.jobs.every((j) => TONE[j.status] === "off");
  // a print the shop could not make keeps its code (the customer is sent to the counter) but asks for no money
  const awaitingPayment = has && !isFinal(order) && order.jobs.every((j) => j.status === "awaiting_payment");
  const nothingToPay = calledOff || (has && order.jobs.every((j) => TONE[j.status] === "off" || j.status === "failed"));
  const amount = order.amount_paise != null && order.amount_paise > 0 ? formatMoney(order.amount_paise) : null;
  return {
    live: !isFinal(order),
    allDone: has && order.jobs.every((j) => j.status === "completed"),
    calledOff,
    awaitingPayment,
    sayCode: !calledOff && !awaitingPayment,
    payAtCounter: amount && !nothingToPay && !awaitingPayment ? amount : null,
    canPay: !!amount && !awaitingPayment && !nothingToPay && has && order.status !== "cancelled" && order.status !== "expired",
  };
}

/** Asked before cancelling. */
export const CANCEL_QUESTION = "Cancel this print request? If you already paid by UPI, ask the shop to return it.";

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

export type Headline = { text: string; tone: "wait" | "go" | "done" | "hold" | "off" };

/** One line for the whole order, at the top of the screen. The words of each file below stay the server's own. */
export function headline(order: Order): Headline {
  const js = order.jobs;
  if (js.length === 0) return { text: "Not sent yet", tone: "wait" };
  if (js.every((j) => j.status === "completed")) return { text: "Ready to collect", tone: "done" };
  if (js.every((j) => TONE[j.status] === "off")) return { text: "Not printed", tone: "off" };
  if (js.some((j) => j.status === "awaiting_payment")) return { text: "Waiting for your payment", tone: "hold" };
  if (js.some((j) => j.status === "needs_attention" || j.status === "failed")) return { text: "The shop is checking", tone: "hold" };
  if (js.some((j) => j.status === "approved" || j.status === "printing")) return { text: "At the printer", tone: "go" };
  if (js.some((j) => j.status === "awaiting_approval")) return { text: "Waiting for the shop", tone: "wait" };
  return { text: "Sent to printer", tone: "done" };
}

/** Only a Razorpay payment page is ever opened: https, on rzp.io or razorpay.com (or a subdomain of either). */
export function isPayUrl(url: string | null | undefined): url is string {
  if (!url) return false;
  let u: URL;
  try { u = new URL(url); } catch { return false; }
  if (u.protocol !== "https:" || u.username || u.password) return false;
  const h = u.hostname.toLowerCase();
  return ["rzp.io", "razorpay.com"].some((d) => h === d || h.endsWith(`.${d}`));
}

/** "Pay before 4:35 pm", or null when there is no usable time. */
export function payByLine(payBy: string | null | undefined): string | null {
  if (!payBy) return null;
  const at = new Date(payBy);
  if (Number.isNaN(at.getTime())) return null;
  return `Pay before ${at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} or this request will be cancelled.`;
}
