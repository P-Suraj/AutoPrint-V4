"""Razorpay prepaid orders, TEST MODE (H-35, H-36, H-37): the real application, a real PostgreSQL, a pretend Razorpay
(httpx.MockTransport answering the Payment Links and Refunds API) and the pretend WhatsApp Graph API of test_intake.
Every Razorpay message goes through the same signed webhook route as a real one. No network, no real keys."""
import dataclasses
import hashlib
import hmac
import json
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

import pdfs
from app import razorpay as rzp
from app.main import create_app
from app.settings import ConfigError
from dbtools import PaidShop
from sample_data import RULES
from test_agent_api import Agent
from test_intake import ACCESS, APP_SECRET, PHONE, VERIFY, Graph, notification, pdf_message, send, tap_message
from test_payments_api import address

WEBHOOK_SECRET = "w" * 32
TOKEN = {"X-Maintenance-Token": "m" * 40}


class Razorpay:
    """Answers POST /v1/payment_links, POST /v1/payment_links/{id}/cancel, GET /v1/payments/{id} and
    POST /v1/payments/{id}/refund the way Razorpay's docs describe them, and builds its signed webhooks."""

    def __init__(self):
        self.links: dict[str, dict] = {}
        self.refs: set[str] = set()
        self.payments: dict[str, dict] = {}
        self.refunds: list[dict] = []
        self.refund_keys: dict[str, dict] = {}
        self.auth: list[str] = []
        self.refund_status = "pending"
        self.fail = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.auth.append(request.headers.get("authorization", ""))
        if self.fail:
            return httpx.Response(500, json={"error": {"description": "server error"}})
        path, body = request.url.path, json.loads(request.content or b"{}")
        if request.method == "POST" and path == "/v1/payment_links":
            if body["reference_id"] in self.refs:
                return httpx.Response(400, json={"error": {"description": "payment link with given reference_id already attempted"}})
            self.refs.add(body["reference_id"])
            lid = "plink_" + uuid.uuid4().hex[:14]
            self.links[lid] = {**body, "id": lid, "status": "created", "short_url": f"https://rzp.io/i/{lid[6:]}"}
            return httpx.Response(200, json=self.links[lid])
        if request.method == "POST" and path.endswith("/cancel"):
            self.links[path.split("/")[3]]["status"] = "cancelled"
            return httpx.Response(200, json=self.links[path.split("/")[3]])
        if request.method == "GET" and path.startswith("/v1/payment_links/"):
            return httpx.Response(200, json=self.links[path.split("/")[3]])
        if request.method == "GET" and path.startswith("/v1/payments/"):
            return httpx.Response(200, json=self.payments[path.split("/")[3]])
        if request.method == "POST" and path.endswith("/refund"):
            key = request.headers["x-refund-idempotency"]
            if key in self.refund_keys:                                   # same key, same body: the same refund
                return httpx.Response(200, json=self.refund_keys[key])
            pay = self.payments[path.split("/")[3]]
            if body["amount"] > pay["amount"] - pay["amount_refunded"]:
                return httpx.Response(400, json={"error": {"description": "amount exceeds"}})
            pay["amount_refunded"] += body["amount"]
            r = {"id": "rfnd_" + uuid.uuid4().hex[:14], "payment_id": pay["id"], "amount": body["amount"],
                 "status": self.refund_status, "notes": body["notes"], "receipt": body["receipt"]}
            self.refunds.append(r)
            self.refund_keys[key] = r
            return httpx.Response(200, json=r)
        return httpx.Response(404, json={"error": {"description": "no such path"}})

    # -- webhooks, signed like Razorpay's
    def signed(self, event: str, payload: dict, event_id=None, secret=WEBHOOK_SECRET):
        raw = json.dumps({"entity": "event", "event": event, "payload": payload, "created_at": 0}).encode()
        sig = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        return raw, {"X-Razorpay-Signature": sig, "x-razorpay-event-id": event_id or "evt_" + uuid.uuid4().hex[:14],
                     "Content-Type": "application/json"}

    def pay_link(self, lid: str, amount=None, currency="INR", **kw):
        link = self.links[lid]
        pid = "pay_" + uuid.uuid4().hex[:14]
        amt = link["amount"] if amount is None else amount
        self.payments[pid] = {"id": pid, "amount": amt, "amount_refunded": 0, "currency": currency, "status": "captured"}
        link["status"] = "paid"
        return self.signed("payment_link.paid", {
            "payment_link": {"entity": {"id": lid, "reference_id": link["reference_id"], "status": "paid", "notes": link["notes"]}},
            "payment": {"entity": {"id": pid, "amount": amt, "currency": currency, "status": "captured", "method": "upi"}},
        }, **kw)

    def refund_event(self, refund: dict, ok=True, **kw):
        return self.signed("refund.processed" if ok else "refund.failed", {"refund": {"entity": refund}}, **kw)


