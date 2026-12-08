"""Razorpay Payment Links behind the payment interface of app/finflow.py (H-35, H-36). TEST MODE ONLY for now.

What this does: opens a Payment Link for a sent order (amount = the shop's price + the online-payment fee, H-36),
cancels one, and sends refunds. Razorpay's word reaches us only by its signed webhook (`parse_webhook`), never by
the customer's browser coming back (P-4). Ids and amounts are all that is kept: never a card, UPI or bank detail.

Facts used and how sure they are: docs/RAZORPAY_TEST_MODE.md. Two endpoints are NOT confirmed from Razorpay's docs
(fetching a link, cancelling a link); both are only used as best effort and nothing depends on them succeeding.

ROUTE: Razorpay Route is not enabled on the account (H-35). When it is, the shop's share is transferred on hold
from the captured payment (POST /v1/payments/{id}/transfers with on_hold), released when the job prints, and
reversed before a refund. The places are marked "ROUTE:" below. Until then all money stays in AutoPrint's
Razorpay account, which is acceptable for TEST MODE only (docs/PREPAID_PRINTS_DESIGN.md section 7).

Never logs a key, a secret, a body, a link address or a phone number.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Optional

import httpx

from app.finflow import FinFlowError, Intent, Merchant, Refund

log = logging.getLogger("autoprint.razorpay")

API = "https://api.razorpay.com"
MERCHANT = "razorpay"          # ap.shops.finflow_merchant_id of a shop paid into AutoPrint's account. ROUTE: acc_...
FEE_BPS_DEFAULT = 236          # Razorpay's 2% platform fee + 18% GST on it = 2.36% (razorpay.com/pricing, 4 Dec 2026)
LINK_STATUS = {"created": "created", "partially_paid": "created", "paid": "captured", "expired": "expired",
               "cancelled": "voided"}


# ---------------------------------------------------------------- the fee (H-36: added to the customer's price)
def with_fee(base_paise: int, fee_bps: int) -> int:
    """What the customer pays so that, after Razorpay takes fee_bps of it, the shop's price is left. Whole paise,
    rounded up: 2400 at 2.36% -> 2459. The first rupee minimum of Razorpay is the caller's to check."""
    if base_paise <= 0:
        return 0
    if not 0 <= fee_bps < 10_000:
        raise ValueError("fee_bps")
    return -(-base_paise * 10_000 // (10_000 - fee_bps))


def fee_of(base_paise: int, fee_bps: int) -> int:
    return with_fee(base_paise, fee_bps) - base_paise


def refund_share(base_refund: int, base_total: int, paid_total: int, already_refunded: int) -> int:
    """The part of a payment to send back for `base_refund` of the shop's price. A whole order (or the last file of
    it) gets everything that is left, fee included; one file of several gets its share of the fee, rounded down,
    so the shares never add up to more than was paid."""
    left = max(0, paid_total - already_refunded)
    if base_total <= 0 or base_refund >= base_total:
        return left
    return min(left, base_refund * paid_total // base_total)


# ---------------------------------------------------------------- webhooks
def valid_signature(secret: str, raw_body: bytes, header: Optional[str]) -> bool:
    """X-Razorpay-Signature: HMAC-SHA256 of the raw body with the webhook secret, hex. Constant-time compare."""
    if not secret or not header:
        return False
    mine = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(mine.encode(), header.strip().lower().encode("utf-8", "replace"))


@dataclass(frozen=True)
class Event:
    """One understood Razorpay webhook. kind: paid, failed, refund_ok, refund_failed (anything else is not used)."""
    kind: str
    link_id: Optional[str] = None
    payment_id: Optional[str] = None
    amount_paise: Optional[int] = None
    currency: Optional[str] = None
    order_id: Optional[str] = None
    quote_id: Optional[str] = None
    base_paise: Optional[int] = None
    merchant: Optional[str] = None
    refund_id: Optional[str] = None
    our_refund_id: Optional[str] = None


_ID = re.compile(r"[A-Za-z0-9_]{1,100}")


def _id(v: Any) -> Optional[str]:
    return v if isinstance(v, str) and _ID.fullmatch(v) else None


def _int(v: Any) -> Optional[int]:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def parse_webhook(body: dict) -> Optional[Event]:
    """Reads the fields we use from a verified webhook body; None for an event we do not act on or cannot read."""
    event = body.get("event")
    payload = body.get("payload") if isinstance(body.get("payload"), dict) else {}

    def entity(name: str) -> dict:
        e = (payload.get(name) or {}).get("entity") if isinstance(payload.get(name), dict) else None
        return e if isinstance(e, dict) else {}

    if event in ("payment_link.paid", "payment_link.expired", "payment_link.cancelled"):
        link, pay = entity("payment_link"), entity("payment")
        notes = link.get("notes") if isinstance(link.get("notes"), dict) else {}
        link_id = _id(link.get("id"))
        if not link_id:
            return None
        if event != "payment_link.paid":
            return Event("failed", link_id=link_id)
        if pay.get("status") != "captured":
            return None
        return Event("paid", link_id=link_id, payment_id=_id(pay.get("id")), amount_paise=_int(pay.get("amount")),
                     currency=pay.get("currency") if isinstance(pay.get("currency"), str) else None,
                     order_id=notes.get("ap_order"), quote_id=notes.get("ap_quote"),
                     base_paise=_int(int(notes["ap_base"])) if str(notes.get("ap_base", "")).isdigit() else None,
                     merchant=notes.get("ap_merchant"))
    if event in ("refund.processed", "refund.failed"):
        r = entity("refund")
        notes = r.get("notes") if isinstance(r.get("notes"), dict) else {}
        ours = notes.get("ap_refund") or r.get("receipt")
        try:
            ours = str(uuid.UUID(str(ours))) if ours else None
        except ValueError:
            ours = None
        return Event("refund_ok" if event == "refund.processed" else "refund_failed", refund_id=_id(r.get("id")),
                     payment_id=_id(r.get("payment_id")), our_refund_id=ours)
    return None


# ---------------------------------------------------------------- the customer's number at rest (H-37)
class ContactBox:
    """AES-GCM for the one thing we keep about a prepaid WhatsApp customer: their number, until the order ends.
    The key comes from the API's settings (never the database); a row stolen from the database is useless alone."""

    def __init__(self, secret: str):
        if not secret:
            raise ValueError("a contact key is needed")
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        self._aes = AESGCM(hashlib.sha256(f"autoprint-contact|{secret}".encode()).digest())

    def seal(self, number: str, order_id: str) -> str:
        nonce = os.urandom(12)
        return base64.urlsafe_b64encode(nonce + self._aes.encrypt(nonce, number.encode(), order_id.encode())).decode()

    def open(self, sealed: str, order_id: str) -> Optional[str]:
        try:
            raw = base64.urlsafe_b64decode(sealed.encode())
            return self._aes.decrypt(raw[:12], raw[12:], order_id.encode()).decode()
        except Exception:
            return None


# ---------------------------------------------------------------- the client
class RazorpayFinFlow:
    """The FinFlow interface (app/finflow.py) on Razorpay Payment Links and Refunds.

    `lookup(link_id)` (given by the API) returns (payment_id, amount_paid, base_paise) for a paid link from
    ap.razorpay_payments, so a refund goes to the payment that paid the link; what was already refunded is read from
    Razorpay itself (GET /v1/payments/{id}, amount_refunded), and Razorpay refuses a refund above what is left."""

    def __init__(self, key_id: str, key_secret: str, *, fee_bps: int = FEE_BPS_DEFAULT, callback_base: str = "",
                 lookup: Optional[Callable[[str], Optional[tuple[str, int, int]]]] = None,
                 transport: Optional[httpx.BaseTransport] = None, timeout: float = 15.0):
        if not key_id.startswith("rzp_test_"):
            # H-35: test mode only. A live key is refused here, so it can never be used by accident.
            raise ValueError("only Razorpay TEST keys (rzp_test_...) are accepted in this build")
        if not key_secret:
            raise ValueError("RAZORPAY_KEY_SECRET is missing")
        self.fee_bps = fee_bps
        self.callback_base = callback_base.rstrip("/")
        self.lookup = lookup
        self.environment = "sandbox"
        self._http = httpx.Client(base_url=API, auth=(key_id, key_secret), transport=transport,
                                  timeout=httpx.Timeout(timeout, connect=5.0), follow_redirects=False)

    # -- plumbing
    def _call(self, method: str, path: str, body: Optional[dict] = None, headers: Optional[dict] = None) -> dict:
        try:
            r = self._http.request(method, path, json=body, headers=headers)
        except httpx.HTTPError as exc:
            raise FinFlowError(f"razorpay unreachable: {type(exc).__name__}") from None
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 300:
            err = data.get("error") if isinstance(data, dict) else None
            desc = str((err or {}).get("description", ""))[:200] if isinstance(err, dict) else ""
            code = "duplicate" if "already attempted" in desc.lower() else "refused"
            log.warning("razorpay %s %s answered %s (%s)", method, re.sub(r"/[A-Za-z0-9_]{10,}", "/<id>", path), r.status_code, code)
            raise FinFlowError(f"razorpay refused ({r.status_code})", code)
        return data if isinstance(data, dict) else {}

    def _intent(self, link: dict, quote_id: Optional[str] = None) -> Intent:
        notes = link.get("notes") if isinstance(link.get("notes"), dict) else {}
        base = notes.get("ap_base")
        return Intent(id=str(link.get("id")), status=LINK_STATUS.get(str(link.get("status")), "created"),
                      checkout_url=link.get("short_url"), order_id=notes.get("ap_order"),
                      quote_id=notes.get("ap_quote") or quote_id,
                      amount_paise=int(base) if str(base or "").isdigit() else None, currency=link.get("currency"),
                      merchant_id=notes.get("ap_merchant"), environment=self.environment, rail="verified")

    # -- the interface
    def upsert_merchant(self, **_: Any) -> Merchant:
        # ROUTE: a shop becomes a Route linked account (POST /v2/accounts) here. Not enabled yet.
        raise FinFlowError("shops are linked by the founder tool (ap_remote.py payments), not here")

    def create_intent(self, *, idempotency_key: str, order_id: str, quote_id: str, quote_hash: str, merchant_id: str,
                      amount_paise: int, expires_at: datetime, return_url: str, label: Optional[str] = None,
                      shop_name: str = "the shop") -> Intent:
        gross = with_fee(amount_paise, self.fee_bps)
        if gross < 100:
            raise FinFlowError("below Razorpay's minimum of 1 rupee", "too_small")
        # reference_id: unique per link, at most 40 characters; the same attempt always gives the same one, so a
        # lost answer cannot make a second link (Razorpay refuses the reuse, and then we read the first one back)
        reference = uuid.UUID(idempotency_key).hex[:32]
        code = (label or "")[:12]
        body = {
            "amount": gross, "currency": "INR", "accept_partial": False,
            "expire_by": int(max(expires_at.timestamp(), datetime.now(timezone.utc).timestamp() + 16 * 60)),
            "reference_id": reference,
            "description": f"AutoPrint {code} at {shop_name}"[:2048],
            "notify": {"sms": False, "email": False}, "reminder_enable": False,
            "notes": {"ap_order": order_id, "ap_quote": quote_id, "ap_base": str(amount_paise), "ap_merchant": merchant_id,
                      "ap_code": code},
            "callback_url": return_url, "callback_method": "get",
        }
        try:
            return self._intent(self._call("POST", "/v1/payment_links", body), quote_id)
        except FinFlowError as exc:
            if exc.code != "duplicate":
                raise
        # NOT CONFIRMED from Razorpay's docs: listing links by reference_id. Best effort only.
        found = self._call("GET", f"/v1/payment_links?reference_id={reference}")
        links = found.get("payment_links") or found.get("items") or []
        if links and isinstance(links[0], dict):
            return self._intent(links[0], quote_id)
        raise FinFlowError("razorpay link exists but could not be read back")

    def get_intent(self, intent_id: str) -> Intent:
        # NOT CONFIRMED from Razorpay's docs (fetch page not read). Used only by "refresh" as a fallback.
        if not _ID.fullmatch(intent_id or ""):
            raise FinFlowError("bad link id")
        return self._intent(self._call("GET", f"/v1/payment_links/{intent_id}"))

    def void_intent(self, intent_id: str) -> None:
        # NOT CONFIRMED from Razorpay's docs (cancel page answered 404). Best effort: money that still arrives for a
        # cancelled order is refunded whole by the database's rule (late_payment).
        if _ID.fullmatch(intent_id or ""):
            self._call("POST", f"/v1/payment_links/{intent_id}/cancel")

    def confirm_intent(self, intent_id: str) -> None:
        return None                                    # Razorpay confirms by itself; nothing to tell it

    def create_refund(self, *, idempotency_key: str, payment_id: str, cancellation_id: str, amount_paise: int,
                      reason: str) -> Refund:
        """payment_id is our external_ref (the plink_ id). ROUTE: reverse the held transfer first, here."""
        found = self.lookup(payment_id) if self.lookup else None
        if not found:
            raise FinFlowError("no captured Razorpay payment recorded for this link")
        pay_id, paid, base = found
        try:
            refunded = _int(self._call("GET", f"/v1/payments/{pay_id}").get("amount_refunded")) or 0
        except FinFlowError:
            refunded = 0                               # Razorpay still refuses more than is left
        amount = refund_share(amount_paise, base, paid, refunded)
        if amount <= 0:
            raise FinFlowError("nothing left to refund on this payment")
        key = re.sub(r"[^A-Za-z0-9_-]", "", idempotency_key)[:64]
        data = self._call("POST", f"/v1/payments/{pay_id}/refund",
                          {"amount": amount, "speed": "normal", "receipt": cancellation_id[:40],
                           "notes": {"ap_refund": cancellation_id, "ap_reason": reason[:60]}},
                          headers={"X-Refund-Idempotency": key})
        rid = _id(data.get("id"))
        if not rid:
            raise FinFlowError("razorpay gave no refund id")
        # Razorpay may answer "processed" at once (common in test mode); otherwise its refund webhook tells us later
        return Refund(id=rid, status="processed" if data.get("status") == "processed" else
                      "failed" if data.get("status") == "failed" else "accepted")

    def close(self) -> None:
        self._http.close()


def to_json(o: Any) -> str:
    return json.dumps(o, separators=(",", ":"), sort_keys=True)
