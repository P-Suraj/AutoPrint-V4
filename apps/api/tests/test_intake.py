"""Intake connectors (docs/INTAKE_DESIGN.md): WhatsApp Cloud API webhook and the generic endpoint, against a real
database and local storage. The Graph API is answered by an httpx MockTransport, never the network."""
import hashlib
import hmac
import json
import logging
import sys
import time
import uuid
from pathlib import Path
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

import pdfs
from app import intake as ik
from app.main import create_app
from app.settings import load_settings
from test_agent_api import Agent

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import ap_admin  # noqa: E402

APP_SECRET, ACCESS, VERIFY = "a" * 32, "t" * 40, "v" * 20
PHONE = "919876543210"
MEDIA_HOST = "https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=1"


# ------------------------------------------------------------------ caption parser
@pytest.mark.parametrize("text,copies,color,duplex,pages", [
    (None, 1, False, False, None),
    ("", 1, False, False, None),
    ("please print", 1, False, False, None),
    ("2 copies", 2, False, False, None),
    ("2copies", 2, False, False, None),
    ("1 copy", 1, False, False, None),
    ("2x", 2, False, False, None),
    ("x3", 3, False, False, None),
    ("3 x", 3, False, False, None),
    ("print 4 sets", 4, False, False, None),
    ("copies: 5", 5, False, False, None),
    ("two copies", 2, False, False, None),
    ("colour", 1, True, False, None),
    ("Color print", 1, True, False, None),
    ("coloured", 1, True, False, None),
    ("no colour", 1, False, False, None),
    ("black and white", 1, False, False, None),
    ("b/w 2 copies", 2, False, False, None),
    ("both sides", 1, False, True, None),
    ("double sided", 1, False, True, None),
    ("double-side", 1, False, True, None),
    ("duplex", 1, False, True, None),
    ("back to back", 1, False, True, None),
    ("2 sided", 1, False, True, None),
    ("pages 1-5", 1, False, False, "1-5"),
    ("page 2", 1, False, False, "2"),
    ("p 3,5-7", 1, False, False, "3,5-7"),
    ("p. 3, 5 - 7", 1, False, False, "3,5-7"),
    ("pages 1 to 4", 1, False, False, "1-4"),
    ("pg 2-3", 1, False, False, "2-3"),
    ("Pages 1–5 2 copies colour both sides", 2, True, True, "1-5"),
    ("page 5 copies 2", 2, False, False, "5"),
    ("2 copies x3", 2, False, False, None),           # the first reading wins
    ("500 copies", 1, False, False, None),           # out of range: default
    ("0 copies", 1, False, False, None),
    ("my 2024 notes", 1, False, False, None),
    ("chapter 3", 1, False, False, None),
    ("２ copies", 2, False, False, None),             # full-width digit, normalised
])
def test_caption_parser(text, copies, color, duplex, pages):
    c = ik.parse_caption(text)
    assert (c.copies, c.color, c.duplex, c.page_range) == (copies, color, duplex, pages)


def test_sender_label_keeps_only_name_and_last_four():
    assert ik.sender_label("Asha", "+91 98765 43210") == "Asha ··3210"
    assert ik.sender_label("A" * 70, PHONE) == "A" * 40 + " ··3210"
    assert ik.sender_label(None, PHONE) == "··3210"
    assert ik.sender_label("Bad\x00\nName", None) == "Bad Name"
    assert ik.sender_label(None, None) is None
    assert len(ik.sender_label("x" * 200, PHONE)) <= 60


def test_signature_check():
    body = b'{"a":1}'
    good = "sha256=" + hmac.new(APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert ik.valid_signature(APP_SECRET, body, good)
    assert not ik.valid_signature(APP_SECRET, body + b" ", good)
    assert not ik.valid_signature(APP_SECRET, body, None)
    assert not ik.valid_signature(APP_SECRET, body, good.replace("sha256=", "sha1="))
    assert not ik.valid_signature("", body, good)


def test_multipart_parser_keeps_binary_exact():
    data = b"%PDF-1.4\r\n--not-a-boundary\r\n\x00\xff" * 50
    req = httpx.Request("POST", "http://x/", files={"file": ("a.pdf", data, "application/pdf")}, data={"message_id": "m1"})
    body = req.read()
    fields = ik.parse_multipart(body, req.headers["content-type"])
    assert fields["file"] == (data, "a.pdf") and fields["message_id"][0] == b"m1"
    with pytest.raises(ValueError):
        ik.parse_multipart(body, "application/json")


# ------------------------------------------------------------------ fixtures
class Graph:
    """Answers the Graph API media lookup and the download (paths recorded in `calls`), and the replies AutoPrint
    sends (POST /{phone_number_id}/messages, bodies recorded in `sent`)."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.calls: list[str] = []
        self.sent: list[dict] = []
        self.fail_download = False
        self.fail_send = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {ACCESS}"
        if request.method == "POST" and request.url.path.endswith("/messages"):
            self.sent.append({"path": request.url.path, **json.loads(request.content)})
            if self.fail_send:
                return httpx.Response(500, json={"error": {}})
            return httpx.Response(200, json={"messages": [{"id": "wamid.out"}]})
        self.calls.append(request.url.path)
        if request.url.host == "graph.facebook.com":
            media_id = request.url.path.rsplit("/", 1)[-1]
            if media_id not in self.files:
                return httpx.Response(404, json={"error": {}})
            return httpx.Response(200, json={"url": MEDIA_HOST + media_id, "mime_type": "application/pdf",
                                             "file_size": len(self.files[media_id]), "id": media_id})
        if self.fail_download:
            return httpx.Response(500)
        return httpx.Response(200, content=self.files[request.url.params["mid"][1:]])


@pytest.fixture(autouse=True)
def roomy_sender_limit(monkeypatch):
    """Every test sends from the same number into one database: only the rate-limit test uses the real limit's idea."""
    monkeypatch.setattr(ik, "SENDER_LIMIT", (1000, 3600))


@pytest.fixture
def graph():
    return Graph()


@pytest.fixture
def wa_settings(settings):
    return replace(settings, whatsapp_app_secret=APP_SECRET, whatsapp_access_token=ACCESS, whatsapp_verify_token=VERIFY)


@pytest.fixture
def wa(wa_settings, graph):
    with TestClient(create_app(wa_settings, intake_transport=httpx.MockTransport(graph.handler))) as c:
        yield c


@pytest.fixture
def channel(shop, raw_db):
    pnid = str(uuid.uuid4().int)[:15]
    cid = raw_db.one("INSERT INTO ap.intake_channels (shop_id, kind, external_id) VALUES (%s, 'whatsapp_cloud', %s) RETURNING id",
                     (shop.id, pnid))
    return {"id": cid, "pnid": pnid}


def notification(pnid, *messages, name="Asha Rao"):
    return {"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"display_phone_number": "15550000000", "phone_number_id": pnid},
        "contacts": [{"profile": {"name": name}, "wa_id": PHONE}], "messages": list(messages)}}]}]}


def pdf_message(media_id, caption=None, msg_id=None, mime="application/pdf", sender=PHONE):
    doc = {"id": media_id, "mime_type": mime, "filename": "notes.pdf", "sha256": "x"}
    if caption is not None:
        doc["caption"] = caption
    return {"from": sender, "id": msg_id or f"wamid.{uuid.uuid4().hex}", "timestamp": now_ts(), "type": "document", "document": doc}


def now_ts(age_seconds: int = 0) -> str:
    return str(int(time.time()) - age_seconds)


def tap_message(action, draft_id, msg_id=None, sender=PHONE, kind="interactive"):
    """A reply-button tap: action "c" Confirm, "h" Change, "x" Cancel. kind "button": the template-button shape."""
    bid = f"ap:{action}:{draft_id}"
    m = {"from": sender, "id": msg_id or f"wamid.{uuid.uuid4().hex}", "timestamp": now_ts(), "type": kind}
    if kind == "button":
        m["button"] = {"payload": bid, "text": "Confirm"}
    else:
        m["interactive"] = {"type": "button_reply", "button_reply": {"id": bid, "title": "Confirm"}}
    return m


def drafts_in(raw_db, channel_id):
    return raw_db.rows("SELECT id::text, state, copies, color, duplex, page_range, object_key FROM ap.intake_drafts "
                       "WHERE channel_id = %s AND stored ORDER BY created_at, id", (channel_id,))


def drafts_of(raw_db, shop):
    return raw_db.rows("SELECT id::text, state FROM ap.intake_drafts WHERE shop_id = %s AND stored ORDER BY created_at", (shop.id,))


def confirm_all(wa, ch, raw_db, sender=PHONE):
    """Taps Confirm on every open draft of this channel (oldest first), as the customer would."""
    for (d,) in raw_db.rows("SELECT id::text FROM ap.intake_drafts WHERE channel_id = %s AND state IN ('pending', 'changing') "
                            "AND stored ORDER BY created_at, id", (ch["id"],)):
        assert send(wa, notification(ch["pnid"], tap_message("c", d, sender=sender))).status_code == 200


def said(graph, start=0):
    """The texts AutoPrint sent (an interactive message's body text), in order."""
    return [m["text"]["body"] if m["type"] == "text" else m["interactive"]["body"]["text"] for m in graph.sent[start:]]


def send(client, payload, secret=APP_SECRET, signature=None):
    body = json.dumps(payload).encode()
    sig = signature if signature is not None else "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    headers = {"Content-Type": "application/json"}
    if sig:
        headers["X-Hub-Signature-256"] = sig
    return client.post("/v1/intake/whatsapp", content=body, headers=headers)


def orders_of(raw_db, shop):
    return raw_db.rows("SELECT o.status::text, o.source, o.sender_label, o.sender_note FROM ap.orders o WHERE o.shop_id = %s "
                       "ORDER BY o.created_at", (shop.id,))


def message_row(raw_db, channel_id, msg_id):
    return raw_db.rows("SELECT result, reason, order_id IS NOT NULL FROM ap.intake_messages WHERE channel_id = %s AND message_id = %s",
                       (channel_id, msg_id))


# ------------------------------------------------------------------ WhatsApp
def test_whatsapp_routes_answer_404_when_not_configured(client):
    assert client.get("/v1/intake/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"}).status_code == 404
    assert client.post("/v1/intake/whatsapp", content=b"{}").status_code == 404


def test_settings_read_the_three_whatsapp_values():
    env = {"AUTOPRINT_V4_DATABASE_URL": "postgresql://x/y", "AUTOPRINT_V4_SIGNING_KEY": "k" * 40}
    assert not load_settings(env).whatsapp_enabled
    assert not load_settings({**env, "AUTOPRINT_V4_WHATSAPP_APP_SECRET": "s"}).whatsapp_enabled
    full = load_settings({**env, "AUTOPRINT_V4_WHATSAPP_APP_SECRET": "s", "AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN": "t",
                          "AUTOPRINT_V4_WHATSAPP_VERIFY_TOKEN": "v"})
    assert full.whatsapp_enabled and "whatsapp_app_secret" not in repr(full)


