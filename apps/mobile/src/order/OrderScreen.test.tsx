// The order screen's promises, state by state: the website's order page tests (apps/web/src/pages/OrderPage.test.tsx)
// carried over, plus the optional UPI pay link (H-33). The server, the keystore and the UPI app are pretend:
// nothing here leaves the machine. (This file lives in src/, not app/, because every file in app/ is a screen.)
import { AppState, Linking, Platform } from "react-native";
import { act, fireEvent, render, screen } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider, focusManager, notifyManager } from "@tanstack/react-query";
import * as Haptics from "expo-haptics";
import { router } from "expo-router";
import OrderScreen from "../../app/o/[orderId]";
import { ApiError, api, type Schemas } from "../api";
import { rememberOrder, saveSecret, savedOrders } from "../store";
import { CANCEL_QUESTION, POLL_FAST_MS, POLL_MS, POLL_SLOW_AFTER_MS, POLL_SLOW_MS, RETRY_MAX_MS } from "./logic";

const mockParams: { orderId: string } = { orderId: "" };
jest.mock("expo-router", () => ({
  router: { canGoBack: jest.fn(() => false), back: jest.fn(), replace: jest.fn(), push: jest.fn(), setParams: jest.fn() },
  useLocalSearchParams: () => mockParams,
}));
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
jest.mock("expo-file-system", () => ({ File: function MockFile() { /* not used here */ }, UploadTask: function MockUploadTask() { /* not used here */ } }));
// motion is switched off, as on a phone that asks for reduced motion: these tests are about what is said, not how it moves
jest.mock("../ui/motion", () => ({ ...jest.requireActual("../ui/motion"), useReducedMotion: () => true }));
jest.mock("../api", () => {
  const real = jest.requireActual("../api");
  return { ...real, api: { ...real.api, getOrder: jest.fn(), cancelOrder: jest.fn(), payInfo: jest.fn(), payOrder: jest.fn() } };
});

const getOrder = jest.mocked(api.getOrder);
const cancelOrder = jest.mocked(api.cancelOrder);
const payInfo = jest.mocked(api.payInfo);
const payOrder = jest.mocked(api.payOrder);
const success = jest.mocked(Haptics.notificationAsync);
const tickHaptic = jest.mocked(Haptics.impactAsync);
const go = jest.mocked(router.replace);

const ID = "11111111-2222-3333-4444-555555555555";
const UPI = "upi://pay?pa=shop%40upi&pn=Test%20Shop&am=6.00&cu=INR&tn=AutoPrint%20K7QD&tr=abc123";
type Order = Schemas["OrderView"];
type Job = Schemas["OrderJobView"]["status"];
const MESSAGE: Partial<Record<Job, string>> = {
  awaiting_approval: "Waiting for the shop to approve your print.", approved: "Approved. Waiting for the printer.",
  completed: "Sent to printer. Collect it at the counter.", cancelled: "Cancelled.",
};
const view = (status: Order["status"], job: Job): Order => ({
  order_id: ID, short_code: "K7QD", shop_name: "Test Shop", status, approval_expires_at: null, payment_mode: "pay_at_counter",
  payment_status: null, payment_claimed: false, refund_paise: 0, amount_paise: 600, can_cancel: job === "awaiting_approval",
  jobs: [{ job_id: "j1", document_name: "notes.pdf", status: job, customer_message: MESSAGE[job] ?? job }],
});

