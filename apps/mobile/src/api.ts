// The only place the app talks to the AutoPrint server. Same shape and names as the website's client
// (apps/web/src/api.ts). Types come from the generated contract (contracts/clients/ts/schema.d.ts) as a
// type-only import, so a contract change is a compile error and the bundler never needs that file.
import createClient from "openapi-fetch";
import { File, UploadTask } from "expo-file-system";
import type { components, paths } from "../../../contracts/clients/ts/schema";

export type Schemas = components["schemas"];

/** Where the server is. Set EXPO_PUBLIC_API_URL to use a server on your own PC (see README.md). */
export const API_URL = (process.env.EXPO_PUBLIC_API_URL || "https://autoprint-v4.vercel.app").replace(/\/+$/, "");

// A request that gets no answer (a phone that changed network, a sleeping connection) must end by itself:
// without this the order screen would wait on it for ever instead of trying again.
export const REQUEST_TIMEOUT_MS = 40_000;
function fetchWithTimeout(request: Request): Promise<Response> {
  const stop = new AbortController();
  const t = setTimeout(() => stop.abort(), REQUEST_TIMEOUT_MS);
  return fetch(request, { signal: stop.signal }).finally(() => clearTimeout(t));
}

const client = createClient<paths>({ baseUrl: API_URL, fetch: fetchWithTimeout });

/** An error from the API, or from the network. `code` comes from the server's error catalog. */
export class ApiError extends Error {
  constructor(public code: string, message: string, public status = 0) {
    super(message);
  }
}

/** The sentence to show for anything caught. Use it with `<Note tone="error">`. */
export function errorMessage(e: unknown): string {
  return e instanceof ApiError ? e.message : "Something went wrong. Please try again.";
}

type Result<T> = { data?: T; error?: unknown; response: Response };

function unwrap<T>(r: Result<T>): T {
  if (r.data !== undefined) return r.data;
  const body = r.error as { error?: { code?: string; message?: string } } | undefined;
  const e = body?.error;
  throw new ApiError(e?.code ?? "unknown", e?.message ?? "Something went wrong. Please try again.", r.response?.status ?? 0);
}

/** Network failure (offline, DNS, blocked): never shown as success, never replaced with fake data. */
async function call<T>(fn: () => Promise<Result<T>>): Promise<T> {
  try {
    return unwrap(await fn());
  } catch (e) {
    if (e instanceof ApiError) throw e;
    throw new ApiError("network", "Could not reach AutoPrint. Check your connection and try again.");
  }
}

export const api = {
  getShop: (code: string) => call(() => client.GET("/v1/shops/{shop_code}", { params: { path: { shop_code: code } } })),
  getRates: (code: string) => call(() => client.GET("/v1/shops/{shop_code}/rates", { params: { path: { shop_code: code } } })),
  createOrder: (code: string) => call(() => client.POST("/v1/shops/{shop_code}/orders", { params: { path: { shop_code: code } } })),
  registerDocument: (orderId: string, secret: string, body: Schemas["RegisterDocumentRequest"]) =>
    call(() => client.POST("/v1/orders/{order_id}/documents", { params: { path: { order_id: orderId }, header: { "x-order-secret": secret } }, body })),
  finalizeDocument: (orderId: string, documentId: string, secret: string) =>
    call(() => client.POST("/v1/orders/{order_id}/documents/{document_id}/finalize",
      { params: { path: { order_id: orderId, document_id: documentId }, header: { "x-order-secret": secret } } })),
  createQuote: (orderId: string, secret: string, body: Schemas["CreateQuoteRequest"]) =>
    call(() => client.POST("/v1/orders/{order_id}/quote", { params: { path: { order_id: orderId }, header: { "x-order-secret": secret } }, body })),
  submitOrder: (orderId: string, secret: string, quoteId: string) =>
    call(() => client.POST("/v1/orders/{order_id}/submit", { params: { path: { order_id: orderId }, header: { "x-order-secret": secret } }, body: { quote_id: quoteId } })),
  cancelOrder: (orderId: string, secret: string) =>
    call(() => client.POST("/v1/orders/{order_id}/cancel", { params: { path: { order_id: orderId }, header: { "x-order-secret": secret } } })),
  getOrder: (orderId: string, secret: string) =>
    call(() => client.GET("/v1/orders/{order_id}", { params: { path: { order_id: orderId }, header: { "x-order-secret": secret } } })),
  // Shops that take payment online first (Razorpay): the page to pay on. Safe to call again (the same payment continues).
  payOrder: (orderId: string, secret: string) =>
    call(() => client.POST("/v1/orders/{order_id}/pay", { params: { path: { order_id: orderId }, header: { "x-order-secret": secret } } })),
  // The optional "Pay ₹X by UPI" of a sent order (H-33): the shop's UPI ID and a upi:// link, only while the shop has
  // the link switched on and the order is open. Read-only: AutoPrint records nothing about a payment.
  payInfo: (orderId: string) =>
    call(() => client.GET("/v1/pay/{order_id}", { params: { path: { order_id: orderId } } })),
};

/**
 * Upload a chosen file with a raw PUT to the signed address the server gave (`upload_url`, `upload_headers`).
 * The phone's own uploader reads the file from disk, so a 25 MB PDF never passes through JavaScript memory.
 * Never multipart: V3 sent multipart to a raw upload address and the stored file was not a PDF.
 *
 * `uri` is what the document picker returns (`assets[0].uri`). `onProgress` gets a fraction from 0 to 1.
 * Pass an AbortSignal to stop it (the customer removed the file, or left the screen).
 */
export const UPLOAD_STALL_MS = 60_000;
export async function uploadFile(
  uri: string, uploadUrl: string, headers: Record<string, string>,
  onProgress?: (fraction: number) => void, signal?: AbortSignal,
): Promise<void> {
  // A big file on a slow connection may take minutes, so there is no overall time limit; but an upload that
  // has sent nothing for a minute has lost its connection and is stopped, so the customer can try again.
  const stop = new AbortController();
  const cancel = () => stop.abort();
  if (signal?.aborted) cancel();
  signal?.addEventListener("abort", cancel);
  let stall: ReturnType<typeof setTimeout> | undefined;
  const alive = () => { clearTimeout(stall); stall = setTimeout(cancel, UPLOAD_STALL_MS); };
  let status: number;
  try {
    const task = new UploadTask(new File(uri), uploadUrl, {
      httpMethod: "PUT",
      headers,
      signal: stop.signal,
      sessionType: "foreground",
      onProgress: ({ bytesSent, totalBytes }) => {
        alive();
        if (onProgress && totalBytes > 0) onProgress(Math.min(1, bytesSent / totalBytes));
      },
    });
    alive();
    status = (await task.uploadAsync()).status;
  } catch {
    throw new ApiError("network", "The upload was interrupted. Check your connection and try again.");
  } finally {
    clearTimeout(stall);
    signal?.removeEventListener("abort", cancel);
  }
  if (status < 200 || status >= 300) throw new ApiError("upload_failed", "The upload did not complete. Please try again.", status);
}
