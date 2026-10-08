// The order screen's promises, state by state: the website's order page tests (apps/web/src/pages/OrderPage.test.tsx)
// carried over, plus paying by UPI from the app. The server, the keystore, the UPI app and the browser are pretend:
// nothing here leaves the machine. (This file lives in src/, not app/, because every file in app/ is a screen.)
import { AppState, Platform } from "react-native";
import { act, fireEvent, render, screen } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider, focusManager, notifyManager } from "@tanstack/react-query";
import * as Haptics from "expo-haptics";
import * as IntentLauncher from "expo-intent-launcher";
import * as WebBrowser from "expo-web-browser";
import { router } from "expo-router";
import OrderScreen from "../../app/o/[orderId]";
import { ApiError, api, type Schemas } from "../api";
import { claimPaid, getDetails } from "../pay/finflow";
import { markOpen, wasOpen } from "../pay/open";
import { CONFIRM_MS, PAYMENT_REFRESH_MS } from "../pay/usePayment";
import { rememberOrder, saveSecret, savedOrders } from "../store";
import { POLL_FAST_MS, POLL_MS, POLL_SLOW_AFTER_MS, POLL_SLOW_MS, RETRY_MAX_MS } from "./logic";

const mockParams: { orderId: string; from?: string } = { orderId: "" };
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
jest.mock("expo-intent-launcher", () => ({ startActivityAsync: jest.fn() }));
jest.mock("expo-web-browser", () => ({ openBrowserAsync: jest.fn() }));
// motion is switched off, as on a phone that asks for reduced motion: these tests are about what is said, not how it moves
jest.mock("../ui/motion", () => ({ ...jest.requireActual("../ui/motion"), useReducedMotion: () => true }));
jest.mock("../api", () => {
  const real = jest.requireActual("../api");
  return { ...real, api: { ...real.api, getOrder: jest.fn(), cancelOrder: jest.fn(), payOrder: jest.fn(), refreshPayment: jest.fn() } };
});
jest.mock("../pay/finflow", () => ({ ...jest.requireActual("../pay/finflow"), getDetails: jest.fn(), claimPaid: jest.fn() }));

const getOrder = jest.mocked(api.getOrder);
const cancelOrder = jest.mocked(api.cancelOrder);
const payOrder = jest.mocked(api.payOrder);
const refreshPayment = jest.mocked(api.refreshPayment);
const details = jest.mocked(getDetails);
const claim = jest.mocked(claimPaid);
const launch = jest.mocked(IntentLauncher.startActivityAsync);
const browser = jest.mocked(WebBrowser.openBrowserAsync);
const success = jest.mocked(Haptics.notificationAsync);
const tickHaptic = jest.mocked(Haptics.impactAsync);
const go = jest.mocked(router.replace);

