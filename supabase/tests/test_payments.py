"""Online payments and print mode (migrations 0025 and 0026; numbered 0022 and 0023 until 3 Dec, 0023 and 0024 until 4 Dec 2026), on a real database.

The three promises: nothing prints unless it is paid (or needs no payment), one confirmation authorises once, and
money goes back only when printing is impossible or a person decided."""
import uuid

from dbtools import sha
from test_completion_rule import GOOD


def status(db, job_id):
    return db.one("SELECT status FROM ap.jobs WHERE id=%s", (job_id,))


def pay_status(db, order):
    return db.one("SELECT status FROM ap.payments WHERE order_id=%s", (order["order_id"],))


def refunds(db, order):
    return db.rows("SELECT job_id, amount_paise, reason, status FROM ap.refunds WHERE order_id=%s ORDER BY requested_at, id",
                   (order["order_id"],))


def poll(db, device):
    secret = uuid.uuid4().hex
    db.run("UPDATE ap.devices SET credential_hash=%s WHERE id=%s", (sha(secret), device))
    res = db.call("agent_poll", device, sha(secret))
    assert res["result"] == "ok", res
    return {j["job_id"]: j for j in res["jobs"]}


def online(db, device):
    db.run("UPDATE ap.devices SET last_seen_at = now() WHERE id=%s", (device,))


def past(db, order, what="expires_at"):
    db.run(f"UPDATE ap.orders SET {what} = now() - interval '1 second' WHERE id=%s", (order["order_id"],))


def view(db, order):
    v = db.call("order_view", sha(order["secret"]))
    assert v["result"] == "ok", v
    return v


def price(db, job_id):
    return db.one("SELECT qi.amount_paise FROM ap.jobs j JOIN ap.quote_items qi ON qi.id = j.quote_item_id WHERE j.id=%s", (job_id,))


def print_it(db, device, outcome="completed"):
    c = db.call("claim_next_job", device, 300)
    assert c["result"] == "claimed", c
    db.call("mark_sent", c["attempt_id"], c["attempt_token"], device)
    r = db.call("report_outcome", c["attempt_id"], c["attempt_token"], device, outcome, GOOD if outcome == "completed" else {})
    assert r["result"] == "ok", r
    return c


# ---------------------------------------------------------------- nothing changes for a shop that is OFF
def test_a_shop_without_online_payments_works_as_before(shop, db):
    order = shop.submitted_order()
    assert status(db, order["job_ids"][0]) == "awaiting_approval" and pay_status(db, order) == "not_required"
    assert db.call("payment_start", order["order_id"], 45)["result"] == "payment_not_needed"
    v = view(db, order)
    assert v["pay_by"] is None and v["refund_status"] is None and v["refund_paise"] == 0 and v["approval_expires_at"]
    device = shop.device()
    assert db.call("reject_job", order["job_ids"][0], device)["result"] == "ok"
    assert refunds(db, order) == []


def test_a_free_order_needs_no_payment_even_when_payments_are_on(paid_shop, db):
    s = paid_shop()
    o = db.call("create_order", s.code, sha(uuid.uuid4().hex))
    d = db.call("register_document", o["order_id"], "a.pdf", 1000, f"orders/{o['order_id']}/{uuid.uuid4().hex}.pdf")
    db.call("finalize_document", d["document_id"], sha("x" + uuid.uuid4().hex), 1000, 1)
    q = db.call("create_quote", o["order_id"], [{"document_id": str(d["document_id"]), "copies": 1, "color": False, "duplex": False,
                                                 "page_range": None, "selected_pages": 1, "printed_sides": 1, "amount_paise": 0}], 0)
    res = db.call("submit_order", o["order_id"], q["quote_id"])
    assert res["payment_mode"] == "pay_at_counter" and res["payment_status"] == "not_required"
    assert status(db, res["job_ids"][0]) == "awaiting_approval"


