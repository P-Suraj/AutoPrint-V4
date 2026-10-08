// The home screen against a pretend server and the phone's real storage code (on in-memory stand-ins).
// Nothing here leaves the machine.
import type { ReactElement } from "react";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react-native";
import Home from "../../app/index";
import { ApiError, api } from "../api";
import { rememberOrder, rememberShop, saveSecret, savedOrders, savedShops } from "../store";
import { CODE_SHAPE } from "./CodeEntry";

const mockFocus = new Set<() => unknown>();
jest.mock("expo-router", () => {
  const React = jest.requireActual("react");
  return {
    router: { canGoBack: jest.fn(() => false), back: jest.fn(), replace: jest.fn(), push: jest.fn() },
    // focused for as long as it is mounted; a test can bring the screen "back to the front" through mockFocus
    useFocusEffect: (cb: () => undefined | (() => void)) => React.useEffect(() => {
      mockFocus.add(cb);
      const leave = cb();
      return () => { mockFocus.delete(cb); leave?.(); };
    }, [cb]),
    useIsFocused: () => true,
  };
});
jest.mock("react-native-safe-area-context", () => ({ useSafeAreaInsets: () => ({ top: 24, bottom: 16, left: 0, right: 0 }) }));
jest.mock("expo-haptics", () => ({
  impactAsync: jest.fn(async () => undefined), notificationAsync: jest.fn(async () => undefined),
  ImpactFeedbackStyle: { Light: "light" }, NotificationFeedbackType: { Success: "success", Warning: "warning" },
}));
const mockKeystore = new Map<string, string>();
jest.mock("expo-secure-store", () => ({
  setItemAsync: jest.fn(async (k: string, v: string) => { mockKeystore.set(k, v); }),
  getItemAsync: jest.fn(async (k: string) => mockKeystore.get(k) ?? null),
  deleteItemAsync: jest.fn(async (k: string) => { mockKeystore.delete(k); }),
}));
jest.mock("../api", () => {
  class MockApiError extends Error {
    code: string;
    status: number;
    constructor(mockCode: string, mockMessage: string, mockStatus = 0) { super(mockMessage); this.code = mockCode; this.status = mockStatus; }
  }
  return {
    ApiError: MockApiError,
    errorMessage: (e: unknown) => (e instanceof MockApiError ? e.message : "Something went wrong. Please try again."),
    api: { getShop: jest.fn(), getOrder: jest.fn() },
  };
});

const { router } = jest.requireMock("expo-router") as { router: { push: jest.Mock; replace: jest.Mock } };
const getShop = api.getShop as unknown as jest.Mock;
const getOrder = api.getOrder as unknown as jest.Mock;

const NOT_FOUND = "This shop code is not recognised.";      // the sentence in apps/api/app/errors.py
const OFFLINE = "Could not reach AutoPrint. Check your connection and try again.";
const shop = (code: string, name: string) => ({ code, name, accepting_orders: true, agent_online: true, color_available: true, online_payments: false });
const view = (code: string, message: string, status = "submitted") => ({ short_code: code, shop_name: "Test Shop", status, jobs: [{ customer_message: message }] });
const order = (n: number) => ({ id: `id-${n}`, code: `K${n}QD`, shopCode: "TST001", shopName: "Test Shop" });
async function sent(n: number) { await saveSecret(`id-${n}`, `secret-${n}`); await rememberOrder(order(n)); }

async function show(ui: ReactElement = <Home />) {
  const client = new QueryClient({ defaultOptions: { queries: { retryDelay: 0, gcTime: Infinity } } });
  const view = await render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
  return { ...view, client };
}

beforeEach(async () => {
  mockKeystore.clear(); mockFocus.clear(); await AsyncStorage.clear(); jest.clearAllMocks();
  getShop.mockReset(); getOrder.mockReset();
});

