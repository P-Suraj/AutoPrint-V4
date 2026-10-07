"""The payment service (FinFlow) behind a small interface.

AutoPrint holds no money and talks to no payment provider (decisions F-10, P-2). It asks FinFlow to open a payment
for an order, sends the customer to FinFlow's page, and records only what FinFlow itself confirms: by a signed
message to POST /v1/webhooks/finflow, or by a direct read of the payment. The browser's word is never used (P-4).

Three backends, chosen by AUTOPRINT_V4_FINFLOW_BACKEND:
  * off   every call raises: the API answers "payments_unavailable". The default.
  * fake  FakeFinFlow, a pretend payment service inside this process, for development and tests. No real money.
  * http  HttpFinFlow, the real client. Written to the design, never run against FinFlow (see its docstring).

Rules every implementation must follow:
  * create_intent with the same idempotency key returns the same payment, never a second one
  * void_intent is best effort and safe to repeat
  * create_refund with the same idempotency key (or the same payment and cancellation id) never refunds twice
  * any failure is a FinFlowError, which never carries a key, a body or an address
"""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Protocol

import httpx

DEAD = ("failed", "voided", "expired")              # a payment in one of these states will never be captured


class FinFlowError(Exception):
    """The payment service could not be reached, refused, or answered something unusable. Never carries secrets."""


@dataclass(frozen=True)
class Intent:
    """One payment at the payment service. status: created, captured, failed, voided or expired."""
    id: str
    status: str
    checkout_url: Optional[str]
    order_id: Optional[str]
    quote_id: Optional[str]
    amount_paise: Optional[int]
    currency: Optional[str]
    merchant_id: Optional[str]
    environment: Optional[str]


class FinFlow(Protocol):
    def create_intent(self, *, idempotency_key: str, order_id: str, quote_id: str, quote_hash: str, merchant_id: str,
                      amount_paise: int, expires_at: datetime, return_url: str) -> Intent: ...
    def get_intent(self, intent_id: str) -> Intent: ...
    def void_intent(self, intent_id: str) -> None: ...
    def create_refund(self, *, idempotency_key: str, payment_id: str, cancellation_id: str, amount_paise: int,
                      reason: str) -> str: ...


# ---------------------------------------------------------------- the signature on FinFlow's messages
def sign(secret: str, raw_body: bytes) -> str:
    """HMAC-SHA256 of the whole body, as hex: what FinFlow's OutboxDeliveryWorker puts in X-FinFlow-Signature."""
    return hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()


def verify_signature(secret: str, raw_body: bytes, header: str) -> bool:
    """True only when the header is the signature of exactly these bytes. Compared in constant time. A "v1=" in
    front is accepted (FinFlow's contract file writes it that way; its code sends the bare hex)."""
    if not secret or not header:
        return False
    given = header.strip().lower().removeprefix("v1=")
    return hmac.compare_digest(sign(secret, raw_body).encode(), given.encode("utf-8", "replace"))


# ---------------------------------------------------------------- off
class OffFinFlow:
    """Online payment is not configured. Nothing is ever sent anywhere."""

    def create_intent(self, **_: Any) -> Intent:
        raise FinFlowError("online payment is not configured")

    def get_intent(self, intent_id: str) -> Intent:
        raise FinFlowError("online payment is not configured")

    def void_intent(self, intent_id: str) -> None:
        raise FinFlowError("online payment is not configured")

    def create_refund(self, **_: Any) -> str:
        raise FinFlowError("online payment is not configured")


# ---------------------------------------------------------------- the real client
def _field(body: dict, name: str) -> Any:
    """A field of a FinFlow answer. Its contract file says snake_case; its Java records would give camelCase
    (gap FF-6, not settled), so both are read."""
    if name in body:
        return body[name]
    head, *rest = name.split("_")
    return body.get(head + "".join(p.title() for p in rest))


