"""Migration 0025: the daily pilot numbers (G-50). Counts and times only, kept after the raw rows are gone."""
import uuid

from dbtools import sha


def today(db):
    return db.one("SELECT ap.pilot_today()")


def test_shop_day_counts_orders_outcomes_pages_money_and_wait(shop, db):
    device = shop.device()
    a = shop.submitted_order(pages=(3,), copies=2)                    # 6 pages, 1200 paise
    b = shop.submitted_order(pages=(5,), color=True)
    shop.submitted_order(pages=(1,))                                  # left waiting
    assert db.call("approve_job", a["job_ids"][0], device)["result"] == "ok"
    db.run("UPDATE ap.jobs SET status = 'completed' WHERE id = %s", (a["job_ids"][0],))
    assert db.call("reject_job", b["job_ids"][0], device, "blurred")["result"] == "ok"
    db.run("SELECT ap.pilot_count_order(%s, 'upi_link_open')", (a["order_id"],))
    db.run("SELECT ap.pilot_count_order(%s, 'upi_link_open')", (a["order_id"],))

    m = db.one("SELECT ap.pilot_shop_day(%s, ap.pilot_today())", (shop.id,))
    assert m["orders"] == 3 and m["orders_web"] == 3 and m["orders_whatsapp"] == 0
    assert m["jobs"] == 3 and m["jobs_completed"] == 1 and m["jobs_rejected"] == 1 and m["jobs_open"] == 1
    assert m["jobs_colour"] == 1
    assert m["pages_completed"] == 6 and m["paise_completed"] == a["total"]
    assert m["approve_wait_p50_s"] >= 0                               # two decisions were made
    assert m["upi_link_taps"] == 2
    assert m["wa_files"] == 0 and m["wa_customers"] == 0
    assert "busiest_hour" in m
    text = str(m)
    assert a["short_code"] not in text and "file1.pdf" not in text   # nothing that points at an order or a file


def test_whatsapp_drafts_give_the_funnel_and_returning_customers(shop, db):
    cid = db.one("INSERT INTO ap.intake_channels (kind, external_id) VALUES ('whatsapp_cloud', %s) RETURNING id", (uuid.uuid4().hex[:20],))

    def draft(sender, state, days_ago=0):
        db.run("INSERT INTO ap.intake_drafts (channel_id, message_id, sender_hash, shop_id, object_key, byte_size, page_count, sha256, state, created_at, expires_at)"
               " VALUES (%s, %s, %s, %s, %s, 100, 2, repeat('a', 64), %s, now() - make_interval(days => %s), now() - make_interval(days => %s) + interval '1 hour')",
               (cid, uuid.uuid4().hex, sha(sender), shop.id, "k/" + uuid.uuid4().hex, state, days_ago, days_ago))

    draft("old-customer", "confirmed", days_ago=3)
    draft("old-customer", "confirmed")
    draft("new-customer", "expired")                                  # sent a PDF, never confirmed
    draft("new-customer", "cancelled")
    m = db.one("SELECT ap.pilot_shop_day(%s, ap.pilot_today())", (shop.id,))
    assert (m["wa_files"], m["wa_confirmed"], m["wa_abandoned"], m["wa_cancelled"]) == (3, 1, 1, 1)
    assert m["wa_customers"] == 2 and m["wa_customers_returning"] == 1


def test_whatsapp_scope_counts_reason_codes(db):
    cid = db.one("INSERT INTO ap.intake_channels (kind, external_id) VALUES ('whatsapp_cloud', %s) RETURNING id", (uuid.uuid4().hex[:20],))
    for reason in ("word_file", "word_file", "file_not_pdf"):
        db.run("SELECT ap.intake_record(%s, %s, 'ignored', %s, NULL)", (cid, uuid.uuid4().hex, reason))
    m = db.one("SELECT ap.pilot_whatsapp_day(ap.pilot_today())")
    assert m["ignored:word_file"] >= 2 and m["ignored:file_not_pdf"] >= 1


def test_rollup_sums_finished_days_once_and_is_cheap_after(shop, db):
    db.run("UPDATE ap.pilot_rollup_state SET last_day = NULL")
    first = db.call("pilot_rollup", None)
    assert first["result"] == "ok" and first["days"] == 14                       # the first run looks back two weeks
    assert db.call("pilot_rollup", None)["days"] == 0                            # nothing new: one row read
    newest = db.one("SELECT max(day) FROM ap.pilot_daily")
    assert newest < today(db)                                                   # today is never summed while it runs
    assert db.one("SELECT count(*) FROM ap.pilot_daily WHERE day = %s AND scope IN (%s, 'whatsapp')", (newest, shop.code)) == 2
    again = db.call("pilot_rollup", str(newest))                                 # forced: sums that day again
    assert again["days"] == 1
    rows = db.call("pilot_days", str(newest), str(newest))["days"]
    assert {r["scope"] for r in rows} >= {shop.code, "whatsapp"}


def test_counter_ignores_unknown_orders_and_bad_keys(shop, db):
    o = shop.submitted_order()
    assert db.call("pilot_count_order", str(uuid.uuid4()), "upi_link_open")["result"] == "order_not_found"
    assert db.call("pilot_count_order", o["order_id"], "Bad Key!")["result"] == "order_not_found"
