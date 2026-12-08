// The client against a pretend network. Nothing here leaves the machine.
import { API_URL, ApiError, REQUEST_TIMEOUT_MS, UPLOAD_STALL_MS, api, errorMessage, uploadFile } from "./api";

// A stand-in for the phone's uploader: the test decides what the network does.
type Options = { httpMethod?: string; headers?: Record<string, string>; signal?: AbortSignal; onProgress?: (p: { bytesSent: number; totalBytes: number }) => void };
const mockUploads: { file: { uri: string }; url: string; options: Options; finish: (status: number) => void; fail: () => void }[] = [];
jest.mock("expo-file-system", () => ({
  File: function MockFile(this: { uri: string }, mockUri: string) { this.uri = mockUri; },
  UploadTask: function MockUploadTask(this: { uploadAsync: () => Promise<{ status: number }> }, mockFile: { uri: string }, mockUrl: string, mockOptions: Options) {
    this.uploadAsync = () => new Promise<{ status: number }>((resolve, reject) => {
      mockOptions.signal?.addEventListener("abort", () => reject(new Error("AbortError")));
      mockUploads.push({ file: mockFile, url: mockUrl, options: mockOptions, finish: (status) => resolve({ status }), fail: () => reject(new Error("lost")) });
    });
  },
}));

const realFetch = globalThis.fetch;
const stubFetch = (fn: (req: Request, init?: RequestInit) => Promise<Response>) => { globalThis.fetch = jest.fn(fn) as unknown as typeof fetch; };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const ID = "11111111-2222-3333-4444-555555555555";

afterEach(() => { jest.useRealTimers(); globalThis.fetch = realFetch; mockUploads.length = 0; });

describe("talking to the API", () => {
  it("talks to the live site unless told otherwise", () => {
    expect(API_URL).toBe("https://autoprint-v4.vercel.app");
  });

  it("asks for a shop at the right address", async () => {
    const seen: Request[] = [];
    stubFetch(async (req) => { seen.push(req); return json({ shop_code: "TST001", name: "Test Shop" }); });
    await expect(api.getShop("TST001")).resolves.toMatchObject({ name: "Test Shop" });
    expect(seen[0].method).toBe("GET");
    expect(seen[0].url).toBe("https://autoprint-v4.vercel.app/v1/shops/TST001");
  });

  it("sends the order's secret with every order call", async () => {
    const seen: Request[] = [];
    stubFetch(async (req) => { seen.push(req); return json({}); });
    await api.getOrder(ID, "s3cret");
    await api.registerDocument(ID, "s3cret", { file_name: "a.pdf", byte_size: 10, content_type: "application/pdf" });
    await api.finalizeDocument(ID, "doc-1", "s3cret");
    await api.createQuote(ID, "s3cret", { items: [] } as never);
    await api.submitOrder(ID, "s3cret", "q-1");
    await api.cancelOrder(ID, "s3cret");
    expect(seen.map((r) => `${r.method} ${new URL(r.url).pathname}`)).toEqual([
      `GET /v1/orders/${ID}`, `POST /v1/orders/${ID}/documents`, `POST /v1/orders/${ID}/documents/doc-1/finalize`, `POST /v1/orders/${ID}/quote`,
      `POST /v1/orders/${ID}/submit`, `POST /v1/orders/${ID}/cancel`,
    ]);
    for (const r of seen) expect(r.headers.get("X-Order-Secret")).toBe("s3cret");
    expect(await seen[4].json()).toEqual({ quote_id: "q-1" });
  });

  it("asks for the optional UPI pay link without the order's secret", async () => {
    const seen: Request[] = [];
    stubFetch(async (req) => { seen.push(req); return json({ open: true, pickup_code: "K7QD", shop_name: "Shop" }); });
    await api.payInfo(ID);
    expect(`${seen[0].method} ${new URL(seen[0].url).pathname}`).toBe(`GET /v1/pay/${ID}`);
    expect(seen[0].headers.get("X-Order-Secret")).toBeNull();
  });

  it("gives the server's own message for a known error", async () => {
    stubFetch(async () => json({ error: { code: "rate_limited", message: "Too many requests. Please wait a moment." } }, 429));
    const caught = await api.createOrder("TST001").catch((e: unknown) => e);
    expect(caught).toBeInstanceOf(ApiError);
    expect(caught).toMatchObject({ code: "rate_limited", status: 429, message: "Too many requests. Please wait a moment." });
    expect(errorMessage(caught)).toBe("Too many requests. Please wait a moment.");
  });

  it("never shows a raw page from the host as the message", async () => {
    stubFetch(async () => new Response("<html>502 Bad Gateway</html>", { status: 502, headers: { "Content-Type": "text/html" } }));
    await expect(api.getShop("TST001")).rejects.toMatchObject({ code: "unknown", status: 502, message: "Something went wrong. Please try again." });
  });

  it("says the connection failed when the network is down", async () => {
    stubFetch(async () => { throw new TypeError("Network request failed"); });
    await expect(api.getShop("TST001")).rejects.toMatchObject({ code: "network", message: expect.stringContaining("Could not reach AutoPrint") });
  });

  it("a request with no answer ends by itself as a connection failure", async () => {
    jest.useFakeTimers();
    stubFetch((_req, init) => new Promise((_resolve, reject) => {
      init?.signal?.addEventListener("abort", () => reject(new Error("AbortError")));
    }));
    const caught = api.getShop("TST001").catch((e: ApiError) => e);
    await jest.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS + 10);
    expect(await caught).toMatchObject({ code: "network" });
  });

  it("an error that is not ours still gets a plain sentence", () => {
    expect(errorMessage(new Error("boom"))).toBe("Something went wrong. Please try again.");
  });
});

