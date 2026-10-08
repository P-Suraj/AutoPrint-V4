// The rules of the send screen as plain functions: which files are taken, what a file costs, when the exact
// price still holds, and what the button at the bottom may do. No React and no network, so all of it is tested
// directly. The limits and the sentences are the website's (apps/web/src/pages/ShopPage.tsx).
import { ApiError, type Schemas } from "../api";
import { estimate, rupees, type Estimate, type Options, type Rates } from "../shared/estimate";

export const MAX_BYTES = 26_214_400;        // 25 MB, the server's limit for one file
export const MAX_FILES = 20;                // the server's limit for one order
export const TOO_MANY = `One order can have at most ${MAX_FILES} files.`;
export const GONE = "Your files are no longer kept. Please choose them again.";
export const UNREADABLE = "This PDF could not be read. Try saving or exporting it again.";

// With no price list the settings can still be checked; the price then comes from the exact quote.
export const NO_RATES: Rates = { bw: { simplex: [], duplex: [] }, color: { simplex: [], duplex: [] } };
export const DEFAULTS: Options = { copies: 1, color: false, duplex: false, pageRange: null };

/** A file as the phone's picker hands it over. `size` is null when the phone did not say. */
export type Picked = { uri: string; name: string; size: number | null; mimeType?: string | null };

export type Status = "waiting" | "uploading" | "checking" | "ready" | "failed" | "rejected";

/** One chosen file: where it is on the phone, how far its upload is, and how it is to be printed. */
export type SendFile = {
  key: string;
  uri: string;
  name: string;
  size: number;
  status: Status;
  /** 0 to 1 while uploading. */
  progress: number;
  /** Known once the server has checked the upload. */
  documentId: string | null;
  pageCount: number | null;
  /** Why it failed or was refused, in the server's words where it has any. */
  error: string | null;
  opts: Options;
  /** Only which of the two "Pages" choices is shown. */
  somePages: boolean;
};

export const pagesText = (n: number) => `${n} ${n === 1 ? "page" : "pages"}`;
export const sidesText = (n: number) => `${n} ${n === 1 ? "side" : "sides"}`;
export const filesText = (n: number) => `${n} ${n === 1 ? "file" : "files"}`;

