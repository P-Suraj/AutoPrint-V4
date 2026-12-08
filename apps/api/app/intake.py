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

One AutoPrint number (H-25, G-46; docs/INTAKE_DESIGN.md "Update 3 Dec 2026"): a channel with no shop routes each PDF
by shop code: the one valid code in its caption, else the sender's current shop (set for 1 hour by a text with exactly
one valid code). No usable code: the file is validated, stored and held 1 hour (ap.intake_held, no order); a valid
code from the same sender in that hour releases the held files to that shop as normal jobs, oldest first (`release`,
one locked transaction per file, so two deliveries never make two jobs); after the hour the cleanup (`expire_held`)
deletes the object and records expired_no_code. Channels tied to a shop ignore codes, as before.

WhatsApp conversation with confirmation (H-26, G-47; docs/INTAKE_DESIGN.md "Update 3 Dec 2026 (H-26, G-47)"): on a
WhatsApp channel a PDF with a known shop becomes a draft (ap.intake_drafts), never a job; the sender gets a summary with
Confirm / Change / Cancel buttons whose ids carry the draft id. Confirm moves pending|changing -> confirmed in one
locked statement and makes the order in the same transaction, so two taps never make two jobs. Every method returns the
replies in `Outcome.replies`; the webhook sends them (WhatsAppSender) to the number in the incoming message, only when
that message is fresh (`fresh`, under 23 h 50 min) and was not seen before. Generic channels never get replies and keep
the direct-job flow. Unconfirmed drafts expire (`expire_drafts`) 1 hour after the last prompt, at most 24 hours.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from typing import Callable, Optional

import httpx
import psycopg2
import psycopg2.extras

from app.db import Database, PoolBusy, check_text, sha256_hex
from app.pdf_validation import PdfRejected, validate_pdf
from app.pricing import MAX_COPIES, PricingError, format_rupees, price_job, validate_rules
from app import upi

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
HELD_PER_SENDER = 20                   # files one sender may have held (no shop code yet) on one channel
DRAFTS_PER_SENDER = 20                 # open WhatsApp drafts one sender may have on one channel
REPLY_WINDOW_SECONDS = 23 * 3600 + 50 * 60   # WhatsApp: free-form replies only inside 24 h; Meta retries for 7 days
MEDIA_TYPES = frozenset({"image", "video", "audio", "document", "sticker"})   # answered "PDF files only"

# ------------------------------------------------------------------ what AutoPrint says on WhatsApp (H-26, G-47)
TEXT_SHOP_SET = "You're printing at *{shop}*. Send your PDF. You can add settings like: 2 copies colour both sides pages 1-5."
TEXT_BAD_CODE = "We couldn't find shop {code}. Check the code on the shop's poster (3 letters and 3 numbers)."
TEXT_TWO_CODES = "Please send one shop code at a time. Check the code on the shop's poster (3 letters and 3 numbers)."
TEXT_NO_SHOP = "Send the shop code from the poster (like ABC123), then your PDF."
TEXT_SEND_PDF = "Send your PDF to print at *{shop}*."
TEXT_HELD = "Got your PDF. Which shop? Send the code from the poster (like ABC123)."
TEXT_NOT_PDF = "We can only print PDF files. Please send your file as a PDF."
TEXT_SENT = "Sent to *{shop}*. Your code is *{code}*: show it and pay at the counter."
TEXT_PAY_LINK = "Or pay {amount} now by UPI: {link}"      # only when the shop switched the UPI link on (H-33)
# Shops where customers pay online first (H-35, Razorpay test mode). The order reaches the shop only once paid.
TEXT_PREPAID = ("Pay {amount} to send your print to *{shop}*: {link}\n"
                "Your code is *{code}*. The link works for 20 minutes. The shop gets your print as soon as you have paid.")
TEXT_PREPAID_FAILED = ("We couldn't open the payment just now, so nothing was sent to *{shop}*. "
                       "Please send your PDF again in a few minutes.")
PREPAID_TEXTS = {   # sent by the API when something changes, while the number is kept (H-37)
    "paid": "Paid {amount}. Your print is now with *{shop}*. Your code is *{code}*: show it when you collect.",
    "expired": "Your payment link for *{shop}* has expired, so nothing was sent and no money was taken. "
               "Send your PDF again to start over.",
    "refunded": "Your print at *{shop}* (code *{code}*) was not made, so {amount} has been refunded to you. "
                "It can take 5 to 7 working days to show in your account.",
    "refund_failed": "Your print at *{shop}* (code *{code}*) was not made, but the automatic refund of {amount} did not go "
                     "through. Please reply to this message and we will return your money.",
}
TEXT_ALREADY = "Already sent to *{shop}*. Your code is *{code}*."
TEXT_CHANGE = "Type your settings, for example: 2 copies colour both sides pages 1-5"
TEXT_UNDERSTOOD = "Here is what we understood:"
TEXT_CANCELLED = "Cancelled. Nothing was sent to the shop."
TEXT_EXPIRED = "That file has expired. Please send it again."
TEXT_TOO_LARGE = "This file is too large ({mb} MB at most). Please send a smaller PDF."
TEXT_FILE_FAILED = "Something went wrong with this file. Please send it again."
FILE_REPLIES = {
    "not_pdf": TEXT_NOT_PDF,
    "file_not_pdf": TEXT_NOT_PDF,
    "pdf_unreadable": "We couldn't open this PDF. Please send another PDF.",
    "pdf_encrypted": "This PDF is locked with a password. Please send a PDF without a password.",
    "media_unavailable": "We couldn't download this file. Please send it again.",
    "upload_missing": "We couldn't download this file. Please send it again.",
    "rate_limited": "You have sent many files in the last hour. Please try again later.",
    "drafts_full": "You have many files waiting. Tap Confirm or Cancel on them first.",
    "held_full": "You have many files waiting. Send the code from the poster (like ABC123) first.",
    "no_rate_card": "This shop has not set its prices yet. Please ask at the counter.",
    "shop_not_accepting": "This shop is not taking orders right now. Please try again later.",
}
TEXT_CONFIRM_FAILED = "Something went wrong. Please tap Confirm again."
CONFIRM_FAILED = {                     # the draft stays pending: Confirm can be tapped again until it expires
    "rate_limited": "*{shop}* is busy right now. Please tap Confirm again in a few minutes.",
    "queue_full": "*{shop}* has too many prints waiting. Please tap Confirm again in a few minutes.",
    "shop_not_accepting": "*{shop}* is not taking orders right now. Please try again later.",
    "no_rate_card": "*{shop}* has not set its prices yet. Please ask at the counter.",
}
BUTTONS = (("c", "Confirm"), ("h", "Change"), ("x", "Cancel"))      # reply ids "ap:<letter>:<draft uuid>"
_BUTTON_RE = re.compile(r"ap:([chx]):([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")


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


# ------------------------------------------------------------------ shop codes (H-25, G-46)
# 3 letters and 3 digits, any case, optionally with one space or dash between them, as a word on its own.
_CODE_RE = re.compile(r"(?<![0-9A-Za-z])([A-Za-z]{3})[ \-\u2010-\u2015\u2212]?([0-9]{3})(?![0-9A-Za-z])")


def code_candidates(text: Optional[str]) -> list[str]:
    """Everything in the text shaped like a shop code, upper case, without the space or dash ("abc-123" -> ABC123)."""
    return [(m.group(1) + m.group(2)).upper() for m in _CODE_RE.finditer(text)] if text else []


