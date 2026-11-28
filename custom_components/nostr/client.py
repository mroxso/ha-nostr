"""A small read-only Nostr relay client (NIP-01) built on aiohttp websockets."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import hashlib
import json
import logging
import secrets
from typing import Any

import aiohttp

from .const import MAX_PAGES, PAGE_LIMIT, RELAY_TIMEOUT

_LOGGER = logging.getLogger(__name__)

type NostrEvent = dict[str, Any]
type NostrFilter = dict[str, Any]


class RelayError(Exception):
    """Raised when a relay misbehaves or closes a subscription."""


@dataclass(slots=True)
class Query:
    """A filter to run against every relay.

    When ``paginate`` is true the client keeps walking back in time with
    ``until`` until the relay returns no new events or ``since`` is reached.
    """

    filter: NostrFilter
    paginate: bool = False


@dataclass(slots=True)
class PoolResult:
    """Merged result of running queries against all relays."""

    events: list[NostrEvent] = field(default_factory=list)
    relay_errors: dict[str, str | None] = field(default_factory=dict)

    @property
    def relays_ok(self) -> int:
        """Return how many relays answered without error."""
        return sum(1 for err in self.relay_errors.values() if err is None)


def compute_event_id(event: NostrEvent) -> str:
    """Compute the NIP-01 event id."""
    serialized = json.dumps(
        [
            0,
            event["pubkey"],
            event["created_at"],
            event["kind"],
            event["tags"],
            event["content"],
        ],
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(serialized.encode()).hexdigest()


def is_valid_event(event: Any) -> bool:
    """Check the structure and id of an event.

    Schnorr signatures are not verified (that would need a native secp256k1
    dependency); relays are expected to reject events with bad signatures.
    """
    if not isinstance(event, dict):
        return False
    try:
        if not (
            isinstance(event["id"], str)
            and isinstance(event["pubkey"], str)
            and isinstance(event["created_at"], int)
            and isinstance(event["kind"], int)
            and isinstance(event["tags"], list)
            and isinstance(event["content"], str)
            and all(
                isinstance(tag, list) and all(isinstance(v, str) for v in tag)
                for tag in event["tags"]
            )
        ):
            return False
        return compute_event_id(event) == event["id"]
    except (KeyError, TypeError, ValueError):
        return False


def event_matches_filter(event: NostrEvent, flt: NostrFilter) -> bool:
    """Return True if the event matches a NIP-01 filter (client-side check)."""
    if "ids" in flt and event["id"] not in flt["ids"]:
        return False
    if "authors" in flt and event["pubkey"] not in flt["authors"]:
        return False
    if "kinds" in flt and event["kind"] not in flt["kinds"]:
        return False
    if "since" in flt and event["created_at"] < flt["since"]:
        return False
    if "until" in flt and event["created_at"] > flt["until"]:
        return False
    for key, values in flt.items():
        if len(key) == 2 and key[0] == "#":
            name = key[1]
            if not any(
                len(tag) >= 2 and tag[0] == name and tag[1] in values
                for tag in event["tags"]
            ):
                return False
    return True


async def _run_subscription(
    ws: aiohttp.ClientWebSocketResponse, flt: NostrFilter
) -> list[NostrEvent]:
    """Send a REQ and collect events until EOSE."""
    sub_id = secrets.token_hex(8)
    await ws.send_json(["REQ", sub_id, flt])
    events: list[NostrEvent] = []
    try:
        async for msg in ws:
            if msg.type is not aiohttp.WSMsgType.TEXT:
                if msg.type in (
                    aiohttp.WSMsgType.CLOSE,
                    aiohttp.WSMsgType.CLOSED,
                    aiohttp.WSMsgType.ERROR,
                ):
                    raise RelayError("Connection closed")
                continue
            try:
                data = json.loads(msg.data)
            except ValueError:
                continue
            if not isinstance(data, list) or not data:
                continue
            kind = data[0]
            if kind == "EVENT" and len(data) >= 3 and data[1] == sub_id:
                events.append(data[2])
            elif kind == "EOSE" and len(data) >= 2 and data[1] == sub_id:
                break
            elif kind == "CLOSED" and len(data) >= 2 and data[1] == sub_id:
                reason = data[2] if len(data) > 2 else ""
                raise RelayError(f"Subscription closed: {reason}")
            elif kind == "NOTICE":
                _LOGGER.debug("Relay notice: %s", data[1:])
        else:
            raise RelayError("Connection closed before EOSE")
    finally:
        if not ws.closed:
            await ws.send_json(["CLOSE", sub_id])
    return events


async def _run_query(
    ws: aiohttp.ClientWebSocketResponse, query: Query
) -> list[NostrEvent]:
    """Run a query, paginating backwards in time if requested."""
    if not query.paginate:
        return await _run_subscription(ws, query.filter)

    collected: dict[str, NostrEvent] = {}
    flt = {**query.filter, "limit": PAGE_LIMIT}
    for _ in range(MAX_PAGES):
        page = await _run_subscription(ws, flt)
        new = [
            ev
            for ev in page
            if isinstance(ev, dict)
            and isinstance(ev.get("id"), str)
            and ev["id"] not in collected
        ]
        if not new:
            break
        for ev in new:
            collected[ev["id"]] = ev
        oldest = min(
            (ev["created_at"] for ev in page if isinstance(ev.get("created_at"), int)),
            default=None,
        )
        if oldest is None or oldest <= query.filter.get("since", 0):
            break
        # ``until`` is inclusive; duplicates are removed via ``collected``.
        flt = {**flt, "until": oldest}
    else:
        _LOGGER.debug("Stopped paginating after %s pages for %s", MAX_PAGES, flt)
    return list(collected.values())


async def query_relay(
    session: aiohttp.ClientSession,
    url: str,
    queries: list[Query],
    events: list[NostrEvent],
) -> None:
    """Open one connection to a relay and run all queries on it.

    Valid events are appended to ``events`` as soon as each query finishes, so
    partial results survive a relay that fails or times out half way.
    """
    async with asyncio.timeout(RELAY_TIMEOUT.total_seconds()):
        async with session.ws_connect(url, heartbeat=30, max_msg_size=0) as ws:
            for query in queries:
                for event in await _run_query(ws, query):
                    if is_valid_event(event) and event_matches_filter(
                        event, query.filter
                    ):
                        events.append(event)


async def query_relays(
    session: aiohttp.ClientSession, relays: list[str], queries: list[Query]
) -> PoolResult:
    """Run queries against all relays concurrently and merge the events."""
    per_relay: list[list[NostrEvent]] = [[] for _ in relays]
    results = await asyncio.gather(
        *(
            query_relay(session, url, queries, events)
            for url, events in zip(relays, per_relay, strict=True)
        ),
        return_exceptions=True,
    )
    pool = PoolResult()
    merged: dict[str, NostrEvent] = {}
    for url, result, events in zip(relays, results, per_relay, strict=True):
        if isinstance(result, asyncio.CancelledError):
            raise result
        if isinstance(result, BaseException):
            if isinstance(result, TimeoutError):
                message = "Timeout"
            else:
                message = str(result) or type(result).__name__
            _LOGGER.debug("Relay %s failed: %s", url, message)
            pool.relay_errors[url] = message
        else:
            pool.relay_errors[url] = None
        for event in events:
            merged.setdefault(event["id"], event)
    pool.events = list(merged.values())
    return pool