describe("uploading a file", () => {
  it("PUTs the file from disk with the given headers and reports progress", async () => {
    const seen: number[] = [];
    const done = uploadFile("file:///cache/a.pdf", "https://storage.example/put", { "Content-Type": "application/pdf" }, (f) => seen.push(f));
    const up = mockUploads[0];
    expect(up.file.uri).toBe("file:///cache/a.pdf");
    expect(up.url).toBe("https://storage.example/put");
    expect(up.options.httpMethod).toBe("PUT");                       // raw bytes, never multipart
    expect(up.options.headers).toEqual({ "Content-Type": "application/pdf" });
    up.options.onProgress?.({ bytesSent: 5, totalBytes: 10 });
    up.finish(200);
    await expect(done).resolves.toBeUndefined();
    expect(seen).toEqual([0.5]);
  });

  it("a refusal from storage is an error, not a success", async () => {
    const done = uploadFile("file:///a.pdf", "u", {});
    mockUploads[0].finish(403);
    await expect(done).rejects.toMatchObject({ code: "upload_failed", status: 403 });
  });

  it("a dropped connection says the upload was interrupted", async () => {
    const done = uploadFile("file:///a.pdf", "u", {});
    mockUploads[0].fail();
    await expect(done).rejects.toMatchObject({ code: "network", message: expect.stringContaining("interrupted") });
  });

  it("stops when the caller says so", async () => {
    const stop = new AbortController();
    const done = uploadFile("file:///a.pdf", "u", {}, undefined, stop.signal);
    stop.abort();
    await expect(done).rejects.toMatchObject({ code: "network" });
  });

  it("an upload that stops moving is ended instead of spinning for ever", async () => {
    jest.useFakeTimers();
    const done = uploadFile("file:///a.pdf", "u", {});
    const caught = done.catch((e: ApiError) => e);
    const up = mockUploads[0];
    jest.advanceTimersByTime(UPLOAD_STALL_MS - 1000);
    up.options.onProgress?.({ bytesSent: 1, totalBytes: 10 });       // still moving: the clock starts again
    jest.advanceTimersByTime(UPLOAD_STALL_MS - 1000);
    expect(up.options.signal?.aborted).toBe(false);
    jest.advanceTimersByTime(2000);
    expect(up.options.signal?.aborted).toBe(true);
    expect(await caught).toMatchObject({ code: "network" });
  });
});
