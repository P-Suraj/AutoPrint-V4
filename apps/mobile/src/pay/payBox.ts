// What the payment card of the order screen shows. Pure: the server's order plus the little the phone knows.
// The server's word always comes first; the phone's own state only fills the minutes in which the server
// cannot know yet (the UPI app is open, or has just answered). The cases and their order are the website's
// (apps/web/src/pages/OrderPage.tsx, `payBox`), with the app's own steps added for the UPI rail.
import type { Schemas } from "../api";
import { formatMoney } from "../ui";
import type { PayLocal } from "./flow";

type Order = Schemas["OrderView"];

export const WORDS = {
  shopSees: "The shop approves your print once it sees the money.",
  checking: "The shop is checking your payment.",
  appFailed: "The payment did not go through. Nothing was taken.",
  serverFailed: "Payment did not go through. Try again.",
  ask: "Did the payment go through?",
  askWhy: "Your UPI app did not tell us.",
  yes: "Yes, I paid",
  no: "No, try again",
  unsent: "The shop has not been told you paid.",
  tellAgain: "Tell the shop again",
  alreadyPaid: "I already paid",
  confirming: "Confirming your payment. Do not pay again.",
  unconfirmed: "Not confirmed yet. If money left your account it will be confirmed or returned automatically.",
  returnIt: "If you paid, show the payment at the counter and the shop will return it.",
  notConfirmed: "The shop did not confirm your payment. ",
  tooLate: "Payment was not completed in time. Start a new order.",
  tooLatePaid: " If you did pay, show the payment at the counter.",
} as const;

export type PayBox =
  | { kind: "none" }
  /** The amount, one pay button and the time left. `note` is one line above the button. */
  | { kind: "pay"; label: string; amountPaise: number | null; hint: string; busy: boolean; note: string | null; noteTone: "error" | "info"; alreadyPaid: boolean }
  /** The UPI app did not answer: the customer is asked, in place. */
  | { kind: "ask"; busy: boolean }
  /** The customer paid but the payment service could not be told: only "try again", never a second payment. */
  | { kind: "unsent"; busy: boolean }
  /** Told the shop just now, on this screen. Deliberately not "Payment successful": the phone's word is not proof. */
  | { kind: "said"; title: string }
  /** The server says the customer has said paid and the shop has not answered yet. */
  | { kind: "checking" }
  /** Back from a payment service that confirms by itself: wait, do not offer to pay again yet. */
  | { kind: "confirming" }
  | { kind: "text"; text: string };

export type PayPhone = PayLocal & {
  /** The customer came back from the pay page (the in-app browser closed, or the app was opened by its link). Proves nothing. */
  returned: boolean;
  /** The first minute after coming back on a rail that confirms by itself. */
  confirming: boolean;
};

export function minutesLeft(payBy: string | null | undefined, now: number): number {
  if (!payBy) return 0;
  const left = Math.ceil((new Date(payBy).getTime() - now) / 60_000);
  return Number.isFinite(left) ? left : 0;
}

export function payBox(order: Order, phone: PayPhone, now: number): PayBox {
  if (order.payment_mode !== "finflow") return { kind: "none" };
  const paid = order.payment_status;
  const open = order.status === "submitted";
  const direct = order.payment_rail === "upi_direct";
  const claimed = direct && order.payment_claimed;
  const amount = order.amount_paise != null ? formatMoney(order.amount_paise) : null;
  const left = minutesLeft(order.pay_by, now);
  const within = left > 0 ? `Pay within ${left} min. ` : "";

  const button = (note: string | null = null, noteTone: "error" | "info" = "error"): PayBox => ({
    kind: "pay",
    label: amount ? `Pay ${amount}${direct ? " by UPI" : ""}` : direct ? "Pay by UPI" : "Pay",
    amountPaise: order.amount_paise,
    hint: within + (direct ? "Your UPI app opens with the amount filled in." : "The shop sees your request once it is paid."),
    busy: phone.busy,
    note, noteTone,
    alreadyPaid: direct && phone.backedOut && !phone.busy,
  });

  if (claimed && paid === "pending" && open) {
    return phone.stage === "said" ? { kind: "said", title: amount ? `Paid ${amount}. The shop is confirming.` : "Paid. The shop is confirming." } : { kind: "checking" };
  }
  if (claimed && paid === "pending") return { kind: "none" };          // said paid, and the order is over: the lines below it say the rest
  if (claimed && paid === "failed" && !open) {
    // the shop rejected, nobody answered in time, or the customer cancelled after saying paid
    return { kind: "text", text: (order.status === "cancelled" ? "" : WORDS.notConfirmed) + WORDS.returnIt };
  }
  if (direct && paid === "pending" && open) {
    // the minutes the server cannot know about: the UPI app is open or has just answered
    if (phone.stage === "said") return { kind: "said", title: amount ? `Paid ${amount}. The shop is confirming.` : "Paid. The shop is confirming." };
    if (phone.stage === "ask") return { kind: "ask", busy: phone.busy };
    if (phone.stage === "unsent") return { kind: "unsent", busy: phone.busy };
    return button(phone.appFailed ? WORDS.appFailed : null);
  }
  if (paid === "pending" && phone.returned && !direct) {
    if (phone.confirming) return { kind: "confirming" };
    return open ? button(WORDS.unconfirmed, "info") : { kind: "text", text: WORDS.unconfirmed };
  }
  if (paid === "pending" && open) return button();
  if (paid === "failed") {
    if (open) return button(WORDS.serverFailed);
    if (order.status === "cancelled") return { kind: "none" };         // the customer cancelled before paying: nothing ran out
    return { kind: "text", text: WORDS.tooLate + (direct ? WORDS.tooLatePaid : "") };
  }
  return { kind: "none" };
}
