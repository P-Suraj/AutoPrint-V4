"""The payment service (FinFlow) behind a small interface.

AutoPrint holds no money and talks to no payment provider (decisions F-10, P-2). It asks FinFlow to open a payment
for an order, sends the customer to FinFlow's page, and records only what FinFlow itself says: by a signed message
to POST /v1/webhooks/finflow, or by a direct read of the payment. The browser's word is never used (P-4).

Two ways the money can reach the shop (the "rail", which FinFlow decides per shop):
  * upi_direct  the customer pays the shop's own UPI ID and presses "I have paid". FinFlow cannot see that money, so
                it only says "claimed"; the shopkeeper's approval is the confirmation, and AutoPrint then tells
                FinFlow (confirm_intent). A refund is answered "manual": the shopkeeper returns the money himself.
  * verified    FinFlow confirms the money by itself ("captured") and sends refunds itself.

Three backends, chosen by AUTOPRINT_V4_FINFLOW_BACKEND:
  * off   every call raises: the API answers "payments_unavailable". The default.
  * fake  FakeFinFlow, a pretend payment service inside this process, for development and tests. No real money.
  * http  HttpFinFlow, the real client for FinFlow V2 (see its docstring: not yet run against the service).

Rules every implementation must follow:
  * upsert_merchant with the same shop reference changes that shop's entry, never makes a second one
  * create_intent with the same idempotency key returns the same payment, never a second one
  * void_intent is best effort and safe to repeat; confirm_intent is safe to repeat
  * create_refund with the same idempotency key (or the same payment and cancellation id) never refunds twice
  * any failure is a FinFlowError, which never carries a key, a body or an address
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import threading
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Protocol

import httpx

DEAD = ("failed", "voided", "expired")              # a payment in one of these states will never be captured
# A UPI ID as FinFlow accepts it (its SPEC.md section 5.1): name@bank. Checked here too, before anything is sent.
UPI_ID = re.compile(r"[A-Za-z0-9._-]{2,256}@[A-Za-z][A-Za-z0-9]{1,63}")
LABEL = re.compile(r"[A-Za-z0-9]{1,12}")            # the short text FinFlow shows next to a payment (the order code)
ERROR_CODE = re.compile(r"[a-z_]{1,40}")


class FinFlowError(Exception):
    """The payment service could not be reached, refused, or answered something unusable. Never carries secrets.
    `code` is the service's own short name for a refusal (for example "invalid_upi_id"), when it gave one."""

    def __init__(self, message: str, code: Optional[str] = None):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Intent:
    """One payment at the payment service. status: created, claimed (upi_direct: the customer says they paid),
    captured, failed, voided or expired."""
    id: str
    status: str
    checkout_url: Optional[str]
    order_id: Optional[str]
    quote_id: Optional[str]
    amount_paise: Optional[int]
    currency: Optional[str]
    merchant_id: Optional[str]
    environment: Optional[str]
    rail: Optional[str] = None


@dataclass(frozen=True)
class Merchant:
    """A shop as the payment service knows it. id is its name for the shop; rail is how that shop is paid."""
    id: str
    rail: str
    upi_vpa: Optional[str]
    upi_payee_name: Optional[str]


@dataclass(frozen=True)
class Refund:
    """The answer to a refund request. status "accepted": the payment service sends the money back and tells us how
    it went. "manual": it only wrote down that the shop owes this amount; a person returns it. "processed" / "failed":
    the service (Razorpay) already knows the outcome."""
    id: str
    status: str


class FinFlow(Protocol):
    def upsert_merchant(self, *, external_ref: str, display_name: str, upi_vpa: str, upi_payee_name: str) -> Merchant: ...
    def create_intent(self, *, idempotency_key: str, order_id: str, quote_id: str, quote_hash: str, merchant_id: str,
                      amount_paise: int, expires_at: datetime, return_url: str, label: Optional[str] = None,
                      shop_name: str = "") -> Intent: ...
    def get_intent(self, intent_id: str) -> Intent: ...
    def void_intent(self, intent_id: str) -> None: ...
    def confirm_intent(self, intent_id: str) -> None: ...
    def create_refund(self, *, idempotency_key: str, payment_id: str, cancellation_id: str, amount_paise: int,
                      reason: str) -> Refund: ...