def pick_code(text: Optional[str], valid: set[str]) -> tuple[Optional[str], Optional[str]]:
    """(the shop code, the text without it). Only codes in `valid` count; two different valid codes give no code.
    Every valid code is cut out of the text, so its digits are never read as pages or copies; anything else that
    merely looks like a code stays (it may be "pgs 123")."""
    if not text:
        return None, text
    spans, found = [], []
    for m in _CODE_RE.finditer(text):
        c = (m.group(1) + m.group(2)).upper()
        if c in valid:
            spans.append(m.span())
            found.append(c)
    if not spans:
        return None, text
    out = text
    for a, b in reversed(spans):
        out = out[:a] + " " + out[b:]
    out = re.sub(r"[ \t]{2,}", " ", out).strip() or None
    return (found[0] if len(set(found)) == 1 else None), out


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
    sender: str = field(repr=False)   # the sender's number (wa_id): used for the label and the hashes, never stored
    profile_name: Optional[str] = field(repr=False)
    type: str = "unknown"
    media_id: Optional[str] = None
    mime_type: Optional[str] = None
    file_name: Optional[str] = None
    caption: Optional[str] = field(default=None, repr=False)
    text: Optional[str] = field(default=None, repr=False)   # a text message's body: read for a shop code, never kept
    timestamp: Optional[str] = None                          # when the customer sent it (Unix seconds, as Meta sends it)
    button_id: Optional[str] = None                          # a reply button's id ("ap:c:<draft id>")


def webhook_summary(payload, channel_for) -> str:
    """One safe line about a webhook: its fields, message types, status updates and whether the receiving number has
    a channel. No numbers, names or text (the receiving id is shown only by its last 3 digits)."""
    parts = []
    try:
        for entry in (payload or {}).get("entry") or []:
            for change in entry.get("changes") or []:
                value = change.get("value") or {}
                pnid = str((value.get("metadata") or {}).get("phone_number_id") or "")
                types = [str(m.get("type")) for m in value.get("messages") or [] if isinstance(m, dict)]
                statuses = [str(x.get("status")) for x in value.get("statuses") or [] if isinstance(x, dict)]
                errors = [str(e.get("code")) for e in value.get("errors") or [] if isinstance(e, dict)]
                for x in value.get("statuses") or []:
                    errors += [str(e.get("code")) for e in (x.get("errors") or []) if isinstance(e, dict)]
                known = "-" if channel_for is None else ("channel" if channel_for(pnid) else "NO CHANNEL") if pnid else "no number"
                parts.append(f"field={change.get('field')} to=..{pnid[-3:]} ({known}) messages={types or 0} "
                             f"statuses={statuses or 0}" + (f" errors={errors}" if errors else ""))
    except Exception as exc:                          # a summary must never break the webhook
        return f"unreadable ({type(exc).__name__})"
    return "; ".join(parts) or "no entries"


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
                button_id = None
                if kind == "interactive" and isinstance(m.get("interactive"), dict):
                    reply = m["interactive"].get("button_reply")
                    button_id = reply.get("id") if isinstance(reply, dict) else None
                elif kind == "button" and isinstance(m.get("button"), dict):
                    button_id = m["button"].get("payload")
                out.append(WhatsAppMessage(
                    phone_number_id=pnid, message_id=str(m["id"]), sender=sender,
                    profile_name=names.get(sender) or (next(iter(names.values())) if len(names) == 1 else None),
                    type=kind, media_id=str(doc.get("id")) if doc.get("id") else None,
                    mime_type=str(doc.get("mime_type") or "") or None, file_name=doc.get("filename"),
                    caption=doc.get("caption"),
                    text=(m.get("text") or {}).get("body") if kind == "text" and isinstance(m.get("text"), dict) else None,
                    timestamp=str(m.get("timestamp")) if m.get("timestamp") is not None else None,
                    button_id=str(button_id)[:200] if button_id else None))
    return out


def fresh(timestamp: Optional[str], now: Optional[float] = None) -> bool:
    """True when a message sent at `timestamp` (Unix seconds) may still get a free-form reply: under 23 h 50 min old.
    No timestamp, or one that cannot be read: no reply."""
    try:
        sent = int(str(timestamp).strip())
    except (TypeError, ValueError):
        return False
    return (time.time() if now is None else now) - sent < REPLY_WINDOW_SECONDS


@dataclass
class Reply:
    """One message AutoPrint sends back. draft_id: an interactive message with the three buttons for that draft.
    context: the incoming message id it quotes."""
    text: str = field(repr=False)
    draft_id: Optional[str] = None
    context: Optional[str] = None


def meta_error(r) -> tuple[str, str]:
    """Meta's error code and message from a failed Graph call, safe to log: digit runs of 6 or more (phone numbers,
    ids) are masked and the text is cut. Example: code=131030 "Recipient phone number not in allowed list"."""
    try:
        err = (r.json() or {}).get("error") or {}
    except ValueError:
        return "-", "(no JSON)"
    detail = (err.get("error_data") or {}).get("details") if isinstance(err.get("error_data"), dict) else None
    text = " | ".join(str(x) for x in (err.get("message"), detail) if x)
    text = re.sub(r"\d{6,}", "<n>", text)[:200]
    code = str(err.get("code", "-")) + (f"/{err['error_subcode']}" if err.get("error_subcode") else "")
    return code, f'"{text}"'


