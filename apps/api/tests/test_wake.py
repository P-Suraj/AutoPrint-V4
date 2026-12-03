"""Wake signals (app/wake.py): the poll tells the shop app where to listen, a submitted order sends one signal,
and a signal that cannot be sent never fails the customer's request."""
import json

import httpx
from fastapi.testclient import TestClient

import pdfs
from app.main import create_app
from app.wake import Waker, wake_topic
from conftest import Flow
from test_agent_api import Agent

URL = "https://abcd.supabase.co"


class Recorder(httpx.BaseTransport):
    def __init__(self, status=202, fail=False):
        self.sent, self.status, self.fail = [], status, fail

    def handle_request(self, request):
        if self.fail:
            raise httpx.ConnectError("down")
        self.sent.append((str(request.url), request.headers.get("apikey"), json.loads(request.content)))
        return httpx.Response(self.status)


def waker(transport):
    return Waker(URL, "sb_secret_x", "sb_publishable_y", "t" * 40, transport=transport)


def test_topic_is_stable_case_insensitive_and_not_the_shop_code():
    a = wake_topic("s" * 40, "abc123")
    assert a == wake_topic("s" * 40, " ABC123 ") and a.startswith("ap-wake-") and "ABC123" not in a.upper()
    assert a != wake_topic("other" * 8, "ABC123")


def test_off_without_the_publishable_key():
    w = Waker(URL, "sb_secret_x", "", "t" * 40)
    assert not w.enabled and w.channel("ABC123") is None and w.send("ABC123") is False


def test_poll_says_where_to_listen_and_submit_sends_one_empty_signal(settings, shop, raw_db):
    rec = Recorder()
    with TestClient(create_app(settings, waker=waker(rec))) as client:
        agent = Agent(client, shop, raw_db)
        wake = agent.poll().json()["wake"]
        assert wake == {"url": "wss://abcd.supabase.co/realtime/v1/websocket", "key": "sb_publishable_y",
                        "topic": wake_topic("t" * 40, shop.code)}
        assert rec.sent == []
        Flow(client, shop).full(pdfs.blank(1))
        assert len(rec.sent) == 1
        url, key, body = rec.sent[0]
        assert url == URL + "/realtime/v1/api/broadcast" and key == "sb_secret_x"
        assert body == {"messages": [{"topic": wake["topic"], "event": "wake", "payload": {}, "private": False}]}


def test_a_failed_signal_does_not_fail_the_order(settings, shop):
    for rec in (Recorder(fail=True), Recorder(status=500)):
        with TestClient(create_app(settings, waker=waker(rec))) as client:
            Flow(client, shop).full(pdfs.blank(1))          # asserts the submit answered 200


def test_poll_has_no_wake_when_the_server_cannot_send(client, shop, raw_db):
    assert Agent(client, shop, raw_db).poll().json()["wake"] is None
