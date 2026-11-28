<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="custom_components/nostr/brand/dark_logo.png">
    <img src="custom_components/nostr/brand/logo.png" alt="Nostr" height="96">
  </picture>
</p>

# Nostr for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)
[![Tests](https://github.com/mroxso/ha-nostr/actions/workflows/tests.yml/badge.svg)](https://github.com/mroxso/ha-nostr/actions/workflows/tests.yml)
[![Validate](https://github.com/mroxso/ha-nostr/actions/workflows/validate.yml/badge.svg)](https://github.com/mroxso/ha-nostr/actions/workflows/validate.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Track [Nostr](https://nostr.com) activity in Home Assistant. Add any number of npubs and get a device for each one, with sensors for today's posts, comments, likes, reposts, mentions and zaps.

The integration is **read-only**. It only uses public keys (npubs) and never asks for a private key (nsec).

## Features

- Track as many npubs as you like. Each npub becomes its own device.
- Choose and change the relays that are queried at any time.
- Daily counters reset at local midnight and work with long-term statistics (`state_class: total` with `last_reset`).
- Zap amounts in sats, read from the zap receipt's BOLT11 invoice ([NIP-57](https://github.com/nostr-protocol/nips/blob/master/57.md)).
- A diagnostic sensor shows which relays answered.
- No extra Python dependencies. Talks to relays over WebSockets using the `aiohttp` client built into Home Assistant.

## Sensors

Each tracked npub gets these sensors. "Today" means since local midnight in your Home Assistant timezone.

| Sensor | What is counted | Nostr source |
|---|---|---|
| Posts today | Top-level notes the npub published | kind 1 without reply `e` tags ([NIP-10](https://github.com/nostr-protocol/nips/blob/master/10.md)) |
| Comments today | Replies and comments the npub published | kind 1 replies + kind 1111 ([NIP-22](https://github.com/nostr-protocol/nips/blob/master/22.md)) |
| Likes received today | Reactions to the npub's events, except `-`. Attributes: `dislikes`, top emoji `reactions` | kind 7 ([NIP-25](https://github.com/nostr-protocol/nips/blob/master/25.md)) |
| Reposts received today | Reposts of the npub's events | kind 6 / 16 ([NIP-18](https://github.com/nostr-protocol/nips/blob/master/18.md)) |
| Mentions received today | Notes and comments by others that tag the npub | kind 1 / 1111 with a `p` tag |
| Zaps received today | Total sats zapped to the npub. Attributes: `zap_count`, `largest_zap` | kind 9735 ([NIP-57](https://github.com/nostr-protocol/nips/blob/master/57.md)) |
| Zap count today | Number of zaps received | kind 9735 |
| Following | Number of accounts the npub follows | kind 3 ([NIP-02](https://github.com/nostr-protocol/nips/blob/master/02.md)) |
| Last note | Time of the npub's most recent note | kind 1 |
| Zaps sent today *(disabled by default)* | Total sats the npub zapped to others | kind 9735 `P` tag |
| Reactions given today *(disabled by default)* | Reactions the npub published | kind 7 |
| Reposts given today *(disabled by default)* | Reposts the npub published | kind 6 / 16 |

The *Posts today* sensor also carries the profile (`name`, `display_name`, `nip05`, `lud16`) as attributes and uses the profile picture as its entity picture.

The **Nostr relays** device has a *Relays connected* diagnostic sensor. Its `relays` attribute shows the status of each relay.

## Installation

### HACS (recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=mroxso&repository=ha-nostr&category=integration)

Click the badge above, then install **Nostr** and restart Home Assistant. Or add the repository by hand:

1. In HACS, open the menu (⋮) → **Custom repositories**.
2. Add `https://github.com/mroxso/ha-nostr` with the category **Integration**.
3. Search for **Nostr**, install it and restart Home Assistant.

### Manual

1. Copy `custom_components/nostr` into your Home Assistant `config/custom_components/` folder.
2. Restart Home Assistant.

## Configuration

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=nostr)

Click the badge above to jump straight to step 2, or:

1. Go to **Settings → Devices & services → Add integration** and pick **Nostr**.
2. Choose the relays (defaults: `relay.damus.io`, `nos.lol`, `relay.primal.net`) and the update interval.
3. On the Nostr integration page, select **Add npub**. Paste an `npub…`, `nprofile…` or hex public key. The name is taken from the Nostr profile unless you enter one.

To change relays or the update interval later, select **Configure** on the integration entry. The entry reloads by itself.

To stop tracking an npub, delete it from the integration page.

## How it works

Every update interval (5 minutes by default), and once just after midnight, the integration does the following:

1. Opens one WebSocket connection per relay.
2. Sends [NIP-01](https://github.com/nostr-protocol/nips/blob/master/01.md) `REQ` subscriptions for:
   - events authored by the tracked npubs since midnight,
   - events that tag them (`#p`) since midnight,
   - zap receipts they sent (`#P`),
   - their profile and contact list,
   - their latest note.
3. Pages backwards in time with `until` when a relay caps the number of results.
4. Checks each event's id hash, matches it against the filter on the client side, removes duplicates across relays, and re-counts everything.

Because every update re-counts from scratch, a missed update or a relay restart never leaves the counters wrong. If some relays fail, the others are still used. The update only fails when no relay answers.

## Limitations

- **Stats depend on your relays.** Events only on relays you don't query are not counted. Adding more relays gives more complete numbers but slower updates.
- **Signatures are not verified.** Event ids are checked, but Schnorr signatures are not, because that would need a native secp256k1 dependency. Use relays you trust.
- **Zap receipts are not validated** against the recipient's LNURL server (`nostrPubkey`). A fake zap receipt published to your relays would be counted.
- **No follower count.** Counting followers means scanning every contact list on the network, which relays can't answer reliably.
- Very large accounts may hit the pagination limit (20 pages × 500 events per query per relay).

## Example automation

```yaml
automation:
  - alias: "Notify on big zap"
    triggers:
      - trigger: state
        entity_id: sensor.alice_zaps_received_today
    conditions:
      - condition: template
        value_template: >
          {{ trigger.to_state.attributes.largest_zap | int(0) >= 10000 }}
    actions:
      - action: notify.notify
        data:
          message: "⚡ Alice got a zap of {{ trigger.to_state.attributes.largest_zap }} sats!"
```

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for the development setup. Notes for AI coding agents are in [AGENTS.md](AGENTS.md).

## License

[MIT](LICENSE)

The Nostr logo and icon are by [Andrea Nicolini (Bembureda)](https://github.com/mbarulli/nostr-logo), released under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).
