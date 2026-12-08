// The rules of the send screen, without drawing anything.
import { ApiError } from "../api";
import { NO_FILES, filesReducer, type FilesAction, type FilesState } from "./files";
import {
  DEFAULTS, FILE_GONE, MAX_BYTES, MAX_FILES, checkFile, counted, fileSize, isCurrent, isPassing, isRefused, priceWith, quoteItems, rateWith, refusal,
  signature, stageOf, summary, takeFiles, totalOf, type Picked, type SendFile,
} from "./logic";

jest.mock("expo-file-system", () => ({ File: function MockFile() { /* not used here */ }, UploadTask: function MockUploadTask() { /* not used here */ } }));

const slab = (paise: number) => [{ from_sides: 1, to_sides: null, paise_per_side: paise }];
const RATES = { bw: { simplex: slab(200), duplex: slab(150) }, color: { simplex: slab(1000), duplex: slab(900) } };
const pdf = (name = "a.pdf", size: number | null = 1000, mimeType: string | null = "application/pdf"): Picked => ({ uri: `file:///cache/${name}`, name, size, mimeType });
const ready = (over: Partial<SendFile> = {}): SendFile => ({
  key: "f1", uri: "file:///cache/a.pdf", name: "a.pdf", size: 1000, status: "ready", progress: 1, documentId: "doc-1", pageCount: 3, error: null,
  opts: DEFAULTS, somePages: false, ...over,
});
const play = (actions: FilesAction[], from: FilesState = NO_FILES) => actions.reduce(filesReducer, from);
const added = (...files: Picked[]) => play([{ type: "add", rows: takeFiles(0, files).rows }]);

describe("which files are taken", () => {
  it("refuses with the website's sentences", () => {
    expect(refusal(pdf())).toBeNull();
    expect(refusal(pdf("notes.txt", 10, "text/plain"))).toBe("Only PDF files can be printed.");
    expect(refusal(pdf("a.pdf", 0))).toBe("This file is empty. Choose another PDF.");
    expect(refusal(pdf("a.pdf", MAX_BYTES + 1))).toBe("The file is larger than 25 MB.");
    expect(refusal(pdf("a.pdf", MAX_BYTES))).toBeNull();
    expect(refusal(pdf("a.pdf", null))).toBe("This PDF could not be read. Try saving or exporting it again.");
  });

  it("goes by the name when the phone does not say what kind of file it is", () => {
    expect(refusal(pdf("Report.PDF", 10, null))).toBeNull();
    expect(refusal(pdf("scan", 10, "application/pdf"))).toBeNull();
    expect(refusal(pdf("scan", 10, null))).toBe("Only PDF files can be printed.");
  });

  it("takes at most twenty good files and says when some were left out", () => {
    const many = Array.from({ length: 22 }, (_, i) => pdf(`f${i}.pdf`));
    const first = takeFiles(0, many);
    expect(first.rows).toHaveLength(MAX_FILES);
    expect(first.tooMany).toBe(true);
    expect(takeFiles(19, [pdf("x.pdf"), pdf("y.pdf")])).toMatchObject({ rows: [{ file: { name: "x.pdf" }, refusal: null }], tooMany: true });
    expect(takeFiles(20, [pdf()])).toEqual({ rows: [], tooMany: true });
    expect(takeFiles(3, [pdf()]).tooMany).toBe(false);
  });

  it("a refused file gets a row with its reason and does not use up a place", () => {
    const taken = takeFiles(19, [pdf("big.pdf", MAX_BYTES + 1), pdf("ok.pdf")]);
    expect(taken.tooMany).toBe(false);
    expect(taken.rows.map((r) => r.refusal)).toEqual(["The file is larger than 25 MB.", null]);
  });

  it("writes sizes the way the website does", () => {
    expect([fileSize(10), fileSize(2048), fileSize(1_572_864)]).toEqual(["1 KB", "2 KB", "1.5 MB"]);
  });
});

