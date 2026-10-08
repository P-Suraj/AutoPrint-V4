// Paying, branch by branch, with a pretend phone: no UPI app, no browser, no network.
import { ApiError } from "../api";
import { OPEN_FAILED, PAY_START, TELL_FAILED, createPayFlow, type PayDeps, type PayLocal } from "./flow";
import type { UpiResult } from "./upiResponse";

jest.mock("expo-file-system", () => ({ File: function MockFile() { /* not used here */ }, UploadTask: function MockUploadTask() { /* not used here */ } }));

const PAGE = "https://pay.example/pay/tok_abc";
const UPI = "upi://pay?pa=shop%40upi&pn=Test%20Shop&am=6.00&cu=INR&tn=AutoPrint%20K7QD&tr=abc123";
const OK = -1;
const CANCELED = 0;

type Later<T> = { promise: Promise<T>; resolve: (v: T) => void; reject: (e: unknown) => void };
function later<T>(): Later<T> {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((a, b) => { resolve = a; reject = b; });
  return { promise, resolve, reject };
}

function phone(over: Partial<PayDeps> = {}, rail: string | null = "upi_direct") {
  let state: PayLocal = { ...PAY_START };
  const seen: PayLocal[] = [];
  let mark = false;
  const deps = {
    platform: "android",
    order: jest.fn(() => ({ rail, amountPaise: 600 as number | null })),
    payOrder: jest.fn(async () => ({ checkout_url: PAGE })),
    getDetails: jest.fn(async () => ({ status: "created", amount_paise: 600 as number | null, upi_uri: UPI as string | null })),
    claimPaid: jest.fn(async (_url: string, _ref: string | null) => "claimed"),
    launchUpi: jest.fn(async (_uri: string): Promise<UpiResult> => ({ resultCode: OK, extra: { response: "txnId=T1&Status=SUCCESS&ApprovalRefNo=4123" } })),
    openBrowser: jest.fn(async (_url: string) => undefined),
    settle: jest.fn(),
    markOpen: jest.fn(async () => { mark = true; }),
    clearOpen: jest.fn(async () => { mark = false; }),
    wasOpen: jest.fn(async () => mark),
    refresh: jest.fn(async () => undefined as unknown),
    haptic: jest.fn(),
    set: jest.fn((patch: Partial<PayLocal>) => { state = { ...state, ...patch }; seen.push(state); }),
    ...over,
  };
  return { deps, flow: createPayFlow(deps), state: () => state, seen, marked: () => mark, setMark: (m: boolean) => { mark = m; } };
}