def hook(client, message, **headers):
    raw, h = message
    return client.post("/v1/webhooks/razorpay", content=raw, headers={**h, **headers})


@pytest.fixture
def razorpay():
    return Razorpay()


@pytest.fixture
def graph():
    return Graph()


@pytest.fixture
def rz_settings(settings):
    return dataclasses.replace(settings, finflow_backend="razorpay", razorpay_key_id="rzp_test_FAKEKEY000000",
                               razorpay_key_secret="s" * 24, razorpay_webhook_secret=WEBHOOK_SECRET, signing_key="r" * 40,
                               maintenance_token="m" * 40, web_base_url="http://web.test", whatsapp_app_secret=APP_SECRET,
                               whatsapp_access_token=ACCESS, whatsapp_verify_token=VERIFY, whatsapp_number="919000000001",
                               ).validate()


@pytest.fixture
def api(rz_settings, razorpay, graph, raw_db):
    raw_db.run("UPDATE ap.refunds SET status = 'failed', finished_at = now() WHERE status = 'requested'")
    ff = rzp.RazorpayFinFlow(rz_settings.razorpay_key_id, rz_settings.razorpay_key_secret,
                             transport=httpx.MockTransport(razorpay.handler))
    with TestClient(create_app(rz_settings, finflow=ff, intake_transport=httpx.MockTransport(graph.handler))) as c:
        c.headers["X-Forwarded-For"] = address()
        yield c


def prepaid_shop(raw_db, mode="manual"):
    shop = PaidShop(raw_db, mode)
    raw_db.run("UPDATE ap.shops SET finflow_merchant_id = 'razorpay' WHERE id = %s", (shop.id,))   # ROUTE: acc_... later
    raw_db.run("UPDATE ap.rate_cards SET rules = %s::jsonb WHERE shop_id = %s", (json.dumps(RULES), shop.id))
    return shop


def whatsapp_order(api, graph, raw_db, shop, pages=3):
    """A customer sends a 3-page PDF on WhatsApp to a prepaid shop and taps Confirm. Returns (order id, link id)."""
    pnid = str(uuid.uuid4().int)[:15]
    cid = raw_db.one("INSERT INTO ap.intake_channels (shop_id, kind, external_id) VALUES (%s, 'whatsapp_cloud', %s) RETURNING id",
                     (shop.id, pnid))
    media = str(uuid.uuid4().int)[:12]
    graph.files[media] = pdfs.blank(pages)
    assert send(api, notification(pnid, pdf_message(media))).status_code == 200
    draft = raw_db.one("SELECT id::text FROM ap.intake_drafts WHERE channel_id = %s", (cid,))
    assert send(api, notification(pnid, tap_message("c", draft))).status_code == 200
    order = raw_db.one("SELECT order_id FROM ap.intake_drafts WHERE id = %s", (draft,))
    link = raw_db.one("SELECT external_ref FROM ap.payments WHERE order_id = %s", (order,))
    return order, link


def texts(graph, start=0):
    return [m["text"]["body"] if m["type"] == "text" else m["interactive"]["body"]["text"] for m in graph.sent[start:]]


def job_status(raw_db, order):
    return [r[0] for r in raw_db.rows("SELECT status::text FROM ap.jobs WHERE order_id = %s", (order,))]