# ---------------------------------------------------------------- unpaid: invisible and unprintable
def test_an_unpaid_order_waits_is_hidden_from_the_shop_and_cannot_print(paid_shop, db):
    s = paid_shop(); device = s.device()
    order = s.submitted_order(pages=(2, 3))
    assert [status(db, j) for j in order["job_ids"]] == ["awaiting_payment"] * 2
    assert db.one("SELECT mode::text, status::text, merchant_id FROM ap.payments WHERE order_id=%s", (order["order_id"],)) == \
        ("finflow", "pending", s.MERCHANT)
    minutes = db.one("SELECT extract(epoch FROM expires_at - now()) / 60 FROM ap.orders WHERE id=%s", (order["order_id"],))
    assert 19 < minutes <= 20
    assert poll(db, device) == {}
    assert db.call("approve_job", order["job_ids"][0], device)["result"] == "not_actionable"
    assert db.call("claim_next_job", device, 300)["result"] == "no_job"
    v = view(db, order)
    assert v["pay_by"] and v["approval_expires_at"] is None and v["can_cancel"] is True
    assert v["jobs"][0]["amount_paise"] == price(db, v["jobs"][0]["job_id"]) and v["jobs"][0]["refund_status"] is None


def test_a_job_forced_to_approved_without_payment_is_still_never_claimed(paid_shop, db):
    s = paid_shop(); device = s.device()
    order = s.submitted_order()
    db.run("UPDATE ap.jobs SET status='approved', approved_at=now() WHERE id=%s", (order["job_ids"][0],))
    assert db.call("claim_next_job", device, 300)["result"] == "no_job"
    assert status(db, order["job_ids"][0]) == "approved"


# ---------------------------------------------------------------- paying
def test_pressing_pay_twice_continues_the_same_attempt(paid_shop, db):
    s = paid_shop(); order = s.submitted_order()
    a = db.call("payment_start", order["order_id"], 45)
    b = db.call("payment_start", order["order_id"], 45)
    assert a["result"] == b["result"] == "ok" and a["attempt"] == b["attempt"] == 1 and a["payment_id"] == b["payment_id"]
    assert a["amount_paise"] == order["total"] and a["merchant_id"] == s.MERCHANT and a["quote_id"] == order["quote_id"]
    assert len(a["quote_items"]) == 1 and a["external_ref"] is None
    db.call("payment_attach", order["order_id"], 1, "pi_one")
    assert db.call("payment_start", order["order_id"], 45)["external_ref"] == "pi_one"


def test_manual_mode_a_confirmed_payment_sends_the_request_to_the_shopkeeper(paid_shop, db):
    s = paid_shop(); device = s.device()
    order = s.paid_order(pages=(2, 3))
    assert [status(db, j) for j in order["job_ids"]] == ["awaiting_approval"] * 2 and pay_status(db, order) == "paid"
    hour = db.one("SELECT extract(epoch FROM expires_at - now()) / 60 FROM ap.orders WHERE id=%s", (order["order_id"],))
    assert 59 < hour <= 60                                    # the hour to approve starts at the payment
    seen = poll(db, device)
    assert {str(j) for j in order["job_ids"]} == set(seen)
    assert all(j["payment_status"] == "paid" and j["refund_status"] is None for j in seen.values())
    assert db.call("claim_next_job", device, 300)["result"] == "no_job"      # paid is not approved
    assert db.call("approve_job", order["job_ids"][0], device)["result"] == "ok"
    print_it(db, device)
    assert status(db, order["job_ids"][0]) == "completed" and refunds(db, order) == []
    v = view(db, order)
    assert v["pay_by"] is None and v["payment_status"] == "paid"


def test_a_confirmation_told_twice_authorises_once(paid_shop, db):
    s = paid_shop("auto"); device = s.device(); online(db, device)
    order = s.submitted_order(); ref = s.start_payment(order)
    first = s.capture(order, ref, event_id="evt_same")
    assert first["applied"] is True
    print_it(db, device)
    assert status(db, order["job_ids"][0]) == "completed"
    assert s.capture(order, ref, event_id="evt_same").get("idempotent") is True          # the same message again
    assert s.capture(order, ref, event_id="evt_other_route").get("idempotent") is True   # the same payment, told another way
    assert status(db, order["job_ids"][0]) == "completed" and refunds(db, order) == []
    assert db.call("claim_next_job", device, 300)["result"] == "no_job"
    assert db.one("SELECT count(*) FROM ap.print_attempts WHERE job_id=%s", (order["job_ids"][0],)) == 1