# ---------------------------------------------------------------- the signature on FinFlow's messages
def sign(secret: str, raw_body: bytes) -> str:
    """HMAC-SHA256 of the whole body, as lower-case hex: what FinFlow puts in X-FinFlow-Signature."""
    return hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()


def verify_signature(secret: str, raw_body: bytes, header: str) -> bool:
    """True only when the header is the signature of exactly these bytes. Compared in constant time. A "v1=" in
    front is accepted (the first FinFlow's contract file wrote it that way; FinFlow V2 sends the bare hex)."""
    if not secret or not header:
        return False
    given = header.strip().lower().removeprefix("v1=")
    return hmac.compare_digest(sign(secret, raw_body).encode(), given.encode("utf-8", "replace"))


# ---------------------------------------------------------------- off
class OffFinFlow:
    """Online payment is not configured. Nothing is ever sent anywhere."""

    def upsert_merchant(self, **_: Any) -> Merchant:
        raise FinFlowError("online payment is not configured")

    def create_intent(self, **_: Any) -> Intent:
        raise FinFlowError("online payment is not configured")

    def get_intent(self, intent_id: str) -> Intent:
        raise FinFlowError("online payment is not configured")

    def void_intent(self, intent_id: str) -> None:
        raise FinFlowError("online payment is not configured")

    def confirm_intent(self, intent_id: str) -> None:
        raise FinFlowError("online payment is not configured")

    def create_refund(self, **_: Any) -> Refund:
        raise FinFlowError("online payment is not configured")