def test_verify_handshake(wa):
    ok = wa.get("/v1/intake/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "12345"})
    assert ok.status_code == 200 and ok.text == "12345" and ok.headers["content-type"].startswith("text/plain")
    assert wa.get("/v1/intake/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "1"}).status_code == 403
    assert wa.get("/v1/intake/whatsapp", params={"hub.mode": "unsubscribe", "hub.verify_token": VERIFY, "hub.challenge": "1"}).status_code == 403
    assert wa.get("/v1/intake/whatsapp").status_code == 403


def test_signature_valid_invalid_missing(wa, channel, graph, raw_db, shop):
    graph.files["111"] = pdfs.blank(2)
    payload = notification(channel["pnid"], pdf_message("111"))
    assert send(wa, payload, secret="wrong" * 8).status_code == 401
    assert send(wa, payload, signature="").status_code == 401
    assert send(wa, payload, signature="sha256=deadbeef").status_code == 401
    assert graph.calls == [] and orders_of(raw_db, shop) == []           # nothing was parsed or fetched
    r = send(wa, payload)
    assert r.status_code == 200, r.text
    assert len(drafts_in(raw_db, channel["id"])) == 1


def test_pdf_becomes_a_job_with_caption_settings_and_sender(wa, channel, graph, raw_db, shop, wa_settings):
    graph.files["222"] = pdfs.blank(6)
    msg = pdf_message("222", caption="pages 2-4 2 copies both sides colour")
    assert send(wa, notification(channel["pnid"], msg)).status_code == 200
    assert orders_of(raw_db, shop) == []                                # a draft until the sender confirms (H-26)
    confirm_all(wa, channel, raw_db)
    assert orders_of(raw_db, shop) == [("submitted", "whatsapp", "Asha Rao ··3210", "pages 2-4 2 copies both sides colour")]
    item = raw_db.rows("SELECT qi.copies, qi.color, qi.duplex, qi.page_range, qi.selected_pages FROM ap.quote_items qi "
                       "JOIN ap.quotes q ON q.id = qi.quote_id JOIN ap.orders o ON o.id = q.order_id WHERE o.shop_id = %s", (shop.id,))
    assert item == [(2, True, True, "2-4", 3)]
    assert message_row(raw_db, channel["id"], msg["id"]) == [("accepted", None, True)]
    # the shop app sees it, with where it came from
    agent = Agent(wa, shop, raw_db)
    jobs = agent.poll().json()["jobs"]
    assert len(jobs) == 1 and jobs[0]["status"] == "awaiting_approval"
    assert jobs[0]["source"] == "whatsapp" and jobs[0]["sender_label"] == "Asha Rao ··3210"
    assert jobs[0]["note"] == "pages 2-4 2 copies both sides colour"
    # the number is stored nowhere
    for table in ("orders", "intake_messages", "intake_drafts", "events", "documents"):
        assert raw_db.one(f"SELECT count(*) FROM ap.{table} t WHERE t::text LIKE %s", (f"%{PHONE}%",)) == 0


def test_colour_at_a_shop_without_colour_and_a_bad_range_fall_back(wa, channel, graph, raw_db, shop):
    raw_db.run("UPDATE ap.shops SET color_enabled = false WHERE id = %s", (shop.id,))
    graph.files["333"] = pdfs.blank(2)
    assert send(wa, notification(channel["pnid"], pdf_message("333", caption="colour pages 5-9"))).status_code == 200
    assert "This shop prints black and white only." in said(graph)[-1]
    confirm_all(wa, channel, raw_db)
    item = raw_db.rows("SELECT qi.color, qi.page_range, qi.selected_pages FROM ap.quote_items qi JOIN ap.quotes q ON q.id = qi.quote_id "
                       "JOIN ap.orders o ON o.id = q.order_id WHERE o.shop_id = %s", (shop.id,))
    assert item == [(False, None, 2)]


def test_web_orders_say_web_in_the_poll(flow, client, shop, raw_db):
    flow.full(pdfs.blank(1))
    job = Agent(client, shop, raw_db).poll().json()["jobs"][0]
    assert job["source"] == "web" and job["sender_label"] is None and job["note"] is None


def test_duplicate_message_id_makes_one_order(wa, channel, graph, raw_db, shop):
    graph.files["444"] = pdfs.blank(1)
    payload = notification(channel["pnid"], pdf_message("444", msg_id="wamid.same"))
    assert send(wa, payload).status_code == 200
    assert send(wa, payload).status_code == 200
    assert len(drafts_in(raw_db, channel["id"])) == 1
    confirm_all(wa, channel, raw_db)
    assert len(orders_of(raw_db, shop)) == 1
    assert sum(1 for p in graph.calls if p.endswith("/444")) == 1      # not even downloaded again


def test_unknown_phone_number_id_is_answered_200_and_does_nothing(wa, channel, graph, raw_db, shop):
    graph.files["555"] = pdfs.blank(1)
    assert send(wa, notification("999999999999999", pdf_message("555"))).status_code == 200
    assert graph.calls == [] and orders_of(raw_db, shop) == []


def test_disabled_channel_does_nothing(wa, channel, graph, raw_db, shop):
    raw_db.run("UPDATE ap.intake_channels SET enabled = false WHERE id = %s", (channel["id"],))
    graph.files["556"] = pdfs.blank(1)
    assert send(wa, notification(channel["pnid"], pdf_message("556"))).status_code == 200
    assert orders_of(raw_db, shop) == []


def test_non_pdf_and_statuses_are_ignored_and_recorded(wa, channel, graph, raw_db, shop):
    text = {"from": PHONE, "id": "wamid.text1", "type": "text", "text": {"body": "hello secret body"}}
    image = {"from": PHONE, "id": "wamid.img1", "type": "image", "image": {"id": "777", "mime_type": "image/jpeg"}}
    word = pdf_message("778", msg_id="wamid.word1", mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    payload = notification(channel["pnid"], text, image, word)
    payload["entry"][0]["changes"].append({"field": "messages", "value": {"metadata": {"phone_number_id": channel["pnid"]},
                                           "statuses": [{"id": "wamid.x", "status": "delivered"}]}})
    assert send(wa, payload).status_code == 200
    assert graph.calls == [] and orders_of(raw_db, shop) == []
    got = raw_db.rows("SELECT message_id, result, reason FROM ap.intake_messages WHERE channel_id = %s ORDER BY message_id", (channel["id"],))
    assert got == [("wamid.img1", "ignored", "type_image"), ("wamid.text1", "ignored", "type_text"), ("wamid.word1", "ignored", "word_file")]
    assert raw_db.one("SELECT count(*) FROM ap.intake_messages m WHERE m::text LIKE '%%secret body%%'") == 0


def test_broken_pdf_is_rejected_and_recorded(wa, channel, graph, raw_db, shop):
    graph.files["888"] = b"%PDF-1.4 this is not really a pdf"
    graph.files["889"] = b"PK\x03\x04 a zip renamed to pdf"
    m1, m2 = pdf_message("888"), pdf_message("889")
    assert send(wa, notification(channel["pnid"], m1, m2)).status_code == 200
    assert orders_of(raw_db, shop) == []
    assert message_row(raw_db, channel["id"], m1["id"]) == [("ignored", "pdf_unreadable", False)]
    assert message_row(raw_db, channel["id"], m2["id"]) == [("ignored", "file_not_pdf", False)]


def test_expired_media_is_ignored_but_a_download_failure_is_retried(wa, channel, graph, raw_db, shop):
    gone = pdf_message("000")                                           # the Graph API answers 404
    assert send(wa, notification(channel["pnid"], gone)).status_code == 200
    assert message_row(raw_db, channel["id"], gone["id"]) == [("ignored", "media_unavailable", False)]

    graph.files["990"] = pdfs.blank(1)
    graph.fail_download = True
    msg = pdf_message("990", msg_id="wamid.retry")
    r = send(wa, notification(channel["pnid"], msg))
    assert r.status_code == 503                                          # Meta sends it again
    assert message_row(raw_db, channel["id"], "wamid.retry") == []      # released, so the retry is processed
    graph.fail_download = False
    assert send(wa, notification(channel["pnid"], msg)).status_code == 200
    assert message_row(raw_db, channel["id"], "wamid.retry") == [("draft", None, False)]
    confirm_all(wa, channel, raw_db)
    assert message_row(raw_db, channel["id"], "wamid.retry") == [("accepted", None, True)]
    assert len(orders_of(raw_db, shop)) == 1


def test_storage_failure_answers_503_and_releases_the_claim(wa_settings, graph, channel, raw_db, shop):
    app = create_app(wa_settings, intake_transport=httpx.MockTransport(graph.handler))
    graph.files["991"] = pdfs.blank(1)
    with TestClient(app) as c:
        from app import storage as st
        original = st.LocalStorage.write

        def broken(self, key, data):
            raise httpx.ConnectError("storage down")
        st.LocalStorage.write = broken
        try:
            msg = pdf_message("991", msg_id="wamid.storage")
            assert send(c, notification(channel["pnid"], msg)).status_code == 503
            assert message_row(raw_db, channel["id"], "wamid.storage") == []
        finally:
            st.LocalStorage.write = original
        assert send(c, notification(channel["pnid"], msg)).status_code == 200
        confirm_all(c, channel, raw_db)
    assert [o[0] for o in orders_of(raw_db, shop)].count("submitted") == 1


def test_sender_rate_limit(wa, channel, graph, raw_db, shop, monkeypatch):
    monkeypatch.setattr(ik, "SENDER_LIMIT", (2, 3600))
    graph.files["600"] = pdfs.blank(1)
    other = "91" + str(uuid.uuid4().int)[:10]
    msgs = [pdf_message("600", sender=other) for _ in range(3)]
    assert send(wa, notification(channel["pnid"], *msgs)).status_code == 200
    assert len(drafts_in(raw_db, channel["id"])) == 2
    assert message_row(raw_db, channel["id"], msgs[2]["id"]) == [("ignored", "rate_limited", False)]


def test_nothing_logs_a_phone_number_a_caption_a_token_or_a_url(wa, channel, graph, raw_db, shop, caplog):
    caplog.set_level(logging.DEBUG)
    graph.files["700"] = pdfs.blank(1)
    send(wa, notification(channel["pnid"], pdf_message("700", caption="secret caption 2 copies"),
                          {"from": PHONE, "id": "wamid.t", "type": "text", "text": {"body": "hi"}}))
    send(wa, notification(channel["pnid"], pdf_message("000")))
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "intake whatsapp draft" in text
    for bad in (PHONE, "Asha", "secret caption", ACCESS, APP_SECRET, "lookaside", "graph.facebook.com", channel["pnid"]):
        assert bad not in text, bad


# ------------------------------------------------------------------ generic
@pytest.fixture
def generic(shop, raw_db):
    token = "apin_" + uuid.uuid4().hex
    cid = raw_db.one("INSERT INTO ap.intake_channels (shop_id, kind, token_hash) VALUES (%s, 'generic', %s) RETURNING id",
                     (shop.id, hashlib.sha256(token.encode()).hexdigest()))
    return {"id": cid, "token": token}


def post_generic(client, token, data=None, msg_id="m-1", **fields):
    files = {"file": ("scan.pdf", data if data is not None else pdfs.blank(2), "application/pdf")}
    return client.post("/v1/intake/generic", headers={"X-Intake-Token": token} if token is not None else {},
                       files=files, data={"message_id": msg_id, **fields})


def test_generic_token_good_and_bad(client, generic, raw_db, shop):
    assert post_generic(client, "wrong").status_code == 401
    assert post_generic(client, None).status_code == 422
    r = post_generic(client, generic["token"], sender_name="Ravi", sender_ref="ravi@example.com", note="2 copies")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["result"] == "accepted" and len(body["order_short_code"]) == 4
    assert orders_of(raw_db, shop) == [("submitted", "intake", "Ravi ··.com", "2 copies")]
    again = post_generic(client, generic["token"], sender_name="Ravi", note="2 copies")
    assert again.json() == {"result": "duplicate", "reason": None, "order_short_code": body["order_short_code"]}
    assert len(orders_of(raw_db, shop)) == 1
    raw_db.run("UPDATE ap.intake_channels SET enabled = false WHERE id = %s", (generic["id"],))
    assert post_generic(client, generic["token"], msg_id="m-2").status_code == 401


def test_generic_refuses_bad_input_and_ignores_a_non_pdf(client, generic, raw_db, shop):
    r = client.post("/v1/intake/generic", headers={"X-Intake-Token": generic["token"]}, files={"file": ("a.pdf", pdfs.blank(1))})
    assert r.status_code == 422                                          # no message_id
    r = client.post("/v1/intake/generic", headers={"X-Intake-Token": generic["token"], "Content-Type": "application/json"}, content=b"{}")
    assert r.status_code == 422
    r = post_generic(client, generic["token"], data=b"hello, not a pdf", msg_id="m-3")
    assert r.status_code == 200 and r.json()["result"] == "ignored" and r.json()["reason"] == "file_not_pdf"
    assert orders_of(raw_db, shop) == []


def test_generic_answers_ignored_when_the_shop_is_switched_off(client, generic, raw_db, shop):
    raw_db.run("UPDATE ap.shops SET is_active = false WHERE id = %s", (shop.id,))
    r = post_generic(client, generic["token"], msg_id="m-off")
    assert r.json()["result"] == "ignored" and r.json()["reason"] == "shop_not_accepting"


# ------------------------------------------------------------------ founder commands
def test_admin_intake_commands(api_db_url, shop):
    import psycopg2
    conn = psycopg2.connect(api_db_url)
    try:
        pnid = str(uuid.uuid4().int)[:15]
        wa_id = ap_admin.intake_add_whatsapp(conn, shop.code.lower(), pnid, "counter phone")
        with pytest.raises(SystemExit):
            ap_admin.intake_add_whatsapp(conn, shop.code, pnid)
        with pytest.raises(SystemExit):
            ap_admin.intake_add_whatsapp(conn, shop.code, "not-digits")
        with pytest.raises(SystemExit):
            ap_admin.intake_add_whatsapp(conn, "ZZZ000", "123")
        gid, token = ap_admin.intake_add_generic(conn, shop.code, "bot")
        rows = ap_admin.intake_list(conn, shop.code)
        assert {r["channel_id"] for r in rows} == {wa_id, gid}
        assert token not in repr(rows) and hashlib.sha256(token.encode()).hexdigest() not in repr(rows)
        with conn.cursor() as cur:
            cur.execute("SELECT token_hash FROM ap.intake_channels WHERE id = %s", (gid,))
            assert cur.fetchone()[0] == hashlib.sha256(token.encode()).hexdigest()
        conn.commit()
        ap_admin.intake_disable(conn, gid)
        with pytest.raises(SystemExit):
            ap_admin.intake_disable(conn, gid)
        assert [r["enabled"] for r in ap_admin.intake_list(conn, shop.code) if r["channel_id"] == gid] == [False]
        assert "counter phone" in ap_admin.render_intake_channels(rows)
    finally:
        conn.close()


@pytest.fixture
def founder(settings):
    with TestClient(create_app(replace(settings, maintenance_token="m" * 40))) as c:
        yield c


def test_founder_intake_routes_need_the_token(founder):
    assert founder.post("/v1/internal/intake-channel", json={"kind": "generic", "shop_code": "X"}).status_code == 401
    assert founder.get("/v1/internal/intake-channels", headers={"X-Maintenance-Token": "nope"}).status_code == 401
    assert founder.post(f"/v1/internal/intake-channel/{uuid.uuid4()}/disable").status_code == 401


def test_remote_intake_commands_through_the_api(founder, shop, raw_db, monkeypatch, capsys):
    import ap_remote
    for attr, value in (("HTTP", founder), ("BASE", ""), ("token", lambda: "m" * 40)):
        monkeypatch.setattr(ap_remote, attr, value)
    pnid = str(uuid.uuid4().int)[:15]
    assert ap_remote.main(["intake-add-whatsapp", "--shop", shop.code.lower(), "--phone-number-id", pnid, "--label", "counter"]) == 0
    out = capsys.readouterr().out
    assert f"added for shop {shop.code}" in out
    with pytest.raises(SystemExit) as again:
        ap_remote.main(["intake-add-whatsapp", "--shop", shop.code, "--phone-number-id", pnid])
    assert "409" in str(again.value) and "channel_exists" in str(again.value)
    with pytest.raises(SystemExit) as unknown:
        ap_remote.main(["intake-add-generic", "--shop", "ZZZ000"])
    assert "404" in str(unknown.value)

    assert ap_remote.main(["intake-add-generic", "--shop", shop.code, "--label", "email bot"]) == 0
    out = capsys.readouterr().out
    token = out.strip().splitlines()[-1].strip()
    assert token.startswith("apin_") and len(token) == 69
    gid = raw_db.one("SELECT id FROM ap.intake_channels WHERE token_hash = %s", (hashlib.sha256(token.encode()).hexdigest(),))
    assert gid is not None

    # the token works on the generic endpoint, and the list shows the message, never the token or its hash
    assert post_generic(founder, token, msg_id="r-1").json()["result"] == "accepted"
    assert ap_remote.main(["intake-list", "--shop", shop.code]) == 0
    listed = capsys.readouterr().out
    assert str(gid) in listed and pnid in listed and "email bot" in listed and "7d: 1 accepted, 0 ignored" in listed
    assert token not in listed and hashlib.sha256(token.encode()).hexdigest() not in listed
    raw = founder.get("/v1/internal/intake-channels", headers={"X-Maintenance-Token": "m" * 40}).json()
    assert token not in json.dumps(raw) and "token_hash" not in json.dumps(raw)

    assert ap_remote.main(["intake-disable", "--channel", str(gid)]) == 0
    assert "is off" in capsys.readouterr().out
    assert post_generic(founder, token, msg_id="r-2").status_code == 401
    with pytest.raises(SystemExit) as twice:
        ap_remote.main(["intake-disable", "--channel", str(gid)])
    assert "404" in str(twice.value)


# ------------------------------------------------------------------ a claim left behind by a process that died
def test_a_stale_claim_without_an_order_is_taken_again(client, generic, raw_db, shop):
    cid = generic["id"]
    assert raw_db.call("intake_claim", cid, "stuck-1") is True
    assert raw_db.call("intake_claim", cid, "stuck-1") is False                  # fresh: still someone else's
    raw_db.run("UPDATE ap.intake_messages SET received_at = now() - interval '6 minutes' WHERE channel_id = %s", (cid,))
    r = post_generic(client, generic["token"], msg_id="stuck-1")                 # the sender's retry
    assert r.json()["result"] == "accepted"
    assert message_row(raw_db, cid, "stuck-1") == [("accepted", None, True)]
    assert len(orders_of(raw_db, shop)) == 1


def test_a_claim_with_an_order_or_a_result_is_never_taken_again(client, generic, raw_db, shop):
    cid = generic["id"]
    flowless_order = raw_db.call("create_order", shop.code, uuid.uuid4().hex)["order_id"]
    raw_db.call("intake_claim", cid, "has-order")
    raw_db.run("UPDATE ap.intake_messages SET order_id = %s WHERE channel_id = %s AND message_id = 'has-order'", (flowless_order, cid))
    raw_db.run("SELECT ap.intake_record(%s, 'was-ignored', 'ignored', 'file_not_pdf', NULL)", (cid,))
    raw_db.run("SELECT ap.intake_record(%s, 'was-accepted', 'accepted', NULL, NULL)", (cid,))
    raw_db.run("UPDATE ap.intake_messages SET received_at = now() - interval '1 hour' WHERE channel_id = %s", (cid,))
    for mid in ("has-order", "was-ignored", "was-accepted"):
        assert raw_db.call("intake_claim", cid, mid) is False, mid
        assert post_generic(client, generic["token"], msg_id=mid).json()["result"] == "duplicate", mid
    assert orders_of(raw_db, shop) == [("draft", "web", None, None)]           # only the hand-made order


def test_the_order_is_noted_on_the_claim_before_the_file_is_stored(client, generic, raw_db, shop, monkeypatch):
    """A crash after the order exists must leave a claim that is never taken again (it could already be a job)."""
    from app import storage as st

    def crash(self, key, data):
        raise RuntimeError("process died here")
    monkeypatch.setattr(st.LocalStorage, "write", crash)
    seen = {}
    real = ik.Intake._record_quietly

    def spy(self, msg, outcome, progress):
        seen["row"] = raw_db.rows("SELECT result, order_id IS NOT NULL FROM ap.intake_messages WHERE channel_id = %s AND message_id = %s",
                                  (msg.channel_id, msg.message_id))
        return real(self, msg, outcome, progress)
    monkeypatch.setattr(ik.Intake, "_record_quietly", spy)
    assert post_generic(client, generic["token"], msg_id="crash-1").json()["result"] == "ignored"
    assert seen["row"] == [("processing", True)]                               # the order was noted on the claim already


# ================================================================== one AutoPrint number, routed by shop code (H-25, G-46)
from dbtools import Shop  # noqa: E402
from sample_data import RULES  # noqa: E402


@pytest.mark.parametrize("text,valid,code,rest", [
    ("ABC123", {"ABC123"}, "ABC123", None),
    ("abc123 2 copies", {"ABC123"}, "ABC123", "2 copies"),
    ("please Abc 123 colour", {"ABC123"}, "ABC123", "please colour"),
    ("ABC-123 both sides", {"ABC123"}, "ABC123", "both sides"),
    ("abc–123", {"ABC123"}, "ABC123", None),                     # an en dash
    ("ABC  123", {"ABC123"}, None, "ABC  123"),                  # two spaces: not a code
    ("xABC123", {"ABC123"}, None, "xABC123"),                    # not a word on its own
    ("ABC1234", {"ABC123"}, None, "ABC1234"),
    ("ABC123 ABC123", {"ABC123"}, "ABC123", None),               # the same code twice is one code
    ("ABC123 XYZ789 2 copies", {"ABC123", "XYZ789"}, None, "2 copies"),   # two valid codes: none, both cut out
    ("ABC123 pgs 123", {"ABC123"}, "ABC123", "pgs 123"),         # PGS123 is not a shop: left for the page reader
    ("ZZZ999", set(), None, "ZZZ999"),                          # no such shop
    (None, {"ABC123"}, None, None),
])
def test_shop_code_in_text(text, valid, code, rest):
    assert ik.pick_code(text, valid) == (code, rest)


def test_code_digits_are_not_read_as_copies_or_pages():
    _, rest = ik.pick_code("xyz 002 copies 3 p 1-2", {"XYZ002"})
    c = ik.parse_caption(rest)
    assert (c.copies, c.page_range) == (3, "1-2")
    assert ik.parse_caption("xyz 002 copies 3").copies == 2      # what would happen without cutting the code out


def coded_shop(raw_db, digits=None):
    s = Shop(raw_db)
    if digits:
        code = s.code[:3] + digits
        raw_db.run("UPDATE ap.shops SET code = %s WHERE id = %s", (code, s.id))
        s.code = code
    raw_db.run("UPDATE ap.rate_cards SET rules = %s::jsonb WHERE shop_id = %s", (json.dumps(RULES), s.id))
    return s


@pytest.fixture
def routed(raw_db):
    """AutoPrint's own number: a WhatsApp channel with no shop."""
    pnid = str(uuid.uuid4().int)[:15]
    cid = raw_db.one("INSERT INTO ap.intake_channels (shop_id, kind, external_id) VALUES (NULL, 'whatsapp_cloud', %s) RETURNING id",
                     (pnid,))
    return {"id": cid, "pnid": pnid}


def text_message(body, msg_id=None, sender=PHONE):
    return {"from": sender, "id": msg_id or f"wamid.{uuid.uuid4().hex}", "timestamp": now_ts(), "type": "text",
            "text": {"body": body}}


def held_rows(raw_db, channel_id):
    return raw_db.rows("SELECT message_id, note, stored, object_key FROM ap.intake_held WHERE channel_id = %s ORDER BY received_at",
                       (channel_id,))


def items_of(raw_db, shop):
    return raw_db.rows("SELECT qi.copies, qi.color, qi.duplex, qi.page_range, o.sender_note FROM ap.quote_items qi "
                       "JOIN ap.quotes q ON q.id = qi.quote_id JOIN ap.orders o ON o.id = q.order_id WHERE o.shop_id = %s "
                       "ORDER BY o.created_at", (shop.id,))


@pytest.mark.parametrize("style", ["plain", "lower_space", "dash"])
def test_code_in_caption_routes_the_file(wa, routed, graph, raw_db, shop, style):
    code = {"plain": shop.code, "lower_space": f"{shop.code[:3].lower()} {shop.code[3:]}", "dash": f"{shop.code[:3]}-{shop.code[3:]}"}[style]
    graph.files["1001"] = pdfs.blank(3)
    msg = pdf_message("1001", caption=f"{code} 2 copies colour")
    assert send(wa, notification(routed["pnid"], msg)).status_code == 200
    confirm_all(wa, routed, raw_db)
    assert items_of(raw_db, shop) == [(2, True, False, None, "2 copies colour")]
    assert message_row(raw_db, routed["id"], msg["id"]) == [("accepted", None, True)]
    assert Agent(wa, shop, raw_db).poll().json()["jobs"][0]["note"] == "2 copies colour"


def test_code_digits_in_a_caption_do_not_change_copies(wa, routed, graph, raw_db):
    s = coded_shop(raw_db, "002")
    graph.files["1002"] = pdfs.blank(4)
    assert send(wa, notification(routed["pnid"], pdf_message("1002", caption=f"{s.code[:3].lower()} 002 copies 3"))).status_code == 200
    confirm_all(wa, routed, raw_db)
    assert items_of(raw_db, s) == [(3, False, False, None, "copies 3")]


@pytest.mark.parametrize("case", ["no_caption", "unknown_code", "inactive_shop", "two_codes"])
def test_no_usable_code_holds_the_file(wa, routed, graph, raw_db, shop, case, wa_settings):
    other = coded_shop(raw_db)
    caption = {"no_caption": None, "unknown_code": "QQQ000 please", "inactive_shop": f"{other.code} please",
               "two_codes": f"{shop.code} {other.code} please"}[case]
    if case == "inactive_shop":
        raw_db.run("UPDATE ap.shops SET is_active = false WHERE id = %s", (other.id,))
    graph.files["1003"] = pdfs.blank(2)
    msg = pdf_message("1003", caption=caption)
    assert send(wa, notification(routed["pnid"], msg)).status_code == 200
    assert orders_of(raw_db, shop) == [] and orders_of(raw_db, other) == []
    assert message_row(raw_db, routed["id"], msg["id"]) == [("held", "no_code", False)]
    rows = held_rows(raw_db, routed["id"])
    assert len(rows) == 1 and rows[0][2] is True
    expected_note = {"no_caption": None, "unknown_code": "QQQ000 please", "inactive_shop": f"{other.code} please",
                     "two_codes": "please"}[case]
    assert rows[0][1] == expected_note
    assert (Path(wa_settings.local_storage_dir) / rows[0][3]).read_bytes() == graph.files["1003"]
    # a retried delivery is a duplicate and holds nothing new
    assert send(wa, notification(routed["pnid"], msg)).status_code == 200
    assert len(held_rows(raw_db, routed["id"])) == 1


def test_text_code_then_pdf_routes(wa, routed, graph, raw_db, shop):
    t = text_message(f"hi, shop {shop.code.lower()} please")
    assert send(wa, notification(routed["pnid"], t)).status_code == 200
    assert message_row(raw_db, routed["id"], t["id"]) == [("ignored", "shop_code", False)]
    graph.files["1004"] = pdfs.blank(1)
    msg = pdf_message("1004", caption="both sides")
    assert send(wa, notification(routed["pnid"], msg)).status_code == 200
    confirm_all(wa, routed, raw_db)
    assert items_of(raw_db, shop) == [(1, False, True, None, "both sides")]
    assert held_rows(raw_db, routed["id"]) == []
    # a text without a code changes nothing and is ignored as before
    t2 = text_message("thanks!")
    assert send(wa, notification(routed["pnid"], t2)).status_code == 200
    assert message_row(raw_db, routed["id"], t2["id"]) == [("ignored", "type_text", False)]


def test_pdf_then_text_code_releases_held_files_oldest_first_once(wa, routed, graph, raw_db, shop, wa_settings):
    graph.files["1005"], graph.files["1006"] = pdfs.blank(2), pdfs.blank(3)
    first, second = pdf_message("1005", caption="2 copies"), pdf_message("1006", caption="pages 1-2")
    assert send(wa, notification(routed["pnid"], first)).status_code == 200
    assert send(wa, notification(routed["pnid"], second)).status_code == 200
    keys = [r[3] for r in held_rows(raw_db, routed["id"])]
    assert len(keys) == 2 and orders_of(raw_db, shop) == []
    t = text_message(shop.code)
    payload = notification(routed["pnid"], t)
    assert send(wa, payload).status_code == 200
    assert orders_of(raw_db, shop) == [] and [d[6] for d in drafts_in(raw_db, routed["id"])] == keys   # drafts, same objects
    for m in (first, second):
        assert message_row(raw_db, routed["id"], m["id"]) == [("draft", "routed_after_hold", False)]
    confirm_all(wa, routed, raw_db)
    assert items_of(raw_db, shop) == [(2, False, False, None, "2 copies"), (1, False, False, "1-2", "pages 1-2")]
    assert held_rows(raw_db, routed["id"]) == []
    for m in (first, second):
        assert raw_db.rows("SELECT result, reason, order_id IS NOT NULL FROM ap.intake_messages WHERE channel_id = %s "
                           "AND message_id = %s", (routed["id"], m["id"])) == [("accepted", "routed_after_hold", True)]
    # the stored objects became the documents (not copied, not deleted)
    assert sorted(r[0] for r in raw_db.rows("SELECT d.object_key FROM ap.documents d JOIN ap.orders o ON o.id = d.order_id "
                                            "WHERE o.shop_id = %s", (shop.id,))) == sorted(keys)
    for k in keys:
        assert (Path(wa_settings.local_storage_dir) / k).exists()
    # the text delivered again, and another text with the code: still exactly two jobs
    assert send(wa, payload).status_code == 200
    assert send(wa, notification(routed["pnid"], text_message(shop.code))).status_code == 200
    assert len(orders_of(raw_db, shop)) == 2
    jobs = Agent(wa, shop, raw_db).poll().json()["jobs"]
    assert [j["note"] for j in jobs] == ["2 copies", "pages 1-2"] and {j["source"] for j in jobs} == {"whatsapp"}


def test_a_later_caption_code_releases_held_files(wa, routed, graph, raw_db, shop):
    graph.files["1007"], graph.files["1008"] = pdfs.blank(1), pdfs.blank(1)
    assert send(wa, notification(routed["pnid"], pdf_message("1007", caption="colour"))).status_code == 200
    assert send(wa, notification(routed["pnid"], pdf_message("1008", caption=f"{shop.code}"))).status_code == 200
    confirm_all(wa, routed, raw_db)
    assert sorted(i[1] for i in items_of(raw_db, shop)) == [False, True] and held_rows(raw_db, routed["id"]) == []


def test_concurrent_releases_make_one_job_per_held_file(wa, routed, graph, raw_db, shop, wa_settings):
    import threading
    from app.db import Database
    from app.main import make_storage

    class NoWake:
        def send(self, code):
            return True
    for i in range(4):
        graph.files[f"20{i}"] = pdfs.blank(1)
        assert send(wa, notification(routed["pnid"], pdf_message(f"20{i}"))).status_code == 200
    assert len(held_rows(raw_db, routed["id"])) == 4
    sender = ik.sender_hash(wa_settings.limiter_secret, PHONE)
    intakes = [ik.Intake(Database(wa_settings.database_url), make_storage(wa_settings), NoWake(), wa_settings.limiter_secret,
                         wa_settings.max_upload_bytes) for _ in range(3)]
    start, made, errors = threading.Barrier(3), [], []

    def run(it):
        start.wait()
        try:
            made.append(it.release(str(routed["id"]), sender, shop.code))
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)
    threads = [threading.Thread(target=run, args=(it,)) for it in intakes]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    for it in intakes:
        it.db.close()
    assert errors == [] and sum(made) == 4
    assert len(drafts_of(raw_db, shop)) == 4 and orders_of(raw_db, shop) == []       # WhatsApp: drafts, one per file
    assert held_rows(raw_db, routed["id"]) == []


def test_held_file_expires_and_is_deleted(wa_settings, wa, routed, graph, raw_db, shop):
    from app.db import Database
    from app.main import make_storage, run_maintenance_once
    graph.files["1009"] = pdfs.blank(1)
    msg = pdf_message("1009")
    assert send(wa, notification(routed["pnid"], msg)).status_code == 200
    key = held_rows(raw_db, routed["id"])[0][3]
    # a row whose file was never stored (a process that died mid-hold) is cleaned up the same way
    raw_db.run("INSERT INTO ap.intake_held (channel_id, message_id, sender_hash, source, object_key, byte_size, page_count, sha256) "
               "VALUES (%s, 'wamid.died', %s, 'whatsapp', 'held/never-written.pdf', 1, 1, %s)", (routed["id"], "0" * 64, "0" * 64))
    root = Path(wa_settings.local_storage_dir)
    assert (root / key).exists()
    db = Database(wa_settings.database_url)
    try:
        assert run_maintenance_once(db, make_storage(wa_settings))["held_expired"] == 0       # not yet
        raw_db.run("UPDATE ap.intake_held SET expires_at = now() - interval '1 second' WHERE channel_id = %s", (routed["id"],))
        out = run_maintenance_once(db, make_storage(wa_settings))
    finally:
        db.close()
    assert out["held_expired"] == 2 and out["held_failed"] == 0
    assert not (root / key).exists() and held_rows(raw_db, routed["id"]) == []
    assert message_row(raw_db, routed["id"], msg["id"]) == [("ignored", "expired_no_code", False)]
    # a code arriving after the hour finds nothing to release
    assert send(wa, notification(routed["pnid"], text_message(shop.code))).status_code == 200
    assert orders_of(raw_db, shop) == []


def test_held_files_per_sender_are_capped(wa, routed, graph, raw_db, monkeypatch):
    monkeypatch.setattr(ik, "HELD_PER_SENDER", 2)
    graph.files["1010"] = pdfs.blank(1)
    msgs = [pdf_message("1010") for _ in range(3)]
    assert send(wa, notification(routed["pnid"], *msgs)).status_code == 200
    assert len(held_rows(raw_db, routed["id"])) == 2
    assert message_row(raw_db, routed["id"], msgs[2]["id"]) == [("ignored", "held_full", False)]


def test_a_shop_channel_ignores_codes(wa, channel, graph, raw_db, shop):
    other = coded_shop(raw_db)
    graph.files["1011"] = pdfs.blank(1)
    assert send(wa, notification(channel["pnid"], pdf_message("1011", caption=f"{other.code} 2 copies"))).status_code == 200
    confirm_all(wa, channel, raw_db)
    assert items_of(raw_db, shop) == [(2, False, False, None, f"{other.code} 2 copies")] and orders_of(raw_db, other) == []
    t = text_message(other.code)
    assert send(wa, notification(channel["pnid"], t)).status_code == 200
    assert message_row(raw_db, channel["id"], t["id"]) == [("ignored", "type_text", False)]
    assert said(graph)[-1] == "Send your PDF to print at *Test Shop*."
    assert raw_db.one("SELECT count(*) FROM ap.intake_sender_shop WHERE channel_id = %s", (channel["id"],)) == 0


def test_generic_channel_without_a_shop_routes_by_note(client, raw_db, shop):
    token = "apin_" + uuid.uuid4().hex
    raw_db.one("INSERT INTO ap.intake_channels (shop_id, kind, token_hash) VALUES (NULL, 'generic', %s) RETURNING id",
               (hashlib.sha256(token.encode()).hexdigest(),))
    r = post_generic(client, token, msg_id="g-1", sender_ref="a@example.com", note=f"{shop.code} 2 copies")
    assert r.json()["result"] == "accepted"
    r = post_generic(client, token, msg_id="g-2", sender_ref="b@example.com", note="no code")   # b has no shop yet
    assert r.json() == {"result": "held", "reason": "no_code", "order_short_code": None}
    r = post_generic(client, token, msg_id="g-3", note="no code and no sender")
    assert r.json()["result"] == "ignored" and r.json()["reason"] == "no_code"
    r = post_generic(client, token, msg_id="g-4", sender_ref="b@example.com", note=shop.code)   # releases g-2 too
    assert r.json()["result"] == "accepted" and len(orders_of(raw_db, shop)) == 3


def test_intake_list_counts_for_a_routed_channel(wa, wa_settings, routed, graph, raw_db, shop):
    other = "919999000001"
    for mid in ("3001", "3002", "3003", "3004"):
        graph.files[mid] = pdfs.blank(1)
    send(wa, notification(routed["pnid"], pdf_message("3001", caption=shop.code, sender=other)))   # draft, confirmed below
    confirm_all(wa, routed, raw_db, sender=other)
    send(wa, notification(routed["pnid"], pdf_message("3002")))                              # held, will expire
    raw_db.run("UPDATE ap.intake_held SET expires_at = now() - interval '1 second' WHERE channel_id = %s", (routed["id"],))
    send(wa, notification(routed["pnid"], pdf_message("3003")))     # the webhook's cleanup expires 3002; 3003 held
    send(wa, notification(routed["pnid"], text_message("hello")))                            # ignored
    send(wa, notification(routed["pnid"], text_message(shop.code)))                          # code text: 3003 -> draft
    send(wa, notification(routed["pnid"], pdf_message("3004", caption=shop.code)))           # a draft, cancelled
    d4 = drafts_in(raw_db, routed["id"])[-1][0]
    send(wa, notification(routed["pnid"], tap_message("x", d4)))
    rows = [c for c in raw_db.call("intake_channel_list", None)["channels"] if c["channel_id"] == str(routed["id"])]
    assert len(rows) == 1
    c = rows[0]
    assert c["shop_code"] is None
    assert (c["accepted_7d"], c["routed_after_hold_7d"], c["held_7d"], c["held_now"], c["expired_no_code_7d"],
            c["code_texts_7d"], c["ignored_7d"]) == (1, 1, 2, 0, 1, 1, 1)
    assert (c["drafts_7d"], c["drafts_open"], c["drafts_confirmed_7d"], c["drafts_cancelled_7d"], c["drafts_expired_7d"]) == (3, 1, 1, 1, 0)
    line = ap_admin.render_intake_channels(rows)
    assert "by code" in line and "1 accepted (1 after hold), 2 held (0 waiting, 1 expired_no_code), 1 code texts, 1 ignored" in line
    assert "drafts 3 (1 confirmed, 1 cancelled, 0 expired, 1 open)" in line
    raw_db.run("UPDATE ap.intake_drafts SET expires_at = now() - interval '1 second' WHERE channel_id = %s AND state = 'pending'",
               (routed["id"],))
    with_cleanup = [c for c in _list_after_cleanup(wa_settings, raw_db) if c["channel_id"] == str(routed["id"])][0]
    assert (with_cleanup["drafts_open"], with_cleanup["drafts_expired_7d"]) == (0, 1)


def _list_after_cleanup(settings, raw_db):
    from app.db import Database
    from app.main import make_storage, run_maintenance_once
    db = Database(settings.database_url)
    try:
        run_maintenance_once(db, make_storage(settings))
    finally:
        db.close()
    return raw_db.call("intake_channel_list", None)["channels"]


def test_founder_commands_add_channels_without_a_shop(founder, api_db_url, monkeypatch, capsys):
    import psycopg2
    import ap_remote
    for attr, value in (("HTTP", founder), ("BASE", ""), ("token", lambda: "m" * 40)):
        monkeypatch.setattr(ap_remote, attr, value)
    pnid = str(uuid.uuid4().int)[:15]
    assert ap_remote.main(["intake-add-whatsapp", "--phone-number-id", pnid, "--label", "AutoPrint"]) == 0
    assert "with no shop" in capsys.readouterr().out
    with pytest.raises(SystemExit) as again:                       # one channel per phone_number_id
        ap_remote.main(["intake-add-whatsapp", "--phone-number-id", pnid])
    assert "channel_exists" in str(again.value)
    assert ap_remote.main(["intake-add-generic"]) == 0
    assert "with no shop" in capsys.readouterr().out
    assert ap_remote.main(["intake-list"]) == 0
    listed = capsys.readouterr().out
    assert pnid in listed and "by code" in listed
    conn = psycopg2.connect(api_db_url)
    try:
        cid = ap_admin.intake_add_whatsapp(conn, None, str(uuid.uuid4().int)[:15], "AutoPrint 2")
        assert [c["shop_code"] for c in ap_admin.intake_list(conn) if c["channel_id"] == cid] == [None]
        _, token = ap_admin.intake_add_generic(conn, None)
        assert token.startswith("apin_")
    finally:
        conn.close()


# ------------------------------------------------------------------ the public shop answer carries AutoPrint's number
@pytest.mark.parametrize("number,configured,expected", [
    ("919876543210", True, "919876543210"),
    ("", True, None),                                           # unset
    ("+91 98765 43210", True, None),                            # not digits only
    ("1234567", True, None),                                    # too short
    ("1234567890123456", True, None),                           # too long
    ("919876543210", False, None),                              # WhatsApp intake not configured
])
def test_whatsapp_number_in_the_shop_answer(settings, shop, number, configured, expected):
    s = replace(settings, whatsapp_number=number)
    if configured:
        s = replace(s, whatsapp_app_secret=APP_SECRET, whatsapp_access_token=ACCESS, whatsapp_verify_token=VERIFY)
    with TestClient(create_app(s)) as c:
        body = c.get(f"/v1/shops/{shop.code}").json()
    assert body["whatsapp_number"] == expected


def test_settings_read_the_whatsapp_number():
    env = {"AUTOPRINT_V4_DATABASE_URL": "postgresql://x/y", "AUTOPRINT_V4_SIGNING_KEY": "k" * 40,
           "AUTOPRINT_V4_WHATSAPP_APP_SECRET": "s", "AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN": "t",
           "AUTOPRINT_V4_WHATSAPP_VERIFY_TOKEN": "v"}
    assert load_settings({**env, "AUTOPRINT_V4_WHATSAPP_NUMBER": " 919876543210 "}).public_whatsapp_number == "919876543210"
    assert load_settings(env).public_whatsapp_number is None


# ------------------------------------------------------------------ privacy on the routed number
def test_routed_number_stores_and_logs_no_text_and_no_number(wa, routed, graph, raw_db, shop, caplog):
    caplog.set_level(logging.DEBUG)
    graph.files["4001"] = pdfs.blank(1)
    send(wa, notification(routed["pnid"], pdf_message("4001", caption="secret caption words")))
    send(wa, notification(routed["pnid"], text_message(f"private words {shop.code}")))
    send(wa, notification(routed["pnid"], text_message("other private words")))
    confirm_all(wa, routed, raw_db)
    assert len(orders_of(raw_db, shop)) == 1
    for table in ("intake_held", "intake_sender_shop", "intake_messages", "intake_drafts", "orders", "events", "documents"):
        assert raw_db.one(f"SELECT count(*) FROM ap.{table} t WHERE t::text LIKE %s", (f"%{PHONE}%",)) == 0, table
        assert raw_db.one(f"SELECT count(*) FROM ap.{table} t WHERE t::text LIKE '%%private words%%'") == 0, table
    text = "\n".join(r.getMessage() for r in caplog.records)
    for bad in (PHONE, "Asha", "secret caption", "private words", shop.code, routed["pnid"]):
        assert bad not in text, bad


# ---------------------------------------------------------------- the founder's five routing cases (3 Dec 2026)
def _send_pdf(wa, routed, graph, media_id, caption=None):
    graph.files[media_id] = pdfs.blank(1)
    msg = pdf_message(media_id, caption=caption)
    assert send(wa, notification(routed["pnid"], msg)).status_code == 200
    return msg


def _send_text(wa, routed, body):
    t = text_message(body)
    assert send(wa, notification(routed["pnid"], t)).status_code == 200
    return t


def test_case1_code_first_then_pdf_without_caption(wa, routed, graph, raw_db, shop):
    _send_text(wa, routed, shop.code)
    _send_pdf(wa, routed, graph, "2001")
    assert len(drafts_of(raw_db, shop)) == 1 and held_rows(raw_db, routed["id"]) == []


def test_case2_pdf_first_then_code(wa, routed, graph, raw_db, shop):
    _send_pdf(wa, routed, graph, "2002")
    assert drafts_of(raw_db, shop) == [] and len(held_rows(raw_db, routed["id"])) == 1
    _send_text(wa, routed, shop.code)
    assert len(drafts_of(raw_db, shop)) == 1 and held_rows(raw_db, routed["id"]) == []


@pytest.mark.parametrize("text", [None, "QQQ000"])
def test_case3_no_code_or_wrong_code_reaches_no_shop(wa, routed, graph, raw_db, shop, text):
    if text:
        _send_text(wa, routed, text)
    _send_pdf(wa, routed, graph, "2003")
    assert drafts_of(raw_db, shop) == [] and len(held_rows(raw_db, routed["id"])) == 1


def test_case4_shop_a_then_scan_shop_b(wa, routed, graph, raw_db, shop):
    b = coded_shop(raw_db)
    _send_text(wa, routed, shop.code)
    _send_pdf(wa, routed, graph, "2004")
    _send_text(wa, routed, b.code)                # the poster QR of shop B pre-types its code
    _send_pdf(wa, routed, graph, "2005")
    assert len(drafts_of(raw_db, shop)) == 1 and len(drafts_of(raw_db, b)) == 1


def test_case5_several_pdfs_after_one_code(wa, routed, graph, raw_db, shop):
    _send_text(wa, routed, shop.code)
    for i in range(3):
        _send_pdf(wa, routed, graph, f"201{i}")
    assert len(drafts_of(raw_db, shop)) == 3


def test_code_with_the_first_file_carries_to_the_next_files(wa, routed, graph, raw_db, shop):
    _send_pdf(wa, routed, graph, "2020", caption=f"{shop.code} 2 copies")
    _send_pdf(wa, routed, graph, "2021")
    assert len(drafts_of(raw_db, shop)) == 2 and held_rows(raw_db, routed["id"]) == []


@pytest.mark.parametrize("how", ["typo_text", "typo_caption", "two_codes_caption"])
def test_an_unusable_code_never_falls_back_to_the_earlier_shop(wa, routed, graph, raw_db, shop, how):
    b = coded_shop(raw_db)
    _send_text(wa, routed, shop.code)             # shop A remembered
    if how == "typo_text":
        _send_text(wa, routed, "QQQ000")          # meant another shop, mistyped
        _send_pdf(wa, routed, graph, "2030")
    elif how == "typo_caption":
        _send_pdf(wa, routed, graph, "2030", caption="QQQ000")
    else:
        _send_pdf(wa, routed, graph, "2030", caption=f"{shop.code} {b.code}")
    assert drafts_of(raw_db, shop) == [] and drafts_of(raw_db, b) == []
    assert len(held_rows(raw_db, routed["id"])) == 1


def test_a_code_is_forgotten_after_one_hour(wa, routed, graph, raw_db, shop):
    _send_text(wa, routed, shop.code)
    raw_db.run("UPDATE ap.intake_sender_shop SET expires_at = now() - interval '1 second' WHERE channel_id = %s", (routed["id"],))
    _send_pdf(wa, routed, graph, "2040")
    assert drafts_of(raw_db, shop) == [] and len(held_rows(raw_db, routed["id"])) == 1


# ================================================================== WhatsApp conversation with confirmation (H-26, G-47)
def _draft_ids(raw_db, ch):
    return [d[0] for d in drafts_in(raw_db, ch["id"])]


def test_code_text_gets_the_shop_reply(wa, routed, graph, shop):
    t = text_message(shop.code.lower())
    assert send(wa, notification(routed["pnid"], t)).status_code == 200
    assert said(graph) == ["You're printing at *Test Shop*. Send your PDF. You can add settings like: "
                           "2 copies colour both sides pages 1-5."]
    sent = graph.sent[0]
    assert sent["path"] == f"/v21.0/{routed['pnid']}/messages" and sent["to"] == PHONE
    assert sent["messaging_product"] == "whatsapp" and sent["type"] == "text"


def test_unusable_code_and_other_texts_get_their_replies(wa, routed, graph, shop):
    _send_text(wa, routed, "QQQ000")
    _send_text(wa, routed, "hello")
    _send_text(wa, routed, shop.code)
    _send_text(wa, routed, "thanks")
    assert said(graph) == [
        "We couldn't find shop QQQ000. Check the code on the shop's poster (3 letters and 3 numbers).",
        "Send the shop code from the poster (like ABC123), then your PDF.",
        "You're printing at *Test Shop*. Send your PDF. You can add settings like: 2 copies colour both sides pages 1-5.",
        "Send your PDF to print at *Test Shop*."]


def test_pdf_gets_a_summary_with_three_buttons_and_no_job(wa, routed, graph, raw_db, shop):
    msg = _send_pdf(wa, routed, graph, "5001", caption=f"{shop.code} 2 copies both sides")
    assert orders_of(raw_db, shop) == [] and raw_db.one("SELECT count(*) FROM ap.jobs WHERE shop_id = %s", (shop.id,)) == 0
    [(did, state, copies, color, duplex, prange, _)] = drafts_in(raw_db, routed["id"])
    assert (state, copies, color, duplex, prange) == ("pending", 2, False, True, None)
    sent = graph.sent[-1]
    assert sent["type"] == "interactive" and sent["context"] == {"message_id": msg["id"]}
    buttons = sent["interactive"]["action"]["buttons"]
    assert [(b["reply"]["id"], b["reply"]["title"]) for b in buttons] == [
        (f"ap:c:{did}", "Confirm"), (f"ap:h:{did}", "Change"), (f"ap:x:{did}", "Cancel")]
    body = sent["interactive"]["body"]["text"]
    # 1 page, 2 copies, both sides: 2 sides at 1.20 = 2.40
    assert body == "*notes.pdf* (1 page)\nShop: *Test Shop*\n2 copies, black and white, both sides, all pages\nPrice: ₹2.40, pay at the counter"
    assert message_row(raw_db, routed["id"], msg["id"]) == [("draft", None, False)]


def test_confirm_makes_one_job_and_a_repeat_says_already_sent(wa, routed, graph, raw_db, shop):
    _send_pdf(wa, routed, graph, "5002", caption=shop.code)
    [did] = _draft_ids(raw_db, routed)
    assert send(wa, notification(routed["pnid"], tap_message("c", did))).status_code == 200
    [(status, source, label, note)] = orders_of(raw_db, shop)
    code = raw_db.one("SELECT short_code FROM ap.orders WHERE shop_id = %s", (shop.id,))
    assert (status, source, label) == ("submitted", "whatsapp", "Asha Rao ··3210")
    assert said(graph)[-1] == f"Sent to *Test Shop*. Your code is *{code}*: show it and pay at the counter."
    assert drafts_in(raw_db, routed["id"])[0][1] == "confirmed"
    jobs = Agent(wa, shop, raw_db).poll().json()["jobs"]
    assert len(jobs) == 1 and jobs[0]["status"] == "awaiting_approval" and jobs[0]["order_short_code"] == code
    # a second tap (the old template-button shape too) makes nothing new
    assert send(wa, notification(routed["pnid"], tap_message("c", did, kind="button"))).status_code == 200
    assert said(graph)[-1] == f"Already sent to *Test Shop*. Your code is *{code}*."
    assert len(orders_of(raw_db, shop)) == 1


def test_concurrent_confirms_make_one_job(wa, wa_settings, routed, graph, raw_db, shop):
    import threading
    from app.db import Database
    from app.main import make_storage

    class NoWake:
        def send(self, code):
            return True
    _send_pdf(wa, routed, graph, "5003", caption=shop.code)
    [did] = _draft_ids(raw_db, routed)
    intakes = [ik.Intake(Database(wa_settings.database_url), make_storage(wa_settings), NoWake(), wa_settings.limiter_secret,
                         wa_settings.max_upload_bytes) for _ in range(3)]
    start, outs, errors = threading.Barrier(3), [], []

    def run(it):
        start.wait()
        try:
            outs.append(it.tap(str(routed["id"]), f"wamid.{uuid.uuid4().hex}", PHONE, f"ap:c:{did}").replies[0].text)
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)
    threads = [threading.Thread(target=run, args=(it,)) for it in intakes]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    for it in intakes:
        it.db.close()
    assert errors == []
    assert raw_db.one("SELECT count(*) FROM ap.jobs WHERE shop_id = %s", (shop.id,)) == 1
    assert sorted(o.split(".")[0] for o in outs) == ["Already sent to *Test Shop*", "Already sent to *Test Shop*", "Sent to *Test Shop*"]


def test_change_then_typed_settings_then_confirm_uses_them(wa, routed, graph, raw_db, shop):
    graph.files["5004"] = pdfs.blank(4)
    msg = pdf_message("5004", caption=shop.code)
    assert send(wa, notification(routed["pnid"], msg)).status_code == 200
    [did] = _draft_ids(raw_db, routed)
    assert send(wa, notification(routed["pnid"], tap_message("h", did))).status_code == 200
    assert said(graph)[-1] == "Type your settings, for example: 2 copies colour both sides pages 1-5"
    assert drafts_in(raw_db, routed["id"])[0][1] == "changing"
    _send_text(wa, routed, "3 copies colour pages 2-3")
    sent = graph.sent[-1]
    assert sent["type"] == "interactive" and sent["context"] == {"message_id": msg["id"]}
    # 2 pages x 3 copies = 6 sides at 10.00 = 60
    assert sent["interactive"]["body"]["text"] == ("Here is what we understood:\n*notes.pdf* (4 pages)\nShop: *Test Shop*\n"
                                                   "3 copies, colour, one side, pages 2-3\nPrice: ₹60, pay at the counter")
    assert drafts_in(raw_db, routed["id"])[0][1:6] == ("pending", 3, True, False, "2-3")
    assert send(wa, notification(routed["pnid"], tap_message("c", did))).status_code == 200
    assert items_of(raw_db, shop) == [(3, True, False, "2-3", "3 copies colour pages 2-3")]


def test_cancel_deletes_the_file(wa, wa_settings, routed, graph, raw_db, shop):
    _send_pdf(wa, routed, graph, "5005", caption=shop.code)
    [(did, *_, key)] = drafts_in(raw_db, routed["id"])
    assert (Path(wa_settings.local_storage_dir) / key).exists()
    assert send(wa, notification(routed["pnid"], tap_message("x", did))).status_code == 200
    assert said(graph)[-1] == "Cancelled. Nothing was sent to the shop."
    assert not (Path(wa_settings.local_storage_dir) / key).exists()
    assert drafts_in(raw_db, routed["id"])[0][1] == "cancelled"
    assert send(wa, notification(routed["pnid"], tap_message("c", did))).status_code == 200
    assert said(graph)[-1] == "That file has expired. Please send it again." and orders_of(raw_db, shop) == []


def test_taps_on_an_expired_unknown_or_someone_elses_draft(wa, routed, graph, raw_db, shop):
    _send_pdf(wa, routed, graph, "5006", caption=shop.code)
    [did] = _draft_ids(raw_db, routed)
    send(wa, notification(routed["pnid"], tap_message("c", did, sender="919999000002")))          # another number
    send(wa, notification(routed["pnid"], tap_message("c", str(uuid.uuid4()))))                  # no such draft
    raw_db.run("UPDATE ap.intake_drafts SET expires_at = now() - interval '1 second' WHERE id = %s", (did,))
    send(wa, notification(routed["pnid"], tap_message("c", did)))                                  # past its time
    assert said(graph)[-3:] == ["That file has expired. Please send it again."] * 3
    assert orders_of(raw_db, shop) == []


def test_non_pdf_and_bad_pdf_replies(wa, routed, graph, raw_db, shop):
    image = {"from": PHONE, "id": "wamid.img2", "timestamp": now_ts(), "type": "image", "image": {"id": "777", "mime_type": "image/jpeg"}}
    graph.files["5007"] = b"%PDF-1.4 this is not really a pdf"
    assert send(wa, notification(routed["pnid"], image, pdf_message("5007", caption=shop.code))).status_code == 200
    assert said(graph) == ["We can only print PDF files. Please send your file as a PDF.",
                           "We couldn't open this PDF. Please send another PDF."]


def test_word_file_gets_save_as_pdf_steps_and_is_counted(wa, routed, graph, raw_db, shop):
    """H-34: PDF only for the pilot. A Word file (by type, or by name when the type is generic) gets save-as-PDF steps;
    another kind of document keeps the plain PDF-only reply. Each is recorded, so Word files can be counted."""
    docx = pdf_message("5010", mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    doc = pdf_message("5011", mime="application/octet-stream")
    doc["document"]["filename"] = "Assignment 3.DOC"
    xls = pdf_message("5012", mime="application/vnd.ms-excel")
    xls["document"]["filename"] = "marks.xls"
    assert send(wa, notification(routed["pnid"], docx, doc, xls)).status_code == 200
    word = ("Word files can't be printed yet. Please save it as a PDF and send that.\n"
            "Word app: File > Save As > PDF. Google Docs: File > Download > PDF.")
    assert said(graph) == [word, word, "We can only print PDF files. Please send your file as a PDF."]
    assert raw_db.one("SELECT count(*) FROM ap.intake_messages WHERE channel_id = %s AND reason = 'word_file'", (routed["id"],)) == 2
    assert orders_of(raw_db, shop) == [] and graph.files.get("5010") is None


def test_held_pdf_then_code_gives_a_draft_summary_not_a_job(wa, routed, graph, raw_db, shop):
    msg = _send_pdf(wa, routed, graph, "5008")
    assert said(graph) == ["Got your PDF. Which shop? Send the code from the poster (like ABC123)."]
    _send_text(wa, routed, shop.code)
    assert orders_of(raw_db, shop) == [] and held_rows(raw_db, routed["id"]) == []
    [did] = _draft_ids(raw_db, routed)
    assert said(graph)[1].startswith("You're printing at *Test Shop*.")
    assert graph.sent[2]["type"] == "interactive" and graph.sent[2]["context"] == {"message_id": msg["id"]}
    assert graph.sent[2]["interactive"]["action"]["buttons"][0]["reply"]["id"] == f"ap:c:{did}"


def test_duplicate_delivery_sends_no_second_reply(wa, routed, graph, raw_db, shop):
    graph.files["5009"] = pdfs.blank(1)
    payload = notification(routed["pnid"], pdf_message("5009", caption=shop.code))
    assert send(wa, payload).status_code == 200
    assert send(wa, payload).status_code == 200
    t = notification(routed["pnid"], text_message("hello"))
    assert send(wa, t).status_code == 200
    assert send(wa, t).status_code == 200
    assert len(graph.sent) == 2 and len(_draft_ids(raw_db, routed)) == 1


def test_a_message_older_than_23h50m_gets_no_reply(wa, routed, graph, raw_db, shop):
    old = text_message(shop.code)
    old["timestamp"] = now_ts(23 * 3600 + 51 * 60)
    assert send(wa, notification(routed["pnid"], old)).status_code == 200
    assert graph.sent == []
    assert message_row(raw_db, routed["id"], old["id"]) == [("ignored", "shop_code", False)]       # the work is still done
    recent = text_message("hello")
    recent["timestamp"] = now_ts(23 * 3600 + 49 * 60)
    assert send(wa, notification(routed["pnid"], recent)).status_code == 200
    assert len(graph.sent) == 1


def test_draft_expiry_deletes_the_object_and_sends_nothing(wa, wa_settings, routed, graph, raw_db, shop):
    from app.db import Database
    from app.main import make_storage, run_maintenance_once
    _send_pdf(wa, routed, graph, "5010", caption=shop.code)
    [(did, *_, key)] = drafts_in(raw_db, routed["id"])
    exp = raw_db.one("SELECT expires_at - prompt_at FROM ap.intake_drafts WHERE id = %s", (did,))
    assert exp.total_seconds() == 3600
    root = Path(wa_settings.local_storage_dir)
    sent_before = len(graph.sent)
    db = Database(wa_settings.database_url)
    try:
        assert run_maintenance_once(db, make_storage(wa_settings))["drafts_expired"] == 0
        raw_db.run("UPDATE ap.intake_drafts SET expires_at = now() - interval '1 second' WHERE id = %s", (did,))
        out = run_maintenance_once(db, make_storage(wa_settings))
    finally:
        db.close()
    assert out["drafts_expired"] == 1 and not (root / key).exists()
    assert drafts_in(raw_db, routed["id"])[0][1] == "expired" and len(graph.sent) == sent_before


def test_conversation_logs_no_number_body_or_token_and_a_failed_send_is_harmless(wa, routed, graph, raw_db, shop, caplog):
    caplog.set_level(logging.DEBUG)
    graph.fail_send = True
    _send_text(wa, routed, f"private words {shop.code}")
    _send_pdf(wa, routed, graph, "5011", caption="secret caption 2 copies")
    [did] = _draft_ids(raw_db, routed)
    graph.fail_send = False
    send(wa, notification(routed["pnid"], tap_message("h", did)))
    _send_text(wa, routed, "secret settings colour")
    send(wa, notification(routed["pnid"], tap_message("c", did)))
    assert len(orders_of(raw_db, shop)) == 1
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "whatsapp reply not sent: HTTP 500" in text
    for bad in (PHONE, "3210", "Asha", "private words", "secret caption", "secret settings", "notes.pdf", "Test Shop",
                ACCESS, APP_SECRET, routed["pnid"], did, shop.code):
        assert bad not in text, bad


def test_purge_blanks_the_sender_and_removes_the_draft(wa, wa_settings, routed, graph, raw_db, shop):
    _send_pdf(wa, routed, graph, "5012", caption=f"{shop.code} 2 copies")
    [did] = _draft_ids(raw_db, routed)
    send(wa, notification(routed["pnid"], tap_message("c", did)))
    short = raw_db.one("SELECT short_code FROM ap.orders WHERE shop_id = %s", (shop.id,))
    agent = Agent(wa, shop, raw_db)
    job = agent.poll().json()["jobs"][0]["job_id"]
    assert agent.post(f"/jobs/{job}/reject", json={}).status_code == 200
    with TestClient(create_app(replace(wa_settings, maintenance_token="m" * 40))) as c:
        r = c.post("/v1/internal/purge", headers={"X-Maintenance-Token": "m" * 40}, json={"shop_code": shop.code, "order": short})
    assert r.status_code == 200, r.text
    assert [o[1:] for o in orders_of(raw_db, shop)] == [("whatsapp", None, None)]        # name, last 4 and caption gone
    assert raw_db.one("SELECT count(*) FROM ap.intake_drafts WHERE id = %s", (did,)) == 0


# ---------------------------------------------------------------- Phase 1 (4 Dec 2026): compute and reliability
def test_status_only_webhook_is_answered_without_work(wa, routed, raw_db):
    payload = {"object": "whatsapp_business_account", "entry": [{"id": "1", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"phone_number_id": routed["pnid"]},
        "statuses": [{"id": "wamid.x", "status": "read", "timestamp": "1700000000", "recipient_id": "919000000001"}]}}]}]}
    r = send(wa, payload)
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert raw_db.rows("SELECT 1 FROM ap.intake_messages WHERE channel_id = %s", (routed["id"],)) == []