class WhatsAppSender:
    """Sends replies with the Cloud API (POST /{phone_number_id}/messages), with the same access token as the media
    download. `transport` lets tests answer without the network. Logs reason codes only: never the number, the text
    or the token. A failure is logged and swallowed: it never fails the webhook and the work is never repeated."""

    def __init__(self, access_token: str, transport: Optional[httpx.BaseTransport] = None, timeout: float = 10.0):
        self._http = httpx.Client(headers={"Authorization": f"Bearer {access_token}"}, transport=transport,
                                  timeout=httpx.Timeout(timeout, connect=5.0), follow_redirects=False)

    def check(self, phone_number_id: str) -> dict:
        """Can this token SEND from the number? For the founder's status command only (one Graph call).
        Reading the number is not enough: on 4 Dec 2026 a system-user token without the WhatsApp account assigned
        could read it while every reply failed with code 10. So this posts a message with an empty recipient, which
        can never be delivered, and reads Meta's refusal: a permission error (10, 200, 3, 100/33) means no send
        access; any other refusal means Meta got past the permission check. Answers {"token": "ok"},
        {"token": "invalid"|"no_send_access"|"error", "code": "...", "message": "..."}; never the token."""
        try:
            r = self._http.post(f"{GRAPH_BASE}/{phone_number_id}/messages", json={
                "messaging_product": "whatsapp", "recipient_type": "individual", "to": "",
                "type": "text", "text": {"body": "."}})
        except httpx.HTTPError as exc:
            return {"token": "unknown", "message": type(exc).__name__}
        if r.status_code < 300:
            return {"token": "ok"}
        code, msg = meta_error(r)
        if code.startswith("190"):
            state = "invalid"
        elif code.split("/")[0] in ("10", "200", "3") or code == "100/33":
            state = "no_send_access"
        elif r.status_code == 400:
            return {"token": "ok"}
        else:
            state = "error"
        return {"token": state, "http": r.status_code, "code": code, "message": msg.strip('"')}

    @staticmethod
    def payload(to: str, reply: Reply) -> dict:
        body: dict = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to}
        if reply.context:
            body["context"] = {"message_id": reply.context}
        if reply.draft_id:
            body["type"] = "interactive"
            body["interactive"] = {"type": "button", "body": {"text": reply.text[:1024]}, "action": {"buttons": [
                {"type": "reply", "reply": {"id": f"ap:{k}:{reply.draft_id}", "title": title}} for k, title in BUTTONS]}}
        else:
            body["type"] = "text"
            body["text"] = {"body": reply.text[:4096], "preview_url": False}
        return body

    def send(self, phone_number_id: str, to: str, reply: Reply) -> bool:
        if not re.fullmatch(r"[0-9]{1,40}", phone_number_id or "") or not re.fullmatch(r"[0-9]{5,20}", to or ""):
            log.warning("whatsapp reply not sent: bad_recipient")
            return False
        r = None
        for attempt in (1, 2):                        # one quick second try for a brief network or Meta hiccup
            try:
                r = self._http.post(f"{GRAPH_BASE}/{phone_number_id}/messages", json=self.payload(to, reply))
            except httpx.HTTPError as exc:
                if attempt == 2:
                    log.warning("whatsapp reply not sent: %s", type(exc).__name__)
                    return False
                time.sleep(0.4)
                continue
            if r.status_code in (429, 500, 502, 503, 504) and attempt == 1:
                time.sleep(0.4)
                continue
            break
        if r.status_code >= 300:
            code, msg = meta_error(r)
            log.warning("whatsapp reply not sent: HTTP %s code=%s %s", r.status_code, code, msg)
            return False
        log.info("whatsapp reply sent: %s", "buttons" if reply.draft_id else "text")
        return True

    def send_all(self, phone_number_id: str, to: str, replies: list[Reply], timestamp: Optional[str]) -> int:
        """Sends each reply in order when the incoming message is fresh; returns how many were sent."""
        if not replies:
            return 0
        if not fresh(timestamp):
            log.info("whatsapp reply skipped: outside_window")
            return 0
        sent = 0
        for reply in replies:
            try:
                sent += self.send(phone_number_id, to, reply)
            except Exception as exc:                   # never fail the webhook over a reply
                log.error("whatsapp reply not sent: %s", type(exc).__name__)
        return sent

    def close(self) -> None:
        self._http.close()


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
    shop_code: Optional[str]                      # None: the channel has no shop; the file is routed by shop code (H-25)
    source: str                                   # 'whatsapp' or 'intake' (ap.orders.source)
    message_id: str
    fetch: Callable[[int], bytes]                 # returns the file (at most max_bytes) or raises Ignore / a transient error
    sender_ref: Optional[str] = field(default=None, repr=False)   # number or address: last 4 kept, hashed, never stored
    sender_name: Optional[str] = field(default=None, repr=False)
    note: Optional[str] = field(default=None, repr=False)         # the caption, shown to the shopkeeper (200 characters)
    file_name: Optional[str] = field(default=None, repr=False)


@dataclass
class Outcome:
    result: str                                   # accepted | duplicate | ignored | held | draft | reply
    reason: Optional[str] = None
    order_short_code: Optional[str] = None
    replies: list[Reply] = field(default_factory=list)   # WhatsApp only; the webhook sends them (never for a duplicate)


@dataclass
class _Progress:
    order_id: Optional[str] = None
    short_code: Optional[str] = None
    submitted: bool = False
    held: bool = False                            # the file is stored and recorded as held
    draft_id: Optional[str] = None                # WhatsApp: the file is stored as a draft (recorded as 'draft')
    summary: Optional[str] = None


class _HeldIgnore(Exception):
    """A held file that cannot become a job at the shop its code named (rate limit, queue full, shop off...)."""

    def __init__(self, held_id, reason: str, message_id: Optional[str] = None, source: Optional[str] = None):
        super().__init__(reason)
        self.held_id, self.reason, self.message_id, self.source = held_id, reason, message_id, source


def _fn(cur, fn: str, *args):
    """ap.<fn>(args) on a cursor inside a transaction; its jsonb result as a dict."""
    check_text(args)
    marks = ", ".join(["%s"] * len(args))
    cur.execute(f"SELECT ap.{fn}({marks})", [psycopg2.extras.Json(a) if isinstance(a, (dict, list)) else a for a in args])
    return cur.fetchone()[0]


def _plan(rate_row, note: Optional[str], page_count: int):
    """(rate card id, the quote item without its document id, total) for a file and its caption, at one shop."""
    rate_id, item, total, _ = _plan_settings(rate_row, parse_caption(note), page_count)
    return rate_id, item, total


def _plan_settings(rate_row, wanted: Caption, page_count: int):
    """(rate card id, quote item, total, colour asked at a black-and-white shop) for these settings at one shop.
    rate_row: (rate card id or None, rules, colour enabled, ...) as _RATE_SQL answers it."""
    if rate_row is None or rate_row[0] is None:
        raise Ignore("no_rate_card")
    rate_id, rules, color_enabled = rate_row[:3]
    try:
        validate_rules(rules)
    except PricingError:
        raise Ignore("no_rate_card") from None
    color = wanted.color and bool(color_enabled)          # colour asked at a shop without colour: black and white
    try:
        price = price_job(page_count=page_count, copies=wanted.copies, color=color, duplex=wanted.duplex,
                          page_range=wanted.page_range, rules=rules)
    except PricingError:                                  # a range the file does not have: every page
        price = price_job(page_count=page_count, copies=wanted.copies, color=color, duplex=wanted.duplex,
                          page_range=None, rules=rules)
    item = {"copies": wanted.copies, "color": color, "duplex": wanted.duplex, "page_range": price.page_range,
            "selected_pages": price.selected_pages, "printed_sides": price.printed_sides, "amount_paise": price.amount_paise}
    return rate_id, item, price.amount_paise, wanted.color and not color


def prepaid_message(say: str, *, shop: str, code: str, amount_paise: Optional[int]) -> str:
    return PREPAID_TEXTS[say].format(shop=shop, code=code, amount=format_rupees(amount_paise or 0))


# customers pay online first at this shop (0026; false on a database without it)
_PREPAID_SQL = ("COALESCE((to_jsonb(s)->>'online_payments')::boolean AND to_jsonb(s)->>'finflow_merchant_id' IS NOT NULL "
                "AND to_jsonb(s)->>'payment_rail' IS NOT NULL, false)")
# (rate card id or NULL, rules, colour enabled, shop name, customers pay online first) of one shop by code
_RATE_SQL = (f"SELECT r.id, r.rules, s.color_enabled, s.name, {_PREPAID_SQL} FROM ap.shops s "
             "LEFT JOIN ap.rate_cards r ON r.shop_id = s.id AND r.retired_at IS NULL WHERE s.code = %s")


def draft_summary(shop_name: str, file_name: Optional[str], page_count: int, item: dict, total_paise: int,
                  bw_only: bool, prepaid_total: Optional[int] = None) -> str:
    """The settings summary sent with the Confirm / Change / Cancel buttons (at most 1024 characters)."""
    name = (clean_text(file_name, 80) or "Your PDF").replace("*", "")
    copies = item["copies"]
    price = (f"Price: {format_rupees(total_paise)}, pay at the counter" if prepaid_total is None else
             f"Price: {format_rupees(prepaid_total)} ({format_rupees(total_paise)} + "
             f"{format_rupees(prepaid_total - total_paise)} online payment fee), pay online after you tap Confirm")
    lines = [f"*{name}* ({page_count} page{'' if page_count == 1 else 's'})",
             f"Shop: *{shop_name}*",
             f"{copies} cop{'y' if copies == 1 else 'ies'}, {'colour' if item['color'] else 'black and white'}, "
             f"{'both sides' if item['duplex'] else 'one side'}, "
             f"{('pages ' + item['page_range']) if item['page_range'] else 'all pages'}",
             price]
    if bw_only:
        lines.append("This shop prints black and white only.")
    return "\n".join(lines)[:1024]


