// What the app keeps on the phone. The same meaning as the website's store (apps/web/src/store.ts):
// an order's secret is the customer's only key to it, so it lives in the phone's keystore (SecureStore),
// never in plain storage. The two small lists (recent shops, orders sent from this phone) are in AsyncStorage.
// Every function is async and never throws: when storage fails the app carries on without the shortcut.
import AsyncStorage from "@react-native-async-storage/async-storage";
import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";

// The web build exists only to look at screens on a PC (README.md); it has no keystore, so there the secret is
// kept in the browser's storage. Phones always use SecureStore.
const vault = Platform.OS === "web"
  ? {
    setItemAsync: async (k: string, v: string) => { globalThis.localStorage?.setItem(k, v); },
    getItemAsync: async (k: string) => globalThis.localStorage?.getItem(k) ?? null,
    deleteItemAsync: async (k: string) => { globalThis.localStorage?.removeItem(k); },
  }
  : SecureStore;

// SecureStore keys may hold only letters, digits, ".", "-" and "_". An order id is a UUID, so this is safe;
// anything else is replaced so a damaged link can never make the call throw.
const key = (orderId: string) => `ap.order.${orderId.replace(/[^A-Za-z0-9._-]/g, "_")}`;

export async function saveSecret(orderId: string, secret: string): Promise<void> {
  try { await vault.setItemAsync(key(orderId), secret); } catch { /* the order screen will say it cannot open the order */ }
}

export async function loadSecret(orderId: string): Promise<string | null> {
  try { return await vault.getItemAsync(key(orderId)); } catch { return null; }
}

export async function forgetSecret(orderId: string): Promise<void> {
  try { await vault.deleteItemAsync(key(orderId)); } catch { /* nothing to do */ }
}

// ---- the way back to an order: the orders this phone has SENT and can still open, newest first.
// Not a history: an entry is dropped as soon as the server says the order is gone, and only a handful are kept.
const ORDERS = "ap.orders";
const MAX_ORDERS = 5;
export type SavedOrder = { id: string; code: string; shopCode: string; shopName: string };

const isOrder = (o: unknown): o is SavedOrder => {
  const v = o as Partial<SavedOrder> | null;
  return !!v && typeof v.id === "string" && typeof v.code === "string" && typeof v.shopCode === "string" && typeof v.shopName === "string";
};

async function readList(name: string): Promise<unknown[]> {
  try {
    const v: unknown = JSON.parse((await AsyncStorage.getItem(name)) ?? "[]");
    return Array.isArray(v) ? v : [];
  } catch { return []; }
}

async function writeList(name: string, list: unknown[]): Promise<void> {
  try { await AsyncStorage.setItem(name, JSON.stringify(list)); } catch { /* the list is only a shortcut */ }
}

/** Only orders whose secret is still on this phone: without it the order cannot be opened anyway. */
export async function savedOrders(): Promise<SavedOrder[]> {
  const all = (await readList(ORDERS)).filter(isOrder);
  const have = await Promise.all(all.map((o) => loadSecret(o.id)));
  return all.filter((_, i) => have[i] !== null).slice(0, MAX_ORDERS);
}

/** Call once the order is sent (after saveSecret). Keeps the newest five; the secret of a dropped one goes with it. */
export async function rememberOrder(order: SavedOrder): Promise<void> {
  const all = [order, ...(await savedOrders()).filter((o) => o.id !== order.id)];
  await Promise.all(all.slice(MAX_ORDERS).map((old) => forgetSecret(old.id)));
  await writeList(ORDERS, all.slice(0, MAX_ORDERS));
}

/** The server said the order is gone (or the customer dismissed a finished one): drop it and its secret. */
export async function forgetOrder(orderId: string): Promise<void> {
  await writeList(ORDERS, (await savedOrders()).filter((o) => o.id !== orderId));
  await forgetSecret(orderId);
}

// ---- the shops this phone has used, newest first
const SHOPS = "ap.shops";
const MAX_SHOPS = 5;
export type SavedShop = { code: string; name: string };

const isShop = (s: unknown): s is SavedShop => {
  const v = s as Partial<SavedShop> | null;
  return !!v && typeof v.code === "string" && typeof v.name === "string";
};

export async function savedShops(): Promise<SavedShop[]> {
  return (await readList(SHOPS)).filter(isShop).slice(0, MAX_SHOPS);
}

export async function rememberShop(shop: SavedShop): Promise<void> {
  const rest = (await savedShops()).filter((s) => s.code !== shop.code);
  await writeList(SHOPS, [shop, ...rest].slice(0, MAX_SHOPS));
}

export async function forgetShop(code: string): Promise<void> {
  await writeList(SHOPS, (await savedShops()).filter((s) => s.code !== code));
}