def _sender(handler):
    from app import intake as ikm
    return ikm.WhatsAppSender("t" * 40, transport=httpx.MockTransport(handler))


def test_reply_is_tried_once_more_after_a_brief_meta_error(monkeypatch):
    from app import intake as ikm
    monkeypatch.setattr(ikm.time, "sleep", lambda s: None)
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503 if len(calls) == 1 else 200, json={"messages": [{"id": "wamid.ok"}]})
    assert _sender(handler).send("123456", "919000000001", ikm.Reply("hi")) is True
    assert len(calls) == 2


def test_reply_is_not_repeated_after_a_refusal(monkeypatch):
    from app import intake as ikm
    monkeypatch.setattr(ikm.time, "sleep", lambda s: None)
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(400, json={"error": {"code": 131030, "message": "Recipient phone number not in allowed list"}})
    assert _sender(handler).send("123456", "919000000001", ikm.Reply("hi")) is False
    assert len(calls) == 1


def test_token_check_reports_meta_code_without_the_token():
    def handler(request):
        return httpx.Response(401, json={"error": {"code": 190, "error_subcode": 463, "message": "Session has expired on 1234567"}})
    out = _sender(handler).check("123456")
    assert out["token"] == "invalid" and out["code"] == "190/463"
    assert "t" * 40 not in json.dumps(out) and "1234567" not in out["message"]
    assert _sender(lambda r: httpx.Response(200, json={"id": "123456"})).check("123456") == {"token": "ok"}


