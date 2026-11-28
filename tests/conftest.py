"""Shared fixtures for the Nostr tests."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigSubentryData
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nostr.client import NostrEvent, PoolResult, compute_event_id
from custom_components.nostr.const import (
    CONF_NPUB,
    CONF_PUBKEY,
    CONF_RELAYS,
    CONF_SCAN_INTERVAL,
    DOMAIN,
    SUBENTRY_TYPE_NPUB,
)
from custom_components.nostr.nip19 import pubkey_to_npub

ALICE = "a" * 64
BOB = "b" * 64
ZAPPER_SERVICE = "c" * 64
RELAYS = ["wss://relay.one", "wss://relay.two"]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable loading custom integrations in all tests."""


def make_event(
    pubkey: str,
    kind: int,
    created_at: int,
    tags: list[list[str]] | None = None,
    content: str = "",
) -> NostrEvent:
    """Build an event with a correct id (signature is not checked)."""
    event: dict[str, Any] = {
        "pubkey": pubkey,
        "created_at": created_at,
        "kind": kind,
        "tags": tags or [],
        "content": content,
        "sig": "0" * 128,
    }
    event["id"] = compute_event_id(event)
    return event


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return a config entry tracking Alice."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Nostr",
        data={},
        options={CONF_RELAYS: RELAYS, CONF_SCAN_INTERVAL: 5},
        subentries_data=[
            ConfigSubentryData(
                data={CONF_PUBKEY: ALICE, CONF_NPUB: pubkey_to_npub(ALICE)},
                subentry_type=SUBENTRY_TYPE_NPUB,
                title="Alice",
                unique_id=ALICE,
            )
        ],
    )


@pytest.fixture
def mock_query_relays() -> Generator[AsyncMock]:
    """Patch relay access in the coordinator."""
    with patch(
        "custom_components.nostr.coordinator.query_relays",
        AsyncMock(
            return_value=PoolResult(events=[], relay_errors=dict.fromkeys(RELAYS))
        ),
    ) as mock:
        yield mock
