// Everything the send screen does with the server, in the website's order (apps/web/src/pages/ShopPage.tsx):
// the order is made when the first file is chosen, each file is announced, uploaded and checked on its own in
// the background, then the exact price is asked for, then the order is sent.
// The order's secret and the upload addresses stay in refs: never in state that is drawn, never logged.
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api, errorMessage, uploadFile, type Schemas } from "../api";
import type { Options, Rates } from "../shared/estimate";
import { forgetSecret, rememberOrder, saveSecret } from "../store";
import { haptic } from "../ui";
import { NO_FILES, filesReducer } from "./files";
import {
  FILE_GONE, GONE, ORDER_UNUSABLE, TOO_MANY, checkFile, codeOf, counted, isCurrent, isPassing, isRefused, quoteItems, signature, stageOf,
  takeFiles, totalOf, type Picked, type Priced, type SendFile,
} from "./logic";
import { pickPdfs } from "./pick";

/** How many files travel at once. Two keeps a phone on mobile data moving without starving either upload. */
export const MAX_PARALLEL = 2;
const NO_PICKER = "Could not open your files. Please try again.";

type Kept = { orderId: string; secret: string; shortCode: string };
/** Where one file is on the server. `uploaded` means its bytes arrived, so a retry only has to ask for the check again. */
type Sent = { orderId: string; documentId: string; url: string; headers: Record<string, string>; uploaded: boolean };
const ORDER_IS_GONE = Symbol("the order made for this visit is gone");

export type SendOrderInput = {
  shopCode: string;
  shopName: string;
  /** False when the shop has said it does not print in colour. */
  shopColour: boolean;
  /** The shop's price list, or null when it could not be read (the exact price still works). */
  rates: Rates | null;
  /** Called once the shop has the order and the phone remembers it. */
  onSent: (orderId: string) => void;
};

