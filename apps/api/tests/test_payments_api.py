"""Online payment through the real application, a real PostgreSQL and the pretend payment service (FakeFinFlow).
Every confirmation goes through the same code as a real message from FinFlow. No real money, no network."""
import dataclasses
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

import pdfs
from app.finflow import FakeFinFlow, FinFlowError, HttpFinFlow, OffFinFlow, make_finflow, sign, verify_signature
from app.main import create_app
from app.settings import ConfigError, Settings, load_settings
from conftest import Flow
from dbtools import PaidShop
from sample_data import RULES
from test_agent_api import Agent
from test_shop_dashboard import H, key_for

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import ap_remote  # noqa: E402

TOKEN = {"X-Maintenance-Token": "m" * 40}


def err(r):
    return r.json()["error"]["code"]


@pytest.fixture
def pay_settings(settings):
    # its own signing key: its own limiter buckets, and the pretend service's secret is derived from it
    return dataclasses.replace(settings, finflow_backend="fake", signing_key="p" * 40, maintenance_token="m" * 40,
                               web_base_url="http://web.test").validate()


@pytest.fixture
def fake(pay_settings):
    return make_finflow(pay_settings)


@pytest.fixture
def api(pay_settings, fake, raw_db):
    """The API with the pretend payment service. Refunds other tests left unsent are put aside first: they name
    payments this test's pretend service has never heard of."""
    raw_db.run("UPDATE ap.refunds SET status = 'failed', finished_at = now() WHERE status = 'requested'")
    with TestClient(create_app(pay_settings, finflow=fake)) as c:
        c.headers["X-Forwarded-For"] = address()
        yield c


@pytest.fixture
def off(settings):
    """The API as it is by default: no payment service configured."""
    with TestClient(create_app(dataclasses.replace(settings, signing_key="o" * 40))) as c:
        c.headers["X-Forwarded-For"] = address()
        yield c


def address():
    """Each test comes from its own address, so the per-address limits of one test never meet another's."""
    n = uuid.uuid4().int
    return f"198.51.{n % 250 + 1}.{n // 250 % 250 + 1}"


def online_shop(raw_db, mode="manual"):
    shop = PaidShop(raw_db, mode)
    raw_db.run("UPDATE ap.rate_cards SET rules = %s::jsonb WHERE shop_id = %s", (json.dumps(RULES), shop.id))
    return shop


def sent(client, shop, pages=3):
    """One order of one file (2 rupees a page), sent. Returns the flow."""
    f = Flow(client, shop)
    f.submitted = f.full(pdfs.blank(pages))["submit"]
    return f


def pay(f):
    return f.c.post(f"/v1/orders/{f.order_id}/pay", headers=f.h)


def refresh(f, **kw):
    return f.c.post(f"/v1/orders/{f.order_id}/payment/refresh", headers=f.h, **kw)


def paying(f):
    """Presses Pay. Returns the payment's id at the pretend service."""
    r = pay(f)
    assert r.status_code == 200, r.text
    return r.json()["checkout_url"].rsplit("/", 1)[1]


def paid(client, shop, fake, pages=3):
    f = sent(client, shop, pages)
    f.intent = paying(f)
    assert fake.capture(f.intent) and fake.flush() == [200]
    return f


def captured(fake, intent_id, **changes):
    """A "payment.captured" message as FinFlow would send it, with some values changed."""
    i = fake.intents[intent_id]
    top = {k: changes.pop(k) for k in ("event_id", "occurred_at") if k in changes}
    return fake.event("payment.captured", i.id, {
        "payment_id": i.id, "external_order_id": i.order_id, "external_quote_id": i.quote_id, "merchant_id": i.merchant_id,
        "customer_id": i.order_id, "amount_paise": i.amount_paise, "currency": "INR", "new_status": "captured",
        "environment": "sandbox", **changes}, **top)


def hook(client, message, **headers):
    raw, sent_headers = message
    return client.post("/v1/webhooks/finflow", content=raw, headers={**sent_headers, **headers})


def payment(raw_db, f):
    return raw_db.rows("SELECT status::text, external_ref, attempt FROM ap.payments WHERE order_id = %s", (f.order_id,))[0]


def events(raw_db, f, kind):
    return raw_db.one("SELECT count(*) FROM ap.events WHERE order_id = %s AND type = %s", (f.order_id, kind))


# ------------------------------------------------------------------ a shop with payments OFF is exactly as before
def test_a_shop_without_online_payment_works_exactly_as_before(api, off, shop, raw_db):
    f = sent(api, shop)
    assert set(f.submitted) == {"order_id", "job_ids", "approval_expires_at", "payment_mode", "payment_status", "amount_paise"}
    assert (f.submitted["payment_mode"], f.submitted["payment_status"], f.submitted["amount_paise"]) == ("pay_at_counter", "not_required", 600)
    v = f.view().json()
    assert v["approval_expires_at"] is not None and (v["pay_by"], v["refund_status"], v["refund_paise"]) == (None, None, 0)
    assert v["jobs"][0]["status"] == "awaiting_approval" and v["jobs"][0]["refund_status"] is None
    assert api.get(f"/v1/shops/{shop.code}").json()["online_payments"] is False
    assert pay(f).status_code == 409 and err(pay(f)) == "payment_not_needed"
    assert refresh(f).json() == {"payment_status": "not_required"}

    # and with no payment service configured at all (the default)
    assert off.get(f"/v1/shops/{shop.code}").json()["online_payments"] is False
    g = sent(off, shop)
    assert pay(g).status_code == 503 and err(pay(g)) == "payments_unavailable"
    assert off.post("/v1/webhooks/finflow", content=b"{}").status_code == 404
    assert off.get("/v1/dev-finflow/checkout/pi_x").status_code == 404
    assert g.cancel().status_code == 200


# ------------------------------------------------------------------ pay
def test_pay_gives_a_link_and_pressing_it_again_never_makes_a_second_payment(api, fake, raw_db):
    shop = online_shop(raw_db)
    assert api.get(f"/v1/shops/{shop.code}").json()["online_payments"] is True
    f = sent(api, shop)
    assert (f.submitted["payment_mode"], f.submitted["payment_status"], f.submitted["amount_paise"]) == ("finflow", "pending", 600)
    v = f.view().json()
    assert v["pay_by"] is not None and v["approval_expires_at"] is None and v["can_cancel"] is True
    assert v["jobs"][0]["status"] == "awaiting_payment" and v["jobs"][0]["customer_message"] == "Waiting for your payment."
    assert v["jobs"][0]["amount_paise"] == 600
    agent = Agent(api, shop, raw_db)
    assert agent.poll().json()["jobs"] == []                                   # the shop never sees an unpaid request

    first = pay(f)
    assert first.status_code == 200, first.text
    url = first.json()["checkout_url"]
    assert url.startswith("http://testserver/v1/dev-finflow/checkout/pi_") and first.json()["pay_by"] is not None
    assert pay(f).json() == first.json() and pay(f).json() == first.json()
    assert len(fake.intents) == 1
    intent = fake.intents[url.rsplit("/", 1)[1]]
    assert (intent.order_id, intent.amount_paise, intent.merchant_id, intent.currency) == (f.order_id, 600, PaidShop.MERCHANT, "INR")
    assert payment(raw_db, f) == ("pending", intent.id, 1)
    assert raw_db.one("SELECT count(*) FROM ap.payment_attempts WHERE external_ref = %s", (intent.id,)) == 1

    wrong = {"X-Order-Secret": "0" * 64}
    assert api.post(f"/v1/orders/{f.order_id}/pay", headers=wrong).status_code == 404
    assert api.post(f"/v1/orders/{f.order_id}/payment/refresh", headers=wrong).status_code == 404
    assert api.post(f"/v1/orders/{uuid.uuid4()}/pay", headers=f.h).status_code == 404
    draft = Flow(api, shop)
    draft.create_order()
    assert pay(draft).status_code == 409 and err(pay(draft)) == "payment_not_needed"            # nothing to pay yet
    assert refresh(draft).status_code == 409

    # an unpaid request is not a job "sent to the shop" in the founder report
    report = api.get(f"/v1/internal/report/{shop.code}", headers=TOKEN).json()
    assert report["counts"] == {} and report["outcomes"]["jobs_sent_to_shop"] == 0
    assert report["online_payments"]["orders_not_paid"] == 1 and report["online_payments"]["orders_paid"] == 0