const ID = "11111111-2222-3333-4444-555555555555";
const PAGE = "https://pay.example/pay/tok_abc";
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
const open = async (query: { from?: string } = {}) => {
  mockParams.orderId = ID;
  mockParams.from = query.from;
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
  for (const m of [getOrder, cancelOrder, payOrder, refreshPayment, details, claim, launch, browser]) m.mockReset();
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
    const asks = () => [screen.queryByText("Pay at the counter") !== null, screen.queryByText("Say this code at the counter") !== null];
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
    expect(screen.getByText("Cancel this print request?")).toBeTruthy();
    expect(button("Cancel this print")).toBeNull();
    await press("Keep it");
    expect(screen.queryByText("Cancel this print request?")).toBeNull();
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

// Online payment (payment_mode "finflow") through a payment service that confirms by itself. The shop sees nothing
// until the server says the order is paid.
describe("paying online (a service that confirms by itself)", () => {
  type Extra = Partial<Order> & { job?: Job; order?: Order["status"]; file?: Partial<Schemas["OrderJobView"]> };
  const online = ({ job = "awaiting_payment", order = "submitted", file = {}, ...extra }: Extra = {}): Order => {
    const v = view(order, job);
    return { ...v, payment_mode: "finflow", payment_status: "pending", pay_by: new Date(Date.now() + 14 * 60_000).toISOString(), refund_status: null, refund_paise: 0,
      can_cancel: order === "submitted" && job === "awaiting_payment", ...extra,
      jobs: [{ ...v.jobs[0], customer_message: job === "awaiting_payment" ? "Waiting for your payment." : v.jobs[0].customer_message, ...file }] };
  };
  const payButton = () => button("Pay ₹6");

  it("an unpaid order shows the amount, one pay button, the time left, and never the counter", async () => {
    getOrder.mockResolvedValue(online());
    await open();
    await tick(0);
    expect(payButton()).toBeTruthy();
    expect(screen.getByText("Pay within 14 min. The shop sees your request once it is paid.")).toBeTruthy();
    expect(screen.getByText("Waiting for your payment.")).toBeTruthy();
    expect(button("Cancel this print")).toBeTruthy();
    expect(text()).not.toMatch(/at the counter/i);
    await tick(60_000);                                              // the clock moves; nobody came back, so the payment service is not asked
    expect(screen.getByText(/Pay within 13 min\./)).toBeTruthy();
    expect(refreshPayment).not.toHaveBeenCalled();
  });

  it("Pay opens the pay page in the in-app browser; when it closes the server is asked and the screen only confirms", async () => {
    getOrder.mockResolvedValue(online({ payment_rail: "verified" }));
    payOrder.mockResolvedValue({ checkout_url: PAGE, pay_by: new Date().toISOString() });
    refreshPayment.mockResolvedValue({ payment_status: "pending" });
    browser.mockResolvedValue({ type: "cancel" } as never);          // an iPhone answers when the browser is closed
    await open();
    await tick(0);
    await press("Pay ₹6");
    expect(payOrder).toHaveBeenCalledWith(ID, "secret");
    expect(browser).toHaveBeenCalledWith(PAGE);
    expect(launch).not.toHaveBeenCalled();
    expect(details).not.toHaveBeenCalled();
    expect(screen.getByText("Confirming your payment. Do not pay again.")).toBeTruthy();
    expect(payButton()).toBeNull();
    expect(text()).not.toMatch(/Paid online/);                       // coming back proves nothing
    expect(refreshPayment).toHaveBeenCalledTimes(1);
    expect(refreshPayment).toHaveBeenCalledWith(ID, "secret");
    await tick(CONFIRM_MS);
    expect(screen.getByText("Not confirmed yet. If money left your account it will be confirmed or returned automatically.")).toBeTruthy();
    expect(payButton()).toBeTruthy();
    refreshPayment.mockResolvedValue({ payment_status: "paid" });
    getOrder.mockResolvedValue(online({ payment_rail: "verified", payment_status: "paid", pay_by: null, job: "awaiting_approval" }));
    await tick(PAYMENT_REFRESH_MS);
    expect(screen.getByText("Paid online · ₹6")).toBeTruthy();       // only the server's word
    expect(payButton()).toBeNull();
  });

  it("on Android the browser answers at once: the app coming back to the front is the browser closing", async () => {
    os = "android";
    getOrder.mockResolvedValue(online({ payment_rail: "verified" }));
    payOrder.mockResolvedValue({ checkout_url: PAGE, pay_by: new Date().toISOString() });
    refreshPayment.mockResolvedValue({ payment_status: "pending" });
    browser.mockResolvedValue({ type: "opened" } as never);
    await open();
    await tick(0);
    await press("Pay ₹6");
    expect(browser).toHaveBeenCalledWith(PAGE);
    expect(launch).not.toHaveBeenCalled();                           // this rail never opens a UPI app by itself
    expect(refreshPayment).not.toHaveBeenCalled();
    await toFront("active");
    expect(refreshPayment).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Confirming your payment. Do not pay again.")).toBeTruthy();
    await toFront("active");                                         // coming to the front again later asks nothing new
    expect(refreshPayment).toHaveBeenCalledTimes(1);
  });

  it("when the pay page cannot be opened it says so in the server's words and lets the customer try again", async () => {
    getOrder.mockResolvedValue(online());
    payOrder.mockRejectedValue(new ApiError("payments_unavailable", "Online payment is not available right now. Please try again shortly.", 503));
    await open();
    await tick(0);
    await press("Pay ₹6");
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(screen.getByText("Online payment is not available right now. Please try again shortly.")).toBeTruthy();
    expect(browser).not.toHaveBeenCalled();
    expect(payButton()!.props.accessibilityState).toMatchObject({ disabled: false, busy: false });
  });

  it("a pay address that is not http(s) is never opened", async () => {
    getOrder.mockResolvedValue(online());
    payOrder.mockResolvedValue({ checkout_url: "javascript:alert(1)", pay_by: new Date().toISOString() });
    await open();
    await tick(0);
    await press("Pay ₹6");
    expect(browser).not.toHaveBeenCalled();
    expect(screen.getByText("Could not open the payment. Please try again.")).toBeTruthy();
  });

  it("opened by the pay page's link it only confirms: no pay button for a minute, the server is asked once and then every 30 s", async () => {
    getOrder.mockResolvedValue(online());
    refreshPayment.mockResolvedValue({ payment_status: "pending" });
    await open({ from: "payment" });
    await tick(0);
    expect(screen.getByText("Confirming your payment. Do not pay again.")).toBeTruthy();
    expect(payButton()).toBeNull();
    expect(text()).not.toMatch(/Paid online/);
    expect(router.setParams).toHaveBeenCalledWith({ from: undefined });       // coming back to the screen would not start this again
    expect(refreshPayment).toHaveBeenCalledTimes(1);
    expect(refreshPayment).toHaveBeenCalledWith(ID, "secret");
    await tick(PAYMENT_REFRESH_MS - 1000);
    expect(refreshPayment).toHaveBeenCalledTimes(1);
    await tick(1000);
    expect(refreshPayment).toHaveBeenCalledTimes(2);
    expect(payButton()).toBeNull();
    await tick(CONFIRM_MS - PAYMENT_REFRESH_MS);
    expect(screen.getByText("Not confirmed yet. If money left your account it will be confirmed or returned automatically.")).toBeTruthy();
    expect(payButton()).toBeTruthy();
    expect(refreshPayment).toHaveBeenCalledTimes(3);
    refreshPayment.mockResolvedValue({ payment_status: "paid" });
    getOrder.mockResolvedValue(online({ payment_status: "paid", pay_by: null, job: "awaiting_approval" }));
    await tick(PAYMENT_REFRESH_MS);
    expect(screen.getByText("Paid online · ₹6")).toBeTruthy();
    expect(payButton()).toBeNull();
    const asked = refreshPayment.mock.calls.length;
    await tick(PAYMENT_REFRESH_MS * 3);
    expect(refreshPayment).toHaveBeenCalledTimes(asked);
  });

  it("a payment that did not go through can be tried again while the order is open", async () => {
    getOrder.mockResolvedValue(online({ payment_status: "failed" }));
    await open();
    await tick(0);
    expect(screen.getByText("Payment did not go through. Try again.")).toBeTruthy();
    expect(payButton()).toBeTruthy();
  });

  it("an order that ran out of time unpaid offers a new order, not a payment", async () => {
    getOrder.mockResolvedValue(online({ payment_status: "failed", order: "expired", job: "expired", pay_by: null }));
    await open();
    await tick(0);
    expect(screen.getByText("Payment was not completed in time. Start a new order.")).toBeTruthy();
    expect(payButton()).toBeNull();
    expect(button("Print another file")).toBeTruthy();
  });

  it("a paid order shows a quiet mark and then the usual status, and never asks for money at the counter", async () => {
    getOrder.mockResolvedValue(online({ payment_status: "paid", pay_by: null, job: "awaiting_approval" }));
    await open();
    await tick(0);
    expect(screen.getByText("Paid online · ₹6")).toBeTruthy();
    expect(screen.getByText("Waiting for the shop to approve your print.")).toBeTruthy();
    expect(screen.getByText("Say this code at the counter")).toBeTruthy();
    expect(text()).not.toMatch(/pay at the counter/i);
    expect(payButton()).toBeNull();
  });

  it("says where the money is when it goes back", async () => {
    const cases = [
      ["pending", "₹6 is being refunded to you.", "Refund on its way"],
      ["refunded", "₹6 was refunded.", "Refunded"],
      ["failed", "The refund could not be completed automatically. Please ask at the counter.", "Refund: ask at the counter"],
    ] as const;
    for (const [refund, line, onTheFile] of cases) {
      getOrder.mockResolvedValue(online({ payment_status: refund === "refunded" ? "refunded" : "paid", pay_by: null, order: "closed", job: "rejected",
        refund_status: refund, refund_paise: 600, file: { refund_status: refund, amount_paise: 600 } }));
      await open();
      await tick(0);
      expect(screen.getByText(line)).toBeTruthy();
      expect(screen.getByText(onTheFile)).toBeTruthy();
      await close();
    }
  });

  it("an order paid at the counter is untouched, even opened by the pay page's link", async () => {
    getOrder.mockResolvedValue(view("submitted", "awaiting_approval"));
    await open({ from: "payment" });
    await tick(0);
    expect(screen.getByText("Pay at the counter")).toBeTruthy();
    expect(screen.getByText("Say this code at the counter")).toBeTruthy();
    expect(button(/^Pay/)).toBeNull();
    expect(text()).not.toMatch(/Confirming|Paid online|refund/i);
    await tick(CONFIRM_MS * 2);
    expect(refreshPayment).not.toHaveBeenCalled();
  });

  it("the cancel question says nothing about money on this rail", async () => {
    getOrder.mockResolvedValue(online({ payment_rail: "verified", payment_status: "paid", pay_by: null, job: "awaiting_approval", can_cancel: true }));
    await open();
    await tick(0);
    await press("Cancel this print");
    expect(screen.getByText("Cancel this print request?")).toBeTruthy();
  });
});

// Paid by UPI straight to the shop's own UPI ID (payment_rail "upi_direct"). On Android the app opens the UPI app
// itself and says "I have paid" for the customer when the UPI app hands back. That proves nothing: the shopkeeper
// checks his own UPI app and approves or rejects.
describe("paying the shop by UPI", () => {
  type Extra = Partial<Order> & { job?: Job; order?: Order["status"]; file?: Partial<Schemas["OrderJobView"]> };
  const upi = ({ job = "awaiting_payment", order = "submitted", file = {}, ...extra }: Extra = {}): Order => {
    const v = view(order, job);
    return { ...v, payment_mode: "finflow", payment_rail: "upi_direct", payment_claimed: false, payment_status: "pending",
      pay_by: new Date(Date.now() + 20 * 60_000).toISOString(), refund_status: null, refund_paise: 0, can_cancel: order === "submitted", ...extra,
      jobs: [{ ...v.jobs[0], customer_message: job === "awaiting_payment" ? "Waiting for your payment." : v.jobs[0].customer_message, ...file }] };
  };
  const claimed = (extra: Extra = {}) => upi({ payment_claimed: true, file: { customer_message: "Waiting for the shop to approve your print." }, ...extra });
  const payButton = () => button("Pay ₹6 by UPI");
  const anyPayButton = () => button(/^Pay/);
  const ready = async (answer: unknown, order: Order = upi()) => {
    os = "android";
    getOrder.mockResolvedValue(order);
    payOrder.mockResolvedValue({ checkout_url: PAGE, pay_by: new Date().toISOString() });
    details.mockResolvedValue({ status: "created", amount_paise: 600, upi_uri: UPI });
    claim.mockResolvedValue("claimed");
    refreshPayment.mockResolvedValue({ payment_status: "pending" });
    if (answer instanceof Error) launch.mockRejectedValue(answer); else launch.mockResolvedValue(answer as never);
    await open();
    await tick(0);
  };

  it("an unpaid order has the amount, one button that says by UPI, and the time left", async () => {
    await ready({ resultCode: 0 });
    expect(payButton()).toBeTruthy();
    expect(screen.getByText("To pay")).toBeTruthy();
    expect(screen.getByText("Pay within 20 min. Your UPI app opens with the amount filled in.")).toBeTruthy();
    expect(screen.queryByText("Say this code at the counter")).toBeNull();
    expect(button("Cancel this print")).toBeTruthy();
    expect(text()).not.toMatch(/at the counter/i);
    expect(refreshPayment).not.toHaveBeenCalled();
    expect(payOrder).not.toHaveBeenCalled();
  });

  it("Pay opens the UPI app with the amount; on success the shop is told and the screen says paid, the shop is confirming", async () => {
    await ready({ resultCode: -1, extra: { response: "txnId=AXI1&responseCode=00&Status=SUCCESS&txnRef=abc123&ApprovalRefNo=412345678901" } });
    getOrder.mockResolvedValue(claimed());                           // what the server says once it has been told
    await press("Pay ₹6 by UPI");
    expect(payOrder).toHaveBeenCalledWith(ID, "secret");
    expect(details).toHaveBeenCalledWith(PAGE);
    expect(launch).toHaveBeenCalledTimes(1);
    expect(launch).toHaveBeenCalledWith("android.intent.action.VIEW", { data: UPI });
    expect(claim).toHaveBeenCalledWith(PAGE, "412345678901");
    expect(browser).not.toHaveBeenCalled();
    expect(screen.getByText("Paid ₹6. The shop is confirming.")).toBeTruthy();
    expect(screen.getByText("The shop approves your print once it sees the money.")).toBeTruthy();
    expect(success).toHaveBeenCalledWith("success");
    expect(anyPayButton()).toBeNull();
    expect(screen.getByText("Say this code at the counter")).toBeTruthy();
    expect(text()).not.toMatch(/successful|Paid by UPI|Paid online/i);                // the phone's word is not proof
    expect(await wasOpen(ID)).toBe(false);
    await tick(POLL_MS * 2);                                         // and it stays, poll after poll
    expect(screen.getByText("Paid ₹6. The shop is confirming.")).toBeTruthy();
    getOrder.mockResolvedValue(claimed({ payment_status: "paid", pay_by: null, job: "approved", file: {} }));
    await tick(POLL_MS);                                             // the shopkeeper approved: now it is paid
    expect(screen.getByText("Paid by UPI · ₹6")).toBeTruthy();
    expect(screen.queryByText("Paid ₹6. The shop is confirming.")).toBeNull();
  });

  it("submitted (the bank has not answered yet) is told to the shop the same way", async () => {
    await ready({ resultCode: -1, extra: { response: "txnId=T9&Status=SUBMITTED" } });
    await press("Pay ₹6 by UPI");
    expect(claim).toHaveBeenCalledWith(PAGE, "T9");
    expect(screen.getByText("Paid ₹6. The shop is confirming.")).toBeTruthy();
  });

  it("the button is busy from the press until the UPI app has answered: never two payments", async () => {
    let answer!: (r: unknown) => void;
    await ready({ resultCode: 0 });
    launch.mockReturnValue(new Promise((resolve) => { answer = resolve as never; }) as never);
    await press("Pay ₹6 by UPI");
    expect(payButton()!.props.accessibilityState).toMatchObject({ busy: true, disabled: true });
    await press("Pay ₹6 by UPI");
    await press("Pay ₹6 by UPI");
    expect(payOrder).toHaveBeenCalledTimes(1);
    expect(launch).toHaveBeenCalledTimes(1);
    expect(await wasOpen(ID)).toBe(true);
    await act(async () => { answer({ resultCode: 0 }); });
    await tick(0);
    expect(payButton()!.props.accessibilityState).toMatchObject({ busy: false, disabled: false });
  });

  it("the UPI app says it failed: nothing was taken, and the pay button is there again", async () => {
    await ready({ resultCode: -1, extra: { response: "Status=FAILURE&responseCode=ZM" } });
    await press("Pay ₹6 by UPI");
    expect(screen.getByText("The payment did not go through. Nothing was taken.")).toBeTruthy();
    expect(payButton()).toBeTruthy();
    expect(claim).not.toHaveBeenCalled();
    expect(success).toHaveBeenCalledWith("warning");
  });

  it("the customer backed out: the pay button, no error, and a quiet way to say it was paid after all", async () => {
    await ready({ resultCode: 0 });
    await press("Pay ₹6 by UPI");
    expect(payButton()).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(text()).not.toMatch(/did not go through|Did the payment/);
    expect(claim).not.toHaveBeenCalled();
    await press("I already paid");
    expect(claim).toHaveBeenCalledWith(PAGE, null);
    expect(screen.getByText("Paid ₹6. The shop is confirming.")).toBeTruthy();
  });

  it("no answer from the UPI app: it asks, and Yes tells the shop", async () => {
    await ready({ resultCode: -1 });
    await press("Pay ₹6 by UPI");
    expect(screen.getByText("Did the payment go through?")).toBeTruthy();
    expect(anyPayButton()).toBeNull();
    expect(claim).not.toHaveBeenCalled();                            // never a guess
    expect(text()).not.toMatch(/Paid ₹6/);
    await press("Yes, I paid");
    expect(claim).toHaveBeenCalledWith(PAGE, null);
    expect(payOrder).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Paid ₹6. The shop is confirming.")).toBeTruthy();
    expect(success).toHaveBeenCalledWith("success");
  });

  it("no answer from the UPI app: No goes back to the pay button", async () => {
    await ready({ resultCode: -1 });
    await press("Pay ₹6 by UPI");
    await press("No, try again");
    expect(payButton()).toBeTruthy();
    expect(screen.queryByText("Did the payment go through?")).toBeNull();
    expect(claim).not.toHaveBeenCalled();
    expect(await wasOpen(ID)).toBe(false);
  });

  it("the shop could not be told: it says so and only offers to tell again, never to pay again", async () => {
    await ready({ resultCode: -1, extra: { response: "Status=SUCCESS&txnId=T1" } });
    claim.mockRejectedValueOnce(new ApiError("network", "Could not reach the payment service. Check your connection and try again."));
    await press("Pay ₹6 by UPI");
    expect(screen.getByText("The shop has not been told you paid.")).toBeTruthy();
    expect(screen.getByText("Could not reach the payment service. Check your connection and try again.")).toBeTruthy();
    expect(anyPayButton()).toBeNull();
    await press("Tell the shop again");
    expect(claim).toHaveBeenLastCalledWith(PAGE, "T1");
    expect(launch).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Paid ₹6. The shop is confirming.")).toBeTruthy();
  });

  it("no UPI app can be opened: the pay page opens in the browser, and when it closes the server is asked once", async () => {
    await ready(new Error("No Activity found to handle Intent"));
    browser.mockResolvedValue({ type: "opened" } as never);
    await press("Pay ₹6 by UPI");
    expect(browser).toHaveBeenCalledWith(PAGE);
    expect(claim).not.toHaveBeenCalled();
    expect(refreshPayment).not.toHaveBeenCalled();
    getOrder.mockResolvedValue(claimed());                           // the customer pressed "I have paid" on the pay page
    await toFront("active");
    expect(refreshPayment).toHaveBeenCalledTimes(1);
    expect(screen.getByText("The shop is checking your payment.")).toBeTruthy();
    await tick(CONFIRM_MS + PAYMENT_REFRESH_MS * 3);
    expect(refreshPayment).toHaveBeenCalledTimes(1);
    expect(text()).not.toMatch(/Confirming|Not confirmed yet/);
  });

  it("the payment gives no UPI address: the browser", async () => {
    await ready({ resultCode: -1 });
    details.mockResolvedValue({ status: "created", amount_paise: 600, upi_uri: null });
    browser.mockResolvedValue({ type: "opened" } as never);
    await press("Pay ₹6 by UPI");
    expect(launch).not.toHaveBeenCalled();
    expect(browser).toHaveBeenCalledWith(PAGE);
  });

  it("not Android (an iPhone): the pay page in the browser, and no UPI app is opened by the app", async () => {
    await ready({ resultCode: -1 });
    os = "ios";
    await close();
    browser.mockResolvedValue({ type: "cancel" } as never);
    await open();
    await tick(0);
    await press("Pay ₹6 by UPI");
    expect(browser).toHaveBeenCalledWith(PAGE);
    expect(launch).not.toHaveBeenCalled();
    expect(details).not.toHaveBeenCalled();
    expect(refreshPayment).toHaveBeenCalledTimes(1);                 // the browser closed: the server is asked once
    expect(payButton()).toBeTruthy();                                // nothing said on the pay page: the pay button is there at once
    expect(text()).not.toMatch(/Confirming|Not confirmed yet/);
  });

  it("the server will not take a payment any more: its words, and the order as it is now", async () => {
    await ready({ resultCode: -1 });
    payOrder.mockRejectedValue(new ApiError("payment_too_late", "It is too late to pay for this order.", 409));
    getOrder.mockResolvedValue(upi({ payment_status: "failed", order: "expired", job: "expired", pay_by: null }));
    await press("Pay ₹6 by UPI");
    expect(launch).not.toHaveBeenCalled();
    expect(screen.getByText("Payment was not completed in time. Start a new order. If you did pay, show the payment at the counter.")).toBeTruthy();
    expect(anyPayButton()).toBeNull();
  });

  it("opened again after a UPI app was opened and never answered: it asks instead of offering to pay again", async () => {
    await markOpen(ID);
    await ready({ resultCode: -1 });
    expect(screen.getByText("Did the payment go through?")).toBeTruthy();
    expect(anyPayButton()).toBeNull();
    await press("Yes, I paid");
    expect(payOrder).toHaveBeenCalledTimes(1);                       // the server continues the same payment
    expect(launch).not.toHaveBeenCalled();
    expect(claim).toHaveBeenCalledWith(PAGE, null);
    expect(screen.getByText("Paid ₹6. The shop is confirming.")).toBeTruthy();
  });

  it("opened by the pay page's link without having said paid: the pay button at once, and the server is asked only once", async () => {
    os = "android";
    getOrder.mockResolvedValue(upi());
    refreshPayment.mockResolvedValue({ payment_status: "pending" });
    await open({ from: "payment" });
    await tick(0);
    expect(payButton()).toBeTruthy();
    expect(text()).not.toMatch(/Confirming|Not confirmed yet/);
    expect(router.setParams).toHaveBeenCalledWith({ from: undefined });
    expect(refreshPayment).toHaveBeenCalledTimes(1);
    expect(refreshPayment).toHaveBeenCalledWith(ID, "secret");
    await tick(CONFIRM_MS + PAYMENT_REFRESH_MS * 3);
    expect(refreshPayment).toHaveBeenCalledTimes(1);
    expect(payButton()).toBeTruthy();
    expect(text()).not.toMatch(/Confirming|Not confirmed yet/);
  });

  it("once the server says the customer said paid: the shop is checking, no pay button, the code can be said", async () => {
    getOrder.mockResolvedValue(claimed());
    refreshPayment.mockResolvedValue({ payment_status: "pending" });
    await open({ from: "payment" });
    await tick(0);
    expect(screen.getByText("The shop is checking your payment.")).toBeTruthy();
    expect(screen.getByText("The shop approves your print once it sees the money.")).toBeTruthy();
    expect(screen.getByText("Waiting for the shop to approve your print.")).toBeTruthy();
    expect(screen.getByText("Say this code at the counter")).toBeTruthy();
    expect(anyPayButton()).toBeNull();
    expect(text()).not.toMatch(/Paid by UPI|Paid online|Confirming|Pay within|Paid ₹6/);   // saying so proves nothing
    await tick(CONFIRM_MS * 2);
    expect(anyPayButton()).toBeNull();                               // and no pay button comes back later
    expect(refreshPayment).toHaveBeenCalledTimes(1);
    await close();
    await open();                                                    // the same on a plain reopening
    await tick(0);
    expect(screen.getByText("The shop is checking your payment.")).toBeTruthy();
    expect(anyPayButton()).toBeNull();
  });

  it("once the shop approves, the paid mark says by UPI", async () => {
    getOrder.mockResolvedValue(claimed({ payment_status: "paid", pay_by: null, job: "approved", file: {} }));
    await open();
    await tick(0);
    expect(screen.getByText("Paid by UPI · ₹6")).toBeTruthy();
    expect(screen.getByText("Say this code at the counter")).toBeTruthy();
    expect(text()).not.toMatch(/Paid online|checking your payment/);
    expect(anyPayButton()).toBeNull();
  });

  it("when the shop rejects or does not answer, it says the payment was not confirmed and where to get it back", async () => {
    for (const [order, job] of [["closed", "rejected"], ["expired", "expired"]] as const) {
      getOrder.mockResolvedValue(claimed({ payment_status: "failed", pay_by: null, order, job, file: {} }));
      await open();
      await tick(0);
      expect(screen.getByText("The shop did not confirm your payment. If you paid, show the payment at the counter and the shop will return it.")).toBeTruthy();
      expect(text()).not.toMatch(/not completed in time/);
      expect(anyPayButton()).toBeNull();
      await close();
    }
    // never said paid and ran out of time
    getOrder.mockResolvedValue(upi({ payment_status: "failed", pay_by: null, order: "expired", job: "expired" }));
    await open();
    await tick(0);
    expect(screen.getByText("Payment was not completed in time. Start a new order. If you did pay, show the payment at the counter.")).toBeTruthy();
    await close();
    // cancelled by the customer after saying paid: only where to get the money back
    getOrder.mockResolvedValue(claimed({ payment_status: "failed", pay_by: null, order: "cancelled", job: "cancelled", file: {} }));
    await open();
    await tick(0);
    expect(screen.getByText("If you paid, show the payment at the counter and the shop will return it.")).toBeTruthy();
    expect(text()).not.toMatch(/did not confirm|not completed in time/);
  });

  it("money the shop owes back is collected at the counter, for the order and for each file", async () => {
    getOrder.mockResolvedValue(claimed({ payment_status: "paid", pay_by: null, order: "closed", job: "failed", amount_paise: 1000,
      refund_status: "failed", refund_paise: 600, file: { refund_status: "failed", amount_paise: 600 } }));
    await open();
    await tick(0);
    expect(screen.getByText("The shop owes you ₹6 back. Collect it at the counter.")).toBeTruthy();
    expect(screen.getByText("Collect ₹6 back at the counter")).toBeTruthy();
    expect(text()).not.toMatch(/could not be completed automatically|Refund: ask/);
  });

  it("cancelling after saying paid, or once paid, first says to ask the shop for the money", async () => {
    for (const order of [claimed(), claimed({ payment_status: "paid", pay_by: null, job: "awaiting_approval" })]) {
      getOrder.mockResolvedValue(order);
      await open();
      await tick(0);
      await press("Cancel this print");
      expect(screen.getByText("Cancel this print request? If you already paid, ask the shop to return it.")).toBeTruthy();
      await close();
    }
    getOrder.mockResolvedValue(upi());                               // nothing said, nothing paid: the plain question
    await open();
    await tick(0);
    await press("Cancel this print");
    expect(screen.getByText("Cancel this print request?")).toBeTruthy();
    expect(cancelOrder).not.toHaveBeenCalled();
  });
});
