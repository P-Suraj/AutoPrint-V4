// What a UPI app hands back when the customer returns from it. Pure: no phone, no network.
//
// Android gives the app that started the payment a result code and, usually, a "response" string of
// `key=value&key=value` pairs (in the result's extras, sometimes in its data). Apps differ in the case of the
// keys, in which keys they send, and some send nothing at all. Whatever comes back is the customer's own phone
// talking: it is a claim, never proof. The shopkeeper's approval is the confirmation.

export type UpiOutcome =
  | { kind: "success"; ref: string | null }   // the UPI app said the money went
  | { kind: "pending"; ref: string | null }   // submitted: the bank has not answered yet
  | { kind: "failed" }                        // the UPI app said it did not go through
  | { kind: "cancelled" }                     // the customer backed out: cancelled and nothing said
  | { kind: "unknown" };                      // nothing we can rely on: ask the customer, never guess

/** What the launcher resolves with (expo-intent-launcher's IntentLauncherResult, loosely typed on purpose). */
export type UpiResult = { resultCode?: unknown; data?: unknown; extra?: unknown } | null | undefined;

const RESULT_CANCELED = 0;
const MAX_TEXT = 4096;       // a real answer is under 300 characters; anything longer is cut, not trusted
const MAX_KEYS = 64;
const KNOWN = ["status", "txnid", "txnref", "responsecode", "approvalrefno"] as const;
type Known = (typeof KNOWN)[number];
const isKnown = (k: string): k is Known => (KNOWN as readonly string[]).includes(k);

/** Letters and digits only, at most 40: what the payment service keeps anyway. Words that mean "none" are dropped. */
export function cleanRef(value: unknown): string | null {
  if (typeof value !== "string" && typeof value !== "number") return null;
  const s = String(value).slice(0, MAX_TEXT).replace(/[^A-Za-z0-9]/g, "").slice(0, 40);
  return s === "" || /^(null|undefined|none|na|nil)$/i.test(s) ? null : s;
}

function decode(s: string): string {
  try { return decodeURIComponent(s.replace(/\+/g, " ")); } catch { return s; }
}

function readPairs(text: string, into: Map<Known, string>): void {
  const cut = text.slice(0, MAX_TEXT);
  const body = cut.includes("?") ? cut.slice(cut.indexOf("?") + 1) : cut;
  for (const part of body.split("&").slice(0, MAX_KEYS)) {
    const eq = part.indexOf("=");
    if (eq <= 0) continue;
    const key = decode(part.slice(0, eq)).trim().toLowerCase();
    if (isKnown(key) && !into.has(key)) into.set(key, decode(part.slice(eq + 1)).trim());
  }
}

function fields(result: UpiResult): Map<Known, string> {
  const found = new Map<Known, string>();
  if (!result || typeof result !== "object") return found;
  const extra = result.extra;
  if (extra && typeof extra === "object") {
    const entries = Object.entries(extra as Record<string, unknown>).slice(0, MAX_KEYS);
    // the response string first: it is what the UPI specification asks apps to send
    for (const [k, v] of entries) if (k.toLowerCase() === "response" && typeof v === "string") readPairs(v, found);
    // some apps also (or only) put each value in its own extra
    for (const [k, v] of entries) {
      const key = k.trim().toLowerCase();
      if (isKnown(key) && !found.has(key) && (typeof v === "string" || typeof v === "number")) found.set(key, String(v).slice(0, MAX_TEXT).trim());
    }
  }
  if (typeof result.data === "string") readPairs(result.data, found);
  return found;
}

/** Turn the UPI app's answer into one of five outcomes. Never throws, whatever it is given. */
export function parseUpiResult(result: UpiResult): UpiOutcome {
  let found: Map<Known, string>;
  try { found = fields(result); } catch { return { kind: "unknown" }; }
  // the bank's own reference is the one a shopkeeper can find in his UPI app; then the app's; then ours echoed back
  const ref = cleanRef(found.get("approvalrefno")) ?? cleanRef(found.get("txnid")) ?? cleanRef(found.get("txnref"));
  const status = (found.get("status") ?? "").toLowerCase();
  if (status === "success") return { kind: "success", ref };
  if (status === "submitted" || status === "pending") return { kind: "pending", ref };
  if (status === "failure" || status === "failed") return { kind: "failed" };
  if (found.size === 0 && result && typeof result === "object" && result.resultCode === RESULT_CANCELED) return { kind: "cancelled" };
  return { kind: "unknown" };
}