def test_pay_without_a_payment_service_says_so_and_changes_nothing(off, raw_db):
    shop = online_shop(raw_db)
    f = sent(off, shop)
    r = pay(f)
    assert r.status_code == 503 and err(r) == "payments_unavailable"
    assert payment(raw_db, f) == ("pending", None, 0)
    assert refresh(f).json() == {"payment_status": "pending"}
    assert f.cancel().status_code == 200


def test_when_the_payment_service_is_down_pay_says_so_and_a_later_try_continues_the_same_attempt(api, fake, raw_db):
    f = sent(api, online_shop(raw_db))
    fake.down = True
    for _ in range(2):
        r = pay(f)
        assert r.status_code == 503 and err(r) == "payments_unavailable"
    assert payment(raw_db, f) == ("pending", None, 1) and fake.intents == {}
    assert refresh(f).json() == {"payment_status": "pending"}
    fake.down = False
    intent = paying(f)
    assert payment(raw_db, f) == ("pending", intent, 1) and len(fake.intents) == 1


def test_auto_mode_takes_no_money_while_no_shop_computer_is_on(api, fake, raw_db):
    shop = online_shop(raw_db, "auto")
    f = sent(api, shop)
    r = pay(f)
    assert r.status_code == 409 and err(r) == "shop_not_ready" and fake.intents == {}
    agent = Agent(api, shop, raw_db)
    assert agent.poll().status_code == 200
    assert pay(f).status_code == 200


# ------------------------------------------------------------------ the payment service's messages
def test_a_message_is_used_only_when_it_is_signed_fresh_and_about_exactly_our_payment(api, fake, raw_db):
    f = sent(api, online_shop(raw_db))
    intent = paying(f)
    good = captured(fake, intent)
    raw, headers = good

    # forged: 401 and nothing else happens
    assert hook(api, good, **{"X-FinFlow-Signature": sign("another secret" * 4, raw)}).status_code == 401
    assert api.post("/v1/webhooks/finflow", content=raw, headers={"X-FinFlow-Event-Id": headers["X-FinFlow-Event-Id"]}).status_code == 401
    assert api.post("/v1/webhooks/finflow", content=raw.replace(b"600", b"601"), headers=headers).status_code == 401
    assert hook(api, good, **{"X-FinFlow-Signature": "v1=" + "0" * 64}).status_code == 401
    # signed, but not usable
    assert hook(api, good, **{"X-FinFlow-Event-Id": "evt_other"}).status_code == 400
    now = datetime.now(timezone.utc)
    assert hook(api, captured(fake, intent, occurred_at=now - timedelta(hours=25))).status_code == 400
    assert hook(api, captured(fake, intent, occurred_at=now + timedelta(minutes=10))).status_code == 400
    assert hook(api, captured(fake, intent, environment="live")).status_code == 200
    assert hook(api, captured(fake, intent, payment_id="pi_nobody")).status_code == 503       # a reference we do not know yet
    junk = b"this is not json"
    assert api.post("/v1/webhooks/finflow", content=junk, headers={"X-FinFlow-Signature": sign(fake.secret, junk), "X-FinFlow-Event-Id": "x"}).status_code == 200
    assert hook(api, fake.event("payment.created", intent, {"payment_id": intent, "environment": "sandbox"})).status_code == 200   # not acted on
    assert hook(api, fake.event("payment.captured", intent, {"environment": "sandbox", "payment_id": 7})).status_code == 200
    assert payment(raw_db, f)[0] == "pending" and events(raw_db, f, "payment.mismatch") == 0

    # the right signature on the wrong amount, order or shop account: answered 200, recorded as a mismatch, NOT paid
    for change in ({"amount_paise": 1}, {"external_order_id": str(uuid.uuid4())}, {"merchant_id": "m_someone_else"},
                   {"currency": "USD"}, {"external_quote_id": "not-a-uuid"}, {"amount_paise": "600"}):
        assert hook(api, captured(fake, intent, **change)).status_code == 200, change
    assert payment(raw_db, f)[0] == "pending" and events(raw_db, f, "payment.mismatch") == 6
    assert f.view().json()["jobs"][0]["status"] == "awaiting_payment"

    # the real one, before the customer is back; then the same one again, and the same news under another id
    assert hook(api, good).status_code == 200
    assert payment(raw_db, f)[0] == "paid"
    assert hook(api, good, **{"X-FinFlow-Signature": "v1=" + headers["X-FinFlow-Signature"]}).status_code == 200
    assert hook(api, captured(fake, intent)).status_code == 200
    assert events(raw_db, f, "payment.paid") == 1
    assert raw_db.one("SELECT count(*) FROM ap.payment_events WHERE event_id = %s", (headers["X-FinFlow-Event-Id"],)) == 1
    assert raw_db.one("SELECT count(*) FROM ap.refunds WHERE order_id = %s", (f.order_id,)) == 0
    v = f.view().json()
    assert v["payment_status"] == "paid" and v["jobs"][0]["status"] == "awaiting_approval"
    assert v["pay_by"] is None and v["approval_expires_at"] is not None
    assert err(pay(f)) == "payment_not_needed"


def test_manual_mode_a_paid_job_reaches_the_shop_as_paid_and_still_needs_approval(api, fake, raw_db):
    shop = online_shop(raw_db)
    agent = Agent(api, shop, raw_db)
    f = paid(api, shop, fake)
    jobs = agent.poll().json()["jobs"]
    assert len(jobs) == 1 and (jobs[0]["status"], jobs[0]["payment_status"], jobs[0]["refund_status"]) == ("awaiting_approval", "paid", None)
    assert agent.post("/claim").json()["status"] == "no_job"                   # nothing prints before the shopkeeper says so
    assert agent.post(f"/jobs/{jobs[0]['job_id']}/approve").status_code == 200
    claim = agent.post("/claim").json()
    assert claim["status"] == "claimed" and claim["job_id"] == jobs[0]["job_id"]
    report = api.get(f"/v1/internal/report/{shop.code}", headers=TOKEN).json()
    assert report["outcomes"]["jobs_sent_to_shop"] == 1 and report["online_payments"]["orders_paid"] == 1


def test_auto_mode_the_test_payment_page_pays_and_the_job_prints_with_no_approval(api, fake, raw_db):
    shop = online_shop(raw_db, "auto")
    agent = Agent(api, shop, raw_db)
    agent.poll()
    f = sent(api, shop)
    intent = paying(f)
    page = api.get(f"/v1/dev-finflow/checkout/{intent}")
    assert page.status_code == 200 and "text/html" in page.headers["content-type"]
    assert "TEST PAYMENT, no real money" in page.text and "Rs 6.00" in page.text
    assert "Pay (test)" in page.text and "Fail (test)" in page.text and "http" not in page.text.split("<main>")[0]   # no outside file
    assert "form-action" not in page.headers["content-security-policy"]
    assert api.get("/v1/dev-finflow/checkout/pi_nobody").status_code == 404
    assert api.post(f"/v1/dev-finflow/checkout/{intent}/refund", follow_redirects=False).status_code == 404

    done = api.post(f"/v1/dev-finflow/checkout/{intent}/pay", follow_redirects=False)
    assert done.status_code == 303 and done.headers["location"] == f"http://web.test/o/{f.order_id}?from=payment"
    v = f.view().json()
    assert v["payment_status"] == "paid" and v["jobs"][0]["status"] == "approved" and v["approval_expires_at"] is None
    claim = agent.post("/claim").json()
    assert claim["status"] == "claimed" and claim["job_id"] == f.submitted["job_ids"][0]

    # the page is closed afterwards, and pressing again changes nothing
    assert "closed (captured)" in api.get(f"/v1/dev-finflow/checkout/{intent}").text
    assert api.post(f"/v1/dev-finflow/checkout/{intent}/fail", follow_redirects=False).status_code == 303
    assert payment(raw_db, f)[0] == "paid" and events(raw_db, f, "payment.paid") == 1