class HttpFinFlow:
    """FinFlow's /internal/v1 routes over HTTPS.

    WRITTEN TO THE DESIGN, NEVER RUN AGAINST FINFLOW (docs/PAYMENTS_DESIGN.md section 5.1). Known gaps on FinFlow's
    side that this class cannot close: it does not return a checkout_url yet (FF-1: create_intent then answers an
    Intent without one and the API says "payments_unavailable"), its field naming on the wire is unverified (FF-6),
    and cancel-or-void refuses a repeat (FF-9: a 409 is taken as "already closed"). Only request building and
    answer parsing are tested, with a mock transport.
    """

    def __init__(self, base_url: str, service_key: str, environment: str, timeout: float = 8.0,
                 transport: Optional[httpx.BaseTransport] = None):
        self._base = base_url.rstrip("/") + "/internal/v1"
        self._http = httpx.Client(timeout=timeout, transport=transport, headers={
            "X-Service-Key": service_key, "X-Service-Key-Id": "key-v1", "X-Service-Environment": environment})

    def _send(self, method: str, path: str, *, body: Optional[dict] = None, idempotency_key: Optional[str] = None,
              also_ok: tuple[int, ...] = ()) -> dict:
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else {}
        try:
            r = self._http.request(method, self._base + path, json=body, headers=headers)
        except httpx.HTTPError as e:                          # the type only: the message can hold the address
            raise FinFlowError(f"could not reach the payment service ({type(e).__name__})") from None
        if r.status_code in also_ok:
            return {}
        if r.status_code >= 400:
            raise FinFlowError(f"the payment service refused the request (HTTP {r.status_code})")
        try:
            answer = r.json()
        except ValueError:
            raise FinFlowError("the payment service answered something that is not JSON") from None
        if not isinstance(answer, dict):
            raise FinFlowError("the payment service answered something unexpected")
        return answer

    @staticmethod
    def _intent(body: dict) -> Intent:
        intent_id, status = _field(body, "id") or _field(body, "payment_id"), _field(body, "status")
        if not isinstance(intent_id, str) or not intent_id or not isinstance(status, str):
            raise FinFlowError("the payment service answered without a payment id or status")
        amount = _field(body, "amount_paise")
        return Intent(id=intent_id, status=status.lower(), checkout_url=_field(body, "checkout_url") or None,
                      order_id=_field(body, "external_order_id"), quote_id=_field(body, "external_quote_id"),
                      amount_paise=amount if isinstance(amount, int) and not isinstance(amount, bool) else None,
                      currency=_field(body, "currency"), merchant_id=_field(body, "merchant_id"),
                      environment=_field(body, "environment"))

    def create_intent(self, *, idempotency_key: str, order_id: str, quote_id: str, quote_hash: str, merchant_id: str,
                      amount_paise: int, expires_at: datetime, return_url: str) -> Intent:
        # customers have no account (F-4): the order id stands in for the customer id
        return self._intent(self._send("POST", "/payment-intents", idempotency_key=idempotency_key, body={
            "external_order_id": order_id, "external_quote_id": quote_id, "quote_hash": quote_hash,
            "customer_id": order_id, "merchant_id": merchant_id, "amount_paise": amount_paise, "currency": "INR",
            "purpose": "print_base_price", "expires_at": expires_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "return_url": return_url}))

    def get_intent(self, intent_id: str) -> Intent:
        return self._intent(self._send("GET", f"/payment-intents/{intent_id}"))

    def void_intent(self, intent_id: str) -> None:
        self._send("POST", f"/payment-intents/{intent_id}/cancel-or-void", idempotency_key=f"void-{intent_id}", also_ok=(409,))

    def create_refund(self, *, idempotency_key: str, payment_id: str, cancellation_id: str, amount_paise: int,
                      reason: str) -> str:
        answer = self._send("POST", "/refunds", idempotency_key=idempotency_key, body={
            "payment_id": payment_id, "external_cancellation_id": cancellation_id, "amount_paise": amount_paise,
            "reason": reason})
        ref = _field(answer, "id") or _field(answer, "refund_id")
        if not isinstance(ref, str) or not ref:
            raise FinFlowError("the payment service answered without a refund id")
        return ref