def test_a_confirmation_that_is_not_the_payment_we_asked_for_changes_nothing(paid_shop, db):
    s = paid_shop(); order = s.submitted_order(); ref = s.start_payment(order)
    for kwargs in ({"amount": order["total"] - 1}, {"merchant": "m_somebody_else"}):
        res = s.capture(order, ref, **kwargs)
        assert res["result"] == "ok" and res["applied"] is False and res["mismatch"] is True
    other = s.submitted_order()
    res = db.call("payment_captured", "evt_" + uuid.uuid4().hex, ref, other["order_id"], other["quote_id"], order["total"], "INR", s.MERCHANT)
    assert res["mismatch"] is True
    res = db.call("payment_captured", "evt_" + uuid.uuid4().hex, ref, order["order_id"], order["quote_id"], order["total"], "USD", s.MERCHANT)
    assert res["mismatch"] is True
    assert pay_status(db, order) == "pending" and status(db, order["job_ids"][0]) == "awaiting_payment"
    assert db.one("SELECT count(*) FROM ap.events WHERE order_id=%s AND type='payment.mismatch'", (order["order_id"],)) == 4
    assert s.capture(order, ref)["applied"] is True           # the real one still works afterwards


def test_a_reference_we_do_not_know_yet_is_asked_for_again_not_swallowed(paid_shop, db):
    s = paid_shop(); order = s.submitted_order()
    st = db.call("payment_start", order["order_id"], 45)
    early = db.call("payment_captured", "evt_early", "pi_fast", order["order_id"], order["quote_id"], order["total"], "INR", s.MERCHANT)
    assert early["result"] == "try_again"
    db.call("payment_attach", order["order_id"], st["attempt"], "pi_fast")
    again = db.call("payment_captured", "evt_early", "pi_fast", order["order_id"], order["quote_id"], order["total"], "INR", s.MERCHANT)
    assert again["applied"] is True


def test_a_failed_payment_can_be_tried_again_and_a_second_payment_is_sent_back(paid_shop, db):
    s = paid_shop(); order = s.submitted_order()
    first = s.start_payment(order)
    assert db.call("payment_failed", "evt_f1", first)["applied"] is True
    assert pay_status(db, order) == "failed" and status(db, order["job_ids"][0]) == "awaiting_payment"
    assert db.call("payment_failed", "evt_f1", first).get("idempotent") is True
    st = db.call("payment_start", order["order_id"], 45)
    assert st["attempt"] == 2 and st["external_ref"] is None and pay_status(db, order) == "pending"
    db.call("payment_attach", order["order_id"], 2, "pi_second")
    assert s.capture(order, "pi_second")["applied"] is True
    # the first attempt turns out to have taken money as well: it goes back whole, nothing prints because of it
    late = s.capture(order, first)
    assert late["applied"] is False and late["refund"] == "duplicate_payment"
    assert refunds(db, order) == [(None, order["total"], "duplicate_payment", "requested")]
    assert db.one("SELECT payment_ref FROM ap.refunds WHERE order_id=%s", (order["order_id"],)) == first
    assert pay_status(db, order) == "paid" and status(db, order["job_ids"][0]) == "awaiting_approval"
    assert db.call("payment_failed", "evt_f2", first)["applied"] is False        # a late failure of the old attempt


def test_not_paid_in_time_closes_the_order_and_late_money_goes_back(paid_shop, db):
    s = paid_shop(); device = s.device()
    order = s.submitted_order(); ref = s.start_payment(order)
    past(db, order); db.call("sweep")
    assert status(db, order["job_ids"][0]) == "expired" and pay_status(db, order) == "failed"
    assert db.one("SELECT status FROM ap.orders WHERE id=%s", (order["order_id"],)) == "closed"
    assert db.call("payment_start", order["order_id"], 45)["result"] == "payment_too_late"
    assert poll(db, device) == {}                             # the shop never hears of a request that was never paid
    late = s.capture(order, ref)
    assert late["applied"] is False and late["refund"] == "late_payment"
    assert refunds(db, order) == [(None, order["total"], "late_payment", "requested")]
    assert status(db, order["job_ids"][0]) == "expired"
    v = view(db, order)
    assert v["refund_status"] == "pending" and v["refund_paise"] == order["total"]
    assert s.capture(order, ref)["applied"] is False and len(refunds(db, order)) == 1     # told again: one refund