# ------------------------------------------------------------------ the customer is back and no message has arrived
def test_refresh_asks_the_payment_service_itself_and_never_believes_the_caller(api, fake, raw_db):
    f = sent(api, online_shop(raw_db))
    intent = paying(f)
    assert refresh(f, json={"payment_status": "paid", "status": "captured"}).json() == {"payment_status": "pending"}
    assert fake.capture(intent)
    lost, fake.events = fake.events, []                                        # the message never arrives

    fake.down = True
    assert refresh(f).json() == {"payment_status": "pending"}                  # not the customer's problem
    fake.down = False
    real, fake.intents[intent] = fake.intents[intent], dataclasses.replace(fake.intents[intent], environment="live")
    assert refresh(f).json() == {"payment_status": "pending"}                  # a payment from the other environment
    fake.intents[intent] = real
    assert refresh(f).json() == {"payment_status": "paid"}
    assert refresh(f).json() == {"payment_status": "paid"}
    assert f.view().json()["jobs"][0]["status"] == "awaiting_approval"

    fake.events = lost                                                         # the message turns up after all
    assert fake.flush() == [200]
    assert payment(raw_db, f)[0] == "paid" and events(raw_db, f, "payment.paid") == 1
    assert raw_db.one("SELECT count(*) FROM ap.refunds WHERE order_id = %s", (f.order_id,)) == 0


def test_a_failed_payment_can_be_tried_again_with_a_new_link(api, fake, raw_db):
    f = sent(api, online_shop(raw_db))
    first = paying(f)
    assert api.post(f"/v1/dev-finflow/checkout/{first}/fail", follow_redirects=False).status_code == 303
    v = f.view().json()
    assert v["payment_status"] == "failed" and v["jobs"][0]["status"] == "awaiting_payment" and v["pay_by"] is not None
    second = paying(f)
    assert second != first and payment(raw_db, f) == ("pending", second, 2)

    # this one fails too, and its message has not reached us when the customer presses Pay again
    assert fake.fail(second)
    fake.events = []
    third = paying(f)
    assert third not in (first, second) and payment(raw_db, f) == ("pending", third, 3) and len(fake.intents) == 3
    assert fake.capture(third) and fake.flush() == [200]
    assert payment(raw_db, f)[0] == "paid" and events(raw_db, f, "payment.paid") == 1


def test_money_that_arrives_after_the_time_to_pay_is_sent_back(api, fake, raw_db):
    f = sent(api, online_shop(raw_db))
    intent = paying(f)
    raw_db.run("UPDATE ap.orders SET expires_at = now() - interval '1 second' WHERE id = %s", (f.order_id,))
    assert api.post("/v1/internal/maintenance", headers=TOKEN).status_code == 200
    v = f.view().json()
    assert (v["status"], v["payment_status"], v["jobs"][0]["status"]) == ("closed", "failed", "expired")
    assert err(pay(f)) == "payment_too_late"

    assert fake.capture(intent) and fake.flush() == [200]                      # the customer paid on the old page
    assert raw_db.rows("SELECT reason, status, amount_paise FROM ap.refunds WHERE order_id = %s", (f.order_id,)) == [("late_payment", "requested", 600)]
    assert f.view().json()["refund_status"] == "pending" and f.view().json()["jobs"][0]["status"] == "expired"
    ran = api.post("/v1/internal/maintenance", headers=TOKEN).json()
    assert ran["refunds_sent"] == 1 and ran["refunds_failed"] == 0
    assert [(r["payment_id"], r["amount_paise"], r["reason"]) for r in fake.refunds.values()] == [(intent, 600, "late_payment")]
    v = f.view().json()
    assert (v["refund_status"], v["refund_paise"]) == ("refunded", 600)
    assert api.post("/v1/internal/maintenance", headers=TOKEN).json()["refunds_sent"] == 0 and len(fake.refunds) == 1


def test_a_lost_message_for_an_order_that_ran_out_of_time_is_found_by_refresh(api, fake, raw_db):
    f = sent(api, online_shop(raw_db))
    intent = paying(f)
    assert fake.capture(intent)
    fake.events = []
    raw_db.run("UPDATE ap.orders SET expires_at = now() - interval '1 second' WHERE id = %s", (f.order_id,))
    assert api.post("/v1/internal/maintenance", headers=TOKEN).status_code == 200
    assert refresh(f).json() == {"payment_status": "failed"}                   # too late to print: the money goes back
    assert raw_db.one("SELECT reason FROM ap.refunds WHERE order_id = %s", (f.order_id,)) == "late_payment"


# ------------------------------------------------------------------ refunds
def test_rejecting_a_paid_job_sends_its_price_back(api, fake, raw_db):
    shop = online_shop(raw_db)
    agent = Agent(api, shop, raw_db)
    f = paid(api, shop, fake)
    job = f.submitted["job_ids"][0]
    fake.hold = True                                                           # the payment service takes its time
    assert agent.post(f"/jobs/{job}/reject", json={}).status_code == 200
    refund = list(fake.refunds.values())
    assert len(refund) == 1 and (refund[0]["payment_id"], refund[0]["amount_paise"], refund[0]["reason"]) == (f.intent, 600, "rejected")
    assert uuid.UUID(refund[0]["cancellation_id"])                             # our refund id
    assert raw_db.rows("SELECT status, external_ref FROM ap.refunds WHERE order_id = %s", (f.order_id,)) == [("sent", refund[0]["id"])]
    v = f.view().json()
    assert (v["refund_status"], v["refund_paise"], v["jobs"][0]["refund_status"], v["payment_status"]) == ("pending", 600, "pending", "paid")
    mine = next(j for j in agent.poll().json()["jobs"] if j["job_id"] == job)
    assert (mine["status"], mine["payment_status"], mine["refund_status"]) == ("rejected", "paid", "pending")

    assert fake.flush() == [200]                                               # "refund.succeeded"
    v = f.view().json()
    assert (v["refund_status"], v["jobs"][0]["refund_status"], v["payment_status"]) == ("refunded", "refunded", "refunded")
    assert next(j for j in agent.poll().json()["jobs"] if j["job_id"] == job)["refund_status"] == "refunded"
    assert api.post("/v1/internal/maintenance", headers=TOKEN).json()["refunds_sent"] == 0 and len(fake.refunds) == 1
    report = api.get(f"/v1/internal/report/{shop.code}", headers=TOKEN).json()
    assert report["online_payments"]["refunds"] == {"succeeded": 1} and report["online_payments"]["refunds_a_person_must_settle"] == 0


def test_cancelling_closes_an_open_payment_and_refunds_a_paid_one(api, fake, raw_db):
    shop = online_shop(raw_db)
    unpaid = sent(api, shop)
    intent = paying(unpaid)
    assert unpaid.cancel().status_code == 200
    assert fake.intents[intent].status == "voided" and payment(raw_db, unpaid)[0] == "failed"
    assert unpaid.view().json()["status"] == "cancelled" and fake.refunds == {}
    assert "closed (voided)" in api.get(f"/v1/dev-finflow/checkout/{intent}").text
    assert api.post(f"/v1/dev-finflow/checkout/{intent}/pay", follow_redirects=False).status_code == 303
    assert payment(raw_db, unpaid)[0] == "failed"                              # a closed payment cannot be paid

    stuck = sent(api, shop)
    paying(stuck)
    fake.down = True                                                           # the payment service cannot be told
    assert stuck.cancel().status_code == 200 and stuck.view().json()["status"] == "cancelled"
    fake.down = False

    f = paid(api, shop, fake)
    assert f.cancel().status_code == 200
    v = f.view().json()
    assert (v["status"], v["refund_status"], v["refund_paise"], v["payment_status"]) == ("cancelled", "refunded", 600, "refunded")
    assert [r["reason"] for r in fake.refunds.values()] == ["cancelled"]


