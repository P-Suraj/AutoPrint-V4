"""Optional "Pay ₹X" UPI link to the shop's own UPI ID (decision H-33).

Paying this way is optional and untracked: the job never waits for it, AutoPrint never sees the payment, and paying at
the counter stays the default. WhatsApp only makes http(s) links tappable, so the customer gets a link to a page on our
own site (`/pay/<order id>`, apps/web/src/pages/PayPage.tsx). That page reads `GET /v1/pay/<order id>` each time, so a
shop that switches the link off, or a closed order, shows no UPI button; its button opens the UPI app with `upi_uri`,
and when no app opens (iPhone, in-app browsers) it offers the UPI ID to copy and a QR of the same link. The order id is
a random UUID known only to the customer and the shop.
"""
from __future__ import annotations

import re
from urllib.parse import quote


# name@bank: the same rule as the CHECK on ap.shops.upi_id (0024), lower case after the API trims and lowers it
UPI_ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]{1,255}@[a-z][a-z0-9]{1,63}")


def pay_uri(upi_id: str, payee: str, paise: int, pickup_code: str) -> str:
    """upi://pay link with payee, amount and a note the shopkeeper sees in their UPI app ("AutoPrint PGSW")."""
    return (f"upi://pay?pa={quote(upi_id, safe='@._-')}&pn={quote(payee[:50], safe='')}"
            f"&am={paise // 100}.{paise % 100:02d}&cu=INR&tn={quote('AutoPrint ' + pickup_code, safe='')}")


def pay_link(base_url: str, order_id: str) -> str:
    return f"{base_url.rstrip('/')}/pay/{order_id}"