describe("home, first time", () => {
  it("says what the app does and how, with the code box and the scan button", async () => {
    await show();
    expect(screen.getByText("Print from your phone")).toBeTruthy();
    expect(await screen.findByText("How it works")).toBeTruthy();
    for (const t of ["Find the shop", "Choose your PDF", "Collect at the counter"]) expect(screen.getByText(t)).toBeTruthy();
    expect(screen.getByLabelText("Shop code")).toBeTruthy();
    expect(screen.queryByText("Your shops")).toBeNull();
    expect(screen.queryByText("Your orders")).toBeNull();
    expect(getShop).not.toHaveBeenCalled();
    expect(getOrder).not.toHaveBeenCalled();
  });

  it("the scan button opens the scan screen, and the gallery link is there in development", async () => {
    await show();
    await fireEvent.press(screen.getByRole("button", { name: "Scan the shop's sign" }));
    expect(router.push).toHaveBeenCalledWith("/scan");
    await fireEvent.press(screen.getByRole("button", { name: "Design gallery" }));
    expect(router.push).toHaveBeenLastCalledWith("/gallery");
  });
});

describe("home, recent shops", () => {
  beforeEach(async () => { await rememberShop({ code: "TST001", name: "Test Shop" }); await rememberShop({ code: "ABC123", name: "Corner Xerox" }); });

  it("lists them newest first and opens one directly", async () => {
    await show();
    expect(await screen.findByText("Your shops")).toBeTruthy();
    const rows = screen.getAllByRole("button", { name: /^Print at / });
    expect(rows.map((r) => r.props.accessibilityLabel)).toEqual(["Print at Corner Xerox, shop code ABC123", "Print at Test Shop, shop code TST001"]);
    expect(screen.queryByText("How it works")).toBeNull();
    expect(screen.getByLabelText("Another shop")).toBeTruthy();
    await fireEvent.press(rows[1]);
    expect(router.push).toHaveBeenCalledWith("/s/TST001");
    expect(getShop).not.toHaveBeenCalled();
  });

  it("forgets one, on the screen and on the phone", async () => {
    await show();
    await fireEvent.press(await screen.findByRole("button", { name: "Forget Corner Xerox" }));
    expect(screen.queryByText("Print at Corner Xerox")).toBeNull();
    expect(screen.getByText("Print at Test Shop")).toBeTruthy();
    await waitFor(async () => expect(await savedShops()).toEqual([{ code: "TST001", name: "Test Shop" }]));
  });
});

describe("home, your orders", () => {
  it("shows the orders the server still has, newest first, and drops one that is gone", async () => {
    await sent(1); await sent(2); await sent(3);
    getOrder.mockImplementation(async (id: string) => {
      if (id === "id-2") throw new ApiError("order_not_found", "This order is no longer available.", 404);
      return view(id === "id-1" ? "K1QD" : "K3QD", id === "id-1" ? "Sent to printer." : "Waiting for the shop to approve.");
    });
    await show();
    expect(await screen.findByText("Sent to printer.")).toBeTruthy();
    expect(await screen.findByText("Waiting for the shop to approve.")).toBeTruthy();
    await waitFor(() => expect(screen.queryByText("K2QD")).toBeNull());
    expect(screen.getByText("Your orders")).toBeTruthy();
    const rows = screen.getAllByRole("button", { name: /^Order / });
    expect(rows.map((r) => r.props.accessibilityLabel)).toEqual([
      "Order K3QD at Test Shop. Waiting for the shop to approve.", "Order K1QD at Test Shop. Sent to printer.",
    ]);
    expect(getOrder).toHaveBeenCalledWith("id-1", "secret-1");          // the key goes to the server, never to the screen
    expect(screen.queryByText(/secret-/)).toBeNull();
    await waitFor(async () => expect((await savedOrders()).map((o) => o.id)).toEqual(["id-3", "id-1"]));
    expect(mockKeystore.has("ap.order.id-2")).toBe(false);
    await fireEvent.press(rows[1]);
    expect(router.push).toHaveBeenCalledWith("/o/id-1");
  });

  it("when the only order is gone, the section goes too", async () => {
    await sent(1);
    getOrder.mockRejectedValue(new ApiError("order_not_found", "This order is no longer available.", 404));
    await show();
    expect(await screen.findByText("How it works")).toBeTruthy();
    expect(screen.queryByText("Your order")).toBeNull();
    expect(await savedOrders()).toEqual([]);
  });

  it("keeps an order when the server could not be reached, and says so", async () => {
    await sent(1);
    getOrder.mockRejectedValue(new ApiError("network", OFFLINE));
    await show();
    expect(await screen.findByText("Could not check the status just now. Tap to open.")).toBeTruthy();
    expect(screen.getByText("Your order")).toBeTruthy();
    expect(screen.getByText("K1QD")).toBeTruthy();
    expect((await savedOrders()).map((o) => o.id)).toEqual(["id-1"]);
  });

  it("asks again when the screen comes back to the front", async () => {
    await sent(1);
    getOrder.mockResolvedValueOnce(view("K1QD", "Waiting for the shop to approve.")).mockResolvedValue(view("K1QD", "Ready to collect."));
    await show();
    expect(await screen.findByText("Waiting for the shop to approve.")).toBeTruthy();
    await act(async () => { for (const focus of [...mockFocus]) focus(); });
    expect(await screen.findByText("Ready to collect.")).toBeTruthy();
    expect(getOrder).toHaveBeenCalledTimes(2);
  });

  it("a finished order can be removed from the phone; one in progress cannot", async () => {
    await sent(1); await sent(2);
    getOrder.mockImplementation(async (id: string) => (id === "id-1" ? view("K1QD", "Collected.", "closed") : view("K2QD", "Sent to printer.")));
    await show();
    await fireEvent.press(await screen.findByRole("button", { name: "Remove order K1QD from this phone" }));
    expect(screen.queryByText("K1QD")).toBeNull();
    expect(screen.queryByRole("button", { name: "Remove order K2QD from this phone" })).toBeNull();
    await waitFor(async () => expect((await savedOrders()).map((o) => o.id)).toEqual(["id-2"]));
  });
});