# ------------------------------------------------------------------ pure parts
def test_the_fee_is_added_so_the_shop_price_is_left_after_razorpay_takes_its_cut():
    assert rzp.with_fee(600, 236) == 615 and rzp.with_fee(2400, 236) == 2459 and rzp.with_fee(0, 236) == 0
    for base in (100, 600, 2400, 99_999):
        gross = rzp.with_fee(base, 236)
        assert gross - round(gross * 236 / 10_000) >= base             # what Razorpay leaves covers the shop's price
    assert rzp.refund_share(600, 600, 615, 0) == 615                   # the whole order: everything, fee included
    assert rzp.refund_share(300, 600, 615, 0) == 307                   # one file of two: its share, rounded down
    assert rzp.refund_share(300, 600, 615, 307) == 307 and rzp.refund_share(600, 600, 615, 307) == 308


def test_a_live_key_or_a_missing_secret_is_refused(rz_settings):
    with pytest.raises(ConfigError):
        dataclasses.replace(rz_settings, razorpay_key_id="rzp_live_ABC").validate()
    with pytest.raises(ConfigError):
        dataclasses.replace(rz_settings, razorpay_key_secret="").validate()
    with pytest.raises(ValueError):
        rzp.RazorpayFinFlow("rzp_live_ABC", "x")
    assert "s" * 24 not in repr(rz_settings) and WEBHOOK_SECRET not in repr(rz_settings)


def test_the_contact_box_cannot_be_read_without_the_key_or_for_another_order():
    box = rzp.ContactBox("k" * 40)
    sealed = box.seal(PHONE, "order-1")
    assert PHONE not in sealed and box.open(sealed, "order-1") == PHONE
    assert box.open(sealed, "order-2") is None and rzp.ContactBox("x" * 40).open(sealed, "order-1") is None


# ------------------------------------------------------------------ the WhatsApp flow
def test_a_prepaid_whatsapp_order_reaches_the_shop_only_once_the_signed_webhook_says_paid(api, razorpay, graph, raw_db):
    shop = prepaid_shop(raw_db)
    agent = Agent(api, shop, raw_db)
    graph_start = len(graph.sent)
    order, link = whatsapp_order(api, graph, raw_db, shop)
    said = texts(graph, graph_start)
    assert "Price: ₹6.15 (₹6 + ₹0.15 online payment fee), pay online after you tap Confirm" in said[0]
    code = raw_db.one("SELECT short_code FROM ap.orders WHERE id = %s", (order,))
    lk = razorpay.links[link]
    assert said[-1] == (f"Pay ₹6.15 to send your print to *{shop_name(raw_db, shop)}*: {lk['short_url']}\n"
                        f"Your code is *{code}*. The link works for 20 minutes. The shop gets your print as soon as you have paid.")
    assert (lk["amount"], lk["currency"], lk["notify"], lk["notes"]["ap_base"], lk["notes"]["ap_code"]) == (615, "INR", {"sms": False, "email": False}, "600", code)
    assert lk["callback_url"] == "https://wa.me/919000000001" and len(lk["reference_id"]) <= 40
    assert shop_name(raw_db, shop) in lk["description"] and code in lk["description"]
    assert all(a.startswith("Basic ") for a in razorpay.auth)
    # not at the shop yet
    assert job_status(raw_db, order) == ["awaiting_payment"]
    assert at_shop(agent, raw_db, order) == []
    # the number is kept only encrypted, for this order
    for table in ("prepaid_contacts", "orders", "payments", "razorpay_payments", "events", "intake_drafts"):
        assert raw_db.one(f"SELECT count(*) FROM ap.{table} t WHERE t::text LIKE %s", (f"%{PHONE}%",)) == 0
    assert raw_db.one("SELECT count(*) FROM ap.prepaid_contacts WHERE order_id = %s", (order,)) == 1

    # the customer's browser coming back proves nothing: there is no route that marks it paid
    assert api.get(f"/v1/webhooks/razorpay?razorpay_payment_link_status=paid").status_code in (404, 405)
    assert job_status(raw_db, order) == ["awaiting_payment"]

    # Razorpay's signed webhook
    before = len(graph.sent)
    msg = razorpay.pay_link(link)
    assert hook(api, msg).status_code == 200
    assert job_status(raw_db, order) == ["awaiting_approval"]
    jobs = at_shop(agent, raw_db, order)
    assert len(jobs) == 1 and jobs[0]["payment_status"] == "paid"
    assert texts(graph, before) == [f"Paid ₹6.15. Your print is now with *{shop_name(raw_db, shop)}*. Your code is *{code}*: show it when you collect."]
    assert graph.sent[-1]["to"] == PHONE
    assert raw_db.one("SELECT amount_paise FROM ap.razorpay_payments WHERE link_id = %s", (link,)) == 615

    # the same webhook again (Razorpay retries), and the same payment under a new event id: nothing more happens
    after = len(graph.sent)
    assert hook(api, msg).status_code == 200
    raw, h = msg
    assert hook(api, (raw, {**h, "x-razorpay-event-id": "evt_other"})).status_code == 200
    assert job_status(raw_db, order) == ["awaiting_approval"] and len(graph.sent) == after
    assert raw_db.one("SELECT count(*) FROM ap.jobs WHERE order_id = %s", (order,)) == 1
    assert raw_db.one("SELECT count(*) FROM ap.refunds WHERE order_id = %s", (order,)) == 0


