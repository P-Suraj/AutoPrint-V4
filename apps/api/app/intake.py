"""Orders that arrive from WhatsApp and other services (intake connectors). Design: docs/INTAKE_DESIGN.md.

A connector (the WhatsApp Cloud API webhook, or the generic endpoint any other service can call) hands one message to
`Intake.process`. The pipeline is the website's, step for step and with the same SQL functions:
download (size-limited), validate_pdf, create the order, register the document, store the file, finalize, quote
(settings read from the caption), submit, wake the shop. The job then waits for the shopkeeper's approval like every
other job. AutoPrint never replies to the sender.

Rules:
  * a message id is recorded before any work (ap.intake_claim); a message id seen before makes nothing new, so a
    retried webhook never makes a second job
  * only PDFs become jobs; anything else is recorded as ignored with a reason, never with its body
  * a claim left "processing" by a process that died before it made an order is taken again after 5 minutes
    (ap.intake_claim); one with an order never is
  * a temporary failure (database, storage, the media server) is raised as `Transient`: the connector answers 5xx so
    the sender retries, and the claim is released first unless a job was already made (then it stays, and a retry
    is a duplicate: a job is never made twice)
  * the full phone number is never stored or logged: kept are the profile name (40 characters), the last 4 digits,
    and a keyed hash (the rate limiter's secret) used only to limit one sender
  * nothing here logs a body, a caption, a name, a number, a token or a URL: only result and reason codes
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import unicodedata
import uuid
from dataclasses import dataclass, field
from typing import Callable, Optional

import httpx
import psycopg2

from app.db import Database, PoolBusy, sha256_hex
from app.pdf_validation import PdfRejected, validate_pdf
from app.pricing import MAX_COPIES, PricingError, price_job, validate_rules

log = logging.getLogger("autoprint.intake")
# httpx logs every request's full URL at INFO. The media URL is a signed link: keep it out of the logs even if a host
# turns INFO logging on.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

GRAPH_BASE = "https://graph.facebook.com/v21.0"
MAX_WEBHOOK_BYTES = 1_000_000          # a WhatsApp notification is a few kilobytes of JSON; the file is fetched apart
SENDER_LIMIT = (20, 3600)              # files per sender per hour
SHOP_LIMIT = (300, 3600)               # files per shop per hour from all intake channels together
NAME_CHARS = 40
NOTE_CHARS = 200


class Transient(Exception):
    """Storage, database or media server could not be reached. The connector answers 5xx so the sender retries."""


class Ignore(Exception):
    """This message cannot become a job. `reason` is a short code that is stored and returned (never the body)."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


TRANSIENT_ERRORS = (Transient, psycopg2.OperationalError, psycopg2.InterfaceError, PoolBusy, httpx.HTTPError)


# ------------------------------------------------------------------ caption
@dataclass(frozen=True)
class Caption:
    copies: int = 1
    color: bool = False
    duplex: bool = False
    page_range: Optional[str] = None      # as read from the caption, e.g. "1-5" or "3,5-7"; checked against the file later


_NUM = r"[0-9]{1,6}"
_RANGE = rf"{_NUM}(?:\s*-\s*{_NUM})?(?:\s*,\s*{_NUM}(?:\s*-\s*{_NUM})?)*"
_PAGES_RE = re.compile(rf"(?<![a-z])(?:pages?|pgs?|pp|p)\.?\s*[:#]?\s*({_RANGE})(?![0-9])")
_COPIES_RES = (
    re.compile(r"(?<![0-9])([0-9]{1,3})\s*(?:copies|copy|sets|set|prints|print|nos|no)(?![a-z])"),
    re.compile(r"(?:copies|copy|sets|set)\s*[:=]?\s*([0-9]{1,3})(?![0-9])"),
    re.compile(r"(?<![0-9a-z])([0-9]{1,3})\s*[x×\*](?![a-z0-9])"),
    re.compile(r"(?<![0-9a-z])[x×\*]\s*([0-9]{1,3})(?![0-9])"),
)
_COLOR_RE = re.compile(r"(?<![a-z])(?:colou?r(?:ed)?|colou?rful)(?![a-z])")
_NOT_COLOR_RE = re.compile(r"(?<![a-z])(?:no|not|without|non)[\s-]+colou?r|black\s*(?:and|&|n)\s*white|(?<![a-z])b\s*[/&]?\s*w(?![a-z])|"
                           r"(?<![a-z])(?:mono(?:chrome)?|grey\s*scale|gray\s*scale|greyscale|grayscale)(?![a-z])")
