"""Config flow for the Nostr integration."""

from __future__ import annotations

import json
import logging
from typing import Any
from urllib.parse import urlparse

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
)
import voluptuous as vol

from .client import Query, query_relays
from .const import (
    CONF_NAME,
    CONF_NPUB,
    CONF_PUBKEY,
    CONF_RELAYS,
    CONF_SCAN_INTERVAL,
    DEFAULT_RELAYS,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    MAX_SCAN_INTERVAL_MINUTES,
    MIN_SCAN_INTERVAL_MINUTES,
    SUBENTRY_TYPE_NPUB,
)
from .nip19 import InvalidNostrKey, normalize_pubkey, pubkey_to_npub

_LOGGER = logging.getLogger(__name__)


class InvalidRelay(ValueError):
    """Raised for an invalid relay URL."""


def normalize_relays(values: list[str]) -> list[str]:
    """Validate and normalize relay URLs, removing duplicates."""
    relays: list[str] = []
    for raw in values:
        for value in raw.replace(",", "\n").split():
            url = value.strip().rstrip("/")
            if not url:
                continue
            parsed = urlparse(url)
            if parsed.scheme not in ("ws", "wss") or not parsed.netloc:
                raise InvalidRelay(url)
            url = f"{parsed.scheme}://{parsed.netloc.lower()}{parsed.path}"
            if parsed.query:
                url = f"{url}?{parsed.query}"
            if url not in relays:
                relays.append(url)
    return relays


def _settings_schema(relays: list[str], scan_interval: int) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_RELAYS, default=relays): TextSelector(
                TextSelectorConfig(multiple=True)
            ),
            vol.Required(CONF_SCAN_INTERVAL, default=scan_interval): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_SCAN_INTERVAL_MINUTES,
                    max=MAX_SCAN_INTERVAL_MINUTES,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                    unit_of_measurement="min",
                )
            ),
        }
    )


def _validate_settings(
    user_input: dict[str, Any], errors: dict[str, str]
) -> dict[str, Any] | None:
    try:
        relays = normalize_relays(user_input[CONF_RELAYS])
    except InvalidRelay:
        errors[CONF_RELAYS] = "invalid_relay"
        return None
    if not relays:
        errors[CONF_RELAYS] = "no_relays"
        return None
    return {
        CONF_RELAYS: relays,
        CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
    }


class NostrConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the initial setup of the Nostr hub."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the relays to use."""
        errors: dict[str, str] = {}
        if (
            user_input is not None
            and (options := _validate_settings(user_input, errors)) is not None
        ):
            return self.async_create_entry(title="Nostr", data={}, options=options)
        relays = user_input[CONF_RELAYS] if user_input else DEFAULT_RELAYS
        return self.async_show_form(
            step_id="user",
            data_schema=_settings_schema(relays, DEFAULT_SCAN_INTERVAL_MINUTES),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> NostrOptionsFlow:
        """Return the options flow handler."""
        return NostrOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return the subentry types supported by this integration."""
        return {SUBENTRY_TYPE_NPUB: NpubSubentryFlow}


class NostrOptionsFlow(OptionsFlow):
    """Change relays and polling interval."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        errors: dict[str, str] = {}
        if (
            user_input is not None
            and (options := _validate_settings(user_input, errors)) is not None
        ):
            return self.async_create_entry(data=options)
        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=_settings_schema(
                user_input[CONF_RELAYS]
                if user_input
                else options.get(CONF_RELAYS, DEFAULT_RELAYS),
                options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES),
            ),
            errors=errors,
        )


class NpubSubentryFlow(ConfigSubentryFlow):
    """Add an npub to track."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Ask for the npub."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                pubkey = normalize_pubkey(user_input[CONF_NPUB])
            except InvalidNostrKey:
                errors[CONF_NPUB] = "invalid_npub"
            else:
                entry = self._get_entry()
                if any(sub.unique_id == pubkey for sub in entry.subentries.values()):
                    return self.async_abort(reason="already_configured")
                npub = pubkey_to_npub(pubkey)
                title = (user_input.get(CONF_NAME) or "").strip()
                if not title:
                    title = await self._async_fetch_name(entry, pubkey) or (
                        f"{npub[:12]}…{npub[-4:]}"
                    )
                return self.async_create_entry(
                    title=title,
                    data={CONF_PUBKEY: pubkey, CONF_NPUB: npub},
                    unique_id=pubkey,
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_NPUB): TextSelector(),
                        vol.Optional(CONF_NAME): TextSelector(),
                    }
                ),
                user_input,
            ),
            errors=errors,
        )

    async def _async_fetch_name(self, entry: ConfigEntry, pubkey: str) -> str | None:
        """Try to read the profile name (kind 0) from the configured relays."""
        try:
            result = await query_relays(
                async_get_clientsession(self.hass),
                list(entry.options.get(CONF_RELAYS, [])),
                [Query({"authors": [pubkey], "kinds": [0], "limit": 1})],
            )
        except Exception:
            _LOGGER.debug("Could not fetch profile for %s", pubkey, exc_info=True)
            return None
        latest = max(result.events, key=lambda ev: ev["created_at"], default=None)
        if latest is None:
            return None
        try:
            content = json.loads(latest["content"])
        except ValueError:
            return None
        if not isinstance(content, dict):
            return None
        for key in ("display_name", "displayName", "name"):
            if isinstance(value := content.get(key), str) and value.strip():
                return value.strip()
        return None
