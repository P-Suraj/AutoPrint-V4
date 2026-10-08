// The two calls the app makes to the payment service (FinFlow V2, SPEC.md section 5.2). They need no key:
// whoever holds the pay address is the customer. The address comes from `api.payOrder` and is never logged.
import { ApiError } from "../api";

export const PAY_TIMEOUT_MS = 20_000;
const MAX_ADDRESS = 2048;

/**
 * The pay address without a query or a trailing slash, or null when it is not a plain http(s) address.
 * Anything else (a file, a script, another app's scheme) is refused before it is used for anything.
 */
export function payBase(checkoutUrl: unknown): string | null {
  if (typeof checkoutUrl !== "string" || checkoutUrl.length > MAX_ADDRESS || /[\s<>"'\\]/.test(checkoutUrl)) return null;
  if (!/^https?:\/\/[A-Za-z0-9.-]+(:\d{1,5})?(\/|$)/.test(checkoutUrl)) return null;
  return checkoutUrl.split(/[?#]/)[0].replace(/\/+$/, "");
}

/** Only a UPI payment address may be handed to the phone to open. */
export function isUpiUri(uri: unknown): uri is string {
  return typeof uri === "string" && uri.startsWith("upi://pay?") && uri.length <= MAX_ADDRESS && !/\s/.test(uri);
}

export type PayDetails = {
  /** created (can be paid), claimed (the customer said paid), captured (the shop confirmed), voided, expired */
  status: string;
  amount_paise: number | null;
  /** The `upi://pay?...` address. Only while the payment is `created`, and only when it really is one. */
  upi_uri: string | null;
};

const NOT_REACHED = "Could not reach the payment service. Check your connection and try again.";
const NOT_OPEN = "This payment is no longer open.";
const TOO_OFTEN = "Too many tries. Wait a minute and try again.";
const WENT_WRONG = "Something went wrong with the payment. Please try again.";

async function ask(url: string, init: RequestInit): Promise<Response> {
  const stop = new AbortController();
  const t = setTimeout(() => stop.abort(), PAY_TIMEOUT_MS);
  try {
    return await fetch(url, { ...init, signal: stop.signal });
  } catch {
    throw new ApiError("network", NOT_REACHED);
  } finally {
    clearTimeout(t);
  }
}

function refuse(response: Response): never {
  if (response.status === 404) throw new ApiError("payment_not_found", NOT_OPEN, 404);
  if (response.status === 429) throw new ApiError("too_many_requests", TOO_OFTEN, 429);
  throw new ApiError("payment_service", WENT_WRONG, response.status);
}

async function body(response: Response): Promise<Record<string, unknown>> {
  try {
    const v: unknown = await response.json();
    if (v && typeof v === "object" && !Array.isArray(v)) return v as Record<string, unknown>;
  } catch { /* not JSON: the same as a wrong answer */ }
  throw new ApiError("payment_service", WENT_WRONG, response.status);
}

function base(checkoutUrl: string): string {
  const b = payBase(checkoutUrl);
  if (!b) throw new ApiError("bad_address", WENT_WRONG);
  return b;
}

/** `GET {checkout_url}/details`: what the pay page shows, as data. Reading changes nothing. */
export async function getDetails(checkoutUrl: string): Promise<PayDetails> {
  const response = await ask(`${base(checkoutUrl)}/details`, { method: "GET", headers: { Accept: "application/json" } });
  if (!response.ok) refuse(response);
  const v = await body(response);
  if (typeof v.status !== "string") throw new ApiError("payment_service", WENT_WRONG, response.status);
  return {
    status: v.status,
    amount_paise: typeof v.amount_paise === "number" && Number.isSafeInteger(v.amount_paise) ? v.amount_paise : null,
    upi_uri: v.status === "created" && isUpiUri(v.upi_uri) ? v.upi_uri : null,
  };
}

/**
 * `POST {checkout_url}/claimed`: "I have paid", said for the customer. It only ever moves `created` to `claimed`.
 * `upiRef` is whatever the UPI app handed back; it is the customer's claim, not proof. Answers the payment's status.
 */
export async function claimPaid(checkoutUrl: string, upiRef?: string | null): Promise<string> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const init: RequestInit = { method: "POST", headers };
  if (upiRef) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify({ upi_ref: upiRef });
  }
  const response = await ask(`${base(checkoutUrl)}/claimed`, init);
  if (!response.ok) refuse(response);
  const v = await body(response);
  if (typeof v.status !== "string") throw new ApiError("payment_service", WENT_WRONG, response.status);
  return v.status;
}
