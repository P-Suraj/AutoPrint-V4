// The shop screen (app/s/[code].tsx) against a pretend server, picker, uploader and phone storage.
// It lives here and not beside the screen because every file under app/ becomes a route of the app.
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react-native";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Shop from "../../app/s/[code]";
import { ApiError, api, uploadFile } from "../api";
import { forgetSecret, rememberOrder, rememberShop, saveSecret } from "../store";

jest.mock("expo-router", () => ({
  router: { canGoBack: jest.fn(() => false), back: jest.fn(), replace: jest.fn(), push: jest.fn() },
  useLocalSearchParams: jest.fn(() => ({ code: "TST001" })),
}));
jest.mock("react-native-safe-area-context", () => ({ useSafeAreaInsets: () => ({ top: 24, bottom: 16, left: 0, right: 0 }) }));
jest.mock("expo-haptics", () => ({
  impactAsync: jest.fn(async () => undefined), notificationAsync: jest.fn(async () => undefined),
  ImpactFeedbackStyle: { Light: "light" }, NotificationFeedbackType: { Success: "success", Warning: "warning" },
}));
jest.mock("expo-document-picker", () => ({ getDocumentAsync: jest.fn() }));
jest.mock("expo-file-system", () => ({ File: function MockFile(this: { size: number }) { this.size = 4321; }, UploadTask: function MockUploadTask() { /* uploadFile is replaced below */ } }));
jest.mock("../store", () => ({
  saveSecret: jest.fn(async () => undefined), forgetSecret: jest.fn(async () => undefined),
  rememberOrder: jest.fn(async () => undefined), rememberShop: jest.fn(async () => undefined),
}));
jest.mock("../api", () => {
  const actual = jest.requireActual("../api");
  return {
    ...actual,
    uploadFile: jest.fn(),
    api: {
      getShop: jest.fn(), getRates: jest.fn(), createOrder: jest.fn(), registerDocument: jest.fn(), finalizeDocument: jest.fn(),
      createQuote: jest.fn(), submitOrder: jest.fn(), cancelOrder: jest.fn(), getOrder: jest.fn(),
    },
  };
});

const server = api as unknown as Record<"getShop" | "getRates" | "createOrder" | "registerDocument" | "finalizeDocument" | "createQuote" | "submitOrder" | "cancelOrder", jest.Mock>;
const upload = uploadFile as unknown as jest.Mock;
const picker = (jest.requireMock("expo-document-picker") as { getDocumentAsync: jest.Mock }).getDocumentAsync;
const expoRouter = jest.requireMock("expo-router") as { router: { replace: jest.Mock }; useLocalSearchParams: jest.Mock };
const haptics = jest.requireMock("expo-haptics") as { notificationAsync: jest.Mock };

const ORDER = "11111111-2222-3333-4444-555555555555";
const SECRET = "s3cret-never-shown";
const SHOP = { code: "TST001", name: "Test Copy Centre", accepting_orders: true, agent_online: true, color_available: true, online_payments: false };
const slab = (paise: number) => [{ from_sides: 1, to_sides: null, paise_per_side: paise }];
const RATES = { version: 1, currency: "INR", bw: { simplex: slab(200), duplex: slab(200) }, color: { simplex: slab(1000), duplex: slab(1000) } };
const asset = (name: string, size = 120_000, mimeType = "application/pdf") => ({ uri: `file:///cache/${name}`, name, size, mimeType, lastModified: 0 });
const picks = (...assets: ReturnType<typeof asset>[]) => picker.mockResolvedValueOnce({ canceled: false, assets });
const fails = (code: string, message: string, status = 409) => new ApiError(code, message, status);
const INTERRUPTED = "The upload was interrupted. Check your connection and try again.";

/** How many pages the pretend server finds in each file, by name. */
const PAGES: Record<string, number> = { "three.pdf": 3, "two.pdf": 2 };

