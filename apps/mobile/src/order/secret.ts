// The order's secret, as the order screen reads it. On a phone this is `loadSecret` (the keystore) and nothing else.
//
// The web build (only a way to look at screens on the PC, see README) has no keystore: expo-secure-store is empty
// there, so `loadSecret` always answers null and the screen could never be opened. For the web build only, a secret
// put into the tab's sessionStorage under the same key name is read instead. No phone ever takes this path.
import { Platform } from "react-native";
import { loadSecret } from "../store";

export async function orderSecret(orderId: string): Promise<string | null> {
  const kept = await loadSecret(orderId);
  if (kept !== null || Platform.OS !== "web") return kept;
  try {
    const tab = (globalThis as { sessionStorage?: { getItem(k: string): string | null } }).sessionStorage;
    return tab?.getItem(`ap.order.${orderId.replace(/[^A-Za-z0-9._-]/g, "_")}`) ?? null;
  } catch { return null; }
}
