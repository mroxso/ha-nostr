"""Tests for the relay client."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock

import aiohttp
import pytest

from custom_components.nostr import client
from custom_components.nostr.client import (
    Query,
    event_matches_filter,
    is_valid_event,
    query_relays,
)

from .conftest import ALICE, BOB, make_event


class FakeWebSocket:
    """A fake relay that answers REQs from a fixed event list."""

    def __init__(self, events: list[dict[str, Any]], cap: int = 2) -> None:
        self.events = events
        self.cap = cap
        self.closed = False
        self.sent: list[Any] = []
        self._queue: list[str] = []

    async def send_json(self, data: Any) -> None:
        self.sent.append(data)
        if data[0] != "REQ":
            return
        _, sub_id, flt = data
        matching = sorted(
            (e for e in self.events if event_matches_filter(e, flt)),
            key=lambda e: e["created_at"],
            reverse=True,
        )
        self._queue = [json.dumps(["NOTICE", "hello"])]
        self._queue += [json.dumps(["EVENT", sub_id, e]) for e in matching[: self.cap]]
        self._queue.append(json.dumps(["EOSE", sub_id]))

    def __aiter__(self) -> FakeWebSocket:
        return self

    async def __anext__(self) -> MagicMock:
        if not self._queue:
            raise StopAsyncIteration
        msg = MagicMock()
        msg.type = aiohttp.WSMsgType.TEXT
        msg.data = self._queue.pop(0)
        return msg

    async def __aenter__(self) -> FakeWebSocket:
        return self

    async def __aexit__(self, *args: object) -> None:
        self.closed = True


def test_is_valid_event() -> None:
    """Events with a wrong id or bad structure are rejected."""
    event = make_event(ALICE, 1, 100, [["p", BOB]], 'hi\n"quoted" ü')
    assert is_valid_event(event)
    assert not is_valid_event({**event, "content": "tampered"})
    assert not is_valid_event({**event, "tags": [["p", 1]]})
    assert not is_valid_event({**event, "created_at": "100"})
    assert not is_valid_event("nope")
    assert not is_valid_event({"id": "x"})


def test_event_matches_filter() -> None:
    """Client-side filter matching."""
    event = make_event(ALICE, 7, 100, [["p", BOB]])
    assert event_matches_filter(event, {"authors": [ALICE], "kinds": [7]})
    assert event_matches_filter(event, {"#p": [BOB], "since": 100, "until": 100})
    assert not event_matches_filter(event, {"#p": [ALICE]})
    assert not event_matches_filter(event, {"#e": [BOB]})
    assert not event_matches_filter(event, {"kinds": [1]})
    assert not event_matches_filter(event, {"since": 101})
    assert not event_matches_filter(event, {"until": 99})
    assert not event_matches_filter(event, {"ids": ["x"]})


async def test_query_relays_paginates_and_merges(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pagination walks back past the relay cap; relays are de-duplicated."""
    monkeypatch.setattr(client, "PAGE_LIMIT", 2)
    events = [make_event(ALICE, 1, 100 + i) for i in range(5)]
    bogus = make_event(BOB, 1, 200)  # Does not match the filter.
    bad = {**make_event(ALICE, 1, 150), "content": "tampered"}
    relay_one = FakeWebSocket([*events, bogus, bad])
    relay_one.events = [*events]
    relay_two = FakeWebSocket(events[:2])

    session = MagicMock()
    sockets = {"wss://one": relay_one, "wss://two": relay_two}
    session.ws_connect = lambda url, **kwargs: sockets[url]

    # The fake relay ignores bogus events for matching, so inject them directly.
    original = relay_one.send_json

    async def send_with_junk(data: Any) -> None:
        await original(data)
        if data[0] == "REQ":
            relay_one._queue[1:1] = [
                json.dumps(["EVENT", data[1], bogus]),
                json.dumps(["EVENT", data[1], bad]),
            ]

    relay_one.send_json = send_with_junk  # type: ignore[method-assign]

    result = await query_relays(
        session,
        ["wss://one", "wss://two", "wss://down"],
        [Query({"authors": [ALICE], "kinds": [1], "since": 100}, paginate=True)],
    )
    assert sorted(e["created_at"] for e in result.events) == [100, 101, 102, 103, 104]
    assert result.relay_errors["wss://one"] is None
    assert result.relay_errors["wss://two"] is None
    assert result.relay_errors["wss://down"] is not None
    assert result.relays_ok == 2
    assert any(msg[0] == "CLOSE" for msg in relay_one.sent)


async def test_closed_subscription_is_an_error() -> None:
    """A CLOSED message marks the relay as failed."""
    ws = FakeWebSocket([])

    async def send(data: Any) -> None:
        if data[0] == "REQ":
            ws._queue = [json.dumps(["CLOSED", data[1], "auth-required: nope"])]

    ws.send_json = send  # type: ignore[method-assign]
    session = MagicMock()
    session.ws_connect = lambda url, **kwargs: ws
    result = await query_relays(session, ["wss://one"], [Query({"kinds": [1]})])
    assert result.events == []
    assert "auth-required" in (result.relay_errors["wss://one"] or "")
