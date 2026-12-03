"""Wakes a shop's computers when something arrives for them, so they do not have to ask the server every few seconds.

Why: on the free Vercel plan the shop app's poll every 10 seconds used up the month's CPU allowance (paused 2 Nov
2026). Now the shop app keeps one websocket open to Supabase Realtime (free, and not on Vercel) and listens on a
channel of its own. When an order is submitted, the API sends one broadcast on that channel and the app polls at once.
Without a signal the app only checks in every few minutes.

The broadcast carries NOTHING: no order, no file, no customer. Its only effect is that the shop app polls a little
earlier than it would have. The channel name is an HMAC of the shop code with a server secret, so it cannot be guessed
from the code; the app learns it from its own authenticated poll. Someone who did learn it could only make that shop's
app poll more often, and the app limits how often a signal can do that.

Sending never fails a request: a broadcast that does not get through is logged and the app's next regular check-in
picks the order up.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
from typing import Optional

import httpx

log = logging.getLogger("autoprint.wake")

EVENT = "wake"


def wake_topic(secret: str, shop_code: str) -> str:
    digest = hmac.new(secret.encode(), f"wake|{shop_code.strip().upper()}".encode(), hashlib.sha256).hexdigest()
    return "ap-wake-" + digest[:32]


class Waker:
    """Off (does nothing) unless the Supabase address, the secret key and the publishable key are all set."""

    def __init__(self, supabase_url: str, secret_key: str, publishable_key: str, topic_secret: str,
                 timeout: float = 2.0, transport: Optional[httpx.BaseTransport] = None):
        self._url = supabase_url.rstrip("/")
        self._publishable = publishable_key
        self._topic_secret = topic_secret
        self.enabled = bool(self._url.startswith("https://") and secret_key and publishable_key and topic_secret)
        self._http = httpx.Client(headers={"apikey": secret_key, "Authorization": f"Bearer {secret_key}"},
                                  timeout=timeout, transport=transport) if self.enabled else None

    def channel(self, shop_code: str) -> Optional[dict]:
        """What the shop app needs to subscribe: the websocket address, the public key and its channel."""
        if not self.enabled:
            return None
        return {"url": "wss://" + self._url.removeprefix("https://") + "/realtime/v1/websocket",
                "key": self._publishable, "topic": wake_topic(self._topic_secret, shop_code)}

    def send(self, shop_code: Optional[str]) -> bool:
        if not (self.enabled and shop_code):
            return False
        try:
            r = self._http.post(self._url + "/realtime/v1/api/broadcast", json={"messages": [
                {"topic": wake_topic(self._topic_secret, shop_code), "event": EVENT, "payload": {}, "private": False}]})
            if r.status_code >= 300:
                log.warning("wake not sent: HTTP %s", r.status_code)
                return False
            return True
        except httpx.HTTPError as e:
            log.warning("wake not sent: %s", type(e).__name__)
            return False

    def close(self) -> None:
        if self._http:
            self._http.close()