describe("pay by UPI on Android", () => {
  it("the UPI app says success: the shop is told, with the reference, and the order is read again", async () => {
    const p = phone();
    await p.flow.pay();
    expect(p.deps.payOrder).toHaveBeenCalledTimes(1);
    expect(p.deps.getDetails).toHaveBeenCalledWith(PAGE);
    expect(p.deps.launchUpi).toHaveBeenCalledWith(UPI);
    expect(p.deps.claimPaid).toHaveBeenCalledWith(PAGE, "4123");
    expect(p.state()).toEqual({ stage: "said", busy: false, appFailed: false, backedOut: false, error: null });
    expect(p.deps.haptic).toHaveBeenCalledWith("success");
    expect(p.deps.refresh).toHaveBeenCalledTimes(1);
    expect(p.deps.openBrowser).not.toHaveBeenCalled();
    expect(p.marked()).toBe(false);
    expect(p.seen[0]).toMatchObject({ stage: "ready", busy: true });                 // busy from the press
    expect(p.seen.slice(0, -1).every((s) => s.busy)).toBe(true);                     // and until the answer is dealt with
  });

  it("submitted (the bank has not answered) is told to the shop the same way", async () => {
    const p = phone({ launchUpi: jest.fn(async () => ({ resultCode: OK, extra: { response: "txnId=T9&Status=SUBMITTED" } })) });
    await p.flow.pay();
    expect(p.deps.claimPaid).toHaveBeenCalledWith(PAGE, "T9");
    expect(p.state().stage).toBe("said");
  });

  it("success without a reference is told without one", async () => {
    const p = phone({ launchUpi: jest.fn(async () => ({ resultCode: OK, extra: { response: "Status=SUCCESS" } })) });
    await p.flow.pay();
    expect(p.deps.claimPaid).toHaveBeenCalledWith(PAGE, null);
  });

  it("the UPI app says failure: nothing is told, the pay button is back with the reason", async () => {
    const p = phone({ launchUpi: jest.fn(async () => ({ resultCode: OK, extra: { response: "Status=FAILURE&responseCode=ZM" } })) });
    await p.flow.pay();
    expect(p.deps.claimPaid).not.toHaveBeenCalled();
    expect(p.state()).toEqual({ stage: "ready", busy: false, appFailed: true, backedOut: false, error: null });
    expect(p.deps.haptic).toHaveBeenCalledWith("warning");
    expect(p.marked()).toBe(false);
    await p.flow.pay();                                                              // trying again clears the reason while it runs
    expect(p.seen.find((s) => s.busy && !s.appFailed)).toBeTruthy();
  });

  it("the customer backed out: the pay button is back, with no error", async () => {
    const p = phone({ launchUpi: jest.fn(async () => ({ resultCode: CANCELED })) });
    await p.flow.pay();
    expect(p.deps.claimPaid).not.toHaveBeenCalled();
    expect(p.state()).toEqual({ stage: "ready", busy: false, appFailed: false, backedOut: true, error: null });
    expect(p.deps.haptic).not.toHaveBeenCalled();
    expect(p.marked()).toBe(false);
  });

  it("no answer from the UPI app: the customer is asked, and nothing is guessed", async () => {
    const p = phone({ launchUpi: jest.fn(async () => ({ resultCode: OK })) });
    await p.flow.pay();
    expect(p.state()).toEqual({ stage: "ask", busy: false, appFailed: false, backedOut: false, error: null });
    expect(p.deps.claimPaid).not.toHaveBeenCalled();
    expect(p.deps.refresh).not.toHaveBeenCalled();
    expect(p.marked()).toBe(true);                                                   // the question survives the app being closed
  });

  it("Yes, I paid: the shop is told (no reference), using the same payment", async () => {
    const p = phone({ launchUpi: jest.fn(async () => ({ resultCode: OK })) });
    await p.flow.pay();
    await p.flow.tell();
    expect(p.deps.payOrder).toHaveBeenCalledTimes(1);                                // the address is remembered, not asked for again
    expect(p.deps.claimPaid).toHaveBeenCalledWith(PAGE, null);
    expect(p.state().stage).toBe("said");
    expect(p.deps.haptic).toHaveBeenCalledWith("success");
    expect(p.marked()).toBe(false);
  });

  it("No, try again: back to the pay button, nothing told", async () => {
    const p = phone({ launchUpi: jest.fn(async () => ({ resultCode: OK })) });
    await p.flow.pay();
    await p.flow.notPaid();
    expect(p.state()).toEqual({ stage: "ready", busy: false, appFailed: false, backedOut: false, error: null });
    expect(p.deps.claimPaid).not.toHaveBeenCalled();
    expect(p.marked()).toBe(false);
  });

  it("no UPI app can be opened: the pay page opens in the browser instead", async () => {
    const p = phone({ launchUpi: jest.fn(async () => { throw new Error("No Activity found to handle Intent"); }) });
    await p.flow.pay();
    expect(p.deps.openBrowser).toHaveBeenCalledWith(PAGE);
    expect(p.deps.claimPaid).not.toHaveBeenCalled();
    expect(p.state()).toEqual({ stage: "ready", busy: false, appFailed: false, backedOut: false, error: null });
    expect(p.marked()).toBe(false);
  });

  it("details without a UPI address: the browser", async () => {
    const p = phone({ getDetails: jest.fn(async () => ({ status: "created", amount_paise: 600, upi_uri: null })) });
    await p.flow.pay();
    expect(p.deps.launchUpi).not.toHaveBeenCalled();
    expect(p.deps.openBrowser).toHaveBeenCalledWith(PAGE);
    expect(p.state().busy).toBe(false);
  });

  it("an amount that is not the order's is never opened by itself: the browser", async () => {
    const p = phone({ getDetails: jest.fn(async () => ({ status: "created", amount_paise: 60000, upi_uri: UPI })) });
    await p.flow.pay();
    expect(p.deps.launchUpi).not.toHaveBeenCalled();
    expect(p.deps.openBrowser).toHaveBeenCalledWith(PAGE);
  });

  it("a payment that already moved on (said paid, confirmed, closed) opens nothing: the server is asked to check", async () => {
    for (const status of ["claimed", "captured", "expired", "voided"]) {
      const p = phone({ getDetails: jest.fn(async () => ({ status, amount_paise: 600, upi_uri: null })) });
      await p.flow.pay();
      expect(p.deps.settle).toHaveBeenCalledTimes(1);
      expect(p.deps.launchUpi).not.toHaveBeenCalled();
      expect(p.deps.openBrowser).not.toHaveBeenCalled();
      expect(p.state()).toEqual({ stage: "ready", busy: false, appFailed: false, backedOut: false, error: null });
    }
  });

  it("the server will not start a payment: its words, and the order is read again when it has moved on", async () => {
    const p = phone({ payOrder: jest.fn(async () => { throw new ApiError("payment_too_late", "It is too late to pay for this order.", 409); }) });
    await p.flow.pay();
    expect(p.state()).toEqual({ stage: "ready", busy: false, appFailed: false, backedOut: false, error: "It is too late to pay for this order." });
    expect(p.deps.refresh).toHaveBeenCalledTimes(1);
    expect(p.deps.getDetails).not.toHaveBeenCalled();
    const q = phone({ payOrder: jest.fn(async () => { throw new ApiError("payments_unavailable", "Online payment is not available right now. Please try again shortly.", 503); }) });
    await q.flow.pay();
    expect(q.state().error).toBe("Online payment is not available right now. Please try again shortly.");
    expect(q.deps.refresh).not.toHaveBeenCalled();
  });

  it("a pay address that is not http(s) is never used", async () => {
    for (const bad of ["javascript:alert(1)", "upi://pay?pa=evil@upi", "file:///x", ""]) {
      const p = phone({ payOrder: jest.fn(async () => ({ checkout_url: bad })) });
      await p.flow.pay();
      expect(p.state().error).toBe(OPEN_FAILED);
      expect(p.deps.getDetails).not.toHaveBeenCalled();
      expect(p.deps.launchUpi).not.toHaveBeenCalled();
      expect(p.deps.openBrowser).not.toHaveBeenCalled();
    }
  });

  it("the payment service cannot be reached: its words, the pay button again, nothing opened", async () => {
    const p = phone({ getDetails: jest.fn(async () => { throw new ApiError("network", "Could not reach the payment service. Check your connection and try again."); }) });
    await p.flow.pay();
    expect(p.state()).toMatchObject({ stage: "ready", busy: false, error: "Could not reach the payment service. Check your connection and try again." });
    expect(p.deps.launchUpi).not.toHaveBeenCalled();
    expect(p.deps.openBrowser).not.toHaveBeenCalled();
    const gone = phone({ getDetails: jest.fn(async () => { throw new ApiError("payment_not_found", "This payment is no longer open.", 404); }) });
    await gone.flow.pay();
    expect(gone.state().error).toBe("This payment is no longer open.");
    expect(gone.deps.refresh).toHaveBeenCalledTimes(1);
  });

  it("something unexpected is a plain sentence, never a crash", async () => {
    const p = phone({ payOrder: jest.fn(async () => { throw new TypeError("boom"); }) });
    await p.flow.pay();
    expect(p.state()).toMatchObject({ busy: false, error: OPEN_FAILED });
  });
});