def test_one_refund_that_cannot_be_sent_does_not_stop_the_ones_behind_it(api, fake, raw_db):
    shop = online_shop(raw_db)
    agent = Agent(api, shop, raw_db)
    first, second = paid(api, shop, fake), paid(api, shop, fake)
    fake.refuse_refunds.add(first.intent)
    for f in (first, second):
        assert agent.post(f"/jobs/{f.submitted['job_ids'][0]}/reject", json={}).status_code == 200
    status = lambda f: raw_db.rows("SELECT status, send_tries > 0 FROM ap.refunds WHERE order_id = %s", (f.order_id,))[0]  # noqa: E731
    assert status(first) == ("requested", True) and status(second) == ("succeeded", True)
    assert first.view().json()["refund_status"] == "pending" and second.view().json()["refund_status"] == "refunded"

    # the shop computer's poll sends what is left, once a minute
    fake.refuse_refunds.clear()
    fake.refunds_fail = True                                                   # and this time the refund itself fails
    raw_db.run("UPDATE ap.system_state SET last_sweep_at = now() - interval '2 minutes'")
    assert agent.poll().status_code == 200
    assert status(first) == ("failed", True)
    v = first.view().json()
    assert (v["refund_status"], v["jobs"][0]["refund_status"], v["payment_status"]) == ("failed", "failed", "paid")
    report = api.get(f"/v1/internal/report/{shop.code}", headers=TOKEN).json()
    assert report["online_payments"]["refunds_a_person_must_settle"] == 1


def test_a_shopkeeper_saying_it_did_not_print_sends_the_price_back(api, fake, raw_db):
    shop = online_shop(raw_db, "auto")
    agent = Agent(api, shop, raw_db)
    agent.poll()
    f = paid(api, shop, fake)
    claim = agent.post("/claim").json()
    assert claim["status"] == "claimed"
    assert agent.post(f"/attempts/{claim['attempt_id']}/outcome",
                      json={"attempt_token": claim["attempt_token"], "outcome": "uncertain", "evidence": {}}).status_code == 200
    assert fake.refunds == {}                                                  # needs attention: never refunded by itself
    assert agent.post(f"/jobs/{claim['job_id']}/resolve", json={"resolution": "failed"}).status_code == 200
    assert [r["reason"] for r in fake.refunds.values()] == ["failed"] and f.view().json()["refund_status"] == "refunded"
    assert agent.post(f"/jobs/{claim['job_id']}/resolve", json={"resolution": "retry"}).status_code == 409   # the money went back


# ------------------------------------------------------------------ UPI straight to the shop (rail "upi_direct")
UPI = {"upi_id": "  Ravi.Prints@OkAxis ", "payee_name": " Ravi Prints "}


def set_upi(client, key, **changes):
    return client.post("/v1/shop/payments/upi", headers=H(key), json={**UPI, **changes})


def upi_shop(api, shop, api_db_url):
    """The shopkeeper types his UPI ID and switches online payments on, on the dashboard. Returns his key."""
    key = key_for(api_db_url, shop.code)
    assert set_upi(api, key).status_code == 200
    assert api.post("/v1/shop/settings", headers=H(key), json={"online_payments": True}).status_code == 200
    return key


def said_paid(api, shop, fake, pages=3):
    """An order sent and paid as far as a customer can take it: "I have paid" pressed and the message delivered."""
    f = sent(api, shop, pages)
    f.intent = paying(f)
    assert fake.claim(f.intent) and fake.flush() == [200]
    return f


def test_the_shopkeeper_types_his_upi_id_and_that_is_the_whole_set_up(api, off, fake, shop, raw_db, api_db_url, monkeypatch):
    key = key_for(api_db_url, shop.code)
    now = api.get("/v1/shop/settings", headers=H(key)).json()
    assert (now["payments_can_be_set_up"], now["payments_available"], now["payment_rail"], now["upi_vpa"], now["upi_payee_name"],
            now["auto_available"]) == (True, False, None, None, None, False)

    # refused before anything is sent to the payment service
    for bad in ("ravi@", "@okaxis", "r@okaxis", "ravi@o", "ravi@1bank", "ravi prints@okaxis", "ravi@ok-axis", "ravi@ok@axis"):
        r = set_upi(api, key, upi_id=bad)
        assert r.status_code == 422 and err(r) == "invalid_upi_id", bad
    assert err(set_upi(api, key, upi_id="a@b")) == "invalid_request" and err(set_upi(api, key, payee_name="   ")) == "invalid_request"
    assert set_upi(api, "0" * 64).status_code == 401
    assert fake.merchants == {}
    api.headers["X-Forwarded-For"] = address()

    # the payment service cannot be reached, or refuses the UPI ID itself: said so, nothing stored
    fake.down = True
    r = set_upi(api, key)
    assert r.status_code == 503 and err(r) == "payments_unavailable"
    fake.down = False
    with monkeypatch.context() as m:
        m.setattr(fake, "upsert_merchant", lambda **_: (_ for _ in ()).throw(FinFlowError("refused", "invalid_upi_id")))
        r = set_upi(api, key)
        assert r.status_code == 422 and err(r) == "invalid_upi_id"
    r = set_upi(off, key)                                                      # an API with no payment service
    assert r.status_code == 503 and err(r) == "payments_unavailable"
    assert off.get("/v1/shop/settings", headers=H(key)).json()["payments_can_be_set_up"] is False
    assert raw_db.rows("SELECT finflow_merchant_id, payment_rail, upi_vpa FROM ap.shops WHERE id = %s", (shop.id,)) == [(None, None, None)]

    done = set_upi(api, key)
    assert done.status_code == 200, done.text
    v = done.json()
    assert (v["payments_available"], v["payment_rail"], v["upi_vpa"], v["upi_payee_name"], v["auto_available"], v["online_payments"],
            v["print_mode"]) == (True, "upi_direct", "ravi.prints@okaxis", "Ravi Prints", False, False, "manual")
    merchant = fake.merchants[str(shop.id)]                                    # the shop's own id is its name there
    assert merchant.id.startswith("m_") and (merchant.rail, merchant.upi_vpa) == ("upi_direct", "ravi.prints@okaxis")
    assert raw_db.one("SELECT finflow_merchant_id FROM ap.shops WHERE id = %s", (shop.id,)) == merchant.id
    assert api.get(f"/v1/shops/{shop.code}").json()["online_payments"] is False             # set up is not switched on

    on = api.post("/v1/shop/settings", headers=H(key), json={"online_payments": True})
    assert on.status_code == 200 and on.json()["online_payments"] is True
    assert api.post("/v1/shop/settings", headers=H(key), json={"print_mode": "auto"}).status_code == 422     # a person must confirm
    assert api.get(f"/v1/shops/{shop.code}").json()["online_payments"] is True

    # changing the UPI ID later is the same step: the same account at the payment service, payments stay on
    changed = set_upi(api, key, upi_id="ravi2@ybl").json()
    assert (changed["upi_vpa"], changed["online_payments"]) == ("ravi2@ybl", True)
    assert list(fake.merchants) == [str(shop.id)] and fake.merchants[str(shop.id)].id == merchant.id
    logged = [e[0] for e in raw_db.rows("SELECT data FROM ap.events WHERE shop_id = %s ORDER BY id", (shop.id,))]
    assert "okaxis" not in json.dumps(logged) and "ybl" not in json.dumps(logged)

    # the founder unlinking the account takes the UPI ID shown to the shopkeeper away with it
    assert api.post("/v1/internal/shop-update", headers=TOKEN, json={"code": shop.code, "finflow_merchant_id": None}).status_code == 200
    assert raw_db.rows("SELECT finflow_merchant_id, payment_rail, upi_vpa, upi_payee_name, online_payments FROM ap.shops WHERE id = %s",
                       (shop.id,)) == [(None, None, None, None, False)]

    api.headers["X-Forwarded-For"] = address()                                 # 10 tries per 10 minutes per address
    assert [set_upi(api, key, upi_id="nobody").status_code for _ in range(11)] == [422] * 10 + [429]


