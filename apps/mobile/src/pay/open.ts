// A small mark on the phone: "a UPI app was opened for this order and has not answered yet".
// If Android closes our app while the customer is in the UPI app, the answer is lost; with this mark the order
// screen asks "Did the payment go through?" when it is opened again instead of showing a bare pay button.
// It holds a time and nothing else: no address, no amount, no secret. Never throws.
import AsyncStorage from "@react-native-async-storage/async-storage";

export const OPEN_FOR_MS = 30 * 60_000;      // a payment can be paid for about 20 minutes
const key = (orderId: string) => `ap.pay.${orderId.replace(/[^A-Za-z0-9._-]/g, "_")}`;

export async function markOpen(orderId: string): Promise<void> {
  try { await AsyncStorage.setItem(key(orderId), String(Date.now())); } catch { /* only a convenience */ }
}

export async function clearOpen(orderId: string): Promise<void> {
  try { await AsyncStorage.removeItem(key(orderId)); } catch { /* nothing to do */ }
}

export async function wasOpen(orderId: string): Promise<boolean> {
  try {
    const at = Number(await AsyncStorage.getItem(key(orderId)));
    return Number.isFinite(at) && at > 0 && Date.now() - at < OPEN_FOR_MS && Date.now() >= at;
  } catch { return false; }
}
