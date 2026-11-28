"""Tests for setup, sensors and diagnostics."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.nostr.client import PoolResult
from custom_components.nostr.diagnostics import async_get_config_entry_diagnostics

from .conftest import ALICE, BOB, RELAYS, ZAPPER_SERVICE, make_event


async def test_setup_and_sensors(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_query_relays: AsyncMock,
) -> None:
    """Sensors show the computed stats."""
    now = int(dt_util.utcnow().timestamp())
    mock_query_relays.return_value = PoolResult(
        events=[
            make_event(ALICE, 1, now, content="gm"),
            make_event(BOB, 7, now, [["e", "x"], ["p", ALICE]], "+"),
            make_event(
                ZAPPER_SERVICE,
                9735,
                now,
                [["p", ALICE], ["P", BOB], ["bolt11", "lnbc21u1pqq"]],
            ),
            make_event(
                ALICE,
                0,
                1,
                content=json.dumps({"name": "alice", "picture": "https://p"}),
            ),
        ],
        relay_errors={RELAYS[0]: None, RELAYS[1]: "Timeout"},
    )
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.LOADED

    assert hass.states.get("sensor.alice_posts_today").state == "1"
    posts = hass.states.get("sensor.alice_posts_today")
    assert posts.attributes["entity_picture"] == "https://p"
    assert posts.attributes["name"] == "alice"
    assert posts.attributes["last_reset"] == dt_util.start_of_local_day().isoformat()
    assert hass.states.get("sensor.alice_likes_received_today").state == "1"
    zaps = hass.states.get("sensor.alice_zaps_received_today")
    assert zaps.state == "2100"
    assert zaps.attributes["unit_of_measurement"] == "sats"
    assert zaps.attributes["zap_count"] == 1
    assert hass.states.get("sensor.alice_comments_today").state == "0"
    # Disabled by default.
    assert hass.states.get("sensor.alice_zaps_sent_today") is None

    relays = hass.states.get("sensor.nostr_relays_relays_connected")
    assert relays.state == "1"
    assert relays.attributes["relays"] == {RELAYS[0]: "ok", RELAYS[1]: "Timeout"}

    entity = er.async_get(hass).async_get("sensor.alice_posts_today")
    assert entity.config_subentry_id is not None
    device = dr.async_get(hass).async_get_device_by_identifier(
        ("nostr", ALICE), mock_config_entry.entry_id
    )
    assert device.name == "Alice"

    diagnostics = await async_get_config_entry_diagnostics(hass, mock_config_entry)
    assert diagnostics["stats"][ALICE]["posts"] == 1

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED


async def test_all_relays_fail(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_query_relays: AsyncMock,
) -> None:
    """Setup is retried when no relay answers."""
    mock_query_relays.return_value = PoolResult(
        relay_errors={RELAYS[0]: "Timeout", RELAYS[1]: "refused"}
    )
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_no_npubs(hass: HomeAssistant, mock_query_relays: AsyncMock) -> None:
    """With no npubs configured nothing is queried."""
    entry = MockConfigEntry(
        domain="nostr", options={"relays": RELAYS, "scan_interval": 5}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    mock_query_relays.assert_not_called()
    assert hass.states.get("sensor.nostr_relays_relays_connected").state == "2"


async def test_midnight_refresh(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_query_relays: AsyncMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A refresh runs shortly after local midnight."""
    freezer.move_to("2026-01-01 23:58:00+00:00")
    await hass.config.async_set_time_zone("UTC")
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    calls = mock_query_relays.call_count

    freezer.move_to("2026-01-02 00:00:10+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert mock_query_relays.call_count == calls + 1
    since = mock_query_relays.call_args.args[2][0].filter["since"]
    assert since == int(dt_util.parse_datetime("2026-01-02T00:00:00+00:00").timestamp())