def test_upi_the_customer_says_paid_and_the_shopkeepers_approval_is_the_confirmation(api, fake, shop, raw_db, api_db_url):
    upi_shop(api, shop, api_db_url)
    agent = Agent(api, shop, raw_db)
    f = sent(api, shop)
    v = f.view().json()
    assert (v["payment_status"], v["payment_claimed"], v["payment_rail"]) == ("pending", False, "upi_direct")
    left = datetime.fromisoformat(v["pay_by"]) - datetime.now(timezone.utc)
    assert timedelta(minutes=19) < left <= timedelta(minutes=20)

    first = pay(f)
    assert first.status_code == 200 and pay(f).json() == first.json() and len(fake.intents) == 1
    intent = fake.intents[first.json()["checkout_url"].rsplit("/", 1)[1]]
    assert (intent.rail, intent.merchant_id, intent.amount_paise) == ("upi_direct", fake.merchants[str(shop.id)].id, 600)
    assert fake._extra[intent.id]["label"] == v["short_code"]
    assert agent.poll().json()["jobs"] == []                                   # the shop never sees an unpaid request

    page = api.get(f"/v1/dev-finflow/checkout/{intent.id}")
    assert "I have paid (test)" in page.text and "Ravi Prints, ravi.prints@okaxis" in page.text and "Pay (test)" not in page.text
    # a customer can never move a payment further than "says paid"
    assert api.post(f"/v1/dev-finflow/checkout/{intent.id}/pay", follow_redirects=False).status_code == 303
    assert not fake.capture(intent.id) and fake.intents[intent.id].status == "created" and fake.events == []
    done = api.post(f"/v1/dev-finflow/checkout/{intent.id}/claimed", follow_redirects=False)
    assert done.status_code == 303 and done.headers["location"] == f"http://web.test/o/{f.order_id}?from=payment"
    assert api.post(f"/v1/dev-finflow/checkout/{intent.id}/claimed", follow_redirects=False).status_code == 303      # pressed twice
    assert fake.intents[intent.id].status == "claimed" and events(raw_db, f, "payment.claimed") == 1

    # "customer says paid": in front of the shopkeeper, not paid, and nothing prints on the customer's word
    v = f.view().json()
    assert (v["payment_status"], v["payment_claimed"], v["jobs"][0]["status"]) == ("pending", True, "awaiting_approval")
    assert v["pay_by"] is None and v["approval_expires_at"] is not None
    jobs = agent.poll().json()["jobs"]
    assert len(jobs) == 1 and (jobs[0]["status"], jobs[0]["payment_status"], jobs[0]["payment_rail"]) == ("awaiting_approval", "pending", "upi_direct")
    assert agent.post("/claim").json()["status"] == "no_job"
    report = api.get(f"/v1/internal/report/{shop.code}", headers=TOKEN).json()["online_payments"]
    assert (report["orders_paid"], report["orders_said_paid_not_confirmed"]) == (0, 1)

    # his approval is the confirmation; the payment service is told afterwards
    assert agent.post(f"/jobs/{jobs[0]['job_id']}/approve").status_code == 200
    assert payment(raw_db, f)[0] == "paid" and fake.intents[intent.id].status == "captured"
    assert events(raw_db, f, "payment.confirmed_by_shop") == 1 and fake.events == []          # its "captured" message was accepted
    assert raw_db.one("SELECT count(*) FROM ap.refunds WHERE order_id = %s", (f.order_id,)) == 0
    mine = agent.poll().json()["jobs"][0]
    assert (mine["status"], mine["payment_status"]) == ("approved", "paid") and f.view().json()["payment_status"] == "paid"
    assert agent.post(f"/jobs/{jobs[0]['job_id']}/approve").status_code == 200                # again: nothing more happens
    assert events(raw_db, f, "payment.confirmed_by_shop") == 1
    claim = agent.post("/claim").json()
    assert claim["status"] == "claimed" and claim["job_id"] == jobs[0]["job_id"]
    report = api.get(f"/v1/internal/report/{shop.code}", headers=TOKEN).json()["online_payments"]
    assert (report["orders_paid"], report["orders_said_paid_not_confirmed"]) == (1, 0)


def test_upi_approving_does_not_depend_on_the_payment_service(api, fake, shop, raw_db, api_db_url):
    upi_shop(api, shop, api_db_url)
    agent = Agent(api, shop, raw_db)
    f = said_paid(api, shop, fake)
    fake.down = True                                                           # it cannot be told
    assert agent.post(f"/jobs/{f.submitted['job_ids'][0]}/approve").status_code == 200
    assert payment(raw_db, f)[0] == "paid" and fake.intents[f.intent].status == "claimed"
    assert agent.post("/claim").json()["status"] == "claimed"


def test_upi_rejecting_what_the_customer_called_paid_closes_the_order_with_nothing_to_send_back(api, fake, shop, raw_db, api_db_url):
    upi_shop(api, shop, api_db_url)
    agent = Agent(api, shop, raw_db)
    f = said_paid(api, shop, fake)
    assert agent.post(f"/jobs/{f.submitted['job_ids'][0]}/reject", json={}).status_code == 200   # the money never arrived
    v = f.view().json()
    assert (v["status"], v["payment_status"], v["jobs"][0]["status"], v["refund_status"], v["refund_paise"]) == ("closed", "failed", "rejected", None, 0)
    assert fake.refunds == {} and raw_db.one("SELECT count(*) FROM ap.refunds WHERE order_id = %s", (f.order_id,)) == 0
    assert api.post("/v1/internal/maintenance", headers=TOKEN).json()["refunds_sent"] == 0
    assert agent.post(f"/jobs/{f.submitted['job_ids'][0]}/approve").status_code == 409


def test_upi_the_price_of_a_rejected_file_of_a_paid_order_is_owed_back_by_hand(api, fake, shop, raw_db, api_db_url):
    upi_shop(api, shop, api_db_url)
    agent = Agent(api, shop, raw_db)
    f = Flow(api, shop)
    f.create_order()
    docs = [f.upload(pdfs.blank(pages), f"file{pages}.pdf") for pages in (3, 2)]
    assert all(f.finalize(d).status_code == 200 for d in docs)
    quote = f.quote([{"document_id": d, "options": {}} for d in docs]).json()
    assert f.submit(quote["quote_id"]).status_code == 200 and quote["total_paise"] == 1000
    intent = paying(f)
    assert fake.claim(intent) and fake.flush() == [200]
    keep, owed = f.view().json()["jobs"]
    assert agent.post(f"/jobs/{keep['job_id']}/approve").status_code == 200    # the shopkeeper saw the money: paid
    assert agent.post(f"/jobs/{owed['job_id']}/reject", json={}).status_code == 200

    refund = list(fake.refunds.values())
    assert len(refund) == 1 and (refund[0]["payment_id"], refund[0]["amount_paise"], refund[0]["status"]) == (intent, owed["amount_paise"], "manual")
    assert fake.events == []                                                   # no message follows: the answer said everything
    assert raw_db.rows("SELECT status, external_ref, amount_paise FROM ap.refunds WHERE order_id = %s", (f.order_id,)) \
        == [("failed", refund[0]["id"], owed["amount_paise"])]
    v = f.view().json()
    assert (v["refund_status"], v["refund_paise"], v["payment_status"]) == ("failed", owed["amount_paise"], "paid")
    assert {j["job_id"]: j["refund_status"] for j in v["jobs"]} == {keep["job_id"]: None, owed["job_id"]: "failed"}
    mine = next(j for j in agent.poll().json()["jobs"] if j["job_id"] == owed["job_id"])
    assert (mine["status"], mine["refund_status"], mine["payment_rail"]) == ("rejected", "failed", "upi_direct")
    assert api.get(f"/v1/internal/report/{shop.code}", headers=TOKEN).json()["online_payments"]["refunds_a_person_must_settle"] == 1
    assert api.post("/v1/internal/maintenance", headers=TOKEN).json()["refunds_sent"] == 0 and len(fake.refunds) == 1
    claim = agent.post("/claim").json()
    assert claim["status"] == "claimed" and claim["job_id"] == keep["job_id"]  # the other file still prints


