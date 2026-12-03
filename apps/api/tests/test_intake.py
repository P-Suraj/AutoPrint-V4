"""Intake connectors (docs/INTAKE_DESIGN.md): WhatsApp Cloud API webhook and the generic endpoint, against a real
database and local storage. The Graph API is answered by an httpx MockTransport, never the network."""
import hashlib
import hmac
import json
import logging
import sys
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
    """Answers the Graph API media lookup and the download. Records the paths asked for."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.calls: list[str] = []
        self.fail_download = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {ACCESS}"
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
    return {"from": sender, "id": msg_id or f"wamid.{uuid.uuid4().hex}", "timestamp": "1700000000", "type": "document", "document": doc}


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
    assert len(orders_of(raw_db, shop)) == 1


def test_pdf_becomes_a_job_with_caption_settings_and_sender(wa, channel, graph, raw_db, shop, wa_settings):
    graph.files["222"] = pdfs.blank(6)
    msg = pdf_message("222", caption="pages 2-4 2 copies both sides colour")
    assert send(wa, notification(channel["pnid"], msg)).status_code == 200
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
    for table in ("orders", "intake_messages", "events", "documents"):
        assert raw_db.one(f"SELECT count(*) FROM ap.{table} t WHERE t::text LIKE %s", (f"%{PHONE}%",)) == 0


def test_colour_at_a_shop_without_colour_and_a_bad_range_fall_back(wa, channel, graph, raw_db, shop):
    raw_db.run("UPDATE ap.shops SET color_enabled = false WHERE id = %s", (shop.id,))
    graph.files["333"] = pdfs.blank(2)
    assert send(wa, notification(channel["pnid"], pdf_message("333", caption="colour pages 5-9"))).status_code == 200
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
    assert got == [("wamid.img1", "ignored", "type_image"), ("wamid.text1", "ignored", "type_text"), ("wamid.word1", "ignored", "not_pdf")]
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
    assert [o[0] for o in orders_of(raw_db, shop)].count("submitted") == 1


def test_sender_rate_limit(wa, channel, graph, raw_db, shop, monkeypatch):
    monkeypatch.setattr(ik, "SENDER_LIMIT", (2, 3600))
    graph.files["600"] = pdfs.blank(1)
    other = "91" + str(uuid.uuid4().int)[:10]
    msgs = [pdf_message("600", sender=other) for _ in range(3)]
    assert send(wa, notification(channel["pnid"], *msgs)).status_code == 200
    assert len(orders_of(raw_db, shop)) == 2
    assert message_row(raw_db, channel["id"], msgs[2]["id"]) == [("ignored", "rate_limited", False)]


def test_nothing_logs_a_phone_number_a_caption_a_token_or_a_url(wa, channel, graph, raw_db, shop, caplog):
    caplog.set_level(logging.DEBUG)
    graph.files["700"] = pdfs.blank(1)
    send(wa, notification(channel["pnid"], pdf_message("700", caption="secret caption 2 copies"),
                          {"from": PHONE, "id": "wamid.t", "type": "text", "text": {"body": "hi"}}))
    send(wa, notification(channel["pnid"], pdf_message("000")))
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "intake whatsapp accepted" in text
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
