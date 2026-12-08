// Status page. Polls the API; never shows anything the server did not say. Wording comes from the server
// (apps/api/app/wording.py) so it can never claim "printed" before the evidence rule allows it.
import { memo, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ApiError, api, leaveForPayment, type Schemas } from "../api";
import { rupees } from "../estimate";
import { forgetOrder, loadSecret } from "../store";
import { Icon, TopBar } from "../ui";

const FINAL = new Set(["closed", "cancelled", "expired"]);
// How often the server is asked. Quick while something is about to happen; slower once the customer has been
// waiting for the shop for a while (an approval can take many minutes and each question costs a server call).
// Quickest between the shop's approval and the result: that part lasts a few seconds, so it is a handful of extra
// questions per order, and it is when the customer is standing at the counter watching the page.
export const POLL_MS = 4000;
export const POLL_FAST_MS = 2000;
export const POLL_SLOW_MS = 8000;
export const POLL_SLOW_AFTER_MS = 120_000;
export const RETRY_MAX_MS = 30_000;
// Online payment. Back from the payment page, the server is asked to check with the payment service: once, then at
// most this often while nothing is confirmed. For the first minute after coming back there is no pay button at all,
// so nobody pays twice while a payment that did go through is still on its way to us.
export const PAYMENT_REFRESH_MS = 30_000;
export const CONFIRM_MS = 60_000;
const CLOCK_MS = 15_000;               // how often "Pay within 14 min" is counted again

type Order = Schemas["OrderView"];
type JobStatus = Schemas["OrderJobView"]["status"];
// How many steps of the happy path are behind a job. Other states (declined, cancelled, a problem) have no place on the track.
const STEPS_DONE: Partial<Record<JobStatus, number>> = { awaiting_approval: 1, approved: 2, printing: 2, completed: 4 };
const TRACK = ["Sent", "Approved", "Printer", "Collect"];
// "hold" is a print the shop is looking at (nothing has gone wrong yet): amber. "bad" is one that could not be made: red.
// The mark and the words of a card always share the one colour of its tone.
const TONE: Record<JobStatus, "wait" | "go" | "done" | "hold" | "bad" | "off"> = {
  awaiting_payment: "wait", awaiting_approval: "wait", approved: "go", printing: "go", completed: "done",
  failed: "bad", needs_attention: "hold", rejected: "off", cancelled: "off", expired: "off",
};

function StatusArt({ status }: { status: JobStatus }) {
  const tone = TONE[status];
  return (
    <span className={`art ${tone}${status === "printing" ? " printing" : ""}`} aria-hidden="true">
      {status === "completed" ? <Icon.check size={34} />
        : status === "awaiting_approval" || status === "awaiting_payment" ? <Icon.clock size={32} />
        : status === "approved" || status === "printing" ? <><Icon.printer size={32} /><i className="sheet" /></>
        : tone === "bad" || tone === "hold" ? <Icon.alert size={32} /> : <Icon.x size={30} />}
    </span>
  );
}

function Track({ status }: { status: JobStatus }) {
  const done = STEPS_DONE[status];
  if (!done) return null;
  return (
    <ol className="track" aria-hidden="true">
      {TRACK.map((label, i) => {
        const n = i + 1;
        const state = n <= done ? "done" : n === done + 1 ? "now" : "todo";
        return <li key={label} className={state}><i>{state === "done" ? <Icon.check size={12} /> : null}</i><span>{label}</span></li>;
      })}
    </ol>
  );
}

// One job card. Redrawn only when its own status or wording changes, not on every poll.
const REFUND_NOTE = { pending: "Refund on its way", refunded: "Refunded", failed: "Refund: ask at the counter" } as const;
const Job = memo(function Job({ status, message, name, refund }: { status: JobStatus; message: string; name: string; refund?: string | null }) {
  return (
    <li className={`card job ${TONE[status]}`}>
      <StatusArt status={status} />
      {/* keyed by status: a change of state fades in softly instead of snapping */}
      <span key={status} className="status swap" data-status={status} aria-live="polite">{message}</span>
      <strong className="ellipsis doc">{name}</strong>
      {refund && <span className="refund">{refund}</span>}
      <Track status={status} />
    </li>
  );
});