# ---------------------------------------------------------------- the pretend payment service
class FakeFinFlow:
    """A pretend payment service inside this process. NO REAL MONEY. Development and tests only; refused in
    production by Settings.validate.

    It behaves the way the real one must: the same idempotency key gives the same payment, a payment is paid on a
    page (this API's /v1/dev-finflow/checkout/... routes), and every change is told to AutoPrint as a signed message
    in FinFlow's own shape. Messages wait in `events` until flush() hands them to `deliver`, which create_app sets
    to the very function that serves POST /v1/webhooks/finflow: a message from here is checked exactly like a real
    one. Everything is kept in memory and is gone when the process stops.

    For tests: `down` makes every call fail; `refuse_refunds` holds payment ids whose refund request is refused;
    `refunds_fail` makes accepted refunds end as failed; `hold` keeps refund messages back until flush() is called.
    """

    def __init__(self, public_base_url: str, webhook_secret: str, environment: str = "sandbox"):
        self.base, self.secret, self.environment = public_base_url.rstrip("/"), webhook_secret, environment
        self.deliver: Optional[Callable[[bytes, str, str], int]] = None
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
        """One message in FinFlow's shape, signed. Returns the body and the headers of its delivery."""
        event_id = event_id or "evt_" + uuid.uuid4().hex
        raw = json.dumps({"event_id": event_id, "event_type": event_type, "schema_version": 1, "aggregate_id": aggregate_id,
                          "aggregate_version": 1, "occurred_at": (occurred_at or datetime.now(timezone.utc)).isoformat(),
                          "correlation_id": None, "payload": payload}).encode()
        return raw, {"X-FinFlow-Signature": sign(self.secret, raw), "X-FinFlow-Event-Id": event_id,
                     "Content-Type": "application/json"}

    def payment_event(self, intent: Intent, previous: str) -> tuple[bytes, dict[str, str]]:
        return self.event(f"payment.{intent.status}", intent.id, {
            "payment_id": intent.id, "external_order_id": intent.order_id, "external_quote_id": intent.quote_id,
            "quote_hash": self._extra[intent.id]["quote_hash"], "merchant_id": intent.merchant_id, "customer_id": intent.order_id,
            "amount_paise": intent.amount_paise, "currency": intent.currency, "previous_status": previous,
            "new_status": intent.status, "environment": intent.environment})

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

    def create_intent(self, *, idempotency_key: str, order_id: str, quote_id: str, quote_hash: str, merchant_id: str,
                      amount_paise: int, expires_at: datetime, return_url: str) -> Intent:
        self._check_up()
        if len(quote_hash) != 64 or amount_paise <= 0 or not merchant_id:
            raise FinFlowError("the pretend payment service refused the request")
        with self._lock:
            if idempotency_key in self._by_key:
                return self._now_state(self.intents[self._by_key[idempotency_key]])
            intent_id = "pi_" + uuid.uuid4().hex
            intent = Intent(id=intent_id, status="created", checkout_url=f"{self.base}/v1/dev-finflow/checkout/{intent_id}",
                            order_id=order_id, quote_id=quote_id, amount_paise=amount_paise, currency="INR",
                            merchant_id=merchant_id, environment=self.environment)
            self.intents[intent_id], self._by_key[idempotency_key] = intent, intent_id
            self._extra[intent_id] = {"quote_hash": quote_hash, "expires_at": expires_at, "return_url": return_url}
            return intent

    def get_intent(self, intent_id: str) -> Intent:
        self._check_up()
        with self._lock:
            if intent_id not in self.intents:
                raise FinFlowError("the pretend payment service does not know this payment")
            return self._now_state(self.intents[intent_id])

    def void_intent(self, intent_id: str) -> None:
        self._check_up()
        self._move(intent_id, "voided")

    def create_refund(self, *, idempotency_key: str, payment_id: str, cancellation_id: str, amount_paise: int,
                      reason: str) -> str:
        self._check_up()
        with self._lock:
            if idempotency_key in self._by_key:
                return self._by_key[idempotency_key]
            intent = self.intents.get(payment_id)
            if intent is None or intent.status != "captured" or payment_id in self.refuse_refunds \
                    or not 0 < amount_paise <= intent.amount_paise:
                raise FinFlowError("the pretend payment service refused the refund")
            again = next((r for r in self.refunds.values() if (r["payment_id"], r["cancellation_id"]) == (payment_id, cancellation_id)), None)
            if again is not None:                             # one refund per payment and cancellation id
                return again["id"]
            refund_id = "rf_" + uuid.uuid4().hex
            status = "failed" if self.refunds_fail else "succeeded"
            self.refunds[refund_id] = {"id": refund_id, "payment_id": payment_id, "cancellation_id": cancellation_id,
                                       "amount_paise": amount_paise, "reason": reason, "status": status}
            self._by_key[idempotency_key] = refund_id
            payload = {"refund_id": refund_id, "payment_intent_id": payment_id, "external_cancellation_id": cancellation_id,
                       "amount_paise": amount_paise, "currency": "INR", "new_status": status, "environment": self.environment}
            if status == "failed":
                payload["failure_reason"] = "pretend_failure"
            self._queue(self.event(f"refund.{status}", refund_id, payload))
            return refund_id

    # -- what a customer does on the payment page ---------------------------------
    def _move(self, intent_id: str, status: str) -> bool:
        """A payment that is still open goes to `status` and the message about it is queued. False when it was not
        open any more (nothing happens: a payment ends once)."""
        with self._lock:
            intent = self.intents.get(intent_id)
            if intent is None or self._now_state(intent).status != "created":
                return False
            intent = self.intents[intent_id] = replace(intent, status=status)
            self._queue(self.payment_event(intent, "created"))
            return True

    def capture(self, intent_id: str) -> bool:
        return self._move(intent_id, "captured")

    def fail(self, intent_id: str) -> bool:
        return self._move(intent_id, "failed")

    def return_url(self, intent_id: str) -> Optional[str]:
        return self._extra.get(intent_id, {}).get("return_url")


def make_finflow(settings: Any) -> FinFlow:
    if settings.finflow_backend == "fake":
        return FakeFinFlow(settings.public_base_url, settings.finflow_secret, settings.finflow_environment)
    if settings.finflow_backend == "http":
        return HttpFinFlow(settings.finflow_url, settings.finflow_service_key, settings.finflow_environment)
    return OffFinFlow()
