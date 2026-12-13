// The optional "Pay ₹X" page (H-33). Since H-34 an Android phone usually skips it: the WhatsApp link
// (/v1/pay/<id>/open) opens the UPI app directly and lands here only when no app takes it; iPhones always land here. The button opens their UPI app with the
// shop's UPI ID, the price and the pickup code as the note. When no app opens (iPhone, the browser inside WhatsApp),
// the same payment is offered as a UPI ID to copy and a QR code to scan from the UPI app's gallery. Paying here is
// optional and AutoPrint records nothing: the shopkeeper sees the money in their own UPI app.
import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import QRCode from "qrcode";
import { ApiError, api, type Schemas } from "../api";
import { rupees } from "../estimate";
import { TopBar } from "../ui";

export default function PayPage() {
  const { orderId = "" } = useParams();
  const [info, setInfo] = useState<Schemas["PayInfo"] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [qr, setQr] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let alive = true;
    api.payInfo(orderId).then((i) => alive && setInfo(i)).catch((e) => {
      if (!alive) return;
      setError(e instanceof ApiError && e.code === "order_not_found" ? "This link is not valid. Check the link in your WhatsApp chat." : e instanceof ApiError ? e.message : "Could not load this page.");
    });
    return () => { alive = false; };
  }, [orderId]);

  useEffect(() => {
    if (!info?.upi_uri) return;
    let alive = true;
    QRCode.toDataURL(info.upi_uri, { width: 480, margin: 1, errorCorrectionLevel: "M" }).then((u) => alive && setQr(u)).catch(() => alive && setQr(""));
    return () => { alive = false; };
  }, [info?.upi_uri]);

  async function copy(text: string) {
    try { await navigator.clipboard.writeText(text); setCopied(true); window.setTimeout(() => setCopied(false), 2000); }
    catch { setCopied(false); }   // the UPI ID stays on screen to select by hand
  }

  if (error) return <main><TopBar /><div className="card center"><h1>AutoPrint</h1><p role="alert" className="error">{error}</p></div></main>;
  if (!info) return <main aria-busy="true"><TopBar /><div className="skeleton ticket-shape" /><p className="sr-only">Loading…</p></main>;

  const ticket = (
    <header className="ticket">
      <p className="eyebrow">{info.shop_name}</p>
      <h1>Pickup code <span className="code">{info.pickup_code}</span></h1>
    </header>
  );
  if (!info.open) return <main><TopBar />{ticket}<div className="card center"><h2>This order is closed.</h2></div></main>;
  if (!info.upi_uri || !info.upi_id || info.total_paise == null) {
    return <main><TopBar />{ticket}<div className="card center"><h2>Pay at the counter</h2><p>Show code <strong className="code">{info.pickup_code}</strong> at {info.shop_name}.</p></div></main>;
  }

  const amount = rupees(info.total_paise);
  return (
    <main>
      <TopBar />
      {ticket}
      <section className="card pay-card rise">
        <h2>Pay {amount} to {info.shop_name}</h2>
        <a className="button primary pay-button" href={info.upi_uri}>Pay {amount} with a UPI app</a>
        <p className="meta">Paying now is optional. You can also pay at the counter. Show code <strong className="code">{info.pickup_code}</strong> when you collect.</p>
      </section>

      <section className="card pay-card rise" aria-labelledby="pay-other">
        <h2 id="pay-other">If no UPI app opens</h2>
        <div className="pay-id">
          <span className="meta">Pay to this UPI ID</span>
          <strong className="pay-upi">{info.upi_id}</strong>
          <button type="button" onClick={() => void copy(info.upi_id!)}>{copied ? "Copied" : "Copy UPI ID"}</button>
          <span className="meta">Amount <strong>{amount}</strong> · note <strong>AutoPrint {info.pickup_code}</strong></span>
        </div>
        {qr ? (
          <figure className="pay-qr">
            <img src={qr} alt={`UPI QR code to pay ${amount} to ${info.shop_name}`} width={240} height={240} />
            <figcaption className="meta">Or take a screenshot of this QR code and open it from your UPI app's scanner (choose the photo from your gallery). The amount and note are filled in.</figcaption>
          </figure>
        ) : qr === null ? <div className="skeleton pay-qr-shape" /> : null}
        <p className="meta">The money goes straight to the shop. AutoPrint does not see or keep your payment.</p>
      </section>
    </main>
  );
}
