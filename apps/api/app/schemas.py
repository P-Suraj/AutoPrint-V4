"""Request and response models. These generate contracts/openapi.json, which is the only
contract the web app and the desktop app are built from (decision D-13).

Enumerations below must equal the SQL enumerations in supabase/migrations/0001_core_schema.sql;
tests/test_contract.py compares them.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

CONTRACT_VERSION = 1


class OrderStatus(str, Enum):
    draft = "draft"; submitted = "submitted"; closed = "closed"; cancelled = "cancelled"; expired = "expired"


class DocumentStatus(str, Enum):
    pending_upload = "pending_upload"; validated = "validated"; rejected = "rejected"; deleted = "deleted"


class PaymentMode(str, Enum):
    pay_at_counter = "pay_at_counter"; finflow = "finflow"


class PaymentStatus(str, Enum):
    not_required = "not_required"; pending = "pending"; paid = "paid"; failed = "failed"; refunded = "refunded"


class JobStatus(str, Enum):
    awaiting_approval = "awaiting_approval"; approved = "approved"; printing = "printing"; completed = "completed"
    failed = "failed"; needs_attention = "needs_attention"; rejected = "rejected"; cancelled = "cancelled"; expired = "expired"
    awaiting_payment = "awaiting_payment"


class RefundStatus(str, Enum):
    """What the customer and the shopkeeper are told about money going back. Not a SQL enumeration."""
    pending = "pending"; refunded = "refunded"; failed = "failed"


class PaymentRail(str, Enum):
    """How the money reaches the shop. upi_direct: to the shop's own UPI ID, and the shopkeeper confirms it by
    approving. verified: a payment service confirms it by itself."""
    upi_direct = "upi_direct"; verified = "verified"


class PrintMode(str, Enum):
    """manual: the shopkeeper approves every request. auto: a request that is paid online prints by itself."""
    manual = "manual"; auto = "auto"


class AttemptStatus(str, Enum):
    claimed = "claimed"; sent_to_spooler = "sent_to_spooler"; completed = "completed"; failed = "failed"; uncertain = "uncertain"


class Outcome(str, Enum):
    completed = "completed"; failed = "failed"; uncertain = "uncertain"


class Resolution(str, Enum):
    completed = "completed"; failed = "failed"; retry = "retry"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ErrorBody(Strict):
    code: str = Field(description="Stable machine-readable code from the error catalog")
    message: str = Field(description="Human-readable text; never branch on it")


class ErrorResponse(Strict):
    error: ErrorBody


# ---------------------------------------------------------------- customer
class ShopPublic(Strict):
    code: str
    name: str
    accepting_orders: bool
    agent_online: bool = Field(description="True when the shop's desktop app has checked in recently")
    color_available: bool = Field(default=True, description="False when the shop has said it does not print in colour")
    whatsapp_number: Optional[str] = Field(
        default=None, description="AutoPrint's WhatsApp number (digits with country code, e.g. 919876543210) that "
                                  "routes a PDF to a shop by its code; null when WhatsApp intake is not set up")
    online_payments: bool = Field(default=False, description="True when this shop is paid online before it prints")


class Slab(Strict):
    from_sides: int = Field(ge=1)
    to_sides: Optional[int] = Field(default=None, ge=1)
    paise_per_side: int = Field(ge=0)


class RateTable(Strict):
    simplex: list[Slab]
    duplex: list[Slab]


class RateCardPublic(Strict):
    version: int
    currency: str = "INR"
    bw: RateTable
    color: RateTable


class CreateOrderResponse(Strict):
    order_id: UUID
    order_secret: str = Field(description="Shown once. Send it as X-Order-Secret on every later call.")
    short_code: str = Field(description="Four characters the shopkeeper sees, e.g. A91F")
    expires_at: datetime
    access_until: datetime


class RegisterDocumentRequest(Strict):
    file_name: str = Field(min_length=1, max_length=255)
    byte_size: int = Field(ge=1, description="At most 26214400 (25 MiB); larger is refused with file_too_large")
    content_type: str = Field(pattern="^application/pdf$")


class RegisterDocumentResponse(Strict):
    document_id: UUID
    upload_url: str = Field(description="Signed URL. PUT the raw PDF bytes, Content-Type application/pdf, no multipart.")
    upload_headers: dict[str, str]


class FinalizeDocumentResponse(Strict):
    document_id: UUID
    page_count: int
    sha256: str


class PrintOptions(Strict):
    copies: int = Field(default=1, ge=1, le=100)
    color: bool = False
    duplex: bool = False
    page_range: Optional[str] = Field(default=None, max_length=200, description="e.g. 1-3, 5. Null prints every page.")


class QuoteItemRequest(Strict):
    document_id: UUID
    options: PrintOptions


class CreateQuoteRequest(Strict):
    items: list[QuoteItemRequest] = Field(min_length=1, max_length=20)


class QuoteItem(Strict):
    document_id: UUID
    selected_pages: int
    printed_sides: int
    paise_per_side: int
    amount_paise: int


class QuoteResponse(Strict):
    quote_id: UUID
    items: list[QuoteItem]
    total_paise: int
    currency: str = "INR"
    rate_card_version: int


class SubmitOrderRequest(Strict):
    quote_id: UUID


class SubmitOrderResponse(Strict):
    order_id: UUID
    job_ids: list[UUID]
    approval_expires_at: datetime
    payment_mode: PaymentMode
    payment_status: PaymentStatus
    amount_paise: int


class OrderJobView(Strict):
    job_id: UUID
    document_name: str
    status: JobStatus
    customer_message: str = Field(description="Conservative wording. Never says 'printed'.")
    amount_paise: Optional[int] = Field(default=None, description="The price of this file")
    refund_status: Optional[RefundStatus] = Field(default=None, description="Set when this file's price is going back to the customer")


class OrderView(Strict):
    order_id: UUID
    short_code: str
    shop_name: str
    status: OrderStatus
    approval_expires_at: Optional[datetime]
    payment_mode: Optional[PaymentMode]
    payment_status: Optional[PaymentStatus]
    amount_paise: Optional[int]
    can_cancel: bool
    jobs: list[OrderJobView]
    pay_by: Optional[datetime] = Field(default=None, description="Set while an online payment is awaited: pay before this time")
    refund_status: Optional[RefundStatus] = Field(default=None, description="All refunds of this order taken together")
    refund_paise: int = Field(default=0, description="How much of the payment is going back or has gone back")
    payment_claimed: bool = Field(default=False, description="The customer said they paid by UPI; the shop is checking. Not proof of payment")
    payment_rail: Optional[PaymentRail] = None


class PayResponse(Strict):
    checkout_url: str = Field(description="Send the customer's browser here to pay. Coming back from it proves nothing.")
    pay_by: datetime


class PaymentRefreshResponse(Strict):
    """The server asked the payment service itself. Only that answer, never the browser, marks an order paid."""
    payment_status: PaymentStatus


class CancelOrderResponse(Strict):
    order_id: UUID
    status: OrderStatus


# ---------------------------------------------------------------- shop desktop app / agent
class EnrollRequest(Strict):
    enrollment_code: str = Field(min_length=8, max_length=64)
    display_name: str = Field(min_length=1, max_length=80)


class EnrollResponse(Strict):
    device_id: UUID
    device_secret: str = Field(description="Shown once. Store with Windows DPAPI.")
    shop_code: str
    shop_name: str


class PairStartRequest(Strict):
    display_name: str = Field(min_length=1, max_length=80, description="The PC name the founder will check with the shopkeeper")
    poll_token: str = Field(pattern="^[0-9a-f]{64}$", description="Random value the app keeps to ask about this pairing")
    device_secret: str = Field(pattern="^[0-9a-f]{64}$", description="Generated by the app; the server stores only its hash")


class PairStartResponse(Strict):
    pair_code: str = Field(description="Eight characters shown on the PC, e.g. K7M2-9QXA")
    expires_at: datetime


class PairPollRequest(Strict):
    poll_token: str = Field(pattern="^[0-9a-f]{64}$")


class PairPollResponse(Strict):
    status: str = Field(pattern="^(pending|approved|expired)$")
    device_id: Optional[UUID] = None
    shop_code: Optional[str] = None
    shop_name: Optional[str] = None


class EmailStartRequest(Strict):
    email: str = Field(min_length=5, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class EmailStartResponse(Strict):
    status: str = Field(pattern="^sent_if_registered$")


class EmailFinishRequest(Strict):
    access_token: str = Field(min_length=20, max_length=4096)


class ShopSignedIn(Strict):
    key: str
    shop_code: str
    shop_name: str


class ShopMe(Strict):
    shop_code: str
    shop_name: str


class ShopSettings(Strict):
    """What the shopkeeper can change from the dashboard."""
    shop_code: str
    shop_name: str
    color_enabled: bool
    rate_card_version: Optional[int] = Field(default=None, description="Null when the shop has no price list yet")
    bw: Optional[RateTable] = None
    color: Optional[RateTable] = None
    upi_id: Optional[str] = Field(default=None, description="The shop's UPI ID (name@bank), or null")
    upi_link_enabled: bool = Field(default=False, description="WhatsApp customers also get an optional Pay link to upi_id")
    payments_available: bool = Field(default=False, description="True once the shop has a way to be paid (its UPI ID, or a verified account); only then can online payments be switched on")
    online_payments: bool = False
    print_mode: PrintMode = PrintMode.manual
    payment_rail: Optional[PaymentRail] = None
    upi_vpa: Optional[str] = Field(default=None, description="upi_direct rail: the UPI ID customers pay to")
    upi_payee_name: Optional[str] = Field(default=None, description="The name customers should see in their UPI app")
    auto_available: bool = Field(default=False, description="Printing by itself needs a payment that is confirmed without a person; not possible with a UPI ID alone")
    payments_can_be_set_up: bool = Field(default=False, description="False while this server has no payment service: the UPI form is then not offered")


class ShopUpiSetup(Strict):
    """The shopkeeper's own UPI ID, the one printed on the shop's UPI scanner."""
    upi_id: str = Field(min_length=5, max_length=320, description="Looks like name@bank")
    payee_name: str = Field(min_length=1, max_length=60, description="The name the customer will see in their UPI app")


class ShopSettingsUpdate(Strict):
    """Every field is optional: what is left out stays as it is. Prices are sent as both tables together.
    upi_id "" removes the UPI ID (and switches the link off)."""
    shop_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    color_enabled: Optional[bool] = None
    bw: Optional[RateTable] = None
    color: Optional[RateTable] = None
    upi_id: Optional[str] = Field(default=None, max_length=320)
    upi_link_enabled: Optional[bool] = None
    online_payments: Optional[bool] = None
    print_mode: Optional[PrintMode] = Field(default=None, description="auto is only possible while online payments are on")


class PayInfo(Strict):
    """The optional "Pay ₹X" page of one sent order (H-33). upi_id, total_paise and upi_uri are null when the shop
    takes payment at the counter only, or the order is closed (open false)."""
    shop_name: str
    pickup_code: str
    open: bool
    upi_id: Optional[str] = None
    total_paise: Optional[int] = None
    upi_uri: Optional[str] = Field(default=None, description="upi://pay link with payee, amount and the pickup code as note")


class ShopPairLookup(Strict):
    display_name: str
    expired: bool
    approved: bool
    shop_name: str


class ShopPairApproveRequest(Strict):
    pair_code: str = Field(min_length=8, max_length=9)


class ShopPairApproved(Strict):
    device_id: UUID
    display_name: str


class ShopDevice(Strict):
    device_id: UUID
    name: str
    last_seen_at: Optional[datetime] = None
    revoked: bool


class ShopDeviceList(Strict):
    devices: list[ShopDevice]


class LeaseResponse(Strict):
    lease_expires_at: datetime


class AckResponse(Strict):
    status: str = "ok"


class JobSummary(Strict):
    job_id: UUID
    order_short_code: str
    document_name: str
    page_count: int
    copies: int
    color: bool
    duplex: bool
    page_range: Optional[str]
    amount_paise: int
    status: JobStatus
    created_at: datetime
    approval_expires_at: Optional[datetime]
    attempt_count: int = Field(description="How many print attempts this job has had; more than 1 means a human retried it")
    order_files: int = Field(default=1, description="How many files the customer sent in this order")
    order_total_paise: Optional[int] = Field(default=None, description="What to collect for the whole order")
    source: str = Field(default="web", description="Where the order came from: web, whatsapp or intake (another service)")
    sender_label: Optional[str] = Field(default=None, description="Sender's profile name and the last 4 digits of the number (never the full number)")
    note: Optional[str] = Field(default=None, description="The sender's message caption, verbatim (at most 200 characters)")
    payment_status: Optional[PaymentStatus] = Field(default=None, description="paid: the order was paid online, collect nothing. not_required: collect at the counter. pending: the customer says they paid by UPI, not confirmed yet")
    refund_status: Optional[RefundStatus] = Field(default=None, description="Set when this file's price is going back to the customer")
    payment_rail: Optional[PaymentRail] = Field(default=None, description="upi_direct: 'pending' means the customer says they paid, check your UPI app before approving; money owed back is returned by hand")

class WakeChannel(Strict):
    """Where the shop app listens for "something arrived, poll now" (Supabase Realtime broadcast; app/wake.py).
    The key is the project's publishable key, which is public by design. The signal itself carries no data."""
    url: str
    key: str
    topic: str


