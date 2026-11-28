"""Constants for the Nostr integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "nostr"

CONF_RELAYS: Final = "relays"
CONF_PUBKEY: Final = "pubkey"
CONF_NPUB: Final = "npub"
CONF_NAME: Final = "name"
CONF_SCAN_INTERVAL: Final = "scan_interval"

SUBENTRY_TYPE_NPUB: Final = "npub"

DEFAULT_RELAYS: Final = [
    "wss://relay.damus.io",
    "wss://nos.lol",
    "wss://relay.primal.net",
]
DEFAULT_SCAN_INTERVAL_MINUTES: Final = 5
MIN_SCAN_INTERVAL_MINUTES: Final = 1
MAX_SCAN_INTERVAL_MINUTES: Final = 120

# Relay query tuning.
RELAY_TIMEOUT: Final = timedelta(seconds=20)
PAGE_LIMIT: Final = 500
MAX_PAGES: Final = 20
