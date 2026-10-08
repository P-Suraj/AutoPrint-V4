// Paying, step by step, with everything it touches handed in (`PayDeps`), so it can be tested without a phone.
// `usePayment` gives it the real things.
//
// On the UPI rail the money goes from the customer's UPI app straight to the shop. Nobody but the shopkeeper sees
// it arrive, so the most this flow ever says is "the customer says paid". Rules it keeps:
//   - one payment at a time: a second press while one is under way does nothing;
//   - an answer from the UPI app is used as it is; no answer is never read as paid or as not paid: the customer is asked;
//   - only an http(s) pay address and a `upi://pay?` address are ever opened (checked in finflow.ts);
//   - nothing here logs an address, a reference or the order secret.
import { ApiError } from "../api";
import { payBase, type PayDetails } from "./finflow";
import { parseUpiResult, type UpiResult } from "./upiResponse";

export type PayLocal = {
  /** ready: the pay button. ask: "Did the payment go through?". unsent: paid, but the shop could not be told. said: the shop has been told. */
  stage: "ready" | "ask" | "unsent" | "said";
  /** Something is under way: the button that started it spins and ignores presses. */
  busy: boolean;
  /** The UPI app itself said the payment failed. */
  appFailed: boolean;
  /** The customer came back from the UPI app without paying (as far as the phone could tell). */
  backedOut: boolean;
  error: string | null;
};

export const PAY_START: PayLocal = { stage: "ready", busy: false, appFailed: false, backedOut: false, error: null };
export const OPEN_FAILED = "Could not open the payment. Please try again.";
export const TELL_FAILED = "Could not tell the shop. Check your connection and try again.";

export type PayDeps = {
  /** "android", "ios" or "web". */
  platform: string;
  /** The order as it is now: how the shop is paid, and the amount the server expects. */
  order: () => { rail: string | null | undefined; amountPaise: number | null };
  payOrder: () => Promise<{ checkout_url: string }>;
  getDetails: (checkoutUrl: string) => Promise<PayDetails>;
  claimPaid: (checkoutUrl: string, upiRef: string | null) => Promise<string>;
  /** Opens the customer's UPI apps and resolves with what the chosen one handed back. Rejects when none can be opened. */
  launchUpi: (upiUri: string) => Promise<UpiResult>;
  /** Opens the pay page in the in-app browser. What happens when it closes is the caller's business (usePayment). */
  openBrowser: (checkoutUrl: string) => Promise<void>;
  /** The payment moved on without us (already said paid, or closed): have the server check once and read the order again. */
  settle: () => void;
  markOpen: () => Promise<void>;
  clearOpen: () => Promise<void>;
  wasOpen: () => Promise<boolean>;
  /** Read the order again. */
  refresh: () => Promise<unknown>;
  haptic: (kind: "success" | "warning") => void;
  set: (patch: Partial<PayLocal>) => void;
};

const words = (e: unknown, otherwise: string) => (e instanceof ApiError ? e.message : otherwise);
const MOVED_ON = ["payment_too_late", "payment_not_needed", "payment_not_found"];

export function createPayFlow(d: PayDeps) {
  let paying = false;
  let telling = false;
  let checkout: string | null = null;      // the pay address of this payment, kept in memory only
  let ref: string | null = null;           // the reference the UPI app gave, if any

  const reread = () => d.refresh().then(() => undefined, () => undefined);

  async function address(): Promise<string> {
    const r = await d.payOrder();          // asking again continues the same payment; the server says so if it is too late
    if (!payBase(r.checkout_url)) throw new ApiError("bad_address", OPEN_FAILED);
    checkout = r.checkout_url;
    return r.checkout_url;
  }

  /** "I have paid", said for the customer. Used after the UPI app's answer, after "Yes, I paid", and to try again. */
  async function tell(): Promise<void> {
    if (telling) return;
    telling = true;
    d.set({ busy: true, error: null });
    try {
      const status = await d.claimPaid(checkout ?? (await address()), ref);
      await d.clearOpen();
      const told = status === "claimed" || status === "captured";
      // any other status means the payment was closed meanwhile: the order, read again, says what happened
      d.set({ stage: told ? "said" : "ready", busy: false, appFailed: false, backedOut: false });
      if (told) d.haptic("success");
      await reread();
    } catch (e) {
      d.set({ stage: "unsent", busy: false, error: words(e, TELL_FAILED) });
      void reread();
    } finally {
      telling = false;
    }
  }

  /** The pay button. */
  async function pay(): Promise<void> {
    if (paying || telling) return;
    paying = true;
    d.set({ stage: "ready", busy: true, appFailed: false, backedOut: false, error: null });
    try {
      const url = await address();
      const { rail, amountPaise } = d.order();
      // iPhone later: a UPI app on iOS hands nothing back to the app that opened it, so every phone that is not
      // Android gets the pay page in the in-app browser (a QR code and its own "I have paid").
      if (rail === "upi_direct" && d.platform === "android") {
        const details = await d.getDetails(url);
        if (details.status !== "created") {          // already said paid, confirmed, or closed: nothing to open
          d.settle();
          d.set({ busy: false });
          return;
        }
        // an amount that is not the order's is never opened by itself: the pay page shows what is being asked
        const sameAmount = amountPaise === null || details.amount_paise === amountPaise;
        if (details.upi_uri && sameAmount) {
          await d.markOpen();
          let result: UpiResult;
          try {
            result = await d.launchUpi(details.upi_uri);
          } catch {                                  // no UPI app on this phone, or it could not be opened
            await d.clearOpen();
            await d.openBrowser(url);
            d.set({ busy: false });
            return;
          }
          const outcome = parseUpiResult(result);
          if (outcome.kind === "success" || outcome.kind === "pending") {
            ref = outcome.ref;
            await tell();
          } else if (outcome.kind === "failed") {
            await d.clearOpen();
            d.set({ busy: false, appFailed: true });
            d.haptic("warning");
          } else if (outcome.kind === "cancelled") {
            await d.clearOpen();
            d.set({ busy: false, backedOut: true });
          } else {
            d.set({ stage: "ask", busy: false });    // the mark stays: the question survives the app being closed
          }
          return;
        }
      }
      await d.openBrowser(url);
      d.set({ busy: false });
    } catch (e) {
      d.set({ busy: false, error: words(e, OPEN_FAILED) });
      if (e instanceof ApiError && MOVED_ON.includes(e.code)) void reread();   // the order has moved on: show it
    } finally {
      paying = false;
    }
  }

  /** "No, try again". */
  async function notPaid(): Promise<void> {
    if (paying || telling) return;
    await d.clearOpen();
    d.set({ stage: "ready", error: null, appFailed: false, backedOut: false });
  }

  /** The screen was opened: if a UPI app was opened for this order and never answered, ask. */
  async function resume(): Promise<void> {
    const open = await d.wasOpen();
    if (open && !paying && !telling) d.set({ stage: "ask" });
  }

  return { pay, tell, notPaid, resume };
}