describe("home, typing a shop code", () => {
  it("a complete code, typed loosely, is looked up, remembered and opened once", async () => {
    getShop.mockResolvedValue(shop("TST001", "Test Shop"));
    await show();
    const box = screen.getByLabelText("Shop code");
    await fireEvent.changeText(box, "ts");
    expect(getShop).not.toHaveBeenCalled();
    await fireEvent.changeText(box, "tst-oo1");
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/s/TST001"));
    expect(getShop).toHaveBeenCalledTimes(1);
    expect(getShop).toHaveBeenCalledWith("TST001");
    expect(router.push).toHaveBeenCalledTimes(1);
    expect(await savedShops()).toEqual([{ code: "TST001", name: "Test Shop" }]);
    const haptics = jest.requireMock("expo-haptics") as { notificationAsync: jest.Mock };
    expect(haptics.notificationAsync).toHaveBeenCalledWith("success");
  });

  it("an unknown shop is said in place, in the server's words, and the box stays", async () => {
    getShop.mockRejectedValue(new ApiError("shop_not_found", NOT_FOUND, 404));
    await show();
    await fireEvent.changeText(screen.getByLabelText("Shop code"), "XYZ999");
    expect(await screen.findByText(NOT_FOUND)).toBeTruthy();
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(screen.getByLabelText("Shop code").props.value).toBe("XYZ999");
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(router.push).not.toHaveBeenCalled();
    expect(await savedShops()).toEqual([]);
    // correcting the code asks again
    getShop.mockResolvedValue(shop("XYZ998", "Other Shop"));
    await fireEvent.changeText(screen.getByLabelText("Shop code"), "XYZ998");
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/s/XYZ998"));
    expect(screen.queryByText(NOT_FOUND)).toBeNull();
  });

  it("network trouble is said in place, with a way to try again", async () => {
    getShop.mockRejectedValueOnce(new ApiError("network", OFFLINE)).mockResolvedValue(shop("TST001", "Test Shop"));
    await show();
    await fireEvent.changeText(screen.getByLabelText("Shop code"), "TST001");
    expect(await screen.findByText(OFFLINE)).toBeTruthy();
    expect(getShop).toHaveBeenCalledTimes(1);                             // no silent repeats
    expect(router.push).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/s/TST001"));
    expect(getShop).toHaveBeenCalledTimes(2);
  });

  it("something that cannot be a shop code is explained and never sent to the server", async () => {
    await show();
    await fireEvent.changeText(screen.getByLabelText("Shop code"), "ABCDEF1");
    expect(screen.getByText(CODE_SHAPE)).toBeTruthy();
    await fireEvent.changeText(screen.getByLabelText("Shop code"), "TST");
    expect(screen.queryByText(CODE_SHAPE)).toBeNull();
    await fireEvent(screen.getByLabelText("Shop code"), "submitEditing");
    expect(screen.getByText(CODE_SHAPE)).toBeTruthy();
    expect(getShop).not.toHaveBeenCalled();
  });
});