def test_token_check_tests_sending_with_an_undeliverable_message():
    seen = []

    def refuse(code, sub=None, status=400, msg="x"):
        def handler(request):
            seen.append((request.method, request.url.path, json.loads(request.content)["to"]))
            err = {"code": code, "message": msg, **({"error_subcode": sub} if sub else {})}
            return httpx.Response(status, json={"error": err})
        return handler
    out = _sender(refuse(10, msg="(#10) Viewer cannot access the provided Paid Message Account 2200677324218217")).check("123456")
    assert out["token"] == "no_send_access" and out["code"] == "10" and "2200677324218217" not in out["message"]
    assert seen[0] == ("POST", "/v21.0/123456/messages", "")
    assert _sender(refuse(100, 33)).check("123456")["token"] == "no_send_access"
    assert _sender(refuse(200, status=403)).check("123456")["token"] == "no_send_access"
    # past the permission check, Meta refuses the empty recipient: sending works
    assert _sender(refuse(100, msg="Invalid parameter")).check("123456") == {"token": "ok"}
    assert _sender(refuse(131009, msg="Parameter value is not valid")).check("123456") == {"token": "ok"}
    assert _sender(refuse(1, status=500)).check("123456")["token"] == "error"


def test_confirm_adds_the_optional_upi_pay_link_only_when_the_shop_switched_it_on(wa, routed, graph, raw_db, shop):
    """H-33: after Confirm, a shop with its UPI link on adds 'Or pay ₹X now by UPI: <link>'; the job does not wait."""
    raw_db.run("UPDATE ap.shops SET upi_id = 'test.shop@okaxis', upi_link_enabled = true WHERE id = %s", (shop.id,))
    _send_pdf(wa, routed, graph, "5101", caption=f"{shop.code} 2 copies both sides")
    [did] = _draft_ids(raw_db, routed)
    assert send(wa, notification(routed["pnid"], tap_message("c", did))).status_code == 200
    oid, code = raw_db.one("SELECT id, short_code FROM ap.orders WHERE shop_id = %s", (shop.id,))
    assert said(graph)[-1] == (f"Sent to *Test Shop*. Your code is *{code}*: show it and pay at the counter.\n"
                               f"Or pay ₹2.40 now by UPI: https://autoprint-v4.vercel.app/v1/pay/{oid}/open")
    jobs = Agent(wa, shop, raw_db).poll().json()["jobs"]
    assert len(jobs) == 1 and jobs[0]["status"] == "awaiting_approval"          # paying is not waited for

    page = wa.get(f"/v1/pay/{oid}")
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    assert page.json() == {"shop_name": "Test Shop", "pickup_code": code, "open": True, "upi_id": "test.shop@okaxis",
                           "total_paise": 240,
                           "upi_uri": f"upi://pay?pa=test.shop@okaxis&pn=Test%20Shop&am=2.40&cu=INR&tn=AutoPrint%20{code}"}

    # the shop switches the link off: the same link now says pay at the counter (no UPI details)
    raw_db.run("UPDATE ap.shops SET upi_link_enabled = false WHERE id = %s", (shop.id,))
    off = wa.get(f"/v1/pay/{oid}").json()
    assert off["open"] is True and (off["upi_id"], off["total_paise"], off["upi_uri"]) == (None, None, None)
    # a cancelled order shows no UPI details either; unknown and malformed ids are order_not_found
    raw_db.run("UPDATE ap.shops SET upi_link_enabled = true WHERE id = %s", (shop.id,))
    raw_db.run("UPDATE ap.orders SET status = 'cancelled' WHERE id = %s", (oid,))
    closed = wa.get(f"/v1/pay/{oid}").json()
    assert closed["open"] is False and closed["upi_uri"] is None
    for bad in (str(uuid.uuid4()), "not-an-id"):
        r = wa.get(f"/v1/pay/{bad}")
        assert r.status_code == 404 and r.json()["error"]["code"] == "order_not_found"