def test_a_bad_or_missing_signature_is_refused_and_changes_nothing(api, razorpay, graph, raw_db):
    shop = prepaid_shop(raw_db)
    order, link = whatsapp_order(api, graph, raw_db, shop)
    raw, h = razorpay.pay_link(link, secret="not-the-secret" * 3)
    assert hook(api, (raw, h)).status_code == 401
    assert hook(api, (raw, {k: v for k, v in h.items() if k != "X-Razorpay-Signature"})).status_code == 401
    good_raw, good_h = razorpay.pay_link(link)
    assert hook(api, (good_raw + b" ", good_h)).status_code == 401              # one byte changed
    assert job_status(raw_db, order) == ["awaiting_payment"]
    assert raw_db.one("SELECT status::text FROM ap.payments WHERE order_id = %s", (order,)) == "pending"


def test_a_payment_that_does_not_match_what_we_asked_prints_nothing(api, razorpay, graph, raw_db):
    shop = prepaid_shop(raw_db)
    order, link = whatsapp_order(api, graph, raw_db, shop)
    assert hook(api, razorpay.pay_link(link, amount=100)).status_code == 200
    assert job_status(raw_db, order) == ["awaiting_payment"]
    assert raw_db.one("SELECT count(*) FROM ap.events WHERE order_id = %s AND type = 'payment.mismatch'", (order,)) == 1


def test_rejection_refunds_the_whole_amount_once_and_the_customer_is_told(api, razorpay, graph, raw_db):
    shop = prepaid_shop(raw_db)
    agent = Agent(api, shop, raw_db)
    order, link = whatsapp_order(api, graph, raw_db, shop)
    assert hook(api, razorpay.pay_link(link)).status_code == 200
    job = raw_db.one("SELECT id::text FROM ap.jobs WHERE order_id = %s", (order,))
    assert agent.post(f"/jobs/{job}/reject", json={}).status_code == 200
    api.post("/v1/internal/maintenance", headers=TOKEN)                        # (the reject already sent it)
    api.post("/v1/internal/maintenance", headers=TOKEN)
    assert len(razorpay.refunds) == 1
    r = razorpay.refunds[0]
    pay_id = raw_db.one("SELECT payment_id FROM ap.razorpay_payments WHERE link_id = %s", (link,))
    assert (r["payment_id"], r["amount"]) == (pay_id, 615)                    # the fee too: the customer gets it all back
    assert raw_db.one("SELECT status FROM ap.refunds WHERE order_id = %s", (order,)) == "sent"

    before = len(graph.sent)
    done = razorpay.refund_event({**r, "status": "processed"})
    assert hook(api, done).status_code == 200 and hook(api, done).status_code == 200     # twice: one effect
    code = raw_db.one("SELECT short_code FROM ap.orders WHERE id = %s", (order,))
    assert texts(graph, before) == [f"Your print at *{shop_name(raw_db, shop)}* (code *{code}*) was not made, so ₹6.15 has been refunded to you. "
                                    "It can take 5 to 7 working days to show in your account."]
    assert raw_db.one("SELECT status FROM ap.refunds WHERE order_id = %s", (order,)) == "succeeded"
    assert raw_db.one("SELECT status::text FROM ap.payments WHERE order_id = %s", (order,)) == "refunded"
    api.post("/v1/internal/maintenance", headers=TOKEN)
    assert len(razorpay.refunds) == 1 and len(graph.sent) == before + 1
    assert raw_db.one("SELECT count(*) FROM ap.prepaid_contacts WHERE order_id = %s", (order,)) == 0     # erased