describe("the price of a file", () => {
  it("cannot be checked before the page count is known", () => {
    expect(checkFile(ready({ status: "uploading", pageCount: null, opts: { ...DEFAULTS, pageRange: "9-2" } }), RATES)).toEqual({ state: "pending" });
  });

  it("is sides times the rate, with the defaults: one copy, black and white, one side, all pages", () => {
    expect(DEFAULTS).toEqual({ copies: 1, color: false, duplex: false, pageRange: null });
    expect(checkFile(ready(), RATES)).toMatchObject({ state: "ok", estimate: { printedSides: 3, paisePerSide: 200, amountPaise: 600 } });
    expect(checkFile(ready({ opts: { copies: 2, color: true, duplex: false, pageRange: "1-2" } }), RATES)).toMatchObject({ state: "ok", estimate: { amountPaise: 4000 } });
  });

  it("checks the page range against the page count, in the website's words", () => {
    for (const range of ["4", "0", "3-1", "1-", "a", "1;2"]) {
      expect(checkFile(ready({ opts: { ...DEFAULTS, pageRange: range } }), RATES)).toEqual({ state: "bad", problem: "Check the page range: this file has 3 pages." });
    }
    expect(checkFile(ready({ pageCount: 1, opts: { ...DEFAULTS, pageRange: "2" } }), RATES)).toEqual({ state: "bad", problem: "Check the page range: this file has 1 page." });
    expect(checkFile(ready({ opts: { ...DEFAULTS, pageRange: " 1-2, 3 " } }), RATES).state).toBe("ok");
  });

  it("still checks the settings when the shop's price list could not be read", () => {
    expect(checkFile(ready(), null)).toMatchObject({ state: "ok", estimate: { printedSides: 3, amountPaise: 0 } });
    expect(checkFile(ready({ opts: { ...DEFAULTS, pageRange: "9" } }), null).state).toBe("bad");
  });

  it("adds up the files that can be priced", () => {
    const files = [ready(), ready({ key: "f2", documentId: "doc-2", pageCount: 2, opts: { ...DEFAULTS, color: true } }), ready({ key: "f3", status: "uploading", pageCount: null })];
    expect(totalOf(files.map((f) => checkFile(f, RATES)))).toEqual({ paise: 600 + 2000, sides: 5, files: 2 });
    expect(totalOf([])).toEqual({ paise: 0, sides: 0, files: 0 });
  });

  it("says what a file would cost with one setting changed", () => {
    expect(priceWith(ready(), { color: true }, RATES)).toBe("₹30");
    expect(priceWith(ready(), { duplex: true }, RATES)).toBe("₹4.50");
    expect(priceWith(ready({ pageCount: null }), { color: true }, RATES)).toBeNull();
    expect(priceWith(ready({ opts: { ...DEFAULTS, pageRange: "9" } }), { color: true }, RATES)).toBeNull();
    expect(priceWith(ready(), { color: true }, null)).toBeNull();
  });

  it("shows the rate a side until the file can be priced", () => {
    expect(rateWith(DEFAULTS, { color: true }, RATES)).toBe("₹10 a side");
    expect(rateWith(DEFAULTS, { duplex: true }, RATES)).toBe("₹1.50 a side");
    expect(rateWith(DEFAULTS, {}, null)).toBeNull();
  });

  it("sums a file's settings up in a line", () => {
    expect(summary(DEFAULTS)).toBe("Black and white · One side · 1 copy");
    expect(summary({ copies: 3, color: true, duplex: true, pageRange: " 1-2 " })).toBe("Colour · Both sides · 3 copies · pages 1-2");
  });
});

