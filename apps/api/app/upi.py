"""Optional "Pay ₹X" UPI link to the shop's own UPI ID (decision H-33).

Paying this way is optional and untracked: the job never waits for it, AutoPrint never sees the payment, and paying at
the counter stays the default. WhatsApp only makes http(s) links tappable, so the customer gets a link to a small page
on our own site (`/v1/pay/<order id>`), and that page's button opens their UPI app with `upi://pay?...`. The page has
no script (the site's Content-Security-Policy allows none inline) and looks the order up each time, so a shop that
switches the link off, or a closed order, shows no button. The order id is a random UUID known only to the customer
and the shop.
"""
from __future__ import annotations

import html
import re
from typing import Optional
from urllib.parse import quote

from app.pricing import format_rupees

# name@bank: the same rule as the CHECK on ap.shops.upi_id (0024), lower case after the API trims and lowers it
UPI_ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]{1,255}@[a-z][a-z0-9]{1,63}")


def pay_uri(upi_id: str, payee: str, paise: int, pickup_code: str) -> str:
    """upi://pay link with payee, amount and a note the shopkeeper sees in their UPI app ("AutoPrint PGSW")."""
    return (f"upi://pay?pa={quote(upi_id, safe='@._-')}&pn={quote(payee[:50], safe='')}"
            f"&am={paise // 100}.{paise % 100:02d}&cu=INR&tn={quote('AutoPrint ' + pickup_code, safe='')}")


def pay_link(base_url: str, order_id: str) -> str:
    return f"{base_url.rstrip('/')}/v1/pay/{order_id}"


_STYLE = ("body{margin:0;font:16px/1.5 system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;background:#f6f5f2;color:#1d1d1b}"
          "main{max-width:420px;margin:0 auto;padding:48px 24px}"
          "h1{font-size:22px;line-height:1.3;margin:0 0 8px}"
          ".code{font-size:15px;color:#55554f;margin:0 0 28px}"
          ".code b{color:#1d1d1b;letter-spacing:.08em}"
          "a.pay{display:block;text-align:center;background:#1d1d1b;color:#fff;text-decoration:none;font-weight:600;"
          "padding:16px;border-radius:12px;transition:opacity .2s ease}"
          "a.pay:active{opacity:.8}"
          "p.note{font-size:14px;color:#55554f;margin:20px 0 0}"
          ".upi{font-size:13px;color:#77776f;word-break:break-all}")


def _page(title: str, body: str) -> str:
    return ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<meta name=\"robots\" content=\"noindex\">"
            f"<title>{html.escape(title)}</title><style>{_STYLE}</style></head><body><main>{body}</main></body></html>")


def pay_page(info: Optional[dict]) -> tuple[int, str]:
    """(HTTP status, HTML) for the result of ap.order_pay_info, or None for an unknown order."""
    if info is None:
        return 404, _page("AutoPrint", "<h1>This link is not valid.</h1>"
                          "<p class=\"note\">Check the link in your WhatsApp chat.</p>")
    shop = html.escape(info["shop_name"])
    code = html.escape(info["pickup_code"])
    if not info.get("open"):
        return 200, _page("AutoPrint", f"<h1>This order is closed.</h1><p class=\"code\">Code <b>{code}</b> · {shop}</p>")
    total = info.get("total_paise")
    upi_id = info.get("upi_id")
    if not upi_id or not total:
        return 200, _page("AutoPrint", f"<h1>Pay at the counter</h1><p class=\"code\">Show code <b>{code}</b> at {shop}.</p>")
    amount = html.escape(format_rupees(total))
    uri = html.escape(pay_uri(upi_id, info["shop_name"], total, info["pickup_code"]))
    return 200, _page(f"Pay {format_rupees(total)}",
                      f"<h1>Pay {amount} to {shop}</h1>"
                      f"<p class=\"code\">Pickup code <b>{code}</b></p>"
                      f"<a class=\"pay\" href=\"{uri}\">Pay {amount} with a UPI app</a>"
                      "<p class=\"note\">Paying now is optional. You can also pay at the counter. "
                      f"Show code <b>{code}</b> when you collect.</p>"
                      f"<p class=\"note upi\">The money goes straight to the shop's UPI ID {html.escape(upi_id)}. "
                      "AutoPrint does not see or keep your payment.</p>")