def test_a_refund_razorpay_settles_at_once_is_finished_without_waiting_for_a_webhook(api, razorpay, graph, raw_db):
    shop = prepaid_shop(raw_db)
    agent = Agent(api, shop, raw_db)
    razorpay.refund_status = "processed"
    order, link = whatsapp_order(api, graph, raw_db, shop)
    assert hook(api, razorpay.pay_link(link)).status_code == 200
    job = raw_db.one("SELECT id::text FROM ap.jobs WHERE order_id = %s", (order,))
    assert agent.post(f"/jobs/{job}/reject", json={}).status_code == 200
    api.post("/v1/internal/maintenance", headers=TOKEN)
    assert raw_db.one("SELECT status FROM ap.refunds WHERE order_id = %s", (order,)) == "succeeded"
    assert len(razorpay.refunds) == 1


def test_a_paid_job_nobody_approves_in_time_is_refunded(api, razorpay, graph, raw_db):
    shop = prepaid_shop(raw_db)
    order, link = whatsapp_order(api, graph, raw_db, shop)
    assert hook(api, razorpay.pay_link(link)).status_code == 200
    raw_db.run("UPDATE ap.orders SET expires_at = now() - interval '1 second' WHERE id = %s", (order,))
    api.post("/v1/internal/maintenance", headers=TOKEN)
    api.post("/v1/internal/maintenance", headers=TOKEN)
    assert job_status(raw_db, order) == ["expired"]
    assert [r["amount"] for r in razorpay.refunds if r["payment_id"] == raw_db.one(
        "SELECT payment_id FROM ap.razorpay_payments WHERE link_id = %s", (link,))] == [615]


def test_an_unpaid_link_expires_after_20_minutes_with_a_clear_message(api, razorpay, graph, raw_db):
    shop = prepaid_shop(raw_db)
    order, link = whatsapp_order(api, graph, raw_db, shop)
    pay_by = raw_db.one("SELECT expires_at - submitted_at FROM ap.orders WHERE id = %s", (order,))
    assert pay_by.total_seconds() == 20 * 60
    assert abs(razorpay.links[link]["expire_by"] - raw_db.one("SELECT extract(epoch FROM expires_at)::bigint FROM ap.orders WHERE id = %s", (order,))) <= 1
    raw_db.run("UPDATE ap.orders SET expires_at = now() - interval '1 second' WHERE id = %s", (order,))
    before = len(graph.sent)
    api.post("/v1/internal/maintenance", headers=TOKEN)
    api.post("/v1/internal/maintenance", headers=TOKEN)
    assert job_status(raw_db, order) == ["expired"]
    assert texts(graph, before) == [f"Your payment link for *{shop_name(raw_db, shop)}* has expired, so nothing was sent and no money was taken. "
                                    "Send your PDF again to start over."]
    assert raw_db.one("SELECT count(*) FROM ap.prepaid_contacts WHERE order_id = %s", (order,)) == 0
    # Razorpay's own "expired" message afterwards changes nothing; money that still arrives goes back whole
    lk = razorpay.links[link]
    assert hook(api, razorpay.signed("payment_link.expired", {"payment_link": {"entity": {"id": link, "notes": lk["notes"]}}})).status_code == 200
    assert hook(api, razorpay.pay_link(link)).status_code == 200
    assert job_status(raw_db, order) == ["expired"]
    api.post("/v1/internal/maintenance", headers=TOKEN)
    assert [r["amount"] for r in razorpay.refunds if r["notes"]["ap_reason"] == "late_payment"] == [615]


def test_when_razorpay_cannot_open_a_link_the_order_is_cancelled_and_the_customer_told(api, razorpay, graph, raw_db):
    shop = prepaid_shop(raw_db)
    razorpay.fail = True
    pnid = str(uuid.uuid4().int)[:15]
    cid = raw_db.one("INSERT INTO ap.intake_channels (shop_id, kind, external_id) VALUES (%s, 'whatsapp_cloud', %s) RETURNING id",
                     (shop.id, pnid))
    graph.files["9001"] = pdfs.blank(2)
    assert send(api, notification(pnid, pdf_message("9001"))).status_code == 200
    draft = raw_db.one("SELECT id::text FROM ap.intake_drafts WHERE channel_id = %s", (cid,))
    before = len(graph.sent)
    assert send(api, notification(pnid, tap_message("c", draft))).status_code == 200
    order = raw_db.one("SELECT order_id FROM ap.intake_drafts WHERE id = %s", (draft,))
    assert job_status(raw_db, order) == ["cancelled"]
    assert texts(graph, before) == [f"We couldn't open the payment just now, so nothing was sent to *{shop_name(raw_db, shop)}*. "
                                    "Please send your PDF again in a few minutes."]