describe("never two payments", () => {
  it("a second press while the UPI app is open does nothing", async () => {
    const answer = later<UpiResult>();
    const p = phone({ launchUpi: jest.fn(() => answer.promise) });
    const first = p.flow.pay();
    await Promise.resolve();
    await p.flow.pay();
    await p.flow.pay();
    await p.flow.notPaid();                                                           // nor can the question be answered before it is asked
    expect(p.state().busy).toBe(true);
    answer.resolve({ resultCode: OK, extra: { response: "Status=SUCCESS&txnId=T1" } });
    await first;
    expect(p.deps.payOrder).toHaveBeenCalledTimes(1);
    expect(p.deps.launchUpi).toHaveBeenCalledTimes(1);
    expect(p.deps.claimPaid).toHaveBeenCalledTimes(1);
    expect(p.state().stage).toBe("said");
  });

  it("the shop is told once, however often it is pressed", async () => {
    const told = later<string>();
    const p = phone({ launchUpi: jest.fn(async () => ({ resultCode: OK })), claimPaid: jest.fn(() => told.promise) });
    await p.flow.pay();
    const first = p.flow.tell();
    await p.flow.tell();
    await p.flow.pay();                                                               // and no new payment while telling
    told.resolve("claimed");
    await first;
    expect(p.deps.claimPaid).toHaveBeenCalledTimes(1);
    expect(p.deps.payOrder).toHaveBeenCalledTimes(1);
  });

  it("after an answer the button works again", async () => {
    const p = phone({ launchUpi: jest.fn(async () => ({ resultCode: CANCELED })) });
    await p.flow.pay();
    await p.flow.pay();
    expect(p.deps.launchUpi).toHaveBeenCalledTimes(2);
  });
});