describe("the exact price", () => {
  const two = [ready(), ready({ key: "f2", documentId: "doc-2", opts: { copies: 2, color: true, duplex: true, pageRange: " 1-2 " } })];
  const quote = { quote_id: "q-1", total_paise: 600, currency: "INR", rate_card_version: 1, items: [] };
  const priced = (files: SendFile[], colourOk = true) => ({ quote, signature: signature(quoteItems(files, colourOk)) });

  it("asks the server about uploaded files only, with the settings as the server reads them", () => {
    const files = [...two, ready({ key: "f3", status: "uploading", documentId: null }), ready({ key: "f4", status: "rejected", documentId: null })];
    expect(quoteItems(files, true)).toEqual([
      { document_id: "doc-1", options: { copies: 1, color: false, duplex: false, page_range: null } },
      { document_id: "doc-2", options: { copies: 2, color: true, duplex: true, page_range: "1-2" } },
    ]);
  });

  it("never asks for colour at a shop that prints black and white only", () => {
    expect(quoteItems(two, false).map((i) => i.options.color)).toEqual([false, false]);
  });

  it("holds while nothing changes", () => {
    expect(isCurrent(priced(two), two, true)).toBe(true);
    expect(isCurrent(priced(two), two.map((f) => ({ ...f, progress: 1, somePages: true })), true)).toBe(true);   // not a print setting
    expect(isCurrent(null, two, true)).toBe(false);
  });

  it("is stale after any setting changes, a file is added or removed, or colour is switched off", () => {
    const p = priced(two);
    const change = (opts: Partial<SendFile["opts"]>) => [two[0], { ...two[1], opts: { ...two[1].opts, ...opts } }];
    expect(isCurrent(p, change({ copies: 3 }), true)).toBe(false);
    expect(isCurrent(p, change({ color: false }), true)).toBe(false);
    expect(isCurrent(p, change({ duplex: false }), true)).toBe(false);
    expect(isCurrent(p, change({ pageRange: "1" }), true)).toBe(false);
    expect(isCurrent(p, change({ pageRange: "1-2" }), true)).toBe(true);                    // the same range without the spaces
    expect(isCurrent(p, [two[0]], true)).toBe(false);
    expect(isCurrent(p, [...two, ready({ key: "f3", documentId: "doc-3" })], true)).toBe(false);
    expect(isCurrent(p, two, false)).toBe(false);
  });
});

describe("what the main button may do", () => {
  const ok = (files: SendFile[], exact = false) => stageOf(files, files.map((f) => checkFile(f, RATES)), exact);

  it("nothing without files", () => { expect(ok([])).toEqual({ kind: "empty" }); });

  it("waits for every upload", () => {
    expect(ok([ready(), ready({ key: "f2", status: "uploading", pageCount: null })])).toEqual({ kind: "blocked", why: "uploading", message: "Uploading your file" });
    expect(ok([ready({ status: "waiting", pageCount: null }), ready({ key: "f2", status: "checking", pageCount: null })])).toMatchObject({ message: "Uploading 2 files" });
  });

  it("a failed or refused file must be dealt with first", () => {
    expect(ok([ready(), ready({ key: "f2", status: "failed" })])).toMatchObject({ kind: "blocked", why: "failed" });
    expect(ok([ready(), ready({ key: "f2", status: "rejected" })])).toMatchObject({ kind: "blocked", why: "rejected" });
  });

  it("a wrong page range blocks, and names the file when there are several", () => {
    const bad = ready({ key: "f2", name: "two.pdf", opts: { ...DEFAULTS, pageRange: "9" } });
    expect(ok([bad])).toEqual({ kind: "blocked", why: "settings", message: "Check the page range above." });
    expect(ok([ready(), bad])).toMatchObject({ message: "two.pdf: Check the page range: this file has 3 pages." });
  });

  it("asks for the exact price, then sends", () => {
    expect(ok([ready()])).toEqual({ kind: "estimate" });
    expect(ok([ready()], true)).toEqual({ kind: "exact" });
  });
});

