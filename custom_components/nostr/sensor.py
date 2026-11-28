"""Sensors for the Nostr integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import CONF_NPUB, CONF_PUBKEY, DOMAIN, SUBENTRY_TYPE_NPUB
from .coordinator import NostrConfigEntry, NostrCoordinator
from .stats import NpubStats

PARALLEL_UPDATES = 0

UNIT_SATS = "sats"


@dataclass(frozen=True, kw_only=True)
class NostrSensorEntityDescription(SensorEntityDescription):
    """Describes a per-npub Nostr sensor."""

    value_fn: Callable[[NpubStats], int | datetime | None]
    attrs_fn: Callable[[NpubStats], dict[str, Any]] | None = None
    daily: bool = True


def _daily(
    key: str, unit: str | None = None, **kwargs: Any
) -> NostrSensorEntityDescription:
    return NostrSensorEntityDescription(
        key=key,
        translation_key=key,
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=unit,
        **kwargs,
    )


SENSORS: tuple[NostrSensorEntityDescription, ...] = (
    _daily("posts_today", value_fn=lambda s: s.posts),
    _daily("comments_today", value_fn=lambda s: s.comments),
    _daily(
        "likes_received_today",
        value_fn=lambda s: s.likes_received,
        attrs_fn=lambda s: {
            "dislikes": s.dislikes_received,
            "reactions": dict(s.reaction_emojis.most_common(10)),
        },
    ),
    _daily("reposts_received_today", value_fn=lambda s: s.reposts_received),
    _daily("mentions_received_today", value_fn=lambda s: s.mentions_received),
    _daily(
        "zaps_received_today",
        UNIT_SATS,
        value_fn=lambda s: s.zaps_received_sats,
        attrs_fn=lambda s: {
            "zap_count": s.zaps_received,
            "largest_zap": s.largest_zap_sats,
        },
    ),
    _daily("zap_count_today", value_fn=lambda s: s.zaps_received),
    _daily(
        "zaps_sent_today",
        UNIT_SATS,
        value_fn=lambda s: s.zaps_sent_sats,
        attrs_fn=lambda s: {"zap_count": s.zaps_sent},
        entity_registry_enabled_default=False,
    ),
    _daily(
        "reactions_given_today",
        value_fn=lambda s: s.reactions_given,
        entity_registry_enabled_default=False,
    ),
    _daily(
        "reposts_given_today",
        value_fn=lambda s: s.reposts_given,
        entity_registry_enabled_default=False,
    ),
    NostrSensorEntityDescription(
        key="following",
        translation_key="following",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.following,
        daily=False,
    ),
    NostrSensorEntityDescription(
        key="last_note",
        translation_key="last_note",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda s: s.last_note_at,
        daily=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NostrConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Nostr sensors."""
    coordinator = entry.runtime_data

    async_add_entities([NostrRelaySensor(coordinator)])

    for subentry_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_TYPE_NPUB:
            continue
        device = DeviceInfo(
            identifiers={(DOMAIN, subentry.data[CONF_PUBKEY])},
            name=subentry.title,
            manufacturer="Nostr",
            model="npub",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=f"https://njump.me/{subentry.data[CONF_NPUB]}",
        )
        async_add_entities(
            [
                NostrNpubSensor(coordinator, subentry.data[CONF_PUBKEY], device, desc)
                for desc in SENSORS
            ],
            config_subentry_id=subentry_id,
        )


class NostrNpubSensor(CoordinatorEntity[NostrCoordinator], SensorEntity):
    """A statistic for one npub."""

    _attr_has_entity_name = True
    entity_description: NostrSensorEntityDescription

    def __init__(
        self,
        coordinator: NostrCoordinator,
        pubkey: str,
        device: DeviceInfo,
        description: NostrSensorEntityDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._pubkey = pubkey
        self._attr_unique_id = f"{pubkey}_{description.key}"
        self._attr_device_info = device

    @property
    def _stats(self) -> NpubStats | None:
        return self.coordinator.data.stats.get(self._pubkey)

    @property
    def available(self) -> bool:
        """Return if the sensor has data."""
        return super().available and self._stats is not None

    @property
    def native_value(self) -> int | datetime | None:
        """Return the value of the sensor."""
        if (stats := self._stats) is None:
            return None
        return self.entity_description.value_fn(stats)

    @property
    def last_reset(self) -> datetime | None:
        """Daily counters reset at local midnight."""
        if self.entity_description.daily:
            return dt_util.start_of_local_day()
        return None

    @property
    def entity_picture(self) -> str | None:
        """Use the profile picture for the posts sensor."""
        if self.entity_description.key == "posts_today" and (stats := self._stats):
            return stats.profile.picture
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes."""
        if (stats := self._stats) is None:
            return None
        if self.entity_description.attrs_fn is not None:
            return self.entity_description.attrs_fn(stats)
        if self.entity_description.key == "posts_today":
            profile = stats.profile
            return {
                "name": profile.name,
                "display_name": profile.display_name,
                "nip05": profile.nip05,
                "lud16": profile.lud16,
            }
        return None


class NostrRelaySensor(CoordinatorEntity[NostrCoordinator], SensorEntity):
    """How many relays answered the last update."""

    _attr_has_entity_name = True
    _attr_translation_key = "relays_connected"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: NostrCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_relays_connected"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Nostr relays",
            manufacturer="Nostr",
            model="Relay pool",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> int:
        """Return the number of relays that answered."""
        return self.coordinator.data.relays_ok

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return per-relay status."""
        return {
            "relays": {
                url: err or "ok"
                for url, err in self.coordinator.data.relay_errors.items()
            },
            "total_relays": len(self.coordinator.relays),
            "events_fetched": self.coordinator.data.event_count,
        }