# ------------------------------------------------------------------ the website
def test_the_website_pay_button_gives_the_razorpay_link(api, razorpay, raw_db):
    from conftest import Flow
    shop = prepaid_shop(raw_db)
    f = Flow(api, shop)
    f.full(pdfs.blank(3))
    r = api.post(f"/v1/orders/{f.order_id}/pay", headers=f.h)
    assert r.status_code == 200, r.text
    link = raw_db.one("SELECT external_ref FROM ap.payments WHERE order_id = %s", (f.order_id,))
    assert r.json()["checkout_url"] == razorpay.links[link]["short_url"]
    assert razorpay.links[link]["callback_url"] == f"http://web.test/o/{f.order_id}?from=payment"
    again = api.post(f"/v1/orders/{f.order_id}/pay", headers=f.h)               # pressed twice: the same link
    assert again.json()["checkout_url"] == r.json()["checkout_url"] and len(razorpay.links) == 1


def test_a_shop_with_online_payment_off_is_unchanged(api, graph, raw_db, shop):
    pnid = str(uuid.uuid4().int)[:15]
    cid = raw_db.one("INSERT INTO ap.intake_channels (shop_id, kind, external_id) VALUES (%s, 'whatsapp_cloud', %s) RETURNING id",
                     (shop.id, pnid))
    graph.files["9002"] = pdfs.blank(2)
    send(api, notification(pnid, pdf_message("9002")))
    draft = raw_db.one("SELECT id::text FROM ap.intake_drafts WHERE channel_id = %s", (cid,))
    before = len(graph.sent)
    send(api, notification(pnid, tap_message("c", draft)))
    assert texts(graph, before)[0].endswith(": show it and pay at the counter.")
    order = raw_db.one("SELECT order_id FROM ap.intake_drafts WHERE id = %s", (draft,))
    assert job_status(raw_db, order) == ["awaiting_approval"]
    assert raw_db.one("SELECT count(*) FROM ap.prepaid_contacts WHERE order_id = %s", (order,)) == 0


def shop_name(raw_db, shop):
    return raw_db.one("SELECT name FROM ap.shops WHERE id = %s", (shop.id,))


def at_shop(agent, raw_db, order):
    """The jobs of this order that the shop's computer is given."""
    ids = {r[0] for r in raw_db.rows("SELECT id::text FROM ap.jobs WHERE order_id = %s", (order,))}
    return [j for j in agent.poll().json()["jobs"] if j["job_id"] in ids]


def test_only_the_signed_webhook_confirms_refresh_and_pay_again_never_do(api, razorpay, raw_db):
    """Razorpay already shows the link paid, but its webhook has not come: nothing reaches the shop (H-35)."""
    from conftest import Flow
    shop = prepaid_shop(raw_db)
    f = Flow(api, shop)
    f.full(pdfs.blank(3))
    assert api.post(f"/v1/orders/{f.order_id}/pay", headers=f.h).status_code == 200
    link = raw_db.one("SELECT external_ref FROM ap.payments WHERE order_id = %s", (f.order_id,))
    razorpay.links[link]["status"] = "paid"                                # what the redirect and a fetch would say
    r = api.post(f"/v1/orders/{f.order_id}/payment/refresh", headers=f.h)
    assert r.status_code == 200 and r.json()["payment_status"] == "pending"
    api.post(f"/v1/orders/{f.order_id}/pay", headers=f.h)                  # pressed again after paying
    assert job_status(raw_db, f.order_id) == ["awaiting_payment"]
    assert raw_db.one("SELECT status::text FROM ap.payments WHERE order_id = %s", (f.order_id,)) == "pending"
    assert hook(api, razorpay.pay_link(link)).status_code == 200            # the webhook: now it counts
    assert job_status(raw_db, f.order_id) == ["awaiting_approval"]