ANDROID = "Mozilla/5.0 (Linux; Android 14; SM-A146B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"


def test_pay_link_opens_the_upi_app_straight_from_whatsapp_on_android(wa, routed, graph, raw_db, shop):
    """H-34: the WhatsApp link skips the page on Android: a redirect into the UPI app chooser with the amount and note
    filled in, falling back to the pay page when no app takes it. iPhone, previews, an off link, a closed or unknown
    order all land on the pay page."""
    raw_db.run("UPDATE ap.shops SET upi_id = 'test.shop@okaxis', upi_link_enabled = true WHERE id = %s", (shop.id,))
    _send_pdf(wa, routed, graph, "5102", caption=f"{shop.code} 2 copies both sides")
    [did] = _draft_ids(raw_db, routed)
    send(wa, notification(routed["pnid"], tap_message("c", did)))
    oid, code = raw_db.one("SELECT id, short_code FROM ap.orders WHERE shop_id = %s", (shop.id,))
    page = f"https://autoprint-v4.vercel.app/pay/{oid}"

    def open_(ua, order=oid):
        r = wa.get(f"/v1/pay/{order}/open", headers={"User-Agent": ua}, follow_redirects=False)
        assert r.status_code == 302 and r.headers["cache-control"] == "no-store"
        return r.headers["location"]

    assert open_(ANDROID) == (f"intent://pay?pa=test.shop@okaxis&pn=Test%20Shop&am=2.40&cu=INR&tn=AutoPrint%20{code}"
                              f"#Intent;scheme=upi;S.browser_fallback_url=https%3A%2F%2Fautoprint-v4.vercel.app%2Fpay%2F{oid};end")
    assert open_(IPHONE) == page
    assert open_("WhatsApp/2.24.25.79 A") == page                     # WhatsApp's link preview, not a person
    raw_db.run("UPDATE ap.shops SET upi_link_enabled = false WHERE id = %s", (shop.id,))
    assert open_(ANDROID) == page                                      # switched off: the page says pay at the counter
    raw_db.run("UPDATE ap.shops SET upi_link_enabled = true WHERE id = %s", (shop.id,))
    raw_db.run("UPDATE ap.orders SET status = 'cancelled' WHERE id = %s", (oid,))
    assert open_(ANDROID) == page                                      # closed: the page says so
    other = str(uuid.uuid4())
    assert open_(ANDROID, other) == f"https://autoprint-v4.vercel.app/pay/{other}"
    assert open_(ANDROID, "not-an-id") == "https://autoprint-v4.vercel.app/pay/not-an-id"
    # pilot numbers (G-50): four taps by people on this order; WhatsApp's preview fetch is not a tap
    assert raw_db.one("SELECT n FROM ap.pilot_counters WHERE shop_id = %s AND key = 'upi_link_open'", (shop.id,)) == 4