/** The same answer as last time keeps the same object, so React has nothing to redraw. */
const same = (a: Order | null, b: Order) => a !== null && JSON.stringify(a) === JSON.stringify(b);

export default function OrderPage() {
  const { orderId = "" } = useParams();
  const secret = useMemo(() => loadSecret(orderId), [orderId]);      // read once: the page may itself drop it when the order is gone
  const [order, setOrder] = useState<Order | null>(null);
  const [error, setError] = useState<ApiError | null>(null);          // the order cannot be shown (any more)
  const [cancelError, setCancelError] = useState<string | null>(null);
  const [failedPolls, setFailedPolls] = useState(0);              // in a row; drives what the page says, not the timing
  const [cancelling, setCancelling] = useState(false);
  // Online payment. The payment page sends the customer back here with ?from=payment. That proves nothing: only the
  // server's `payment_status` says "paid". It only tells this page to wait a moment before offering to pay again.
  const [params, setParams] = useSearchParams();
  const [returned] = useState(() => params.get("from") === "payment");
  const [confirming, setConfirming] = useState(returned);
  const [paying, setPaying] = useState(false);
  const [payError, setPayError] = useState<string | null>(null);
  const [now, setNow] = useState(Date.now);
  const askedAt = useRef(0);             // when the server was last asked to check the payment
  const timer = useRef<number | undefined>(undefined);
  const failures = useRef(0);
  const run = useRef(0);                 // only the newest request may touch the page or plan the next one
  const finished = useRef(false);        // a final state, or an answer that will not change: stop asking
  const started = useRef(Date.now());
  const wasDone = useRef(false);

  const refresh = useCallback(async () => {
    if (!secret) return;
    window.clearTimeout(timer.current);
    const mine = ++run.current;
    // A hidden tab (locked phone, another app) is not asked on behalf of: `onWake` below asks the moment it is seen again.
    const next = (ms: number) => { timer.current = window.setTimeout(() => { if (document.visibilityState !== "hidden") void refresh(); }, ms); };
    try {
      const o = await api.getOrder(orderId, secret);
      if (mine !== run.current) return;
      failures.current = 0; setFailedPolls(0); setError(null);
      setOrder((prev) => (same(prev, o) ? prev : o));
      finished.current = FINAL.has(o.status);
      if (!finished.current) {
        const waitingForShop = o.jobs.every((j) => j.status === "awaiting_approval");
        const atThePrinter = o.jobs.some((j) => j.status === "approved" || j.status === "printing");
        next(atThePrinter ? POLL_FAST_MS : waitingForShop && Date.now() - started.current > POLL_SLOW_AFTER_MS ? POLL_SLOW_MS : POLL_MS);
      }
    } catch (e) {
      if (mine !== run.current) return;
      const err = e instanceof ApiError ? e : new ApiError("unknown", "Something went wrong.");
      const passing = err.code === "network" || err.status === 0 || err.status >= 500 || err.status === 429 || err.status === 408;
      if (!passing) {                                              // a definite answer: nothing more to ask
        finished.current = true; setOrder(null); setError(err);
        if (err.code === "order_not_found") forgetOrder(orderId);  // the server no longer has it, so there is nothing to go back to
      } else {                                                     // keep the last good view, say it is delayed, retry more slowly
        failures.current += 1; setFailedPolls(failures.current);
        next(Math.min(RETRY_MAX_MS, POLL_MS * 2 ** failures.current));
      }
    }
  }, [orderId, secret]);

  useEffect(() => {
    void refresh();
    // The phone was unlocked, or the network came back: ask now instead of waiting for the next turn.
    const onWake = () => { if (document.visibilityState !== "hidden" && !finished.current) void refresh(); };
    document.addEventListener("visibilitychange", onWake);
    window.addEventListener("online", onWake);
    return () => {
      run.current += 1; window.clearTimeout(timer.current);
      document.removeEventListener("visibilitychange", onWake); window.removeEventListener("online", onWake);
    };
  }, [refresh]);

  // The mark in the address has done its work: without it a reload shows the order as it is, and does not start the wait again.
  useEffect(() => {
    if (params.get("from") !== "payment") return;
    const rest = new URLSearchParams(params); rest.delete("from");
    setParams(rest, { replace: true });
  }, [params, setParams]);

  useEffect(() => {
    if (!returned) return;
    const t = window.setTimeout(() => setConfirming(false), CONFIRM_MS);
    return () => window.clearTimeout(t);
  }, [returned]);

  // Back from the payment page and nothing confirmed yet: the server asks the payment service. Once now, then every
  // 30 seconds, never more often (`askedAt` holds that even if this effect starts twice). The usual polling shows the result.
  // Paid by UPI straight to the shop (`upi_direct`): no payment service will ever confirm anything, the shopkeeper
  // does. So the server is asked once (a lost "I have paid" is found that way) and not again.
  const unconfirmed = returned && order?.payment_mode === "finflow" && order.payment_status === "pending";
  const once = order?.payment_rail === "upi_direct";
  useEffect(() => {
    if (!unconfirmed || !secret) return;
    let alive = true;
    const ask = async () => {
      if (document.visibilityState === "hidden" || Date.now() - askedAt.current < PAYMENT_REFRESH_MS - 1000) return;
      if (once && askedAt.current) return;
      askedAt.current = Date.now();
      try {
        const r = await api.refreshPayment(orderId, secret);
        if (alive && (once || r.payment_status !== "pending")) void refresh();
      } catch { /* nothing to show: the order itself is still asked for, and that answer is the one that counts */ }
    };
    void ask();
    const t = once ? undefined : window.setInterval(ask, PAYMENT_REFRESH_MS);
    document.addEventListener("visibilitychange", ask);
    return () => { alive = false; window.clearInterval(t); document.removeEventListener("visibilitychange", ask); };
  }, [unconfirmed, once, orderId, secret, refresh]);

  // "Pay within 14 min" counts down while a payment is awaited.
  const payBy = order?.pay_by ?? null;
  useEffect(() => {
    if (!payBy) return;
    setNow(Date.now());
    const t = window.setInterval(() => setNow(Date.now()), CLOCK_MS);
    return () => window.clearInterval(t);
  }, [payBy]);

  // The back button can bring this page back exactly as it was left, with the pay button still spinning.
  useEffect(() => {
    const onShow = (e: PageTransitionEvent) => { if (e.persisted) { setPaying(false); void refresh(); } };
    window.addEventListener("pageshow", onShow);
    return () => window.removeEventListener("pageshow", onShow);
  }, [refresh]);

  // A phone in a pocket: buzz once when everything is ready to collect, and say so in the tab title.
  const allDone = !!order && order.jobs.length > 0 && order.jobs.every((j) => j.status === "completed");
  useEffect(() => {
    if (order) document.title = `${allDone ? "Ready to collect" : "Order"} ${order.short_code} · AutoPrint`;
    if (allDone && !wasDone.current) { try { navigator.vibrate?.(200); } catch { /* not supported: nothing to do */ } }
    wasDone.current = allDone;
    return () => { document.title = "AutoPrint"; };
  }, [order, allDone]);

  async function cancel() {
    // Paid by UPI straight to the shop: nothing returns the money by itself, so the customer is told before cancelling.
    const mayHavePaid = order?.payment_mode === "finflow" && order.payment_rail === "upi_direct" && (order.payment_claimed || order.payment_status === "paid");
    if (!secret || cancelling || !window.confirm(`Cancel this print request?${mayHavePaid ? " If you already paid, ask the shop to return it." : ""}`)) return;
    setCancelling(true); setCancelError(null);
    try { await api.cancelOrder(orderId, secret); }
    catch (e) { setCancelError(e instanceof ApiError ? e.message : "Could not cancel. Please try again."); }
    finally { setCancelling(false); }
    await refresh();                                               // either way, show what the server says now
  }

  async function pay() {
    if (!secret || paying) return;
    setPaying(true); setPayError(null);
    try {
      const r = await api.payOrder(orderId, secret);
      leaveForPayment(r.checkout_url);                               // the whole page goes to the payment page; the button keeps spinning until it does
    } catch (e) {
      setPayError(e instanceof ApiError ? e.message : "Could not open the payment page. Please try again.");
      setPaying(false);
      if (e instanceof ApiError && (e.code === "payment_too_late" || e.code === "payment_not_needed")) void refresh();   // the order has moved on: show it
    }
  }

  if (!secret) return <main><TopBar /><div className="card center"><h1>Order not available</h1><p>This order can only be opened in the browser where it was started.</p><Link className="button" to="/">Start a new order</Link></div></main>;
  if (error) return <main><TopBar /><div className="card center"><h1>Order not available</h1><p role="alert" className="error">{error.message}</p><Link className="button" to="/">Start a new order</Link></div></main>;
  if (!order) {
    return (
      <main aria-busy={failedPolls === 0}>
        <TopBar />
        {failedPolls > 0 ? <p className="note" role="alert">Could not reach AutoPrint. Check your connection; this page keeps trying by itself.</p> : <p className="sr-only">Loading…</p>}
        <div className="skeleton ticket-shape" /><div className="skeleton job-shape" />
      </main>
    );
  }

  const live = !FINAL.has(order.status);
  // Declined, cancelled or run out of time: there is nothing to collect, so no code to say and nothing to pay.
  // A print the shop could not make keeps its code (the customer is sent to the counter) but asks for no money.
  const calledOff = order.jobs.length > 0 && order.jobs.every((j) => TONE[j.status] === "off");
  const nothingToPay = calledOff || (order.jobs.length > 0 && order.jobs.every((j) => TONE[j.status] === "off" || j.status === "failed"));

  // Online payment (payment_mode "finflow"). For every other order `paid` stays null and the page is what it always was.
  const online = order.payment_mode === "finflow";
  const paid = online ? order.payment_status : null;
  const unpaid = paid === "pending" || paid === "failed";
  const open = order.status === "submitted";
  const amount = order.amount_paise != null ? rupees(order.amount_paise) : null;
  const minutesLeft = payBy ? Math.ceil((new Date(payBy).getTime() - now) / 60_000) : 0;
  // The rail. `direct`: the customer pays the shop's own UPI ID and says so ("I have paid", which proves nothing);
  // the shopkeeper looks at his own UPI app and approves or rejects. Any other rail behaves as it always did.
  const direct = online && order.payment_rail === "upi_direct";
  const claimed = direct && order.payment_claimed;
  const checking = claimed && paid === "pending" && open;
  const payButton = <button className="primary big" onClick={pay} disabled={paying}>{paying ? <><i className="spinner" />Opening the payment page…</> : amount ? `Pay ${amount}${direct ? " by UPI" : ""}` : direct ? "Pay by UPI" : "Pay"}</button>;
  let payBox: ReactNode = null;
  if (checking) {
    payBox = <><p role="status" className="waiting">The shop is checking your payment.</p><p className="meta">The shop approves your print once it sees the money.</p></>;
  } else if (claimed && paid === "pending") {
    payBox = null;                              // said paid, and the order is over without an answer about the money yet: the lines below say the rest
  } else if (claimed && paid === "failed" && !open) {
    // the shop rejected, nobody answered in time, or the customer cancelled after saying paid
    payBox = <p>{order.status === "cancelled" ? "" : "The shop did not confirm your payment. "}If you paid, show the payment at the counter and the shop will return it.</p>;
  } else if (paid === "pending" && returned && !direct) {
    payBox = confirming
      ? <p role="status" className="waiting"><i className="spinner dark" />Confirming your payment. Do not pay again.</p>
      : <><p role="status">Not confirmed yet. If money left your account it will be confirmed or returned automatically.</p>{open && payButton}</>;
  } else if (paid === "pending" && open) {
    payBox = <>
      {amount && <p className="pay"><strong>{amount}</strong> · pay online</p>}
      {payButton}
      <p className="meta">{minutesLeft > 0 ? `Pay within ${minutesLeft} min. ` : ""}{direct ? "After paying, press “I have paid” so the shop sees your request." : "The shop sees your request once it is paid."}</p>
    </>;
  } else if (paid === "failed") {
    payBox = open
      ? <><p role="alert" className="error">Payment did not go through. Try again.</p>{payButton}</>
      : order.status === "cancelled" ? null     // the customer cancelled before paying: nothing ran out
      : <p>Payment was not completed in time. Start a new order.{direct ? " If you did pay, show the payment at the counter." : ""}</p>;
  }
  const refundAmount = order.refund_paise > 0 ? rupees(order.refund_paise) : "Your payment";
  // On the direct rail a refund that is "failed" is not a fault: it means the shop hands the money back itself.
  const owed = direct && order.refund_status === "failed";
  const refundNote = (j: Order["jobs"][number]) => (!online || !j.refund_status ? null
    : direct && j.refund_status === "failed" ? `Collect ${j.amount_paise != null ? rupees(j.amount_paise) : "your money"} back at the counter`
    : REFUND_NOTE[j.refund_status]);
  return (
    <main>
      <TopBar />
      <header className={`ticket${allDone ? " done" : ""}`}>
        <p className="eyebrow">{order.shop_name}</p>
        <h1>Order <span className="code">{order.short_code}</span></h1>
        {!calledOff && (!unpaid || checking) && <p className="ticket-hint">Say this code at the counter</p>}
      </header>
      {/* one missed answer is a blip; two in a row is worth saying (the last good view stays either way) */}
      {failedPolls >= 2 && <p className="note" role="status">Updates are delayed. Check your connection; this page keeps trying by itself.</p>}
      {order.jobs.length === 0 && <p className="note">This order has not been sent to the shop yet.</p>}
      {payBox && <section className="card paybox">{payBox}{payError && <p role="alert" className="error">{payError}</p>}</section>}
      <ul className="jobs">
        {order.jobs.map((j) => <Job key={j.job_id} status={j.status} message={j.customer_message} name={j.document_name} refund={refundNote(j)} />)}
      </ul>
      <div className="order-foot">
        {!online && amount && !nothingToPay && <p className="pay"><strong>{amount}</strong> · pay at the counter</p>}
        {paid === "paid" && <p className="paid"><span className="tick"><Icon.check size={13} /></span>{direct ? "Paid by UPI" : "Paid online"}{amount ? ` · ${amount}` : ""}</p>}
        {online && order.refund_status === "pending" && <p role="status">{refundAmount} is being refunded to you.</p>}
        {online && order.refund_status === "refunded" && <p role="status">{refundAmount} was refunded.</p>}
        {owed && <p role="status" className="owed">{order.refund_paise > 0 ? `The shop owes you ${rupees(order.refund_paise)} back.` : "The shop owes you money back."} Collect it at the counter.</p>}
        {online && !owed && order.refund_status === "failed" && <p role="alert" className="error">The refund could not be completed automatically. Please ask at the counter.</p>}
        {order.status === "submitted" && order.approval_expires_at && order.jobs.some((j) => j.status === "awaiting_approval") && <p className="meta">The shop has until {new Date(order.approval_expires_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} to approve this.</p>}
        {live && <p className="meta live"><i className="dot" />This page updates by itself. You can keep it open.</p>}
        {order.can_cancel && <button className="link danger" onClick={cancel} disabled={cancelling}>{cancelling ? "Cancelling…" : "Cancel this print"}</button>}
        {cancelError && <p role="alert" className="error">{cancelError}</p>}
        {!live && <Link className="button" to="/">Print another file</Link>}
      </div>
    </main>
  );
}
