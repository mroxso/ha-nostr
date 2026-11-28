# AGENTS.md

Guidance for AI coding agents (and humans) working on this repository.

## Project

`ha-nostr` is a **Home Assistant custom integration** (domain `nostr`), distributed through HACS. It reads public Nostr data from relays and exposes per-npub statistics as sensors. It is read-only and must never ask for, store or handle private keys (nsec).

- Nostr protocol reference: https://github.com/nostr-protocol/nips
- Home Assistant developer docs: https://developers.home-assistant.io/

## Layout

```
custom_components/nostr/
  __init__.py      Entry setup/unload, midnight refresh, reload on option/subentry change
  config_flow.py   Hub config flow (relays), options flow, "npub" config subentry flow
  coordinator.py   DataUpdateCoordinator: builds queries, calls the relay client, computes stats
  client.py        Minimal NIP-01 relay client (aiohttp websockets): REQ/EOSE/CLOSE, pagination,
                   event-id check, client-side filter matching, merging across relays
  stats.py         Pure functions: query building + event -> NpubStats (no I/O)
  sensor.py        Sensor entity descriptions; one device per npub + a relay-pool device
  diagnostics.py   Config entry diagnostics
  nip19.py         bech32 npub/nprofile <-> hex
  bolt11.py        Amount extraction from a BOLT11 invoice's human-readable part
  strings.json     Source of UI strings (keep translations/en.json identical)
  icons.json       Entity icons
  brand/           Integration icon/logo shown by HA (2026.3+) and HACS. From
                   github.com/mbarulli/nostr-logo (CC0), rendered from the SVGs.
tests/             pytest-homeassistant-custom-component tests
```

## Architecture rules

- **A single config entry** (`single_config_entry: true`) holds the relays and scan interval in `entry.options`. Each tracked npub is a **config subentry** of type `npub` with `data = {pubkey, npub}` and `unique_id = <hex pubkey>`.
- **One coordinator per entry** fetches stats for all npubs in batched filters (`authors: [...]`, `#p: [...]`). Don't add per-npub coordinators or per-npub connections.
- **Stateless re-count.** Each refresh queries everything since local midnight and recomputes from scratch. Don't add incremental counters that can drift.
- Entities are added with `config_subentry_id=...` so they belong to the npub's subentry. Unique ids are `<pubkey>_<key>`.
- Daily counters use `SensorStateClass.TOTAL` with `last_reset = start of local day`.
- The integration reloads itself on any option or subentry change through the update listener.
- No external Python requirements (`manifest.json` `requirements: []`). Use HA's shared aiohttp session (`async_get_clientsession`). If a dependency is ever needed, discuss it in an issue first.
- Keep `stats.py`, `nip19.py` and `bolt11.py` free of Home Assistant imports so they stay pure and easy to test.

## Nostr specifics to keep correct

- Reply detection follows NIP-10: an `e` tag with marker `root`/`reply`, or no marker (positional), means reply. A `mention` marker does not.
- Reaction target follows NIP-25: the **last** `p` tag. `-` is a dislike, everything else is a like.
- Zap amount follows NIP-57: the `bolt11` tag amount, with the zap request's `amount` tag as fallback. Sender is the `P` tag, or the zap request pubkey. Self-zaps are ignored.
- Events where the author tags themselves never count as "received".

## Development

```bash
uv sync                               # creates .venv with HA test deps + ruff
uv run pytest                         # run tests
uv run pytest --cov --cov-report=term-missing
uv run ruff check . && uv run ruff format --check .
```

Python 3.14 is needed for the test environment (it follows the current Home Assistant release). Source code must stay compatible with Python 3.13 syntax (ruff `target-version = "py313"`).

## Conventions

- Fully typed, `from __future__ import annotations`, docstrings on public functions (ruff `D` rules).
- Every user-facing string goes in `strings.json` **and** `translations/en.json`. Keep them identical.
- New sensors need: an entry in `SENSORS` (sensor.py), a translation key, an icon in `icons.json`, a README table row and test coverage. Rarely used sensors should set `entity_registry_enabled_default=False`.
- Add or update tests with every behaviour change. Keep coverage at or above the current level (~94%).
- Bump `version` in `manifest.json` (and `pyproject.toml`) for releases. Releases are GitHub releases tagged `vX.Y.Z`.
- Before finishing, run ruff check, ruff format and the full test suite.

## Don'ts

- Don't add writing or publishing to Nostr, or any private key handling, without an issue and explicit maintainer agreement.
- Don't block the event loop. All I/O is async with timeouts (`RELAY_TIMEOUT`).
- Don't log full event contents at `info` level or above.