describe("telling the shop", () => {
  it("fails: the customer is never sent back to pay again, only to try telling again", async () => {
    const claimPaid = jest.fn<Promise<string>, [string, string | null]>()
      .mockRejectedValueOnce(new ApiError("network", "Could not reach the payment service. Check your connection and try again."))
      .mockResolvedValue("claimed");
    const p = phone({ claimPaid });
    await p.flow.pay();
    expect(p.state()).toEqual({ stage: "unsent", busy: false, appFailed: false, backedOut: false, error: "Could not reach the payment service. Check your connection and try again." });
    expect(p.deps.haptic).not.toHaveBeenCalled();
    expect(p.marked()).toBe(true);
    await p.flow.tell();
    expect(claimPaid).toHaveBeenLastCalledWith(PAGE, "4123");                         // the same reference
    expect(p.state()).toEqual({ stage: "said", busy: false, appFailed: false, backedOut: false, error: null });
    expect(p.deps.launchUpi).toHaveBeenCalledTimes(1);
  });

  it("pressed too often: the service's words", async () => {
    const p = phone({ claimPaid: jest.fn(async () => { throw new ApiError("too_many_requests", "Too many tries. Wait a minute and try again.", 429); }) });
    await p.flow.pay();
    expect(p.state()).toMatchObject({ stage: "unsent", error: "Too many tries. Wait a minute and try again." });
  });

  it("something unexpected has its own plain sentence", async () => {
    const p = phone({ claimPaid: jest.fn(async () => { throw new Error("boom"); }) });
    await p.flow.pay();
    expect(p.state()).toMatchObject({ stage: "unsent", error: TELL_FAILED });
  });

  it("a payment closed meanwhile is not called paid: the order, read again, says what happened", async () => {
    for (const status of ["expired", "voided", "created"]) {
      const p = phone({ claimPaid: jest.fn(async () => status) });
      await p.flow.pay();
      expect(p.state()).toEqual({ stage: "ready", busy: false, appFailed: false, backedOut: false, error: null });
      expect(p.deps.haptic).not.toHaveBeenCalled();
      expect(p.deps.refresh).toHaveBeenCalledTimes(1);
    }
    const p = phone({ claimPaid: jest.fn(async () => "captured") });                  // the shop already confirmed
    await p.flow.pay();
    expect(p.state().stage).toBe("said");
  });

  it("a refresh that fails does not undo having told the shop", async () => {
    const p = phone({ refresh: jest.fn(async () => { throw new Error("offline"); }) });
    await p.flow.pay();
    expect(p.state()).toMatchObject({ stage: "said", error: null });
  });
});

