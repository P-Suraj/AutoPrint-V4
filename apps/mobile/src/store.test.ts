import AsyncStorage from "@react-native-async-storage/async-storage";
import * as SecureStore from "expo-secure-store";
import { forgetOrder, forgetShop, loadSecret, rememberOrder, rememberShop, saveSecret, savedOrders, savedShops } from "./store";

// The phone's keystore, as a plain map the test can look into and break.
const mockKeystore = new Map<string, string>();
jest.mock("expo-secure-store", () => ({
  setItemAsync: jest.fn(async (k: string, v: string) => { mockKeystore.set(k, v); }),
  getItemAsync: jest.fn(async (k: string) => mockKeystore.get(k) ?? null),
  deleteItemAsync: jest.fn(async (k: string) => { mockKeystore.delete(k); }),
}));

const order = (n: number) => ({ id: `id-${n}`, code: `K${n}QD`, shopCode: "TST001", shopName: "Test Shop" });

beforeEach(async () => { mockKeystore.clear(); await AsyncStorage.clear(); jest.clearAllMocks(); });

describe("the order secret", () => {
  it("is kept in the keystore, not in plain storage", async () => {
    await saveSecret("id-1", "s1");
    expect(mockKeystore.get("ap.order.id-1")).toBe("s1");
    expect(await AsyncStorage.getAllKeys()).toEqual([]);
    expect(await loadSecret("id-1")).toBe("s1");
    expect(await loadSecret("id-2")).toBeNull();
  });

  it("a damaged order id never makes the keystore throw", async () => {
    await saveSecret("a/b c", "s");
    expect([...mockKeystore.keys()]).toEqual(["ap.order.a_b_c"]);
  });

  it("a keystore that fails is treated as no secret, not a crash", async () => {
    (SecureStore.getItemAsync as jest.Mock).mockRejectedValueOnce(new Error("keystore locked"));
    (SecureStore.setItemAsync as jest.Mock).mockRejectedValueOnce(new Error("keystore locked"));
    await expect(saveSecret("id-1", "s1")).resolves.toBeUndefined();
    await expect(loadSecret("id-1")).resolves.toBeNull();
  });
});

describe("the orders this phone can go back to", () => {
  it("keeps a sent order, newest first, only while its secret is on the phone", async () => {
    await saveSecret("id-1", "s1"); await rememberOrder(order(1));
    await saveSecret("id-2", "s2"); await rememberOrder(order(2));
    expect((await savedOrders()).map((o) => o.code)).toEqual(["K2QD", "K1QD"]);
    mockKeystore.delete("ap.order.id-2");
    expect((await savedOrders()).map((o) => o.code)).toEqual(["K1QD"]);
  });

  it("does not list the same order twice", async () => {
    await saveSecret("id-1", "s1"); await rememberOrder(order(1)); await rememberOrder(order(1));
    expect(await savedOrders()).toHaveLength(1);
  });

  it("drops an order, and its secret, when the server says it is gone", async () => {
    await saveSecret("id-1", "s1"); await rememberOrder(order(1));
    await forgetOrder("id-1");
    expect(await savedOrders()).toEqual([]);
    expect(await loadSecret("id-1")).toBeNull();
  });

  it("is not a history: only a handful are kept, and the secret of a dropped one goes with it", async () => {
    for (let n = 1; n <= 7; n++) { await saveSecret(`id-${n}`, `s${n}`); await rememberOrder(order(n)); }
    expect((await savedOrders()).map((o) => o.id)).toEqual(["id-7", "id-6", "id-5", "id-4", "id-3"]);
    expect(await loadSecret("id-1")).toBeNull();
    expect(await loadSecret("id-3")).toBe("s3");
  });

  it("ignores damaged storage instead of breaking the screen", async () => {
    await AsyncStorage.setItem("ap.orders", "{not json");
    expect(await savedOrders()).toEqual([]);
    await AsyncStorage.setItem("ap.orders", JSON.stringify([{ id: 5 }, null, "x"]));
    expect(await savedOrders()).toEqual([]);
  });

  it("storage that fails is an empty list, and saving does not throw", async () => {
    (AsyncStorage.getItem as jest.Mock).mockRejectedValueOnce(new Error("disk full"));
    expect(await savedOrders()).toEqual([]);
    (AsyncStorage.setItem as jest.Mock).mockRejectedValueOnce(new Error("disk full"));
    await saveSecret("id-1", "s1");
    await expect(rememberOrder(order(1))).resolves.toBeUndefined();
  });
});

describe("the shops this phone has used", () => {
  it("keeps the last five, newest first, each once", async () => {
    for (let n = 1; n <= 6; n++) await rememberShop({ code: `ABC00${n}`, name: `Shop ${n}` });
    await rememberShop({ code: "ABC004", name: "Shop 4 renamed" });
    expect((await savedShops()).map((s) => s.code)).toEqual(["ABC004", "ABC006", "ABC005", "ABC003", "ABC002"]);
    expect((await savedShops())[0].name).toBe("Shop 4 renamed");
  });

  it("forgets one shop", async () => {
    await rememberShop({ code: "ABC001", name: "One" }); await rememberShop({ code: "ABC002", name: "Two" });
    await forgetShop("ABC001");
    expect(await savedShops()).toEqual([{ code: "ABC002", name: "Two" }]);
  });

  it("ignores damaged entries", async () => {
    await AsyncStorage.setItem("ap.shops", JSON.stringify([{ code: 1 }, null, { code: "ABC001", name: "One" }]));
    expect(await savedShops()).toEqual([{ code: "ABC001", name: "One" }]);
  });
});