def test_upi_a_lost_i_have_paid_message_is_found_by_refresh(api, fake, shop, raw_db, api_db_url):
    upi_shop(api, shop, api_db_url)
    f = sent(api, shop)
    intent = paying(f)
    assert fake.claim(intent)
    lost, fake.events = fake.events, []                                        # the message never arrives
    assert f.view().json()["payment_claimed"] is False
    assert refresh(f).json() == {"payment_status": "pending"} and refresh(f).json() == {"payment_status": "pending"}
    v = f.view().json()
    assert (v["payment_claimed"], v["jobs"][0]["status"]) == (True, "awaiting_approval")
    fake.events = lost                                                         # and turns up after all
    assert fake.flush() == [200] and events(raw_db, f, "payment.claimed") == 1


def test_upi_i_have_paid_counts_only_from_the_payment_service_and_only_on_the_upi_rail(api, fake, shop, raw_db, api_db_url):
    upi_shop(api, shop, api_db_url)
    agent = Agent(api, shop, raw_db)
    f = sent(api, shop)
    intent = paying(f)
    message = fake.payment_event(dataclasses.replace(fake.intents[intent], status="claimed"), "created")
    raw, headers = message
    assert json.loads(raw)["schema_version"] == 2 and json.loads(raw)["payload"]["rail"] == "upi_direct" and json.loads(raw)["occurred_at"].endswith("Z")
    assert hook(api, message, **{"X-FinFlow-Signature": sign("somebody else" * 4, raw)}).status_code == 401           # forged
    assert api.post("/v1/webhooks/finflow", content=raw, headers={"X-FinFlow-Event-Id": headers["X-FinFlow-Event-Id"]}).status_code == 401
    assert hook(api, fake.event("payment.claimed", "pi_nobody", {"payment_id": "pi_nobody", "environment": "sandbox"})).status_code == 503
    assert hook(api, fake.event("payment.claimed", intent, {"payment_id": intent, "environment": "live"})).status_code == 200
    assert f.view().json()["payment_claimed"] is False and agent.poll().json()["jobs"] == []
    assert hook(api, message).status_code == 200                               # the real one
    assert f.view().json()["payment_claimed"] is True and len(agent.poll().json()["jobs"]) == 1

    # a shop whose payments a payment service confirms by itself: "I have paid" means nothing there
    other = online_shop(raw_db)
    g = sent(api, other)
    theirs = paying(g)
    assert fake.intents[theirs].rail == "verified" and not fake.claim(theirs)
    assert hook(api, fake.payment_event(dataclasses.replace(fake.intents[theirs], status="claimed"), "created")).status_code == 200
    v = g.view().json()
    assert (v["payment_claimed"], v["payment_rail"], v["jobs"][0]["status"]) == (False, "verified", "awaiting_payment")
    assert Agent(api, other, raw_db).poll().json()["jobs"] == [] and payment(raw_db, g)[0] == "pending"
    with pytest.raises(FinFlowError):
        fake.confirm_intent(theirs)                                            # and nobody can confirm it by word
    assert fake.capture(theirs) and fake.flush() == [200] and payment(raw_db, g)[0] == "paid"


def test_upi_a_payment_that_ran_out_or_was_closed_at_the_payment_service_is_closed_here(api, fake, shop, raw_db, api_db_url):
    upi_shop(api, shop, api_db_url)
    f = sent(api, shop)
    first = paying(f)
    assert fake.expire(first) and fake.flush() == [200]                        # "payment.expired"
    v = f.view().json()
    assert (v["payment_status"], v["payment_claimed"], v["jobs"][0]["status"]) == ("failed", False, "awaiting_payment")
    assert not fake.claim(first)                                               # a closed payment cannot be called paid
    second = paying(f)                                                         # the customer may try again
    assert second != first and payment(raw_db, f) == ("pending", second, 2)
    fake.void_intent(second)
    assert fake.flush() == [200] and payment(raw_db, f)[0] == "failed"         # "payment.voided"
    with pytest.raises(FinFlowError) as e:
        fake.confirm_intent(second)
    assert e.value.code == "payment_closed"


def test_the_founder_tool_can_link_an_account_on_either_rail(api, shop, raw_db, monkeypatch, capsys):
    for attr, value in (("HTTP", api), ("BASE", ""), ("token", lambda: "m" * 40)):
        monkeypatch.setattr(ap_remote, attr, value)
    row = lambda: raw_db.rows("SELECT finflow_merchant_id, payment_rail, online_payments, print_mode FROM ap.shops WHERE id = %s", (shop.id,))[0]  # noqa: E731
    with pytest.raises(SystemExit):
        ap_remote.main(["payments", shop.code, "--rail", "verified"])          # no account to say it about
    assert ap_remote.main(["payments", shop.code, "--link", "m_upi", "--rail", "upi_direct", "--on"]) == 0
    assert "returned by hand" in capsys.readouterr().out and row() == ("m_upi", "upi_direct", True, "manual")
    with pytest.raises(SystemExit):
        ap_remote.main(["payments", shop.code, "--mode", "auto"])              # nothing prints by itself on a UPI ID
    assert ap_remote.main(["payments", shop.code, "--rail", "verified", "--mode", "auto"]) == 0
    assert "returned by hand" not in capsys.readouterr().out and row() == ("m_upi", "verified", True, "auto")
    assert ap_remote.main(["payments", shop.code, "--rail", "upi_direct"]) == 0 and row() == ("m_upi", "upi_direct", True, "manual")
    assert ap_remote.main(["payments", shop.code, "--link", "m_other"]) == 0 and row() == ("m_other", "verified", True, "manual")


