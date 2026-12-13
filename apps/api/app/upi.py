"""Optional "Pay ₹X" UPI link to the shop's own UPI ID (decision H-33).

Paying this way is optional and untracked: the job never waits for it, AutoPrint never sees the payment, and paying at
the counter stays the default. WhatsApp only makes http(s) links tappable, so the customer gets a link to our own API
(`/v1/pay/<order id>/open`, H-34). On Android that answers with a redirect straight into the UPI app chooser (an
`intent://` link), so one tap in WhatsApp opens GPay/PhonePe/Paytm with the amount and note filled in. Everywhere else
(iPhone, computers, a shop that switched the link off, a closed order), and on Android when no UPI app can take it, the
customer lands on the page `/pay/<order id>` (apps/web/src/pages/PayPage.tsx): it reads `GET /v1/pay/<order id>` each
time, its button opens the UPI app with `upi_uri`, and it offers the UPI ID to copy and a QR of the same link. The order
id is a random UUID known only to the customer and the shop.
"""
from __future__ import annotations

import re
from typing import Optional
from urllib.parse import parse_qs, quote


# name@bank: the same rule as the CHECK on ap.shops.upi_id (0024), lower case after the API trims and lowers it
UPI_ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]{1,255}@[a-z][a-z0-9]{1,63}")


# merchant category code from a business QR's "mc" parameter: 4 digits (the same rule as ap.shops.upi_mc, 0026)
MC_RE = re.compile(r"[0-9]{4}")


def pay_uri(upi_id: str, payee: str, paise: int, pickup_code: str, mc: Optional[str] = None,
            ref: Optional[str] = None) -> str:
    """upi://pay link with payee, amount and a note the shopkeeper sees in their UPI app ("AutoPrint PGSW"). With the
    shop's merchant code (from its business QR, H-35) it also carries mc and a transaction reference tr, as a merchant
    payment: UPI apps block or warn on link payments to personal UPI IDs, not to merchant ones."""
    uri = (f"upi://pay?pa={quote(upi_id, safe='@._-')}&pn={quote(payee[:50], safe='')}"
           f"&am={paise // 100}.{paise % 100:02d}&cu=INR&tn={quote('AutoPrint ' + pickup_code, safe='')}")
    if mc:
        uri += f"&mc={mc}&tr={quote(ref or ('AP' + pickup_code), safe='')}"
    return uri


def parse_upi_qr(text: str) -> Optional[tuple[str, Optional[str]]]:
    """(UPI ID, merchant code or None) from the text of a UPI QR ("upi://pay?pa=shop@ybl&pn=..&mc=5411.."), or None
    when the text is not a UPI QR with a valid pa. A malformed mc is dropped (the ID alone still works)."""
    t = (text or "").strip()
    if not t.lower().startswith("upi://pay?"):
        return None
    q = parse_qs(t.split("?", 1)[1], keep_blank_values=False)
    pa = (q.get("pa") or [""])[0].strip().lower()
    if not UPI_ID_RE.fullmatch(pa):
        return None
    mc = (q.get("mc") or [""])[0].strip()
    return pa, (mc if MC_RE.fullmatch(mc) and mc != "0000" else None)


def pay_page(base_url: str, order_id: str) -> str:
    """The web page with the Pay button, the UPI ID to copy and the QR (the fallback, and the iPhone route)."""
    return f"{base_url.rstrip('/')}/pay/{quote(order_id, safe='-')}"


def pay_link(base_url: str, order_id: str) -> str:
    """The link the WhatsApp reply carries: one tap opens the UPI app on Android, the pay page elsewhere (H-34)."""
    return f"{base_url.rstrip('/')}/v1/pay/{order_id}/open"


def android_intent(upi_uri: str, fallback_url: str) -> str:
    """The same upi://pay link as an Android intent:// URL. Chrome (and browsers built on it) hands it to the UPI app
    chooser; when no installed app can take it, the browser opens `fallback_url` instead of an error page."""
    assert upi_uri.startswith("upi://")
    return (f"intent://{upi_uri[len('upi://'):]}#Intent;scheme=upi;"
            f"S.browser_fallback_url={quote(fallback_url, safe='')};end")


def opens_upi_app_directly(user_agent: str) -> bool:
    """An Android phone's browser, not WhatsApp's own link-preview fetcher (whose user agent starts "WhatsApp/")."""
    ua = user_agent or ""
    return "Android" in ua and not ua.startswith("WhatsApp")


def is_link_preview(user_agent: str) -> bool:
    """A program fetching the link to draw a preview (WhatsApp, Facebook, a crawler), not a person tapping it."""
    ua = (user_agent or "").strip().lower()
    return not ua or ua.startswith("whatsapp") or any(w in ua for w in ("facebookexternalhit", "bot", "crawler", "spider", "preview"))