# ---------------------------------------------------------------- AUTO
def test_auto_mode_takes_no_money_while_the_shop_computer_is_off(paid_shop, db):
    s = paid_shop("auto"); device = s.device()
    order = s.submitted_order()
    db.run("UPDATE ap.devices SET last_seen_at = now() - interval '10 minutes' WHERE id=%s", (device,))
    assert db.call("payment_start", order["order_id"], 45)["result"] == "shop_not_ready"
    assert db.one("SELECT attempt FROM ap.payments WHERE order_id=%s", (order["order_id"],)) == 0
    online(db, device)
    assert db.call("payment_start", order["order_id"], 45)["result"] == "ok"


def test_auto_mode_prints_without_approval_once_paid(paid_shop, db):
    s = paid_shop("auto"); device = s.device(); online(db, device)
    order = s.paid_order()
    job = order["job_ids"][0]
    assert status(db, job) == "approved" and db.one("SELECT auto_approved FROM ap.jobs WHERE id=%s", (job,)) is True
    assert db.one("SELECT expires_at FROM ap.orders WHERE id=%s", (order["order_id"],)) is None
    assert poll(db, device)[str(job)]["payment_status"] == "paid"
    print_it(db, device)
    assert status(db, job) == "completed"


def test_the_mode_is_the_one_in_force_when_the_order_was_sent(paid_shop, db):
    s = paid_shop("manual"); order = s.submitted_order()
    db.run("UPDATE ap.shops SET print_mode='auto' WHERE id=%s", (s.id,))
    ref = s.start_payment(order)
    assert s.capture(order, ref)["print_mode"] == "manual"
    assert status(db, order["job_ids"][0]) == "awaiting_approval"


def test_an_auto_job_nobody_picks_up_falls_back_to_needing_approval(paid_shop, db):
    s = paid_shop("auto"); device = s.device(); online(db, device)
    order = s.paid_order(); job = order["job_ids"][0]
    db.call("sweep")
    assert status(db, job) == "approved"                      # not yet 15 minutes
    db.run("UPDATE ap.jobs SET approved_at = now() - interval '16 minutes' WHERE id=%s", (job,))
    assert db.call("sweep")["auto_lapsed"] == 1
    assert status(db, job) == "awaiting_approval"
    assert db.call("claim_next_job", device, 300)["result"] == "no_job"
    assert db.one("SELECT expires_at > now() + interval '59 minutes' FROM ap.orders WHERE id=%s", (order["order_id"],)) is True
    assert poll(db, device)[str(job)]["approval_expires_at"] is not None
    assert db.call("approve_job", job, device)["result"] == "ok"
    db.run("UPDATE ap.jobs SET approved_at = now() - interval '16 minutes' WHERE id=%s", (job,))
    assert db.call("sweep")["auto_lapsed"] == 0               # approved by a person: it stays approved
    print_it(db, device)


# ---------------------------------------------------------------- refunds
def test_rejecting_one_paid_file_refunds_that_file_and_the_other_still_prints(paid_shop, db):
    s = paid_shop(); device = s.device()
    order = s.paid_order(pages=(2, 3)); a, b = order["job_ids"]
    assert db.call("reject_job", a, device)["result"] == "ok"
    amount = price(db, a)
    assert refunds(db, order) == [(uuid.UUID(a), amount, "rejected", "requested")]
    assert db.call("reject_job", a, device).get("idempotent") is True and len(refunds(db, order)) == 1
    assert db.call("approve_job", b, device)["result"] == "ok"
    print_it(db, device)
    assert status(db, b) == "completed" and len(refunds(db, order)) == 1
    v = view(db, order)
    assert [j["refund_status"] for j in v["jobs"]] == ["pending", None] and v["refund_status"] == "pending" and v["refund_paise"] == amount
    assert poll(db, device)[str(a)]["refund_status"] == "pending"

    todo = db.rows("SELECT * FROM ap.refunds_to_send(20)")
    mine = [r for r in todo if r[1] == order["ref"]]
    assert len(mine) == 1 and mine[0][2] == amount
    refund_id = mine[0][0]
    assert db.call("refund_sent", refund_id, None)["result"] == "ok"            # the payment service was not reachable
    assert refunds(db, order)[0][3] == "requested"
    assert db.call("refund_sent", refund_id, "rf_1")["result"] == "ok"
    assert refunds(db, order)[0][3] == "sent"
    assert [r for r in db.rows("SELECT * FROM ap.refunds_to_send(20)") if r[0] == refund_id] == []
    assert db.call("refund_result", "evt_r1", "rf_1", None, True)["result"] == "ok"
    assert db.call("refund_result", "evt_r1", "rf_1", None, True).get("idempotent") is True
    assert refunds(db, order)[0][3] == "succeeded"
    assert pay_status(db, order) == "paid"                    # only part of the money went back
    assert view(db, order)["refund_status"] == "refunded"


