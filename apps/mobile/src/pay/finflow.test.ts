// The two calls to the payment service, against a pretend network. Nothing here leaves the machine.
import { ApiError } from "../api";
import { PAY_TIMEOUT_MS, claimPaid, getDetails, isUpiUri, payBase } from "./finflow";

jest.mock("expo-file-system", () => ({ File: function MockFile() { /* not used here */ }, UploadTask: function MockUploadTask() { /* not used here */ } }));

const PAGE = "https://pay.example/pay/tok_abc";
const UPI = "upi://pay?pa=shop%40upi&pn=Test%20Shop&am=6.00&cu=INR&tn=AutoPrint%20K7QD&tr=abc123";
const realFetch = globalThis.fetch;
const calls: { url: string; init: RequestInit }[] = [];
const answer = (fn: (url: string, init: RequestInit) => Promise<Response> | Response) => {
  globalThis.fetch = jest.fn(async (url: unknown, init?: RequestInit) => { calls.push({ url: String(url), init: init ?? {} }); return fn(String(url), init ?? {}); }) as unknown as typeof fetch;
};
const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...headers } });
const details = (extra: Record<string, unknown> = {}) => ({
  status: "created", amount_paise: 600, currency: "INR", shop_name: "Test Shop", upi_vpa: "shop@upi", upi_payee_name: "Test Shop", label: "K7QD",
  upi_uri: UPI, expires_at: "2026-10-08T10:20:00Z", return_url: "https://autoprint.example/o/1?from=payment", ...extra,
});
const failure = async (p: Promise<unknown>): Promise<ApiError> => {
  try { await p; } catch (e) { if (e instanceof ApiError) return e; throw e; }
  throw new Error("expected a refusal");
};

beforeEach(() => { calls.length = 0; });
afterEach(() => { jest.useRealTimers(); globalThis.fetch = realFetch; });

describe("the pay address", () => {
  it("is used only when it is plain http or https", () => {
    expect(payBase(PAGE)).toBe(PAGE);
    expect(payBase("http://192.168.1.23:8100/pay/tok/")).toBe("http://192.168.1.23:8100/pay/tok");
    expect(payBase("https://pay.example/pay/tok?x=1#y")).toBe("https://pay.example/pay/tok");
    for (const bad of ["javascript:alert(1)", "file:///etc/passwd", "upi://pay?pa=x", "intent://pay.example/#Intent;end", "//pay.example/pay/t", "pay.example/pay/t",
      " https://pay.example/pay/t", "https://pay.example/pay/t\nx", "https://user:pw@pay.example/pay/t", "https:///pay/t", "HTTPS://", "", null, undefined, 7, {},
      "https://pay.example/" + "a".repeat(3000)]) {
      expect(payBase(bad)).toBeNull();
    }
  });

  it("a UPI address is one only when it starts with upi://pay?", () => {
    expect(isUpiUri(UPI)).toBe(true);
    for (const bad of ["upi://mandate?pa=x", "UPI://pay?pa=x", "https://pay.example/upi://pay?", "intent://pay?pa=x", "upi://pay", "upi://pay?pa=a b", "tel:100", "", null, undefined, 5,
      "upi://pay?" + "a".repeat(3000)]) {
      expect(isUpiUri(bad)).toBe(false);
    }
  });
});