describe("reading an error", () => {
  const err = (code: string, status = 409) => new ApiError(code, "x", status);

  it("knows a file that can only be removed from one that can be tried again", () => {
    for (const code of ["file_not_pdf", "pdf_unreadable", "pdf_encrypted", "file_too_large", "too_many_documents"]) expect(isRefused(err(code, 422))).toBe(true);
    for (const code of ["network", "upload_failed", "upload_missing", "rate_limited", "try_again", "unknown"]) expect(isRefused(err(code))).toBe(false);
    expect(isRefused(new Error("boom"))).toBe(false);
  });

  it("knows when the bytes already sent are still good", () => {
    expect([isPassing(err("network", 0)), isPassing(err("try_again", 503)), isPassing(err("rate_limited", 429)), isPassing(err("unknown", 502)), isPassing(new Error("boom"))]).toEqual([true, true, true, true, true]);
    expect([isPassing(err("upload_missing")), isPassing(err("upload_size_mismatch", 422)), isPassing(err("upload_failed", 403))]).toEqual([false, false, false]);
  });

  it("knows when the files are gone from the server", () => {
    expect(["order_not_found", "order_expired", "document_not_ready", "document_not_found"].every((c) => FILE_GONE.has(c))).toBe(true);
    expect(FILE_GONE.has("shop_not_accepting")).toBe(false);
  });
});

