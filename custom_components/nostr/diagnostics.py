"""Diagnostics support for the Nostr integration."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import NostrConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: NostrConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry.

    Npubs are public by design, so nothing needs to be redacted.
    """
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "options": dict(entry.options),
        "npubs": [
            {"title": sub.title, **dict(sub.data)} for sub in entry.subentries.values()
        ],
        "relay_errors": data.relay_errors,
        "event_count": data.event_count,
        "stats": {
            pk: {
                **asdict(stats),
                "last_note_at": stats.last_note_at.isoformat()
                if stats.last_note_at
                else None,
            }
            for pk, stats in data.stats.items()
        },
    }