class Intake:
    def __init__(self, db: Database, storage, waker, limiter_secret: str, max_upload_bytes: int, pay_base_url: str = ""):
        self.db, self.storage, self.waker = db, storage, waker
        self.pay_base_url = pay_base_url
        # Razorpay prepaid orders (H-35): set by the API when the razorpay backend is on. prepaid(order_id, number,
        # channel_id) opens the payment and answers (link, price, total with fee) or None.
        self.prepaid: Optional[Callable[[str, Optional[str], str], Optional[tuple[str, int, int]]]] = None
        self.fee_bps: Optional[int] = None
        self.secret = limiter_secret
        self.max_bytes = max_upload_bytes

    # -- channels ------------------------------------------------------------
    # (channel id, shop code); the shop code is None for a channel with no shop, which routes by code (H-25).
    def channel_for_phone_number(self, phone_number_id: str) -> Optional[tuple[str, Optional[str]]]:
        row = self.db.one("SELECT c.id, s.code FROM ap.intake_channels c LEFT JOIN ap.shops s ON s.id = c.shop_id "
                          "WHERE c.kind = 'whatsapp_cloud' AND c.external_id = %s AND c.enabled", (phone_number_id,))
        return (str(row[0]), row[1]) if row else None

    def channel_for_token(self, token: str) -> Optional[tuple[str, Optional[str]]]:
        row = self.db.one("SELECT c.id, s.code FROM ap.intake_channels c LEFT JOIN ap.shops s ON s.id = c.shop_id "
                          "WHERE c.kind = 'generic' AND c.token_hash = %s AND c.enabled", (sha256_hex(token),))
        return (str(row[0]), row[1]) if row else None

    def ignore(self, channel_id: str, message_id: str, reason: str, reply: Optional[str] = None) -> Outcome:
        """Records a message that is not a job (a photo, a Word file). Seen before: a duplicate (and no reply)."""
        if not self.db.call_scalar("intake_claim", channel_id, message_id):
            return Outcome("duplicate")
        self.db.one("SELECT ap.intake_record(%s, %s, 'ignored', %s, NULL)", (channel_id, message_id, reason))
        log.info("intake ignored %s", reason)
        return Outcome("ignored", reason, replies=[Reply(reply, context=message_id)] if reply else [])

    # -- shop codes (H-25, G-46) ---------------------------------------------
    def code_in(self, text: Optional[str]) -> tuple[Optional[str], Optional[str]]:
        """(the one valid shop code in the text or None, the text without its valid codes). Valid: the shop exists
        and takes orders. Two different valid codes: None (never a guess)."""
        candidates = code_candidates(text)
        if not candidates:
            return None, text
        valid = {r[0] for r in self.db.rows("SELECT code FROM ap.shops WHERE code = ANY(%s) AND is_active",
                                            (sorted(set(candidates)),))}
        return pick_code(text, valid)

    def current_shop(self, channel_id: str, sender: Optional[str]) -> Optional[str]:
        if not sender:
            return None
        return self.db.one("SELECT ap.intake_sender_shop_get(%s, %s)", (channel_id, sender))[0]

    def shop_name(self, shop_code: Optional[str]) -> str:
        row = self.db.one("SELECT name FROM ap.shops WHERE code = %s", (shop_code,)) if shop_code else None
        return row[0] if row else "the shop"

    def _bad_code_text(self, text: Optional[str]) -> str:
        """The reply to a code that cannot be used: names the first code that is no usable shop; two usable codes at
        once get "one shop code at a time"."""
        candidates = list(dict.fromkeys(code_candidates(text)))
        valid = {r[0] for r in self.db.rows("SELECT code FROM ap.shops WHERE code = ANY(%s) AND is_active", (candidates,))}
        unknown = [c for c in candidates if c not in valid]
        return TEXT_BAD_CODE.format(code=unknown[0]) if unknown else TEXT_TWO_CODES

    def text(self, channel_id: str, message_id: str, sender_ref: Optional[str], body: Optional[str],
             channel_shop: Optional[str] = None) -> Outcome:
        """A WhatsApp text. channel_shop None: AutoPrint's own number, where a text may carry a shop code. In order:
        exactly one valid code (routed channel): it becomes the sender's shop for 1 hour, the sender's held files become
        drafts, and the sender is told the shop; a draft of this sender waiting for typed settings (Change): the text is
        read as settings for the most recent one; a code that cannot be used: the remembered shop is forgotten; anything
        else: "send your PDF" (shop known) or "send the shop code". The body is never stored or logged."""
        routed = channel_shop is None
        sender = sender_hash(self.secret, sender_ref) if sender_ref else None
        code, _ = self.code_in(body) if routed else (None, body)
        if not self.db.call_scalar("intake_claim", channel_id, message_id):
            out = Outcome("duplicate")
            if code and sender:                       # finish a release cut short (new drafts get their summary)
                self._release_or_raise(channel_id, sender, code, out.replies)
            return out
        replies: list[Reply] = []
        try:
            changing = self._changing(channel_id, sender) if sender else None
            if code and sender:
                self.db.call_scalar("intake_sender_shop_set", channel_id, sender, code)
                result, reason = "ignored", "shop_code"
                replies.append(Reply(TEXT_SHOP_SET.format(shop=self.shop_name(code))))
            elif changing:
                result, reason = "reply", "settings_text"
                replies.append(self._apply_settings(changing, body))
            elif routed and sender and code_candidates(body):   # looked like a code but cannot be used: forget the old shop
                self.db.call_scalar("intake_sender_shop_clear", channel_id, sender)
                result, reason = "ignored", "unusable_code"
                replies.append(Reply(self._bad_code_text(body)))
            else:
                result, reason = "ignored", "type_text"
                shop = channel_shop or self.current_shop(channel_id, sender)
                replies.append(Reply(TEXT_SEND_PDF.format(shop=self.shop_name(shop)) if shop else TEXT_NO_SHOP))
            self.db.one("SELECT ap.intake_record(%s, %s, %s, %s, NULL)", (channel_id, message_id, result, reason))
        except TRANSIENT_ERRORS:
            try:
                self.db.call_scalar("intake_release", channel_id, message_id)
            except Exception as exc:
                log.error("intake claim not released: %s", type(exc).__name__)
            raise Transient() from None
        log.info("intake text %s", reason)
        if code and sender:
            self._release_or_raise(channel_id, sender, code, replies)
        return Outcome(result, reason, replies=replies)

    # -- one file ------------------------------------------------------------
    def process(self, msg: Incoming) -> Outcome:
        routed = msg.shop_code is None
        wa = msg.source == "whatsapp"                 # WhatsApp: a draft and a summary, never a job before Confirm
        sender = sender_hash(self.secret, msg.sender_ref) if msg.sender_ref else None
        code, note = self.code_in(msg.note) if routed else (None, msg.note)
        if not self.db.call_scalar("intake_claim", msg.channel_id, msg.message_id):
            row = self.db.one("SELECT o.short_code FROM ap.intake_messages m LEFT JOIN ap.orders o ON o.id = m.order_id "
                              "WHERE m.channel_id = %s AND m.message_id = %s", (msg.channel_id, msg.message_id[:200]))
            out = Outcome("duplicate", order_short_code=row[0] if row else None)
            if routed and code and sender:            # a retry after a release that was cut short
                self._release_or_raise(msg.channel_id, sender, code, out.replies)
            return out
        progress = _Progress()
        unusable = routed and code is None and bool(code_candidates(msg.note))
        try:
            try:
                if unusable and sender:               # a code was meant but cannot be used: never the earlier shop
                    self.db.call_scalar("intake_sender_shop_clear", msg.channel_id, sender)
                elif routed and code and sender:      # a code with the file is remembered like a code text (1 hour)
                    self.db.call_scalar("intake_sender_shop_set", msg.channel_id, sender, code)
                target = msg.shop_code or code or (None if unusable else self.current_shop(msg.channel_id, sender))
                if target and wa:
                    self._draft(msg, target, note, sender, progress)
                    outcome = Outcome("draft")
                elif target:
                    self._work(msg, target, note, sender, progress)
                    outcome = Outcome("accepted", order_short_code=progress.short_code)
                else:
                    self._hold(msg, note, sender, progress)
                    outcome = Outcome("held", "no_code")
            except Ignore as exc:
                outcome = Outcome("ignored", exc.reason)
        except TRANSIENT_ERRORS as exc:
            if progress.submitted:                    # the job exists: never release, a retry must be a duplicate
                self._record_quietly(msg, Outcome("accepted"), progress)
                return Outcome("accepted", order_short_code=progress.short_code)
            log.error("intake failed for now (%s); the sender will retry", type(exc).__name__)
            try:                                      # a held or draft row not yet stored is left to the cleanup
                self.db.call_scalar("intake_release", msg.channel_id, msg.message_id)
            except Exception as release_exc:          # the claim stays "processing": the retry is answered duplicate
                log.error("intake claim not released: %s", type(release_exc).__name__)
            raise Transient() from None
        except Exception as exc:                      # a bug: record it, so the sender does not retry for days
            log.error("intake error %s", type(exc).__name__)
            outcome = Outcome("accepted", order_short_code=progress.short_code) if progress.submitted \
                else Outcome("draft") if progress.draft_id else Outcome("held", "no_code") if progress.held \
                else Outcome("ignored", "internal_error")
        if outcome.result not in ("held", "draft"):   # ap.intake_hold_stored / intake_draft_stored recorded those
            self._record_quietly(msg, outcome, progress)
        log.info("intake %s %s %s", msg.source, outcome.result, outcome.reason or "-")
        if wa:
            outcome.replies = self._file_replies(msg, outcome, progress, unusable)
        if routed and sender:
            # A valid code in this caption releases the sender's held files to that shop. A file just held is
            # released at once when the sender's shop was set meanwhile (a code text that crossed with this file).
            later = code or (self.current_shop(msg.channel_id, sender) if outcome.result == "held" else None)
            if later:
                n = len(outcome.replies)
                self._release_or_raise(msg.channel_id, sender, later, outcome.replies)
                if outcome.result == "held" and len(outcome.replies) > n:
                    outcome.replies = outcome.replies[n:]     # the file just held has its summary now: no "which shop?"
        return outcome

    def _file_error(self, reason: Optional[str]) -> str:
        if reason == "file_too_large":
            return TEXT_TOO_LARGE.format(mb=self.max_bytes // (1024 * 1024))
        return FILE_REPLIES.get(reason or "", TEXT_FILE_FAILED)

    def _file_replies(self, msg: Incoming, outcome: Outcome, p: _Progress, unusable: bool) -> list[Reply]:
        if outcome.result == "draft" and p.summary:
            return [Reply(p.summary, draft_id=p.draft_id, context=msg.message_id)]
        if outcome.result == "held":
            text = (self._bad_code_text(msg.note) + "\n" + TEXT_HELD) if unusable else TEXT_HELD
            return [Reply(text, context=msg.message_id)]
        if outcome.result == "ignored":
            return [Reply(self._file_error(outcome.reason), context=msg.message_id)]
        return []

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

    def _shop_bucket(self, shop_code: str) -> str:
        return sha256_hex(f"{self.secret}|intake-shop|{shop_code}")[:40]

    def _fetch_valid(self, msg: Incoming, sender: Optional[str]):
        if sender and not self._hit(sender[:40], SENDER_LIMIT):
            raise Ignore("rate_limited")
        data = msg.fetch(self.max_bytes)
        if not data:
            raise Ignore("upload_missing")
        if len(data) > self.max_bytes:
            raise Ignore("file_too_large")
        try:
            return data, validate_pdf(data)
        except PdfRejected as exc:
            raise Ignore(exc.code) from None

    def _work(self, msg: Incoming, shop_code: str, note: Optional[str], sender: Optional[str], p: _Progress) -> None:
        db = self.db
        if sender and not self._hit(sender[:40], SENDER_LIMIT):
            raise Ignore("rate_limited")
        if not self._hit(self._shop_bucket(shop_code), SHOP_LIMIT):
            raise Ignore("rate_limited")
        data, info = self._fetch_valid(msg, None)
        rate_id, item, total = _plan(db.one(_RATE_SQL, (shop_code,)), note, info.page_count)

        res = db.call("intake_create_order", shop_code, sha256_hex(secrets.token_hex(32)), msg.source,
                      sender_label(msg.sender_name, msg.sender_ref), clean_text(note, NOTE_CHARS, keep_newlines=True),
                      msg.channel_id, msg.message_id)
        self._ok(res)
        p.order_id, p.short_code = res["order_id"], res["short_code"]

        key = f"orders/{p.order_id}/{uuid.uuid4().hex}.pdf"
        name = clean_text(msg.file_name, 255) or ("whatsapp.pdf" if msg.source == "whatsapp" else "document.pdf")
        doc = db.call("register_document", p.order_id, name, len(data), key)
        self._ok(doc)
        self.storage.write(key, data)
        self._ok(db.call("finalize_document", doc["document_id"], hashlib.sha256(data).hexdigest(), len(data), info.page_count))
        quote = db.call("create_quote", p.order_id, [{"document_id": str(doc["document_id"]), **item}], total, rate_id)
        self._ok(quote)
        sub = db.call("submit_order", p.order_id, quote["quote_id"])
        self._ok(sub)
        p.submitted = True
        self.waker.send(shop_code)

    # -- drafts (H-26, G-47) -------------------------------------------------
    def _draft(self, msg: Incoming, shop_code: str, note: Optional[str], sender: Optional[str], p: _Progress) -> None:
        """A WhatsApp PDF for a known shop: validated, stored, and kept as a draft with the caption's settings until
        the sender confirms. The row is written before the object (stored = false), as for held files."""
        if not sender:
            raise Ignore("no_code")
        data, info = self._fetch_valid(msg, sender)
        shop_row = self.db.one(_RATE_SQL, (shop_code,))
        _, item, total, bw_only = _plan_settings(shop_row, parse_caption(note), info.page_count)
        key = f"drafts/{uuid.uuid4().hex}.pdf"
        res = self.db.call("intake_draft_begin", msg.channel_id, msg.message_id, sender,
                           sender_label(msg.sender_name, msg.sender_ref), shop_code, msg.source, key,
                           clean_text(msg.file_name, 255), len(data), info.page_count, hashlib.sha256(data).hexdigest(),
                           item["copies"], item["color"], item["duplex"], item["page_range"],
                           clean_text(note, NOTE_CHARS, keep_newlines=True), DRAFTS_PER_SENDER)
        if res.get("result") == "drafts_full":
            raise Ignore("drafts_full")
        self._ok(res)
        self.storage.write(key, data)
        self.db.one("SELECT ap.intake_draft_stored(%s)", (res["draft_id"],))
        p.draft_id = str(res["draft_id"])
        p.summary = draft_summary(shop_row[3], msg.file_name, info.page_count, item, total, bw_only,
                                  self._prepaid_total(shop_row, total))

    def _changing(self, channel_id: str, sender: str) -> Optional[str]:
        """This sender's most recent draft waiting for typed settings, or None."""
        row = self.db.one("SELECT id FROM ap.intake_drafts WHERE channel_id = %s AND sender_hash = %s AND state = 'changing' "
                          "AND stored AND expires_at > now() ORDER BY prompt_at DESC, created_at DESC LIMIT 1",
                          (channel_id, sender))
        return str(row[0]) if row else None

    def _apply_settings(self, draft_id: str, body: Optional[str]) -> Reply:
        """Typed settings after Change: read with the caption parser (anything not understood keeps its default), the
        draft is pending again with a new prompt time, and the sender gets what was understood with the buttons."""
        row = self.db.one("SELECT d.page_count, d.file_name, d.message_id, s.code FROM ap.intake_drafts d "
                          "JOIN ap.shops s ON s.id = d.shop_id WHERE d.id = %s", (draft_id,))
        shop_row = self.db.one(_RATE_SQL, (row[3],))
        try:
            _, item, total, bw_only = _plan_settings(shop_row, parse_caption(body), row[0])
        except Ignore as exc:
            return Reply(self._file_error(exc.reason))
        done = self.db.one(
            "UPDATE ap.intake_drafts SET copies = %s, color = %s, duplex = %s, page_range = %s, note = %s, state = 'pending', "
            "prompt_at = now(), expires_at = least(now() + interval '1 hour', created_at + interval '24 hours') "
            "WHERE id = %s AND state = 'changing' AND expires_at > now() RETURNING id",
            (item["copies"], item["color"], item["duplex"], item["page_range"],
             clean_text(body, NOTE_CHARS, keep_newlines=True), draft_id))
        if not done:
            return Reply(TEXT_EXPIRED)
        summary = draft_summary(shop_row[3], row[1], row[0], item, total, bw_only, self._prepaid_total(shop_row, total))
        return Reply(TEXT_UNDERSTOOD + "\n" + summary, draft_id=draft_id, context=row[2])

    def tap(self, channel_id: str, message_id: str, sender_ref: Optional[str], button_id: Optional[str]) -> Outcome:
        """A Confirm / Change / Cancel tap. Only the sender of the draft may act on it; a tap on an expired, cancelled,
        unknown or someone else's draft is answered "expired". Seen before: nothing, no reply."""
        sender = sender_hash(self.secret, sender_ref) if sender_ref else None
        if not self.db.call_scalar("intake_claim", channel_id, message_id):
            return Outcome("duplicate")
        m = _BUTTON_RE.fullmatch(button_id or "")
        action = {"c": "confirm", "h": "change", "x": "cancel"}[m.group(1)] if m else "unknown"
        try:
            if not m or not sender:
                replies = [Reply(TEXT_EXPIRED)]
            elif action == "confirm":
                replies = self._confirm(channel_id, sender, m.group(2), sender_ref)
            elif action == "change":
                replies = self._change(channel_id, sender, m.group(2))
            else:
                replies = self._cancel(channel_id, sender, m.group(2))
            self.db.one("SELECT ap.intake_record(%s, %s, 'reply', %s, NULL)", (channel_id, message_id, f"tap_{action}"))
        except TRANSIENT_ERRORS:
            # A confirm that committed before this is safe: the retry finds the draft confirmed ("already sent").
            try:
                self.db.call_scalar("intake_release", channel_id, message_id)
            except Exception as exc:
                log.error("intake claim not released: %s", type(exc).__name__)
            raise Transient() from None
        log.info("intake tap %s", action)
        return Outcome("reply", f"tap_{action}", replies=replies)

    def _state_reply(self, channel_id: str, sender: str, draft_id: str) -> Reply:
        """The answer to a tap that changed nothing: "already sent" (with the code) for this sender's confirmed draft,
        else "expired"."""
        row = self.db.one("SELECT d.state, d.channel_id::text = %s AND d.sender_hash = %s, s.name, o.short_code "
                          "FROM ap.intake_drafts d JOIN ap.shops s ON s.id = d.shop_id "
                          "LEFT JOIN ap.orders o ON o.id = d.order_id WHERE d.id = %s", (str(channel_id), sender, draft_id))
        if row and row[0] == "confirmed" and row[1] and row[3]:
            return Reply(TEXT_ALREADY.format(shop=row[2], code=row[3]))
        return Reply(TEXT_EXPIRED)

    def _prepaid_total(self, shop_row, total: int) -> Optional[int]:
        """The price with the online-payment fee when this shop's customers pay online first, else None."""
        if self.fee_bps is None or total <= 0 or len(shop_row) < 5 or not shop_row[4]:
            return None
        from app.razorpay import with_fee
        return with_fee(total, self.fee_bps)

    def _confirm(self, channel_id: str, sender: str, draft_id: str, number: Optional[str] = None) -> list[Reply]:
        """One transaction: the UPDATE moves the draft pending|changing -> confirmed (it locks the row, so a second tap
        waits and then finds it confirmed), then the order is made from the stored object exactly as for a held file
        (create order, register and finalize the document, quote with the draft's settings, submit). Any refusal rolls
        it all back: the draft stays pending and Confirm can be tapped again."""
        seen: dict = {}

        def work(cur):
            cur.execute("UPDATE ap.intake_drafts SET state = 'confirmed' WHERE id = %s AND channel_id = %s AND sender_hash = %s "
                        "AND state IN ('pending', 'changing') AND stored AND expires_at > now() "
                        "RETURNING message_id, sender_label, note, file_name, source, object_key, byte_size, page_count, sha256, "
                        "copies, color, duplex, page_range, shop_id", (draft_id, channel_id, sender))
            row = cur.fetchone()
            if row is None:
                return None
            mid, label, note, fname, source, key, size, pages, sha, copies, color, duplex, prange, shop_id = row
            cur.execute("SELECT r.id, r.rules, s.color_enabled, s.name, s.code FROM ap.shops s LEFT JOIN ap.rate_cards r "
                        "ON r.shop_id = s.id AND r.retired_at IS NULL WHERE s.id = %s", (shop_id,))
            shop_row = cur.fetchone()
            seen["shop"], code = shop_row[3], shop_row[4]
            if not self._hit(self._shop_bucket(code), SHOP_LIMIT):
                raise Ignore("rate_limited")
            rate_id, item, total, _ = _plan_settings(shop_row, Caption(copies, color, duplex, prange), pages)
            res = _fn(cur, "intake_create_order", code, sha256_hex(secrets.token_hex(32)), source, label, note, channel_id, mid)
            self._ok(res)
            order_id = res["order_id"]
            doc = _fn(cur, "register_document", order_id, fname or "whatsapp.pdf", size, key)
            self._ok(doc)
            self._ok(_fn(cur, "finalize_document", doc["document_id"], sha, size, pages))
            quote = _fn(cur, "create_quote", order_id, [{"document_id": str(doc["document_id"]), **item}], total, rate_id)
            self._ok(quote)
            submitted = _fn(cur, "submit_order", order_id, quote["quote_id"])
            self._ok(submitted)
            cur.execute("UPDATE ap.intake_drafts SET order_id = %s WHERE id = %s", (order_id, draft_id))
            cur.execute("UPDATE ap.intake_messages SET result = 'accepted', order_id = %s WHERE channel_id = %s AND message_id = %s",
                        (order_id, channel_id, mid))
            return code, shop_row[3], res["short_code"], str(order_id), total, submitted.get("payment_mode") == "finflow"

        try:
            out = self.db.transaction(work)
        except Ignore as exc:
            log.info("intake confirm refused %s", exc.reason)
            return [Reply(CONFIRM_FAILED.get(exc.reason, TEXT_CONFIRM_FAILED).format(shop=seen.get("shop", "The shop")))]
        if out is None:
            return [self._state_reply(channel_id, sender, draft_id)]
        if out[5]:
            # Customers pay online first (H-35): the jobs wait for the payment and the shop sees nothing yet. Without a
            # way to take the payment the order is cancelled there and then, never left waiting.
            opened = self.prepaid(out[3], number, channel_id) if self.prepaid else None
            if opened is None:
                if not self.prepaid:
                    try:
                        self.db.call("cancel_order", out[3])
                    except Exception as exc:
                        log.error("prepaid order could not be cancelled: %s", type(exc).__name__)
                return [Reply(TEXT_PREPAID_FAILED.format(shop=out[1]))]
            log.info("intake whatsapp confirmed, waiting for payment")
            return [Reply(TEXT_PREPAID.format(amount=format_rupees(opened[2]), shop=out[1], code=out[2], link=opened[0]))]
        self.waker.send(out[0])
        log.info("intake whatsapp confirmed")
        text = TEXT_SENT.format(shop=out[1], code=out[2])
        pay = self._pay_line(out[0], out[3], out[4])
        return [Reply(f"{text}\n{pay}" if pay else text)]

    def _pay_line(self, shop_code: str, order_id: str, total_paise: int) -> Optional[str]:
        """The optional "Or pay ₹X now by UPI" line (H-33), only when the shop switched it on. Read after the order is
        committed and never allowed to fail the reply: on any error (e.g. a database without 0024) the customer gets
        the plain pay-at-the-counter reply."""
        if not self.pay_base_url or total_paise <= 0:
            return None
        try:
            row = self.db.one("SELECT upi_link_enabled AND upi_id IS NOT NULL FROM ap.shops WHERE code = %s", (shop_code,))
        except Exception as exc:
            log.warning("intake pay link skipped: %s", type(exc).__name__)
            return None
        if not row or not row[0]:
            return None
        return TEXT_PAY_LINK.format(amount=format_rupees(total_paise), link=upi.pay_link(self.pay_base_url, order_id))

    def _change(self, channel_id: str, sender: str, draft_id: str) -> list[Reply]:
        row = self.db.one("UPDATE ap.intake_drafts SET state = 'changing', prompt_at = now(), "
                          "expires_at = least(now() + interval '1 hour', created_at + interval '24 hours') "
                          "WHERE id = %s AND channel_id = %s AND sender_hash = %s AND state IN ('pending', 'changing') "
                          "AND stored AND expires_at > now() RETURNING id", (draft_id, channel_id, sender))
        return [Reply(TEXT_CHANGE)] if row else [self._state_reply(channel_id, sender, draft_id)]

    def _cancel(self, channel_id: str, sender: str, draft_id: str) -> list[Reply]:
        """The object is deleted, then the draft is marked cancelled (row locked, so a Confirm cannot cross it)."""
        def work(cur):
            cur.execute("SELECT object_key FROM ap.intake_drafts WHERE id = %s AND channel_id = %s AND sender_hash = %s "
                        "AND state IN ('pending', 'changing') AND stored AND expires_at > now() FOR UPDATE",
                        (draft_id, channel_id, sender))
            row = cur.fetchone()
            if row is None:
                return False
            self.storage.delete(row[0])
            cur.execute("UPDATE ap.intake_drafts SET state = 'cancelled' WHERE id = %s", (draft_id,))
            return True
        if self.db.transaction(work):
            return [Reply(TEXT_CANCELLED)]
        return [self._state_reply(channel_id, sender, draft_id)]

    # -- held files (H-25, G-46) ---------------------------------------------
    def _hold(self, msg: Incoming, note: Optional[str], sender: Optional[str], p: _Progress) -> None:
        """No usable code: validate and store the file with no order, for 1 hour. The row is written before the
        object (stored = false), so a crash leaves a row the cleanup removes together with its object."""
        if not sender:                                # nobody could send the code later
            raise Ignore("no_code")
        data, info = self._fetch_valid(msg, sender)
        key = f"held/{uuid.uuid4().hex}.pdf"
        res = self.db.call("intake_hold_begin", msg.channel_id, msg.message_id, sender,
                           sender_label(msg.sender_name, msg.sender_ref), clean_text(note, NOTE_CHARS, keep_newlines=True),
                           clean_text(msg.file_name, 255), msg.source, key, len(data), info.page_count,
                           hashlib.sha256(data).hexdigest(), HELD_PER_SENDER)
        if res.get("result") == "held_full":
            raise Ignore("held_full")
        self._ok(res)
        self.storage.write(key, data)
        self.db.one("SELECT ap.intake_hold_stored(%s)", (res["held_id"],))
        p.held = True

    def _release_or_raise(self, channel_id: str, sender: str, shop_code: str, replies: Optional[list] = None) -> int:
        try:
            return self.release(channel_id, sender, shop_code, replies)
        except TRANSIENT_ERRORS:
            log.error("intake release failed for now; the sender's retry finishes it")
            raise Transient() from None

    def release(self, channel_id: str, sender: str, shop_code: str, replies: Optional[list] = None) -> int:
        """Gives every file this sender has held on this channel to `shop_code`, oldest first, each with its own
        caption's settings: a WhatsApp file becomes a draft (its summary is appended to `replies`), any other a job.
        Each file is one transaction that locks its row (SKIP LOCKED) and deletes it: two releases running at once
        never take one file twice. A file the shop cannot take is deleted and recorded as ignored."""
        made, jobs, skip = 0, 0, []
        while True:
            try:
                out = self.db.transaction(lambda cur: self._release_one(cur, channel_id, sender, shop_code, skip))
            except _HeldIgnore as exc:
                skip.append(str(exc.held_id))
                self._drop_held(exc.held_id, exc.reason)
                if replies is not None and exc.source == "whatsapp":
                    replies.append(Reply(self._file_error(exc.reason), context=exc.message_id))
                continue
            if out is None:
                break
            made += 1
            kind, reply = out
            if kind == "job":
                jobs += 1
            elif reply is not None and replies is not None:
                replies.append(reply)
        if made:
            log.info("intake released %s held file(s)", made)
        if jobs:
            self.waker.send(shop_code)
        return made

    def _release_one(self, cur, channel_id: str, sender: str, shop_code: str, skip: list[str]):
        cur.execute("SELECT id, message_id, sender_label, note, file_name, source, object_key, byte_size, page_count, sha256, "
                    "received_at FROM ap.intake_held WHERE channel_id = %s AND sender_hash = %s AND stored AND expires_at > now() "
                    "AND NOT (id = ANY(%s::uuid[])) ORDER BY received_at, id LIMIT 1 FOR UPDATE SKIP LOCKED",
                    (channel_id, sender, skip))
        row = cur.fetchone()
        if row is None:
            return None
        hid, mid, label, note, fname, source, key, size, pages, sha, received = row
        try:
            if source == "whatsapp":
                cur.execute(_RATE_SQL, (shop_code,))
                shop_row = cur.fetchone()
                _, item, total, bw_only = _plan_settings(shop_row, parse_caption(note), pages)
                cur.execute(
                    "INSERT INTO ap.intake_drafts (channel_id, message_id, sender_hash, sender_label, shop_id, source, object_key, "
                    "file_name, byte_size, page_count, sha256, copies, color, duplex, page_range, note, stored, created_at, expires_at) "
                    "SELECT %s, %s, %s, %s, s.id, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true, %s, "
                    "least(now() + interval '1 hour', %s::timestamptz + interval '24 hours') FROM ap.shops s "
                    "WHERE s.code = %s AND s.is_active RETURNING id",
                    (channel_id, mid, sender, label, source, key, fname, size, pages, sha, item["copies"], item["color"],
                     item["duplex"], item["page_range"], note, received, received, shop_code))
                made = cur.fetchone()
                if made is None:
                    raise Ignore("shop_not_accepting")
                cur.execute("DELETE FROM ap.intake_held WHERE id = %s", (hid,))       # the object now belongs to the draft
                cur.execute("UPDATE ap.intake_messages SET result = 'draft', reason = 'routed_after_hold' "
                            "WHERE channel_id = %s AND message_id = %s", (channel_id, mid))
                return "draft", Reply(draft_summary(shop_row[3], fname, pages, item, total, bw_only,
                                                    self._prepaid_total(shop_row, total)), draft_id=str(made[0]),
                                      context=mid)
            if not self._hit(self._shop_bucket(shop_code), SHOP_LIMIT):
                raise Ignore("rate_limited")
            cur.execute(_RATE_SQL, (shop_code,))
            rate_id, item, total = _plan(cur.fetchone(), note, pages)
            res = _fn(cur, "intake_create_order", shop_code, sha256_hex(secrets.token_hex(32)), source, label, note,
                      channel_id, mid)
            self._ok(res)
            order_id = res["order_id"]
            name = fname or ("whatsapp.pdf" if source == "whatsapp" else "document.pdf")
            doc = _fn(cur, "register_document", order_id, name, size, key)
            self._ok(doc)
            self._ok(_fn(cur, "finalize_document", doc["document_id"], sha, size, pages))
            quote = _fn(cur, "create_quote", order_id, [{"document_id": str(doc["document_id"]), **item}], total, rate_id)
            self._ok(quote)
            self._ok(_fn(cur, "submit_order", order_id, quote["quote_id"]))
        except Ignore as exc:
            raise _HeldIgnore(hid, exc.reason, mid, source) from None
        cur.execute("DELETE FROM ap.intake_held WHERE id = %s", (hid,))       # the object now belongs to the document
        cur.execute("SELECT ap.intake_record(%s, %s, 'accepted', 'routed_after_hold', %s)", (channel_id, mid, order_id))
        return "job", None

    def _drop_held(self, held_id, reason: str) -> None:
        def work(cur):
            cur.execute("SELECT channel_id, message_id, object_key FROM ap.intake_held WHERE id = %s FOR UPDATE SKIP LOCKED",
                        (held_id,))
            row = cur.fetchone()
            if row is None:
                return
            self.storage.delete(row[2])               # the object first; the row only once it is gone
            cur.execute("DELETE FROM ap.intake_held WHERE id = %s", (held_id,))
            cur.execute("SELECT ap.intake_record(%s, %s, 'ignored', %s, NULL)", (row[0], row[1], reason))
        self.db.transaction(work)
        log.info("intake held file not routed: %s", reason)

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


def expire_held(db: Database, storage, limit: int = 100) -> tuple[int, int]:
    """The cleanup for held files (called with the document cleanup: the API's maintenance and the shop app's poll).
    A held file past its hour: its object is deleted, then its row, and the message is recorded as expired_no_code
    (one transaction per file, row locked, so a file is never deleted while it is being turned into a job, and the
    release never takes an expired file). A row whose object was never stored is removed the same way. A file whose
    object cannot be deleted is left for the next run and does not stop the others. Returns (expired, failed)."""
    expired = failed = 0
    skip: list[str] = []
    for _ in range(limit):
        current: dict = {}

        def work(cur):
            cur.execute("SELECT id, channel_id, message_id, object_key, stored FROM ap.intake_held "
                        "WHERE expires_at <= now() AND NOT (id = ANY(%s::uuid[])) ORDER BY expires_at, id LIMIT 1 "
                        "FOR UPDATE SKIP LOCKED", (skip,))
            row = cur.fetchone()
            if row is None:
                return False
            current["id"] = str(row[0])
            storage.delete(row[3])
            cur.execute("DELETE FROM ap.intake_held WHERE id = %s", (row[0],))
            if row[4]:
                cur.execute("UPDATE ap.intake_messages SET result = 'ignored', reason = 'expired_no_code' "
                            "WHERE channel_id = %s AND message_id = %s AND result = 'held'", (row[1], row[2]))
            return True

        try:
            if not db.transaction(work):
                break
            expired += 1
        except Exception as exc:
            failed += 1
            log.error("could not delete held file %s: %s", current.get("id", "?"), type(exc).__name__)
            if "id" not in current:
                break                                 # the database itself failed: try again next run
            skip.append(current["id"])
    try:
        db.one("WITH gone AS (DELETE FROM ap.intake_sender_shop WHERE expires_at <= now() RETURNING 1) SELECT count(*) FROM gone")
    except Exception as exc:
        log.error("could not forget expired sender shops: %s", type(exc).__name__)
    return expired, failed


def expire_drafts(db: Database, storage, limit: int = 100, purge: bool = True) -> tuple[int, int]:
    """Unconfirmed WhatsApp drafts past expires_at (1 hour after the last prompt, at most 24 hours after arrival): the
    object is deleted, then the draft is marked expired (one transaction per draft, row locked, so a draft being
    confirmed is never touched). Nothing is sent to the sender. A draft whose object cannot be deleted is left for the
    next run. purge: also remove draft rows in a final state older than 30 days. Returns (expired, failed)."""
    expired = failed = 0
    skip: list[str] = []
    for _ in range(limit):
        current: dict = {}

        def work(cur):
            cur.execute("SELECT id, object_key FROM ap.intake_drafts WHERE state IN ('pending', 'changing') AND expires_at <= now() "
                        "AND NOT (id = ANY(%s::uuid[])) ORDER BY expires_at, id LIMIT 1 FOR UPDATE SKIP LOCKED", (skip,))
            row = cur.fetchone()
            if row is None:
                return False
            current["id"] = str(row[0])
            storage.delete(row[1])
            cur.execute("UPDATE ap.intake_drafts SET state = 'expired' WHERE id = %s", (row[0],))
            return True

        try:
            if not db.transaction(work):
                break
            expired += 1
        except Exception as exc:
            failed += 1
            log.error("could not delete draft file %s: %s", current.get("id", "?"), type(exc).__name__)
            if "id" not in current:
                break
            skip.append(current["id"])
    if purge:
        try:
            db.one("WITH gone AS (DELETE FROM ap.intake_drafts WHERE state IN ('confirmed', 'cancelled', 'expired') "
                   "AND created_at < now() - interval '30 days' RETURNING 1) SELECT count(*) FROM gone")
        except Exception as exc:
            log.error("could not remove old drafts: %s", type(exc).__name__)
    if expired:
        log.info("intake drafts expired %s", expired)
    return expired, failed


def expire_due(db: Database, storage, limit: int = 5) -> None:
    """The cleanup run at the start of each WhatsApp webhook, so it does not depend on the scheduled job: one cheap
    query, and the expiry itself only when something is due."""
    due = db.one("SELECT EXISTS (SELECT 1 FROM ap.intake_drafts WHERE state IN ('pending', 'changing') AND expires_at <= now()), "
                 "EXISTS (SELECT 1 FROM ap.intake_held WHERE expires_at <= now())")
    if due and due[0]:
        expire_drafts(db, storage, limit=limit, purge=False)
    if due and due[1]:
        expire_held(db, storage, limit=limit)


# ------------------------------------------------------------------ founder commands (shared by the API and ap_admin.py)
def new_generic_token() -> str:
    """A generic channel's token. Shown once to the founder; only its SHA-256 is stored."""
    return "apin_" + secrets.token_hex(32)