def test_when_every_file_is_refunded_the_payment_is_refunded(paid_shop, db):
    s = paid_shop(); device = s.device()
    order = s.paid_order(pages=(2, 3))
    for j in order["job_ids"]:
        db.call("reject_job", j, device)
    assert db.one("SELECT status FROM ap.orders WHERE id=%s", (order["order_id"],)) == "closed"
    for i, (refund_id, *_rest) in enumerate(db.rows("SELECT id FROM ap.refunds WHERE order_id=%s", (order["order_id"],))):
        db.call("refund_sent", refund_id, f"rf_{order['ref']}_{i}")
        assert pay_status(db, order) == "paid"
        db.call("refund_result", f"evt_{order['ref']}_{i}", None, refund_id, True)
    assert pay_status(db, order) == "refunded"
    assert view(db, order)["refund_paise"] == order["total"]


def test_a_refund_that_cannot_be_sent_ends_as_failed_for_a_person_to_settle(paid_shop, db):
    s = paid_shop(); device = s.device()
    order = s.paid_order(); db.call("reject_job", order["job_ids"][0], device)
    refund_id = db.one("SELECT id FROM ap.refunds WHERE order_id=%s", (order["order_id"],))
    for _ in range(30):
        db.call("refund_sent", refund_id, None)
    assert refunds(db, order)[0][3] == "failed" and view(db, order)["refund_status"] == "failed"
    assert db.call("refund_result", "evt_unknown", "rf_nobody", None, True)["result"] == "try_again"


def test_cancelling_before_paying_closes_the_payment_and_cancelling_after_refunds(paid_shop, db):
    s = paid_shop()
    unpaid = s.submitted_order(); ref = s.start_payment(unpaid)
    res = db.call("cancel_order", unpaid["order_id"])
    assert res["result"] == "ok" and res["void_ref"] == ref
    assert status(db, unpaid["job_ids"][0]) == "cancelled" and pay_status(db, unpaid) == "failed" and refunds(db, unpaid) == []
    assert s.capture(unpaid, ref)["refund"] == "late_payment"                    # paid in the same second: sent back

    paid = s.paid_order(pages=(1, 2))
    res = db.call("cancel_order", paid["order_id"])
    assert res["result"] == "ok" and res["void_ref"] is None
    assert sorted(r[1] for r in refunds(db, paid)) == [200, 400] and {r[2] for r in refunds(db, paid)} == {"cancelled"}


def test_a_paid_request_nobody_approves_in_the_hour_is_refunded(paid_shop, db):
    s = paid_shop(); order = s.paid_order()
    past(db, order); db.call("sweep")
    assert status(db, order["job_ids"][0]) == "expired"
    assert refunds(db, order) == [(uuid.UUID(order["job_ids"][0]), order["total"], "expired", "requested")]
    assert pay_status(db, order) == "paid"