def test_a_merchant_upi_id_adds_mc_and_a_reference_to_the_link(wa, routed, graph, raw_db, shop):
    """H-35: with the merchant code from the shop's business QR, the page's link and the Android redirect carry mc and
    a per-order tr, as a merchant payment (UPI apps warn on link payments to personal IDs)."""
    raw_db.run("UPDATE ap.shops SET upi_id = 'ravi.prints@ybl', upi_mc = '7338', upi_link_enabled = true WHERE id = %s", (shop.id,))
    _send_pdf(wa, routed, graph, "5103", caption=f"{shop.code} 2 copies both sides")
    [did] = _draft_ids(raw_db, routed)
    send(wa, notification(routed["pnid"], tap_message("c", did)))
    oid, code = raw_db.one("SELECT id, short_code FROM ap.orders WHERE shop_id = %s", (shop.id,))
    ref = "AP" + uuid.UUID(str(oid)).hex[:16].upper()
    uri = f"upi://pay?pa=ravi.prints@ybl&pn=Test%20Shop&am=2.40&cu=INR&tn=AutoPrint%20{code}&mc=7338&tr={ref}"
    assert wa.get(f"/v1/pay/{oid}").json()["upi_uri"] == uri
    r = wa.get(f"/v1/pay/{oid}/open", headers={"User-Agent": ANDROID}, follow_redirects=False)
    assert r.headers["location"].startswith("intent://" + uri[len("upi://"):] + "#Intent;scheme=upi;")


def test_upi_qr_text_is_read_for_its_id_and_merchant_code():
    from app.upi import parse_upi_qr
    assert parse_upi_qr("upi://pay?pa=Shop.1@YBL&pn=A%20B&mc=5411&tr=x") == ("shop.1@ybl", "5411")
    assert parse_upi_qr("UPI://pay?pa=shop@paytm") == ("shop@paytm", None)
    assert parse_upi_qr("upi://pay?pa=shop@paytm&mc=0000") == ("shop@paytm", None)
    assert parse_upi_qr("shop@paytm") is None and parse_upi_qr("upi://pay?pn=x") is None


def test_upi_pay_uri_encodes_names_and_notes():
    from app.upi import pay_uri
    assert pay_uri("a.b@okaxis", "A & B Xerox", 650, "K2D6") == \
        "upi://pay?pa=a.b@okaxis&pn=A%20%26%20B%20Xerox&am=6.50&cu=INR&tn=AutoPrint%20K2D6"
    assert pay_uri("x@ybl", "Shop", 400, "PGSW").split("&am=")[1].startswith("4.00&")
