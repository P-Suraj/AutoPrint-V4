"""AutoPrint V4 API.

Customer routes, shop desktop app routes, shopkeeper dashboard routes and the founder's internal routes.

Rules for every handler: no business logic here (it lives in SQL functions), expected failures
become the error envelope through the catalog, and nothing secret is ever logged.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import logging
import re
import secrets
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from uuid import UUID, uuid4, uuid5

import httpx
import psycopg2
from fastapi import APIRouter, BackgroundTasks, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from app import schemas as s
from app import report as reports
from app.db import Database, InvalidText, PoolBusy, check_text, sha256_hex
from app.email_auth import EmailAuth, EmailAuthError, make_email_auth
from app import intake as ik
from app import upi
from app.upi import UPI_ID_RE
from app.errors import CATALOG, SQL_RESULT_MAP, SQL_SUCCESS
from app.finflow import DEAD, UPI_ID, FakeFinFlow, FinFlow, FinFlowError, Intent, OffFinFlow, make_finflow, verify_signature
from app import razorpay as rzp
from app.pdf_validation import PdfRejected, validate_pdf
from app.pricing import PricingError, price_job, validate_rules
from app.settings import Settings, load_settings
from app.storage import LocalStorage, Storage, SupabaseStorage
from app.wake import Waker
from app.wording import CUSTOMER_MESSAGE

API_VERSION = "0.2.0"
log = logging.getLogger("autoprint.api")

ERR = {400: {"model": s.ErrorResponse}, 401: {"model": s.ErrorResponse}, 404: {"model": s.ErrorResponse},
       409: {"model": s.ErrorResponse}, 410: {"model": s.ErrorResponse}, 413: {"model": s.ErrorResponse},
       422: {"model": s.ErrorResponse}, 426: {"model": s.ErrorResponse}, 429: {"model": s.ErrorResponse},
       500: {"model": s.ErrorResponse}, 501: {"model": s.ErrorResponse}, 503: {"model": s.ErrorResponse}}

CAN_CANCEL_JOB_STATES = {"awaiting_approval", "approved"}
REPORT_STATEMENT_TIMEOUT_MS = 25_000     # founder reports read many rows; still under the host's 30 s request limit
# Whether shop "s" prints in colour. Read through to_jsonb so the statement also runs on a database without
# migration 0020 (no such column yet): there every shop prints in colour, as before.
COLOR_ENABLED = "COALESCE((to_jsonb(s)->>'color_enabled')::boolean, true)"
# Whether shop "s" is paid online before it prints: switched on, and its own payment account linked. Read the same
# way, so the statement also runs on a database without migration 0026: there no shop takes payment online.
ONLINE_PAYMENTS = "COALESCE((to_jsonb(s)->>'online_payments')::boolean AND to_jsonb(s)->>'finflow_merchant_id' IS NOT NULL, false)"
# Idempotency keys sent to the payment service are made from our own ids with this fixed namespace, so asking
# again for the same payment attempt or the same refund always sends the same key.
PAYMENT_KEYS = UUID("6f1d3c52-8a0e-5b7b-9d55-41f0a6c2e9b1")
WEBHOOK_MAX_AGE = timedelta(hours=24)      # wide: the payment service sends the same body again when it retries
WEBHOOK_MAX_AHEAD = timedelta(minutes=5)


class ApiException(Exception):
    def __init__(self, code: str):
        self.error = CATALOG[code]


def check(result: dict) -> dict:
    """Turn a SQL result into success (returned) or the matching API error (raised)."""
    code = result.get("result")
    if code in SQL_SUCCESS:
        return result
    raise ApiException(SQL_RESULT_MAP.get(code, "internal_error"))


def as_uuid(value: Any) -> Optional[UUID]:
    try:
        return UUID(value) if isinstance(value, str) else None
    except ValueError:
        return None


def as_paise(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2 ** 31 else None


def as_text(value: Any, longest: int = 200) -> Optional[str]:
    """A value from the payment service as text the database can store, or None. What is None can never match our
    own record, so the SQL function then refuses it as a mismatch instead of failing on it."""
    if not isinstance(value, str) or not 0 < len(value) <= longest:
        return None
    try:
        check_text(value)
    except InvalidText:
        return None
    return value


def as_time(value: Any) -> Optional[datetime]:
    """occurred_at of a payment message: ISO text (a time with no zone is taken as UTC) or seconds since 1970."""
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return datetime.fromtimestamp(value, timezone.utc)
        when = datetime.fromisoformat(value) if isinstance(value, str) else None
    except (ValueError, OverflowError, OSError):
        return None
    return when if when is None or when.tzinfo else when.replace(tzinfo=timezone.utc)


CHECKOUT_STYLE = ("body{margin:0;font:16px/1.5 system-ui,sans-serif;background:#f4f4f1;color:#1c1c1a}"
                  "main{max-width:22rem;margin:0 auto;padding:2rem 1.25rem}"
                  ".test{background:#1c1c1a;color:#fff;font-weight:600;letter-spacing:.04em;padding:.5rem .75rem;border-radius:.5rem;text-align:center}"
                  "h1{font-size:2.25rem;margin:1.5rem 0 .25rem}p{margin:.25rem 0 1.5rem;color:#55554f}"
                  "button{display:block;width:100%;font:inherit;font-weight:600;padding:.9rem;margin:.75rem 0;border-radius:.6rem;"
                  "border:1px solid #1c1c1a;background:#1c1c1a;color:#fff}button.quiet{background:transparent;color:#1c1c1a}"
                  "a{color:inherit}")


def checkout_page(amount_paise: int, body: str) -> HTMLResponse:
    """The page of the pretend payment service. Self-contained: no script, no outside file. Its own content rule
    names no form target on purpose, so the two buttons may post here and be sent on to the website, which is on
    another address."""
    page = ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><meta name=\"robots\" content=\"noindex\">"
            f"<title>Test payment</title><style>{CHECKOUT_STYLE}</style></head><body><main>"
            "<div class=\"test\">TEST PAYMENT, no real money</div>"
            f"<h1>Rs {amount_paise // 100}.{amount_paise % 100:02d}</h1>{body}</main></body></html>")
    return HTMLResponse(page, headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})


def make_storage(settings: Settings) -> Storage:
    if settings.storage_backend == "local":
        return LocalStorage(settings.local_storage_dir, settings.public_base_url, settings.signing_key,
                            settings.upload_url_ttl_seconds, settings.download_url_ttl_seconds)
    return SupabaseStorage(settings.supabase_url, settings.supabase_secret_key, settings.storage_bucket,
                           settings.upload_url_ttl_seconds, settings.download_url_ttl_seconds)


def run_maintenance_once(db: Database, storage: Storage, finflow: Optional[FinFlow] = None) -> dict:
    """Idempotent and safe to run from several callers at once. Called every minute by the API process, by the
    scheduled workflow, and directly by tests."""
    swept = db.call("sweep")
    deleted, failed = delete_due_documents(db, storage)
    try:
        refunds_sent, refunds_failed = send_pending_refunds(db, finflow)
    except Exception as exc:                         # refunds are tried again on the next run; the rest is done
        refunds_sent, refunds_failed = 0, 0
        log.error("sending refunds failed: %s", type(exc).__name__)
    held_expired, held_failed = ik.expire_held(db, storage)
    drafts_expired, drafts_failed = ik.expire_drafts(db, storage)
    return {**swept, "documents_deleted": deleted, "documents_failed": failed,
            "held_expired": held_expired, "held_failed": held_failed,
            "drafts_expired": drafts_expired, "drafts_failed": drafts_failed,
            "refunds_sent": refunds_sent, "refunds_failed": refunds_failed}


def send_pending_refunds(db: Database, finflow: Optional[FinFlow], limit: int = 10) -> tuple[int, int]:
    """Asks the payment service for every refund the database has decided on and not yet sent. Returns (sent, failed).

    Does nothing at all while online payment is switched off: no statement, no call. The key and the cancellation
    id are made from our refund id, so asking twice (two callers at once, or again after a lost answer) can never
    refund twice. A refund that cannot be sent is counted, logged by its id only, and tried again on the next run
    (the database gives up after 30 tries and leaves it to a person); it must not stop the ones behind it.

    The payment service may answer "manual" (a shop paid straight to its own UPI ID): it has only written down that
    the shop owes the money. That is recorded as a refund the service did not complete, which the customer, the
    shopkeeper and the founder report already see as "a person must settle this"."""
    if finflow is None or isinstance(finflow, OffFinFlow):
        return 0, 0
    sent = failed = 0
    for refund_id, payment_ref, amount_paise, reason in db.rows(
            "SELECT refund_id, payment_ref, amount_paise, reason FROM ap.refunds_to_send(%s)", (limit,)):
        try:
            try:
                refund = finflow.create_refund(idempotency_key=str(uuid5(PAYMENT_KEYS, f"refund:{refund_id}")), payment_id=payment_ref,
                                               cancellation_id=str(refund_id), amount_paise=amount_paise, reason=reason)
                ref = refund.id
            except Exception as exc:
                refund = ref = None
                log.error("could not send refund %s: %s", refund_id, type(exc).__name__)
            db.call("refund_sent", refund_id, ref)
            if refund is not None and refund.status == "manual":
                db.call("refund_result", f"manual:{refund_id}", ref, refund_id, False)
            elif refund is not None and refund.status in ("processed", "failed"):      # Razorpay knew at once
                db.call("refund_result", f"sent:{refund_id}", ref, refund_id, refund.status == "processed")
            sent, failed = sent + (ref is not None), failed + (ref is None)
        except Exception as exc:
            failed += 1
            log.error("could not record refund %s: %s", refund_id, type(exc).__name__)
    if isinstance(finflow, FakeFinFlow) and not finflow.hold:
        finflow.flush()                              # the pretend service confirms its refunds at once
    return sent, failed


def delete_due_documents(db: Database, storage: Storage, limit: int = 100) -> tuple[int, int]:
    """Deletes stored files whose retention deadline has passed. Returns (deleted, failed).

    A file that cannot be deleted is counted, logged by document id only, and tried again on the next run; it must
    not stop the files behind it (the oldest is always first in the list, so one stuck file would block retention
    for every shop). Two callers working on the same file are harmless: deleting a missing object is not an error
    and the record is only marked once."""
    deleted = failed = 0
    for document_id, key in db.rows("SELECT document_id, object_key FROM ap.documents_due_for_deletion(%s)", (limit,)):
        try:
            storage.delete(key)                  # delete the object first; mark only after it is gone
            db.one("SELECT ap.mark_document_deleted(%s)", (document_id,))
            deleted += 1
        except Exception as exc:
            failed += 1
            log.error("could not delete document %s: %s", document_id, type(exc).__name__)
    return deleted, failed


def create_app(settings: Optional[Settings] = None, *, contract_only: bool = False, email_auth: Optional[EmailAuth] = None,
               waker: Optional[Waker] = None, intake_transport=None, finflow: Optional[FinFlow] = None) -> FastAPI:
    """contract_only builds the routes without a database; used to export contracts/openapi.json.
    intake_transport (tests): an httpx transport that answers the WhatsApp media requests and the replies (POST
    /{phone_number_id}/messages) instead of the network."""
    db: Optional[Database] = None
    storage: Optional[Storage] = None
    intake: Optional[ik.Intake] = None
    media: Optional[ik.WhatsAppMedia] = None
    replier: Optional[ik.WhatsAppSender] = None
    stop = threading.Event()

    if not contract_only:
        settings = settings or load_settings()
        db = Database(settings.database_url)
        storage = make_storage(settings)
        email_auth = email_auth or make_email_auth(settings.supabase_url, settings.supabase_publishable_key)
        waker = waker or Waker(settings.supabase_url, settings.supabase_secret_key, settings.supabase_publishable_key,
                               settings.limiter_secret)
        intake = ik.Intake(db, storage, waker, settings.limiter_secret, settings.max_upload_bytes,
                           pay_base_url=settings.web_base_url)
        if settings.whatsapp_enabled:
            media = ik.WhatsAppMedia(settings.whatsapp_access_token, transport=intake_transport)
            replier = ik.WhatsAppSender(settings.whatsapp_access_token, transport=intake_transport)
        finflow = finflow or make_finflow(settings)
    payments_on = finflow is not None and not isinstance(finflow, OffFinFlow)     # False: nothing is ever sent to it
    razorpay_on = isinstance(finflow, rzp.RazorpayFinFlow)
    contacts: Optional[rzp.ContactBox] = None
    if razorpay_on:
        def paid_payment(link_id: str) -> Optional[tuple[str, int, int]]:
            row = db.one("SELECT payment_id, amount_paise, base_paise FROM ap.razorpay_payments WHERE link_id = %s", (link_id,))
            return (row[0], row[1], row[2]) if row else None
        finflow.lookup = paid_payment
        contacts = rzp.ContactBox(settings.contact_secret)
    if intake is not None and razorpay_on:
        intake.fee_bps = settings.razorpay_fee_bps

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        thread = None
        if not contract_only and settings.background_maintenance:
            def loop():
                while not stop.wait(settings.maintenance_interval_seconds):
                    try:
                        run_maintenance_once(db, storage, finflow)
                        prepaid_tell()
                    except Exception:
                        log.exception("maintenance failed")
            thread = threading.Thread(target=loop, name="maintenance", daemon=True)
            thread.start()
        yield
        stop.set()
        if media:
            media.close()
        if replier:
            replier.close()
        if db:
            db.close()

    app = FastAPI(title="AutoPrint V4 API", version=API_VERSION, openapi_url="/openapi.json", lifespan=lifespan,
                  description="Single contract for the customer web app and the shop desktop app.")

    if settings and settings.allowed_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(settings.allowed_origins), allow_methods=["GET", "POST"],
                           allow_headers=["Content-Type", "X-Order-Secret", "X-AutoPrint-Contract-Version"])

    # ------------------------------------------------------------ cross-cutting
    @app.middleware("http")
    async def guard(request: Request, call_next):
        started = time.perf_counter()
        sent = request.headers.get("x-autoprint-contract-version")
        if sent is not None and sent != str(s.CONTRACT_VERSION) and request.url.path != "/health":
            e = CATALOG["contract_mismatch"]
            return JSONResponse(status_code=e.http_status, content={"error": {"code": e.code, "message": e.message}})
        response = await call_next(request)
        route = request.scope.get("route")
        # log the route template only: never the URL (signed URLs), headers (secrets) or body (documents)
        log.info("%s %s %s %dms", request.method, getattr(route, "path", "-"), response.status_code,
                 (time.perf_counter() - started) * 1000)
        response.headers["X-AutoPrint-Contract-Version"] = str(s.CONTRACT_VERSION)
        # Answers carry order secrets, signed URLs and live status: nothing between us and the caller may keep them.
        # The one exception (the public price list) sets its own header in its handler.
        if request.url.path.startswith("/v1/") and "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ApiException)
    async def api_exception_handler(_: Request, exc: ApiException):
        e = exc.error
        return JSONResponse(status_code=e.http_status, content={"error": {"code": e.code, "message": e.message}})

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_: Request, __: RequestValidationError):
        e = CATALOG["invalid_request"]       # never echo the offending input back
        return JSONResponse(status_code=e.http_status, content={"error": {"code": e.code, "message": e.message}})

    @app.exception_handler(InvalidText)
    async def invalid_text_handler(_: Request, __: InvalidText):
        """A path, header or body value holds a NUL character or broken Unicode. PostgreSQL cannot store it, so it is
        refused before any statement is sent: a clean 422 instead of the generic 500."""
        e = CATALOG["invalid_request"]
        return JSONResponse(status_code=e.http_status, content={"error": {"code": e.code, "message": e.message}})

    @app.exception_handler(psycopg2.OperationalError)
    @app.exception_handler(psycopg2.InterfaceError)
    @app.exception_handler(PoolBusy)
    @app.exception_handler(httpx.HTTPError)
    async def dependency_handler(request: Request, exc: Exception):
        """The database or the file store could not be reached, timed out, or (deadlock, statement over its time limit)
        asked for a retry. That is not a bug in the request: answer 503 "try again" so the web page and the shop app retry, instead
        of the generic 500. Only the exception type and the PostgreSQL error class are logged; the message can hold a
        host name or a URL."""
        log.error("dependency failure %s %s on %s", type(exc).__name__, getattr(exc, "pgcode", None) or "-",
                  getattr(request.scope.get("route"), "path", "-"))
        e = CATALOG["try_again"]
        return JSONResponse(status_code=e.http_status, content={"error": {"code": e.code, "message": e.message}},
                            headers={"Retry-After": "2"})

    @app.exception_handler(Exception)
    async def unexpected_handler(request: Request, exc: Exception):
        # the type and the PostgreSQL error code (five characters, e.g. 23514) only: never the message
        log.error("unhandled %s %s on %s", type(exc).__name__, getattr(exc, "pgcode", None) or "-",
                  getattr(request.scope.get("route"), "path", "-"))
        e = CATALOG["internal_error"]
        return JSONResponse(status_code=e.http_status, content={"error": {"code": e.code, "message": e.message}})

    def authorize_order(order_id: UUID, secret: str) -> None:
        found = db.one("SELECT ap.order_for_secret(%s)", (sha256_hex(secret),))[0]
        if found is None or str(found) != str(order_id):
            raise ApiException("order_not_found")          # same answer for "wrong secret" and "no such order"

    def refunds_soon(background: BackgroundTasks) -> None:
        """After a reject, a "did not print" or a cancel: ask the payment service for the refund as soon as the answer
        has gone out, so the shopkeeper and the customer see "refund in progress" without waiting for the next
        maintenance run. Best effort: it cannot fail or slow the request, and whatever it does not manage the
        maintenance run sends. Nothing at all while online payment is off."""
        if payments_on:
            background.add_task(refunds_now)

    def refunds_now() -> None:
        try:
            send_pending_refunds(db, finflow)
        except Exception as exc:
            log.error("sending refunds failed: %s", type(exc).__name__)

    def confirm_now(payment_ref: str) -> None:
        """The shopkeeper approved a request whose customer said "paid by UPI": that was the confirmation, and the
        database has it. The payment service is told after the answer has gone out. Best effort: it cannot fail or
        slow the approval, and printing does not wait for it."""
        try:
            finflow.confirm_intent(payment_ref)
            if isinstance(finflow, FakeFinFlow) and not finflow.hold:
                finflow.flush()                               # the pretend service's "captured" message, as a real one
        except Exception as exc:
            log.error("could not tell the payment service about a confirmed payment: %s", type(exc).__name__)

    def record_intent(intent: Intent) -> None:
        """Writes down what the payment service itself answered when we read a payment from it: captured, claimed by
        the customer ("I have paid", which only puts the request in front of the shopkeeper), or ended without money. Every value comes from that answer, never from the browser (decision P-4), and the SQL function
        decides whether it is the payment we asked for. The event id is made from the payment's id, so reading the
        same payment again changes nothing."""
        if intent.environment != settings.finflow_environment:
            log.error("payment mismatch: a payment from the other environment was not used")
            return
        if razorpay_on and intent.status == "captured":
            # H-35: with Razorpay a payment is confirmed ONLY by its signed webhook, never by reading the link back
            return
        if intent.status == "captured":
            db.call("payment_captured", f"read:{intent.id}:captured", intent.id, as_uuid(intent.order_id), as_uuid(intent.quote_id),
                    as_paise(intent.amount_paise), as_text(intent.currency), as_text(intent.merchant_id))
        elif intent.status == "claimed":
            db.call("payment_claimed", f"read:{intent.id}:claimed", intent.id)
        elif intent.status in DEAD:
            db.call("payment_failed", f"read:{intent.id}:failed", intent.id)

    def finflow_event(raw: bytes, signature: str, header_event_id: str) -> int:
        """One message from the payment service. Returns the HTTP status to answer with. The HTTP route and the
        pretend service's own delivery both come through here, so a test message is checked exactly like a real one.

        The steps of docs/PAYMENTS_DESIGN.md section 5.2, in order. 401: not from the payment service, nothing else
        happens. 400: the header names another message, or the message is too old or from the future. 503: about a
        payment whose reference we have not written down yet, send it again. 200: everything else, including what
        was understood and deliberately not used. The body, the signature and the secret are never logged."""
        if not verify_signature(settings.finflow_secret, raw, signature):
            log.warning("payment message refused: wrong or missing signature")
            return 401
        try:
            body = json.loads(raw)
            payload = body["payload"]
            event_id, event_type, when = as_text(body["event_id"]), as_text(body["event_type"]), as_time(body["occurred_at"])
            if not isinstance(payload, dict) or event_id is None or event_type is None or when is None:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            log.warning("payment message ignored: malformed")       # it will never get better: do not ask for it again
            return 200
        now = datetime.now(timezone.utc)
        if header_event_id != event_id or not now - WEBHOOK_MAX_AGE <= when <= now + WEBHOOK_MAX_AHEAD:
            log.warning("payment message refused: wrong event id header or outside the time window (%s)", event_type)
            return 400
        environment = payload.get("environment")
        # FinFlow's refund messages differ between emitters and may not name the environment; a payment message must
        if environment != settings.finflow_environment and not (environment is None and event_type.startswith("refund.")):
            log.error("payment mismatch: a message from the other environment was not used (%s)", event_type)
            return 200
        payment_ref = as_text(payload.get("payment_id"), 100)
        if event_type == "payment.captured" and payment_ref:
            res = db.call("payment_captured", event_id, payment_ref, as_uuid(payload.get("external_order_id")),
                          as_uuid(payload.get("external_quote_id")), as_paise(payload.get("amount_paise")),
                          as_text(payload.get("currency")), as_text(payload.get("merchant_id")))
        elif event_type == "payment.claimed" and payment_ref:
            # the customer says they paid by UPI: proof of nothing. The request now reaches the shopkeeper, who decides
            res = db.call("payment_claimed", event_id, payment_ref)
        elif event_type in ("payment.failed", "payment.expired", "payment.voided") and payment_ref:
            res = db.call("payment_failed", event_id, payment_ref)
        elif event_type in ("refund.succeeded", "refund.failed"):
            # found by the payment service's reference, or by our own refund id, which we sent as the cancellation id
            refund_ref, ours = as_text(payload.get("refund_id"), 100), as_uuid(payload.get("external_cancellation_id"))
            if refund_ref is None and ours is None:
                return 200
            res = db.call("refund_result", event_id, refund_ref, ours, event_type == "refund.succeeded")
        else:
            return 200                                        # a kind of message we do not act on
        if res.get("mismatch"):
            log.error("payment mismatch: a confirmation did not match our record and was not used")
        return 503 if res.get("result") == "try_again" else 200

    def open_payment(order_id: UUID, started: dict, return_url: Optional[str] = None) -> tuple[str, str]:
        """Opens (or continues) the payment of a sent order at the payment service and answers (page to pay on,
        pay by). `started` is ap.payment_start's answer. Raises ApiException when it cannot."""
        shop_name = (db.one("SELECT s.name FROM ap.orders o JOIN ap.shops s ON s.id = o.shop_id WHERE o.id = %s",
                            (order_id,)) or ("the shop",))[0]
        back = return_url or f"{settings.web_base_url}/o/{order_id}?from=payment"
        for last_try in (False, True):
            check(started)
            # The key is made from the payment and the attempt number, so asking again for the same attempt reaches
            # the same payment at the payment service. The hash stands for exactly what was priced.
            quote = {"quote_id": started["quote_id"], "amount_paise": started["amount_paise"], "items": started["quote_items"]}
            try:
                if razorpay_on and started.get("external_ref"):
                    # this attempt already has its link: Razorpay refuses a second one with the same reference
                    intent = finflow.get_intent(started["external_ref"])
                else:
                    intent = finflow.create_intent(
                        idempotency_key=str(uuid5(PAYMENT_KEYS, f"payment:{started['payment_id']}:{started['attempt']}")),
                        order_id=str(order_id), quote_id=started["quote_id"],
                        quote_hash=hashlib.sha256(json.dumps(quote, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
                        merchant_id=started["merchant_id"], amount_paise=started["amount_paise"],
                        expires_at=datetime.fromisoformat(started["pay_by"]), return_url=back,
                        label=started.get("short_code"), shop_name=shop_name)
            except FinFlowError:
                # nothing was changed that stops a later try: the attempt stays open and the same key is sent again
                log.error("the payment service could not open a payment")
                raise ApiException("payments_unavailable") from None
            check(db.call("payment_attach", order_id, started["attempt"], intent.id))
            if intent.status == "created":
                if not intent.checkout_url:                   # nowhere to send the customer (FinFlow gap FF-1)
                    log.error("the payment service gave no page to pay on")
                    raise ApiException("payments_unavailable")
                return intent.checkout_url, started["pay_by"]
            # This attempt has already moved on at the payment service and its message has not reached us yet. Write
            # that down, then start once more: a failed attempt gets a new one, a paid order answers
            # "payment_not_needed", one the customer already called paid answers "payment_too_late".
            record_intent(intent)
            if not last_try:
                started = db.call("payment_start", order_id, settings.agent_online_seconds)
        raise ApiException("payments_unavailable")

    # ------------------------------------------------------------ Razorpay (H-35, test mode): prepaid WhatsApp orders
    def start_prepaid(order_id: str, number: Optional[str], channel_id: str) -> Optional[tuple[str, int, int]]:
        """Called by WhatsApp Confirm for a shop where customers pay online first. Opens the Payment Link, keeps the
        customer's number encrypted until the order ends (H-37), and answers (link, price, total with fee). Any
        failure cancels the order, so nothing waits for a payment that cannot be made, and answers None."""
        try:
            started = db.call("payment_start", order_id, settings.agent_online_seconds)
            back = f"https://wa.me/{settings.public_whatsapp_number}" if settings.public_whatsapp_number else settings.web_base_url
            url, _ = open_payment(UUID(order_id), started, return_url=back)
            if number and contacts is not None:
                pnid = db.one("SELECT external_id FROM ap.intake_channels WHERE id = %s", (channel_id,))
                if pnid and pnid[0]:
                    db.one("INSERT INTO ap.prepaid_contacts (order_id, phone_number_id, number_enc) VALUES (%s, %s, %s) "
                           "ON CONFLICT (order_id) DO NOTHING RETURNING 1", (order_id, pnid[0], contacts.seal(number, order_id)))
            base = int(started["amount_paise"])
            return url, base, rzp.with_fee(base, settings.razorpay_fee_bps)
        except Exception as exc:
            log.error("prepaid order could not open a payment: %s", type(exc).__name__)
            try:
                db.call("cancel_order", UUID(order_id))
            except Exception as exc2:
                log.error("prepaid order could not be cancelled: %s", type(exc2).__name__)
            return None

    def prepaid_tell(limit: int = 20) -> int:
        """Tells prepaid WhatsApp customers what changed (paid, link expired, refunded) and erases their number once
        the order is over (H-37). A message is marked as told before it is sent, so two runs never send it twice;
        one that fails to send is not tried again (the customer can still write to us). Returns messages sent."""
        if not razorpay_on:
            return 0
        sent = 0
        for order_id, pnid, sealed, say, shop, code, paise, erase in db.rows(
                "SELECT order_id, phone_number_id, number_enc, say, shop_name, short_code, amount_paise, erase "
                "FROM ap.prepaid_contacts_due(%s)", (limit,)):
            if say and replier is not None:
                claimed = db.one("UPDATE ap.prepaid_contacts SET told = array_append(told, %s) WHERE order_id = %s "
                                 "AND NOT %s = ANY(told) RETURNING 1", (say, order_id, say))
                number = contacts.open(sealed, str(order_id)) if claimed and contacts else None
                if number:
                    text = ik.prepaid_message(say, shop=shop, code=code, amount_paise=paise)
                    sent += bool(replier.send(pnid, number, ik.Reply(text)))
            if erase:
                db.one("DELETE FROM ap.prepaid_contacts WHERE order_id = %s RETURNING 1", (order_id,))
        return sent

    def prepaid_tell_soon(background: BackgroundTasks) -> None:
        if razorpay_on:
            background.add_task(lambda: _quietly(prepaid_tell))

    def _quietly(fn) -> None:
        try:
            fn()
        except Exception as exc:
            log.error("prepaid messages failed: %s", type(exc).__name__)

    if intake is not None and razorpay_on:
        intake.prepaid = start_prepaid

    def razorpay_event(raw: bytes, signature: str, header_event_id: str) -> tuple[int, Optional[str]]:
        """One Razorpay webhook. Answers (HTTP status, shop code to wake or None). 401: bad signature, nothing else
        happens. 503: about a link we have not written down yet, Razorpay sends it again. 200: everything else.
        Every action is keyed by Razorpay's event id (x-razorpay-event-id) through ap.payment_events, so a
        duplicate changes nothing: no second job, no second refund. The body is never logged."""
        if not rzp.valid_signature(settings.razorpay_webhook_secret, raw, signature):
            log.warning("razorpay message refused: wrong or missing signature")
            return 401, None
        try:
            body = json.loads(raw)
            ev = rzp.parse_webhook(body) if isinstance(body, dict) else None
        except ValueError:
            log.warning("razorpay message ignored: malformed")
            return 200, None
        if ev is None:
            return 200, None
        event_id = as_text(header_event_id, 150) or ("body:" + hashlib.sha256(raw).hexdigest())
        event_id = "rzp:" + event_id
        if ev.kind == "paid":
            expected = rzp.with_fee(ev.base_paise or 0, settings.razorpay_fee_bps)
            fair = ev.payment_id and ev.amount_paise == expected and ev.currency == "INR" and ev.base_paise
            if fair:
                db.one("INSERT INTO ap.razorpay_payments (link_id, payment_id, amount_paise, base_paise) VALUES (%s, %s, %s, %s) "
                       "ON CONFLICT DO NOTHING RETURNING 1", (ev.link_id, ev.payment_id, ev.amount_paise, ev.base_paise))
            # an unfair payment (amount or currency not what we asked) is passed on with no amount: the database
            # records a mismatch and nothing prints; a person looks at it
            res = db.call("payment_captured", event_id, ev.link_id, as_uuid(ev.order_id), as_uuid(ev.quote_id),
                          ev.base_paise if fair else None, "INR" if fair else ev.currency, as_text(ev.merchant))
            if res.get("mismatch"):
                log.error("payment mismatch: a Razorpay payment did not match our record and was not used")
            shop = None
            if res.get("applied"):
                row = db.one("SELECT s.code FROM ap.payment_attempts pa JOIN ap.payments p ON p.id = pa.payment_id "
                             "JOIN ap.orders o ON o.id = p.order_id JOIN ap.shops s ON s.id = o.shop_id WHERE pa.external_ref = %s",
                             (ev.link_id,))
                shop = row[0] if row else None
            return (503 if res.get("result") == "try_again" else 200), shop
        if ev.kind == "failed":
            res = db.call("payment_failed", event_id, ev.link_id)
            return (503 if res.get("result") == "try_again" else 200), None
        if ev.kind in ("refund_ok", "refund_failed"):
            if ev.refund_id is None and ev.our_refund_id is None:
                return 200, None
            db.call("refund_result", event_id, ev.refund_id, as_uuid(ev.our_refund_id), ev.kind == "refund_ok")
            return 200, None
        return 200, None

    customer = APIRouter(prefix="/v1", tags=["customer"], responses=ERR)
    agent = APIRouter(prefix="/v1/agent", tags=["shop-agent"], responses=ERR)

    # ------------------------------------------------------------ customer (no account; X-Order-Secret after creation)
    @customer.get("/shops/{shop_code}", response_model=s.ShopPublic, operation_id="getShop")
    def get_shop(shop_code: str):
        code = shop_code.strip().upper()
        row = db.one(                                         # one round trip: the shop and whether a computer is online
            "SELECT s.name, s.is_active, EXISTS (SELECT 1 FROM ap.devices d WHERE d.shop_id = s.id AND d.status = 'active' "
            f"AND d.last_seen_at > now() - make_interval(secs => %s)), {COLOR_ENABLED}, {ONLINE_PAYMENTS} "
            "FROM ap.shops s WHERE s.code = %s", (settings.agent_online_seconds, code))
        if row is None:
            raise ApiException("shop_not_found")
        return s.ShopPublic(code=code, name=row[0], accepting_orders=bool(row[1]), agent_online=bool(row[2]),
                            color_available=bool(row[3]), online_payments=bool(row[4]),
                            whatsapp_number=settings.public_whatsapp_number)

    @customer.get("/shops/{shop_code}/rates", response_model=s.RateCardPublic, operation_id="getShopRates")
    def get_rates(shop_code: str, response: Response):
        # A price list changes a few times a year and the server's quote is always authoritative, so the browser may
        # reuse it for a minute (the estimate only). "private": never stored by a shared cache.
        response.headers["Cache-Control"] = "private, max-age=60"
        row = db.one("SELECT r.version, r.rules FROM ap.rate_cards r JOIN ap.shops s ON s.id = r.shop_id "
                     "WHERE s.code = %s AND r.retired_at IS NULL", (shop_code.strip().upper(),))
        if row is None:
            raise ApiException("no_rate_card")
        try:
            validate_rules(row[1])
        except PricingError:
            raise ApiException("no_rate_card") from None
        return s.RateCardPublic(version=row[0], bw=s.RateTable(**row[1]["bw"]), color=s.RateTable(**row[1]["color"]))

    def limit_bucket(request: Request, purpose: str, scope: str = "", by_address: bool = True) -> str:
        ip = (request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (request.client.host if request.client else "?"))
        return sha256_hex(f"{settings.limiter_secret}|{purpose}|{scope}|{ip if by_address else '-'}")[:40]

    def in_one_trip(sql: str, params: tuple) -> Optional[tuple]:
        """Runs the limiter, the secret check and the work of a customer request as ONE statement (one round trip to
        the database instead of one per step). The statement is a CASE: PostgreSQL evaluates its branches in order
        and stops at the first that applies, so the order of checks is the order the steps had one by one.

        Returns None when the caller must do the steps one by one instead (each handler keeps that path):
          * a value cannot be stored as text (InvalidText). One by one, the limiter and the secret are still checked
            first, so the caller gets the same answer in the same order as before
          * the database refused the statement as a whole (for example the limiter is broken). One statement is one
            transaction, so nothing was kept. One by one, a broken limiter is skipped and the customer is served
        A lost connection, a deadlock or a statement over its time limit is NOT retried: it goes to the caller as
        "try again" (503), as for every other statement."""
        try:
            return db.one(sql, params)
        except InvalidText:
            return None
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            raise
        except psycopg2.Error as exc:
            log.error("combined statement failed (%s %s); doing the steps one by one", type(exc).__name__, exc.pgcode or "-")
            return None

    def limit(request: Request, purpose: str, maximum: int, window_seconds: int, scope: str = "", by_address: bool = True) -> None:
        """Fixed-window limit per caller address (hashed with a server secret; the address is never stored).
        If the limiter itself fails the request is allowed: a broken counter must not stop a shop's customers."""
        bucket = limit_bucket(request, purpose, scope, by_address)
        try:
            ok = db.call_scalar("rate_hit", bucket, window_seconds, maximum)
        except Exception:
            log.exception("rate limiter failed; allowing the request")
            return
        if not ok:
            raise ApiException("rate_limited")

    @customer.post("/shops/{shop_code}/orders", response_model=s.CreateOrderResponse, status_code=201, operation_id="createOrder")
    def create_order(shop_code: str, request: Request):
        # one address (a whole campus can share one) gets 60 new orders per 10 minutes; one shop 300 in total
        code = shop_code.strip().upper()
        secret = secrets.token_hex(32)
        # One round trip: both limits and the new order. A refused limit ends the CASE, so the later steps do not run.
        row = in_one_trip(
            "SELECT CASE WHEN ap.rate_hit(%s, 600, 60) IS NOT TRUE THEN NULL "
            "WHEN ap.rate_hit(%s, 600, 300) IS NOT TRUE THEN NULL "
            "ELSE ap.create_order(%s, %s) END",
            (limit_bucket(request, "order"), limit_bucket(request, "order-shop", code, False), code, sha256_hex(secret)))
        if row is None:                                       # the steps one by one
            limit(request, "order", 60, 600)
            limit(request, "order-shop", 300, 600, scope=code, by_address=False)
            res = db.call("create_order", code, sha256_hex(secret))
        elif row[0] is None:
            raise ApiException("rate_limited")
        else:
            res = row[0]
        check(res)
        return s.CreateOrderResponse(order_id=res["order_id"], order_secret=secret, short_code=res["short_code"],
                                     expires_at=res["expires_at"], access_until=res["access_until"])

    @customer.post("/orders/{order_id}/documents", response_model=s.RegisterDocumentResponse, status_code=201, operation_id="registerDocument")
    def register_document(order_id: UUID, body: s.RegisterDocumentRequest, request: Request, x_order_secret: str = Header(...)):
        # Every job needs its own registered file, and a job waits for approval for at most one hour, so this is also
        # the cap on jobs one address can have waiting at a shop: 120 files an hour (a single customer needs at most
        # the 20 files of one order; the rest is room for a campus that shares one address).
        key = f"orders/{order_id}/{uuid4().hex}.pdf"
        too_large = body.byte_size > settings.max_upload_bytes
        # One round trip: the limit, the secret, then the registration (not attempted for a file that is too large).
        gate = ("SELECT CASE WHEN ap.rate_hit(%s, 3600, 120) IS NOT TRUE THEN jsonb_build_object('refused', 'rate_limited') "
                "WHEN ap.order_for_secret(%s) IS DISTINCT FROM %s THEN jsonb_build_object('refused', 'order_not_found') ")
        params = (limit_bucket(request, "upload"), sha256_hex(x_order_secret), order_id)
        if too_large:
            row = in_one_trip(gate + "ELSE jsonb_build_object('refused', 'file_too_large') END", params)
        else:
            row = in_one_trip(gate + "ELSE ap.register_document(%s, %s, %s, %s) END",
                              params + (order_id, body.file_name, body.byte_size, key))
        if row is None:                                       # the steps one by one
            limit(request, "upload", 120, 3600)
            authorize_order(order_id, x_order_secret)
            if too_large:
                raise ApiException("file_too_large")
            res = db.call("register_document", order_id, body.file_name, body.byte_size, key)
        elif "refused" in row[0]:
            raise ApiException(row[0]["refused"])
        else:
            res = row[0]
        check(res)
        grant = storage.create_upload(key, body.byte_size)
        return s.RegisterDocumentResponse(document_id=res["document_id"], upload_url=grant.url, upload_headers=grant.headers)

    @customer.post("/orders/{order_id}/documents/{document_id}/finalize", response_model=s.FinalizeDocumentResponse, operation_id="finalizeDocument")
    def finalize_document(order_id: UUID, document_id: UUID, x_order_secret: str = Header(...)):
        authorize_order(order_id, x_order_secret)
        row = db.one("SELECT object_key, declared_bytes, status, sha256, page_count FROM ap.documents WHERE id = %s AND order_id = %s",
                     (document_id, order_id))
        if row is None:
            raise ApiException("document_not_found")
        key, declared, status, sha, pages = row
        if status == "validated":
            return s.FinalizeDocumentResponse(document_id=document_id, page_count=pages, sha256=sha)
        if status != "pending_upload":
            raise ApiException("document_not_pending")

        def refuse(code: str):
            db.call("reject_document", document_id, code)
            storage.delete(key)
            raise ApiException(code)

        data = storage.read(key, declared)
        if data is None:
            raise ApiException("upload_missing")              # not rejected: the customer may still be uploading
        if len(data) != declared:
            refuse("upload_size_mismatch")
        try:
            info = validate_pdf(data)                         # the object is read once and parsed once
        except PdfRejected as exc:
            refuse(exc.code)
        digest = hashlib.sha256(data).hexdigest()
        res = check(db.call("finalize_document", document_id, digest, len(data), info.page_count))
        return s.FinalizeDocumentResponse(document_id=document_id, page_count=res["page_count"], sha256=res["sha256"])

    @customer.post("/orders/{order_id}/quote", response_model=s.QuoteResponse, status_code=201, operation_id="createQuote")
    def create_quote(order_id: UUID, body: s.CreateQuoteRequest, request: Request, x_order_secret: str = Header(...)):
        # First round trip: the limit, the secret, the shop's price list and the page counts of this order's files,
        # all read at the same instant. The price list and the files are only looked at when the gate says "ok".
        row = in_one_trip(
            "WITH g AS MATERIALIZED (SELECT CASE WHEN ap.rate_hit(%s, 600, 300) IS NOT TRUE THEN 'rate_limited' "
            "WHEN ap.order_for_secret(%s) IS DISTINCT FROM %s THEN 'order_not_found' ELSE 'ok' END AS gate) "
            "SELECT g.gate, rc.id, rc.version, rc.rules, rc.color_enabled, "
            "(SELECT jsonb_object_agg(d.id::text, d.page_count) FROM ap.documents d "
            "WHERE g.gate = 'ok' AND d.order_id = %s AND d.status = 'validated') "
            "FROM g LEFT JOIN LATERAL (SELECT r.id, r.version, r.rules, s.color_enabled FROM ap.rate_cards r "
            "JOIN ap.orders o ON o.shop_id = r.shop_id JOIN ap.shops s ON s.id = o.shop_id "
            "WHERE g.gate = 'ok' AND o.id = %s AND r.retired_at IS NULL LIMIT 1) rc ON true",
            (limit_bucket(request, "quote"), sha256_hex(x_order_secret), order_id, order_id, order_id))
        if row is None:                                       # the steps one by one
            limit(request, "quote", 300, 600)
            authorize_order(order_id, x_order_secret)
            rate = db.one("SELECT r.id, r.version, r.rules, s.color_enabled FROM ap.rate_cards r "
                          "JOIN ap.orders o ON o.shop_id = r.shop_id JOIN ap.shops s ON s.id = o.shop_id "
                          "WHERE o.id = %s AND r.retired_at IS NULL", (order_id,))
            pages = None if rate is None else {str(r[0]): r[1] for r in db.rows(
                "SELECT id, page_count FROM ap.documents WHERE order_id = %s AND status = 'validated'", (order_id,))}
        elif row[0] != "ok":
            raise ApiException(row[0])
        else:
            rate = None if row[1] is None else row[1:5]
            pages = row[5] or {}
        if rate is None:
            raise ApiException("no_rate_card")
        rate_id, version, rules, color_enabled = rate
        items, total = [], 0
        for item in body.items:
            page_count = pages.get(str(item.document_id))
            if page_count is None:
                raise ApiException("document_not_ready")
            if item.options.color and not color_enabled:      # the page hides the choice; this is for a stale page
                raise ApiException("color_not_available")
            try:
                price = price_job(page_count=page_count, copies=item.options.copies, color=item.options.color,
                                  duplex=item.options.duplex, page_range=item.options.page_range, rules=rules)
            except PricingError as exc:
                raise ApiException(exc.code) from None
            total += price.amount_paise
            # the range is stored in its normal form (price.page_range), never as the customer typed it
            items.append({"document_id": str(item.document_id), "copies": item.options.copies, "color": item.options.color,
                          "duplex": item.options.duplex, "page_range": price.page_range,
                          "selected_pages": price.selected_pages, "printed_sides": price.printed_sides,
                          "amount_paise": price.amount_paise, "paise_per_side": price.paise_per_side})
        res = check(db.call("create_quote", order_id, [{k: v for k, v in i.items() if k != "paise_per_side"} for i in items],
                            total, rate_id))
        return s.QuoteResponse(
            quote_id=res["quote_id"], total_paise=total, rate_card_version=version,
            items=[s.QuoteItem(document_id=i["document_id"], selected_pages=i["selected_pages"], printed_sides=i["printed_sides"],
                               paise_per_side=i["paise_per_side"], amount_paise=i["amount_paise"]) for i in items])

    @customer.post("/orders/{order_id}/submit", response_model=s.SubmitOrderResponse, operation_id="submitOrder")
    def submit_order(order_id: UUID, body: s.SubmitOrderRequest, x_order_secret: str = Header(...)):
        # One round trip: the secret check and the submission. Nothing here can fail as text, and there is no limiter.
        # The shop code comes back in the same round trip, for the wake signal.
        res, shop_code = db.one(
            "SELECT CASE WHEN ap.order_for_secret(%s) IS DISTINCT FROM %s THEN NULL ELSE ap.submit_order(%s, %s) END, "
            "(SELECT s.code FROM ap.orders o JOIN ap.shops s ON s.id = o.shop_id WHERE o.id = %s)",
            (sha256_hex(x_order_secret), order_id, order_id, body.quote_id, order_id))
        if res is None:
            raise ApiException("order_not_found")             # same answer for "wrong secret" and "no such order"
        check(res)
        waker.send(shop_code)                                 # the shop's computers poll now instead of at their next check-in
        return s.SubmitOrderResponse(order_id=order_id, job_ids=res["job_ids"], approval_expires_at=res["expires_at"],
                                     payment_mode=res["payment_mode"], payment_status=res["payment_status"],
                                     amount_paise=res["amount_paise"])       # ap.submit_order answers with the payment (0019)

    @customer.post("/orders/{order_id}/pay", response_model=s.PayResponse, operation_id="payOrder")
    def pay_order(order_id: UUID, request: Request, x_order_secret: str = Header(...)):
        """Starts (or continues) the online payment of a sent order and answers with the page to pay on. Safe to
        call again: the same payment is continued, never a second one."""
        # One round trip: the limit (30 per 10 minutes per address), the secret, then the start of the payment, which
        # is not attempted while this API has no payment service.
        gate = ("SELECT CASE WHEN ap.rate_hit(%s, 600, 30) IS NOT TRUE THEN jsonb_build_object('refused', 'rate_limited') "
                "WHEN ap.order_for_secret(%s) IS DISTINCT FROM %s THEN jsonb_build_object('refused', 'order_not_found') ")
        params = (limit_bucket(request, "pay"), sha256_hex(x_order_secret), order_id)
        if payments_on:
            row = in_one_trip(gate + "ELSE ap.payment_start(%s, %s) END", params + (order_id, settings.agent_online_seconds))
        else:
            row = in_one_trip(gate + "ELSE jsonb_build_object('refused', 'payments_unavailable') END", params)
        if row is None:                                       # the steps one by one
            limit(request, "pay", 30, 600)
            authorize_order(order_id, x_order_secret)
            if not payments_on:
                raise ApiException("payments_unavailable")
            started = db.call("payment_start", order_id, settings.agent_online_seconds)
        elif "refused" in row[0]:
            raise ApiException(row[0]["refused"])
        else:
            started = row[0]
        url, pay_by = open_payment(order_id, started)
        return s.PayResponse(checkout_url=url, pay_by=pay_by)


    @customer.post("/orders/{order_id}/payment/refresh", response_model=s.PaymentRefreshResponse, operation_id="refreshPayment")
    def refresh_payment(order_id: UUID, request: Request, x_order_secret: str = Header(...)):
        """The customer is back from the payment page and no confirmation has arrived yet: the server asks the
        payment service itself. The browser's word is never used (decision P-4)."""
        # One round trip: the limit (20 per 10 minutes per order), the secret, then the payment as we know it.
        read = "(SELECT jsonb_build_object('mode', p.mode, 'status', p.status, 'ref', p.external_ref) FROM ap.payments p WHERE p.order_id = %s)"
        row = in_one_trip(
            "SELECT CASE WHEN ap.rate_hit(%s, 600, 20) IS NOT TRUE THEN jsonb_build_object('refused', 'rate_limited') "
            "WHEN ap.order_for_secret(%s) IS DISTINCT FROM %s THEN jsonb_build_object('refused', 'order_not_found') "
            f"ELSE {read} END",
            (limit_bucket(request, "pay-refresh", str(order_id), False), sha256_hex(x_order_secret), order_id, order_id))
        if row is None:                                       # the steps one by one
            limit(request, "pay-refresh", 20, 600, scope=str(order_id), by_address=False)
            authorize_order(order_id, x_order_secret)
            pay = db.one(f"SELECT {read}", (order_id,))[0]
        else:
            pay = row[0]
        if pay is None:                                       # not sent to the shop yet: there is no payment
            raise ApiException("payment_not_needed")
        if "refused" in pay:
            raise ApiException(pay["refused"])
        # "failed" is asked about too: an order that ran out of time may still have been paid, and then the money
        # has to be found so that it can go back
        # Razorpay (H-35): only the signed webhook confirms a payment, so refresh answers what the database knows
        if payments_on and not razorpay_on and pay["mode"] == "finflow" and pay["status"] in ("pending", "failed") and pay["ref"]:
            try:
                record_intent(finflow.get_intent(pay["ref"]))
                pay = db.one(f"SELECT {read}", (order_id,))[0]
            except FinFlowError:                              # not the customer's problem: answer with what we know
                log.error("the payment service could not be asked about a payment")
        return s.PaymentRefreshResponse(payment_status=pay["status"])

    @customer.post("/orders/{order_id}/cancel", response_model=s.CancelOrderResponse, operation_id="cancelOrder")
    def cancel_order(order_id: UUID, background: BackgroundTasks, x_order_secret: str = Header(...)):
        authorize_order(order_id, x_order_secret)
        res = check(db.call("cancel_order", order_id))
        if res.get("void_ref") and payments_on:               # a payment was still open: close it there too
            try:
                finflow.void_intent(res["void_ref"])
            except Exception as exc:                          # money that still arrives for it is sent back (ap.payment_captured)
                log.error("could not close the payment of a cancelled order: %s", type(exc).__name__)
        refunds_soon(background)
        return s.CancelOrderResponse(order_id=order_id, status=s.OrderStatus.cancelled)

    @customer.get("/orders/{order_id}", response_model=s.OrderView, operation_id="getOrder")
    def get_order(order_id: UUID, x_order_secret: str = Header(...)):
        # One database round trip: the secret check and the whole view happen in ap.order_view.
        v = db.call("order_view", sha256_hex(x_order_secret))
        if v["result"] != "ok" or v["order_id"] != str(order_id):
            raise ApiException("order_not_found")
        return s.OrderView(
            order_id=order_id, short_code=v["short_code"], shop_name=v["shop_name"], status=v["status"],
            approval_expires_at=v["approval_expires_at"], payment_mode=v["payment_mode"], payment_status=v["payment_status"],
            amount_paise=v["amount_paise"], can_cancel=v["can_cancel"],
            # the payment keys come from migration 0026; a database without it answers as before
            pay_by=v.get("pay_by"), refund_status=v.get("refund_status"), refund_paise=v.get("refund_paise") or 0,
            payment_claimed=bool(v.get("payment_claimed")), payment_rail=v.get("payment_rail"),
            jobs=[s.OrderJobView(job_id=j["job_id"], document_name=j["document_name"], status=j["status"],
                                 customer_message=CUSTOMER_MESSAGE[s.JobStatus(j["status"])],
                                 amount_paise=j.get("amount_paise"), refund_status=j.get("refund_status")) for j in v["jobs"]])

    # ------------------------------------------------------------ shop desktop app (X-Device-Id + X-Device-Secret)
    def device(x_device_id: UUID, x_device_secret: str) -> UUID:
        """Authenticate a device. Returns its id or raises 401. One extra round trip; the poll avoids it."""
        res = db.call("authenticate_device", x_device_id, sha256_hex(x_device_secret))
        if res["result"] != "ok":
            raise ApiException("unauthorized")
        return x_device_id

    @agent.post("/enroll", response_model=s.EnrollResponse, status_code=201, operation_id="enrollDevice")
    def enroll(body: s.EnrollRequest):
        if not body.display_name.strip():
            raise ApiException("invalid_request")
        secret = secrets.token_hex(32)
        res = check(db.call("consume_enrollment", sha256_hex(body.enrollment_code.strip().upper()),
                            body.display_name, sha256_hex(secret)))
        return s.EnrollResponse(device_id=res["device_id"], device_secret=secret, shop_code=res["shop_code"], shop_name=res["shop_name"])

    @agent.post("/pair/start", response_model=s.PairStartResponse, status_code=201, operation_id="startPairing")
    def pair_start(body: s.PairStartRequest, request: Request):
        limit(request, "pair", 12, 600)
        if not body.display_name.strip():
            raise ApiException("invalid_request")
        res = check(db.call("pair_start", sha256_hex(body.poll_token), sha256_hex(body.device_secret), body.display_name))
        code = res["code"]
        return s.PairStartResponse(pair_code=f"{code[:4]}-{code[4:]}", expires_at=res["expires_at"])

    @agent.post("/pair/poll", response_model=s.PairPollResponse, operation_id="pollPairing")
    def pair_poll(body: s.PairPollRequest):
        res = check(db.call("pair_poll", sha256_hex(body.poll_token)))
        return s.PairPollResponse(status=res["status"], device_id=res.get("device_id"), shop_code=res.get("shop_code"), shop_name=res.get("shop_name"))

    @agent.get("/jobs", response_model=s.JobListResponse, operation_id="listJobs")
    def list_jobs(x_device_id: UUID = Header(...), x_device_secret: str = Header(...), x_agent_version: str = Header("")):
        """The poll. Authenticates, records the heartbeat, sweeps when due, returns the queue: one round trip."""
        res = check(db.call("agent_poll", x_device_id, sha256_hex(x_device_secret), x_agent_version or None))
        if res.get("swept"):
            try:
                delete_due_documents(db, storage, limit=10)   # at most once a minute, a few objects
                ik.expire_due(db, storage, limit=10)          # held WhatsApp files and drafts past their time (H-25, H-26):
                                                              # one cheap query, the expiry only when something is due
                prepaid_tell(limit=10)                        # prepaid WhatsApp customers: paid, expired, refunded (H-37)
                send_pending_refunds(db, finflow)             # nothing at all while online payment is off
            except Exception as exc:                          # cleanup is retried later; the shop's queue must still arrive
                log.error("cleanup after poll failed: %s", type(exc).__name__)
        wake = waker.channel(res["shop_code"])
        return s.JobListResponse(shop_code=res["shop_code"], shop_name=res["shop_name"], jobs=res["jobs"],
                                 wake=s.WakeChannel(**wake) if wake else None)

    @agent.get("/jobs/{job_id}/document", response_model=s.DocumentAccess, operation_id="getJobDocument")
    def job_document(job_id: UUID, x_device_id: UUID = Header(...), x_device_secret: str = Header(...)):
        device(x_device_id, x_device_secret)
        res = check(db.call("job_document", job_id, x_device_id))
        return s.DocumentAccess(download_url=storage.create_download_url(res["object_key"]), sha256=res["sha256"], byte_size=res["bytes"])

    @agent.post("/jobs/{job_id}/approve", response_model=s.JobStatusResponse, operation_id="approveJob")
    def approve(job_id: UUID, background: BackgroundTasks, x_device_id: UUID = Header(...), x_device_secret: str = Header(...)):
        device(x_device_id, x_device_secret)
        res = check(db.call("approve_job", job_id, x_device_id))
        if res.get("confirm_ref") and payments_on:            # this approval confirmed a UPI payment: tell the service, later
            background.add_task(confirm_now, res["confirm_ref"])
        return s.JobStatusResponse(job_id=job_id, status=s.JobStatus.approved)

    @agent.post("/jobs/{job_id}/reject", response_model=s.JobStatusResponse, operation_id="rejectJob")
    def reject(job_id: UUID, body: s.RejectRequest, background: BackgroundTasks,
               x_device_id: UUID = Header(...), x_device_secret: str = Header(...)):
        device(x_device_id, x_device_secret)
        check(db.call("reject_job", job_id, x_device_id, body.reason))
        refunds_soon(background)
        return s.JobStatusResponse(job_id=job_id, status=s.JobStatus.rejected)

    @agent.post("/jobs/{job_id}/resolve", response_model=s.JobStatusResponse, operation_id="resolveJob")
    def resolve(job_id: UUID, body: s.ResolveRequest, background: BackgroundTasks,
                x_device_id: UUID = Header(...), x_device_secret: str = Header(...)):
        device(x_device_id, x_device_secret)
        res = check(db.call("resolve_job", job_id, x_device_id, body.resolution.value, body.note))
        if body.resolution == s.Resolution.failed:            # "did not print": a paid file's price goes back
            refunds_soon(background)
        return s.JobStatusResponse(job_id=job_id, status=res["job_status"])

    @agent.post("/claim", response_model=s.ClaimResponse, operation_id="claimNextJob")
    def claim(x_device_id: UUID = Header(...), x_device_secret: str = Header(...)):
        device(x_device_id, x_device_secret)
        res = check(db.call("claim_next_job", x_device_id, 300))
        if res["result"] == "no_job":
            return s.ClaimResponse(status="no_job")
        doc = res["document"]
        # The job is now "printing" and only this answer carries the attempt token. If the download link cannot be
        # made (file store unreachable), try once more; if it still fails, close the attempt as failed here. Nothing
        # was sent to a printer, so that is certain, and the shopkeeper gets "Print again" at once instead of a job
        # that sits in "printing" until the lease runs out. Never retried automatically.
        download_url = None
        for _ in range(2):
            try:
                download_url = storage.create_download_url(doc["object_key"])
                break
            except Exception as exc:
                log.error("download link for a claimed job failed: %s", type(exc).__name__)
        if download_url is None:
            db.call("report_outcome", res["attempt_id"], res["attempt_token"], x_device_id, "failed",
                    {"reason": "download_link_unavailable", "printed": False})
            raise ApiException("try_again")
        return s.ClaimResponse(
            status="claimed", job_id=res["job_id"], attempt_id=res["attempt_id"], attempt_token=res["attempt_token"],
            spooler_job_name=res["spooler_job_name"], lease_expires_at=res["lease_expires_at"],
            document=s.DocumentAccess(download_url=download_url, sha256=doc["sha256"],
                                      byte_size=doc["bytes"], page_count=doc["pages"]),
            options=s.PrintOptions(copies=res["options"]["copies"], color=res["options"]["color"], duplex=res["options"]["duplex"],
                                   page_range=res["options"]["page_range"]))

    @agent.post("/attempts/{attempt_id}/renew", response_model=s.LeaseResponse, operation_id="renewLease")
    def renew(attempt_id: UUID, body: s.RenewRequest, x_device_id: UUID = Header(...), x_device_secret: str = Header(...)):
        device(x_device_id, x_device_secret)
        res = check(db.call("renew_lease", attempt_id, body.attempt_token, x_device_id, body.lease_seconds))
        return s.LeaseResponse(lease_expires_at=res["lease_expires_at"])

    @agent.post("/attempts/{attempt_id}/sent", response_model=s.AckResponse, operation_id="markSentToSpooler")
    def sent(attempt_id: UUID, body: s.AttemptAuth, x_device_id: UUID = Header(...), x_device_secret: str = Header(...)):
        device(x_device_id, x_device_secret)
        check(db.call("mark_sent", attempt_id, body.attempt_token, x_device_id))
        return s.AckResponse()

    @agent.post("/attempts/{attempt_id}/outcome", response_model=s.OutcomeResponse, operation_id="reportOutcome")
    def outcome(attempt_id: UUID, body: s.OutcomeRequest, x_device_id: UUID = Header(...), x_device_secret: str = Header(...)):
        device(x_device_id, x_device_secret)
        res = check(db.call("report_outcome", attempt_id, body.attempt_token, x_device_id, body.outcome.value, body.evidence))
        return s.OutcomeResponse(job_status=res.get("job_status") or ("needs_attention" if body.outcome.value == "uncertain" else body.outcome.value))

    # ------------------------------------------------------------ shop owner dashboard (X-Shop-Key)
    # The key is the credential of one shop login (method "link" today; phone/email later map to the same key check).
    shop = APIRouter(prefix="/v1/shop", tags=["shop-owner"], responses=ERR)

    @shop.post("/email/start", response_model=s.EmailStartResponse, status_code=202, operation_id="shopEmailStart")
    def shop_email_start(body: s.EmailStartRequest, request: Request):
        """Emails a sign-in link, but only to an address the founder registered. The answer is the same either way, so
        nobody can use this to find out which addresses are registered. That includes a provider failure: only a
        registered address can cause one, so it is logged and never shown to the caller."""
        email = body.email.strip().lower()
        h = sha256_hex(email)
        limit(request, "email-start", 5, 600)
        limit(request, "email-start-address", 3, 3600, scope=h, by_address=False)
        if db.call_scalar("shop_email_known", h):
            try:
                email_auth.send_link(email, f"{settings.web_base_url}/shop")
            except EmailAuthError:
                log.warning("sign-in email could not be sent")
        return s.EmailStartResponse(status="sent_if_registered")

    @shop.post("/email/finish", response_model=s.ShopSignedIn, operation_id="shopEmailFinish")
    def shop_email_finish(body: s.EmailFinishRequest, request: Request):
        """The shopkeeper came back from the email link with a provider token. If it proves a registered address, they get
        a normal shop key (stored only as a hash)."""
        limit(request, "email-finish", 20, 600)
        try:
            email = email_auth.verified_email(body.access_token)
        except EmailAuthError:
            raise ApiException("try_again") from None
        if not email:
            raise ApiException("unauthorized")
        key = secrets.token_hex(32)
        res = check(db.call("shop_email_login", sha256_hex(email.strip().lower()), sha256_hex(key)))
        return s.ShopSignedIn(key=key, shop_code=res["shop_code"], shop_name=res["shop_name"])

    @shop.get("/me", response_model=s.ShopMe, operation_id="shopMe")
    def shop_me(x_shop_key: str = Header(...)):
        res = check(db.call("shop_login_resolve", sha256_hex(x_shop_key)))
        return s.ShopMe(shop_code=res["shop_code"], shop_name=res["shop_name"])

    def shop_settings_view(res: dict) -> s.ShopSettings:
        rules = res.get("rules")
        try:
            validate_rules(rules)
        except PricingError:                                  # no price list yet, or one this page cannot show
            rules = None
        return s.ShopSettings(shop_code=res["shop_code"], shop_name=res["shop_name"], color_enabled=res["color_enabled"],
                              rate_card_version=res.get("rate_card_version") if rules else None,
                              bw=s.RateTable(**rules["bw"]) if rules else None,
                              color=s.RateTable(**rules["color"]) if rules else None,
                              # from migration 0026. "Available" also needs this API to have a payment service:
                              # without one the switch could only ever answer "payments_unavailable"
                              payments_available=bool(res.get("payments_available")) and payments_on,
                              online_payments=bool(res.get("online_payments")), print_mode=res.get("print_mode") or "manual",
                              payment_rail=res.get("payment_rail"), upi_vpa=res.get("upi_vpa"),
                              upi_id=res.get("upi_id"), upi_link_enabled=bool(res.get("upi_link_enabled")),
                              upi_payee_name=res.get("upi_payee_name"), auto_available=bool(res.get("auto_available")),
                              payments_can_be_set_up=payments_on)

    @shop.get("/settings", response_model=s.ShopSettings, operation_id="shopSettings")
    def shop_settings(x_shop_key: str = Header(...)):
        return shop_settings_view(check(db.call("shop_settings", sha256_hex(x_shop_key))))

    @shop.post("/settings", response_model=s.ShopSettings, operation_id="shopSettingsUpdate")
    def shop_settings_update(body: s.ShopSettingsUpdate, request: Request, x_shop_key: str = Header(...)):
        """The shopkeeper renames the shop, says whether it prints in colour, and sets its prices. New prices are a
        new version of the price list; a price a customer has already been shown stays as it was shown."""
        limit(request, "shop-settings", 30, 600)
        if (body.bw is None) != (body.color is None):         # a price list is always both tables
            raise ApiException("invalid_request")
        name = None if body.shop_name is None else body.shop_name.strip()
        if name is not None and not name:
            raise ApiException("invalid_request")
        rules = None
        if body.bw is not None:
            rules = {"bw": body.bw.model_dump(), "color": body.color.model_dump()}
            try:
                validate_rules(rules)
            except PricingError:
                raise ApiException("invalid_items") from None
        if body.upi_id is not None or body.upi_link_enabled is not None:
            upi_id = None if body.upi_id is None else body.upi_id.strip().lower()
            if upi_id and not UPI_ID_RE.fullmatch(upi_id):
                raise ApiException("invalid_request")
            check(db.call("shop_upi_update", sha256_hex(x_shop_key), upi_id, body.upi_link_enabled))
        args = [sha256_hex(x_shop_key), name, body.color_enabled, rules]
        if body.online_payments is not None or body.print_mode is not None:
            # the two newer arguments are sent only when asked for, so every other change still works on a database
            # without migration 0026
            if body.online_payments and not payments_on:
                raise ApiException("payments_unavailable")
            args += [body.online_payments, body.print_mode.value if body.print_mode else None]
        return shop_settings_view(check(db.call("shop_settings_update", *args)))

    @shop.post("/payments/upi", response_model=s.ShopSettings, operation_id="shopSetUpi")
    def shop_set_upi(body: s.ShopUpiSetup, request: Request, x_shop_key: str = Header(...)):
        """The shopkeeper types the shop's UPI ID (or changes it). That is the whole set-up for being paid by UPI."""
        # The payment service keeps the UPI ID that is used; the shop's record keeps what it accepted, to show back.
        limit(request, "shop-upi", 10, 600)
        if not payments_on:
            raise ApiException("payments_unavailable")
        upi, payee = body.upi_id.strip().lower(), body.payee_name.strip()
        if not UPI_ID.fullmatch(upi):                         # refused here, before anything is sent anywhere
            raise ApiException("invalid_upi_id")
        if not payee:
            raise ApiException("invalid_request")
        key_hash = sha256_hex(x_shop_key)
        mine = check(db.call("shop_settings", key_hash))
        if not mine.get("shop_id"):                           # a database without the UPI part of migration 0026
            raise ApiException("payments_unavailable")
        try:
            merchant = finflow.upsert_merchant(external_ref=str(mine["shop_id"]), display_name=mine["shop_name"],
                                               upi_vpa=upi, upi_payee_name=payee)
        except FinFlowError as exc:
            if exc.code == "invalid_upi_id":
                raise ApiException("invalid_upi_id") from None
            log.error("the payment service could not set up a shop")
            raise ApiException("payments_unavailable") from None
        return shop_settings_view(check(db.call("shop_payment_setup", key_hash, merchant.id, merchant.rail,
                                                merchant.upi_vpa or upi, merchant.upi_payee_name or payee)))

    @shop.get("/pair/{pair_code}", response_model=s.ShopPairLookup, operation_id="shopPairLookup")
    def shop_pair_lookup(pair_code: str, x_shop_key: str = Header(...)):
        res = check(db.call("shop_pair_lookup", sha256_hex(x_shop_key), pair_code))
        return s.ShopPairLookup(display_name=res["display_name"], expired=res["expired"], approved=res["approved"], shop_name=res["shop_name"])

    @shop.post("/pair/approve", response_model=s.ShopPairApproved, operation_id="shopPairApprove")
    def shop_pair_approve(body: s.ShopPairApproveRequest, x_shop_key: str = Header(...)):
        res = check(db.call("shop_pair_approve", sha256_hex(x_shop_key), body.pair_code))
        return s.ShopPairApproved(device_id=res["device_id"], display_name=res["display_name"])

    @shop.get("/devices", response_model=s.ShopDeviceList, operation_id="shopDevices")
    def shop_devices(x_shop_key: str = Header(...)):
        res = check(db.call("shop_devices", sha256_hex(x_shop_key)))
        return s.ShopDeviceList(devices=[s.ShopDevice(device_id=d["device_id"], name=d["name"], last_seen_at=d["last_seen_at"], revoked=d["revoked"]) for d in res["devices"]])

    @shop.post("/devices/{device_id}/revoke", status_code=204, operation_id="shopDeviceRevoke")
    def shop_device_revoke(device_id: UUID, x_shop_key: str = Header(...)):
        check(db.call("shop_device_revoke", sha256_hex(x_shop_key), device_id))
        return Response(status_code=204)

    # ------------------------------------------------------------ intake connectors (docs/INTAKE_DESIGN.md, app/intake.py)
    # WhatsApp gets replies (H-26, G-47): sent to the number in the incoming message, held in memory for this request
    # only, when the message is under 23 h 50 min old and was not seen before. Generic channels never get replies.
    # Nothing here logs a body, a caption, a name, a number, a token or a URL.
    intake_router = APIRouter(prefix="/v1/intake", tags=["intake"], responses=ERR)

    async def read_capped(request: Request, cap: int) -> Optional[bytes]:
        """The raw body, or None when it is larger than `cap` (stops reading as soon as it is)."""
        declared = request.headers.get("content-length")
        if declared is not None and declared.isdigit() and int(declared) > cap:
            return None
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > cap:
                return None
        return bytes(body)

    @app.get("/v1/pay/{order_id}", response_model=s.PayInfo, operation_id="payInfo", responses=ERR, tags=["customer"])
    def pay_info(order_id: str, request: Request, response: Response):
        """What the optional "Pay ₹X" page shows (H-33): the shop, the pickup code and, only while the shop has its
        UPI link switched on and the order is open, its UPI ID, the price and the upi:// link. Nothing is recorded."""
        limit(request, "pay-page", 60, 600)
        try:
            oid = str(uuid.UUID(order_id))
        except ValueError:
            raise ApiException("order_not_found") from None
        res = check(db.call("order_pay_info", oid))
        response.headers["Cache-Control"] = "no-store"
        upi_id, total = res.get("upi_id"), res.get("total_paise")
        show = bool(res["open"] and upi_id and total)
        return s.PayInfo(shop_name=res["shop_name"], pickup_code=res["pickup_code"], open=res["open"],
                         upi_id=upi_id if show else None, total_paise=total if show else None,
                         upi_uri=upi.pay_uri(upi_id, res["shop_name"], total, res["pickup_code"]) if show else None)

    @app.get("/v1/intake/whatsapp", include_in_schema=False)
    def whatsapp_verify(request: Request):
        """Meta's webhook check: echo hub.challenge when hub.verify_token is ours."""
        if not settings.whatsapp_enabled:
            return Response(status_code=404)
        q = request.query_params
        token = q.get("hub.verify_token", "")
        if q.get("hub.mode") == "subscribe" and token and \
                hmac.compare_digest(sha256_hex(token), sha256_hex(settings.whatsapp_verify_token)):
            return PlainTextResponse(q.get("hub.challenge", ""))
        return Response(status_code=403)

    @app.post("/v1/intake/whatsapp", include_in_schema=False)
    async def whatsapp_webhook(request: Request):
        """WhatsApp Cloud API notifications. The signature is checked on the raw body before anything is parsed.
        200 for everything handled or ignored; 503 only for a temporary failure, so Meta sends it again."""
        if not settings.whatsapp_enabled:
            return Response(status_code=404)
        body = await read_capped(request, ik.MAX_WEBHOOK_BYTES)
        if body is None:
            return Response(status_code=413)
        if not ik.valid_signature(settings.whatsapp_app_secret, body, request.headers.get("x-hub-signature-256")):
            return Response(status_code=401)
        try:
            payload = json.loads(body)
        except ValueError:
            return Response(status_code=400)

        messages = ik.whatsapp_messages(payload)
        if not messages:                              # delivery statuses (sent/delivered/read), alerts: no database
            log.info("whatsapp webhook: %s", ik.webhook_summary(payload, None))
            return JSONResponse({"status": "ok"})

        def handle() -> bool:
            transient = False
            log.info("whatsapp webhook: %s", ik.webhook_summary(payload, None))   # each message looks up its channel below
            try:
                ik.expire_due(db, storage)                # unconfirmed drafts and held files past their time (H-26)
            except Exception as exc:                      # the messages still come first
                log.error("cleanup before webhook failed: %s", type(exc).__name__)
            for m in messages:
                try:
                    channel = intake.channel_for_phone_number(m.phone_number_id)
                    if channel is None:
                        log.warning("whatsapp message for a number with no channel")
                        continue
                    if m.type in ("interactive", "button"):      # Confirm / Change / Cancel
                        out = intake.tap(channel[0], m.message_id, m.sender, m.button_id)
                    elif m.type == "text":
                        out = intake.text(channel[0], m.message_id, m.sender, m.text, channel_shop=channel[1])
                    elif m.type != "document" or (m.mime_type or "").split(";")[0].strip().lower() != "application/pdf" \
                            or not m.media_id:
                        out = intake.ignore(channel[0], m.message_id, "not_pdf" if m.type == "document" else f"type_{m.type}"[:40],
                                            reply=ik.TEXT_NOT_PDF if m.type in ik.MEDIA_TYPES else None)
                    else:
                        out = intake.process(ik.Incoming(
                            channel_id=channel[0], shop_code=channel[1], source="whatsapp", message_id=m.message_id,
                            fetch=lambda cap, mid=m.media_id: media.fetch(mid, cap), sender_ref=m.sender,
                            sender_name=m.profile_name, note=m.caption, file_name=m.file_name))
                except ik.TRANSIENT_ERRORS:
                    transient = True                      # the others are recorded; their retry is a duplicate
                    continue
                replier.send_all(m.phone_number_id, m.sender, out.replies, m.timestamp)
            return transient

        if await run_in_threadpool(handle):
            e = CATALOG["try_again"]
            return JSONResponse(status_code=e.http_status, content={"error": {"code": e.code, "message": e.message}},
                                headers={"Retry-After": "30"})
        return JSONResponse({"status": "ok"})

    @intake_router.post("/generic", response_model=s.IntakeResult, operation_id="intakeGeneric", openapi_extra={
        "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
            "type": "object", "required": ["file", "message_id"],
            "properties": {
                "file": {"type": "string", "format": "binary", "description": "The PDF (at most 25 MB)"},
                "message_id": {"type": "string", "maxLength": 200, "description": "The caller's own unique id for this message; a repeated id makes nothing new"},
                "sender_name": {"type": "string", "description": "Shown to the shopkeeper (first 40 characters)"},
                "sender_ref": {"type": "string", "description": "Phone number or address; only its last 4 characters are kept"},
                "note": {"type": "string", "description": "Caption; simple settings are read from it (\"2 copies\", \"colour\", \"both sides\", \"pages 1-5\"); shown verbatim (200 characters)"}}}}}}})
    async def intake_generic(request: Request, x_intake_token: str = Header(...)):
        """Any other service (an email bot, Twilio, n8n, ...) sends one PDF with the channel's token. Same pipeline as
        WhatsApp: the job waits for the shopkeeper's approval. 503 means try again with the same message_id."""
        channel = await run_in_threadpool(intake.channel_for_token, x_intake_token)
        if channel is None:
            raise ApiException("unauthorized")
        body = await read_capped(request, settings.max_upload_bytes + 65_536)
        if body is None:
            raise ApiException("file_too_large")
        try:
            fields = ik.parse_multipart(body, request.headers.get("content-type", ""))
            text = {k: v[0].decode("utf-8") for k, v in fields.items() if k != "file"}
        except (ValueError, UnicodeDecodeError):
            raise ApiException("invalid_request") from None
        message_id = (text.get("message_id") or "").strip()
        if not message_id or len(message_id) > 200 or "file" not in fields:
            raise ApiException("invalid_request")
        check_text(text)
        data, file_name = fields["file"]
        try:
            out = await run_in_threadpool(intake.process, ik.Incoming(
                channel_id=channel[0], shop_code=channel[1], source="intake", message_id=message_id,
                fetch=lambda cap: data, sender_ref=text.get("sender_ref"), sender_name=text.get("sender_name"),
                note=text.get("note"), file_name=file_name))
        except ik.Transient:
            raise ApiException("try_again") from None
        return s.IntakeResult(result=out.result, reason=out.reason, order_short_code=out.order_short_code)

    app.include_router(intake_router)
    app.include_router(shop)
    app.include_router(customer)
    app.include_router(agent)

    # ------------------------------------------------------------ development storage (local backend only)
    if isinstance(storage, LocalStorage):
        @app.put("/v1/dev-storage/{key:path}", include_in_schema=False)
        async def dev_put(key: str, request: Request, exp: int, max: int, sig: str):
            if not storage.verify("PUT", key, exp, max, sig):
                raise ApiException("unauthorized")
            declared = request.headers.get("content-length")
            if declared is not None and int(declared) > max:
                raise ApiException("file_too_large")
            body = await request.body()
            if len(body) > max:
                raise ApiException("file_too_large")
            storage.write(key, body)
            return Response(status_code=200)

        @app.get("/v1/dev-storage/{key:path}", include_in_schema=False)
        async def dev_get(key: str, exp: int, max: int, sig: str):
            if not storage.verify("GET", key, exp, max, sig):
                raise ApiException("unauthorized")
            data = storage.read(key, 26_214_400)
            if data is None:
                raise ApiException("document_not_found")
            return Response(content=data, media_type="application/pdf")

    # ------------------------------------------------------------ the payment service's messages to us
    if payments_on:                                           # with no payment service configured the route does not exist
        @app.post("/v1/webhooks/finflow", include_in_schema=False)
        async def finflow_webhook(request: Request):
            """No customer or device credential: the signature over the raw bytes is the credential."""
            declared = request.headers.get("content-length")
            if declared is not None and declared.isdigit() and int(declared) > 65_536:
                return Response(status_code=413)
            raw = await request.body()
            status = await run_in_threadpool(finflow_event, raw, request.headers.get("x-finflow-signature", ""),
                                             request.headers.get("x-finflow-event-id", ""))
            return Response(status_code=status, headers={"Retry-After": "30"} if status == 503 else None)

    # ------------------------------------------------------------ Razorpay's messages to us (test mode)
    if razorpay_on:
        @app.post("/v1/webhooks/razorpay", include_in_schema=False)
        async def razorpay_webhook(request: Request, background: BackgroundTasks):
            """No credential but the signature over the raw bytes (X-Razorpay-Signature)."""
            declared = request.headers.get("content-length")
            if declared is not None and declared.isdigit() and int(declared) > 262_144:
                return Response(status_code=413)
            raw = await request.body()
            status, shop = await run_in_threadpool(razorpay_event, raw, request.headers.get("x-razorpay-signature", ""),
                                                   request.headers.get("x-razorpay-event-id", ""))
            if shop:
                waker.send(shop)                              # the paid request reaches the shop's computer now
            if status == 200:
                prepaid_tell_soon(background)
            return Response(status_code=status, headers={"Retry-After": "30"} if status == 503 else None)

    # ------------------------------------------------------------ development payment page (pretend backend only)
    if isinstance(finflow, FakeFinFlow):
        finflow.deliver = finflow_event

        @app.get("/v1/dev-finflow/checkout/{intent_id}", include_in_schema=False)
        def dev_checkout(intent_id: str):
            try:
                intent = finflow.get_intent(intent_id)
            except FinFlowError:
                raise ApiException("order_not_found") from None
            back = html.escape(finflow.return_url(intent_id) or "", quote=True)
            if intent.status != "created":
                return checkout_page(intent.amount_paise, f"<p>This test payment is closed ({html.escape(intent.status)}).</p>"
                                                          f"<p><a href=\"{back}\">Back to the order</a></p>")
            here = f"/v1/dev-finflow/checkout/{html.escape(intent.id, quote=True)}"
            if intent.rail == "upi_direct":                   # no money moves here: only the customer's word
                return checkout_page(intent.amount_paise,
                                     f"<p>Paying to {html.escape(finflow.paying_to(intent_id) or '')}. This page stands in for "
                                     "the payment service while AutoPrint is being built.</p>"
                                     f"<form method=\"post\" action=\"{here}/claimed\"><button>I have paid (test)</button></form>"
                                     f"<p><a href=\"{back}\">Back to the order</a></p>")
            return checkout_page(intent.amount_paise,
                                 "<p>This page stands in for the payment service while AutoPrint is being built.</p>"
                                 f"<form method=\"post\" action=\"{here}/pay\"><button>Pay (test)</button></form>"
                                 f"<form method=\"post\" action=\"{here}/fail\"><button class=\"quiet\">Fail (test)</button></form>")

        @app.post("/v1/dev-finflow/checkout/{intent_id}/{action}", include_in_schema=False)
        def dev_checkout_act(intent_id: str, action: str):
            back = finflow.return_url(intent_id)
            if back is None or action not in ("pay", "fail", "claimed"):
                raise ApiException("order_not_found")
            {"pay": finflow.capture, "fail": finflow.fail, "claimed": finflow.claim}[action](intent_id)
            finflow.flush()                                   # the message goes through the same code as a real one
            return RedirectResponse(back, status_code=303)    # coming back proves nothing: the order page asks the server

    def require_maintenance_token(token: str) -> None:
        if not settings.maintenance_token or not hmac.compare_digest(
                sha256_hex(token), sha256_hex(settings.maintenance_token)):
            raise ApiException("unauthorized")

    @app.post("/v1/internal/maintenance", include_in_schema=False)
    def maintenance(x_maintenance_token: str = Header("")):
        """Called by a scheduler (free GitHub Actions cron) on hosts with no background thread."""
        require_maintenance_token(x_maintenance_token)
        out = run_maintenance_once(db, storage, finflow)
        out["prepaid_messages"] = prepaid_tell()
        return out

    @app.post("/v1/internal/migrate", include_in_schema=False)
    def migrate(x_maintenance_token: str = Header("")):
        """Applies pending repo migration files. Needed because the database port is not reachable from the
        founder's network; the deployed API can reach it. Runs repo files only, never request input."""
        require_maintenance_token(x_maintenance_token)
        from app.migrate import apply_pending
        return apply_pending(settings.database_url)

    @app.get("/v1/internal/status", include_in_schema=False)
    def internal_status(x_maintenance_token: str = Header("")):
        """Founder tool: which repo migration files are applied to this database and which are still pending.
        Read-only; applies nothing."""
        require_maintenance_token(x_maintenance_token)
        from app.migrate import migration_status
        out = {"contract_version": s.CONTRACT_VERSION, "api_version": API_VERSION, **migration_status(db)}
        if settings.whatsapp_enabled:                 # one Graph call, only when the founder asks
            try:
                row = db.one("SELECT external_id FROM ap.intake_channels WHERE kind = 'whatsapp_cloud' AND enabled "
                             "ORDER BY created_at LIMIT 1")
            except Exception:                         # a database without 0023
                row = None
            out["whatsapp"] = replier.check(row[0]) if row else {"token": "unknown", "message": "no WhatsApp channel yet"}
        return out

    @app.post("/v1/internal/shop", include_in_schema=False)
    def provision_shop(body: dict, x_maintenance_token: str = Header("")):
        """Founder tool: creates a shop (if the code is new) and/or publishes a new rate card version, in one transaction.
        Needed because the database port is not reachable from the founder PC."""
        _json, _re = json, re
        require_maintenance_token(x_maintenance_token)
        check_text(body)
        code, name, rules = str(body.get("code", "")).strip().upper(), str(body.get("name", "")).strip(), body.get("rules")
        if not _re.fullmatch(r"[A-Z]{3}[0-9]{3}", code):
            raise ApiException("shop_not_found")
        if rules is not None:
            try:
                validate_rules(rules)
            except PricingError as e:
                raise ApiException(e.code) from None

        def work(cur):
            cur.execute("SELECT id FROM ap.shops WHERE code = %s FOR UPDATE", (code,))
            row = cur.fetchone()
            created = row is None
            if created:
                if not (1 <= len(name) <= 80):
                    raise ApiException("invalid_items")
                cur.execute("INSERT INTO ap.shops (code, name) VALUES (%s, %s) RETURNING id", (code, name))
                row = cur.fetchone()
            version = None
            if rules is not None:
                cur.execute("SELECT COALESCE(max(version), 0) + 1 FROM ap.rate_cards WHERE shop_id = %s", (row[0],))
                version = cur.fetchone()[0]
                cur.execute("UPDATE ap.rate_cards SET retired_at = now() WHERE shop_id = %s AND retired_at IS NULL", (row[0],))
                cur.execute("INSERT INTO ap.rate_cards (shop_id, version, rules) VALUES (%s, %s, %s::jsonb)", (row[0], version, _json.dumps(rules)))
            return {"code": code, "created": created, "rate_card_version": version}

        return db.transaction(work)

    @app.post("/v1/internal/shop-email", include_in_schema=False)
    def register_shop_email(body: dict, x_maintenance_token: str = Header("")):
        """Founder tool: allow (or stop allowing) an email address to sign in to a shop dashboard."""
        require_maintenance_token(x_maintenance_token)
        email = str(body.get("email", "")).strip().lower()
        if "@" not in email or len(email) > 254:
            raise ApiException("invalid_items")
        h = sha256_hex(email)
        if body.get("remove"):
            check(db.call("shop_email_remove", h))
            return {"removed": True}
        check(db.call("shop_email_add", str(body.get("shop_code", "")), h, str(body.get("label", "owner"))[:80]))
        return {"registered": True}

    @app.get("/v1/internal/whoami", include_in_schema=False)
    def whoami(request: Request, x_maintenance_token: str = Header("")):
        """Shows which caller address headers the app sees, so the rate limiter can be checked behind the host."""
        require_maintenance_token(x_maintenance_token)
        h = request.headers
        return {"x_forwarded_for": h.get("x-forwarded-for"), "x_real_ip": h.get("x-real-ip"), "x_vercel_forwarded_for": h.get("x-vercel-forwarded-for"),
                "client_host": request.client.host if request.client else None}

    @app.post("/v1/internal/purge", include_in_schema=False)
    def purge_order(body: dict, x_maintenance_token: str = Header("")):
        """Deletes the uploaded documents of one order now (a customer asked for it). The order, job and event records stay,
        without any file. Refused while a job could still print (approved or printing) or wait for approval.

        A 4-character order code is reused once its order has ended, so a shop can have several orders with the same
        code inside 30 days. Only ONE order is ever purged per call: the most recent, unless "which" picks an older
        one (1 = most recent, 2 = the one before, ...). The answer lists every match with its time so the founder can
        see whether the right one was taken."""
        require_maintenance_token(x_maintenance_token)
        shop_code, short = str(body.get("shop_code", "")).strip().upper(), str(body.get("order", "")).strip().upper()
        which = body.get("which", 1)
        if not isinstance(which, int) or isinstance(which, bool) or which < 1:
            raise ApiException("invalid_request")
        orders = db.rows(
            "SELECT o.id, o.created_at, o.status::text FROM ap.orders o JOIN ap.shops s ON s.id = o.shop_id "
            "WHERE s.code = %s AND o.short_code = %s AND o.access_until > now() - interval '30 days' "
            "ORDER BY o.created_at DESC, o.id", (shop_code, short))
        if not orders or which > len(orders):
            raise ApiException("order_not_found")
        ids = [orders[which - 1][0]]
        live = db.one("SELECT count(*) FROM ap.jobs WHERE order_id = ANY(%s) AND status::text IN "
                      "('awaiting_payment', 'awaiting_approval', 'approved', 'printing')", (ids,))[0]
        if live:
            raise ApiException("not_actionable")
        # only this order's files; delete_after is set too, so the normal cleanup finishes the job if a delete fails here
        due = db.rows("UPDATE ap.documents SET delete_after = now() WHERE order_id = ANY(%s) AND deleted_at IS NULL RETURNING id, object_key", (ids,))
        n = 0
        for document_id, key in due:
            storage.delete(key)
            db.one("SELECT ap.mark_document_deleted(%s)", (document_id,))
            n += 1
        # a deletion request also removes who sent it: the WhatsApp/intake name with the last 4 digits, the caption, and
        # the confirmed draft that made the order (its sender hash and caption). Its object was the document's, deleted above.
        db.one("WITH o AS (UPDATE ap.orders SET sender_label = NULL, sender_note = NULL WHERE id = ANY(%s) RETURNING 1), "
               "d AS (DELETE FROM ap.intake_drafts WHERE order_id = ANY(%s) RETURNING 1) SELECT 1", (ids, ids))
        remaining = db.one("SELECT count(*) FROM ap.documents WHERE order_id = ANY(%s) AND deleted_at IS NULL", (ids,))[0]
        return {"orders_matched": len(orders), "purged": which, "documents_deleted_now": n, "documents_remaining": remaining,
                "matches": [{"which": i, "created_at": o[1], "status": o[2], "purged_now": i == which}
                            for i, o in enumerate(orders, start=1)]}

    def report_timezone(tz: str) -> str:
        """Hours and days in the report are shown in this time zone. Checked by asking the database, never trusted."""
        if not re.fullmatch(r"[A-Za-z0-9_+\-]{1,32}(/[A-Za-z0-9_+\-]{1,32}){0,2}", tz):
            raise ApiException("invalid_request")
        try:
            db.one("SELECT now() AT TIME ZONE %s", (tz,))
        except psycopg2.DataError:
            raise ApiException("invalid_request") from None
        return tz

    @app.get("/v1/internal/report/{shop_code}", include_in_schema=False)
    def shop_report(shop_code: str, hours: int = 24, days: Optional[int] = None, tz: str = "Asia/Kolkata",
                    x_maintenance_token: str = Header("")):
        """Founder visibility for one shop: pilot metrics from the job tables and the events table (outcomes, rates,
        duplicate signs, step timings, busiest hours, computers). No document names, no customer data. Read-only.
        Window: ?hours=N or ?days=N, at most 90 days. See app/report.py for what each number means."""
        require_maintenance_token(x_maintenance_token)
        window = hours if days is None else max(1, min(days, 90)) * 24
        with db.statement_timeout(REPORT_STATEMENT_TIMEOUT_MS):
            result = reports.shop_report(db, shop_code.strip().upper(), window, report_timezone(tz), settings.agent_online_seconds)
        if result is None:
            raise ApiException("shop_not_found")
        return result

    @app.get("/v1/internal/shops", include_in_schema=False)
    def list_shops(tz: str = "Asia/Kolkata", x_maintenance_token: str = Header("")):
        """Founder tool: every shop in one row (switched on or off, computer online or last seen, jobs today, jobs that
        need a look). Read-only."""
        require_maintenance_token(x_maintenance_token)
        with db.statement_timeout(REPORT_STATEMENT_TIMEOUT_MS):
            return {"shops": reports.shops_overview(db, report_timezone(tz), settings.agent_online_seconds)}

    @app.get("/v1/internal/shop/{shop_code}/rates", include_in_schema=False)
    def shop_rates(shop_code: str, x_maintenance_token: str = Header("")):
        """Founder tool: the price list a shop is using now, exactly as stored (also for a shop that is switched off)."""
        require_maintenance_token(x_maintenance_token)
        row = db.one(
            "SELECT s.code, s.name, s.is_active, r.version, r.rules, r.created_at, "
            "(SELECT count(*) FROM ap.rate_cards x WHERE x.shop_id = s.id) "
            "FROM ap.shops s LEFT JOIN ap.rate_cards r ON r.shop_id = s.id AND r.retired_at IS NULL WHERE s.code = %s",
            (shop_code.strip().upper(),))
        if row is None:
            raise ApiException("shop_not_found")
        if row[3] is None:
            raise ApiException("no_rate_card")
        return {"shop": {"code": row[0], "name": row[1], "is_active": row[2]}, "version": row[3], "rules": row[4],
                "published_at": row[5], "versions_published": row[6]}

    @app.post("/v1/internal/shop-update", include_in_schema=False)
    def update_shop(body: dict, x_maintenance_token: str = Header("")):
        """Founder tool: switch a shop on or off, rename it, and/or set how it is paid, in one transaction.

        Off means: customers are told the shop is not taking orders, no new order can be started, and the shopkeeper's
        dashboard link stops working. The shop computer keeps showing and printing what was already sent. Nothing is
        deleted, and switching back on restores everything. The change is written to the events table (no names).

        Payment (migration 0026): "finflow_merchant_id" links the shop's own payment account (null unlinks it, which
        also switches online payments off and the print mode back to manual), "payment_rail" says how that account is
        paid ("verified" when a link does not say; "upi_direct" for a shop paid straight to its UPI ID, which a
        shopkeeper normally sets up himself on the dashboard), "online_payments" switches them on or off, "print_mode"
        is "manual" or "auto". The rules are those of the database: online payments need a linked account, and "auto"
        needs online payments on the verified rail. The account id is never written to the events table."""
        require_maintenance_token(x_maintenance_token)
        check_text(body)
        code = str(body.get("code", "")).strip().upper()
        active, name = body.get("is_active"), body.get("name")
        relink, merchant = "finflow_merchant_id" in body, body.get("finflow_merchant_id")
        online, mode, rail = body.get("online_payments"), body.get("print_mode"), body.get("payment_rail")
        if active is not None and not isinstance(active, bool):
            raise ApiException("invalid_request")
        if name is not None:
            name = str(name).strip()
            if not (1 <= len(name) <= 80) or "\x00" in name:
                raise ApiException("invalid_request")
        if merchant is not None:
            if not isinstance(merchant, str) or not (1 <= len(merchant.strip()) <= 100):
                raise ApiException("invalid_request")
            merchant = merchant.strip()
        if (online is not None and not isinstance(online, bool)) or mode not in (None, "manual", "auto") \
                or rail not in (None, "upi_direct", "verified"):
            raise ApiException("invalid_request")
        payment = relink or online is not None or mode is not None or rail is not None
        if active is None and name is None and not payment:
            raise ApiException("invalid_request")
        if online and not payments_on:                        # customers would be asked to pay with nowhere to pay
            raise ApiException("payments_unavailable")

        def work(cur):
            cur.execute("SELECT id, name, is_active FROM ap.shops WHERE code = %s FOR UPDATE", (code,))
            row = cur.fetchone()
            if row is None:
                raise ApiException("shop_not_found")
            shop_id, old_name, old_active = row
            new_name = old_name if name is None else name
            new_active = old_active if active is None else active
            changed = {"renamed": new_name != old_name, "is_active_changed": new_active != old_active}
            pay = {}
            if payment:                                       # these columns are read only when asked for (no 0026, no columns)
                cur.execute("SELECT finflow_merchant_id, online_payments, print_mode, payment_rail FROM ap.shops WHERE id = %s", (shop_id,))
                old = cur.fetchone()
                new_merchant = merchant if relink else old[0]
                # a rail belongs to a linked account: a new link is "verified" unless it says otherwise, no link has none
                new_rail = None if new_merchant is None else rail or (None if relink else old[3]) or "verified"
                new_online = online if online is not None else bool(old[1] and new_merchant is not None)
                new_mode = mode if mode is not None else (old[2] if new_online and new_rail == "verified" else "manual")
                if (new_online and new_merchant is None) or (new_mode == "auto" and not (new_online and new_rail == "verified")) \
                        or (rail is not None and new_merchant is None):
                    raise ApiException("invalid_request")
                pay = {"payments_linked": new_merchant is not None, "online_payments": new_online, "print_mode": new_mode,
                       "payment_rail": new_rail}
                changed["payments_changed"] = (new_merchant, new_online, new_mode, new_rail) != tuple(old)
            if any(changed.values()):
                cur.execute("UPDATE ap.shops SET name = %s, is_active = %s WHERE id = %s", (new_name, new_active, shop_id))
                if changed.get("payments_changed"):
                    # the UPI ID shown back to the shopkeeper belongs to a upi_direct account only
                    cur.execute("UPDATE ap.shops SET finflow_merchant_id = %s, online_payments = %s, print_mode = %s, payment_rail = %s, "
                                "upi_vpa = CASE WHEN %s = 'upi_direct' THEN upi_vpa END, "
                                "upi_payee_name = CASE WHEN %s = 'upi_direct' THEN upi_payee_name END WHERE id = %s",
                                (new_merchant, new_online, new_mode, new_rail, new_rail, new_rail, shop_id))
                cur.execute("SELECT ap.log_event('shop.updated', 'founder', NULL, %s, NULL, NULL, NULL, %s::jsonb)",
                            (shop_id, json.dumps({**changed, "is_active": new_active, **pay})))
            return {"code": code, "name": new_name, "is_active": new_active, **changed, **pay}

        return db.transaction(work)

    @app.post("/v1/internal/shop-login", include_in_schema=False)
    def issue_shop_login(body: dict, x_maintenance_token: str = Header("")):
        """Founder tool: creates (method "link") or revokes a shop login without needing the database port. The key is
        returned once and only its hash is stored. Same token as migrate; never reachable by customers or shops.
        Revoking is by label within ONE shop: labels such as "owner" repeat across shops."""
        require_maintenance_token(x_maintenance_token)
        shop_code, label = str(body.get("shop_code", "")).strip().upper(), str(body.get("label", "owner"))[:80]
        if body.get("revoke_label"):
            shop_row = db.one("SELECT id FROM ap.shops WHERE code = %s", (shop_code,))
            if shop_row is None:
                raise ApiException("shop_not_found")
            n = db.one("WITH r AS (UPDATE ap.shop_logins SET revoked_at = now() WHERE shop_id = %s AND label = %s AND revoked_at IS NULL RETURNING 1) "
                       "SELECT count(*) FROM r", (shop_row[0], str(body["revoke_label"])[:80]))[0]
            return {"revoked": n}
        key = secrets.token_hex(32)
        res = check(db.call("shop_login_create", shop_code, "link", sha256_hex(key), label))
        return {"login_id": res["login_id"], "key": key}

    # ------------------------------------------------------------ founder: intake channels (scripts/ap_remote.py intake-*)
    @app.post("/v1/internal/intake-channel", include_in_schema=False)
    def intake_channel_add(body: dict, x_maintenance_token: str = Header("")):
        """Adds a WhatsApp number (kind "whatsapp_cloud", Meta's phone_number_id) or a new generic channel (kind
        "generic"), tied to a shop, or with no shop_code to none: then it routes each file by shop code (H-25).
        For a generic channel the server makes the token, returns it once and stores its hash."""
        require_maintenance_token(x_maintenance_token)
        check_text(body)
        kind, label = str(body.get("kind", "")), body.get("label")
        shop_code = None if body.get("shop_code") in (None, "") else str(body["shop_code"])
        label = None if label is None else str(label)[:80]
        token = None
        if kind == "whatsapp_cloud":
            res = check(db.call("intake_channel_add", shop_code, kind, str(body.get("phone_number_id", "")).strip(), None, label))
        elif kind == "generic":
            token = ik.new_generic_token()
            res = check(db.call("intake_channel_add", shop_code, kind, None, sha256_hex(token), label))
        else:
            raise ApiException("invalid_request")
        return {"channel_id": res["channel_id"], "shop_code": res["shop_code"], "kind": kind, **({"token": token} if token else {})}

    @app.get("/v1/internal/intake-channels", include_in_schema=False)
    def intake_channel_list(shop: Optional[str] = None, x_maintenance_token: str = Header("")):
        """Every intake channel (or one shop's), without secrets, with the last 7 days' counts: accepted, held (routed
        after hold, still waiting, expired with no code), code texts and ignored."""
        require_maintenance_token(x_maintenance_token)
        return {"channels": check(db.call("intake_channel_list", shop))["channels"]}

    @app.post("/v1/internal/intake-channel/{channel_id}/disable", include_in_schema=False)
    def intake_channel_disable(channel_id: UUID, x_maintenance_token: str = Header("")):
        require_maintenance_token(x_maintenance_token)
        check(db.call("intake_channel_disable", channel_id))
        return {"channel_id": str(channel_id), "enabled": False}

    @app.get("/health", tags=["platform"], operation_id="health")
    def health():
        return {"status": "live", "contract_version": s.CONTRACT_VERSION}

    @app.get("/health/ready", tags=["platform"], operation_id="healthReady")
    def health_ready():
        ok = db.ping()
        return JSONResponse(status_code=200 if ok else 503, content={"status": "ready" if ok else "not_ready", "database": "ok" if ok else "failed"})

    return app
