// The payment of one order, for the order screen: the real phone behind `createPayFlow`, and what the website's
// order page does after the customer comes back from a pay page (ask the server to check, wait before offering
// to pay again). The screen renders `payBox(order, phone, now)` and calls `pay`, `tell` and `notPaid`.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppState, Platform } from "react-native";
import * as IntentLauncher from "expo-intent-launcher";
import * as WebBrowser from "expo-web-browser";
import { ApiError, api, type Schemas } from "../api";
import { haptic } from "../ui";
import { claimPaid, getDetails } from "./finflow";
import { OPEN_FAILED, PAY_START, createPayFlow, type PayLocal } from "./flow";
import { clearOpen, markOpen, wasOpen } from "./open";
import type { PayPhone } from "./payBox";

// The website's numbers. Back from a pay page the server is asked to check with the payment service: once, then at
// most this often while nothing is confirmed. For the first minute there is no pay button, so nobody pays twice
// while a payment that did go through is still on its way to us.
export const PAYMENT_REFRESH_MS = 30_000;
export const CONFIRM_MS = 60_000;
const VIEW = "android.intent.action.VIEW";

type Order = Schemas["OrderView"];

export type PaymentArgs = {
  orderId: string;
  secret: string | null | undefined;
  order: Order | undefined;
  /** Read the order again. */
  refresh: () => Promise<unknown>;
  /** The screen was opened by the pay page's "Back to my order" link (`?from=payment`). */
  cameBack: boolean;
};

export type Payment = PayPhone & { pay: () => void; tell: () => void; notPaid: () => void };

export function usePayment({ orderId, secret, order, refresh, cameBack }: PaymentArgs): Payment {
  const [local, setLocal] = useState<PayLocal>(PAY_START);
  // Coming back proves nothing: only the server's `payment_status` says "paid". It only tells this screen to have the
  // server check, and (where a payment service confirms by itself) to wait a moment before offering to pay again.
  const [returnedAt, setReturnedAt] = useState<number | null>(() => (cameBack ? Date.now() : null));
  const [confirming, setConfirming] = useState(cameBack);
  const alive = useRef(true);
  const latest = useRef({ order, refresh });
  latest.current = { order, refresh };
  const browserOpen = useRef(false);
  const askedAt = useRef(0);               // when the server was last asked to check the payment

  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

  const back = useCallback(() => {
    askedAt.current = 0;
    if (alive.current) setReturnedAt(Date.now());
    void latest.current.refresh().then(undefined, () => undefined);
  }, []);

  const flow = useMemo(() => createPayFlow({
    platform: Platform.OS,
    order: () => ({ rail: latest.current.order?.payment_rail, amountPaise: latest.current.order?.amount_paise ?? null }),
    payOrder: () => {
      if (!secret) throw new ApiError("no_secret", OPEN_FAILED);
      return api.payOrder(orderId, secret);
    },
    getDetails,
    claimPaid,
    launchUpi: (uri) => IntentLauncher.startActivityAsync(VIEW, { data: uri }),
    openBrowser: async (url) => {
      browserOpen.current = true;
      let result: { type: string };
      try {
        result = await WebBrowser.openBrowserAsync(url);
      } catch {
        browserOpen.current = false;
        throw new ApiError("no_browser", OPEN_FAILED);
      }
      // iPhone answers when the browser is closed. Android answers at once ("opened"): there the app coming back
      // to the front is the browser closing (the listener below).
      if (result.type !== "opened" && browserOpen.current) { browserOpen.current = false; back(); }
    },
    settle: back,
    markOpen: () => markOpen(orderId),
    clearOpen: () => clearOpen(orderId),
    wasOpen: () => wasOpen(orderId),
    refresh: () => latest.current.refresh(),
    haptic,
    set: (patch) => { if (alive.current) setLocal((was) => ({ ...was, ...patch })); },
  }), [orderId, secret, back]);

  // a UPI app was opened for this order and never answered (Android closed our app meanwhile): ask
  useEffect(() => { if (secret) void flow.resume(); }, [flow, secret]);

  useEffect(() => {
    const sub = AppState.addEventListener("change", (state) => {
      if (state === "active" && browserOpen.current) { browserOpen.current = false; back(); }
    });
    return () => sub.remove();
  }, [back]);

  useEffect(() => {
    if (returnedAt === null) return;
    setConfirming(true);
    const t = setTimeout(() => setConfirming(false), CONFIRM_MS);
    return () => clearTimeout(t);
  }, [returnedAt]);

  // Back from the pay page and nothing confirmed yet: the server asks the payment service. Once now, then every
  // 30 seconds, never more often. Paid by UPI straight to the shop: no payment service will ever confirm anything,
  // the shopkeeper does; so the server is asked once (a lost "I have paid" is found that way) and not again.
  const unconfirmed = returnedAt !== null && order?.payment_mode === "finflow" && order.payment_status === "pending";
  const once = order?.payment_rail === "upi_direct";
  useEffect(() => {
    if (!unconfirmed || !secret) return;
    let on = true;
    const ask = async () => {
      if (AppState.currentState === "background" || Date.now() - askedAt.current < PAYMENT_REFRESH_MS - 1000) return;
      if (once && askedAt.current) return;
      askedAt.current = Date.now();
      try {
        const r = await api.refreshPayment(orderId, secret);
        if (on && (once || r.payment_status !== "pending")) void latest.current.refresh().then(undefined, () => undefined);
      } catch { /* nothing to show: the order itself is still asked for, and that answer is the one that counts */ }
    };
    void ask();
    const t = once ? undefined : setInterval(ask, PAYMENT_REFRESH_MS);
    return () => { on = false; if (t) clearInterval(t); };
  }, [unconfirmed, once, orderId, secret, returnedAt]);

  // once the server knows (said paid, paid, or the order is over) the mark on the phone has done its work
  const settled = !!order && (order.payment_claimed || order.payment_status !== "pending" || order.status !== "submitted");
  useEffect(() => { if (settled) void clearOpen(orderId); }, [settled, orderId]);

  return {
    ...local, returned: returnedAt !== null, confirming,
    pay: () => { void flow.pay(); }, tell: () => { void flow.tell(); }, notPaid: () => { void flow.notPaid(); },
  };
}