describe("details", () => {
  it("asks the pay page for its data and keeps only what the app uses", async () => {
    answer(() => json(details()));
    expect(await getDetails(PAGE + "/")).toEqual({ status: "created", amount_paise: 600, upi_uri: UPI });
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe(PAGE + "/details");
    expect(calls[0].init.method).toBe("GET");
    expect(calls[0].init.body).toBeUndefined();
  });

  it("gives no UPI address once the payment is not waiting to be paid, or when the address is not a UPI one", async () => {
    answer(() => json(details({ status: "claimed", upi_uri: null })));
    expect(await getDetails(PAGE)).toEqual({ status: "claimed", amount_paise: 600, upi_uri: null });
    answer(() => json(details({ status: "claimed" })));                // a service that forgot to take it away
    expect((await getDetails(PAGE)).upi_uri).toBeNull();
    for (const bad of ["https://evil.example/pay", "intent://x#Intent;end", "upi://mandate?x=1", 12, {}]) {
      answer(() => json(details({ upi_uri: bad })));
      expect((await getDetails(PAGE)).upi_uri).toBeNull();
    }
    answer(() => json(details({ amount_paise: "600" })));
    expect((await getDetails(PAGE)).amount_paise).toBeNull();
    answer(() => json(details({ amount_paise: 6.5 })));
    expect((await getDetails(PAGE)).amount_paise).toBeNull();
  });

  it("404 is said plainly", async () => {
    answer(() => json({ error: { code: "payment_not_found", message: "No such payment." } }, 404));
    const e = await failure(getDetails(PAGE));
    expect([e.code, e.status, e.message]).toEqual(["payment_not_found", 404, "This payment is no longer open."]);
  });

  it("a wrong answer or a broken server is an error, never a payment", async () => {
    answer(() => new Response("<html>oops</html>", { status: 200 }));
    expect((await failure(getDetails(PAGE))).code).toBe("payment_service");
    answer(() => json([1, 2]));
    expect((await failure(getDetails(PAGE))).code).toBe("payment_service");
    answer(() => json({ amount_paise: 600 }));
    expect((await failure(getDetails(PAGE))).code).toBe("payment_service");
    answer(() => json({ error: { code: "internal_error" } }, 500));
    const e = await failure(getDetails(PAGE));
    expect([e.code, e.status]).toEqual(["payment_service", 500]);
  });

  it("no network is a network error", async () => {
    answer(() => { throw new TypeError("Network request failed"); });
    const e = await failure(getDetails(PAGE));
    expect([e.code, e.message]).toEqual(["network", "Could not reach the payment service. Check your connection and try again."]);
  });

  it("a call that gets no answer ends by itself", async () => {
    jest.useFakeTimers();
    answer((_url, init) => new Promise<Response>((_resolve, reject) => { init.signal?.addEventListener("abort", () => reject(new Error("aborted"))); }));
    const waiting = failure(getDetails(PAGE));
    await jest.advanceTimersByTimeAsync(PAY_TIMEOUT_MS);
    expect((await waiting).code).toBe("network");
  });

  it("an address that is not http(s) is refused before anything is sent", async () => {
    answer(() => json(details()));
    for (const bad of ["javascript:alert(1)", "file:///x", "upi://pay?pa=x", ""]) {
      expect((await failure(getDetails(bad))).code).toBe("bad_address");
      expect((await failure(claimPaid(bad, "R1"))).code).toBe("bad_address");
    }
    expect(calls).toHaveLength(0);
  });
});

describe("I have paid", () => {
  it("posts to the claimed address, asks for data, and sends the reference", async () => {
    answer(() => json({ status: "claimed" }));
    expect(await claimPaid(PAGE, "412345678901")).toBe("claimed");
    expect(calls[0].url).toBe(PAGE + "/claimed");
    expect(calls[0].init.method).toBe("POST");
    expect(calls[0].init.headers).toEqual({ Accept: "application/json", "Content-Type": "application/json" });
    expect(JSON.parse(String(calls[0].init.body))).toEqual({ upi_ref: "412345678901" });
  });

  it("without a reference it sends no body at all", async () => {
    answer(() => json({ status: "claimed" }));
    for (const none of [null, undefined, ""]) expect(await claimPaid(PAGE, none)).toBe("claimed");
    expect(calls).toHaveLength(3);
    for (const c of calls) {
      expect(c.init.body).toBeUndefined();
      expect(c.init.headers).toEqual({ Accept: "application/json" });
    }
  });

  it("answers whatever state the payment is in now", async () => {
    for (const status of ["claimed", "captured", "expired", "voided"]) {
      answer(() => json({ status }));
      expect(await claimPaid(PAGE)).toBe(status);
    }
  });

  it("pressed too often: says to wait", async () => {
    answer(() => json({ error: { code: "too_many_requests", message: "Slow down." } }, 429, { "Retry-After": "60" }));
    const e = await failure(claimPaid(PAGE, "R1"));
    expect([e.code, e.status, e.message]).toEqual(["too_many_requests", 429, "Too many tries. Wait a minute and try again."]);
  });

  it("404, no network and a wrong answer are errors", async () => {
    answer(() => json({ error: { code: "payment_not_found" } }, 404));
    expect((await failure(claimPaid(PAGE))).code).toBe("payment_not_found");
    answer(() => { throw new TypeError("Network request failed"); });
    expect((await failure(claimPaid(PAGE))).code).toBe("network");
    answer(() => new Response("", { status: 200 }));
    expect((await failure(claimPaid(PAGE))).code).toBe("payment_service");
    answer(() => json({ ok: true }));
    expect((await failure(claimPaid(PAGE))).code).toBe("payment_service");
  });
});