_DUPLEX_RE = re.compile(r"both\s*sides?|double[\s-]*sided?|duplex|back\s*(?:to|2|-)\s*back|front\s*(?:and|&|n)\s*back|"
                        r"(?<![a-z])(?:two|2)[\s-]*sided?(?![a-z])")
_WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def parse_caption(text: Optional[str]) -> Caption:
    """Reads simple print settings from a message caption. Anything not understood keeps its default: 1 copy, black
    and white, one side, all pages. The caption is shown to the shopkeeper verbatim, so a wrong reading is visible."""
    if not text:
        return Caption()
    t = unicodedata.normalize("NFKC", text).lower()
    t = re.sub(r"[‐-―−]", "-", t)                       # dashes of every kind
    t = re.sub(r"([0-9])\s*(?:to|till|upto|up to)\s*([0-9])", r"\1-\2", t)

    page_range = None
    m = _PAGES_RE.search(t)
    if m:
        page_range = re.sub(r"\s+", "", m.group(1))
        t = t[:m.start()] + " " + t[m.end():]                         # its numbers are not copies

    duplex = bool(_DUPLEX_RE.search(t))
    t_no_duplex = _DUPLEX_RE.sub(" ", t)                               # "2 sided" is not two copies

    copies = 1
    words = re.sub(r"(?<![a-z])(one|two|three|four|five|six|seven|eight|nine|ten)(?=\s*(?:copies|copy|sets|set|prints)(?![a-z]))",
                   lambda w: str(_WORD_NUMBERS[w.group(1)]), t_no_duplex)
    for rx in _COPIES_RES:
        c = rx.search(words)
        if c:
            n = int(c.group(1))
            if 1 <= n <= MAX_COPIES:
                copies = n
            break

    color = bool(_COLOR_RE.search(t)) and not _NOT_COLOR_RE.search(t)
    return Caption(copies=copies, color=color, duplex=duplex, page_range=page_range)


# ------------------------------------------------------------------ sender
def clean_text(value: Optional[str], limit: int, keep_newlines: bool = False) -> Optional[str]:
    """Drops control characters (and NUL, which PostgreSQL cannot store) and cuts to `limit` characters."""
    if not value:
        return None
    out = []
    for ch in str(value):
        cat = unicodedata.category(ch)
        if ch == "\n" and keep_newlines:
            out.append(ch)
        elif cat in ("Cc", "Cs", "Co", "Cn") or ch in "  ":
            out.append(" ")
        else:
            out.append(ch)
    text = re.sub(r"[ \t]+", " ", "".join(out)).strip()
    return text[:limit].strip() or None


def last4(ref: Optional[str]) -> Optional[str]:
    """The last 4 characters of a phone number or address, digits only when it is a number."""
    if not ref:
        return None
    digits = re.sub(r"[^0-9]", "", ref)
    if len(digits) >= 4:
        return digits[-4:]
    tail = clean_text(ref, 10_000)
    return tail[-4:] if tail else None


def sender_label(name: Optional[str], ref: Optional[str]) -> Optional[str]:
    """What the shopkeeper sees: "Profile name ··1234" (name cut to 40 characters)."""
    n = clean_text(name, NAME_CHARS)
    tail = last4(ref)
    if n and tail:
        return f"{n} ··{tail}"
    if tail:
        return f"··{tail}"
    return n


def sender_hash(secret: str, ref: str) -> str:
    """Keyed hash of the sender, for the limiter only. The number itself is never stored."""
    norm = re.sub(r"[^0-9]", "", ref) or ref.strip().lower()
    return hmac.new(secret.encode(), f"intake-sender|{norm}".encode(), hashlib.sha256).hexdigest()


# ------------------------------------------------------------------ WhatsApp
def valid_signature(app_secret: str, body: bytes, header: Optional[str]) -> bool:
    """X-Hub-Signature-256: "sha256=" + HMAC-SHA256 of the raw body with the Meta app secret."""
    if not header or not header.startswith("sha256=") or not app_secret:
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[len("sha256="):].strip().lower())


@dataclass
class WhatsAppMessage:
    phone_number_id: str
    message_id: str
    sender: str                  # the sender's number (wa_id): used for the label and the limiter hash, never stored
    profile_name: Optional[str]
    type: str
    media_id: Optional[str] = None
    mime_type: Optional[str] = None
    file_name: Optional[str] = None
    caption: Optional[str] = None