# ------------------------------------------------------------------ settings
def test_the_founder_links_the_account_and_the_shopkeeper_switches_payments_on(api, off, shop, raw_db, api_db_url, monkeypatch, capsys):
    key = key_for(api_db_url, shop.code)
    now = api.get("/v1/shop/settings", headers=H(key)).json()
    assert (now["payments_available"], now["online_payments"], now["print_mode"]) == (False, False, "manual")
    assert api.post("/v1/shop/settings", headers=H(key), json={"online_payments": True}).status_code == 422   # no account linked
    assert api.post("/v1/shop/settings", headers=H(key), json={"print_mode": "auto"}).status_code == 422
    assert api.post("/v1/shop/settings", headers=H(key), json={"print_mode": "sometimes"}).status_code == 422

    for attr, value in (("HTTP", api), ("BASE", ""), ("token", lambda: "m" * 40)):
        monkeypatch.setattr(ap_remote, attr, value)
    for refused in (["payments", shop.code], ["payments", shop.code, "--on"], ["payments", shop.code, "--mode", "auto"],
                    ["payments", shop.code, "--link", "m_1", "--unlink"], ["payments", shop.code, "--link", "x" * 101],
                    ["payments", shop.code, "--link", "m_1", "--mode", "auto"], ["payments", "NOP000", "--link", "m_1"]):
        with pytest.raises(SystemExit):
            ap_remote.main(refused)
    assert ap_remote.main(["payments", shop.code, "--link", "  m_shop_account_77 "]) == 0
    out = capsys.readouterr().out
    assert "payment account linked, online payments off, print mode manual." in out and "m_shop_account_77" not in out
    assert raw_db.rows("SELECT finflow_merchant_id, payment_rail FROM ap.shops WHERE id = %s", (shop.id,)) == [("m_shop_account_77", "verified")]
    assert api.get(f"/v1/shops/{shop.code}").json()["online_payments"] is False

    # linked: the shopkeeper may now switch it on, choose the mode, and switch it off again
    assert api.get("/v1/shop/settings", headers=H(key)).json()["payments_available"] is True
    on = api.post("/v1/shop/settings", headers=H(key), json={"online_payments": True})
    assert on.status_code == 200 and (on.json()["online_payments"], on.json()["print_mode"]) == (True, "manual")
    assert api.get(f"/v1/shops/{shop.code}").json()["online_payments"] is True
    assert api.post("/v1/shop/settings", headers=H(key), json={"print_mode": "auto"}).json()["print_mode"] == "auto"
    renamed = api.post("/v1/shop/settings", headers=H(key), json={"shop_name": "Paid Prints"}).json()
    assert (renamed["shop_name"], renamed["online_payments"], renamed["print_mode"]) == ("Paid Prints", True, "auto")
    back = api.post("/v1/shop/settings", headers=H(key), json={"online_payments": False}).json()
    assert (back["online_payments"], back["print_mode"]) == (False, "manual")

    # an API with no payment service: the switch is not offered and cannot be turned on; everything else still works
    seen = off.get("/v1/shop/settings", headers=H(key)).json()
    assert (seen["payments_available"], seen["online_payments"]) == (False, False)
    refused = off.post("/v1/shop/settings", headers=H(key), json={"online_payments": True})
    assert refused.status_code == 503 and err(refused) == "payments_unavailable"
    assert off.post("/v1/shop/settings", headers=H(key), json={"online_payments": False}).status_code == 200
    assert off.post("/v1/shop/settings", headers=H(key), json={"shop_name": "Test Shop"}).status_code == 200

    # the founder tool: all in one step, then unlink (which also switches payments off)
    assert ap_remote.main(["payments", shop.code.lower(), "--on", "--mode", "auto"]) == 0
    assert "online payments ON, print mode auto." in capsys.readouterr().out
    assert ap_remote.main(["payments", shop.code, "--on"]) == 0 and "(nothing changed)" in capsys.readouterr().out
    assert ap_remote.main(["payments", shop.code, "--mode", "manual"]) == 0
    assert "the shopkeeper then approves" in capsys.readouterr().out
    assert ap_remote.main(["payments", shop.code, "--mode", "auto"]) == 0
    capsys.readouterr()
    assert ap_remote.main(["payments", shop.code, "--unlink"]) == 0
    assert "payment account NOT linked, online payments off, print mode manual." in capsys.readouterr().out
    assert raw_db.rows("SELECT finflow_merchant_id, payment_rail, online_payments, print_mode FROM ap.shops WHERE id = %s", (shop.id,)) \
        == [(None, None, False, "manual")]
    logged = [e[0] for e in raw_db.rows("SELECT data FROM ap.events WHERE shop_id = %s AND type = 'shop.updated' ORDER BY id", (shop.id,))]
    assert [e["payments_linked"] for e in logged] == [True, True, True, True, False] and "m_shop_account_77" not in json.dumps(logged)
    for body in ({"online_payments": "yes"}, {"print_mode": "fast"}, {"finflow_merchant_id": 7}, {"finflow_merchant_id": "  "},
                 {"payment_rail": "cash"}, {"payment_rail": "verified"}):                # the last: a rail with no account
        assert api.post("/v1/internal/shop-update", headers=TOKEN, json={"code": shop.code, **body}).status_code == 422, body
    assert api.post("/v1/internal/shop-update", json={"code": shop.code, "online_payments": False}).status_code == 401


def test_the_founder_cannot_switch_payments_on_while_the_api_has_no_payment_service(settings, shop, raw_db):
    with TestClient(create_app(dataclasses.replace(settings, maintenance_token="m" * 40))) as c:
        linked = c.post("/v1/internal/shop-update", headers=TOKEN, json={"code": shop.code, "finflow_merchant_id": "m_1"})
        assert linked.status_code == 200 and linked.json()["payments_linked"] is True and linked.json()["online_payments"] is False
        on = c.post("/v1/internal/shop-update", headers=TOKEN, json={"code": shop.code, "online_payments": True})
        assert on.status_code == 503 and on.json()["error"]["code"] == "payments_unavailable"
        assert raw_db.one("SELECT online_payments FROM ap.shops WHERE id = %s", (shop.id,)) is False
        ran = c.post("/v1/internal/maintenance", headers=TOKEN).json()         # and no refund is ever tried
        assert (ran["refunds_sent"], ran["refunds_failed"]) == (0, 0)


# ------------------------------------------------------------------ configuration
def test_payment_settings_are_checked_before_the_api_starts():
    base = dict(database_url="postgresql://u@h/d", signing_key="s" * 40)
    plain = Settings(**base).validate()
    assert plain.finflow_backend == "off" and plain.finflow_environment == "sandbox" and plain.finflow_secret == ""
    assert isinstance(make_finflow(plain), OffFinFlow)
    with pytest.raises(FinFlowError):
        make_finflow(plain).get_intent("pi_1")

    fake = Settings(**base, finflow_backend="fake").validate()
    assert len(fake.finflow_secret) == 64 and fake.finflow_secret != "s" * 40 and isinstance(make_finflow(fake), FakeFinFlow)
    assert Settings(**base, finflow_backend="fake", finflow_webhook_secret="w" * 32).finflow_secret == "w" * 32
    live = dict(database_url="postgresql://u@h/d", storage_backend="supabase", supabase_url="https://x.supabase.co",
                supabase_secret_key="k", environment="production", allowed_origins=("https://a.example",))
    http = dict(finflow_backend="http", finflow_url="https://finflow.example", finflow_service_key="key", finflow_webhook_secret="w" * 32)
    assert isinstance(make_finflow(Settings(**live, **http).validate()), HttpFinFlow)
    assert Settings(**base, **{**http, "finflow_url": "http://127.0.0.1:8080"}).validate()
    for bad in (dict(base, finflow_backend="razorpay"), dict(base, finflow_environment="test"),
                dict(live, finflow_backend="fake", finflow_webhook_secret="w" * 32),             # never in production
                dict(base, finflow_backend="fake", finflow_webhook_secret="short"),
                dict(base, **{**http, "finflow_url": "http://finflow.example"}),
                dict(live, **{**http, "finflow_url": "http://127.0.0.1:8080"}),
                dict(base, **{**http, "finflow_url": ""}), dict(base, **{**http, "finflow_service_key": ""}),
                dict(base, **{**http, "finflow_webhook_secret": "w" * 31})):
        with pytest.raises(ConfigError):
            Settings(**bad).validate()
    secrets_shown = repr(Settings(**base, **http))
    assert "w" * 32 not in secrets_shown and "'key'" not in secrets_shown
    env = {"AUTOPRINT_V4_DATABASE_URL": "postgresql://u@h/d", "AUTOPRINT_V4_SIGNING_KEY": "s" * 40,
           "AUTOPRINT_V4_FINFLOW_BACKEND": " Fake ", "AUTOPRINT_V4_FINFLOW_ENVIRONMENT": "sandbox"}
    assert load_settings(env).finflow_backend == "fake"
    del env["AUTOPRINT_V4_FINFLOW_BACKEND"]
    assert load_settings(env).finflow_backend == "off"                         # the default: nothing is switched on by accident


def test_a_signature_is_the_hmac_of_the_exact_bytes():
    body = b'{"event_id":"evt_1"}'
    good = sign("secret-" * 6, body)
    assert len(good) == 64 and verify_signature("secret-" * 6, body, good) and verify_signature("secret-" * 6, body, "v1=" + good.upper())
    for secret, raw, header in (("secret-" * 6, body + b" ", good), ("other-" * 6, body, good), ("secret-" * 6, body, ""),
                                ("secret-" * 6, body, good[:-1]), ("", body, sign("", body)), ("secret-" * 6, body, "v1=é")):
        assert not verify_signature(secret, raw, header)