let os = "ios";
let appListeners: ((state: string) => void)[] = [];
let appSpy: jest.SpyInstance | undefined;
let client: QueryClient;
const open = async () => {
  mockParams.orderId = ID;
  client = new QueryClient({ defaultOptions: { queries: { gcTime: Infinity }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={client}><OrderScreen /></QueryClientProvider>);
};
const tick = async (ms: number) => { await act(async () => { await jest.advanceTimersByTimeAsync(ms); await jest.advanceTimersByTimeAsync(0); }); };
const press = async (name: string | RegExp) => { await fireEvent.press(screen.getByRole("button", { name })); await tick(0); };
const close = async () => { await screen.unmount(); client.clear(); };
const text = () => JSON.stringify(screen.toJSON());
const button = (name: string | RegExp) => screen.queryByRole("button", { name });
const toFront = async (state: string) => { await act(async () => { for (const fn of [...appListeners]) fn(state); }); await tick(0); };

beforeEach(async () => {
  jest.useFakeTimers({ doNotFake: ["nextTick", "queueMicrotask", "setImmediate", "performance"] });
  // The query library tells the screen about an answer with a timer of 0 ms, and the pretend clock makes that
  // 1 ms when it is set while the clock is being moved: the screen would always be one answer behind. A microtask
  // (which the library supports) has no such delay.
  notifyManager.setScheduler(queueMicrotask);
  jest.clearAllMocks();
  for (const m of [getOrder, cancelOrder, payInfo]) m.mockReset();
  payInfo.mockResolvedValue({ open: true, pickup_code: "K7QD", shop_name: "Test Shop", upi_id: null, total_paise: null, upi_uri: null });
  mockKeystore.clear();
  const AsyncStorage = jest.requireMock("@react-native-async-storage/async-storage") as { clear: () => Promise<void> };
  await AsyncStorage.clear();
  await saveSecret(ID, "secret");
  os = "ios";
  Object.defineProperty(Platform, "OS", { configurable: true, get: () => os });
  appListeners = [];
  appSpy = jest.spyOn(AppState, "addEventListener").mockImplementation(((_type: string, fn: (state: string) => void) => {
    appListeners.push(fn);
    return { remove: () => { appListeners = appListeners.filter((f) => f !== fn); } };
  }) as never);
});
afterEach(async () => {
  try { await close(); } catch { /* already closed by the test */ }
  focusManager.setFocused(undefined);
  appSpy?.mockRestore();
  jest.useRealTimers();
});

describe("order screen", () => {
  it("shows what the server says and asks again every few seconds", async () => {
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    await open();
    await tick(0);
    expect(screen.getByText("Waiting for the shop to approve your print.")).toBeTruthy();
    expect(screen.getByText("K7QD")).toBeTruthy();
    expect(screen.getByText("Test Shop")).toBeTruthy();
    expect(screen.getByText("notes.pdf")).toBeTruthy();
    expect(screen.getByLabelText("Done: Sent. Next: Approved")).toBeTruthy();             // the four-step track
    expect(screen.getByText("This screen updates by itself. You can keep it open.")).toBeTruthy();
    expect(getOrder).toHaveBeenCalledWith(ID, "secret");
    await tick(POLL_MS * 3);
    expect(getOrder).toHaveBeenCalledTimes(4);
  });

  it("stops asking once the order is finished, and never says Printed", async () => {
    getOrder.mockResolvedValueOnce(view("submitted", "approved")).mockResolvedValue(view("closed", "completed"));
    await open();
    await tick(0);
    await tick(POLL_FAST_MS);
    expect(screen.getByText("Sent to printer. Collect it at the counter.")).toBeTruthy();
    expect(text().toLowerCase()).not.toMatch(/\bprinted\b/);                              // decision O-8
    expect(screen.queryByText("This screen updates by itself. You can keep it open.")).toBeNull();
    const calls = getOrder.mock.calls.length;
    await tick(60_000);
    await act(async () => { focusManager.setFocused(false); focusManager.setFocused(true); });
    await tick(0);
    expect(getOrder).toHaveBeenCalledTimes(calls);
  });

  it("the moment it is ready is the one celebrated moment; a step before it is one light tick", async () => {
    getOrder.mockResolvedValueOnce(view("submitted", "awaiting_approval")).mockResolvedValueOnce(view("submitted", "approved")).mockResolvedValue(view("closed", "completed"));
    await open();
    await tick(0);
    expect(tickHaptic).not.toHaveBeenCalled();                                            // nothing on opening
    expect(screen.queryByText("Ready to collect")).toBeNull();
    await tick(POLL_MS);
    expect(screen.getByLabelText("Done: Sent, Approved. Next: Printer")).toBeTruthy();
    expect(tickHaptic).toHaveBeenCalledTimes(1);
    expect(success).not.toHaveBeenCalled();
    await tick(POLL_FAST_MS);
    expect(screen.getByText("Ready to collect")).toBeTruthy();
    expect(screen.getByLabelText("All steps done. Ready to collect.")).toBeTruthy();
    expect(success).toHaveBeenCalledTimes(1);
    expect(success).toHaveBeenCalledWith("success");
    expect(tickHaptic).toHaveBeenCalledTimes(1);
  });

  it("an order opened when it is already ready shows it without buzzing", async () => {
    getOrder.mockResolvedValue(view("closed", "completed"));
    await open();
    await tick(0);
    expect(screen.getByText("Ready to collect")).toBeTruthy();
    expect(success).not.toHaveBeenCalled();
  });

  it("keeps the last view through a bad connection, says so, and recovers by itself", async () => {
    getOrder.mockResolvedValueOnce(view("submitted", "awaiting_approval"));
    getOrder.mockRejectedValueOnce(new ApiError("network", "Could not reach AutoPrint."));
    getOrder.mockRejectedValueOnce(new ApiError("internal_error", "Something went wrong on our side.", 500));
    getOrder.mockResolvedValue(view("submitted", "approved"));
    await open();
    await tick(0);
    await tick(POLL_MS);                                   // first failure
    expect(screen.getByText(/Updates are delayed/)).toBeTruthy();
    expect(screen.getByText("Waiting for the shop to approve your print.")).toBeTruthy();
    await tick(POLL_MS * 2);                               // retried after 8 s: second failure
    expect(getOrder).toHaveBeenCalledTimes(3);
    await tick(POLL_MS * 4);                               // retried after 16 s: back
    expect(screen.getByText("Approved. Waiting for the printer.")).toBeTruthy();
    expect(screen.queryByText(/Updates are delayed/)).toBeNull();
  });

  it("never waits longer than the cap between tries, however long the connection is down", async () => {
    getOrder.mockRejectedValue(new ApiError("network", "Could not reach AutoPrint."));
    await open();
    await tick(0);
    expect(screen.getByRole("alert")).toBeTruthy();                                       // not an endless silent wait
    expect(screen.getByText(/keeps trying/)).toBeTruthy();
    await tick(10 * 60_000);
    expect(screen.getByText(/keeps trying/)).toBeTruthy();
    const before = getOrder.mock.calls.length;
    await tick(RETRY_MAX_MS);
    expect(getOrder.mock.calls.length).toBe(before + 1);
  });

  it("does not ask while the app is in the background, and asks the moment it is seen again", async () => {
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    await open();
    await tick(0);
    expect(getOrder).toHaveBeenCalledTimes(1);
    await act(async () => { focusManager.setFocused(false); });
    await tick(5 * 60_000);
    expect(getOrder).toHaveBeenCalledTimes(1);
    getOrder.mockResolvedValue(view("closed", "completed"));
    await act(async () => { focusManager.setFocused(true); });
    await tick(0);
    expect(getOrder).toHaveBeenCalledTimes(2);
    expect(screen.getByText("Sent to printer. Collect it at the counter.")).toBeTruthy();
  });

  it("asks more often between the shop's approval and the result, then goes back to the usual pace", async () => {
    getOrder.mockResolvedValueOnce(view("submitted", "awaiting_approval")).mockResolvedValueOnce(view("submitted", "approved"))
      .mockResolvedValueOnce(view("submitted", "printing")).mockResolvedValue(view("submitted", "needs_attention"));
    await open();
    await tick(0);                                         // 1: waiting for the shop
    await tick(POLL_FAST_MS);
    expect(getOrder).toHaveBeenCalledTimes(1);             // not yet: the usual pace while waiting
    await tick(POLL_MS - POLL_FAST_MS);                    // 2: approved
    await tick(POLL_FAST_MS);                              // 3: printing
    await tick(POLL_FAST_MS);                              // 4: a problem at the printer
    expect(getOrder).toHaveBeenCalledTimes(4);
    await tick(POLL_FAST_MS);
    expect(getOrder).toHaveBeenCalledTimes(4);             // back to the usual pace
    await tick(POLL_MS - POLL_FAST_MS);
    expect(getOrder).toHaveBeenCalledTimes(5);
  });

  it("asks less often after a long wait for the shop", async () => {
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    await open();
    await tick(0);
    await tick(POLL_SLOW_AFTER_MS + POLL_MS);
    const before = getOrder.mock.calls.length;
    await tick(POLL_SLOW_MS * 5);
    expect(getOrder.mock.calls.length - before).toBe(5);
  });

  it("an order the server no longer has is said plainly and dropped from the phone", async () => {
    await rememberOrder({ id: ID, code: "K7QD", shopCode: "TST001", shopName: "Test Shop" });
    getOrder.mockRejectedValue(new ApiError("order_not_found", "This order link is not valid any more.", 404));
    await open();
    await tick(0);
    expect(screen.getByText("Order not available")).toBeTruthy();
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(screen.getByText("This order link is not valid any more.")).toBeTruthy();
    expect(await savedOrders()).toEqual([]);
    expect(mockKeystore.size).toBe(0);
    await tick(60_000);
    expect(getOrder).toHaveBeenCalledTimes(1);
    await press("Start a new order");
    expect(go).toHaveBeenCalledWith("/");
  });

  it("without the secret (another phone) it explains instead of asking the server", async () => {
    mockKeystore.clear();
    await open();
    await tick(0);
    expect(screen.getByText("This order can only be opened on the phone where it was started.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Start a new order" })).toBeTruthy();
    await tick(60_000);
    expect(getOrder).not.toHaveBeenCalled();
  });

  it("asks for money and for the code only while there is something to collect", async () => {
    const asks = () => [screen.queryByText("To pay") !== null, screen.queryByText("Say this code at the counter") !== null];
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    await open();
    await tick(0);
    expect(asks()).toEqual([true, true]);
    expect(screen.getByText("₹6")).toBeTruthy();
    await close();
    for (const [order, job] of [["cancelled", "cancelled"], ["expired", "expired"], ["closed", "rejected"]] as const) {
      getOrder.mockResolvedValue(view(order, job));
      await open();
      await tick(0);
      expect(asks()).toEqual([false, false]);
      await close();
    }
    getOrder.mockResolvedValue(view("closed", "failed"));          // "ask at the counter": the code still helps, the price does not
    await open();
    await tick(0);
    expect(asks()).toEqual([false, true]);
  });

  it("says until when the shop can approve", async () => {
    const at = new Date(Date.now() + 10 * 60_000).toISOString();
    getOrder.mockResolvedValue({ ...view("submitted", "awaiting_approval"), approval_expires_at: at });
    await open();
    await tick(0);
    expect(screen.getByText(/^The shop has until .+ to approve this\.$/)).toBeTruthy();
  });

  it("a finished order offers Print another file, back to the shop it was sent to", async () => {
    await rememberOrder({ id: ID, code: "K7QD", shopCode: "TST001", shopName: "Test Shop" });
    getOrder.mockResolvedValue(view("closed", "completed"));
    await open();
    await tick(0);
    await press("Print another file");
    expect(go).toHaveBeenCalledWith("/s/TST001");
    await close();
    const AsyncStorage = jest.requireMock("@react-native-async-storage/async-storage") as { clear: () => Promise<void> };
    await AsyncStorage.clear();                                      // the phone no longer knows the shop: home
    await open();
    await tick(0);
    await press("Print another file");
    expect(go).toHaveBeenLastCalledWith("/");
  });

  it("an order that is still open has no Print another file", async () => {
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    await open();
    await tick(0);
    expect(button("Print another file")).toBeNull();
  });
});

describe("cancelling", () => {
  it("asks first, in place; Keep it changes nothing", async () => {
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    await open();
    await tick(0);
    await press("Cancel this print");
    expect(screen.getByText(CANCEL_QUESTION)).toBeTruthy();
    expect(button("Cancel this print")).toBeNull();
    await press("Keep it");
    expect(screen.queryByText(CANCEL_QUESTION)).toBeNull();
    expect(button("Cancel this print")).toBeTruthy();
    expect(cancelOrder).not.toHaveBeenCalled();
  });

  it("Yes cancels and shows what the server says now", async () => {
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    cancelOrder.mockResolvedValue({} as never);
    await open();
    await tick(0);
    await press("Cancel this print");
    getOrder.mockResolvedValue(view("cancelled", "cancelled"));
    await press("Yes, cancel");
    expect(cancelOrder).toHaveBeenCalledTimes(1);
    expect(cancelOrder).toHaveBeenCalledWith(ID, "secret");
    expect(screen.getByText("Cancelled.")).toBeTruthy();
    expect(button("Cancel this print")).toBeNull();
    expect(button("Print another file")).toBeTruthy();
  });

  it("too late: the server's answer, and the order as it is now", async () => {
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    cancelOrder.mockRejectedValue(new ApiError("cancel_too_late", "It is too late to cancel: this print has started.", 409));
    await open();
    await tick(0);
    await press("Cancel this print");
    getOrder.mockResolvedValue({ ...view("submitted", "printing"), can_cancel: false });
    await press("Yes, cancel");
    expect(screen.getByText("It is too late to cancel: this print has started.")).toBeTruthy();
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(screen.getByText("printing")).toBeTruthy();
    expect(button("Cancel this print")).toBeNull();
    expect(button("Yes, cancel")).toBeNull();
  });
});

// The optional "Pay ₹X" by UPI (H-33): read from the server, opened in the phone's UPI app, nothing recorded.
describe("the optional UPI pay link", () => {
  const offered = { open: true, pickup_code: "K7QD", shop_name: "Test Shop", upi_id: "shop@upi", total_paise: 600, upi_uri: UPI };
  let openURL: jest.SpyInstance;
  beforeEach(() => { openURL = jest.spyOn(Linking, "openURL").mockResolvedValue(true as never); });
  afterEach(() => openURL.mockRestore());

  it("a shop without the link shows no pay card, only the amount to pay at the counter", async () => {
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    await open();
    await tick(0);
    expect(payInfo).toHaveBeenCalledWith(ID);
    expect(screen.queryByTestId("pay-card")).toBeNull();
    expect(screen.getByText("To pay")).toBeTruthy();
  });

  it("a shop with the link: one button opens the UPI app with the server's address, and the screen never says paid", async () => {
    payInfo.mockResolvedValue(offered);
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    await open();
    await tick(0);
    expect(screen.getByTestId("pay-card")).toBeTruthy();
    expect(screen.getByText("shop@upi")).toBeTruthy();
    await press(/Pay 6 rupees to Test Shop/);
    expect(openURL).toHaveBeenCalledWith(UPI);
    expect(screen.getByText("Paid in your UPI app?")).toBeTruthy();
    expect(text()).not.toMatch(/Payment successful|"Paid"/);
  });

  it("no UPI app on the phone: it says so and points to the UPI ID or the counter", async () => {
    payInfo.mockResolvedValue(offered);
    openURL.mockRejectedValue(new Error("no app"));
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    await open();
    await tick(0);
    await press(/Pay 6 rupees/);
    expect(screen.getByText("No UPI app opened")).toBeTruthy();
  });

  it("an address that is not upi://pay is never opened", async () => {
    payInfo.mockResolvedValue({ ...offered, upi_uri: "javascript:alert(1)" });
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    await open();
    await tick(0);
    expect(screen.queryByTestId("pay-card")).toBeNull();
  });

  it("nothing to pay for (declined, cancelled) asks no money and does not ask the server", async () => {
    payInfo.mockResolvedValue(offered);
    for (const [order, job] of [["closed", "rejected"], ["cancelled", "cancelled"]] as const) {
      getOrder.mockResolvedValue(view(order, job));
      await open();
      await tick(0);
      expect(screen.queryByTestId("pay-card")).toBeNull();
      await close();
    }
    expect(payInfo).not.toHaveBeenCalled();
  });

  it("the server says the order is closed: no pay card", async () => {
    payInfo.mockResolvedValue({ ...offered, open: false });
    getOrder.mockResolvedValue(view("closed", "completed"));
    await open();
    await tick(0);
    expect(screen.queryByTestId("pay-card")).toBeNull();
  });
});

describe("paying online first", () => {
  let openURL: jest.SpyInstance;
  beforeEach(() => { openURL = jest.spyOn(Linking, "openURL").mockResolvedValue(true as never); payOrder.mockReset(); });
  afterEach(() => openURL.mockRestore());
  const waiting = () => ({ ...view("submitted", "awaiting_payment"), pay_by: "2026-12-08T10:30:00Z" });

  it("shows the payment ask, opens the Razorpay page, and never calls coming back paid", async () => {
    getOrder.mockResolvedValue(waiting());
    payOrder.mockResolvedValue({ checkout_url: "https://rzp.io/i/abc", pay_by: "2026-12-08T10:30:00Z" });
    await open();
    await tick(0);
    expect(text()).toContain("Waiting for your payment");
    expect(text()).not.toContain("Say this code");
    const calls = getOrder.mock.calls.length;
    await press("Pay ₹6 online");
    expect(payOrder).toHaveBeenCalledWith(ID, "secret");
    expect(openURL).toHaveBeenCalledWith("https://rzp.io/i/abc");
    expect(getOrder.mock.calls.length).toBeGreaterThan(calls);
    expect(text()).toContain("Finished paying?");
    expect(text()).not.toMatch(/Paid|Payment received/);
    await close();
  });

  it("refuses a payment link that is not Razorpay's", async () => {
    getOrder.mockResolvedValue(waiting());
    payOrder.mockResolvedValue({ checkout_url: "https://evil.example/pay", pay_by: "2026-12-08T10:30:00Z" });
    await open();
    await tick(0);
    await press("Pay ₹6 online");
    expect(openURL).not.toHaveBeenCalled();
    expect(text()).toContain("Could not open the payment page");
    await close();
  });

  it("shows no payment ask once the shop has the order", async () => {
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    await open();
    await tick(0);
    expect(screen.queryByTestId("online-pay-card")).toBeNull();
    await close();
  });
});