def test_a_failed_paid_job_waits_an_hour_for_print_again_then_is_refunded_and_cannot_print(paid_shop, db):
    s = paid_shop(); device = s.device()
    order = s.paid_order(); job = order["job_ids"][0]
    db.call("approve_job", job, device)
    print_it(db, device, "failed")
    db.call("sweep")
    assert status(db, job) == "failed" and refunds(db, order) == []              # the hour has not passed
    assert db.call("resolve_job", job, device, "retry")["result"] == "ok"         # "Print again" inside the hour
    print_it(db, device, "failed")
    db.run("UPDATE ap.jobs SET updated_at = now() - interval '61 minutes' WHERE id=%s", (job,))
    assert db.call("sweep")["refunds_asked"] == 1
    assert refunds(db, order) == [(uuid.UUID(job), order["total"], "failed", "requested")]
    assert db.call("sweep")["refunds_asked"] == 0
    assert db.call("resolve_job", job, device, "retry")["result"] == "payment_required"
    assert status(db, job) == "failed"


def test_needs_attention_is_refunded_only_when_a_person_says_it_did_not_print(paid_shop, db):
    s = paid_shop(); device = s.device()
    order = s.paid_order(pages=(1, 1)); a, b = order["job_ids"]
    for j in (a, b):
        db.call("approve_job", j, device)
        print_it(db, device, "uncertain")
    db.run("UPDATE ap.jobs SET updated_at = now() - interval '3 hours' WHERE order_id=%s", (order["order_id"],))
    db.call("sweep")
    assert [status(db, j) for j in (a, b)] == ["needs_attention"] * 2 and refunds(db, order) == []
    assert db.call("resolve_job", a, device, "completed")["result"] == "ok"
    assert db.call("resolve_job", b, device, "failed")["result"] == "ok"
    assert refunds(db, order) == [(uuid.UUID(b), 200, "failed", "requested")]


# ---------------------------------------------------------------- settings
def test_the_shopkeeper_can_switch_payments_on_only_with_a_linked_account(shop, db):
    key = sha(uuid.uuid4().hex)
    assert db.call("shop_login_create", shop.code, "link", key, "owner")["result"] == "ok"
    before = db.call("shop_settings", key)
    assert (before["payments_available"], before["online_payments"], before["print_mode"]) == (False, False, "manual")
    assert db.call("shop_settings_update", key, None, None, None, True, None)["result"] == "invalid_items"
    assert db.call("shop_settings_update", key, None, None, None)["result"] == "ok"          # the older four-argument call
    db.run("UPDATE ap.shops SET finflow_merchant_id='m_linked', payment_rail='verified' WHERE id=%s", (shop.id,))
    assert db.call("shop_settings_update", key, None, None, None, None, "auto")["result"] == "invalid_items"   # auto needs payments
    on = db.call("shop_settings_update", key, None, None, None, True, "auto")
    assert (on["payments_available"], on["online_payments"], on["print_mode"], on["auto_available"]) == (True, True, "auto", True)
    off = db.call("shop_settings_update", key, None, None, None, False, None)
    assert (off["online_payments"], off["print_mode"]) == (False, "manual")                  # off puts the mode back
    assert db.call("shop_settings_update", key, None, None, None, None, "bogus")["result"] == "invalid_items"


# ---------------------------------------------------------------- upi_direct: the shopkeeper's approval is the confirmation
def claim_paid(db, shop, order):
    ref = shop.start_payment(order)
    res = db.call("payment_claimed", "evt_" + uuid.uuid4().hex, ref)
    assert res["result"] == "ok" and res["applied"] is True, res
    return ref


def test_the_shopkeeper_sets_up_upi_himself_and_auto_is_not_offered(shop, db):
    key = sha(uuid.uuid4().hex)
    db.call("shop_login_create", shop.code, "link", key, "owner")
    assert db.call("shop_payment_setup", key, "m_x", "bogus", "a@upi", "A")["result"] == "invalid_items"
    done = db.call("shop_payment_setup", key, "m_upi_1", "upi_direct", "shop@okbank", "Demo Shop")
    assert (done["payments_available"], done["payment_rail"], done["upi_vpa"], done["upi_payee_name"], done["auto_available"]) == \
        (True, "upi_direct", "shop@okbank", "Demo Shop", False)
    assert done["online_payments"] is False                                   # set up is not switched on
    assert db.call("shop_settings_update", key, None, None, None, True, "auto")["result"] == "invalid_items"
    assert db.call("shop_settings_update", key, None, None, None, True, None)["online_payments"] is True
    again = db.call("shop_payment_setup", key, "m_upi_1", "upi_direct", "new@okbank", "Demo Shop")      # a changed UPI ID
    assert again["upi_vpa"] == "new@okbank" and again["online_payments"] is True