def whatsapp_messages(payload: dict) -> list[WhatsAppMessage]:
    """The messages in a WhatsApp Cloud API notification. Status updates (sent, delivered, read) are left out."""
    out: list[WhatsAppMessage] = []
    if not isinstance(payload, dict):
        return out
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for change in entry.get("changes") or []:
            value = change.get("value") if isinstance(change, dict) else None
            if not isinstance(value, dict):
                continue
            pnid = str((value.get("metadata") or {}).get("phone_number_id") or "")
            names = {}
            for c in value.get("contacts") or []:
                if isinstance(c, dict):
                    names[str(c.get("wa_id") or "")] = (c.get("profile") or {}).get("name")
            for m in value.get("messages") or []:
                if not isinstance(m, dict) or not m.get("id") or not pnid:
                    continue
                sender = str(m.get("from") or "")
                kind = str(m.get("type") or "unknown")
                doc = m.get("document") if kind == "document" and isinstance(m.get("document"), dict) else {}
                out.append(WhatsAppMessage(
                    phone_number_id=pnid, message_id=str(m["id"]), sender=sender,
                    profile_name=names.get(sender) or (next(iter(names.values())) if len(names) == 1 else None),
                    type=kind, media_id=str(doc.get("id")) if doc.get("id") else None,
                    mime_type=str(doc.get("mime_type") or "") or None, file_name=doc.get("filename"),
                    caption=doc.get("caption")))
    return out


class WhatsAppMedia:
    """Downloads a media file: GET the media id on the Graph API (with the access token) for its URL, then GET that
    URL with the same token. `transport` lets tests answer without the network."""

    def __init__(self, access_token: str, transport: Optional[httpx.BaseTransport] = None, timeout: float = 20.0):
        self._http = httpx.Client(headers={"Authorization": f"Bearer {access_token}"}, transport=transport,
                                  timeout=httpx.Timeout(timeout, connect=5.0), follow_redirects=False)

    def fetch(self, media_id: str, max_bytes: int) -> bytes:
        if not re.fullmatch(r"[0-9]{1,40}", media_id or ""):
            raise Ignore("media_unavailable")
        r = self._http.get(f"{GRAPH_BASE}/{media_id}")
        if r.status_code in (400, 404, 410):
            raise Ignore("media_unavailable")             # expired or unknown media: retrying will not help
        if r.status_code >= 300:
            # 401/403 is a wrong or expired access token: a configuration problem, not the customer's. Answering 5xx
            # makes Meta retry for days, so the message arrives once the founder fixes the token.
            log.warning("whatsapp media lookup refused: HTTP %s", r.status_code)
            raise Transient()
        info = r.json()
        url = info.get("url") if isinstance(info, dict) else None
        if not isinstance(url, str) or not url.startswith("https://"):
            raise Ignore("media_unavailable")
        size = info.get("file_size")
        if isinstance(size, int) and size > max_bytes:
            raise Ignore("file_too_large")
        with self._http.stream("GET", url) as d:
            if d.status_code in (400, 404, 410):
                raise Ignore("media_unavailable")
            if d.status_code >= 300:
                log.warning("whatsapp media download refused: HTTP %s", d.status_code)
                raise Transient()
            data = bytearray()
            for chunk in d.iter_bytes():
                data += chunk
                if len(data) > max_bytes:
                    raise Ignore("file_too_large")
            return bytes(data)

    def close(self) -> None:
        self._http.close()


# ------------------------------------------------------------------ generic endpoint
def parse_multipart(body: bytes, content_type: str) -> dict[str, tuple[bytes, Optional[str]]]:
    """A multipart/form-data body as {field name: (bytes, file name or None)}. The first part of each name wins.
    Written here so the API needs no extra package; raises ValueError for anything malformed."""
    m = re.search(r'boundary="?([^";,\s]{1,200})"?', content_type or "", re.I)
    if not content_type.lower().startswith("multipart/form-data") or not m:
        raise ValueError("not multipart")
    delimiter = b"\r\n--" + m.group(1).encode("latin-1")
    chunks = (b"\r\n" + body).split(delimiter)
    if len(chunks) < 3:
        raise ValueError("no parts")
    fields: dict[str, tuple[bytes, Optional[str]]] = {}
    for chunk in chunks[1:]:
        if chunk.startswith(b"--"):
            break                                          # the closing delimiter
        line_end = chunk.find(b"\r\n")
        if line_end < 0:
            raise ValueError("bad part")
        head, sep, content = chunk[line_end + 2:].partition(b"\r\n\r\n")
        if not sep:
            raise ValueError("bad part")
        disposition = ""
        for h in head.decode("utf-8", "replace").split("\r\n"):
            k, _, v = h.partition(":")
            if k.strip().lower() == "content-disposition":
                disposition = v
        name = re.search(r'(?<![a-z*])name="([^"]*)"', disposition, re.I)
        if not name:
            continue
        filename = re.search(r'filename="([^"]*)"', disposition, re.I)
        fields.setdefault(name.group(1), (content, filename.group(1) if filename else None))
    return fields