export function fileSize(bytes: number): string {
  return bytes < 1_048_576 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1_048_576).toFixed(1)} MB`;
}

/** Why this file cannot be sent, or null. Checked before anything is uploaded. */
export function refusal(f: Picked): string | null {
  if (f.mimeType !== "application/pdf" && !f.name.toLowerCase().endsWith(".pdf")) return "Only PDF files can be printed.";
  if (f.size === null) return UNREADABLE;
  if (f.size === 0) return "This file is empty. Choose another PDF.";
  if (f.size > MAX_BYTES) return "The file is larger than 25 MB.";
  return null;
}

/**
 * What to do with a selection when `have` files are already in the order. Every chosen file gets a row, with
 * the reason when it is refused; good files beyond the twentieth are left out and `tooMany` says so.
 */
export function takeFiles(have: number, picked: Picked[]): { rows: { file: Picked; refusal: string | null }[]; tooMany: boolean } {
  const rows: { file: Picked; refusal: string | null }[] = [];
  let room = MAX_FILES - have;
  let tooMany = false;
  for (const file of picked) {
    const why = refusal(file);
    if (why === null) {
      if (room <= 0) { tooMany = true; continue; }
      room -= 1;
    }
    rows.push({ file, refusal: why });
  }
  return { rows, tooMany };
}

/** Files that count towards the order: everything except the ones that were refused. */
export const counted = (files: SendFile[]) => files.filter((f) => f.status !== "rejected");

// ---- the price

export type Check =
  | { state: "pending" }                                  // the page count is not known yet
  | { state: "ok"; estimate: Extract<Estimate, { ok: true }> }
  | { state: "bad"; problem: string };

/** The estimate for one file, or what is wrong with its settings. Nothing can be checked before the page count is known. */
export function checkFile(f: SendFile, rates: Rates | null): Check {
  if (f.status !== "ready" || f.pageCount === null) return { state: "pending" };
  const e = estimate(f.pageCount, f.opts, rates ?? NO_RATES);
  if (e.ok) return { state: "ok", estimate: e };
  return {
    state: "bad",
    problem: e.code === "invalid_page_range" ? `Check the page range: this file has ${pagesText(f.pageCount)}.` : "Copies must be between 1 and 100.",
  };
}

export type Totals = { paise: number; sides: number; files: number };

export function totalOf(checks: Check[]): Totals {
  return checks.reduce<Totals>(
    (t, c) => (c.state === "ok" ? { paise: t.paise + c.estimate.amountPaise, sides: t.sides + c.estimate.printedSides, files: t.files + 1 } : t),
    { paise: 0, sides: 0, files: 0 },
  );
}

/** What one file would cost with one setting changed, for the line under each choice. Null when it cannot be priced. */
export function priceWith(f: SendFile, change: Partial<Options>, rates: Rates | null): string | null {
  if (!rates || f.pageCount === null) return null;
  const e = estimate(f.pageCount, { ...f.opts, ...change }, rates);
  return e.ok ? rupees(e.amountPaise) : null;
}

/** The shop's rate for these settings, for the line under a choice while the file itself cannot be priced yet. */
export function rateWith(opts: Options, change: Partial<Options>, rates: Rates | null): string | null {
  if (!rates) return null;
  const o = { ...opts, ...change };
  const first = (o.color ? rates.color : rates.bw)[o.duplex ? "duplex" : "simplex"][0];
  return first ? `${rupees(first.paise_per_side)} a side` : null;
}

export function summary(o: Options): string {
  const range = o.pageRange?.trim();
  return `${o.color ? "Colour" : "Black and white"} · ${o.duplex ? "Both sides" : "One side"} · ${o.copies} ${o.copies === 1 ? "copy" : "copies"}${range ? ` · pages ${range}` : ""}`;
}

// ---- the exact price

type Item = Schemas["QuoteItemRequest"];

/** What the server is asked to price: the uploaded files, in order, with their settings as the server reads them. */
export function quoteItems(files: SendFile[], colourOk: boolean): Item[] {
  return files.flatMap((f) => (f.status === "ready" && f.documentId
    ? [{ document_id: f.documentId, options: { copies: f.opts.copies, color: f.opts.color && colourOk, duplex: f.opts.duplex, page_range: f.opts.pageRange?.trim() || null } }]
    : []));
}

/** Two requests with the same signature get the same price, so an exact price stays good exactly as long as this does. */
export const signature = (items: Item[]) => JSON.stringify(items.map((i) => [i.document_id, i.options.copies, i.options.color, i.options.duplex, i.options.page_range ?? null]));

export type Priced = { quote: Schemas["QuoteResponse"]; signature: string };

/** True while nothing that the exact price was worked out from has changed: the files, their order and every setting. */
export function isCurrent(priced: Priced | null, files: SendFile[], colourOk: boolean): priced is Priced {
  return priced !== null && priced.signature === signature(quoteItems(files, colourOk));
}

// ---- what the button at the bottom may do

export type Stage =
  | { kind: "empty" }
  | { kind: "blocked"; why: "failed" | "rejected" | "uploading" | "settings"; message: string }
  | { kind: "estimate" }      // every file is ready: the exact price can be asked for
  | { kind: "exact" };        // the exact price is on screen and still holds: the order can be sent

export function stageOf(files: SendFile[], checks: Check[], exact: boolean): Stage {
  if (files.length === 0) return { kind: "empty" };
  if (files.some((f) => f.status === "failed")) return { kind: "blocked", why: "failed", message: "A file did not upload. Try again or remove it." };
  if (files.some((f) => f.status === "rejected")) return { kind: "blocked", why: "rejected", message: "A file cannot be printed. Remove it to go on." };
  const moving = files.filter((f) => f.status !== "ready").length;
  if (moving > 0) return { kind: "blocked", why: "uploading", message: moving === 1 ? "Uploading your file" : `Uploading ${moving} files` };
  const bad = checks.findIndex((c) => c.state === "bad");
  if (bad >= 0) {
    const c = checks[bad];
    // With one file the full sentence is already under the box that is wrong; with several, the file is named here.
    const problem = c.state === "bad" ? c.problem : "";
    return { kind: "blocked", why: "settings", message: files.length > 1 ? `${files[bad].name}: ${problem}` : "Check the page range above." };
  }
  return { kind: exact ? "exact" : "estimate" };
}

// ---- reading an error

export const codeOf = (e: unknown) => (e instanceof ApiError ? e.code : "");

// The file itself cannot be printed, or the order cannot take it: trying again cannot help, it can only be removed.
const REFUSED = new Set(["file_not_pdf", "pdf_unreadable", "pdf_encrypted", "file_too_large", "too_many_documents"]);
export const isRefused = (e: unknown) => REFUSED.has(codeOf(e));

// The order made at the start of this visit cannot take another file (an unsent order is kept for an hour).
export const ORDER_UNUSABLE = new Set(["order_not_found", "order_expired", "order_not_draft"]);
// The uploaded files are no longer there to be priced or sent.
export const FILE_GONE = new Set(["order_not_found", "order_expired", "document_not_ready", "document_not_found"]);

/** The connection or a busy server: what was already uploaded is still good, so a retry need not send the file again. */
export function isPassing(e: unknown): boolean {
  return !(e instanceof ApiError) || e.code === "network" || e.code === "try_again" || e.code === "rate_limited" || e.status >= 500;
}