def test_i_have_paid_shows_the_request_to_the_shop_but_nothing_can_print_on_it(upi_shop, db):
    device = upi_shop.device()
    order = upi_shop.submitted_order(pages=(1, 2))
    assert db.one("SELECT rail FROM ap.payments WHERE order_id=%s", (order["order_id"],)) == "upi_direct"
    assert poll(db, device) == {}
    ref = claim_paid(db, upi_shop, order)
    assert [status(db, j) for j in order["job_ids"]] == ["awaiting_approval"] * 2
    assert pay_status(db, order) == "pending"                                 # the customer's word is not proof
    seen = poll(db, device)
    assert len(seen) == 2 and all(j["payment_status"] == "pending" for j in seen.values())
    v = view(db, order)
    assert v["payment_claimed"] is True and v["payment_rail"] == "upi_direct" and v["pay_by"] is None and v["approval_expires_at"]
    db.run("UPDATE ap.jobs SET status='approved', approved_at=now() WHERE id=%s", (order["job_ids"][0],))   # forced past the shopkeeper
    assert db.call("claim_next_job", device, 300)["result"] == "no_job"
    assert db.call("payment_claimed", "evt_again", ref)["applied"] is False   # pressed again: nothing


def test_the_shopkeepers_approval_confirms_the_payment_and_then_it_prints(upi_shop, db):
    device = upi_shop.device()
    order = upi_shop.submitted_order(pages=(1, 2)); a, b = order["job_ids"]
    ref = claim_paid(db, upi_shop, order)
    res = db.call("approve_job", a, device)
    assert res["result"] == "ok" and res["confirm_ref"] == ref
    assert pay_status(db, order) == "paid"
    assert db.one("SELECT count(*) FROM ap.events WHERE order_id=%s AND type='payment.confirmed_by_shop'", (order["order_id"],)) == 1
    print_it(db, device)
    assert status(db, a) == "completed"
    assert db.call("approve_job", b, device)["confirm_ref"] is None           # already confirmed with the first file
    # the payment service repeats what we told it: nothing changes
    assert upi_shop.capture(order, ref).get("idempotent") is True
    # one file rejected after the money was confirmed: its price is owed back
    c_order = upi_shop.submitted_order(pages=(1, 2)); c, d2 = c_order["job_ids"]
    claim_paid(db, upi_shop, c_order)
    db.call("approve_job", c, device); db.call("reject_job", d2, device)
    assert refunds(db, c_order) == [(uuid.UUID(d2), price(db, d2), "rejected", "requested")]


def test_a_claim_the_shopkeeper_rejects_ends_unpaid_with_nothing_owed(upi_shop, db):
    device = upi_shop.device()
    order = upi_shop.submitted_order()
    claim_paid(db, upi_shop, order)
    assert db.call("reject_job", order["job_ids"][0], device)["result"] == "ok"
    assert pay_status(db, order) == "failed" and refunds(db, order) == []
    assert db.one("SELECT status FROM ap.orders WHERE id=%s", (order["order_id"],)) == "closed"
    v = view(db, order)
    assert v["payment_claimed"] is True and v["refund_status"] is None


def test_a_claim_nobody_answers_in_the_hour_expires_unpaid(upi_shop, db):
    order = upi_shop.submitted_order()
    claim_paid(db, upi_shop, order)
    past(db, order); db.call("sweep")
    assert status(db, order["job_ids"][0]) == "expired" and pay_status(db, order) == "failed" and refunds(db, order) == []


def test_a_claim_on_the_verified_rail_is_ignored(paid_shop, db):
    s = paid_shop(); order = s.submitted_order(); ref = s.start_payment(order)
    assert db.call("payment_claimed", "evt_" + uuid.uuid4().hex, ref)["applied"] is False
    assert status(db, order["job_ids"][0]) == "awaiting_payment"
    assert db.call("payment_claimed", "evt_" + uuid.uuid4().hex, "pi_unknown")["result"] == "try_again"
