"""Data update coordinator for the Nostr integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .client import query_relays
from .const import (
    CONF_PUBKEY,
    CONF_RELAYS,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    SUBENTRY_TYPE_NPUB,
)
from .stats import NpubStats, build_queries, compute_stats

_LOGGER = logging.getLogger(__name__)

type NostrConfigEntry = ConfigEntry[NostrCoordinator]


@dataclass(slots=True)
class NostrData:
    """Data returned by the coordinator."""

    stats: dict[str, NpubStats] = field(default_factory=dict)
    relay_errors: dict[str, str | None] = field(default_factory=dict)
    event_count: int = 0

    @property
    def relays_ok(self) -> int:
        """Return the number of relays that answered without error."""
        return sum(1 for err in self.relay_errors.values() if err is None)


class NostrCoordinator(DataUpdateCoordinator[NostrData]):
    """Fetch events for all configured npubs from all configured relays."""

    config_entry: NostrConfigEntry

    def __init__(self, hass: HomeAssistant, entry: NostrConfigEntry) -> None:
        """Initialize the coordinator."""
        minutes = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=minutes),
        )
        self.session = async_get_clientsession(hass)

    @property
    def relays(self) -> list[str]:
        """Return the configured relays."""
        return list(self.config_entry.options.get(CONF_RELAYS, []))

    @property
    def pubkeys(self) -> list[str]:
        """Return the hex pubkeys of all configured npub subentries."""
        return [
            subentry.data[CONF_PUBKEY]
            for subentry in self.config_entry.subentries.values()
            if subentry.subentry_type == SUBENTRY_TYPE_NPUB
        ]

    async def _async_update_data(self) -> NostrData:
        """Query the relays and compute today's statistics."""
        pubkeys = self.pubkeys
        relays = self.relays
        if not pubkeys:
            return NostrData(relay_errors=dict.fromkeys(relays))

        since = int(dt_util.start_of_local_day().timestamp())
        result = await query_relays(self.session, relays, build_queries(pubkeys, since))
        if relays and result.relays_ok == 0:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="all_relays_failed",
                translation_placeholders={
                    "errors": ", ".join(
                        f"{url}: {err}" for url, err in result.relay_errors.items()
                    )
                },
            )
        return NostrData(
            stats=compute_stats(pubkeys, result.events, since),
            relay_errors=result.relay_errors,
            event_count=len(result.events),
        )