describe("the list of files", () => {
  it("a new file waits with the defaults, and the first one is open", () => {
    const s = added(pdf("a.pdf"), pdf("b.pdf", 2000));
    expect(s.files.map((f) => [f.key, f.name, f.status, f.size])).toEqual([["f1", "a.pdf", "waiting", 1000], ["f2", "b.pdf", "waiting", 2000]]);
    expect(s.files[0].opts).toEqual(DEFAULTS);
    expect(s.openKey).toBe("f1");
  });

  it("goes from waiting through uploading and checking to ready", () => {
    let s = added(pdf());
    s = play([{ type: "start", key: "f1" }, { type: "progress", key: "f1", fraction: 0.4 }], s);
    expect(s.files[0]).toMatchObject({ status: "uploading", progress: 0.4 });
    s = play([{ type: "progress", key: "f1", fraction: 0.2 }], s);
    expect(s.files[0].progress).toBe(0.4);                                // the line never goes backwards
    s = play([{ type: "checking", key: "f1" }], s);
    expect(s.files[0]).toMatchObject({ status: "checking", progress: 1 });
    s = play([{ type: "ready", key: "f1", documentId: "doc-1", pageCount: 3 }], s);
    expect(s.files[0]).toMatchObject({ status: "ready", documentId: "doc-1", pageCount: 3, error: null });
  });

  it("settings can be changed in any state and survive the upload", () => {
    let s = added(pdf());
    s = play([{ type: "start", key: "f1" }, { type: "options", key: "f1", change: { copies: 4, color: true } }, { type: "pages", key: "f1", some: true },
      { type: "options", key: "f1", change: { pageRange: "1-2" } }, { type: "checking", key: "f1" }, { type: "ready", key: "f1", documentId: "d", pageCount: 3 }], s);
    expect(s.files[0]).toMatchObject({ status: "ready", somePages: true, opts: { copies: 4, color: true, duplex: false, pageRange: "1-2" } });
    s = play([{ type: "pages", key: "f1", some: false }], s);
    expect(s.files[0]).toMatchObject({ somePages: false, opts: { pageRange: null } });   // "all pages" forgets the range
  });

  it("a failed upload keeps its settings, can be tried again, and can fail again", () => {
    let s = added(pdf());
    s = play([{ type: "start", key: "f1" }, { type: "options", key: "f1", change: { copies: 2 } }, { type: "fail", key: "f1", message: "The upload was interrupted.", rejected: false }], s);
    expect(s.files[0]).toMatchObject({ status: "failed", error: "The upload was interrupted.", progress: 0, opts: { copies: 2 } });
    s = play([{ type: "retry", key: "f1" }], s);
    expect(s.files[0]).toMatchObject({ status: "waiting", error: null, opts: { copies: 2 } });
    s = play([{ type: "start", key: "f1" }, { type: "fail", key: "f1", message: "Again.", rejected: false }, { type: "retry", key: "f1" }, { type: "start", key: "f1" },
      { type: "checking", key: "f1" }, { type: "ready", key: "f1", documentId: "d", pageCount: 1 }], s);
    expect(s.files[0]).toMatchObject({ status: "ready", pageCount: 1, opts: { copies: 2 } });
  });

  it("a rejected file cannot be tried again, only removed", () => {
    let s = added(pdf());
    s = play([{ type: "start", key: "f1" }, { type: "checking", key: "f1" }, { type: "fail", key: "f1", message: "This PDF is password-protected.", rejected: true }], s);
    expect(s.files[0]).toMatchObject({ status: "rejected", error: "This PDF is password-protected." });
    expect(play([{ type: "retry", key: "f1" }, { type: "start", key: "f1" }], s)).toBe(s);
    expect(play([{ type: "remove", key: "f1" }], s).files).toEqual([]);
  });

  it("a file refused before upload is a rejected row and does not count towards the order", () => {
    const s = added(pdf("notes.txt", 10, "text/plain"), pdf("ok.pdf"));
    expect(s.files.map((f) => [f.status, f.error])).toEqual([["rejected", "Only PDF files can be printed."], ["waiting", null]]);
    expect(counted(s.files).map((f) => f.name)).toEqual(["ok.pdf"]);
    expect(s.openKey).toBe("f2");                                         // never a file that has no settings
  });

  it("an answer that arrives late changes nothing", () => {
    let s = added(pdf(), pdf("b.pdf"));
    s = play([{ type: "start", key: "f1" }, { type: "checking", key: "f1" }, { type: "ready", key: "f1", documentId: "d", pageCount: 3 }], s);
    expect(play([{ type: "fail", key: "f1", message: "late", rejected: false }, { type: "progress", key: "f1", fraction: 0.1 }, { type: "start", key: "f1" }], s)).toBe(s);
    const removed = play([{ type: "remove", key: "f2" }], s);
    expect(play([{ type: "ready", key: "f2", documentId: "x", pageCount: 9 }, { type: "fail", key: "f2", message: "late", rejected: false }], removed)).toBe(removed);
  });

  it("removing the open file opens the next one, and keys are never used twice", () => {
    let s = added(pdf("a.pdf"), pdf("b.pdf"));
    s = play([{ type: "open", key: "f2" }], s);
    expect(s.openKey).toBe("f2");
    s = play([{ type: "remove", key: "f2" }], s);
    expect(s.openKey).toBe("f1");
    s = play([{ type: "add", rows: takeFiles(1, [pdf("c.pdf")]).rows }], s);
    expect(s.files.map((f) => f.key)).toEqual(["f1", "f3"]);
    s = play([{ type: "clear" }, { type: "add", rows: takeFiles(0, [pdf("d.pdf")]).rows }], s);
    expect(s.files.map((f) => f.key)).toEqual(["f4"]);
    expect(s.openKey).toBe("f4");
  });

  it("copies colour, sides and copies to every file, but not the page range", () => {
    let s = added(pdf("a.pdf"), pdf("b.pdf"));
    s = play([{ type: "options", key: "f1", change: { copies: 5, color: true, duplex: true, pageRange: "1" } }, { type: "sameForAll", key: "f1" }], s);
    expect(s.files[1].opts).toEqual({ copies: 5, color: true, duplex: true, pageRange: null });
  });

  it("a shop without colour turns every file to black and white", () => {
    let s = added(pdf("a.pdf"), pdf("b.pdf"));
    s = play([{ type: "options", key: "f2", change: { color: true } }, { type: "blackAndWhite" }], s);
    expect(s.files.map((f) => f.opts.color)).toEqual([false, false]);
    expect(play([{ type: "blackAndWhite" }], s)).toBe(s);
  });
});