class JobListResponse(Strict):
    """The shop app's poll. Calling it is also the heartbeat: one request does both. `wake` is absent when the
    server cannot send wake signals; the app then checks in more often."""
    shop_code: str
    shop_name: str
    jobs: list[JobSummary]
    wake: Optional[WakeChannel] = None
    contract_version: int = CONTRACT_VERSION


class DocumentAccess(Strict):
    download_url: str = Field(description="Short-lived signed URL. Never log it.")
    sha256: str
    byte_size: int
    page_count: Optional[int] = Field(default=None, description="Pages in the document; the app uses it to size the spooler wait")


class ClaimResponse(Strict):
    status: str = Field(pattern="^(claimed|no_job)$")
    job_id: Optional[UUID] = None
    attempt_id: Optional[UUID] = None
    attempt_token: Optional[str] = Field(default=None, description="Shown once; hashed in the database")
    spooler_job_name: Optional[str] = Field(default=None, description="The agent must print the file under exactly this name")
    lease_expires_at: Optional[datetime] = None
    document: Optional[DocumentAccess] = None
    options: Optional[PrintOptions] = None


class RejectRequest(Strict):
    reason: Optional[str] = Field(default=None, max_length=200)


class ResolveRequest(Strict):
    resolution: Resolution
    note: Optional[str] = Field(default=None, max_length=200)


class AttemptAuth(Strict):
    attempt_token: str = Field(min_length=64, max_length=64)


class RenewRequest(AttemptAuth):
    lease_seconds: int = Field(default=300, ge=30, le=900)


class OutcomeRequest(AttemptAuth):
    outcome: Outcome
    evidence: dict = Field(default_factory=dict, description="Structured spooler evidence; see docs/CONTRACTS.md")


class JobStatusResponse(Strict):
    job_id: UUID
    status: JobStatus


class OutcomeResponse(Strict):
    job_status: JobStatus


class IntakeResult(Strict):
    """Answer of the generic intake endpoint. accepted: a job now waits for the shopkeeper's approval. duplicate: this
    message id was seen before; nothing new was made. ignored: not a job (reason says why: file_not_pdf, pdf_unreadable,
    pdf_encrypted, file_too_large, rate_limited, queue_full, no_rate_card, shop_not_accepting, ...). held (a channel with
    no shop only): no usable shop code in the note; the file is kept 1 hour for a code from the same sender_ref."""
    result: str = Field(description="accepted | duplicate | ignored | held")
    reason: Optional[str] = None
    order_short_code: Optional[str] = None
