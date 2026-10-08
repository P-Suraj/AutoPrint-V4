// Asking the server about one order this phone sent. The website's rule (apps/web/src/orders.tsx): an order the
// server no longer has is dropped from the phone; a server that could not be reached changes nothing.
import { ApiError, api, type Schemas } from "../api";
import { forgetOrder, loadSecret } from "../store";

export type OrderView = Schemas["OrderView"];
/** "gone": the server does not have it (or its key is no longer on this phone), and it has been forgotten. */
export type OrderSeen = OrderView | "gone";

/** Home's own cache names, so they can never collide with what the shop and order screens keep. */
export const orderKey = (orderId: string) => ["home", "order", orderId] as const;
export const ORDERS_KEY = ["home", "order"] as const;

const FINAL = new Set<OrderView["status"]>(["closed", "cancelled", "expired"]);
/** Nothing more will happen to it: the customer may remove it from the list. */
export const isFinished = (view: OrderView) => FINAL.has(view.status);

export async function checkOrder(orderId: string): Promise<OrderSeen> {
  const secret = await loadSecret(orderId);
  if (!secret) { await forgetOrder(orderId); return "gone"; }
  try {
    return await api.getOrder(orderId, secret);
  } catch (e) {
    if (e instanceof ApiError && e.code === "order_not_found") { await forgetOrder(orderId); return "gone"; }
    throw e;
  }
}

/** The line under an order's code: what the server last said, in its own words. */
export function orderLine(seen: OrderView | undefined, failed: boolean): string {
  if (seen) return seen.jobs[0]?.customer_message ?? "Tap to open.";
  return failed ? "Could not check the status just now. Tap to open." : "Checking";
}