# ------------------------------------------------------------------ the pipeline
@dataclass
class Incoming:
    channel_id: str
    shop_code: str
    source: str                                   # 'whatsapp' or 'intake' (ap.orders.source)
    message_id: str
    fetch: Callable[[int], bytes]                 # returns the file (at most max_bytes) or raises Ignore / a transient error
    sender_ref: Optional[str] = None              # phone number or address: last 4 kept, hashed for the limiter, never stored
    sender_name: Optional[str] = None
    note: Optional[str] = None                    # the caption, shown to the shopkeeper verbatim (200 characters)
    file_name: Optional[str] = None


@dataclass
class Outcome:
    result: str                                   # accepted | duplicate | ignored
    reason: Optional[str] = None
    order_short_code: Optional[str] = None


@dataclass
class _Progress:
    order_id: Optional[str] = None
    short_code: Optional[str] = None
    submitted: bool = False


class Intake:
    def __init__(self, db: Database, storage, waker, limiter_secret: str, max_upload_bytes: int):
        self.db, self.storage, self.waker = db, storage, waker
        self.secret = limiter_secret
        self.max_bytes = max_upload_bytes

    # -- channels ------------------------------------------------------------
    def channel_for_phone_number(self, phone_number_id: str) -> Optional[tuple[str, str]]:
        row = self.db.one("SELECT c.id, s.code FROM ap.intake_channels c JOIN ap.shops s ON s.id = c.shop_id "
                          "WHERE c.kind = 'whatsapp_cloud' AND c.external_id = %s AND c.enabled", (phone_number_id,))
        return (str(row[0]), row[1]) if row else None

    def channel_for_token(self, token: str) -> Optional[tuple[str, str]]:
        row = self.db.one("SELECT c.id, s.code FROM ap.intake_channels c JOIN ap.shops s ON s.id = c.shop_id "
                          "WHERE c.kind = 'generic' AND c.token_hash = %s AND c.enabled", (sha256_hex(token),))
        return (str(row[0]), row[1]) if row else None

    def ignore(self, channel_id: str, message_id: str, reason: str) -> Outcome:
        """Records a message that is not a job (a text, a photo, a Word file). Seen before: a duplicate."""
        if not self.db.call_scalar("intake_claim", channel_id, message_id):
            return Outcome("duplicate")
        self.db.one("SELECT ap.intake_record(%s, %s, 'ignored', %s, NULL)", (channel_id, message_id, reason))
        log.info("intake ignored %s", reason)
        return Outcome("ignored", reason)

    # -- one message ---------------------------------------------------------
    def process(self, msg: Incoming) -> Outcome:
        if not self.db.call_scalar("intake_claim", msg.channel_id, msg.message_id):
            row = self.db.one("SELECT o.short_code FROM ap.intake_messages m LEFT JOIN ap.orders o ON o.id = m.order_id "
                              "WHERE m.channel_id = %s AND m.message_id = %s", (msg.channel_id, msg.message_id[:200]))
            return Outcome("duplicate", order_short_code=row[0] if row else None)
        progress = _Progress()
        try:
            try:
                self._work(msg, progress)
                outcome = Outcome("accepted", order_short_code=progress.short_code)
            except Ignore as exc:
                outcome = Outcome("ignored", exc.reason)
        except TRANSIENT_ERRORS as exc:
            if progress.submitted:                    # the job exists: never release, a retry must be a duplicate
                self._record_quietly(msg, Outcome("accepted"), progress)
                return Outcome("accepted", order_short_code=progress.short_code)
            log.error("intake failed for now (%s); the sender will retry", type(exc).__name__)
            try:
                self.db.call_scalar("intake_release", msg.channel_id, msg.message_id)
            except Exception as release_exc:          # the claim stays "processing": the retry is answered duplicate
                log.error("intake claim not released: %s", type(release_exc).__name__)
            raise Transient() from None
        except Exception as exc:                      # a bug: record it, so the sender does not retry for days
            log.error("intake error %s", type(exc).__name__)
            outcome = Outcome("accepted", order_short_code=progress.short_code) if progress.submitted \
                else Outcome("ignored", "internal_error")
        self._record_quietly(msg, outcome, progress)
        log.info("intake %s %s %s", msg.source, outcome.result, outcome.reason or "-")
        return outcome

    def _record_quietly(self, msg: Incoming, outcome: Outcome, progress: _Progress) -> None:
        try:
            self.db.one("SELECT ap.intake_record(%s, %s, %s, %s, %s)",
                        (msg.channel_id, msg.message_id, outcome.result, outcome.reason, progress.order_id))
        except Exception as exc:                      # the claim stays "processing", which still blocks a second job
            log.error("intake result not recorded: %s", type(exc).__name__)

    def _hit(self, bucket: str, limit: tuple[int, int]) -> bool:
        try:
            return bool(self.db.call_scalar("rate_hit", bucket, limit[1], limit[0]))
        except Exception:
            log.exception("rate limiter failed; allowing the message")
            return True

    def _work(self, msg: Incoming, p: _Progress) -> None:
        db = self.db
        if msg.sender_ref and not self._hit(sender_hash(self.secret, msg.sender_ref)[:40], SENDER_LIMIT):
            raise Ignore("rate_limited")
        if not self._hit(sha256_hex(f"{self.secret}|intake-shop|{msg.shop_code}")[:40], SHOP_LIMIT):
            raise Ignore("rate_limited")

        data = msg.fetch(self.max_bytes)
        if not data:
            raise Ignore("upload_missing")
        if len(data) > self.max_bytes:
            raise Ignore("file_too_large")
        try:
            info = validate_pdf(data)
        except PdfRejected as exc:
            raise Ignore(exc.code) from None

        rate = db.one("SELECT r.id, r.rules, s.color_enabled FROM ap.shops s JOIN ap.rate_cards r ON r.shop_id = s.id "
                      "WHERE s.code = %s AND r.retired_at IS NULL", (msg.shop_code,))
        if rate is None:
            raise Ignore("no_rate_card")
        rate_id, rules, color_enabled = rate
        try:
            validate_rules(rules)
        except PricingError:
            raise Ignore("no_rate_card") from None

        wanted = parse_caption(msg.note)
        color = wanted.color and bool(color_enabled)          # colour asked at a shop without colour: black and white
        try:
            price = price_job(page_count=info.page_count, copies=wanted.copies, color=color, duplex=wanted.duplex,
                              page_range=wanted.page_range, rules=rules)
        except PricingError:                                  # a range the file does not have: every page
            price = price_job(page_count=info.page_count, copies=wanted.copies, color=color, duplex=wanted.duplex,
                              page_range=None, rules=rules)

        res = db.call("intake_create_order", msg.shop_code, sha256_hex(secrets.token_hex(32)), msg.source,
                      sender_label(msg.sender_name, msg.sender_ref), clean_text(msg.note, NOTE_CHARS, keep_newlines=True),
                      msg.channel_id, msg.message_id)
        self._ok(res)
        p.order_id, p.short_code = res["order_id"], res["short_code"]

        key = f"orders/{p.order_id}/{uuid.uuid4().hex}.pdf"
        name = clean_text(msg.file_name, 255) or ("whatsapp.pdf" if msg.source == "whatsapp" else "document.pdf")
        doc = db.call("register_document", p.order_id, name, len(data), key)
        self._ok(doc)
        self.storage.write(key, data)
        self._ok(db.call("finalize_document", doc["document_id"], hashlib.sha256(data).hexdigest(), len(data), info.page_count))
        item = {"document_id": str(doc["document_id"]), "copies": wanted.copies, "color": color, "duplex": wanted.duplex,
                "page_range": price.page_range, "selected_pages": price.selected_pages,
                "printed_sides": price.printed_sides, "amount_paise": price.amount_paise}
        quote = db.call("create_quote", p.order_id, [item], price.amount_paise, rate_id)
        self._ok(quote)
        sub = db.call("submit_order", p.order_id, quote["quote_id"])
        self._ok(sub)
        p.submitted = True
        self.waker.send(msg.shop_code)

    @staticmethod
    def _ok(res: dict) -> None:
        code = res.get("result")
        if code == "ok":
            return
        if code == "try_again":
            raise Transient()
        if code == "shop_not_accepting" and res.get("reason") == "queue_full":
            raise Ignore("queue_full")
        if code == "shop_not_found":                          # ap.create_order says this for a shop that is switched off
            raise Ignore("shop_not_accepting")
        raise Ignore(str(code or "internal_error")[:60])


# ------------------------------------------------------------------ founder commands (shared by the API and ap_admin.py)
def new_generic_token() -> str:
    """A generic channel's token. Shown once to the founder; only its SHA-256 is stored."""
    return "apin_" + secrets.token_hex(32)