# ------------------------------------------------------------------ the real client (request building and parsing only)
def test_the_real_client_speaks_finflow_v2_as_its_spec_says():
    """F:\\Projects\\finflow-V2\\SPEC.md section 5.1, against a mock transport. Not the real service."""
    seen = []
    a_payment = {"id": "pi_1", "status": "created", "rail": "upi_direct", "checkout_url": "http://127.0.0.1:8100/pay/0123abcd",
                 "external_order_id": "o-1", "external_quote_id": "q-1", "quote_hash": "a" * 64, "merchant_id": "m_1",
                 "amount_paise": 600, "currency": "INR", "environment": "sandbox", "expires_at": "2026-10-07T04:45:00Z",
                 "claimed_at": None, "captured_at": None}

    def refused(status, code):
        return httpx.Response(status, json={"error": {"code": code, "message": "words that must not travel: key-123"}})

    def service(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        route = (request.method, request.url.path.removeprefix("/internal/v1"))
        body = json.loads(request.content) if request.content else None
        if route == ("PUT", "/merchants/shop-1"):
            if "@" not in body["upi_vpa"]:
                return refused(422, "invalid_upi_id")
            return httpx.Response(200, json={"merchant_id": "m_1", "external_ref": "shop-1", "display_name": body["display_name"],
                                             "rail": "upi_direct", "upi_vpa": body["upi_vpa"].lower(),
                                             "upi_payee_name": body["upi_payee_name"], "auto_confirm": False})
        if route == ("POST", "/payment-intents"):
            return httpx.Response(201, json=a_payment)
        if route == ("GET", "/payment-intents/pi_1"):
            return httpx.Response(200, json={**a_payment, "status": "claimed", "claimed_at": "2026-10-07T04:40:00Z"})
        if route == ("POST", "/payment-intents/pi_1/cancel-or-void"):
            return httpx.Response(200, json={**a_payment, "status": "voided"})
        if route == ("POST", "/payment-intents/pi_1/confirm"):
            return httpx.Response(200, json={**a_payment, "status": "captured"})
        if route == ("POST", "/payment-intents/pi_closed/confirm"):
            return refused(409, "payment_closed")
        if route == ("POST", "/refunds"):
            if body["payment_id"] == "pi_open":
                return refused(409, "not_captured")
            return httpx.Response(201, json={"id": "rf_1", "payment_id": body["payment_id"], "amount_paise": body["amount_paise"],
                                             "status": "manual" if body["payment_id"] == "pi_1" else "pending"})
        if route == ("GET", "/payment-intents/pi_text"):
            return httpx.Response(200, text="<html>gateway</html>")
        if route == ("GET", "/payment-intents/pi_list"):
            return httpx.Response(200, json=["pi_list"])
        if route == ("GET", "/payment-intents/pi_down"):
            raise httpx.ConnectError("no route to finflow.example with key key-123")
        return httpx.Response(500, json={"error": {"code": "Not A Code: key-123", "message": "inside"}})

    ff = HttpFinFlow("https://finflow.example/", "key-123", "sandbox", transport=httpx.MockTransport(service))

    shop = dict(external_ref="shop-1", display_name="Ravi Prints", upi_vpa="Ravi@OkAxis", upi_payee_name="Ravi")
    merchant = ff.upsert_merchant(**shop)
    assert (merchant.id, merchant.rail, merchant.upi_vpa, merchant.upi_payee_name) == ("m_1", "upi_direct", "ravi@okaxis", "Ravi")
    r = seen[0]
    assert r.method == "PUT" and str(r.url) == "https://finflow.example/internal/v1/merchants/shop-1"
    assert json.loads(r.content) == {"display_name": "Ravi Prints", "upi_vpa": "Ravi@OkAxis", "upi_payee_name": "Ravi"}
    ff.upsert_merchant(**{**shop, "upi_vpa": "ravi2@ybl"})
    ff.upsert_merchant(**shop)                 # back to the first UPI ID: a new key, or FinFlow would replay its old answer
    keys = [q.headers["idempotency-key"] for q in seen]
    assert len(set(keys)) == 3 and "okaxis" not in "".join(keys).lower() and "shop-1" not in "".join(keys)
    with pytest.raises(FinFlowError) as e:
        ff.upsert_merchant(**{**shop, "upi_vpa": "ravi"})
    assert e.value.code == "invalid_upi_id" and "key-123" not in str(e.value)

    del seen[:]
    when = datetime(2026, 10, 7, 10, 15, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    order = dict(idempotency_key="idem-1", order_id="o-1", quote_id="q-1", quote_hash="a" * 64, merchant_id="m_1",
                 amount_paise=600, expires_at=when, return_url="https://web.example/o/o-1?from=payment")
    made = ff.create_intent(**order, label="36YZ")
    assert (made.id, made.status, made.rail, made.checkout_url, made.amount_paise, made.order_id, made.quote_id, made.merchant_id,
            made.environment) == ("pi_1", "created", "upi_direct", "http://127.0.0.1:8100/pay/0123abcd", 600, "o-1", "q-1", "m_1", "sandbox")
    r = seen[0]
    assert r.method == "POST" and str(r.url) == "https://finflow.example/internal/v1/payment-intents"
    assert (r.headers["x-service-key"], r.headers["x-service-environment"], r.headers["idempotency-key"]) == ("key-123", "sandbox", "idem-1")
    assert json.loads(r.content) == {
        "external_order_id": "o-1", "external_quote_id": "q-1", "quote_hash": "a" * 64, "merchant_id": "m_1", "amount_paise": 600,
        "currency": "INR", "expires_at": "2026-10-07T04:45:00Z", "return_url": "https://web.example/o/o-1?from=payment", "label": "36YZ"}
    ff.create_intent(**order, label="not a label")                             # one FinFlow would refuse is left out
    ff.create_intent(**order)
    assert "label" not in json.loads(seen[1].content) and "label" not in json.loads(seen[2].content)

    del seen[:]
    assert ff.get_intent("pi_1").status == "claimed"
    ff.void_intent("pi_1")
    ff.confirm_intent("pi_1")
    ff.confirm_intent("pi_1")
    assert [(q.method, q.url.path.removeprefix("/internal/v1")) for q in seen] == [
        ("GET", "/payment-intents/pi_1"), ("POST", "/payment-intents/pi_1/cancel-or-void"),
        ("POST", "/payment-intents/pi_1/confirm"), ("POST", "/payment-intents/pi_1/confirm")]
    assert "idempotency-key" not in seen[0].headers and json.loads(seen[2].content) == {"confirmed_by": "merchant"}
    assert seen[2].headers["idempotency-key"] == seen[3].headers["idempotency-key"] != seen[1].headers["idempotency-key"]
    with pytest.raises(FinFlowError) as e:
        ff.confirm_intent("pi_closed")
    assert e.value.code == "payment_closed"

    del seen[:]
    refund = dict(idempotency_key="idem-2", cancellation_id="c-1", amount_paise=200, reason="rejected")
    owed = ff.create_refund(payment_id="pi_1", **refund)
    assert (owed.id, owed.status) == ("rf_1", "manual") and ff.create_refund(payment_id="pi_2", **refund).status == "accepted"
    assert seen[0].headers["idempotency-key"] == "idem-2"
    assert json.loads(seen[0].content) == {"payment_id": "pi_1", "external_cancellation_id": "c-1", "amount_paise": 200, "reason": "rejected"}
    with pytest.raises(FinFlowError) as e:
        ff.create_refund(payment_id="pi_open", **refund)
    assert e.value.code == "not_captured"

    # every request carries the two service headers, every POST and PUT a key, and no failure carries anything secret
    for failing in ("pi_text", "pi_list", "pi_down", "pi_500"):
        with pytest.raises(FinFlowError) as e:
            ff.get_intent(failing)
        assert "key-123" not in str(e.value) and "finflow.example" not in str(e.value) and "inside" not in str(e.value)
        assert e.value.__cause__ is None and e.value.code is None
    assert all(q.headers["x-service-key"] == "key-123" and q.headers["x-service-environment"] == "sandbox" for q in seen)
    assert all(("idempotency-key" in q.headers) == (q.method in ("POST", "PUT")) for q in seen)