function quoteFor(items: { document_id: string; options: { copies: number; color: boolean } }[]) {
  const priced = items.map((i) => {
    const sides = (PAGES[i.document_id.replace("doc-", "")] ?? 1) * i.options.copies;
    const rate = i.options.color ? 1000 : 200;
    return { document_id: i.document_id, selected_pages: sides / i.options.copies, printed_sides: sides, paise_per_side: rate, amount_paise: sides * rate };
  });
  return { quote_id: "quote-1", currency: "INR", rate_card_version: 1, items: priced, total_paise: priced.reduce((t, i) => t + i.amount_paise, 0) };
}

let client: QueryClient;

beforeEach(() => {
  jest.clearAllMocks();
  picker.mockReset();
  upload.mockReset();
  for (const fn of Object.values(server)) fn.mockReset();
  expoRouter.useLocalSearchParams.mockReturnValue({ code: "TST001" });
  server.getShop.mockResolvedValue(SHOP);
  server.getRates.mockResolvedValue(RATES);
  server.createOrder.mockResolvedValue({ order_id: ORDER, order_secret: SECRET, short_code: "K7QD", expires_at: "", access_until: "" });
  // the pretend server names a document after its file, so the test can tell them apart
  server.registerDocument.mockImplementation(async (_order: string, _secret: string, body: { file_name: string }) =>
    ({ document_id: `doc-${body.file_name}`, upload_url: `https://storage.example/put/${body.file_name}`, upload_headers: { "Content-Type": "application/pdf" } }));
  upload.mockImplementation(async (_uri: string, _url: string, _headers: unknown, onProgress?: (f: number) => void) => { onProgress?.(1); });
  server.finalizeDocument.mockImplementation(async (_order: string, documentId: string) =>
    ({ document_id: documentId, page_count: PAGES[documentId.replace("doc-", "")] ?? 1, sha256: "x" }));
  server.createQuote.mockImplementation(async (_order: string, _secret: string, body: { items: Parameters<typeof quoteFor>[0] }) => quoteFor(body.items));
  server.submitOrder.mockResolvedValue({ order_id: ORDER, job_ids: ["j1"], amount_paise: 600, approval_expires_at: "", payment_mode: "counter", payment_status: "not_required" });
});

afterEach(() => { client?.clear(); });

async function open() {
  client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity }, mutations: { retry: false, gcTime: Infinity } } });
  return render(<QueryClientProvider client={client}><Shop /></QueryClientProvider>);
}
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const press = (name: string | RegExp) => fireEvent.press(button(name));
const amount = () => screen.getByTestId("amount");
/** An alert is on screen and these words are in it. */
async function alertSays(words: string) {
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.getByText(words, { exact: false })).toBeTruthy();
}
const disabled = (name: string) => button(name).props.accessibilityState?.disabled === true;

/** Opens the shop and chooses the given files; waits until the last of them is on screen. */
async function choose(...assets: ReturnType<typeof asset>[]) {
  const view = await open();
  await screen.findByRole("button", { name: "Choose a PDF" });
  picks(...assets);
  await press("Choose a PDF");
  await screen.findByText(assets[assets.length - 1].name);
  return view;
}