# ---------------------------------------------------------------- the real client
class HttpFinFlow:
    """FinFlow V2's /internal/v1 routes, written to its contract: F:\\Projects\\finflow-V2\\SPEC.md (section 5.1).

    NOT YET RUN AGAINST THE REAL SERVICE by its author: only request building and answer parsing are tested, with a
    mock transport. The two are to be run together before anything depends on this class.

    Every POST carries an Idempotency-Key made from what the call is about (the payment attempt, the payment being
    closed or confirmed, the refund), so trying again is the same call to FinFlow and never a second one. The one
    PUT (a shop's set-up) carries a new key each time, on purpose: see upsert_merchant. Field names are snake_case.
    A refusal arrives as {"error": {"code", "message"}}: the code is kept on the FinFlowError, the message is not.
    """

    def __init__(self, base_url: str, service_key: str, environment: str, timeout: float = 8.0,
                 transport: Optional[httpx.BaseTransport] = None):
        self._base = base_url.rstrip("/") + "/internal/v1"
        self._http = httpx.Client(timeout=timeout, transport=transport, headers={
            "X-Service-Key": service_key, "X-Service-Environment": environment})

    def _send(self, method: str, path: str, *, body: Optional[dict] = None, idempotency_key: Optional[str] = None) -> dict:
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else {}
        try:
            r = self._http.request(method, self._base + path, json=body, headers=headers)
        except httpx.HTTPError as e:                          # the type only: the message can hold the address
            raise FinFlowError(f"could not reach the payment service ({type(e).__name__})") from None
        try:
            answer = r.json()
        except ValueError:
            answer = None
        if r.status_code >= 400:
            error = answer.get("error") if isinstance(answer, dict) else None
            code = error.get("code") if isinstance(error, dict) else None
            raise FinFlowError(f"the payment service refused the request (HTTP {r.status_code})",
                               code if isinstance(code, str) and ERROR_CODE.fullmatch(code) else None)
        if not isinstance(answer, dict):
            raise FinFlowError("the payment service answered something that is not a JSON object")
        return answer

    @staticmethod
    def _intent(body: dict) -> Intent:
        intent_id, status = body.get("id"), body.get("status")
        if not isinstance(intent_id, str) or not intent_id or not isinstance(status, str):
            raise FinFlowError("the payment service answered without a payment id or status")
        amount = body.get("amount_paise")
        return Intent(id=intent_id, status=status.lower(), checkout_url=body.get("checkout_url") or None,
                      order_id=body.get("external_order_id"), quote_id=body.get("external_quote_id"),
                      amount_paise=amount if isinstance(amount, int) and not isinstance(amount, bool) else None,
                      currency=body.get("currency"), merchant_id=body.get("merchant_id"),
                      environment=body.get("environment"), rail=body.get("rail"))

    def upsert_merchant(self, *, external_ref: str, display_name: str, upi_vpa: str, upi_payee_name: str) -> Merchant:
        body = {"display_name": display_name, "upi_vpa": upi_vpa, "upi_payee_name": upi_payee_name}
        # A new key every time. This call replaces what is stored, so sending it twice is harmless by itself. A key
        # made from the shop and the UPI ID would be WRONG: FinFlow answers a key it has seen from its record without
        # doing anything, so changing a UPI ID from A to B and back to A would leave B in use there.
        answer = self._send("PUT", f"/merchants/{external_ref}", body=body, idempotency_key=f"merchant-{uuid.uuid4().hex}")
        merchant_id, rail = answer.get("merchant_id"), answer.get("rail")
        if not isinstance(merchant_id, str) or not merchant_id or not isinstance(rail, str):
            raise FinFlowError("the payment service answered without a merchant id or rail")
        return Merchant(id=merchant_id, rail=rail, upi_vpa=answer.get("upi_vpa"), upi_payee_name=answer.get("upi_payee_name"))

    def create_intent(self, *, idempotency_key: str, order_id: str, quote_id: str, quote_hash: str, merchant_id: str,
                      amount_paise: int, expires_at: datetime, return_url: str, label: Optional[str] = None,
                      shop_name: str = "") -> Intent:
        body = {"external_order_id": order_id, "external_quote_id": quote_id, "quote_hash": quote_hash,
                "merchant_id": merchant_id, "amount_paise": amount_paise, "currency": "INR",
                "expires_at": expires_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"), "return_url": return_url}
        if label and LABEL.fullmatch(label):                  # optional there; one it would refuse is left out
            body["label"] = label
        return self._intent(self._send("POST", "/payment-intents", idempotency_key=idempotency_key, body=body))

    def get_intent(self, intent_id: str) -> Intent:
        return self._intent(self._send("GET", f"/payment-intents/{intent_id}"))

    def void_intent(self, intent_id: str) -> None:
        self._send("POST", f"/payment-intents/{intent_id}/cancel-or-void", idempotency_key=f"void-{intent_id}")

    def confirm_intent(self, intent_id: str) -> None:
        self._send("POST", f"/payment-intents/{intent_id}/confirm", idempotency_key=f"confirm-{intent_id}",
                   body={"confirmed_by": "merchant"})

    def create_refund(self, *, idempotency_key: str, payment_id: str, cancellation_id: str, amount_paise: int,
                      reason: str) -> Refund:
        answer = self._send("POST", "/refunds", idempotency_key=idempotency_key, body={
            "payment_id": payment_id, "external_cancellation_id": cancellation_id, "amount_paise": amount_paise,
            "reason": reason})
        ref = answer.get("id")
        if not isinstance(ref, str) or not ref:
            raise FinFlowError("the payment service answered without a refund id")
        return Refund(id=ref, status="manual" if answer.get("status") == "manual" else "accepted")


# ---------------------------------------------------------------- the pretend payment service
class FakeFinFlow:
    """A pretend payment service inside this process. NO REAL MONEY. Development and tests only; refused in
    production by Settings.validate.

    It behaves the way the real one must: the same idempotency key gives the same payment, a payment is paid on a
    page (this API's /v1/dev-finflow/checkout/... routes), and every change is told to AutoPrint as a signed message
    in FinFlow's own shape. Messages wait in `events` until flush() hands them to `deliver`, which create_app sets
    to the very function that serves POST /v1/webhooks/finflow: a message from here is checked exactly like a real
    one. Everything is kept in memory and is gone when the process stops.

    Both rails. A shop that set itself up with upsert_merchant is on "upi_direct", as in FinFlow V2: its payments
    can be claimed by the customer (claim), are captured only by confirm_intent, and their refunds are "manual" and
    send no message. A payment for any other merchant id is on "verified", as built first: the customer's payment
    captures it (capture) or fails (fail), and refunds are accepted and then reported by message.

    For tests: `down` makes every call fail; `refuse_refunds` holds payment ids whose refund request is refused;
    `refunds_fail` makes accepted refunds end as failed; `hold` keeps messages back until flush() is called.
    """

    def __init__(self, public_base_url: str, webhook_secret: str, environment: str = "sandbox"):
        self.base, self.secret, self.environment = public_base_url.rstrip("/"), webhook_secret, environment
        self.deliver: Optional[Callable[[bytes, str, str], int]] = None
        self.merchants: dict[str, Merchant] = {}             # by the shop reference the caller gave (external_ref)
        self.intents: dict[str, Intent] = {}
        self.refunds: dict[str, dict] = {}                   # by refund id
        self.events: list[tuple[bytes, str, str]] = []       # (raw body, signature, event id), oldest first
        self.down = self.refunds_fail = self.hold = False
        self.refuse_refunds: set[str] = set()
        self._extra: dict[str, dict] = {}                    # per payment: what the Intent does not carry
        self._by_key: dict[str, str] = {}                    # idempotency key -> payment or refund id
        self._lock = threading.RLock()

    def _check_up(self) -> None:
        if self.down:
            raise FinFlowError("the pretend payment service is switched off")

    # -- messages --------------------------------------------------------------
    def event(self, event_type: str, aggregate_id: str, payload: dict, *, event_id: Optional[str] = None,
              occurred_at: Optional[datetime] = None) -> tuple[bytes, dict[str, str]]:
        """One message in FinFlow's shape (its SPEC.md section 8), signed. Returns the body and the headers of its
        delivery."""
        event_id = event_id or "evt_" + uuid.uuid4().hex
        when = (occurred_at or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        raw = json.dumps({"event_id": event_id, "event_type": event_type, "schema_version": 2, "aggregate_id": aggregate_id,
                          "occurred_at": when, "payload": payload}).encode()
        return raw, {"X-FinFlow-Signature": sign(self.secret, raw), "X-FinFlow-Event-Id": event_id,
                     "Content-Type": "application/json"}

    def payment_event(self, intent: Intent, previous: str) -> tuple[bytes, dict[str, str]]:
        return self.event(f"payment.{intent.status}", intent.id, {
            "payment_id": intent.id, "external_order_id": intent.order_id, "external_quote_id": intent.quote_id,
            "quote_hash": self._extra[intent.id]["quote_hash"], "merchant_id": intent.merchant_id,
            "amount_paise": intent.amount_paise, "currency": intent.currency, "rail": intent.rail,
            "previous_status": previous, "new_status": intent.status, "environment": intent.environment})

    def _queue(self, message: tuple[bytes, dict[str, str]]) -> None:
        raw, headers = message
        self.events.append((raw, headers["X-FinFlow-Signature"], headers["X-FinFlow-Event-Id"]))

    def flush(self) -> list[int]:
        """Hands every waiting message to AutoPrint, oldest first. One that is not accepted (anything but 200) stays
        in the queue for the next flush, as a real delivery would be tried again."""
        if self.deliver is None:
            return []
        with self._lock:
            waiting, self.events = self.events, []
        answers, kept = [], []
        for message in waiting:
            try:
                status = self.deliver(*message)
            except Exception:
                status = 503
            answers.append(status)
            if status != 200:
                kept.append(message)
        with self._lock:
            self.events = kept + self.events
        return answers

    # -- the interface ---------------------------------------------------------
    def _now_state(self, intent: Intent) -> Intent:
        if intent.status == "created" and self._extra[intent.id]["expires_at"] <= datetime.now(timezone.utc):
            intent = self.intents[intent.id] = replace(intent, status="expired")
        return intent

    def upsert_merchant(self, *, external_ref: str, display_name: str, upi_vpa: str, upi_payee_name: str) -> Merchant:
        self._check_up()
        if not UPI_ID.fullmatch(upi_vpa):
            raise FinFlowError("the pretend payment service refused the UPI ID", "invalid_upi_id")
        if not 1 <= len(display_name) <= 80 or not 1 <= len(upi_payee_name) <= 60 or not external_ref:
            raise FinFlowError("the pretend payment service refused the request", "invalid_request")
        with self._lock:
            known = self.merchants.get(external_ref)          # the same shop again: its entry is changed, its id stays
            merchant = Merchant(id=known.id if known else "m_" + uuid.uuid4().hex[:16], rail="upi_direct",
                                upi_vpa=upi_vpa.lower(), upi_payee_name=upi_payee_name)
            self.merchants[external_ref] = merchant
            return merchant

    def create_intent(self, *, idempotency_key: str, order_id: str, quote_id: str, quote_hash: str, merchant_id: str,
                      amount_paise: int, expires_at: datetime, return_url: str, label: Optional[str] = None,
                      shop_name: str = "") -> Intent:
        self._check_up()
        if len(quote_hash) != 64 or amount_paise <= 0 or not merchant_id:
            raise FinFlowError("the pretend payment service refused the request")
        with self._lock:
            if idempotency_key in self._by_key:
                return self._now_state(self.intents[self._by_key[idempotency_key]])
            merchant = next((m for m in self.merchants.values() if m.id == merchant_id), None)
            intent_id = "pi_" + uuid.uuid4().hex
            intent = Intent(id=intent_id, status="created", checkout_url=f"{self.base}/v1/dev-finflow/checkout/{intent_id}",
                            order_id=order_id, quote_id=quote_id, amount_paise=amount_paise, currency="INR",
                            merchant_id=merchant_id, environment=self.environment, rail=merchant.rail if merchant else "verified")
            self.intents[intent_id], self._by_key[idempotency_key] = intent, intent_id
            # the shop's UPI ID as it was when the payment was opened: a later change never alters this payment
            self._extra[intent_id] = {"quote_hash": quote_hash, "expires_at": expires_at, "return_url": return_url, "label": label,
                                      "upi_vpa": merchant.upi_vpa if merchant else None,
                                      "upi_payee_name": merchant.upi_payee_name if merchant else None}
            return intent

    def get_intent(self, intent_id: str) -> Intent:
        self._check_up()
        with self._lock:
            if intent_id not in self.intents:
                raise FinFlowError("the pretend payment service does not know this payment")
            return self._now_state(self.intents[intent_id])

    def void_intent(self, intent_id: str) -> None:
        self._check_up()
        self._move(intent_id, "voided", ("created", "claimed"))

    def confirm_intent(self, intent_id: str) -> None:
        """upi_direct only: the shop says the money arrived. A payment already captured stays as it is."""
        self._check_up()
        with self._lock:
            intent = self.intents.get(intent_id)
            if intent is None or intent.rail != "upi_direct":
                raise FinFlowError("the pretend payment service cannot confirm this payment")
            if self._now_state(intent).status == "captured":
                return
            if not self._move(intent_id, "captured", ("created", "claimed")):
                raise FinFlowError("the pretend payment service has closed this payment", "payment_closed")

    def create_refund(self, *, idempotency_key: str, payment_id: str, cancellation_id: str, amount_paise: int,
                      reason: str) -> Refund:
        self._check_up()
        with self._lock:
            if idempotency_key in self._by_key:
                again = self.refunds[self._by_key[idempotency_key]]
                return Refund(again["id"], "manual" if again["status"] == "manual" else "accepted")
            intent = self.intents.get(payment_id)
            if intent is None or intent.status != "captured" or payment_id in self.refuse_refunds or amount_paise <= 0:
                raise FinFlowError("the pretend payment service refused the refund")
            mine = [r for r in self.refunds.values() if r["payment_id"] == payment_id]
            again = next((r for r in mine if r["cancellation_id"] == cancellation_id), None)
            if again is not None:                             # one refund per payment and cancellation id
                return Refund(again["id"], "manual" if again["status"] == "manual" else "accepted")
            if sum(r["amount_paise"] for r in mine) + amount_paise > intent.amount_paise:
                raise FinFlowError("the pretend payment service refused the refund", "refund_exceeds_payment")
            refund_id = "rf_" + uuid.uuid4().hex
            manual = intent.rail == "upi_direct"              # the shop returns the money itself: written down, no message
            status = "manual" if manual else "failed" if self.refunds_fail else "succeeded"
            self.refunds[refund_id] = {"id": refund_id, "payment_id": payment_id, "cancellation_id": cancellation_id,
                                       "amount_paise": amount_paise, "reason": reason, "status": status}
            self._by_key[idempotency_key] = refund_id
            if manual:
                return Refund(refund_id, "manual")
            payload = {"refund_id": refund_id, "payment_intent_id": payment_id, "external_cancellation_id": cancellation_id,
                       "amount_paise": amount_paise, "currency": "INR", "new_status": status, "environment": self.environment}
            if status == "failed":
                payload["failure_reason"] = "pretend_failure"
            self._queue(self.event(f"refund.{status}", refund_id, payload))
            return Refund(refund_id, "accepted")

    # -- what a customer does on the payment page, and what time does ---------------
    def _move(self, intent_id: str, status: str, allowed: tuple[str, ...] = ("created",)) -> bool:
        """A payment in one of the `allowed` states goes to `status` and the message about it is queued. False when it
        was in another state (nothing happens: a payment ends once)."""
        with self._lock:
            intent = self.intents.get(intent_id)
            if intent is None or self._now_state(intent).status not in allowed:
                return False
            previous = self.intents[intent_id].status
            intent = self.intents[intent_id] = replace(self.intents[intent_id], status=status)
            self._queue(self.payment_event(intent, previous))
            return True

    def _on_rail(self, intent_id: str, rail: str) -> bool:
        intent = self.intents.get(intent_id)
        return intent is not None and intent.rail == rail

    def capture(self, intent_id: str) -> bool:
        """verified only: the customer paid and the service saw the money."""
        return self._on_rail(intent_id, "verified") and self._move(intent_id, "captured")

    def fail(self, intent_id: str) -> bool:
        return self._on_rail(intent_id, "verified") and self._move(intent_id, "failed")

    def claim(self, intent_id: str) -> bool:
        """upi_direct only: the customer pressed "I have paid". That is as far as a customer can move a payment."""
        return self._on_rail(intent_id, "upi_direct") and self._move(intent_id, "claimed")

    def expire(self, intent_id: str) -> bool:
        """The time to pay ran out at the payment service."""
        return self._move(intent_id, "expired", ("created", "claimed"))

    def return_url(self, intent_id: str) -> Optional[str]:
        return self._extra.get(intent_id, {}).get("return_url")

    def paying_to(self, intent_id: str) -> Optional[str]:
        """upi_direct: "payee name, UPI ID" as it was when the payment was opened. None on the other rail."""
        extra = self._extra.get(intent_id, {})
        return f"{extra['upi_payee_name']}, {extra['upi_vpa']}" if extra.get("upi_vpa") else None


def make_finflow(settings: Any) -> FinFlow:
    if settings.finflow_backend == "fake":
        return FakeFinFlow(settings.public_base_url, settings.finflow_secret, settings.finflow_environment)
    if settings.finflow_backend == "razorpay":
        from app.razorpay import RazorpayFinFlow
        return RazorpayFinFlow(settings.razorpay_key_id, settings.razorpay_key_secret, fee_bps=settings.razorpay_fee_bps)
    if settings.finflow_backend == "http":
        return HttpFinFlow(settings.finflow_url, settings.finflow_service_key, settings.finflow_environment)
    return OffFinFlow()