export function useSendOrder({ shopCode, shopName, shopColour, rates, onSent }: SendOrderInput) {
  const [state, dispatch] = useReducer(filesReducer, NO_FILES);
  const [priced, setPriced] = useState<Priced | null>(null);
  const [sendError, setSendError] = useState<string | null>(null);     // about the price or the sending: shown by the button
  const [notice, setNotice] = useState<string | null>(null);           // about choosing files: shown by the file list
  const [colourRefused, setColourRefused] = useState(false);           // the server said so although the shop page did not
  const colourOk = shopColour && !colourRefused;

  const order = useRef<Kept | null>(null);
  const making = useRef<Promise<Kept> | null>(null);
  const sent = useRef(new Map<string, Sent>());
  const stops = useRef(new Map<string, AbortController>());
  const active = useRef(new Set<string>());
  const epoch = useRef(0);            // goes up when everything is cleared, so an upload from before says nothing
  const alive = useRef(true);
  const picking = useRef(false);
  const busy = useRef(false);         // one press at a time, however fast the button is tapped
  const tried = useRef(false);        // a send was attempted: the order may be at the shop, so its secret is kept
  const latest = useRef({ files: state.files, colourOk, priced, shopName, onSent });
  latest.current = { files: state.files, colourOk, priced, shopName, onSent };

  /** The files are no longer on the server: forget them all and say so. */
  const startOver = useCallback((why: string) => {
    epoch.current += 1;
    for (const stop of stops.current.values()) stop.abort();
    stops.current.clear(); active.current.clear(); sent.current.clear();
    if (order.current) void forgetSecret(order.current.orderId);
    order.current = null;
    dispatch({ type: "clear" });
    setPriced(null); setSendError(null); setNotice(why);
  }, []);

  /** One order per visit, made when the first file needs it. Files chosen together wait for the same answer. */
  const ensureOrder = useCallback((): Promise<Kept> => {
    if (order.current) return Promise.resolve(order.current);
    making.current ??= api.createOrder(shopCode)
      .then((made) => {
        const kept = { orderId: made.order_id, secret: made.order_secret, shortCode: made.short_code };
        order.current = kept;
        void saveSecret(kept.orderId, kept.secret);
        return kept;
      })
      .finally(() => { making.current = null; });
    return making.current;
  }, [shopCode]);

  const announce = useCallback(async (f: SendFile): Promise<Sent> => {
    const body: Schemas["RegisterDocumentRequest"] = { file_name: f.name.slice(0, 255), byte_size: f.size, content_type: "application/pdf" };
    const from = (kept: Kept, reg: Schemas["RegisterDocumentResponse"]): Sent =>
      ({ orderId: kept.orderId, documentId: reg.document_id, url: reg.upload_url, headers: reg.upload_headers, uploaded: false });
    let kept = await ensureOrder();
    try {
      return from(kept, await api.registerDocument(kept.orderId, kept.secret, body));
    } catch (e) {
      if (!ORDER_UNUSABLE.has(codeOf(e))) throw e;
      // the files already uploaded belong to that order: a fresh order could not send them
      if (latest.current.files.some((x) => x.status === "ready")) throw ORDER_IS_GONE;
      if (order.current === kept) order.current = null;
      kept = await ensureOrder();
      return from(kept, await api.registerDocument(kept.orderId, kept.secret, body));
    }
  }, [ensureOrder]);

  const run = useCallback(async (f: SendFile) => {
    const mine = epoch.current;
    const stop = new AbortController();
    const live = () => alive.current && mine === epoch.current && !stop.signal.aborted;
    active.current.add(f.key);
    stops.current.set(f.key, stop);
    dispatch({ type: "start", key: f.key });
    try {
      let at = sent.current.get(f.key);
      if (!at?.uploaded || at.orderId !== order.current?.orderId) {
        at = await announce(f);
        if (!live()) return;
        sent.current.set(f.key, at);
        let shown = -1;
        await uploadFile(f.uri, at.url, at.headers, (fraction) => {
          const step = Math.round(fraction * 50);                 // the line moves in fiftieths: smooth, and cheap to draw
          if (step !== shown && live()) { shown = step; dispatch({ type: "progress", key: f.key, fraction }); }
        }, stop.signal);
        at.uploaded = true;
      }
      if (!live()) return;
      dispatch({ type: "checking", key: f.key });
      const kept = order.current;
      if (!kept) throw ORDER_IS_GONE;
      const checked = await api.finalizeDocument(kept.orderId, at.documentId, kept.secret);
      if (!live()) return;
      dispatch({ type: "ready", key: f.key, documentId: at.documentId, pageCount: checked.page_count });
    } catch (e) {
      if (!live()) return;
      if (e === ORDER_IS_GONE) { startOver(GONE); haptic("warning"); return; }
      if (!isPassing(e)) sent.current.delete(f.key);             // the next try starts from the beginning
      dispatch({ type: "fail", key: f.key, message: errorMessage(e), rejected: isRefused(e) });
      haptic("warning");
    } finally {
      active.current.delete(f.key);
      if (stops.current.get(f.key) === stop) stops.current.delete(f.key);
    }
  }, [announce, startOver]);

  // Start whatever is waiting, a few at a time.
  useEffect(() => {
    for (const f of state.files) {
      if (active.current.size >= MAX_PARALLEL) break;
      if (f.status === "waiting" && !active.current.has(f.key)) void run(f);
    }
  }, [state.files, run]);

  // A shop that does not print in colour: no file may ask for it, whatever was chosen before.
  useEffect(() => { if (!colourOk) dispatch({ type: "blackAndWhite" }); }, [colourOk, state.files]);

  // Leaving with an unsent order abandons it, as the website does: the uploads stop and the server lets the
  // order run out by itself. Its secret is of no more use, unless a send was tried and may have arrived.
  useEffect(() => {
    alive.current = true;
    const running = stops.current;
    return () => {
      alive.current = false;
      for (const stop of running.values()) stop.abort();
      if (order.current && !tried.current) void forgetSecret(order.current.orderId);
    };
  }, []);

  const add = useCallback((picked: Picked[]) => {
    const { rows, tooMany } = takeFiles(counted(latest.current.files).length, picked);
    setSendError(null);
    setNotice(tooMany ? TOO_MANY : null);
    if (tooMany || rows.some((r) => r.refusal)) haptic("warning");
    dispatch({ type: "add", rows });
  }, []);

  /** Opens the phone's file picker. A second tap while it is open does nothing. */
  const choose = useCallback(async () => {
    if (picking.current) return;
    picking.current = true;
    try {
      const picked = await pickPdfs();
      if (picked && alive.current) add(picked);
    } catch {
      if (alive.current) setNotice(NO_PICKER);
    } finally { picking.current = false; }
  }, [add]);

  const remove = useCallback((key: string) => {
    stops.current.get(key)?.abort();
    stops.current.delete(key); active.current.delete(key); sent.current.delete(key);
    setSendError(null); setNotice(null);
    dispatch({ type: "remove", key });
  }, []);
  const retry = useCallback((key: string) => { setSendError(null); dispatch({ type: "retry", key }); }, []);
  const setOptions = useCallback((key: string, change: Partial<Options>) => { setSendError(null); dispatch({ type: "options", key, change }); }, []);
  const setSomePages = useCallback((key: string, some: boolean) => { setSendError(null); dispatch({ type: "pages", key, some }); }, []);
  const sameForAll = useCallback((key: string) => { setSendError(null); dispatch({ type: "sameForAll", key }); }, []);
  const open = useCallback((key: string) => dispatch({ type: "open", key }), []);

  const problem = (e: unknown) => {
    if (!alive.current) return;
    if (FILE_GONE.has(codeOf(e))) startOver(GONE);
    else setSendError(errorMessage(e));
    haptic("warning");
  };

  const price = useMutation({
    mutationFn: async (): Promise<Priced | null> => {
      const kept = order.current;
      const items = quoteItems(latest.current.files, latest.current.colourOk);
      if (!kept || items.length === 0) return null;
      return { quote: await api.createQuote(kept.orderId, kept.secret, { items }), signature: signature(items) };
    },
    onSuccess: (p) => { if (p) setPriced(p); },
    onError: (e) => {
      // this screen was opened before the shop switched colour off
      if (codeOf(e) === "color_not_available") setColourRefused(true);
      problem(e);
    },
    onSettled: () => { busy.current = false; },
  });

  const send = useMutation({
    mutationFn: async (): Promise<string | null> => {
      const kept = order.current;
      const now = latest.current;
      if (!kept || !isCurrent(now.priced, now.files, now.colourOk)) return null;
      tried.current = true;
      try {
        await api.submitOrder(kept.orderId, kept.secret, now.priced.quote.quote_id);
      } catch (e) {
        // "already submitted" means an earlier tap did reach the shop although its answer never arrived: show that order
        if (codeOf(e) !== "order_not_draft") throw e;
      }
      await rememberOrder({ id: kept.orderId, code: kept.shortCode, shopCode, shopName: now.shopName });
      return kept.orderId;
    },
    onSuccess: (orderId) => { if (orderId && alive.current) latest.current.onSent(orderId); },
    onError: (e) => {
      if (codeOf(e) === "quote_not_found") setPriced(null);
      problem(e);
    },
    onSettled: () => { busy.current = false; },
  });

  const press = (what: typeof price | typeof send) => {
    if (busy.current) return;
    busy.current = true;
    setSendError(null);
    what.mutate();
  };

  const checks = useMemo(() => state.files.map((f) => checkFile(f, rates)), [state.files, rates]);
  const exact = isCurrent(priced, state.files, colourOk);
  const quote = exact ? priced.quote : null;
  const exactPaise = useMemo(() => new Map((quote?.items ?? []).map((i) => [i.document_id, i.amount_paise])), [quote]);

  return {
    files: state.files,
    openKey: state.openKey,
    checks,
    totals: useMemo(() => totalOf(checks), [checks]),
    stage: stageOf(state.files, checks, exact),
    /** The server's price, only while it still matches what is on screen. */
    quote,
    exactPaise,
    colourOk,
    working: send.isPending ? "send" as const : price.isPending ? "price" as const : null,
    sendError,
    notice,
    choose, add, remove, retry, setOptions, setSomePages, sameForAll, open,
    seePrice: () => press(price),
    sendToShop: () => press(send),
  };
}

export type SendOrder = ReturnType<typeof useSendOrder>;