describe("the shop", () => {
  it("shows the shop, what it prints and how it is paid, and remembers it", async () => {
    await open();
    expect(await screen.findByText("Test Copy Centre")).toBeTruthy();
    expect(screen.getByText("Open for prints")).toBeTruthy();
    expect(screen.getByText("Colour and black and white")).toBeTruthy();
    expect(screen.getByText("Pay at the counter")).toBeTruthy();
    expect(button("Choose a PDF")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(server.getShop).toHaveBeenCalledWith("TST001");
    expect(rememberShop).toHaveBeenCalledWith({ code: "TST001", name: "Test Copy Centre" });
    expect(server.createOrder).not.toHaveBeenCalled();                   // nothing is started before a file is chosen
  });

  it("a link with a lower-case code opens the same shop", async () => {
    expoRouter.useLocalSearchParams.mockReturnValue({ code: "tst-001" });
    await open();
    await screen.findByText("Test Copy Centre");
    expect(server.getShop).toHaveBeenCalledWith("TST001");
  });

  it("says calmly when the shop's computer is off, and still takes files", async () => {
    server.getShop.mockResolvedValue({ ...SHOP, agent_online: false });
    await open();
    expect(await screen.findByText("Shop computer offline")).toBeTruthy();
    expect(screen.getByText("The shop's printer computer looks offline. You can still send your file; it will wait for the shop.")).toBeTruthy();
    expect(button("Choose a PDF")).toBeTruthy();
  });

  it("a shop that is not taking orders says so and offers nothing else", async () => {
    server.getShop.mockResolvedValue({ ...SHOP, accepting_orders: false });
    await open();
    expect(await screen.findByText("This shop is not taking orders right now.")).toBeTruthy();
    expect(screen.getByText("Test Copy Centre")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Choose a PDF" })).toBeNull();
    await press("Try another shop code");
    expect(expoRouter.router.replace).toHaveBeenCalledWith("/");
  });

  it("a black and white shop says so and never offers colour", async () => {
    server.getShop.mockResolvedValue({ ...SHOP, color_available: false });
    await choose(asset("three.pdf"));
    expect(screen.getByText("Black and white only")).toBeTruthy();
    await screen.findByText(/3 pages/);
    expect(screen.queryByLabelText("Colour")).toBeNull();
    expect(screen.getByLabelText("Sides")).toBeTruthy();
  });

  it("a shop that is paid online says so, before and after the exact price", async () => {
    server.getShop.mockResolvedValue({ ...SHOP, online_payments: true });
    await choose(asset("three.pdf"));
    expect(screen.getByText("Pay online after sending")).toBeTruthy();
    await screen.findByText(/3 pages/);
    await press("See exact price");
    expect(await screen.findByText("3 sides × ₹2 · pay online after sending")).toBeTruthy();
  });

  it("an unknown shop says so, with a way back", async () => {
    server.getShop.mockRejectedValue(fails("shop_not_found", "This shop code is not recognised.", 404));
    await open();
    await alertSays("This shop code is not recognised.");
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    await press("Try another shop code");
    expect(expoRouter.router.replace).toHaveBeenCalledWith("/");
  });

  it("something that is not a shop code never reaches the server", async () => {
    expoRouter.useLocalSearchParams.mockReturnValue({ code: "hello" });
    await open();
    await alertSays("This shop code is not recognised.");
    expect(server.getShop).not.toHaveBeenCalled();
  });

  it("when the server cannot be reached it says so and can try again", async () => {
    server.getShop.mockRejectedValueOnce(fails("network", "Could not reach AutoPrint. Check your connection and try again.", 0));
    await open();
    await alertSays("Could not reach AutoPrint");
    await press("Try again");
    expect(await screen.findByText("Test Copy Centre")).toBeTruthy();
  });

  it("a shop with no price list says so and nothing can be chosen", async () => {
    server.getRates.mockRejectedValue(fails("no_rate_card", "This shop has not set its prices yet."));
    await open();
    expect(await screen.findByText("This shop has not set its prices yet.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Choose a PDF" })).toBeNull();
  });

  it("when only the price list cannot be read, the exact price still works", async () => {
    server.getRates.mockRejectedValue(fails("network", "Could not reach AutoPrint.", 0));
    await choose(asset("three.pdf"));
    await screen.findByText(/3 pages/);
    expect(screen.getByText("The price is shown in the next step.")).toBeTruthy();
    expect(screen.queryByTestId("amount")).toBeNull();
    await press("See exact price");
    await screen.findByText("Exact price");
    expect(amount()).toHaveTextContent("₹6");
  });
});

describe("one file", () => {
  it("goes from the picker to the shop in three presses, with the server calls in the website's order", async () => {
    const calls: string[] = [];
    for (const [name, fn] of Object.entries(server)) {
      const real = fn.getMockImplementation();
      fn.mockImplementation(async (...args: unknown[]) => { calls.push(name); return real?.(...args); });
    }
    let finish: () => void = () => undefined;
    upload.mockImplementation((_uri: string, _url: string, _headers: unknown, onProgress?: (f: number) => void) => {
      calls.push("uploadFile");
      onProgress?.(0.5);
      return new Promise<void>((resolve) => { finish = resolve; });
    });

    await open();
    await screen.findByRole("button", { name: "Choose a PDF" });
    picks(asset("three.pdf"));
    await press("Choose a PDF");                                          // press 1
    expect(picker).toHaveBeenCalledWith({ type: "application/pdf", multiple: true, copyToCacheDirectory: true });

    // the file is on its way while the settings are already there to be changed
    expect(await screen.findByText("117 KB · Uploading 50%")).toBeTruthy();
    expect(screen.getByRole("progressbar", { name: "Uploading three.pdf" }).props.accessibilityValue).toMatchObject({ now: 50 });
    expect(screen.getByLabelText("Colour")).toBeTruthy();
    expect(screen.getByText("Uploading your file")).toBeTruthy();
    expect(disabled("See exact price")).toBe(true);
    expect(saveSecret).toHaveBeenCalledWith(ORDER, SECRET);               // kept the moment the order exists
    expect(server.registerDocument).toHaveBeenCalledWith(ORDER, SECRET, { file_name: "three.pdf", byte_size: 120_000, content_type: "application/pdf" });
    expect(upload.mock.calls[0].slice(0, 3)).toEqual(["file:///cache/three.pdf", "https://storage.example/put/three.pdf", { "Content-Type": "application/pdf" }]);

    await act(async () => { finish(); });
    expect(await screen.findByText("117 KB · 3 pages")).toBeTruthy();
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.getByText("About")).toBeTruthy();
    expect(screen.getByText("3 sides × ₹2")).toBeTruthy();
    expect(amount()).toHaveTextContent("₹6");
    expect(screen.getByLabelText("About, 6 rupees, 3 sides × ₹2")).toBeTruthy();

    await press("See exact price");                                       // press 2
    expect(await screen.findByText("Exact price")).toBeTruthy();
    expect(screen.getByText("3 sides × ₹2 · pay at the counter")).toBeTruthy();
    expect(amount()).toHaveTextContent("₹6");
    expect(server.createQuote).toHaveBeenCalledWith(ORDER, SECRET, { items: [{ document_id: "doc-three.pdf", options: { copies: 1, color: false, duplex: false, page_range: null } }] });

    await press("Send to shop");                                          // press 3
    await waitFor(() => expect(expoRouter.router.replace).toHaveBeenCalledWith(`/o/${ORDER}`));
    expect(server.submitOrder).toHaveBeenCalledWith(ORDER, SECRET, "quote-1");
    expect(rememberOrder).toHaveBeenCalledWith({ id: ORDER, code: "K7QD", shopCode: "TST001", shopName: "Test Copy Centre" });
    expect(haptics.notificationAsync).toHaveBeenLastCalledWith("success");
    expect(calls).toEqual(["getShop", "getRates", "createOrder", "registerDocument", "uploadFile", "finalizeDocument", "createQuote", "submitOrder"]);
    expect(JSON.stringify(screen.toJSON())).not.toContain(SECRET);        // the secret is never drawn
  });

  it("the estimate follows the settings at once, and a changed setting asks for the exact price again", async () => {
    await choose(asset("three.pdf"));
    await screen.findByText(/3 pages/);
    await press("More copies");
    expect(amount()).toHaveTextContent("₹12");
    await fireEvent.press(screen.getByRole("radio", { name: /^Colour/ }));
    expect(amount()).toHaveTextContent("₹60");                            // 3 pages x 2 copies x ₹10
    expect(screen.getByRole("radio", { name: "Black and white, ₹12" })).toBeTruthy();   // what the other choice would cost

    await press("See exact price");
    await screen.findByText("Exact price");
    expect(button("Send to shop")).toBeTruthy();

    await press("Fewer copies");                                          // the exact price was for two copies
    expect(screen.queryByText("Exact price")).toBeNull();
    expect(screen.getByText("About")).toBeTruthy();
    expect(amount()).toHaveTextContent("₹30");
    expect(button("See exact price")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Send to shop" })).toBeNull();
    expect(server.submitOrder).not.toHaveBeenCalled();

    await press("More copies");                                           // back to what was priced: the exact price holds again
    expect(button("Send to shop")).toBeTruthy();
    expect(server.createQuote).toHaveBeenCalledTimes(1);
  });

  it("checks a page range against the page count, in place", async () => {
    await choose(asset("three.pdf"));
    await screen.findByText(/3 pages/);
    await fireEvent.press(screen.getByRole("radio", { name: "Some pages" }));
    await fireEvent.changeText(screen.getByLabelText("Which pages"), "2-9");
    expect(screen.getByText("Check the page range: this file has 3 pages.")).toBeTruthy();   // once, under the box
    expect(screen.getByText("Check the page range above.")).toBeTruthy();
    expect(disabled("See exact price")).toBe(true);
    await fireEvent.changeText(screen.getByLabelText("Which pages"), "2-3");
    expect(screen.queryByText("Check the page range: this file has 3 pages.")).toBeNull();
    expect(amount()).toHaveTextContent("₹4");
    await press("See exact price");
    await screen.findByText("Exact price");
    expect(server.createQuote.mock.calls[0][2].items[0].options.page_range).toBe("2-3");
  });

  it("a second press while the server is answering does nothing", async () => {
    let answer: () => void = () => undefined;
    const slowly = <T,>(value: T) => () => new Promise<T>((resolve) => { answer = () => resolve(value); });
    await choose(asset("three.pdf"));
    await screen.findByText(/3 pages/);
    server.createQuote.mockImplementationOnce(slowly(quoteFor([{ document_id: "doc-three.pdf", options: { copies: 1, color: false } }])));
    await press("See exact price");
    expect(button("See exact price").props.accessibilityState).toMatchObject({ busy: true, disabled: true });
    await press("See exact price");
    await act(async () => { answer(); });
    await screen.findByText("Exact price");
    server.submitOrder.mockImplementationOnce(slowly({ order_id: ORDER }));
    await press("Send to shop");
    expect(screen.getByLabelText("Copies").props.editable).toBe(false);   // nothing changes under an order on its way
    await press("Send to shop");
    await act(async () => { answer(); });
    await waitFor(() => expect(expoRouter.router.replace).toHaveBeenCalledTimes(1));
    expect(server.createQuote).toHaveBeenCalledTimes(1);
    expect(server.submitOrder).toHaveBeenCalledTimes(1);
  });

  it("leaving before sending stops the upload and abandons the order", async () => {
    let signal: AbortSignal | undefined;
    upload.mockImplementation((_uri: string, _url: string, _headers: unknown, _progress: unknown, stop?: AbortSignal) => { signal = stop; return new Promise<void>(() => undefined); });
    const view = await choose(asset("three.pdf"));
    await waitFor(() => expect(signal).toBeDefined());
    await view.unmount();
    expect(signal?.aborted).toBe(true);
    expect(forgetSecret).toHaveBeenCalledWith(ORDER);
    expect(server.cancelOrder).not.toHaveBeenCalled();
    expect(server.submitOrder).not.toHaveBeenCalled();
  });
});

describe("several files", () => {
  it("two files with different settings are sent as one order with one total", async () => {
    await choose(asset("three.pdf"));
    await screen.findByText(/3 pages/);
    picks(asset("two.pdf", 2_000_000));
    await press("Add another PDF");
    expect(await screen.findByText("1.9 MB · 2 pages")).toBeTruthy();
    expect(screen.getByText("2 files · 5 sides")).toBeTruthy();
    expect(amount()).toHaveTextContent("₹10");                            // 3 sides + 2 sides, ₹2 each

    // the first file stays open; the second gets its own settings
    expect(screen.getAllByLabelText("Colour")).toHaveLength(1);
    await press("Print settings for two.pdf");
    await fireEvent.press(screen.getByRole("radio", { name: /^Colour/ }));
    await press("More copies");
    expect(amount()).toHaveTextContent("₹46");                            // 3 x ₹2 + 2 x 2 x ₹10
    expect(screen.getByText("Black and white · One side · 1 copy")).toBeTruthy();   // the first file, now closed, unchanged

    await press("See exact price");
    expect(await screen.findByText("2 files · pay at the counter")).toBeTruthy();
    expect(amount()).toHaveTextContent("₹46");
    expect(server.createQuote).toHaveBeenCalledWith(ORDER, SECRET, { items: [
      { document_id: "doc-three.pdf", options: { copies: 1, color: false, duplex: false, page_range: null } },
      { document_id: "doc-two.pdf", options: { copies: 2, color: true, duplex: false, page_range: null } },
    ] });
    await press("Send to shop");
    await waitFor(() => expect(expoRouter.router.replace).toHaveBeenCalledWith(`/o/${ORDER}`));
    expect(server.createOrder).toHaveBeenCalledTimes(1);                  // one order for both
    expect(server.createQuote).toHaveBeenCalledTimes(1);
  });

  it("files chosen together share one order and each uploads on its own", async () => {
    await choose(asset("three.pdf"), asset("two.pdf"));
    await screen.findByText(/· 3 pages/);
    await screen.findByText(/· 2 pages/);
    expect(server.createOrder).toHaveBeenCalledTimes(1);
    expect(upload).toHaveBeenCalledTimes(2);
    expect(amount()).toHaveTextContent("₹10");
  });

  it("removing a file leaves it out of the price and the order", async () => {
    await choose(asset("three.pdf"), asset("two.pdf"));
    await screen.findByText(/· 2 pages/);
    await press("Remove three.pdf");
    expect(screen.queryByText("three.pdf")).toBeNull();
    expect(amount()).toHaveTextContent("₹4");
    await press("See exact price");
    await screen.findByText("Exact price");
    expect(server.createQuote.mock.calls[0][2].items.map((i: { document_id: string }) => i.document_id)).toEqual(["doc-two.pdf"]);
  });

  it("one press gives every file the same colour, sides and copies", async () => {
    await choose(asset("three.pdf"), asset("two.pdf"));
    await screen.findByText(/· 2 pages/);
    await press("More copies");
    await press("Use these settings for all files");
    expect(amount()).toHaveTextContent("₹20");                            // (3 + 2) x 2 copies x ₹2
  });

  it("takes at most twenty files and says so", async () => {
    const view = await open();
    await screen.findByRole("button", { name: "Choose a PDF" });
    picks(...Array.from({ length: 21 }, (_, i) => asset(`n${i}.pdf`)));
    await press("Choose a PDF");
    expect(await screen.findByText("One order can have at most 20 files.")).toBeTruthy();
    expect(screen.getAllByTestId(/^file-/)).toHaveLength(20);
    expect(screen.queryByText("n20.pdf")).toBeNull();
    expect(screen.queryByRole("button", { name: "Add another PDF" })).toBeNull();
    await view.unmount();
  });
});

describe("files that cannot be sent", () => {
  it("a file that is not a PDF, or is too large, is refused in place and nothing is uploaded", async () => {
    await choose(asset("notes.txt", 500, "text/plain"), asset("huge.pdf", 26_214_401));
    expect(screen.getByText("Only PDF files can be printed.")).toBeTruthy();
    expect(screen.getByText("The file is larger than 25 MB.")).toBeTruthy();
    expect(server.createOrder).not.toHaveBeenCalled();
    expect(upload).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: /^Try again/ })).toBeNull();
    expect(disabled("See exact price")).toBe(true);
    expect(screen.getByText("A file cannot be printed. Remove it to go on.")).toBeTruthy();
    await press("Remove notes.txt");
    await press("Remove huge.pdf");
    expect(button("Choose a PDF")).toBeTruthy();                          // back to the start, nothing left over
  });

  it("a password-protected PDF is rejected in the server's words and can only be removed", async () => {
    server.finalizeDocument.mockImplementation(async (_order: string, documentId: string) => {
      if (documentId === "doc-locked.pdf") throw fails("pdf_encrypted", "This PDF is password-protected. Remove the password and try again.", 422);
      return { document_id: documentId, page_count: 3, sha256: "x" };
    });
    await choose(asset("locked.pdf"), asset("three.pdf"));
    expect(await screen.findByText("This PDF is password-protected. Remove the password and try again.")).toBeTruthy();
    await screen.findByText(/· 3 pages/);
    expect(screen.getByText(/Cannot be printed/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Try again/ })).toBeNull();
    expect(disabled("See exact price")).toBe(true);
    expect(haptics.notificationAsync).toHaveBeenCalledWith("warning");
    await press("Remove locked.pdf");
    expect(screen.queryByText("locked.pdf")).toBeNull();
    expect(amount()).toHaveTextContent("₹6");                             // the good file goes on
    expect(disabled("See exact price")).toBe(false);
  });

  it("a failed upload says why, keeps the settings, and goes through when tried again", async () => {
    upload.mockRejectedValueOnce(fails("network", INTERRUPTED, 0));
    await choose(asset("three.pdf"));
    expect(await screen.findByText(INTERRUPTED)).toBeTruthy();
    expect(screen.getByText("117 KB · Not uploaded")).toBeTruthy();
    expect(screen.getByText("A file did not upload. Try again or remove it.")).toBeTruthy();
    expect(disabled("See exact price")).toBe(true);
    await press("More copies");                                           // settings can be chosen meanwhile

    await press("Try again: three.pdf");
    expect(await screen.findByText(/· 3 pages/)).toBeTruthy();
    expect(screen.queryByText(INTERRUPTED)).toBeNull();
    expect(amount()).toHaveTextContent("₹12");                            // the two copies were kept
    expect(server.createOrder).toHaveBeenCalledTimes(1);                  // the same order, not a new one
    expect(upload).toHaveBeenCalledTimes(2);
  });

  it("when only the check after the upload failed, trying again does not send the file twice", async () => {
    server.finalizeDocument.mockRejectedValueOnce(fails("try_again", "The service is busy. Please try again.", 503));
    await choose(asset("three.pdf"));
    expect(await screen.findByText("The service is busy. Please try again.")).toBeTruthy();
    await press("Try again: three.pdf");
    expect(await screen.findByText(/· 3 pages/)).toBeTruthy();
    expect(upload).toHaveBeenCalledTimes(1);
    expect(server.registerDocument).toHaveBeenCalledTimes(1);
    expect(server.finalizeDocument).toHaveBeenCalledTimes(2);
  });

  it("when the order cannot be started, the file waits to be tried again", async () => {
    server.createOrder.mockRejectedValueOnce(fails("rate_limited", "Too many requests. Please wait a moment.", 429));
    await choose(asset("three.pdf"));
    expect(await screen.findByText("Too many requests. Please wait a moment.")).toBeTruthy();
    expect(upload).not.toHaveBeenCalled();
    await press("Try again: three.pdf");
    expect(await screen.findByText(/· 3 pages/)).toBeTruthy();
    expect(server.createOrder).toHaveBeenCalledTimes(2);
  });

  it("a failed upload can be removed instead", async () => {
    upload.mockRejectedValueOnce(fails("network", INTERRUPTED, 0));
    await choose(asset("three.pdf"));
    await screen.findByText(INTERRUPTED);
    await press("Remove three.pdf");
    expect(screen.queryByText("three.pdf")).toBeNull();
    expect(button("Choose a PDF")).toBeTruthy();
  });

  it("closing the picker without choosing changes nothing", async () => {
    await open();
    await screen.findByRole("button", { name: "Choose a PDF" });
    picker.mockResolvedValueOnce({ canceled: true, assets: null });
    await press("Choose a PDF");
    expect(button("Choose a PDF")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(server.createOrder).not.toHaveBeenCalled();
  });
});

