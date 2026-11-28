"""Tests for the config, options and subentry flows."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nostr.client import PoolResult
from custom_components.nostr.config_flow import InvalidRelay, normalize_relays
from custom_components.nostr.const import (
    CONF_NAME,
    CONF_NPUB,
    CONF_PUBKEY,
    CONF_RELAYS,
    CONF_SCAN_INTERVAL,
    DOMAIN,
    SUBENTRY_TYPE_NPUB,
)
from custom_components.nostr.nip19 import pubkey_to_npub

from .conftest import ALICE, BOB, make_event


def test_normalize_relays() -> None:
    """Relay URLs are cleaned up and de-duplicated."""
    assert normalize_relays(
        [
            "wss://Relay.Damus.io/",
            "wss://relay.damus.io",
            "ws://a.b/path?x=1, wss://c.d",
        ]
    ) == ["wss://relay.damus.io", "ws://a.b/path?x=1", "wss://c.d"]
    for bad in (["https://relay.damus.io"], ["relay.damus.io"], ["wss://"]):
        with pytest.raises(InvalidRelay):
            normalize_relays(bad)


async def test_user_flow(hass: HomeAssistant, mock_query_relays: AsyncMock) -> None:
    """The user flow creates a hub with the chosen relays."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_RELAYS: ["https://nope"], CONF_SCAN_INTERVAL: 5}
    )
    assert result["errors"] == {CONF_RELAYS: "invalid_relay"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_RELAYS: [" "], CONF_SCAN_INTERVAL: 5}
    )
    assert result["errors"] == {CONF_RELAYS: "no_relays"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_RELAYS: ["wss://relay.one/"], CONF_SCAN_INTERVAL: 10}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"] == {
        CONF_RELAYS: ["wss://relay.one"],
        CONF_SCAN_INTERVAL: 10,
    }


async def test_single_instance(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Only one hub can exist."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_options_flow(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_query_relays: AsyncMock,
) -> None:
    """Relays can be changed and the entry reloads."""
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_RELAYS: ["ftp://x"], CONF_SCAN_INTERVAL: 5}
    )
    assert result["errors"] == {CONF_RELAYS: "invalid_relay"}

    calls = mock_query_relays.call_count
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_RELAYS: ["wss://new.relay"], CONF_SCAN_INTERVAL: 15}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options[CONF_RELAYS] == ["wss://new.relay"]
    assert mock_query_relays.call_count > calls
    assert mock_query_relays.call_args.args[1] == ["wss://new.relay"]


async def test_add_npub_subentry(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_query_relays: AsyncMock,
) -> None:
    """An npub can be added; the name comes from the profile."""
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.subentries.async_init(
        (mock_config_entry.entry_id, SUBENTRY_TYPE_NPUB),
        context={"source": SOURCE_USER},
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_NPUB: "npub1nope"}
    )
    assert result["errors"] == {CONF_NPUB: "invalid_npub"}

    profile = make_event(BOB, 0, 100, content=json.dumps({"display_name": "Bob"}))
    with patch(
        "custom_components.nostr.config_flow.query_relays",
        AsyncMock(return_value=PoolResult(events=[profile])),
    ):
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {CONF_NPUB: pubkey_to_npub(BOB)}
        )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Bob"

    subentry = next(
        s for s in mock_config_entry.subentries.values() if s.unique_id == BOB
    )
    assert subentry.data == {CONF_PUBKEY: BOB, CONF_NPUB: pubkey_to_npub(BOB)}
    # The entry reloaded and now tracks both npubs.
    assert sorted(mock_query_relays.call_args.args[2][0].filter["authors"]) == [
        ALICE,
        BOB,
    ]


async def test_add_npub_custom_name_and_duplicate(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_query_relays: AsyncMock,
) -> None:
    """A custom name skips the lookup; duplicates abort."""
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.subentries.async_init(
        (mock_config_entry.entry_id, SUBENTRY_TYPE_NPUB),
        context={"source": SOURCE_USER},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_NPUB: ALICE}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"

    result = await hass.config_entries.subentries.async_init(
        (mock_config_entry.entry_id, SUBENTRY_TYPE_NPUB),
        context={"source": SOURCE_USER},
    )
    with patch("custom_components.nostr.config_flow.query_relays") as lookup:
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {CONF_NPUB: BOB, CONF_NAME: " Robert "}
        )
    await hass.async_block_till_done()
    assert result["title"] == "Robert"
    lookup.assert_not_called()


async def test_add_npub_lookup_fails(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_query_relays: AsyncMock,
) -> None:
    """If the profile cannot be fetched, a shortened npub is the title."""
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.subentries.async_init(
        (mock_config_entry.entry_id, SUBENTRY_TYPE_NPUB),
        context={"source": SOURCE_USER},
    )
    with patch(
        "custom_components.nostr.config_flow.query_relays",
        AsyncMock(side_effect=RuntimeError),
    ):
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {CONF_NPUB: BOB}
        )
    await hass.async_block_till_done()
    npub = pubkey_to_npub(BOB)
    assert result["title"] == f"{npub[:12]}…{npub[-4:]}"