describe("coming back to the screen while a payment is open", () => {
  it("asks whether it went through, and Yes tells the shop through the same payment", async () => {
    const p = phone();
    p.setMark(true);                                                                  // a UPI app was opened and our app was closed meanwhile
    await p.flow.resume();
    expect(p.state().stage).toBe("ask");
    await p.flow.tell();
    expect(p.deps.payOrder).toHaveBeenCalledTimes(1);                                 // the server continues the same payment
    expect(p.deps.launchUpi).not.toHaveBeenCalled();
    expect(p.deps.claimPaid).toHaveBeenCalledWith(PAGE, null);
    expect(p.state().stage).toBe("said");
  });

  it("with nothing open it shows the pay button as usual", async () => {
    const p = phone();
    await p.flow.resume();
    expect(p.state()).toEqual(PAY_START);
    expect(p.deps.set).not.toHaveBeenCalled();
  });

  it("Yes after the order ran out: the server's words, and the order is read again", async () => {
    const p = phone({ payOrder: jest.fn(async () => { throw new ApiError("payment_too_late", "It is too late to pay for this order.", 409); }) });
    p.setMark(true);
    await p.flow.resume();
    await p.flow.tell();
    expect(p.state()).toMatchObject({ stage: "unsent", error: "It is too late to pay for this order." });
    expect(p.deps.refresh).toHaveBeenCalled();
  });
});

describe("not Android, or a rail that confirms by itself", () => {
  it("iPhone and the web build: the pay page in the browser, no UPI app, no details", async () => {
    for (const platform of ["ios", "web"]) {
      const p = phone({ platform });
      await p.flow.pay();
      expect(p.deps.openBrowser).toHaveBeenCalledWith(PAGE);
      expect(p.deps.getDetails).not.toHaveBeenCalled();
      expect(p.deps.launchUpi).not.toHaveBeenCalled();
      expect(p.deps.claimPaid).not.toHaveBeenCalled();
      expect(p.state()).toEqual({ stage: "ready", busy: false, appFailed: false, backedOut: false, error: null });
    }
  });

  it("the verified rail: the browser, on every phone", async () => {
    for (const platform of ["android", "ios"]) {
      const p = phone({ platform }, "verified");
      await p.flow.pay();
      expect(p.deps.openBrowser).toHaveBeenCalledWith(PAGE);
      expect(p.deps.getDetails).not.toHaveBeenCalled();
      expect(p.deps.launchUpi).not.toHaveBeenCalled();
      expect(p.deps.claimPaid).not.toHaveBeenCalled();
    }
    const p = phone({}, null);                                                        // an older server that names no rail
    await p.flow.pay();
    expect(p.deps.openBrowser).toHaveBeenCalledWith(PAGE);
    expect(p.deps.launchUpi).not.toHaveBeenCalled();
  });

  it("a browser that cannot be opened is said plainly", async () => {
    const p = phone({ platform: "ios", openBrowser: jest.fn(async () => { throw new ApiError("no_browser", OPEN_FAILED); }) });
    await p.flow.pay();
    expect(p.state()).toMatchObject({ stage: "ready", busy: false, error: OPEN_FAILED });
  });

  it("the browser also failing after no UPI app could be opened is said plainly", async () => {
    const p = phone({ launchUpi: jest.fn(async () => { throw new Error("none"); }), openBrowser: jest.fn(async () => { throw new ApiError("no_browser", OPEN_FAILED); }) });
    await p.flow.pay();
    expect(p.state()).toMatchObject({ stage: "ready", busy: false, error: OPEN_FAILED });
    expect(p.marked()).toBe(false);
  });
});