describe("when sending goes wrong", () => {
  /** One file with two colour copies, ready to be priced. */
  async function readyToPrice() {
    await choose(asset("three.pdf"));
    await screen.findByText(/3 pages/);
    await press("More copies");
    await fireEvent.press(screen.getByRole("radio", { name: /^Colour/ }));
    expect(amount()).toHaveTextContent("₹60");
  }
  const kept = () => {
    expect(screen.getByText("three.pdf")).toBeTruthy();
    expect(screen.getByText("117 KB · 3 pages")).toBeTruthy();
    expect(screen.getByLabelText("Copies").props.value).toBe("2");
  };

  it.each([
    ["shop_not_accepting", "This shop is not taking orders right now.", 409],
    ["rate_limited", "Too many requests. Please wait a moment.", 429],
    ["try_again", "The service is busy. Please try again.", 503],
    ["network", "Could not reach AutoPrint. Check your connection and try again.", 0],
  ])("%s on sending is said in place, keeps the files and settings, and the next press sends", async (code, message, status) => {
    await readyToPrice();
    await press("See exact price");
    await screen.findByText("Exact price");
    server.submitOrder.mockRejectedValueOnce(fails(code, message, status));
    await press("Send to shop");
    await alertSays(message);
    kept();
    expect(screen.getByRole("radio", { name: /^Colour/ }).props.accessibilityState).toMatchObject({ checked: true });
    expect(amount()).toHaveTextContent("₹60");
    expect(expoRouter.router.replace).not.toHaveBeenCalled();
    expect(rememberOrder).not.toHaveBeenCalled();
    expect(haptics.notificationAsync).toHaveBeenLastCalledWith("warning");

    await press("Send to shop");                                          // nothing has to be chosen or uploaded again
    await waitFor(() => expect(expoRouter.router.replace).toHaveBeenCalledWith(`/o/${ORDER}`));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(upload).toHaveBeenCalledTimes(1);
    expect(server.createQuote).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["rate_limited", "Too many requests. Please wait a moment.", 429],
    ["try_again", "The service is busy. Please try again.", 503],
    ["network", "Could not reach AutoPrint. Check your connection and try again.", 0],
  ])("%s on the exact price is said in place and keeps everything", async (code, message, status) => {
    await readyToPrice();
    server.createQuote.mockRejectedValueOnce(fails(code, message, status));
    await press("See exact price");
    await alertSays(message);
    kept();
    expect(screen.getByText("About")).toBeTruthy();
    await press("See exact price");
    await screen.findByText("Exact price");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("a shop that has switched colour off: says so, turns the file to black and white, keeps it", async () => {
    await readyToPrice();
    server.createQuote.mockRejectedValueOnce(fails("color_not_available", "This shop does not print in colour. Choose black & white."));
    await press("See exact price");
    await alertSays("This shop does not print in colour. Choose black & white.");
    kept();
    expect(screen.queryByLabelText("Colour")).toBeNull();
    expect(screen.getByText("Black and white only")).toBeTruthy();
    expect(amount()).toHaveTextContent("₹12");
    await press("See exact price");
    await screen.findByText("Exact price");
    expect(server.createQuote.mock.calls[1][2].items[0].options).toMatchObject({ color: false, copies: 2 });
  });

  it("an exact price the server no longer has is asked for again", async () => {
    await readyToPrice();
    await press("See exact price");
    await screen.findByText("Exact price");
    server.submitOrder.mockRejectedValueOnce(fails("quote_not_found", "Price quote not found. Please check the price again.", 404));
    await press("Send to shop");
    await alertSays("Price quote not found. Please check the price again.");
    kept();
    expect(button("See exact price")).toBeTruthy();
  });

  it("an order the shop already has is shown, not sent twice", async () => {
    await readyToPrice();
    await press("See exact price");
    await screen.findByText("Exact price");
    server.submitOrder.mockRejectedValueOnce(fails("order_not_draft", "This order has already been submitted."));
    await press("Send to shop");
    await waitFor(() => expect(expoRouter.router.replace).toHaveBeenCalledWith(`/o/${ORDER}`));
    expect(rememberOrder).toHaveBeenCalledTimes(1);
    expect(server.submitOrder).toHaveBeenCalledTimes(1);
  });

  it("an order that ran out starts again, as on the website", async () => {
    await readyToPrice();
    await press("See exact price");
    await screen.findByText("Exact price");
    server.submitOrder.mockRejectedValueOnce(fails("order_expired", "This order was not approved in time. Please start a new one.", 410));
    await press("Send to shop");
    await alertSays("Your files are no longer kept. Please choose them again.");
    expect(screen.queryByText("three.pdf")).toBeNull();
    expect(button("Choose a PDF")).toBeTruthy();
    expect(forgetSecret).toHaveBeenCalledWith(ORDER);
    expect(expoRouter.router.replace).not.toHaveBeenCalled();
  });

  it("leaving after a send that may have arrived keeps the order's key", async () => {
    await readyToPrice();
    await press("See exact price");
    await screen.findByText("Exact price");
    server.submitOrder.mockRejectedValueOnce(fails("network", "Could not reach AutoPrint. Check your connection and try again.", 0));
    await press("Send to shop");
    await screen.findByRole("alert");
    await screen.unmount();
    expect(forgetSecret).not.toHaveBeenCalled();
  });
});
